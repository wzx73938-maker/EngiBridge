"""ANSYS Fluent (.msh) CAE mesh read/write converters on the @mesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import read_meshio_artifact, write_meshio_artifact
from engibridge.converters.registry import register


@register
class FluentReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.fluent_read"
    source: ClassVar[str] = "msh_fluent"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(
            src,
            ctx,
            file_format="ansys",
            source_format=self.source,
        )


@register
class FluentWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.fluent_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "msh_fluent"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = "Fluent 网格仅保留几何与区域拓扑，物理场数据与节点/单元分组不保留"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return write_meshio_artifact(
            src,
            ctx,
            file_format="ansys",
            suffix=".msh",
            target_format=self.target,
            allow_stripped_fallback=True,
        )
