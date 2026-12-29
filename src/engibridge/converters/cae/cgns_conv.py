"""CGNS (.cgns) HDF5 CAE mesh read/write converters on the @mesh hub.

Supports all standard 2D/3D CGNS Elements_t cell types (TRI_3, QUAD_4, TETRA_4,
PYRA_5, PENTA_6, HEXA_8) rather than meshio's tetra-only CGNS subset.
"""

from __future__ import annotations

from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import (
    ensure_3d_points,
    import_h5py,
    import_meshio,
    import_numpy,
    validate_mesh,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

# Standard CGNS ElementType_t integer codes (CGNS SIDS)
_MESHIO_TO_CGNS_TYPE: dict[str, tuple[int, int]] = {
    "triangle": (5, 3),  # TRI_3
    "quad": (7, 4),  # QUAD_4
    "tetra": (10, 4),  # TETRA_4
    "pyramid": (12, 5),  # PYRA_5
    "wedge": (14, 6),  # PENTA_6
    "hexahedron": (17, 8),  # HEXA_8
}
_CGNS_TYPE_TO_MESHIO: dict[int, tuple[str, int]] = {
    code: (ctype, npe) for ctype, (code, npe) in _MESHIO_TO_CGNS_TYPE.items()
}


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
        if pos >= conn.size or int(conn[pos]) not in _CGNS_TYPE_TO_MESHIO:
            raise ValueError("Missing or unsupported CGNS mixed element")
        code = int(conn[pos])
        name, width = _CGNS_TYPE_TO_MESHIO[code]
        pos += width + 1
        if pos > conn.size or (offsets is not None and offsets[index + 1] != pos):
            raise ValueError("Invalid CGNS mixed element size")
        if pos == conn.size or conn[pos] != code:
            rows = conn[run_start:pos].reshape(-1, width + 1)[:, 1:] - 1
            result.append((first + index + 1 - len(rows), name, rows))
            run_start = pos
    if pos != conn.size:
        raise ValueError("Unexpected trailing CGNS mixed connectivity")
    return result


def _read_cgns_hdf5(src_path: Any) -> Any:
    np = import_numpy()
    h5py = import_h5py()
    meshio = import_meshio()

    with h5py.File(str(src_path), "r") as hf:
        zones = [
            zone
            for base in hf.values()
            if isinstance(base, h5py.Group)
            for zone in base.values()
            if isinstance(zone, h5py.Group) and "GridCoordinates" in zone
        ]
        if not zones:
            raise ValueError("CGNS 文件缺少包含 GridCoordinates 的 Zone 组。")
        if len(zones) > 1:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "CGNS 包含多个网格区域，请先分别导出各区域，以免遗漏网格和物理场。",
            )
        zone_group = zones[0]

        coords = zone_group["GridCoordinates"]
        x = np.asarray(coords["CoordinateX"][" data"][()], dtype=np.float64)
        y = np.asarray(coords["CoordinateY"][" data"][()], dtype=np.float64)
        z = (
            np.asarray(coords["CoordinateZ"][" data"][()], dtype=np.float64)
            if "CoordinateZ" in coords
            else np.zeros_like(x)
        )
        points = np.column_stack([x, y, z])

        sections: list[tuple[int, str, Any]] = []
        for key in zone_group:
            grp = zone_group[key]
            if not isinstance(grp, h5py.Group):
                continue
            if "ElementRange" not in grp or "ElementConnectivity" not in grp:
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
                if meta.size >= 1:
                    cgns_code = int(meta[0])

            if cgns_code == 20:  # MIXED
                sections.extend(_mixed_cells(grp, conn, n_elems, int(rng[0])))
                continue
            if cgns_code in _CGNS_TYPE_TO_MESHIO:
                ctype, npe = _CGNS_TYPE_TO_MESHIO[cgns_code]
            elif cgns_code is None:
                npe = conn.size // n_elems
                fallback = {3: "triangle", 4: "tetra", 5: "pyramid", 6: "wedge", 8: "hexahedron"}
                ctype = fallback.get(npe, "")
            else:
                raise ValueError(f"Unsupported CGNS element code {cgns_code}")
            if not ctype or conn.size != n_elems * npe:
                raise ValueError(f"Invalid connectivity in section {key}")
            sections.append((int(rng[0]), ctype, conn.reshape((n_elems, npe)) - 1))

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

        n_pts = int(points.shape[0])
        block_lengths = [int(arr.shape[0]) for _, arr in cells]
        total_cells = sum(block_lengths)
        point_data: dict[str, Any] = {}
        cell_data: dict[str, list[Any]] = {}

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

            for field_name in grp:
                if field_name in ("GridLocation", " data"):
                    continue
                fgrp = grp[field_name]
                if not isinstance(fgrp, h5py.Group) or " data" not in fgrp:
                    continue
                if fgrp.attrs.get("label", b"DataArray_t") not in ("DataArray_t", b"DataArray_t"):
                    continue
                farr = np.asarray(fgrp[" data"][()])
                if loc_str.lower() == "cellcenter":
                    if not farr.ndim or farr.shape[0] != total_cells or field_name in cell_data:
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

        return meshio.Mesh(
            points=points,
            cells=cells,
            point_data=point_data,
            cell_data=cell_data,
        )


def _write_cgns_hdf5(mesh: Any, out_path: Any) -> None:
    np = import_numpy()
    h5py = import_h5py()

    pts = ensure_3d_points(mesh.points)

    for block in mesh.cells:
        if len(block.data) and block.type not in _MESHIO_TO_CGNS_TYPE:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, f"CGNS 暂不支持 {block.type} 单元，请改用 VTU。"
            )
    supported_indices = [
        idx
        for idx, block in enumerate(mesh.cells)
        if block.type in _MESHIO_TO_CGNS_TYPE and len(block.data) > 0
    ]
    supported_blocks = [mesh.cells[i] for i in supported_indices]
    if not supported_blocks:
        raise ValueError("网格不包含 CGNS 支持的 2D/3D 单元类型。")

    with h5py.File(str(out_path), "w") as hf:
        base = hf.create_group("Base")
        zone = base.create_group("Zone1")
        coords = zone.create_group("GridCoordinates")
        for axis_idx, axis_name in enumerate(("CoordinateX", "CoordinateY", "CoordinateZ")):
            ax_grp = coords.create_group(axis_name)
            ax_grp.create_dataset(
                " data",
                data=np.ascontiguousarray(pts[:, axis_idx]),
                compression="gzip",
                compression_opts=4,
            )

        elem_start = 1
        for blk_idx, block in enumerate(supported_blocks):
            cgns_code, _ = _MESHIO_TO_CGNS_TYPE[block.type]
            arr = np.asarray(block.data, dtype=np.int64)
            n_elems = int(arr.shape[0])
            grp_name = "GridElements" if blk_idx == 0 else f"GridElements_{blk_idx}"
            elems = zone.create_group(grp_name)
            elems.create_dataset(" data", data=np.asarray([cgns_code, 0], dtype=np.int32))
            rnge = elems.create_group("ElementRange")
            rnge.create_dataset(
                " data",
                data=np.asarray([elem_start, elem_start + n_elems - 1], dtype=np.int64),
                compression="gzip",
                compression_opts=4,
            )
            conn = elems.create_group("ElementConnectivity")
            conn.create_dataset(
                " data",
                data=np.ascontiguousarray(arr.reshape(-1) + 1),
                compression="gzip",
                compression_opts=4,
            )
            elem_start += n_elems

        # Preserve node-centered physical fields in standard CGNS FlowSolution (Vertex)
        p_data = getattr(mesh, "point_data", None) or {}
        if p_data:
            sol = zone.create_group("FlowSolution")
            loc = sol.create_group("GridLocation")
            loc.create_dataset(
                " data",
                data=np.frombuffer(b"Vertex", dtype=np.int8),
            )
            for fname, farr_raw in p_data.items():
                farr = np.asarray(farr_raw)
                if not farr.ndim or farr.shape[0] != pts.shape[0] or farr.dtype.kind not in "iuf":
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED, f"CGNS 节点场 {fname} 的数据类型或长度不匹配。"
                    )
                fgrp = sol.create_group(str(fname).replace("/", "_"))
                fgrp.create_dataset(
                    " data",
                    data=np.ascontiguousarray(farr),
                    compression="gzip",
                    compression_opts=4,
                )

        # Preserve cell-centered physical fields in CGNS FlowSolution_CellCenter
        c_data = getattr(mesh, "cell_data", None) or {}
        if c_data:
            valid_cfields: dict[str, Any] = {}
            for fname, chunks in c_data.items():
                selected = (
                    [np.asarray(chunks[i]) for i in supported_indices]
                    if len(chunks) == len(mesh.cells)
                    else []
                )
                if not selected or any(
                    not arr.ndim or arr.dtype.kind not in "iuf" or len(arr) != len(block.data)
                    for arr, block in zip(selected, supported_blocks, strict=True)
                ):
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED,
                        f"CGNS 单元场 {fname} 的数据类型或分块长度不匹配。",
                    )
                key = str(fname).replace("/", "_")
                if key in valid_cfields:
                    raise ValueError(f"Duplicate CGNS field after normalization: {key}")
                valid_cfields[key] = np.concatenate(selected, axis=0)
            if valid_cfields:
                csol = zone.create_group("FlowSolution_CellCenter")
                cloc = csol.create_group("GridLocation")
                cloc.create_dataset(
                    " data",
                    data=np.frombuffer(b"CellCenter", dtype=np.int8),
                )
                for fname, farr in valid_cfields.items():
                    fgrp = csol.create_group(fname)
                    fgrp.create_dataset(
                        " data",
                        data=np.ascontiguousarray(farr),
                        compression="gzip",
                        compression_opts=4,
                    )


@register
class CgnsReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.cgns_read"
    source: ClassVar[str] = "cgns"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:h5py")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 CGNS 文件不存在。")
        if src.path.stat().st_size == 0:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "源 CGNS 文件为空。")
        ctx.check_cancelled()
        ctx.report(0.15, "读取 CGNS 仿真网格中")
        try:
            mesh = _read_cgns_hdf5(src.path)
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
        "CGNS 保留节点与单元物理场及标准体/面单元，节点集/单元集分组与非标准高阶单元不保留"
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
            _write_cgns_hdf5(mesh, out_path)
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
