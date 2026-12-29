"""Abaqus (.inp) CAE mesh read/write converters on the @mesh hub."""

from __future__ import annotations

from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import (
    clone_mesh_shallow,
    import_numpy,
    read_meshio_artifact,
    write_meshio_artifact,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _merge_element_sets(mesh: Any) -> Any:
    """Give meshio one ELSET per name to avoid losing earlier blocks on INP re-read."""
    np = import_numpy()
    prepared = clone_mesh_shallow(mesh)
    for name, parts in prepared.cell_sets.items():
        if not parts:
            parts = [None] * len(prepared.cells)
        if len(parts) != len(prepared.cells):
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "INP 单元集合与单元块数量不匹配。")
        ids = []
        offset = 0
        for block, members in zip(prepared.cells, parts, strict=True):
            if members is not None and len(members):
                idx = np.asarray(members)
                if (
                    idx.ndim != 1
                    or idx.dtype.kind not in "iu"
                    or idx.min() < 0
                    or idx.max() >= len(block.data)
                ):
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED, "INP 集合包含无效的单元编号。"
                    )
                ids.append(idx.astype(np.int64) + offset)
            offset += len(block.data)
        # meshio offsets each block by preceding cells. Supply global indices
        # to its zero-offset first section, keeping the original mesh untouched.
        prepared.cell_sets[name] = [np.concatenate(ids) if ids else []] + [[] for _ in parts[1:]]
    return prepared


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
        if src.payload is not None:
            for name in (*src.payload.point_sets, *src.payload.cell_sets):
                if not name.strip() or any(ch in name for ch in "\r\n,"):
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED, "INP 集合名称不能为空或包含换行符、逗号。"
                    )
        if src.payload is not None and src.payload.cell_sets:
            src = Artifact.memory("@mesh", _merge_element_sets(src.payload))
        return write_meshio_artifact(
            src,
            ctx,
            file_format="abaqus",
            suffix=".inp",
            target_format=self.target,
            allow_stripped_fallback=not (
                src.payload is not None and (src.payload.cell_sets or src.payload.point_sets)
            ),
        )
