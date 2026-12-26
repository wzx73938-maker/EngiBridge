"""Salome MED (.med) CAE mesh read/write converters on the @mesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import read_meshio_artifact, write_meshio_artifact
from engibridge.converters.registry import register


@register
class MedReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.med_read"
    source: ClassVar[str] = "med"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:h5py")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(
            src,
            ctx,
            file_format="med",
            source_format=self.source,
            require_h5py=True,
        )


@register
class MedWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.med_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "med"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:h5py")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return write_meshio_artifact(
            src,
            ctx,
            file_format="med",
            suffix=".med",
            target_format=self.target,
            require_h5py=True,
        )
