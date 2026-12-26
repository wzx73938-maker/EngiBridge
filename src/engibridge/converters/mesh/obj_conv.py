"""Wavefront OBJ mesh read/write converters on the @trimesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.mesh.common import export_trimesh_artifact, load_trimesh_artifact
from engibridge.converters.registry import register


@register
class ObjReadConverter(BaseConverter):
    id: ClassVar[str] = "mesh.obj_read"
    source: ClassVar[str] = "obj"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return load_trimesh_artifact(src, ctx, file_type="obj", source_format=self.source)


@register
class ObjWriteConverter(BaseConverter):
    id: ClassVar[str] = "mesh.obj_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "obj"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return export_trimesh_artifact(
            src,
            ctx,
            file_type="obj",
            suffix=".obj",
            target_format=self.target,
            single_mesh=False,
        )
