"""CGNS HDF5 mesh and flow solutions on the @mesh hub."""

from __future__ import annotations

import json
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.cgns_elements import CGNS_TYPE_TO_MESHIO, from_cgns
from engibridge.converters.cae.cgns_writer import write_cgns
from engibridge.converters.cae.cgns_zones import combine_zones
from engibridge.converters.cae.common import (
    import_h5py,
    import_meshio,
    import_numpy,
    validate_mesh,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _mixed_cells(grp: Any, conn: Any, count: int, first: int) -> list[tuple[int, str, Any]]:
    """Keep adjacent runs in solver order, including legacy files without offsets."""
    np = import_numpy()
    offsets = None
    if "ElementStartOffset" in grp:
        offsets = np.asarray(grp["ElementStartOffset"][" data"][()]).ravel()
        if offsets.dtype.kind not in "iu" or offsets.size != count + 1 or offsets[0] != 0:
            raise ValueError("Invalid CGNS mixed element offsets")
    result = []
    pos = run_start = 0
    for index in range(count):
        if pos >= conn.size or int(conn[pos]) not in CGNS_TYPE_TO_MESHIO:
            raise ValueError("Missing or unsupported CGNS mixed element")
        code = int(conn[pos])
        name, width = CGNS_TYPE_TO_MESHIO[code]
        pos += width + 1
        if pos > conn.size or (offsets is not None and offsets[index + 1] != pos):
            raise ValueError("Invalid CGNS mixed element size")
        if pos == conn.size or conn[pos] != code:
            rows = conn[run_start:pos].reshape(-1, width + 1)[:, 1:] - 1
            result.append((first + index + 1 - len(rows), name, from_cgns(name, rows)))
            run_start = pos
    if pos != conn.size:
        raise ValueError("Unexpected trailing CGNS mixed connectivity")
    return result


def _sections(zone_group: Any) -> list[tuple[str, Any]]:
    np = import_numpy()
    h5py = import_h5py()
    sections: list[tuple[int, str, Any]] = []
    for key in zone_group:
        grp = zone_group[key]
        if not isinstance(grp, h5py.Group):
            continue
        if "ElementRange" not in grp and "ElementConnectivity" not in grp:
            continue
        indices = grp["ElementRange"][" data"]
        connectivity = grp["ElementConnectivity"][" data"]
        if indices.dtype.kind not in "iu" or connectivity.dtype.kind not in "iu":
            raise ValueError("CGNS element numbers must be integers")
        rng = np.asarray(indices[()], dtype=np.int64).ravel()
        if rng.size != 2 or rng[0] < 1 or rng[1] < rng[0]:
            raise ValueError(f"Invalid CGNS element range in {key}")
        n_elems = int(rng[1] - rng[0] + 1)
        conn = np.asarray(connectivity[()], dtype=np.int64).ravel()

        cgns_code: int | None = None
        if " data" in grp:
            meta = np.asarray(grp[" data"][()]).ravel()
            if meta.dtype.kind not in "iu" or not meta.size:
                raise ValueError("CGNS element type must be an integer")
            cgns_code = int(meta[0])

        if cgns_code == 20:  # MIXED
            sections.extend(_mixed_cells(grp, conn, n_elems, int(rng[0])))
            continue
        if cgns_code in CGNS_TYPE_TO_MESHIO:
            ctype, npe = CGNS_TYPE_TO_MESHIO[cgns_code]
        elif cgns_code is None:
            npe = conn.size // n_elems
            fallback = {3: "triangle", 4: "tetra", 5: "pyramid", 6: "wedge", 8: "hexahedron"}
            ctype = fallback.get(npe, "")
        else:
            raise ValueError(f"Unsupported CGNS element code {cgns_code}")
        if not ctype or conn.size != n_elems * npe:
            raise ValueError(f"Invalid connectivity in section {key}")
        sections.append((int(rng[0]), ctype, from_cgns(ctype, conn.reshape((n_elems, npe)) - 1)))

    # HDF5 lexicographic group order diverges from solver order after section 9.
    sections.sort(key=lambda item: item[0])
    expected = 1
    for start, _, rows in sections:
        if expected != start:
            raise ValueError("CGNS element ranges overlap or contain gaps")
        expected += len(rows)
    cells = [(name, values) for _, name, values in sections]
    if not cells:
        raise ValueError("CGNS 文件未包含有效网格单元（ElementConnectivity）。")

    return cells


def _solution_groups(zone_group: Any) -> Any:
    np = import_numpy()
    h5py = import_h5py()
    for key in zone_group:
        grp = zone_group[key]
        if not isinstance(grp, h5py.Group):
            continue
        if "ElementRange" in grp or key == "GridCoordinates":
            continue
        # Detect CGNS FlowSolution_t group via GridLocation or numeric field children
        label = grp.attrs.get("label", b"")
        if isinstance(label, bytes):
            label = label.decode("ascii").strip("\x00 ")
        if label and label != "FlowSolution_t":
            continue
        is_solution = (
            label == "FlowSolution_t" or key.startswith("FlowSolution") or "GridLocation" in grp
        )
        if is_solution and ("PointList" in grp or "PointRange" in grp):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "CGNS 含局部或重排的物理场，请先导出按完整网格编号排列的场。",
            )
        loc_str = "Vertex"
        if "GridLocation" in grp and " data" in grp["GridLocation"]:
            raw_loc = np.asarray(grp["GridLocation"][" data"][()])
            if raw_loc.dtype.kind == "O":
                raw_loc = raw_loc.astype("S")
            if raw_loc.dtype.kind in "iu":
                raw_loc = raw_loc.astype(np.uint8)
            loc_str = raw_loc.tobytes().decode("ascii").strip("\x00 ")
        elif "cell" in key.lower():
            loc_str = "CellCenter"

        yield grp, loc_str, is_solution


def _field_arrays(group: Any) -> dict[str, Any]:
    np = import_numpy()
    h5py = import_h5py()
    fields = {
        key: np.asarray(node[" data"][()])
        for key, node in group.items()
        if isinstance(node, h5py.Group)
        and key != "GridLocation"
        and " data" in node
        and node.attrs.get("label", b"DataArray_t") in ("DataArray_t", b"DataArray_t")
    }
    prefix = "EngiBridge:components:"
    for tag, value in group.attrs.items():
        if tag.startswith(prefix):
            name = tag[len(prefix) :]
            keys, shape = json.loads(value)
            if name in fields or not keys or any(not isinstance(n, int) or n < 1 for n in shape):
                raise ValueError("Invalid CGNS component metadata")
            columns = [fields.pop(key) for key in keys]
            data = np.column_stack(columns)
            fields[name] = data.reshape(len(data), *shape)
    return fields


def _fields(
    zone_group: Any, points: Any, cells: Any, active: Any
) -> tuple[dict[str, Any], dict[str, list[Any]]]:
    np = import_numpy()
    n_pts = int(points.shape[0])
    block_lengths = [int(arr.shape[0]) for _, arr in cells]
    total_cells = sum(block_lengths)
    point_data: dict[str, Any] = {}
    cell_data: dict[str, list[Any]] = {}

    boundary = (
        _field_arrays(zone_group["EngiBridgeBoundaryData"])
        if "EngiBridgeBoundaryData" in zone_group
        else {}
    )
    active_count = int(active.sum())
    for grp, loc_str, is_solution in _solution_groups(zone_group):
        for field_name, farr in _field_arrays(grp).items():
            if loc_str.lower() == "cellcenter":
                if not farr.ndim or field_name in cell_data:
                    raise ValueError(f"Invalid or duplicate CGNS cell field: {field_name}")
                if field_name in boundary:
                    extra = boundary[field_name]
                    if (
                        len(farr) != active_count
                        or extra.shape != (total_cells - active_count, *farr.shape[1:])
                        or extra.dtype != farr.dtype
                    ):
                        raise ValueError("Invalid CGNS boundary values")
                    full = np.empty((total_cells, *farr.shape[1:]), dtype=farr.dtype)
                    full[active], full[~active] = farr, extra
                    farr = full
                elif len(farr) == active_count and len(farr) != total_cells:
                    if farr.dtype.kind not in "iuf" or (
                        farr.dtype.kind in "iu"
                        and not np.array_equal(farr.astype(float).astype(farr.dtype), farr)
                    ):
                        raise ValueError("Cannot pad CGNS field without losing precision")
                    expanded = np.full((total_cells, *farr.shape[1:]), np.nan)
                    expanded[active] = farr
                    farr = expanded
                if farr.shape[0] != total_cells:
                    raise ValueError(f"Invalid or duplicate CGNS cell field: {field_name}")
                splits = np.cumsum(block_lengths)[:-1]
                cell_data[str(field_name)] = [
                    np.ascontiguousarray(chunk) for chunk in np.split(farr, splits)
                ]
            elif loc_str.lower() == "vertex" and farr.ndim and farr.shape[0] == n_pts:
                if field_name in point_data:
                    raise ValueError(f"Duplicate CGNS vertex field: {field_name}")
                point_data[str(field_name)] = np.ascontiguousarray(farr)
            elif is_solution:
                raise ValueError(f"Unsupported location or size for CGNS field: {field_name}")

    if set(boundary) - cell_data.keys():
        raise ValueError("Orphan CGNS boundary field")
    return point_data, cell_data


def _read_zone(zone_group: Any) -> Any:
    np = import_numpy()
    meshio = import_meshio()
    if "ZoneType" in zone_group:
        raw = np.asarray(zone_group["ZoneType"][" data"][()])
        kind = raw.astype("i1") if raw.dtype.kind in "iu" else raw
        if kind.tobytes().strip(b"\0 ") != b"Unstructured":
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "CGNS 目前仅支持非结构化区域。")
    coords = zone_group["GridCoordinates"]
    x = np.asarray(coords["CoordinateX"][" data"][()], dtype=np.float64)
    y = np.asarray(coords["CoordinateY"][" data"][()], dtype=np.float64)
    z = (
        np.asarray(coords["CoordinateZ"][" data"][()], dtype=np.float64)
        if "CoordinateZ" in coords
        else np.zeros_like(x)
    )
    points = np.column_stack([x, y, z])

    if x.ndim != 1 or y.ndim != 1 or z.ndim != 1:
        raise ValueError("Expected one coordinate per unstructured node")
    cells = _sections(zone_group)
    mesh = meshio.Mesh(points, cells)
    dim = max(b.dim for b in mesh.cells)
    active = np.concatenate([np.full(len(b.data), b.dim == dim) for b in mesh.cells])
    if " data" in zone_group:
        size = np.asarray(zone_group[" data"][()]).ravel()
        if (
            size.dtype.kind not in "iu"
            or len(size) != 3
            or size[0] != len(points)
            or size[1] != active.sum()
        ):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "CGNS 区域声明的节点或单元数量与实际不符。"
            )
    mesh.point_data, mesh.cell_data = _fields(zone_group, points, cells, active)
    return mesh


def _read_cgns_hdf5(src_path: Any, ctx: ConversionContext) -> Any:
    h5py = import_h5py()
    with h5py.File(str(src_path), "r") as hf:
        bases = {}
        for name, base in hf.items():
            if not isinstance(base, h5py.Group):
                continue
            zones = {
                key: g
                for key, g in base.items()
                if isinstance(g, h5py.Group)
                and (
                    "GridCoordinates" in g
                    or "ZoneType" in g
                    or g.attrs.get("label") in ("Zone_t", b"Zone_t")
                )
            }
            if zones:
                bases[name] = zones
        if not bases:
            raise ValueError("Missing CGNS zones")
        if len(bases) > 1:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "CGNS 包含多个 Base，请分别导出各 Base。"
            )
        title, zones = bases.popitem()
        meshes = []
        for zone in zones.values():
            ctx.check_cancelled()
            meshes.append(_read_zone(zone))
        return combine_zones(title, list(zones), meshes)


@register
class CgnsReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.cgns_read"
    source: ClassVar[str] = "cgns"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:h5py")
    loss_note: ClassVar[str] = (
        "保留非结构化分区及完整节点和单元场，边界条件、接口关系和求解器设置不保留。"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 CGNS 文件不存在。")
        if src.path.stat().st_size == 0:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "源 CGNS 文件为空。")
        ctx.check_cancelled()
        ctx.report(0.15, "读取 CGNS 仿真网格中")
        try:
            mesh = _read_cgns_hdf5(src.path, ctx)
            validate_mesh(mesh)
            if len(mesh.points) == 0 or not any(len(b.data) > 0 for b in mesh.cells):
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "CGNS 文件不包含有效网格数据。")
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 CGNS 仿真网格文件。",
                hint="请确认文件为有效的 HDF5-CGNS 网格文件。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "CGNS 读取完成")
        return Artifact.memory(self.target, mesh, source_format=self.source)


@register
class CgnsWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.cgns_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "cgns"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:h5py")
    loss_note: ClassVar[str] = (
        "CGNS 分区往返建议用 VTU。节点集和单元集分组、边界条件及求解器配置不保留。"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        mesh = src.payload
        if mesh is None or not getattr(mesh, "cells", None):
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间仿真网格对象。")
        ctx.check_cancelled()
        out_path = ctx.output_path(".cgns")
        ctx.report(0.2, "正在写入 CGNS 仿真网格")
        try:
            validate_mesh(mesh)
            write_cgns(mesh, out_path)
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写入 CGNS 仿真网格失败。",
                details=str(exc),
            ) from exc

        ctx.report(1.0, "CGNS 写入完成")
        return Artifact.file(self.target, out_path)
