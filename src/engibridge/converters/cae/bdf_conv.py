"""Nastran (.bdf / .nas) CAE mesh read/write converters on the @mesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import read_meshio_artifact, write_meshio_artifact
from engibridge.converters.registry import register


@register
class BdfReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.bdf_read"
    source: ClassVar[str] = "bdf"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(
            src,
            ctx,
            file_format="nastran",
            source_format=self.source,
        )


@register
class BdfWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.bdf_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "bdf"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = (
        "Nastran BDF 仅保留节点坐标与标准单元卡片，物理场数据与节点/单元分组不保留"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return write_meshio_artifact(
            src,
            ctx,
            file_format="nastran",
            suffix=".bdf",
            target_format=self.target,
            allow_stripped_fallback=True,
        )
