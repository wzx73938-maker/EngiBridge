"""3MF additive manufacturing mesh read/write converters on the @trimesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.mesh.common import export_trimesh_artifact, load_trimesh_artifact
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


@register
class ThreeMfReadConverter(BaseConverter):
    id: ClassVar[str] = "mesh.threemf_read"
    source: ClassVar[str] = "3mf"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh", "py:lxml")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        loaded = load_trimesh_artifact(src, ctx, file_type="3mf", source_format=self.source)
        scene = loaded.payload
        unit = str(scene.metadata.get("units", "millimeter")).strip().lower()
        scale = {
            "micron": 0.001,
            "millimeter": 1.0,
            "millimeters": 1.0,
            "centimeter": 10.0,
            "inch": 25.4,
            "foot": 304.8,
            "meter": 1000.0,
        }.get(unit)
        if scale is None:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, f"不支持的 3MF 长度单位：{unit}。")
        if scale != 1.0:
            # Scale geometry and instance translations together.
            scene = scene.scaled(scale)
        scene.units = "mm"
        scene.metadata["units"] = "mm"
        return Artifact.memory("@trimesh", scene, source_format=self.source, source_unit=unit)


@register
class ThreeMfWriteConverter(BaseConverter):
    id: ClassVar[str] = "mesh.threemf_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "3mf"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh", "py:lxml")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return export_trimesh_artifact(
            src,
            ctx,
            file_type="3mf",
            suffix=".3mf",
            target_format=self.target,
            single_mesh=False,
        )
