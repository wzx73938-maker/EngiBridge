"""Safe Windows COM application session manager with deterministic cleanup."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from contextlib import suppress
from types import TracebackType
from typing import Any, Protocol

from engibridge.core.errors import EngiBridgeError, ErrorCode


class PythonComLike(Protocol):
    """Minimal protocol for ``pythoncom`` lifecycle methods."""

    def CoInitialize(self) -> Any: ...

    def CoUninitialize(self) -> Any: ...


DispatchFactory = Callable[[str], Any]


def translate_com_error(exc: Exception, app_name: str, action: str) -> EngiBridgeError:
    """Translate a raw COM / bridge failure into a structured EngiBridgeError."""
    if isinstance(exc, EngiBridgeError):
        return exc
    raw_msg = str(exc)
    if any(
        code in raw_msg for code in ("-2147024891", "0x80070005", "拒绝访问", "Access is denied")
    ):
        hint = (
            f"检测到 Windows 权限隔离（UIPI）：若 {app_name} 以管理员身份运行，"
            "请以相同权限启动 EngiBridge 或先关闭已打开的管理员窗口。"
        )
    else:
        hint = f"请确认本机 {app_name} 许可证有效、未处于模态弹窗阻塞状态，并检查源文件是否完整。"
    return EngiBridgeError(
        ErrorCode.ENGINE_FAILED,
        f"{app_name} {action}失败。",
        hint=hint,
        details=raw_msg,
    )


def is_real_com_object(obj: Any) -> bool:
    """Return True when ``obj`` is a live pywin32 COM proxy rather than a Python test double."""
    return hasattr(obj, "_oleobj_")


def com_null_dispatch() -> Any:
    """Return a VARIANT(VT_DISPATCH, None) for nullable IDispatch arguments in SolidWorks COM."""
    pythoncom: Any = importlib.import_module("pythoncom")
    win32_client: Any = importlib.import_module("win32com.client")
    return win32_client.VARIANT(pythoncom.VT_DISPATCH, None)


def com_byref_i4(initial: int = 0) -> Any:
    """Return a VARIANT(VT_BYREF | VT_I4, initial) for ByRef Long out-params in SolidWorks COM."""
    pythoncom: Any = importlib.import_module("pythoncom")
    win32_client: Any = importlib.import_module("win32com.client")
    return win32_client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, initial)


def com_variant_int(val: Any) -> int:
    """Extract integer value from either a COM VARIANT or plain int."""
    inner = getattr(val, "value", val)
    try:
        return int(inner)
    except (TypeError, ValueError):
        return 0


class ComAppSession:
    """Context manager wrapping Windows COM initialization and app lifecycle.

    Guarantees:
    - Calls ``CoInitialize()`` on entry and ALWAYS calls ``CoUninitialize()`` on exit
      or initialization failure once initialized.
    - Tracks whether EngiBridge started a new application instance (``started_new=True``)
      versus attaching to a user's already-running instance (``started_new=False``).
    - Only calls ``ExitApp()`` / ``Quit()`` when EngiBridge itself launched the app;
      never terminates a user's running CAD application.
    """

    def __init__(
        self,
        prog_id: str,
        *,
        app_name: str | None = None,
        quit_methods: tuple[str, ...] = ("ExitApp", "Quit"),
        dispatch_factory: DispatchFactory | None = None,
        active_factory: DispatchFactory | None = None,
        pythoncom_module: PythonComLike | None = None,
        visible: bool | None = False,
    ) -> None:
        self.prog_id = prog_id
        self.app_name = app_name or prog_id
        self.quit_methods = quit_methods
        self._dispatch_factory = dispatch_factory
        self._active_factory = active_factory
        self._pythoncom_override = pythoncom_module
        self._visible = visible

        self._pythoncom: PythonComLike | None = None
        self._com_initialized = False
        self._app: Any = None
        self._started_new = False

    @property
    def app(self) -> Any:
        return self._app

    @property
    def started_new(self) -> bool:
        return self._started_new

    def _load_pythoncom(self) -> PythonComLike:
        if self._pythoncom_override is not None:
            return self._pythoncom_override
        try:
            pythoncom: Any = importlib.import_module("pythoncom")
        except ImportError as exc:
            raise EngiBridgeError(
                ErrorCode.ENGINE_MISSING,
                f"缺少 Windows COM 组件支持 (pywin32)，无法调用 {self.app_name}。",
                hint="请安装 win 可选依赖（uv sync --extra win）。",
                details=str(exc),
            ) from exc
        com_mod: PythonComLike = pythoncom
        return com_mod

    def _acquire_app(self) -> tuple[Any, bool]:
        if self._active_factory is not None:
            try:
                existing = self._active_factory(self.prog_id)
                if existing is not None:
                    return existing, False
            except Exception:  # noqa: BLE001 - fall back to launching a new instance
                pass

        if self._dispatch_factory is not None:
            try:
                created = self._dispatch_factory(self.prog_id)
            except Exception as exc:  # noqa: BLE001
                raise translate_com_error(exc, self.app_name, "COM 启动/连接") from exc
            if created is None:
                raise EngiBridgeError(
                    ErrorCode.ENGINE_FAILED,
                    f"{self.app_name} COM 服务返回空对象。",
                    hint=f"请检查本机 {self.app_name} 安装是否完整。",
                )
            return created, True

        try:
            win32_client: Any = importlib.import_module("win32com.client")
        except ImportError as exc:
            raise EngiBridgeError(
                ErrorCode.ENGINE_MISSING,
                f"缺少 Windows COM 客户端 (pywin32)，无法调用 {self.app_name}。",
                hint="请安装 win 可选依赖（uv sync --extra win）。",
                details=str(exc),
            ) from exc

        try:
            existing = win32_client.GetActiveObject(self.prog_id)
            if existing is not None:
                return existing, False
        except Exception:  # noqa: BLE001 - no running instance, launch a new one
            pass

        try:
            if hasattr(win32_client, "DispatchEx"):
                created = win32_client.DispatchEx(self.prog_id)
            else:
                created = win32_client.Dispatch(self.prog_id)
        except Exception as exc:  # noqa: BLE001
            raise translate_com_error(exc, self.app_name, "COM 启动") from exc

        if created is None:
            raise EngiBridgeError(
                ErrorCode.ENGINE_FAILED,
                f"{self.app_name} COM 启动失败，未返回有效应用句柄。",
                hint=f"请确认本机已正确安装并激活 {self.app_name}。",
            )
        return created, True

    def _close_owned_app(self, app: Any) -> None:
        for method_name in self.quit_methods:
            fn = getattr(app, method_name, None)
            if callable(fn):
                with suppress(Exception):
                    fn()
                return

    def _uninitialize_com(self) -> None:
        if self._com_initialized and self._pythoncom is not None:
            try:
                self._pythoncom.CoUninitialize()
            finally:
                self._com_initialized = False

    def __enter__(self) -> Any:
        self._pythoncom = self._load_pythoncom()
        try:
            self._pythoncom.CoInitialize()
        except Exception as exc:  # noqa: BLE001
            raise translate_com_error(exc, self.app_name, "COM 初始化") from exc
        self._com_initialized = True

        try:
            app, started_new = self._acquire_app()
            self._app = app
            self._started_new = started_new
            if started_new and self._visible is not None:
                if hasattr(app, "Visible"):
                    with suppress(Exception):
                        app.Visible = self._visible
                if not self._visible and hasattr(app, "UserControl"):
                    with suppress(Exception):
                        app.UserControl = False
            return app
        except Exception:
            try:
                if self._app is not None and self._started_new:
                    self._close_owned_app(self._app)
            finally:
                self._app = None
                self._started_new = False
                self._uninitialize_com()
            raise

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            if self._app is not None and self._started_new:
                self._close_owned_app(self._app)
        finally:
            self._app = None
            self._started_new = False
            self._uninitialize_com()
