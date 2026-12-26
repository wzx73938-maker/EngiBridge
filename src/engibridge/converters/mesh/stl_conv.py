"""STL mesh read/write converters on the @trimesh hub."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.mesh.common import export_trimesh_artifact, load_trimesh_artifact
from engibridge.converters.registry import register


class StlWriteOptions(BaseModel):
    """STL serialization options (Binary default vs ASCII text)."""

    stl_ascii: bool = False


@register
class StlReadConverter(BaseConverter):
    id: ClassVar[str] = "mesh.stl_read"
    source: ClassVar[str] = "stl"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return load_trimesh_artifact(
            src,
            ctx,
            file_type="stl",
            source_format=self.source,
            weld_vertices=True,
        )


@register
class StlWriteConverter(BaseConverter):
    id: ClassVar[str] = "mesh.stl_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "stl"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = "STL 不保存单位和材质，二进制 STL 使用单精度坐标。"
    options_model: ClassVar[type[BaseModel] | None] = StlWriteOptions

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        stl_ascii = bool(ctx.options.get("stl_ascii", False))
        return export_trimesh_artifact(
            src,
            ctx,
            file_type="stl_ascii" if stl_ascii else "stl",
            suffix=".stl",
            target_format=self.target,
            single_mesh=True,
            require_faces=True,
        )
