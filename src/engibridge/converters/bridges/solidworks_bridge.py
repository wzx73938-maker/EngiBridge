"""SOLIDWORKS COM bridge converters for SLDPRT, SLDASM, and SLDDRW."""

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
from engibridge.engines.com_session import (
    ComAppSession,
    com_byref_i4,
    com_null_dispatch,
    com_variant_int,
    is_real_com_object,
    translate_com_error,
)

_SW_DOC_PART = 1
_SW_DOC_ASSEMBLY = 2
_SW_DOC_DRAWING = 3

_SW_OPEN_DOC_SILENT = 1
_SW_OPEN_DOC_READONLY = 2
_SW_SAVE_AS_SILENT = 1

SessionFactory = Callable[[], AbstractContextManager[Any]]


def _default_sw_session() -> ComAppSession:
    return ComAppSession(
        "SldWorks.Application",
        app_name="SOLIDWORKS",
        quit_methods=("ExitApp", "Quit"),
    )


def _unpack_model(raw: Any) -> Any:
    if isinstance(raw, tuple) and raw:
        return raw[0]
    return raw


def _unpack_bool(raw: Any) -> bool:
    if isinstance(raw, tuple) and raw:
        return bool(raw[0])
    return bool(raw)


def _extract_doc_title(model: Any, fallback: str) -> str:
    raw = getattr(model, "GetTitle", None)
    if callable(raw):
        with suppress(Exception):
            val = str(raw())
            if val:
                return val
    elif isinstance(raw, str) and raw:
        return raw
    return fallback


class _SolidWorksBridgeBase(BaseConverter):
    isolation: ClassVar[Isolation] = Isolation.COM
    requires: ClassVar[tuple[str, ...]] = ("app:solidworks",)
    timeout_s: ClassVar[float] = 600.0

    _sw_doc_type: ClassVar[int]
    _target_suffix: ClassVar[str]

    def __init__(self, *, session_factory: SessionFactory | None = None) -> None:
        self._session_factory: SessionFactory = session_factory or _default_sw_session

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 SOLIDWORKS 文件不存在。")
        ctx.check_cancelled()

        src_abs = str(src.path.resolve())
        out_path = ctx.output_path(self._target_suffix)
        out_abs = str(out_path.resolve())

        ctx.report(0.1, "连接本机 SOLIDWORKS COM 服务")
        try:
            with self._session_factory() as app:
                ctx.check_cancelled()
                ctx.report(0.3, "正在 SOLIDWORKS 中静默只读打开源文档")
                use_variant = is_real_com_object(app)
                open_err = com_byref_i4(0) if use_variant else 0
                open_warn = com_byref_i4(0) if use_variant else 0
                opened = app.OpenDoc6(
                    src_abs,
                    self._sw_doc_type,
                    _SW_OPEN_DOC_SILENT | _SW_OPEN_DOC_READONLY,
                    "",
                    open_err,
                    open_warn,
                )
                model = _unpack_model(opened)
                if model is None:
                    err_code = com_variant_int(open_err)
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        "SOLIDWORKS 无法打开源文件。",
                        hint="请确认文件版本不高于本机 SOLIDWORKS 版本且未损坏。",
                        details=f"OpenDoc6 error={err_code}, warn={com_variant_int(open_warn)}",
                    )

                doc_title = _extract_doc_title(model, src.path.name)
                try:
                    ctx.check_cancelled()
                    ctx.report(0.65, f"正在导出为 {self.target.upper()}")
                    extension = getattr(model, "Extension", None)
                    save_err = com_byref_i4(0) if use_variant else 0
                    save_warn = com_byref_i4(0) if use_variant else 0
                    null_disp = com_null_dispatch() if use_variant else None

                    if extension is not None and callable(getattr(extension, "SaveAs3", None)):
                        saved = extension.SaveAs3(
                            out_abs,
                            0,
                            _SW_SAVE_AS_SILENT,
                            null_disp,
                            null_disp,
                            save_err,
                            save_warn,
                        )
                    elif callable(getattr(model, "SaveAs4", None)):
                        saved = model.SaveAs4(out_abs, 0, _SW_SAVE_AS_SILENT, save_err, save_warn)
                    else:
                        saved = model.SaveAs(out_abs)
                    if not _unpack_bool(saved):
                        raise EngiBridgeError(
                            ErrorCode.CONVERSION_FAILED,
                            f"SOLIDWORKS 导出 {self.target.upper()} 失败。",
                            hint="请检查文档是否包含有效几何体、是否存在重建错误或受保护视图。",
                            details=(
                                f"SaveAs error={com_variant_int(save_err)}, "
                                f"warn={com_variant_int(save_warn)}"
                            ),
                        )
                finally:
                    close_doc = getattr(app, "CloseDoc", None)
                    if callable(close_doc):
                        with suppress(Exception):
                            close_doc(doc_title)
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise translate_com_error(exc, "SOLIDWORKS", f"导出 {self.target.upper()}") from exc

        if not out_path.is_file() or out_path.stat().st_size == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"SOLIDWORKS 未生成有效的 {self.target.upper()} 输出文件。",
            )

        ctx.report(1.0, "SOLIDWORKS 导出完成")
        return Artifact.file(self.target, out_path)


@register
class SwSldprtToStlConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_sldprt_to_stl"
    source: ClassVar[str] = "sldprt"
    target: ClassVar[str] = "stl"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    loss_note: ClassVar[str] = "由 SOLIDWORKS 直接三角化导出为 STL 网格，参数化特征树不保留"
    _sw_doc_type: ClassVar[int] = _SW_DOC_PART
    _target_suffix: ClassVar[str] = ".stl"


@register
class SwSldasmToStlConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_sldasm_to_stl"
    source: ClassVar[str] = "sldasm"
    target: ClassVar[str] = "stl"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    loss_note: ClassVar[str] = "由 SOLIDWORKS 直接三角化导出装配体为 STL 网格，配合关系不保留"
    _sw_doc_type: ClassVar[int] = _SW_DOC_ASSEMBLY
    _target_suffix: ClassVar[str] = ".stl"


@register
class SwSldprtToStepConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_sldprt_to_step"
    source: ClassVar[str] = "sldprt"
    target: ClassVar[str] = "step"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _sw_doc_type: ClassVar[int] = _SW_DOC_PART
    _target_suffix: ClassVar[str] = ".step"


@register
class SwSldasmToStepConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_sldasm_to_step"
    source: ClassVar[str] = "sldasm"
    target: ClassVar[str] = "step"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _sw_doc_type: ClassVar[int] = _SW_DOC_ASSEMBLY
    _target_suffix: ClassVar[str] = ".step"


@register
class SwSldprtToIgesConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_sldprt_to_iges"
    source: ClassVar[str] = "sldprt"
    target: ClassVar[str] = "iges"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "由 SOLIDWORKS 导出为 IGES 通用曲面/实体，参数化特征树不保留"
    _sw_doc_type: ClassVar[int] = _SW_DOC_PART
    _target_suffix: ClassVar[str] = ".igs"


@register
class SwSldasmToIgesConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_sldasm_to_iges"
    source: ClassVar[str] = "sldasm"
    target: ClassVar[str] = "iges"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "由 SOLIDWORKS 导出装配体为 IGES，参数化特征树与配合关系不保留"
    _sw_doc_type: ClassVar[int] = _SW_DOC_ASSEMBLY
    _target_suffix: ClassVar[str] = ".igs"


@register
class SwSldprtToXtConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_sldprt_to_xt"
    source: ClassVar[str] = "sldprt"
    target: ClassVar[str] = "x_t"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _sw_doc_type: ClassVar[int] = _SW_DOC_PART
    _target_suffix: ClassVar[str] = ".x_t"


@register
class SwSldasmToXtConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_sldasm_to_xt"
    source: ClassVar[str] = "sldasm"
    target: ClassVar[str] = "x_t"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _sw_doc_type: ClassVar[int] = _SW_DOC_ASSEMBLY
    _target_suffix: ClassVar[str] = ".x_t"


@register
class SwSlddrwToPdfConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_slddrw_to_pdf"
    source: ClassVar[str] = "slddrw"
    target: ClassVar[str] = "pdf"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "工程图导出为只读矢量 PDF"
    _sw_doc_type: ClassVar[int] = _SW_DOC_DRAWING
    _target_suffix: ClassVar[str] = ".pdf"


@register
class SwSlddrwToDxfConverter(_SolidWorksBridgeBase):
    id: ClassVar[str] = "bridges.sw_slddrw_to_dxf"
    source: ClassVar[str] = "slddrw"
    target: ClassVar[str] = "dxf"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "SOLIDWORKS 工程图导出为二维 DXF"
    _sw_doc_type: ClassVar[int] = _SW_DOC_DRAWING
    _target_suffix: ClassVar[str] = ".dxf"
