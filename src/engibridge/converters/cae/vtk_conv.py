"""VTK Legacy (.vtk) and VTU (.vtu) CAE mesh read/write converters on the @mesh hub."""

from __future__ import annotations

from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import read_meshio_artifact, write_meshio_artifact
from engibridge.converters.registry import register


@register
class VtkReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.vtk_read"
    source: ClassVar[str] = "vtk"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(
            src,
            ctx,
            file_format="vtk",
            source_format=self.source,
        )


@register
class VtkWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.vtk_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "vtk"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return write_meshio_artifact(
            src,
            ctx,
            file_format="vtk",
            suffix=".vtk",
            target_format=self.target,
        )


@register
class VtuReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.vtu_read"
    source: ClassVar[str] = "vtu"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(
            src,
            ctx,
            file_format="vtu",
            source_format=self.source,
        )


@register
class VtuWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.vtu_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "vtu"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return write_meshio_artifact(
            src,
            ctx,
            file_format="vtu",
            suffix=".vtu",
            target_format=self.target,
        )
