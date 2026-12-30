"""Read dense CGNS solutions, flattening structured axes in HDF5 storage order."""

from __future__ import annotations

import json
from typing import Any

from engibridge.converters.cae.common import import_h5py, import_numpy
from engibridge.core.errors import EngiBridgeError, ErrorCode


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
        elif not label and key == "FlowSolution_CellCenter":
            loc_str = "CellCenter"

        yield grp, loc_str, is_solution


def _field_arrays(group: Any, grid: tuple[int, ...] = ()) -> dict[str, Any]:
    np = import_numpy()
    h5py = import_h5py()
    fields = {
        key: np.asarray(node[" data"][()])
        for key, node in group.items()
        if isinstance(node, h5py.Group)
        and key not in ("GridLocation", "Rind")
        and " data" in node
        and node.attrs.get("label", b"DataArray_t") in ("DataArray_t", b"DataArray_t")
    }
    if grid:
        for k, values in fields.items():
            if values.shape != grid:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, f"CGNS 结构化场 {k} 的轴顺序或尺寸不匹配。"
                )
            fields[k] = values.ravel()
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


def read_fields(
    zone_group: Any, points: Any, cells: Any, active: Any, shape: tuple[int, ...]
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
        layout = tuple(n - 1 for n in shape) if loc_str.lower() == "cellcenter" else shape
        for field_name, farr in _field_arrays(grp, layout).items():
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
