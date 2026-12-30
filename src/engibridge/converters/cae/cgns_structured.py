"""CGNS structured grids on the mesh hub, with i varying fastest."""

from __future__ import annotations

from math import prod
from sys import maxsize
from typing import Any

from engibridge.converters.cae.common import import_numpy
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _invalid(message: str) -> EngiBridgeError:
    return EngiBridgeError(ErrorCode.CONVERSION_FAILED, f"CGNS 结构化网格{message}。")


def _layout(shape: tuple[int, ...]) -> tuple[str, int, tuple[int, ...]]:
    """Return meshio cell type, count and offsets from the low-index corner."""
    if not 1 <= len(shape) <= 3 or any(type(n) is not int or n < 2 for n in shape):
        raise _invalid("节点维度无效")
    count = prod(n - 1 for n in shape)
    if count > maxsize // (8 * (2 ** len(shape))):
        raise _invalid("超出可寻址范围")
    if len(shape) == 1:
        return "line", count, (0, 1)
    ni = shape[-1]
    face = (0, 1, ni + 1, ni)
    if len(shape) == 2:
        return "quad", count, face
    plane = ni * shape[-2]
    return "hexahedron", count, face + tuple(plane + c for c in face)


def structured_shape(zone: Any) -> tuple[int, ...]:
    """Validate ZoneSize and Cartesian arrays before expanding implicit cells."""
    np = import_numpy()
    try:
        size = zone[" data"]
        if (
            size.ndim != 2
            or size.shape[0] != 3
            or size.shape[1] not in (1, 2, 3)
            or size.dtype.kind not in "iu"
        ):
            raise _invalid("区域尺寸表不合法")
        vertices, cells, boundary = size[()]
        shape = tuple(int(n) for n in vertices[::-1])
        _layout(shape)
        if np.any(cells != vertices - 1) or boundary.any():
            raise _invalid("单元数或边界节点数与节点维度不符")
        coords = zone["GridCoordinates"]
        for i, axis in enumerate("XYZ"):
            key = "Coordinate" + axis
            if i < len(shape) or key in coords:
                data = coords[key][" data"]
                if data.shape != shape or data.dtype.kind not in "iuf":
                    raise _invalid(f"{key} 坐标维度或数据类型不正确")
        for group in zone.values():
            if hasattr(group, "keys") and "Rind" in group:
                rind = group["Rind"][" data"]
                if rind.size != 2 * len(shape) or rind.dtype.kind not in "iu" or np.any(rind[()]):
                    raise _invalid("含无效或非零 Rind，请先移除虚拟层")
    except (KeyError, TypeError, AttributeError, OSError, ValueError) as exc:
        raise _invalid("缺少区域尺寸、坐标或有效的虚拟层信息") from exc
    return shape


def _rows(shape: tuple[int, ...], start: int, stop: int, offsets: tuple[int, ...]) -> Any:
    np = import_numpy()
    # Insert one gap per row and one row per plane in the implicit vertex numbering.
    ids = np.arange(start, stop, dtype=np.int64)
    if len(shape) > 1:
        row = ids // (shape[-1] - 1)
        ids += row
        if len(shape) == 3:
            ids += (row // (shape[-2] - 1)) * shape[-1]
    return ids[:, None] + offsets


_CHUNK = 65536


def structured_cells(shape: tuple[int, ...]) -> tuple[str, Any]:
    """Expand IJK cells in bounded batches without a full coordinate index grid."""
    np = import_numpy()
    kind, count, offsets = _layout(shape)
    cells = np.empty((count, len(offsets)), dtype=np.int64)
    for start in range(0, count, _CHUNK):
        stop = min(start + _CHUNK, count)
        cells[start:stop] = _rows(shape, start, stop, offsets)
    return kind, cells


def check_structured_mesh(mesh: Any, shape: tuple[int, ...]) -> None:
    """Compare every row before replacing explicit topology with a structured shape."""
    np = import_numpy()
    kind, count, offsets = _layout(shape)
    if len(mesh.points) != prod(shape):
        raise _invalid("节点数已改变")
    pos = 0
    for block in mesh.cells:
        nodes = np.asarray(block.data)
        if (
            block.type != kind
            or nodes.ndim != 2
            or nodes.shape[1] != len(offsets)
            or nodes.dtype.kind not in "iu"
        ):
            raise _invalid("单元类型或连接表已改变")
        if pos + len(nodes) > count:
            raise _invalid("单元数超出区域尺寸")
        for start in range(0, len(nodes), _CHUNK):
            chunk = nodes[start : start + _CHUNK]
            if not np.array_equal(chunk, _rows(shape, pos, pos + len(chunk), offsets)):
                raise _invalid("单元连接或顺序已改变，不能恢复原结构")
            pos += len(chunk)
    if pos != count:
        raise _invalid("单元数与区域尺寸不匹配")
