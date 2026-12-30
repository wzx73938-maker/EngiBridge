"""Write named, typed CGNS/HDF5 nodes and zone-local element sections."""

from __future__ import annotations

import json
from typing import Any

from engibridge.converters.cae.cgns_elements import MESHIO_TO_CGNS_TYPE, to_cgns
from engibridge.converters.cae.cgns_structured import check_structured_mesh
from engibridge.converters.cae.cgns_zones import ZoneInfo, split_zones
from engibridge.converters.cae.common import ensure_3d_points, import_h5py, import_numpy
from engibridge.core.errors import EngiBridgeError, ErrorCode


def _attributes(group: Any, name: str, label: str, kind: str) -> None:
    raw = name.encode("utf8")
    if not raw or len(raw) > 32 or b"\x00" in raw:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            f"CGNS 名称 {name} 为空或超出 32 字节，请缩短名称或改用 VTU。",
        )
    group.attrs.create("name", raw, dtype="S33")
    group.attrs.create("label", label.encode(), dtype="S33")
    group.attrs.create("type", kind.encode(), dtype="S3")


def _node(parent: Any, name: str, label: str, data: Any = None) -> Any:
    np = import_numpy()
    group = parent.create_group(name, track_order=True)
    group.attrs["flags"] = np.array([1], dtype="i4")
    kind = "MT"
    if data is not None:
        if isinstance(data, str):
            arr = np.frombuffer(data.encode("ascii"), dtype="i1")
            kind = "C1"
        else:
            arr = np.asarray(data)
            if arr.dtype.kind in "iu":
                if arr.dtype.kind == "u" and arr.size and int(arr.max()) > 2**63 - 1:
                    raise ValueError("CGNS integer is too large")
                kind = "I4" if arr.dtype.itemsize <= 4 and arr.dtype.kind == "i" else "I8"
                arr = arr.astype(kind.lower(), copy=False)
            elif arr.dtype.kind == "f" and arr.dtype.itemsize in (4, 8):
                kind = f"R{arr.dtype.itemsize}"
            else:
                raise ValueError(f"Unsupported CGNS dtype: {arr.dtype}")
        # Some native CGNS readers ship HDF5 without the deflate filter.
        group.create_dataset(" data", data=arr)
    _attributes(group, name, label, kind)
    return group


def _field(group: Any, name: str, data: Any, shape: tuple[int, ...] = ()) -> None:
    """CGNS FlowSolution arrays have one scalar per point or cell."""
    name = name.replace("/", "_")
    if data.ndim == 1:
        _node(group, name, "DataArray_t", data.reshape(shape) if shape else data)
        return
    columns = data.reshape(len(data), -1)
    if not columns.shape[1]:
        raise ValueError("Empty CGNS field")
    suffixes = "XYZ" if columns.shape[1] in (2, 3) else None
    names = []
    for i, values in enumerate(columns.T):
        key = name + (suffixes[i] if suffixes else f"_{i + 1}")
        _node(group, key, "DataArray_t", values.reshape(shape) if shape else values)
        names.append(key)
    group.attrs["EngiBridge:components:" + name] = json.dumps([names, data.shape[1:]])


def _write_fields(
    zone: Any, mesh: Any, indices: list[int], dim: int, shape: tuple[int, ...]
) -> None:
    np = import_numpy()
    if mesh.point_data:
        sol = _node(zone, "FlowSolution", "FlowSolution_t")
        _node(sol, "GridLocation", "GridLocation_t", "Vertex")
        for name, values in mesh.point_data.items():
            arr = np.asarray(values)
            if not arr.ndim or len(arr) != len(mesh.points) or arr.dtype.kind not in "iuf":
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, f"CGNS 节点场 {name} 的数据类型或长度不匹配。"
                )
            _field(sol, name, arr, shape)
    if not mesh.cell_data:
        return
    sol = _node(zone, "FlowSolution_CellCenter", "FlowSolution_t")
    _node(sol, "GridLocation", "GridLocation_t", "CellCenter")
    for name, chunks in mesh.cell_data.items():
        selected = (
            [np.asarray(chunks[i]) for i in indices] if len(chunks) == len(mesh.cells) else []
        )
        if not selected or any(
            not arr.ndim or arr.dtype.kind not in "iuf" or len(arr) != len(mesh.cells[i].data)
            for i, arr in zip(indices, selected, strict=True)
        ):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, f"CGNS 单元场 {name} 的数据类型或分块长度不匹配。"
            )
        boundary = [a for i, a in zip(indices, selected, strict=True) if mesh.cells[i].dim != dim]
        if boundary and not all(np.isnan(arr).all() for arr in boundary):
            # CGNS CellCenter excludes boundary elements. Keep their per-element data separate.
            group = zone.get("EngiBridgeBoundaryData")
            if group is None:
                group = _node(zone, "EngiBridgeBoundaryData", "UserDefinedData_t")
            _field(group, name, np.concatenate(boundary))
        primary = [a for i, a in zip(indices, selected, strict=True) if mesh.cells[i].dim == dim]
        _field(sol, name, np.concatenate(primary), tuple(n - 1 for n in shape))


def _write_zone(base: Any, info: ZoneInfo, mesh: Any, dim: int) -> None:
    np = import_numpy()
    pts = ensure_3d_points(mesh.points)
    indices = [i for i, b in enumerate(mesh.cells) if len(b.data)]
    if np.any(pts[:, info.physical_dim :] != 0):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "坐标超出原始区域维度，无法无损恢复 CGNS。"
        )
    if info.shape:
        check_structured_mesh(mesh, info.shape)
        size = np.asarray(info.shape[::-1], dtype="i8")
        sizes = np.array([size, size - 1, size * 0])
    else:
        count = sum(len(mesh.cells[i].data) for i in indices if mesh.cells[i].dim == dim)
        sizes = np.array([[len(pts)], [count], [0]], dtype="i8")
    zone = _node(base, info.name, "Zone_t", sizes)
    _node(zone, "ZoneType", "ZoneType_t", "Structured" if info.shape else "Unstructured")
    coords = _node(zone, "GridCoordinates", "GridCoordinates_t")
    for idx, axis in enumerate("XYZ"[: info.physical_dim]):
        _node(coords, "Coordinate" + axis, "DataArray_t", pts[:, idx].reshape(info.shape or (-1,)))
    if not info.shape:
        _write_sections(zone, mesh, indices)
    _write_fields(zone, mesh, indices, dim, info.shape)


def _write_sections(zone: Any, mesh: Any, indices: list[int]) -> None:
    np = import_numpy()
    start = 1
    for idx, i in enumerate(indices):
        block = mesh.cells[i]
        code, _ = MESHIO_TO_CGNS_TYPE[block.type]
        data = to_cgns(block.type, np.asarray(block.data, dtype=np.int64))
        title = "GridElements" if idx == 0 else f"GridElements_{idx}"
        section = _node(zone, title, "Elements_t", np.array([code, 0], dtype="i4"))
        _node(
            section,
            "ElementRange",
            "IndexRange_t",
            np.array([start, start + len(data) - 1], dtype="i8"),
        )
        _node(section, "ElementConnectivity", "DataArray_t", data.ravel() + 1)
        start += len(data)


def write_cgns(mesh: Any, out_path: Any) -> None:
    np = import_numpy()
    h5py = import_h5py()
    for block in mesh.cells:
        if len(block.data) and block.type not in MESHIO_TO_CGNS_TYPE:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, f"CGNS 暂不支持 {block.type} 单元，请改用 VTU。"
            )
    with h5py.File(out_path, "w", track_order=True) as hf:
        _attributes(hf, "HDF5 MotherNode", "Root Node of HDF5 File", "MT")
        hf[" format"] = np.frombuffer(b"IEEE_LITTLE_32\x00", dtype="i1")
        version = f"HDF5 Version {h5py.version.hdf5_version}".encode().ljust(33, b"\x00")
        hf[" hdf5version"] = np.frombuffer(version, dtype="i1")
        _node(hf, "CGNSLibraryVersion", "CGNSLibraryVersion_t", np.array([4.2], dtype="f4"))
        for info, zone in split_zones(mesh):
            dim = max(b.dim for b in zone.cells if len(b.data))
            dims = np.array([max(1, dim), info.physical_dim], dtype="i4")
            if dims[0] > dims[1]:
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "CGNS 单元维度超出物理维度。")
            if info.base not in hf:
                base = _node(hf, info.base, "CGNSBase_t", dims)
            else:
                base = hf[info.base]
                if base.attrs.get("label") != b"CGNSBase_t" or not np.array_equal(
                    base[" data"][:], dims
                ):
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED, "同一 CGNS Base 内的区域维度必须一致。"
                    )
            _write_zone(base, info, zone, dim)
