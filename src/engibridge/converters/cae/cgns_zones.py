"""Reversible unstructured CGNS partitioning on the flat mesh hub."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any, NamedTuple
from urllib.parse import quote, unquote

from engibridge.converters.cae.common import import_meshio, import_numpy, validate_mesh
from engibridge.core.errors import EngiBridgeError, ErrorCode

_PREFIX = "EngiBridge:CGNS:"


class ZoneInfo(NamedTuple):
    base: str
    name: str
    physical_dim: int = 3
    shape: tuple[int, ...] = ()


def _invalid(reason: str) -> EngiBridgeError:
    return EngiBridgeError(ErrorCode.CONVERSION_FAILED, f"CGNS 区域数据异常，{reason}。")


def _merge_fields(
    meshes: list[Any], *, points: bool, missing: dict[str, list[int]]
) -> dict[str, Any]:
    np = import_numpy()
    groups = [m.point_data if points else m.cell_data for m in meshes]
    result = {}
    for name in sorted(set().union(*(group.keys() for group in groups))):
        if name.startswith(_PREFIX):
            raise _invalid("原始场名与分区标记冲突")
        values = [g[name] if points else g[name][0] for g in groups if name in g]
        shape = values[0].shape[1:]
        if any(arr.shape[1:] != shape or arr.dtype.kind not in "iuf" for arr in values):
            raise _invalid(f"场 {name} 在各区的分量不一致或类型不支持")
        absent = [i for i, g in enumerate(groups) if name not in g]
        if absent:
            missing[name] = absent
        dtype = np.result_type(*(v.dtype for v in values), *([np.float64] if absent else []))
        chunks: list[Any] = []
        for group, mesh in zip(groups, meshes, strict=True):
            if name not in group:
                lengths = [len(mesh.points)] if points else [len(b.data) for b in mesh.cells]
                chunks.extend(np.full((n, *shape), np.nan, dtype=dtype) for n in lengths)
                continue
            for data in [group[name]] if points else group[name]:
                arr = np.asarray(data, dtype=dtype)
                if (
                    data.dtype.kind in "iu"
                    and dtype.kind == "f"
                    and not np.array_equal(arr.astype(data.dtype), data)
                ):
                    raise _invalid(f"场 {name} 合并会损失整数精度")
                chunks.append(arr)
        result[name] = np.concatenate(chunks) if points else chunks
    return result


def combine_zones(zones: list[ZoneInfo], meshes: list[Any]) -> Any:
    """Keep distinct coincident interface vertices and validate zone-local indices first."""
    np = import_numpy()
    for mesh in meshes:
        validate_mesh(mesh)
    if zones == [ZoneInfo("Base", "Zone1")]:
        return meshes[0]
    point_missing: dict[str, list[int]] = {}
    cell_missing: dict[str, list[int]] = {}
    points = _merge_fields(meshes, points=True, missing=point_missing)
    cells = _merge_fields(meshes, points=False, missing=cell_missing)
    # VTU stores array names, but drops meshio.field_data and may coalesce blocks.
    encoded = json.dumps([zones, point_missing, cell_missing], separators=(",", ":"))
    marker = _PREFIX + "v2:" + quote(encoded, safe="[],{}:")
    blocks = []
    point_ids = []
    cell_ids = []
    offset = 0
    for i, m in enumerate(meshes, 1):
        point_ids.append(np.full(len(m.points), i, dtype=np.int32))
        for b in m.cells:
            blocks.append((b.type, b.data + offset))
            cell_ids.append(np.full(len(b.data), i, dtype=np.int32))
        offset += len(m.points)
    points[marker] = np.concatenate(point_ids)
    cells[marker] = cell_ids
    return import_meshio().Mesh(
        np.concatenate([m.points for m in meshes]), blocks, point_data=points, cell_data=cells
    )


def _ids(raw: Any, size: int, count: int) -> Any:
    np = import_numpy()
    v = np.asarray(raw)
    # MSH represents all NodeData / ElementData values as doubles.
    if (
        v.shape != (size,)
        or v.dtype.kind not in "iuf"
        or not np.all((v >= 1) & (v <= count))
        or (v.dtype.kind == "f" and np.any(v != np.floor(v)))
    ):
        raise _invalid("区域编号无效")
    return v


def _fields_for_zone(
    fields: dict[str, Any], missing: dict[str, list[int]], zone: int, *, points: bool
) -> dict[str, Any]:
    np = import_numpy()
    for name, absent in missing.items():
        if zone in absent:
            data = fields.pop(name)
            if not all(np.isnan(v).all() for v in ([data] if points else data)):
                raise _invalid(f"原本缺失的场 {name} 已被修改，不能丢弃新值")
    return fields


def _groups(ids: Any) -> Iterator[tuple[int, Any]]:
    """Group once per block, preserving local row order even after renumbering."""
    np = import_numpy()
    if not len(ids):
        return
    order = np.argsort(ids, kind="stable")
    ordered = ids[order]
    for rows in np.split(order, np.flatnonzero(ordered[1:] != ordered[:-1]) + 1):
        yield int(ids[rows[0]]) - 1, rows


def _extract(
    mesh: Any,
    marker: str,
    names: list[ZoneInfo],
    pm: dict[str, list[int]],
    cm: dict[str, list[int]],
) -> Iterator[tuple[ZoneInfo, Any]]:
    np = import_numpy()
    point_ids = _ids(mesh.point_data[marker], len(mesh.points), len(names))
    cell_ids = mesh.cell_data[marker]
    by_zone = dict(_groups(point_ids))
    sections: list[list[tuple[int, Any]]] = [[] for _ in names]
    for j, (block, raw) in enumerate(zip(mesh.cells, cell_ids, strict=True)):
        for zone, rows in _groups(_ids(raw, len(block.data), len(names))):
            sections[zone].append((j, rows))
    local = np.empty(len(point_ids), dtype=np.int64)
    for i, name in enumerate(names):
        if i not in by_zone or not sections[i]:
            raise _invalid(f"{name.base}/{name.name} 缺少节点或单元")
        selected = by_zone[i]
        local[selected] = np.arange(len(selected))
        pd = {k: v[selected] for k, v in mesh.point_data.items() if k != marker}
        cd: dict[str, list[Any]] = {k: [] for k in mesh.cell_data if k != marker}
        blocks = []
        for j, rows in sections[i]:
            block = mesh.cells[j]
            nodes = block.data[rows]
            if not np.all(point_ids[nodes] == i + 1):
                raise _invalid(f"{name.base}/{name.name} 存在跨区单元连接")
            blocks.append((block.type, local[nodes]))
            for field in cd:
                cd[field].append(mesh.cell_data[field][j][rows])
        yield (
            name,
            import_meshio().Mesh(
                mesh.points[selected],
                blocks,
                point_data=_fields_for_zone(pd, pm, i, points=True),
                cell_data=_fields_for_zone(cd, cm, i, points=False),
            ),
        )


def split_zones(mesh: Any) -> Iterator[tuple[ZoneInfo, Any]]:
    markers = {k for k in (*mesh.point_data, *mesh.cell_data) if k.startswith(_PREFIX)}
    if not markers:
        return iter([(ZoneInfo("Base", "Zone1"), mesh)])
    marker = markers.pop()
    if markers or marker not in mesh.point_data or marker not in mesh.cell_data:
        raise _invalid("点与单元区域标记缺失或不一致")
    version, _, encoded = marker[len(_PREFIX) :].partition(":")
    meta = json.loads(unquote(encoded))
    if version == "v1":
        base, names, pm, cm = meta
        zones = [ZoneInfo(base, name) for name in names]
    elif version == "v2":
        entries, pm, cm = meta
        zones = [ZoneInfo(base, name, dim, tuple(shape)) for base, name, dim, shape in entries]
    else:
        raise _invalid("未知的区域标记版本")
    if not zones or len(set((z.base, z.name) for z in zones)) != len(zones):
        raise _invalid("区域名缺失或重复")
    for z in zones:
        if any(
            not isinstance(s, str)
            or not s
            or s in (".", "..")
            or "/" in s
            or "\x00" in s
            or s.startswith(" ")
            for s in (z.base, z.name)
        ):
            raise _invalid("无效的 Base 或区域名")
        if (
            type(z.physical_dim) is not int
            or not 1 <= z.physical_dim <= 3
            or len(z.shape) > z.physical_dim
            or any(type(n) is not int or n < 2 for n in z.shape)
        ):
            raise _invalid("无效的区域维度")
    if not isinstance(pm, dict) or not isinstance(cm, dict):
        raise _invalid("区域场表损坏")
    return _extract(mesh, marker, zones, pm, cm)
