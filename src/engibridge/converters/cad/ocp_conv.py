"""OpenCASCADE (OCP) B-Rep converters for STEP, IGES, and BREP on the @shape hub."""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


@dataclass(slots=True)
class ShapeBundle:
    """In-memory B-Rep container carried through the ``@shape`` hub."""

    shape: Any
    units: str = "mm"
    meta: dict[str, Any] = field(default_factory=dict)


def extract_shape(payload: Any) -> Any:
    """Extract an OpenCASCADE ``TopoDS_Shape`` from a ``ShapeBundle`` or raw payload."""
    if isinstance(payload, ShapeBundle):
        return payload.shape
    return payload


def _ensure_non_null_shape(shape: Any, label: str) -> None:
    if shape is None:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"无法从 {label} 中提取有效实体几何。",
            hint="请确认文件包含有效三维实体或曲面。",
        )
    is_null = getattr(shape, "IsNull", None)
    if callable(is_null) and bool(is_null()):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"{label} 不包含有效三维实体几何（空形状）。",
            hint="请确认文件未损坏且包含实体/曲面拓扑。",
        )


@register
class StepReadConverter(BaseConverter):
    id: ClassVar[str] = "cad.step_read"
    source: ClassVar[str] = "step"
    target: ClassVar[str] = "@shape"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:OCP",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ifselect_mod: Any = importlib.import_module("OCP.IFSelect")
        step_mod: Any = importlib.import_module("OCP.STEPControl")
        IFSelect_RetDone = ifselect_mod.IFSelect_RetDone
        STEPControl_Reader = step_mod.STEPControl_Reader

        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 STEP 文件不存在。")
        ctx.check_cancelled()
        ctx.report(0.15, "读取 STEP 实体几何中")
        try:
            reader = STEPControl_Reader()
            status = reader.ReadFile(str(src.path))
            if status != IFSelect_RetDone:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "无法解析 STEP 文件，文件可能已损坏或语法不兼容。",
                    hint="请确认文件符合 ISO-10303-21 (AP203/AP214/AP242) 标准。",
                    details=f"STEPControl_Reader.ReadFile returned {status}",
                )
            ctx.check_cancelled()
            reader.TransferRoots()
            shape = reader.OneShape()
            _ensure_non_null_shape(shape, "STEP 文件")
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "读取 STEP 文件失败。",
                hint="请检查 STEP 文件是否在原 CAD 软件中可正常打开。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "STEP 读取完成")
        bundle = ShapeBundle(
            shape=shape,
            units="mm",
            meta={"source_format": self.source, "source_path": str(src.path)},
        )
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class StepWriteConverter(BaseConverter):
    id: ClassVar[str] = "cad.step_write"
    source: ClassVar[str] = "@shape"
    target: ClassVar[str] = "step"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:OCP",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ifselect_mod: Any = importlib.import_module("OCP.IFSelect")
        step_mod: Any = importlib.import_module("OCP.STEPControl")
        IFSelect_RetDone = ifselect_mod.IFSelect_RetDone
        STEPControl_AsIs = step_mod.STEPControl_AsIs
        STEPControl_Writer = step_mod.STEPControl_Writer

        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间实体几何对象。")
        ctx.check_cancelled()
        shape = extract_shape(src.payload)
        _ensure_non_null_shape(shape, "实体几何对象")

        out_path = ctx.output_path(".step")
        ctx.report(0.2, "正在写出 STEP AP242 文件")
        try:
            writer = STEPControl_Writer()
            writer.Transfer(shape, STEPControl_AsIs)
            ctx.check_cancelled()
            status = writer.Write(str(out_path))
            if status != IFSelect_RetDone:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "写出 STEP 文件失败。",
                    details=f"STEPControl_Writer.Write returned {status}",
                )
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写出 STEP 文件时发生几何内核错误。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "STEP 写出完成")
        return Artifact.file(self.target, out_path)


@register
class IgesReadConverter(BaseConverter):
    id: ClassVar[str] = "cad.iges_read"
    source: ClassVar[str] = "iges"
    target: ClassVar[str] = "@shape"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:OCP",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ifselect_mod: Any = importlib.import_module("OCP.IFSelect")
        iges_mod: Any = importlib.import_module("OCP.IGESControl")
        IFSelect_RetDone = ifselect_mod.IFSelect_RetDone
        IGESControl_Reader = iges_mod.IGESControl_Reader

        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 IGES 文件不存在。")
        ctx.check_cancelled()
        ctx.report(0.15, "读取 IGES 实体几何中")
        try:
            reader = IGESControl_Reader()
            status = reader.ReadFile(str(src.path))
            if status != IFSelect_RetDone:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "无法解析 IGES 文件，文件可能已损坏或格式无效。",
                    hint="请确认文件为标准 IGES (.igs/.iges) 格式。",
                    details=f"IGESControl_Reader.ReadFile returned {status}",
                )
            ctx.check_cancelled()
            reader.TransferRoots()
            shape = reader.OneShape()
            _ensure_non_null_shape(shape, "IGES 文件")
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "读取 IGES 文件失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "IGES 读取完成")
        bundle = ShapeBundle(
            shape=shape,
            units="mm",
            meta={"source_format": self.source, "source_path": str(src.path)},
        )
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class IgesWriteConverter(BaseConverter):
    id: ClassVar[str] = "cad.iges_write"
    source: ClassVar[str] = "@shape"
    target: ClassVar[str] = "iges"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:OCP",)
    loss_note: ClassVar[str] = "IGES 不保留部分装配层级与颜色元数据"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        iges_mod: Any = importlib.import_module("OCP.IGESControl")
        IGESControl_Controller = iges_mod.IGESControl_Controller
        IGESControl_Writer = iges_mod.IGESControl_Writer

        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间实体几何对象。")
        ctx.check_cancelled()
        shape = extract_shape(src.payload)
        _ensure_non_null_shape(shape, "实体几何对象")

        out_path = ctx.output_path(".iges")
        ctx.report(0.2, "正在写出 IGES 文件")
        try:
            IGESControl_Controller.Init_s()
            writer = IGESControl_Writer()
            writer.AddShape(shape)
            writer.ComputeModel()
            ctx.check_cancelled()
            ok = writer.Write(str(out_path))
            if not ok:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "写出 IGES 文件失败。",
                )
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写出 IGES 文件时发生几何内核错误。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "IGES 写出完成")
        return Artifact.file(self.target, out_path)


@register
class BrepReadConverter(BaseConverter):
    id: ClassVar[str] = "cad.brep_read"
    source: ClassVar[str] = "brep"
    target: ClassVar[str] = "@shape"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:OCP",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        brep_mod: Any = importlib.import_module("OCP.BRep")
        brep_tools_mod: Any = importlib.import_module("OCP.BRepTools")
        topods_mod: Any = importlib.import_module("OCP.TopoDS")
        BRep_Builder = brep_mod.BRep_Builder
        BRepTools = brep_tools_mod.BRepTools
        TopoDS_Shape = topods_mod.TopoDS_Shape

        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 BREP 文件不存在。")
        ctx.check_cancelled()
        ctx.report(0.15, "读取 OpenCASCADE BREP 拓扑中")
        try:
            shape = TopoDS_Shape()
            builder = BRep_Builder()
            ok = BRepTools.Read_s(shape, str(src.path), builder)
            if not ok:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "无法解析 OpenCASCADE BREP 文件。",
                    hint="请确认文件为有效的 OpenCASCADE BREP 格式。",
                )
            _ensure_non_null_shape(shape, "BREP 文件")
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "读取 BREP 文件失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "BREP 读取完成")
        bundle = ShapeBundle(
            shape=shape,
            units="mm",
            meta={"source_format": self.source, "source_path": str(src.path)},
        )
        return Artifact.memory(self.target, bundle, source_format=self.source)


@register
class BrepWriteConverter(BaseConverter):
    id: ClassVar[str] = "cad.brep_write"
    source: ClassVar[str] = "@shape"
    target: ClassVar[str] = "brep"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:OCP",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        brep_tools_mod: Any = importlib.import_module("OCP.BRepTools")
        BRepTools = brep_tools_mod.BRepTools

        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间实体几何对象。")
        ctx.check_cancelled()
        shape = extract_shape(src.payload)
        _ensure_non_null_shape(shape, "实体几何对象")

        out_path = ctx.output_path(".brep")
        ctx.report(0.2, "正在写出 OpenCASCADE BREP 文件")
        try:
            ok = BRepTools.Write_s(shape, str(out_path))
            if not ok:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    "写出 BREP 文件失败。",
                )
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写出 BREP 文件时发生几何内核错误。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "BREP 写出完成")
        return Artifact.file(self.target, out_path)
