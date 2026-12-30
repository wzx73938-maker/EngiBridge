"""CGNS HDF5 mesh and flow solutions on the @mesh hub."""

from __future__ import annotations

from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.cgns_elements import CGNS_TYPE_TO_MESHIO, from_cgns
from engibridge.converters.cae.cgns_fields import read_fields
from engibridge.converters.cae.cgns_structured import structured_cells, structured_shape
from engibridge.converters.cae.cgns_writer import write_cgns
from engibridge.converters.cae.cgns_zones import ZoneInfo, combine_zones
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


def _read_zone(zone: Any) -> tuple[Any, tuple[int, ...], int]:
    np = import_numpy()
    shape: tuple[int, ...] = ()
    if "ZoneType" in zone:
        raw = np.asarray(zone["ZoneType"][" data"][()])
        buf = raw.astype("i1") if raw.dtype.kind in "iu" else raw.astype("S")
        kind = buf.tobytes().strip(b"\0 ")
        if kind == b"Structured":
            shape = structured_shape(zone)
        elif kind != b"Unstructured":
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "无法识别 CGNS 区域类型。")
    coords = zone["GridCoordinates"]
    arrays: list[Any] = []
    for i, axis in enumerate("XYZ"):
        name = "Coordinate" + axis
        if name in coords:
            arr = np.asarray(coords[name][" data"][()], dtype=np.float64)
            if len(arrays) != i or (not shape and arr.ndim != 1):
                raise ValueError("Invalid Cartesian coordinate axes")
            arrays.append(arr.ravel())
    if not arrays:
        raise ValueError("Missing Cartesian coordinates")
    physical = len(arrays)
    points = np.column_stack([*arrays, *[np.zeros_like(arrays[0])] * (3 - physical)])
    if shape and any("ElementConnectivity" in g for g in zone.values() if hasattr(g, "keys")):
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED, "结构化区域含额外显式单元，请分开导出，避免漏掉边界。"
        )
    cells = [structured_cells(shape)] if shape else _sections(zone)
    mesh = import_meshio().Mesh(points, cells)
    dim = max(b.dim for b in mesh.cells)
    active = np.concatenate([np.full(len(b.data), b.dim == dim) for b in mesh.cells])
    if not shape and " data" in zone:
        size = np.asarray(zone[" data"][()]).ravel()
        if (
            size.dtype.kind not in "iu"
            or len(size) != 3
            or size[0] != len(points)
            or size[1] != active.sum()
        ):
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, "CGNS 区域声明的节点或单元数量与实际不符。"
            )
    mesh.point_data, mesh.cell_data = read_fields(zone, points, cells, active, shape)
    return mesh, shape, physical


def _read_cgns_hdf5(src_path: Any, ctx: ConversionContext) -> Any:
    h5py = import_h5py()
    info = []
    meshes = []
    with h5py.File(str(src_path), "r") as hf:
        for title, base in hf.items():
            if not isinstance(base, h5py.Group):
                continue
            dims = None
            for name, zone in base.items():
                if not isinstance(zone, h5py.Group) or not (
                    "GridCoordinates" in zone
                    or "ZoneType" in zone
                    or zone.attrs.get("label") in ("Zone_t", b"Zone_t")
                ):
                    continue
                ctx.check_cancelled()
                mesh, shape, physical = _read_zone(zone)
                dim = max(1, max(b.dim for b in mesh.cells))
                if dims is None:
                    dims = (dim, physical)
                    if " data" in base:
                        declared = base[" data"]
                        if declared.dtype.kind not in "iu" or tuple(declared[()].ravel()) != dims:
                            raise EngiBridgeError(
                                ErrorCode.CONVERSION_FAILED,
                                f"CGNS {title} 的声明维度与区域不匹配。",
                            )
                if dim > physical or dims != (dim, physical):
                    raise EngiBridgeError(
                        ErrorCode.CONVERSION_FAILED, f"CGNS {title} 的区域维度不一致。"
                    )
                info.append(ZoneInfo(title, name, physical, shape))
                meshes.append(mesh)
            if dims is None and base.attrs.get("label") in (b"CGNSBase_t", "CGNSBase_t"):
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, f"CGNS {title} 没有可读取的网格区域。"
                )
    if not meshes:
        raise ValueError("Missing CGNS zones")
    return combine_zones(info, meshes)


@register
class CgnsReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.cgns_read"
    source: ClassVar[str] = "cgns"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:h5py")
    loss_note: ClassVar[str] = (
        "保留结构化及非结构化分区、完整节点和单元场，边界条件、接口关系和求解器设置不保留。"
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
