"""ANSYS MAPDL (.cdb) lightweight pure-Python NBLOCK/EBLOCK reader on @mesh hub."""

from __future__ import annotations

import math
import re
from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import import_meshio, import_numpy
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

_NBLOCK_FMT_RE = re.compile(
    r"^\(\s*(\d*)[iI](\d+)\s*,\s*(\d*)[eEdDfFgG](\d+)(?:\.\d+)?(?:[eEdD]\d+)?\s*\)$"
)
_EBLOCK_FMT_RE = re.compile(r"^\(\s*(\d*)[iI](\d+)\s*\)$")
_INT_TOKEN_RE = re.compile(r"^[+-]?\d+$")

_SURFACE_ET_PREFIXES: tuple[str, ...] = ("SHELL", "PLANE", "SURF", "TARGE", "CONTA", "MESH200")
_VOLUME_ET_PREFIXES: tuple[str, ...] = ("SOLID", "FLUID", "HSFLD", "CPT", "TET")


def _parse_float(token: str) -> float:
    return float(token.strip().replace("D", "E").replace("d", "e"))


def _is_block_terminator(stripped: str, *, allow_n_loc: bool = False) -> bool:
    upper = stripped.upper()
    if stripped == "-1" or stripped.startswith(("-1 ", "-1,", "-1\t")):
        return True
    if allow_n_loc and upper.startswith("N,"):
        return True
    return upper.startswith(("NBLOCK", "EBLOCK", "CMBLOCK", "FINISH", "/EOF"))


def _is_next_command(stripped: str) -> bool:
    upper = stripped.upper()
    return upper.startswith(("NBLOCK", "EBLOCK", "CMBLOCK", "FINISH", "/EOF"))


def _parse_nblock_line(
    line: str,
    *,
    solid_mode: bool,
    fmt: tuple[int, int, int, int] | None,
) -> tuple[int, float, float, float] | None:
    if fmt is not None:
        n_int, w_int, _n_flt, w_flt = fmt
        int_end = n_int * w_int
        if len(line) >= int_end + w_flt:
            id_slice = line[:w_int].strip()
            if _INT_TOKEN_RE.match(id_slice):
                coord_part = line[int_end:]
                coords: list[float] = []
                for idx in range(3):
                    chunk = coord_part[idx * w_flt : (idx + 1) * w_flt].strip()
                    if not chunk:
                        break
                    try:
                        coords.append(_parse_float(chunk))
                    except ValueError:
                        coords.clear()
                        break
                if len(coords) >= 2:
                    z = coords[2] if len(coords) >= 3 else 0.0
                    return int(id_slice), coords[0], coords[1], z

    tokens = line.split()
    if len(tokens) < 3 or not _INT_TOKEN_RE.match(tokens[0]):
        return None
    node_id = int(tokens[0])

    # In SOLID mode, tokens[1] and tokens[2] may be integer solid-entity / line IDs.
    coord_start = 1
    if (
        solid_mode
        and len(tokens) >= 6
        and _INT_TOKEN_RE.match(tokens[1])
        and _INT_TOKEN_RE.match(tokens[2])
    ):
        coord_start = 3

    coord_tokens = tokens[coord_start : coord_start + 3]
    if len(coord_tokens) < 2:
        return None
    try:
        x = _parse_float(coord_tokens[0])
        y = _parse_float(coord_tokens[1])
        z = _parse_float(coord_tokens[2]) if len(coord_tokens) >= 3 else 0.0
    except ValueError:
        return None
    return node_id, x, y, z


def _parse_int_line(line: str, width: int | None) -> list[int]:
    tokens = line.split()
    if tokens and all(_INT_TOKEN_RE.match(tok) for tok in tokens):
        return [int(tok) for tok in tokens]
    if width is not None and width > 0:
        vals: list[int] = []
        for pos in range(0, len(line), width):
            chunk = line[pos : pos + width].strip()
            if not chunk:
                continue
            if not _INT_TOKEN_RE.match(chunk):
                return []
            vals.append(int(chunk))
        return vals
    return []


def _tet_is_non_coplanar(
    pts: list[tuple[float, float, float]],
    indices: list[int],
) -> bool:
    p0, p1, p2, p3 = (pts[i] for i in indices)
    ax, ay, az = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    bx, by, bz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
    cx, cy, cz = p3[0] - p0[0], p3[1] - p0[1], p3[2] - p0[2]
    det = ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    max_edge = max(
        math.sqrt(ax * ax + ay * ay + az * az),
        math.sqrt(bx * bx + by * by + bz * bz),
        math.sqrt(cx * cx + cy * cy + cz * cz),
        1e-12,
    )
    return abs(det) > 1e-10 * (max_edge**3)


def _classify_element(
    node_indices: list[int],
    etype_name: str,
    points: list[tuple[float, float, float]],
) -> tuple[str, list[int]] | None:
    count = len(node_indices)
    # Collapse standard ANSYS degenerate element forms first.
    if count == 8:
        n0, n1, n2, n3, n4, n5, n6, n7 = node_indices
        if n2 == n3 and n4 == n5 == n6 == n7:
            return "tetra", [n0, n1, n2, n4]
        if n4 == n5 == n6 == n7:
            return "pyramid", [n0, n1, n2, n3, n4]
        if n2 == n3 and n6 == n7:
            return "wedge", [n0, n1, n2, n4, n5, n6]
        if etype_name.startswith(_SURFACE_ET_PREFIXES):
            return "quad8", node_indices
        return "hexahedron", node_indices

    if count == 4:
        n0, n1, n2, n3 = node_indices
        if n2 == n3:
            return "triangle", [n0, n1, n2]
        if etype_name.startswith(_SURFACE_ET_PREFIXES):
            return "quad", node_indices
        if etype_name.startswith(_VOLUME_ET_PREFIXES):
            return "tetra", node_indices
        cell_type = "tetra" if _tet_is_non_coplanar(points, node_indices) else "quad"
        return cell_type, node_indices

    if count == 2:
        return "line", node_indices
    if count == 3:
        return "triangle", node_indices
    if count == 5:
        return "pyramid", node_indices
    if count == 6:
        if etype_name.startswith(_SURFACE_ET_PREFIXES):
            return "triangle6", node_indices
        return "wedge", node_indices
    if count == 10:
        return "tetra10", node_indices
    if count == 15:
        return "wedge15", node_indices
    if count == 20:
        return "hexahedron20", node_indices
    return None


def parse_cdb_text(
    text: str,
) -> tuple[list[tuple[float, float, float]], dict[str, list[list[int]]]]:
    """Parse ANSYS MAPDL CDB text (NBLOCK / EBLOCK / ET) into points and cell blocks."""
    lines = text.splitlines()
    n_lines = len(lines)
    et_types: dict[int, str] = {}
    node_map: dict[int, tuple[float, float, float]] = {}
    raw_elements: list[tuple[int, list[int]]] = []

    idx = 0
    while idx < n_lines:
        stripped = lines[idx].strip()
        idx += 1
        if not stripped or stripped.startswith("!"):
            continue
        upper = stripped.upper()

        if upper.startswith("ET,"):
            parts = [p.strip() for p in stripped.split(",")]
            if len(parts) >= 3 and _INT_TOKEN_RE.match(parts[1]):
                et_types[int(parts[1])] = parts[2].upper()
            continue

        if upper.startswith("NBLOCK"):
            header_parts = [p.strip().upper() for p in stripped.split(",")]
            solid_mode = "SOLID" in header_parts
            fmt: tuple[int, int, int, int] | None = None
            while idx < n_lines and not lines[idx].strip():
                idx += 1
            if idx < n_lines and lines[idx].strip().startswith("("):
                match = _NBLOCK_FMT_RE.match(lines[idx].strip())
                if match is not None:
                    fmt = (
                        int(match.group(1) or "1"),
                        int(match.group(2)),
                        int(match.group(3) or "1"),
                        int(match.group(4)),
                    )
                idx += 1

            while idx < n_lines:
                raw_line = lines[idx]
                s_line = raw_line.strip()
                if not s_line or s_line.startswith("!"):
                    idx += 1
                    continue
                if _is_block_terminator(s_line, allow_n_loc=True):
                    if not _is_next_command(s_line):
                        idx += 1
                    break
                parsed = _parse_nblock_line(raw_line, solid_mode=solid_mode, fmt=fmt)
                if parsed is not None:
                    nid, x, y, z = parsed
                    node_map[nid] = (x, y, z)
                idx += 1
            continue

        if upper.startswith("EBLOCK"):
            header_parts = [p.strip().upper() for p in stripped.split(",")]
            solid_mode = "SOLID" in header_parts
            e_width: int | None = None
            while idx < n_lines and not lines[idx].strip():
                idx += 1
            if idx < n_lines and lines[idx].strip().startswith("("):
                match = _EBLOCK_FMT_RE.match(lines[idx].strip())
                if match is not None:
                    e_width = int(match.group(2))
                idx += 1

            while idx < n_lines:
                raw_line = lines[idx]
                s_line = raw_line.strip()
                if not s_line or s_line.startswith("!"):
                    idx += 1
                    continue
                if _is_block_terminator(s_line, allow_n_loc=False):
                    if not _is_next_command(s_line):
                        idx += 1
                    break
                vals = _parse_int_line(raw_line, e_width)
                idx += 1
                if not vals:
                    continue
                if solid_mode and len(vals) >= 12:
                    etype_id = vals[1]
                    num_nodes = vals[8]
                    elem_nodes = list(vals[11:])
                    while len(elem_nodes) < num_nodes and idx < n_lines:
                        cont_line = lines[idx]
                        cont_s = cont_line.strip()
                        if not cont_s or cont_s.startswith("!"):
                            idx += 1
                            continue
                        if _is_block_terminator(cont_s, allow_n_loc=False):
                            break
                        cont_vals = _parse_int_line(cont_line, e_width)
                        idx += 1
                        if not cont_vals:
                            break
                        elem_nodes.extend(cont_vals)
                    if num_nodes > 0:
                        raw_elements.append((etype_id, elem_nodes[:num_nodes]))
                elif not solid_mode and len(vals) >= 4:
                    if len(vals) >= 12 and vals[8] == len(vals) - 11:
                        raw_elements.append((vals[1], vals[11:]))
                    else:
                        raw_elements.append((vals[0], vals[3:]))

    if not node_map:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "CDB 文件中未找到有效的 NBLOCK 节点数据。",
            hint="请确认文件是由 ANSYS MAPDL CDWRITE 导出的有效 CDB 归档。",
        )

    ordered_ids = sorted(node_map)
    node_id_to_idx = {nid: i for i, nid in enumerate(ordered_ids)}
    points = [node_map[nid] for nid in ordered_ids]

    cell_groups: dict[str, list[list[int]]] = {}
    for etype_id, elem_nids in raw_elements:
        try:
            mapped = [node_id_to_idx[nid] for nid in elem_nids]
        except KeyError as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"CDB 单元引用了未定义的节点编号：{exc.args[0]}。",
                hint="请检查 CDB 文件的 NBLOCK 与 EBLOCK 是否完整。",
            ) from exc
        etype_name = et_types.get(etype_id, "")
        classified = _classify_element(mapped, etype_name, points)
        if classified is None:
            continue
        cell_type, conn = classified
        cell_groups.setdefault(cell_type, []).append(conn)

    return points, cell_groups


@register
class CdbReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.cdb_read"
    source: ClassVar[str] = "cdb"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源文件不存在。")

        ctx.check_cancelled()
        meshio = import_meshio()
        np = import_numpy()
        ctx.report(0.15, "正在解析 ANSYS MAPDL CDB 文件")

        if src.path.stat().st_size == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "CDB 源文件为空，无法解析。",
            )

        try:
            raw_text = src.path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "无法读取 CDB 文件内容。",
                details=str(exc),
            ) from exc

        ctx.check_cancelled()
        points, cell_groups = parse_cdb_text(raw_text)
        pts_arr = np.asarray(points, dtype=np.float64)
        cells = [
            (ctype, np.asarray(conn_list, dtype=np.int64))
            for ctype, conn_list in cell_groups.items()
            if conn_list
        ]
        mesh = meshio.Mesh(points=pts_arr, cells=cells)
        ctx.report(1.0, "CDB 网格解析完成")
        return Artifact.memory("@mesh", mesh, source_format=self.source)
