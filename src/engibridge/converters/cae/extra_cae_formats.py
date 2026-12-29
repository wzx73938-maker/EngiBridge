"""Verified extra CAE mesh formats (SU2, AVS-UCD, Tecplot ASCII) on the ``@mesh`` hub.

Provides content-based sniffers (including Tecplot ``.dat`` vs numeric ``.dat`` disambiguation)
and ``EXTRA_CAE_FORMAT_SPECS`` ready for Step 3 ``formats.py`` integration.
Converters register conditionally only when their format IDs are present in ``CATALOG``.

AFLR UGRID uses a separate ASCII implementation in cfd_interchange.py.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import (
    clone_mesh_shallow,
    ensure_3d_points,
    import_meshio,
    import_numpy,
    read_meshio_artifact,
    validate_mesh,
    write_meshio_artifact,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG, Category, FormatSpec

_TECPLOT_VARS_RE = re.compile(r"\bVARIABLES\s*=", re.IGNORECASE)
_TECPLOT_ZONE_RE = re.compile(
    r"\bZONE\b[^\n\r]*\b(?:NODES|N|ELEMENTS|E|ZONETYPE|DATAPACKING|F|I|T)\s*=",
    re.IGNORECASE,
)

# SU2 VTK-style element codes
_MESHIO_TO_SU2_TYPE: dict[str, int] = {
    "line": 3,
    "triangle": 5,
    "quad": 9,
    "tetra": 10,
    "hexahedron": 12,
    "wedge": 13,
    "pyramid": 14,
}

# AVS-UCD cell type mapping
_AVS_TO_MESHIO: dict[str, str] = {
    "pt": "vertex",
    "line": "line",
    "tri": "triangle",
    "quad": "quad",
    "tet": "tetra",
    "pyr": "pyramid",
    "prism": "wedge",
    "hex": "hexahedron",
}


# Map AVS local vertex order to the mesh hub convention used by meshio.
_AVS_CONNECTIVITY = {
    "vertex": (0,),
    "line": (0, 1),
    "triangle": (0, 1, 2),
    "quad": (0, 1, 2, 3),
    "tetra": (0, 1, 3, 2),
    "pyramid": (1, 2, 3, 4, 0),
    "wedge": (3, 4, 5, 0, 1, 2),
    "hexahedron": (4, 5, 6, 7, 0, 1, 2, 3),
}


# --------------------------------------------------------------------------- sniffers


def sniff_su2(head: bytes, _path: Path) -> float:
    """Content sniffer for SU2 CFD ASCII meshes (.su2)."""
    if not head or b"\x00" in head:
        return 0.0
    upper = head[:4096].upper()
    if b"NDIME=" in upper and (b"NPOIN=" in upper or b"NELEM=" in upper):
        return 0.97
    return 0.0


def sniff_tecplot(head: bytes, _path: Path) -> float:
    """Content sniffer for Tecplot ASCII mesh/field files (.dat)."""
    if not head or b"\x00" in head:
        return 0.0
    try:
        text = head[:4096].decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001
        return 0.0
    if _TECPLOT_VARS_RE.search(text) or _TECPLOT_ZONE_RE.search(text):
        return 0.97
    return 0.0


def sniff_avsucd(head: bytes, _path: Path) -> float:
    """Content sniffer for AVS-UCD ASCII mesh files (.avs)."""
    if not head or b"\x00" in head:
        return 0.0
    try:
        text = head[:4096].decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001
        return 0.0
    lines = [
        ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")
    ]
    if len(lines) < 2:
        return 0.0
    header_parts = lines[0].split()
    if len(header_parts) != 5:
        return 0.0
    try:
        counts = [int(tok) for tok in header_parts]
    except ValueError:
        return 0.0
    if counts[0] <= 0 or counts[1] <= 0 or any(c < 0 for c in counts[2:]):
        return 0.0
    node_parts = lines[1].split()
    if len(node_parts) != 4:
        return 0.0
    try:
        int(node_parts[0])
        float(node_parts[1])
        float(node_parts[2])
        float(node_parts[3])
    except ValueError:
        return 0.0
    return 0.91


# --------------------------------------------------------------------------- format specs

EXTRA_CAE_FORMAT_SPECS: tuple[FormatSpec, ...] = (
    FormatSpec(
        "su2",
        "SU2 CFD 网格",
        (".su2",),
        Category.CAE,
        ("SU2", "CFD 通用"),
        "SU2 开源计算流体力学仿真网格",
        sniff=sniff_su2,
    ),
    FormatSpec(
        "avsucd",
        "AVS-UCD 仿真网格",
        (".avs",),
        Category.CAE,
        ("ParaView", "AVS", "通用"),
        "支持混合单元与节点/单元物理场的 AVS-UCD ASCII 网格",
        sniff=sniff_avsucd,
    ),
    FormatSpec(
        "tecplot",
        "Tecplot ASCII 网格",
        (".dat",),
        Category.CAE,
        ("Tecplot", "CFD 通用"),
        "Tecplot 有限元仿真网格与物理场数据（自动区分数值 DAT 表格）",
        sniff=sniff_tecplot,
    ),
)


def _register_if_known(cls: type[BaseConverter]) -> type[BaseConverter]:
    """Register converter only when its format IDs exist in CATALOG."""
    if CATALOG.contains(cls.source) and CATALOG.contains(cls.target):
        register(cls)
    return cls


# --------------------------------------------------------------------------- SU2 helpers


def _write_su2_ascii(mesh: Any, out_path: Path) -> None:
    """Write a clean SU2 ASCII mesh supporting both volume elements and boundary markers.

    Avoids meshio 5.3.5's CellBlock tuple-unpacking bug when boundary markers are present.
    """
    np = import_numpy()
    pts = np.asarray(mesh.points, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[0] == 0 or pts.shape[1] not in (2, 3):
        pts = ensure_3d_points(mesh.points)
    dim = int(pts.shape[1])

    internal_types = (
        ("triangle", "quad") if dim == 2 else ("tetra", "hexahedron", "wedge", "pyramid")
    )
    boundary_types = ("line",) if dim == 2 else ("triangle", "quad")

    internal_blocks = [b for b in mesh.cells if b.type in internal_types and len(b.data) > 0]
    if not internal_blocks:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "SU2 缺少内部单元。三维网格须有体单元，封闭三角面可从 STL 等格式直接转换。",
        )

    markers: dict[int, list[tuple[int, Any]]] = {}
    tags = mesh.cell_data.get("su2:tag")
    if tags is None:
        tags = mesh.cell_data.get("gmsh:physical")
    for idx, block in enumerate(mesh.cells):
        if not len(block.data) or block.type in internal_types:
            continue
        if block.type not in boundary_types:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED, f"SU2 无法保留 {block.type} 单元，请改用 VTU。"
            )
        code = _MESHIO_TO_SU2_TYPE[block.type]
        if tags is None:
            markers[len(markers) + 1] = [(code, block.data)]
        else:
            ids = np.asarray(tags[idx]).reshape(-1)
            if len(ids) != len(block.data) or ids.dtype.kind not in "iu":
                raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "SU2 边界编号必须是逐单元整数。")
            for tag in np.unique(ids):
                markers.setdefault(int(tag), []).append((code, block.data[ids == tag]))
    total_internal = sum(len(b.data) for b in internal_blocks)
    with out_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"NDIME= {dim}\n")
        fh.write(f"NELEM= {total_internal}\n")
        for block in internal_blocks:
            su2_code = _MESHIO_TO_SU2_TYPE[block.type]
            data = np.asarray(block.data, dtype=np.int64)
            type_col = np.full((data.shape[0], 1), su2_code, dtype=np.int64)
            np.savetxt(fh, np.hstack([type_col, data]), fmt="%d")

        fh.write(f"NPOIN= {pts.shape[0]}\n")
        np.savetxt(fh, pts, fmt="%.17g")

        fh.write(f"NMARK= {len(markers)}\n")
        for tag, groups in markers.items():
            fh.write(f"MARKER_TAG= {tag}\n")
            fh.write(f"MARKER_ELEMS= {sum(len(data) for _, data in groups)}\n")
            for code, data in groups:
                type_col = np.full((len(data), 1), code, dtype=np.int64)
                np.savetxt(fh, np.hstack([type_col, data]), fmt="%d")


# --------------------------------------------------------------------------- AVS-UCD reader


def _read_avsucd_ascii(src_path: Path) -> Any:
    """Parse AVS-UCD ASCII mesh including mixed cells, point_data, and cell_data.

    Fixes meshio 5.3.5's ``len(c[1])`` CellBlock subscript crash when cell_data is present.
    """
    meshio = import_meshio()
    np = import_numpy()

    raw_lines = [
        ln.strip()
        for ln in src_path.read_text(encoding="utf-8", errors="replace").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    if not raw_lines:
        raise ValueError("AVS-UCD 文件为空。")

    header_tokens = raw_lines[0].split()
    if len(header_tokens) != 5:
        raise ValueError("AVS-UCD 文件头必须包含 5 个整数字段。")
    num_nodes, num_cells, num_node_data, num_cell_data, _ = (int(t) for t in header_tokens)
    if min(num_node_data, num_cell_data) < 0:
        raise ValueError("AVS-UCD 物理场分量数不能为负数。")
    if num_nodes <= 0 or num_cells <= 0:
        raise ValueError("AVS-UCD 节点数或单元数必须大于 0。")

    pos = 1
    if pos + num_nodes + num_cells > len(raw_lines):
        raise ValueError("AVS-UCD 文件内容不完整，缺少节点或单元行。")

    # 1. Read nodes
    node_id_to_idx: dict[int, int] = {}
    points = np.empty((num_nodes, 3), dtype=np.float64)
    for i in range(num_nodes):
        parts = raw_lines[pos + i].split()
        if len(parts) < 4:
            raise ValueError(f"AVS-UCD 节点行格式错误：{raw_lines[pos + i]}")
        nid = int(parts[0])
        if nid in node_id_to_idx:
            raise ValueError("AVS-UCD 节点编号重复。")
        node_id_to_idx[nid] = i
        points[i, 0] = float(parts[1])
        points[i, 1] = float(parts[2])
        points[i, 2] = float(parts[3])
    pos += num_nodes

    # 2. Read cells preserving block order & original cell ID mapping
    cell_id_to_seq: dict[int, int] = {}
    blocks_type: list[str] = []
    blocks_conn: list[list[list[int]]] = []
    blocks_mat: list[list[int]] = []

    for seq in range(num_cells):
        parts = raw_lines[pos + seq].split()
        if len(parts) < 4:
            raise ValueError(f"AVS-UCD 单元行格式错误：{raw_lines[pos + seq]}")
        cid = int(parts[0])
        mat_id = int(parts[1])
        avs_type = parts[2].lower()
        m_type = _AVS_TO_MESHIO.get(avs_type)
        if m_type is None:
            raise ValueError(f"不支持的 AVS-UCD 单元类型：{avs_type}")
        order = _AVS_CONNECTIVITY[m_type]
        if cid in cell_id_to_seq or len(parts) != 3 + len(order):
            raise ValueError("AVS-UCD 单元编号重复或连接表长度不正确。")
        conn = [node_id_to_idx[int(parts[3 + i])] for i in order]
        cell_id_to_seq[cid] = seq
        if not blocks_type or blocks_type[-1] != m_type:
            blocks_type.append(m_type)
            blocks_conn.append([conn])
            blocks_mat.append([mat_id])
        else:
            blocks_conn[-1].append(conn)
            blocks_mat[-1].append(mat_id)
    pos += num_cells

    cells = [
        (ctype, np.asarray(conn_rows, dtype=np.int64))
        for ctype, conn_rows in zip(blocks_type, blocks_conn, strict=True)
    ]
    cell_data: dict[str, list[Any]] = {}
    if any(any(m != 0 for m in mat_list) for mat_list in blocks_mat):
        cell_data["avsucd:material"] = [np.asarray(m, dtype=np.int64) for m in blocks_mat]

    def _read_field_section(
        start_pos: int,
        expected_total_comps: int,
        n_rows: int,
        id_map: dict[int, int],
    ) -> tuple[int, dict[str, Any]]:
        if expected_total_comps == 0:
            return start_pos, {}
        comp_tokens = raw_lines[start_pos].split()
        n_fields = int(comp_tokens[0])
        comp_sizes = [int(t) for t in comp_tokens[1 : 1 + n_fields]]
        if (
            len(comp_sizes) != n_fields
            or any(c <= 0 for c in comp_sizes)
            or sum(comp_sizes) != expected_total_comps
        ):
            raise ValueError("AVS-UCD 物理场分量数与文件头不符。")
        cur = start_pos + 1
        names: list[str] = []
        for _ in range(n_fields):
            label_line = raw_lines[cur]
            fname = label_line.split(",")[0].strip()
            names.append(fname or f"field_{len(names)}")
            cur += 1
        total_c = sum(comp_sizes)
        if len(set(names)) != n_fields or cur + n_rows > len(raw_lines):
            raise ValueError("AVS-UCD 物理场名称重复或数据不完整。")
        mat = np.empty((n_rows, total_c), dtype=np.float64)
        seen: set[int] = set()
        for row_i in range(n_rows):
            parts = raw_lines[cur + row_i].split()
            rid = int(parts[0])
            if len(parts) != total_c + 1 or rid not in id_map or rid in seen:
                raise ValueError("AVS-UCD 物理场分量缺失或关联编号无效。")
            seen.add(rid)
            target_idx = id_map[rid]
            mat[target_idx, :] = [float(v) for v in parts[1 : 1 + total_c]]
        cur += n_rows
        fields: dict[str, Any] = {}
        col_offset = 0
        for fname, csz in zip(names, comp_sizes, strict=True):
            if csz == 1:
                fields[fname] = np.ascontiguousarray(mat[:, col_offset])
            else:
                fields[fname] = np.ascontiguousarray(mat[:, col_offset : col_offset + csz])
            col_offset += csz
        return cur, fields

    # 3. Read node data
    pos, point_data = _read_field_section(pos, num_node_data, num_nodes, node_id_to_idx)

    # 4. Read cell data and split cleanly by block length
    pos, raw_cdata = _read_field_section(pos, num_cell_data, num_cells, cell_id_to_seq)
    if raw_cdata:
        block_lens = [len(arr) for _, arr in cells]
        sections = np.cumsum(block_lens)[:-1]
        for fname, farr in raw_cdata.items():
            cell_data[fname] = [np.ascontiguousarray(chunk) for chunk in np.split(farr, sections)]

    return meshio.Mesh(points=points, cells=cells, point_data=point_data, cell_data=cell_data)


# --------------------------------------------------------------------------- converters


@_register_if_known
class Su2ReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.su2_read"
    source: ClassVar[str] = "su2"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(
            src,
            ctx,
            file_format="su2",
            source_format=self.source,
        )


@_register_if_known
class Su2WriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.su2_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "su2"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:numpy")
    loss_note: ClassVar[str] = "SU2 CFD 网格保留节点坐标、体单元与边界面标记，物理场数据不保留"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间仿真网格数据对象。")
        ctx.check_cancelled()
        out_path = ctx.output_path(".su2")
        ctx.report(0.2, "正在写出 SU2 CFD 网格")
        try:
            validate_mesh(src.payload)
            _write_su2_ascii(src.payload, out_path)
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "写出 SU2 仿真网格失败。",
                hint="请检查网格是否包含标准二维或三维体/面单元。",
                details=str(exc),
            ) from exc
        ctx.report(1.0, "SU2 写出完成")
        return Artifact.file(self.target, out_path)


@_register_if_known
class AvsUcdReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.avsucd_read"
    source: ClassVar[str] = "avsucd"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:numpy")
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源 AVS-UCD 文件不存在。")
        if src.path.stat().st_size == 0:
            raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "源 AVS-UCD 文件为空。")
        ctx.check_cancelled()
        ctx.report(0.15, "正在读取 AVS-UCD 仿真网格")
        try:
            mesh = _read_avsucd_ascii(src.path)
        except EngiBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法解析 AVS-UCD 仿真网格文件。",
                details=str(exc),
            ) from exc
        ctx.report(1.0, "AVS-UCD 读取完成")
        return Artifact.memory(self.target, mesh, source_format=self.source)


@_register_if_known
class AvsUcdWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.avsucd_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "avsucd"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = (
        "AVS-UCD 保留节点、混合单元与节点/单元物理场，节点集/单元集分组不保留"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间仿真网格数据对象。")
        # Avoid avsucd picking an integer cell_data field as material when real float fields exist
        validate_mesh(src.payload)
        mesh_copy = clone_mesh_shallow(src.payload)
        return write_meshio_artifact(
            Artifact.memory("@mesh", mesh_copy),
            ctx,
            file_format="avsucd",
            suffix=".avs",
            target_format=self.target,
        )


@_register_if_known
class TecplotReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.tecplot_read"
    source: ClassVar[str] = "tecplot"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        return read_meshio_artifact(
            src,
            ctx,
            file_format="tecplot",
            source_format=self.source,
        )


@_register_if_known
class TecplotWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.tecplot_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "tecplot"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = (
        "Tecplot 单区有限元格式保留物理场与三维单元，"
        "混合网格跳过二维面并将四面体转为退化六面体，集合分组不保留"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少仿真网格。")
        mesh = clone_mesh_shallow(src.payload)
        # Tecplot shares a single variable namespace across nodes and elements.
        used = set("XYZxyz")
        for fields, suffix in ((mesh.point_data, "_node"), (mesh.cell_data, "_cell")):
            for key in list(fields):
                name = key
                if name in used:
                    name += suffix
                    while name in used or name in fields:
                        name += suffix
                    fields[name] = fields.pop(key)
                used.add(name)
        return write_meshio_artifact(
            Artifact.memory("@mesh", mesh),
            ctx,
            file_format="tecplot",
            suffix=".dat",
            target_format=self.target,
            allow_stripped_fallback=True,
        )
