"""Cross-hub bridges connecting @mesh with @trimesh and @table."""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import (
    ensure_3d_points,
    import_meshio,
    import_numpy,
    validate_mesh,
)
from engibridge.converters.mesh.common import as_single_trimesh
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

# Local face index definitions for 3D volume cells (corner nodes only).
_TETRA_FACES: tuple[tuple[int, ...], ...] = (
    (0, 2, 1),
    (0, 1, 3),
    (1, 2, 3),
    (0, 3, 2),
)
_HEXA_FACES: tuple[tuple[int, ...], ...] = (
    (0, 3, 2, 1),
    (4, 5, 6, 7),
    (0, 1, 5, 4),
    (1, 2, 6, 5),
    (2, 3, 7, 6),
    (3, 0, 4, 7),
)
_WEDGE_FACES: tuple[tuple[int, ...], ...] = (
    (0, 2, 1),
    (3, 4, 5),
    (0, 1, 4, 3),
    (1, 2, 5, 4),
    (2, 0, 3, 5),
)
_PYRAMID_FACES: tuple[tuple[int, ...], ...] = (
    (0, 3, 2, 1),
    (0, 1, 4),
    (1, 2, 4),
    (2, 3, 4),
    (3, 0, 4),
)

_VOLUME_FACE_TEMPLATES: dict[str, tuple[tuple[int, ...], ...]] = {
    "tetra": _TETRA_FACES,
    "tetra10": _TETRA_FACES,
    "hexahedron": _HEXA_FACES,
    "hexahedron20": _HEXA_FACES,
    "hexahedron27": _HEXA_FACES,
    "wedge": _WEDGE_FACES,
    "wedge15": _WEDGE_FACES,
    "pyramid": _PYRAMID_FACES,
    "pyramid13": _PYRAMID_FACES,
}


@dataclass(slots=True)
class _FallbackTableBundle:
    """Fallback @table payload matching DataBundle shape when data.bundle is absent."""

    tables: dict[str, Any]
    headers: dict[str, list[str]] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)


def _triangulate_face(face: tuple[int, ...]) -> list[tuple[int, int, int]]:
    if len(face) == 3:
        return [(face[0], face[1], face[2])]
    if len(face) == 4:
        return [(face[0], face[1], face[2]), (face[0], face[2], face[3])]
    return [(face[0], face[i], face[i + 1]) for i in range(1, len(face) - 1)]


# A quadratic triangular face is ordered A,B,C,AB,BC,CA.
_TETRA_MIDS = {(0, 1): 4, (1, 2): 5, (0, 2): 6, (0, 3): 7, (1, 3): 8, (2, 3): 9}


# meshio uses the VTK ordering for the 12 edge nodes and six face centres.
_HEX_MIDS = {
    (0, 1): 8,
    (1, 2): 9,
    (2, 3): 10,
    (0, 3): 11,
    (4, 5): 12,
    (5, 6): 13,
    (6, 7): 14,
    (4, 7): 15,
    (0, 4): 16,
    (1, 5): 17,
    (2, 6): 18,
    (3, 7): 19,
}
_HEX_CENTRES = (24, 25, 22, 21, 23, 20)


def _split_quad(face: tuple[int, ...]) -> list[tuple[int, int, int]]:
    a, b, c, d, ab, bc, cd, da = face[:8]
    corners = [(a, ab, da), (b, bc, ab), (c, cd, bc), (d, da, cd)]
    if len(face) == 9:
        mid = face[8]
        return corners + [(ab, bc, mid), (bc, cd, mid), (cd, da, mid), (da, ab, mid)]
    return corners + [(ab, bc, cd), (ab, cd, da)]


def _split_quadratic(face: tuple[int, ...]) -> list[tuple[int, int, int]]:
    a, b, c, ab, bc, ca = face
    return [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]


def _extract_surface_triangles(mesh: Any, points: Any = None) -> list[tuple[int, int, int]]:
    """Extract exterior boundary triangles from volume cells, or triangulate surface cells."""
    volume_face_counts: dict[tuple[int, ...], int] = {}
    volume_face_oriented: dict[tuple[int, ...], tuple[int, ...]] = {}
    has_volume_cells = False

    np = import_numpy()
    for block in getattr(mesh, "cells", ()):
        ctype = str(block.type)
        templates = _VOLUME_FACE_TEMPLATES.get(ctype)
        if templates is None:
            continue
        data = block.data
        if len(data) == 0:
            continue
        has_volume_cells = True
        # A volume block can mix positive and negative local node order.
        inward = np.zeros(len(data), dtype=bool)
        if points is not None:
            a, b, c = templates[0][:3]
            opposite = 3 if ctype.startswith(("tetra", "wedge")) else 4
            origin = points[data[:, a]]
            normal = np.cross(points[data[:, b]] - origin, points[data[:, c]] - origin)
            inward = np.einsum("ij,ij->i", normal, points[data[:, opposite]] - origin) > 0
        for elem, flip in zip(data, inward, strict=True):
            elem_ints = [int(v) for v in elem]
            for face_id, tmpl in enumerate(templates):
                corners = tmpl[::-1] if flip else tmpl
                face = tuple(elem_ints[i] for i in corners)
                key = tuple(sorted(face))
                volume_face_counts[key] = volume_face_counts.get(key, 0) + 1
                if key not in volume_face_oriented:
                    if ctype in ("tetra10", "hexahedron20", "hexahedron27"):
                        mids = _TETRA_MIDS if ctype == "tetra10" else _HEX_MIDS
                        face += tuple(
                            elem_ints[mids[min(i, j), max(i, j)]]
                            for i, j in zip(corners, corners[1:] + corners[:1], strict=True)
                        )
                        if ctype == "hexahedron27":
                            face += (elem_ints[_HEX_CENTRES[face_id]],)
                    volume_face_oriented[key] = face

    triangles: list[tuple[int, int, int]] = []
    if has_volume_cells:
        for key, count in volume_face_counts.items():
            if count == 1:
                boundary = volume_face_oriented[key]
                if len(boundary) == 6:
                    triangles.extend(_split_quadratic(boundary))
                elif len(boundary) in (8, 9):
                    triangles.extend(_split_quad(boundary))
                else:
                    triangles.extend(_triangulate_face(boundary))
        if triangles:
            return triangles

    for block in getattr(mesh, "cells", ()):
        ctype = str(block.type)
        data = block.data
        if len(data) == 0:
            continue
        if ctype in ("triangle", "triangle6", "triangle7"):
            for elem in data:
                if ctype == "triangle":
                    triangles.append((int(elem[0]), int(elem[1]), int(elem[2])))
                else:
                    triangles.extend(_split_quadratic(tuple(map(int, elem[:6]))))
        elif ctype in ("quad", "quad8", "quad9"):
            for elem in data:
                quad = tuple(map(int, elem))
                triangles.extend(_triangulate_face(quad) if ctype == "quad" else _split_quad(quad))
        elif ctype == "polygon":
            for elem in data:
                face = tuple(int(v) for v in elem)
                if len(face) >= 3:
                    triangles.extend(_triangulate_face(face))

    return triangles


@register
class MeshToTrimeshConverter(BaseConverter):
    id: ClassVar[str] = "cae.mesh_to_trimesh"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "@trimesh"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:trimesh")
    loss_note: ClassVar[str] = "仅提取外表面，高阶曲面分片近似，部分中间节点、体单元与物理场不保留"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间仿真网格数据对象。")

        ctx.check_cancelled()
        import_meshio()
        try:
            trimesh = importlib.import_module("trimesh")
        except ImportError as exc:
            raise EngiBridgeError(
                ErrorCode.ENGINE_MISSING,
                "缺少三维网格依赖库 trimesh。",
                hint="请运行 uv sync --extra mesh 安装 trimesh。",
                details=str(exc),
            ) from exc
        np = import_numpy()

        ctx.report(0.2, "正在提取仿真网格外表面三角面片")
        mesh = src.payload
        validate_mesh(mesh)
        points = ensure_3d_points(mesh.points)
        triangles = _extract_surface_triangles(mesh, points)
        if not triangles:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                "仿真网格不包含可提取为三角面片的面或体单元。",
                hint="请确认网格包含三角形、四边形、四面体、六面体等面或体单元。",
            )

        ctx.check_cancelled()
        faces_arr = np.asarray(triangles, dtype=np.int64)
        tm = trimesh.Trimesh(vertices=points, faces=faces_arr, process=False)
        tm.remove_unreferenced_vertices()
        # Ensure closed exterior volumes have consistent outward-pointing normals
        if tm.is_watertight and tm.volume < 0:
            tm.invert()
        ctx.report(1.0, "外表面三角网提取完成")
        return Artifact.memory("@trimesh", tm, source_format=self.source)


@register
class TrimeshToMeshConverter(BaseConverter):
    id: ClassVar[str] = "cae.trimesh_to_mesh"
    source: ClassVar[str] = "@trimesh"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:trimesh", "py:meshio")
    loss_note: ClassVar[str] = "表面三角网转为仿真面网格，材质贴图不保留"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间三维网格数据对象。")

        ctx.check_cancelled()
        meshio = import_meshio()
        np = import_numpy()
        ctx.report(0.2, "正在将表面三角网转换为仿真面网格")

        tm = as_single_trimesh(src.payload, require_faces=True)
        points = np.asarray(tm.vertices, dtype=np.float64)
        faces = np.asarray(tm.faces, dtype=np.int64)
        mesh = meshio.Mesh(points=points, cells=[("triangle", faces)])
        ctx.report(1.0, "仿真面网格转换完成")
        return Artifact.memory("@mesh", mesh, source_format=self.source)


@register
class MeshToTableConverter(BaseConverter):
    id: ClassVar[str] = "cae.mesh_to_table"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "@table"
    fidelity: ClassVar[Fidelity] = Fidelity.STRUCTURE_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio", "py:numpy")
    loss_note: ClassVar[str] = "导出节点坐标与单元连接表（nodes / cells）"

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.payload is None:
            raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间仿真网格数据对象。")

        ctx.check_cancelled()
        import_meshio()
        np = import_numpy()
        ctx.report(0.2, "正在导出仿真网格节点与单元连接表")

        mesh = src.payload
        validate_mesh(mesh)
        points = ensure_3d_points(mesh.points)
        n_nodes = int(points.shape[0])
        node_ids = np.arange(n_nodes, dtype=np.float64).reshape(-1, 1)
        nodes_arr = np.hstack([node_ids, points])
        node_headers = ["node_id", "x", "y", "z"]

        cell_blocks = [block for block in getattr(mesh, "cells", ()) if len(block.data) > 0]
        max_width = max((int(np.asarray(b.data).shape[1]) for b in cell_blocks), default=0)
        cell_types_summary: list[dict[str, Any]] = []
        cell_rows: list[Any] = []
        running_cell_id = 0

        for type_idx, block in enumerate(cell_blocks):
            arr = np.asarray(block.data, dtype=np.int64)
            n_cells, width = int(arr.shape[0]), int(arr.shape[1])
            padded = np.full((n_cells, max_width), -1, dtype=np.int64)
            padded[:, :width] = arr
            cids = np.arange(running_cell_id, running_cell_id + n_cells, dtype=np.int64).reshape(
                -1, 1
            )
            tids = np.full((n_cells, 1), type_idx, dtype=np.int64)
            cell_rows.append(np.hstack([cids, tids, padded]))
            cell_types_summary.append(
                {
                    "type_id": type_idx,
                    "type": str(block.type),
                    "count": n_cells,
                    "nodes_per_cell": width,
                }
            )
            running_cell_id += n_cells

        if cell_rows:
            cells_arr = np.vstack(cell_rows)
        else:
            cells_arr = np.empty((0, 2 + max_width), dtype=np.int64)
        cell_headers = ["cell_id", "type_id", *(f"n{i}" for i in range(max_width))]

        tables: dict[str, Any] = {"nodes": nodes_arr, "cells": cells_arr}
        headers: dict[str, list[str]] = {"nodes": node_headers, "cells": cell_headers}
        meta: dict[str, Any] = {
            "source": self.id,
            "node_count": n_nodes,
            "cell_count": int(cells_arr.shape[0]),
            "cell_types": cell_types_summary,
        }

        payload: Any
        try:
            bundle_mod = importlib.import_module("engibridge.converters.data.bundle")
            bundle_cls = bundle_mod.DataBundle
            try:
                payload = bundle_cls(tables=tables, headers=headers, meta=meta)
            except TypeError:
                payload = bundle_cls(tables=tables, meta=meta)
        except (ImportError, AttributeError):
            payload = _FallbackTableBundle(tables=tables, headers=headers, meta=meta)

        ctx.report(1.0, "节点与单元表格导出完成")
        return Artifact.memory("@table", payload, source_format=self.source)
