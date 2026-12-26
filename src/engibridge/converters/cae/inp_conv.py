"""Abaqus (.inp) CAE mesh read/write converters on the @mesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import read_meshio_artifact, write_meshio_artifact
from engibridge.converters.registry import register


@register
class InpReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.inp_read"
    source: ClassVar[str] = "inp"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(
            src,
            ctx,
            file_format="abaqus",
            source_format=self.source,
        )


@register
class InpWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.inp_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "inp"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = (
        "Abaqus INP 保留网格拓扑与节点/单元集合，物理场数据（point_data/cell_data）不保留"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return write_meshio_artifact(
            src,
            ctx,
            file_format="abaqus",
            suffix=".inp",
            target_format=self.target,
            allow_stripped_fallback=True,
        )
