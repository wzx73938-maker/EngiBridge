"""PyWebView desktop window host, native file drop bridge, and CLI entry point."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engibridge.api.events import EventBus
from engibridge.api.server import ServerHandle, create_app
from engibridge.core.output import resolve_output_dir
from engibridge.core.safety import cleanup_stale_temp_jobs
from engibridge.logging_setup import setup_logging
from engibridge.settings import VALID_CLOSE_BEHAVIORS, load_settings
from engibridge.tray import TrayController

logger = logging.getLogger(__name__)


def open_directory_in_file_manager(path: Path) -> None:
    """Open a directory in the native OS file manager."""
    resolved = path.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.Popen(["explorer", str(resolved)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(resolved)])
    else:
        subprocess.Popen(["xdg-open", str(resolved)])


class NativeApi:
    """Desktop js_api surface exposed to the PyWebView2 window."""

    def __init__(
        self,
        *,
        event_bus: EventBus | None = None,
        get_close_behavior: Callable[[], str] | None = None,
        tray: Any = None,
        jobs: Any = None,
        on_shutdown: Callable[[], None] | None = None,
    ) -> None:
        self._window: Any = None
        self._maximized = False
        self._minimized = False
        self._allow_destroy = False
        self._quitting = False
        self._lock = threading.Lock()
        self._event_bus = event_bus
        self._get_close_behavior = get_close_behavior
        self._tray = tray
        self._jobs = jobs
        self._on_shutdown = on_shutdown

    @property
    def allow_destroy(self) -> bool:
        return self._allow_destroy

    def attach(self, window: Any) -> None:
        self._window = window
        events = getattr(window, "events", None)
        if events is None:
            return
        with contextlib.suppress(Exception):
            if hasattr(events, "minimized"):
                events.minimized += self._on_window_minimized
            if hasattr(events, "maximized"):
                events.maximized += self._on_window_maximized
            if hasattr(events, "restored"):
                events.restored += self._on_window_restored

    def attach_tray(self, tray: Any) -> None:
        self._tray = tray

    def _on_window_minimized(self) -> None:
        self._minimized = True

    def _on_window_maximized(self) -> None:
        self._minimized = False
        self._maximized = True

    def _on_window_restored(self) -> None:
        self._minimized = False
        self._maximized = False

    def _resolve_close_behavior(self) -> str:
        if self._get_close_behavior is not None:
            with contextlib.suppress(Exception):
                val = str(self._get_close_behavior()).strip()
                if val in VALID_CLOSE_BEHAVIORS:
                    return val
            return "ask"
        return "ask" if self._event_bus is not None else "exit"

    def minimize(self) -> None:
        if self._window is not None:
            self._window.minimize()
            self._minimized = True

    def toggle_maximize(self) -> None:
        if self._window is None:
            return
        if self._maximized:
            self._window.restore()
            self._maximized = False
        else:
            self._window.maximize()
            self._maximized = True
        self._minimized = False

    def request_close(self) -> str:
        """Handle a close request according to live ``close_behavior`` setting."""
        behavior = self._resolve_close_behavior()
        if behavior == "tray":
            self.minimize_to_tray()
            return "tray"
        if behavior == "exit":
            self.quit_app()
            return "exit"
        if self._event_bus is not None:
            self._event_bus.emit("window.close_requested", {})
        return "ask"

    def close(self) -> str:
        """Backwards-compatible alias delegating to ``request_close()``."""
        return self.request_close()

    def minimize_to_tray(self) -> None:
        """Hide the desktop window cleanly without stopping the API server or tray."""
        if self._window is not None:
            with contextlib.suppress(Exception):
                self._window.hide()

    def show_window(self) -> None:
        """Show and restore the desktop window to the foreground."""
        if self._window is None:
            return
        with contextlib.suppress(Exception):
            self._window.show()
        if self._minimized or bool(getattr(self._window, "minimized", False)):
            with contextlib.suppress(Exception):
                self._window.restore()
            self._minimized = False

    def quit_app(self) -> None:
        """Shut down active jobs, stop system tray, and destroy the window cleanly."""
        with self._lock:
            self._allow_destroy = True
            if self._quitting:
                return
            self._quitting = True

        shutdown_all = getattr(self._jobs, "shutdown_all", None)
        if callable(shutdown_all):
            with contextlib.suppress(Exception):
                shutdown_all()

        if self._on_shutdown is not None:
            with contextlib.suppress(Exception):
                self._on_shutdown()

        if self._tray is not None:
            with contextlib.suppress(Exception):
                self._tray.stop()

        if self._window is not None:
            with contextlib.suppress(Exception):
                self._window.destroy()

    def on_closing(self) -> bool:
        """PyWebView ``window.events.closing`` callback.

        Returns ``True`` to allow window destruction, or ``False`` to cancel closing.
        """
        if self._allow_destroy:
            return True
        action = self.request_close()
        return action == "exit" or self._allow_destroy

    def open_file_dialog(self, multiple: bool = True) -> list[str]:
        if self._window is None:
            return []
        import webview

        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=bool(multiple),
        )
        if not result:
            return []
        return [str(p) for p in result]

    def choose_output_dir(self) -> str | None:
        if self._window is None:
            return None
        import webview

        result = self._window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=False)
        if not result:
            return None
        return str(result[0])


def bind_close_interception(window: Any, native_api: NativeApi) -> Callable[[], bool]:
    """Attach close-interception handler to ``window.events.closing``."""
    handler = native_api.on_closing
    events = getattr(window, "events", None)
    if events is not None and hasattr(events, "closing"):
        events.closing += handler
    return handler


def show_webview2_missing_dialog(detail: str = "") -> None:
    """Display a native Windows dialog when Edge WebView2 Runtime is missing."""
    msg = (
        "EngiBridge 需要 Microsoft Edge WebView2 运行时才能打开桌面窗口。\n\n"
        "请访问以下页面下载并安装 Evergreen Standalone Installer：\n"
        "https://developer.microsoft.com/microsoft-edge/webview2/\n"
    )
    if detail:
        msg += f"\n技术详情：{detail}"
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(0, msg, "EngiBridge — 缺少 WebView2 运行时", 0x10)
    else:
        logger.error(msg)


def extract_dropped_paths(event: dict[str, Any]) -> list[str]:
    """Extract full OS paths from a pywebview 5/6 DOM drop event payload."""
    dt = event.get("dataTransfer")
    if not isinstance(dt, dict):
        return []
    files = dt.get("files")
    if not isinstance(files, list):
        return []
    paths: list[str] = []
    for item in files:
        if isinstance(item, dict):
            full = item.get("pywebviewFullPath")
            if isinstance(full, str) and full.strip():
                paths.append(full.strip())
    return paths


def bind_drop_events(window: Any, bus: EventBus) -> None:
    """Attach pywebview DOM drag/drop listeners that emit full paths onto EventBus."""
    doc_events = window.dom.document.events

    def _on_drop(event: dict[str, Any]) -> None:
        paths = extract_dropped_paths(event)
        if paths:
            bus.emit("file.dropped", {"paths": paths})

    def _prevent(_event: dict[str, Any]) -> None:
        pass

    doc_events.dragenter += _prevent
    doc_events.dragover += _prevent
    doc_events.drop += _on_drop


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="engibridge", description="EngiBridge desktop converter")
    parser.add_argument("--dev", action="store_true", help="Load Vite dev server (localhost:5173)")
    parser.add_argument("--mock", action="store_true", help="Use mock converters")
    parser.add_argument(
        "--browser",
        action="store_true",
        help="Run local FastAPI server only without opening PyWebView window",
    )
    parser.add_argument("--port", type=int, default=0, help="Bind port (0 = random free port)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = load_settings(dev=args.dev or None, mock=args.mock or None)
    setup_logging(debug=settings.dev)
    cleanup_stale_temp_jobs()

    env_token = os.environ.get("ENGIBRIDGE_TOKEN") or None
    app, runtime = create_app(
        settings=settings,
        token=env_token,
        serve_static=not settings.dev,
    )
    handle = ServerHandle(app, runtime, port=args.port)
    handle.start()
    logger.info("EngiBridge API running at %s", handle.base_url)

    tray: TrayController | None = None
    try:
        if args.browser:
            if sys.stdout is not None:
                print(f"ENGIBRIDGE_URL={handle.launch_url}", flush=True)
            stop_flag = False

            def _handle_sig(_signum: int, _frame: Any) -> None:
                nonlocal stop_flag
                stop_flag = True

            signal.signal(signal.SIGINT, _handle_sig)
            signal.signal(signal.SIGTERM, _handle_sig)
            while not stop_flag:
                time.sleep(0.2)
            return 0

        import webview

        native_api = NativeApi(
            event_bus=runtime.event_bus,
            get_close_behavior=lambda: runtime.settings.close_behavior,
            jobs=runtime.jobs,
        )
        target_url = (
            f"http://127.0.0.1:5173/?api={handle.base_url}&token={runtime.token}"
            if settings.dev
            else handle.launch_url
        )
        window = webview.create_window(
            "EngiBridge",
            target_url,
            width=1180,
            height=760,
            min_size=(960, 640),
            frameless=True,
            easy_drag=False,
            background_color="#0A0C0F",
            js_api=native_api,
        )
        native_api.attach(window)
        bind_close_interception(window, native_api)

        def _open_default_output_dir() -> None:
            out_dir = resolve_output_dir(runtime.settings)
            open_directory_in_file_manager(out_dir)

        tray = TrayController(
            on_show=native_api.show_window,
            on_open_output=_open_default_output_dir,
            on_quit=native_api.quit_app,
        )
        native_api.attach_tray(tray)

        def _on_webview_started(win: Any) -> None:
            tray.start()
            bind_drop_events(win, runtime.event_bus)

        try:
            webview.start(
                _on_webview_started,
                args=(window,),
                gui="edgechromium" if sys.platform == "win32" else None,
                debug=settings.dev,
            )
        except Exception as exc:  # noqa: BLE001
            err_text = str(exc)
            if "webview2" in err_text.lower() or "edgechromium" in err_text.lower():
                show_webview2_missing_dialog(err_text)
                return 2
            raise
        return 0
    finally:
        if tray is not None:
            tray.stop()
        shutdown_all = getattr(runtime.jobs, "shutdown_all", None)
        if callable(shutdown_all):
            with contextlib.suppress(Exception):
                shutdown_all()
        handle.stop()
