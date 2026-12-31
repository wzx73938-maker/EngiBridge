"""Reversible set membership for VTK and VTU, which have no native node or cell sets."""

from __future__ import annotations

from typing import Any

from engibridge.core.errors import EngiBridgeError, ErrorCode

MARKER = b"<!-- EngiBridge sets v1 -->"
_FIELD = "EngiBridge:FIELD:"
_NODE = "EngiBridge:NSET:"
_CELL = "EngiBridge:ELSET:"


def encode_sets(mesh: Any) -> None:
    """Replace sets on the writer's private copy with independent scalar masks."""
    import numpy as np

    def mask(ids: Any, size: int) -> Any:
        values = np.zeros(size, dtype=np.uint8)
        if ids is None:
            return values
        idx = np.asarray(ids)
        if idx.size:
            if idx.ndim != 1 or idx.dtype.kind not in "iu" or idx.min() < 0 or idx.max() >= size:
                raise ValueError("网格集合包含无效的成员编号。")
            values[idx] = 1
        return values

    def escape(fields: dict[str, Any]) -> dict[str, Any]:
        return {(_FIELD + k if k.startswith("EngiBridge:") else k): v for k, v in fields.items()}

    mesh.point_data = escape(mesh.point_data)
    mesh.cell_data = escape(mesh.cell_data)
    for name, indices in mesh.point_sets.items():
        mesh.point_data[_NODE + name] = mask(indices, len(mesh.points))
    for name, parts in mesh.cell_sets.items():
        if not parts:
            parts = [None] * len(mesh.cells)
        mesh.cell_data[_CELL + name] = [
            mask(ids, len(block.data)) for ids, block in zip(parts, mesh.cells, strict=True)
        ]
    mesh.point_sets.clear()
    mesh.cell_sets.clear()


def decode_sets(mesh: Any) -> None:
    """Restore only masks from explicitly marked files, leaving ordinary VTK data alone."""
    import numpy as np

    def members(values: Any) -> Any:
        if values.ndim != 1 or values.dtype != np.uint8 or values.max(initial=0) > 1:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "VTK/VTU 集合标记必须是 0 或 1。")
        return np.flatnonzero(values)

    for prefix, fields, groups in (
        (_NODE, mesh.point_data, mesh.point_sets),
        (_CELL, mesh.cell_data, mesh.cell_sets),
    ):
        for key in list(fields):
            if key.startswith(prefix):
                name = key[len(prefix) :]
                values = fields.pop(key)
                groups[name] = members(values) if prefix == _NODE else [members(v) for v in values]
        for key in sorted(fields, key=len):
            if key.startswith(_FIELD):
                fields[key[len(_FIELD) :]] = fields.pop(key)
