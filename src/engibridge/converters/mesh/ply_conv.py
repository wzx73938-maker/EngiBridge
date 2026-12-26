"""PLY mesh/point-cloud read/write converters on the @trimesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.mesh.common import export_trimesh_artifact, load_trimesh_artifact
from engibridge.converters.registry import register


@register
class PlyReadConverter(BaseConverter):
    id: ClassVar[str] = "mesh.ply_read"
    source: ClassVar[str] = "ply"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return load_trimesh_artifact(src, ctx, file_type="ply", source_format=self.source)


@register
class PlyWriteConverter(BaseConverter):
    id: ClassVar[str] = "mesh.ply_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "ply"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return export_trimesh_artifact(
            src,
            ctx,
            file_type="ply",
            suffix=".ply",
            target_format=self.target,
            single_mesh=True,
            require_faces=False,
            allow_point_cloud=True,
        )
