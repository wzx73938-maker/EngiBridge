"""GLB and glTF 2.0 mesh read/write converters on the @trimesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.mesh.common import (
    export_gltf_artifact,
    export_trimesh_artifact,
    load_trimesh_artifact,
)
from engibridge.converters.registry import register


@register
class GlbReadConverter(BaseConverter):
    id: ClassVar[str] = "mesh.glb_read"
    source: ClassVar[str] = "glb"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return load_trimesh_artifact(src, ctx, file_type="glb", source_format=self.source)


@register
class GlbWriteConverter(BaseConverter):
    id: ClassVar[str] = "mesh.glb_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "glb"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return export_trimesh_artifact(
            src,
            ctx,
            file_type="glb",
            suffix=".glb",
            target_format=self.target,
            single_mesh=False,
        )


@register
class GltfReadConverter(BaseConverter):
    id: ClassVar[str] = "mesh.gltf_read"
    source: ClassVar[str] = "gltf"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return load_trimesh_artifact(src, ctx, file_type="gltf", source_format=self.source)


@register
class GltfWriteConverter(BaseConverter):
    id: ClassVar[str] = "mesh.gltf_write"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "gltf"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return export_gltf_artifact(src, ctx)
