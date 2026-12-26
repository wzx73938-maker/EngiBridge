"""Lightweight mock converters for testing multi-hop routes without heavy libraries."""

from __future__ import annotations

import time
from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


@register
class MockStepReadConverter(BaseConverter):
    id: ClassVar[str] = "mock.step_read"
    source: ClassVar[str] = "step"
    target: ClassVar[str] = "@shape"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ctx.check_cancelled()
        ctx.report(0.5, "读取模拟 STEP 实体")
        data = src.path.read_bytes() if src.path else b"STEP"
        ctx.report(1.0, "读取完成")
        return Artifact.memory(self.target, {"bytes": data})


@register
class MockShapeTessellateConverter(BaseConverter):
    id: ClassVar[str] = "mock.shape_tessellate"
    source: ClassVar[str] = "@shape"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    loss_note: ClassVar[str] = "实体曲面离散为三角面片（模拟精度 0.1 mm）"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ctx.check_cancelled()
        delay = float(ctx.options.get("delay_s", 0.0))
        if delay > 0:
            deadline = time.monotonic() + delay
            while time.monotonic() < deadline:
                ctx.check_cancelled()
                time.sleep(0.02)
        ctx.report(0.6, "正在离散化曲面")
        ctx.report(1.0, "离散完成")
        return Artifact.memory(self.target, {"faces": 12, "src": src.payload})


@register
class MockGlbWriteConverter(BaseConverter):
    id: ClassVar[str] = "mock.glb_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "glb"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ctx.check_cancelled()
        if ctx.options.get("force_fail"):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "模拟几何转换失败。",
                hint="请检查模拟参数。",
            )
        out = ctx.output_path(".glb")
        out.write_bytes(b"glTF\x02\x00\x00\x00mock-glb-payload")
        ctx.report(1.0, "已写出 GLB 文件")
        return Artifact.file(self.target, out)


@register
class MockStlWriteConverter(BaseConverter):
    id: ClassVar[str] = "mock.stl_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "stl"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    loss_note: ClassVar[str] = "STL 格式不保留单位与颜色信息"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ctx.check_cancelled()
        out = ctx.output_path(".stl")
        out.write_text("solid mock\nendsolid mock\n", encoding="utf-8")
        ctx.report(1.0, "已写出 STL 文件")
        return Artifact.file(self.target, out)


@register
class MockSwExportStepConverter(BaseConverter):
    id: ClassVar[str] = "mock.sw_export_step"
    source: ClassVar[str] = "sldprt"
    target: ClassVar[str] = "step"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("app:solidworks",)

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        ctx.check_cancelled()
        out = ctx.output_path(".step")
        out.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")
        ctx.report(1.0, "SOLIDWORKS 导出 STEP 完成")
        return Artifact.file(self.target, out)
