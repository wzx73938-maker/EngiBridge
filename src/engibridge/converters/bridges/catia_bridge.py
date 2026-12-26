"""CATIA V5 COM bridge converters for CATPart and CATProduct."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from typing import Any, ClassVar

from engibridge.converters.base import (
    Artifact,
    BaseConverter,
    ConversionContext,
    Fidelity,
    Isolation,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.engines.com_session import ComAppSession, translate_com_error

SessionFactory = Callable[[], AbstractContextManager[Any]]


def _default_catia_session() -> ComAppSession:
    return ComAppSession(
        "CATIA.Application",
        app_name="CATIA V5",
        quit_methods=("Quit",),
    )


class _CatiaBridgeBase(BaseConverter):
    isolation: ClassVar[Isolation] = Isolation.COM
    requires: ClassVar[tuple[str, ...]] = ("app:catia",)
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    timeout_s: ClassVar[float] = 600.0

    def __init__(self, *, session_factory: SessionFactory | None = None) -> None:
        self._session_factory: SessionFactory = session_factory or _default_catia_session

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 CATIA 文件不存在。")
        ctx.check_cancelled()

        src_abs = str(src.path.resolve())
        out_path = ctx.output_path(".step")
        out_abs = str(out_path.resolve())

        ctx.report(0.1, "连接本机 CATIA V5 COM 服务")
        try:
            with self._session_factory() as app:
                ctx.check_cancelled()
                prev_alerts: Any = None
                has_alerts = hasattr(app, "DisplayFileAlerts")
                if has_alerts:
                    try:
                        prev_alerts = app.DisplayFileAlerts
                        app.DisplayFileAlerts = False
                    except Exception:  # noqa: BLE001
                        has_alerts = False

                doc: Any = None
                try:
                    ctx.report(0.3, "正在 CATIA V5 中打开源模型")
                    doc = app.Documents.Open(src_abs)
                    if doc is None:
                        raise EngiBridgeError(
                            ErrorCode.CONVERSION_FAILED,
                            "CATIA V5 无法打开源文件。",
                            hint="请确认文件版本与本机 CATIA V5 兼容且未损坏。",
                        )
                    ctx.check_cancelled()
                    ctx.report(0.65, "正在导出 STEP 文件")
                    doc.ExportData(out_abs, "stp")
                finally:
                    if doc is not None:
                        close_fn = getattr(doc, "Close", None)
                        if callable(close_fn):
                            with suppress(Exception):
                                close_fn()
                    if has_alerts:
                        with suppress(Exception):
                            app.DisplayFileAlerts = prev_alerts
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise translate_com_error(exc, "CATIA V5", "导出 STEP") from exc

        if not out_path.is_file() or out_path.stat().st_size == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "CATIA V5 未生成有效的 STEP 输出文件。",
            )

        ctx.report(1.0, "CATIA V5 导出完成")
        return Artifact.file(self.target, out_path)


@register
class CatiaCatpartToStepConverter(_CatiaBridgeBase):
    id: ClassVar[str] = "bridges.catia_catpart_to_step"
    source: ClassVar[str] = "catpart"
    target: ClassVar[str] = "step"


@register
class CatiaCatproductToStepConverter(_CatiaBridgeBase):
    id: ClassVar[str] = "bridges.catia_catproduct_to_step"
    source: ClassVar[str] = "catproduct"
    target: ClassVar[str] = "step"
