"""Gmsh (.msh) CAE mesh read/write converters on the @mesh hub."""

from __future__ import annotations

import importlib
from typing import Any, ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.cae.common import (
    clone_mesh_shallow,
    import_numpy,
    read_meshio_artifact,
    validate_mesh,
    write_meshio_artifact,
)
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode

_GMSH_CELL_DIM: dict[str, int] = {
    "vertex": 0,
    "line": 1,
    "line3": 1,
    "line4": 1,
    "triangle": 2,
    "triangle6": 2,
    "triangle10": 2,
    "quad": 2,
    "quad8": 2,
    "quad9": 2,
    "tetra": 3,
    "tetra10": 3,
    "tetra20": 3,
    "hexahedron": 3,
    "hexahedron20": 3,
    "hexahedron27": 3,
    "wedge": 3,
    "wedge15": 3,
    "wedge18": 3,
    "pyramid": 3,
    "pyramid13": 3,
    "pyramid14": 3,
}


def _align_wedge18(mesh: Any, *, writing: bool) -> None:
    """Bridge Gmsh and VTK mid-edge and quad-center order where meshio omits it."""
    if not any(b.type == "wedge18" for b in mesh.cells):
        return
    np = import_numpy()
    order = np.array([0, 1, 2, 3, 4, 5, 6, 9, 7, 12, 14, 13, 8, 10, 11, 15, 17, 16])
    if writing:
        order = np.argsort(order)
    # Probe the installed reader/writer independently to avoid a double permutation.
    common = importlib.import_module("meshio.gmsh.common")
    method = "_meshio_to_gmsh_order" if writing else "_gmsh_to_meshio_order"
    convert = getattr(common, method, None)
    ids = np.arange(18)
    actual = convert("wedge18", ids[None, :])[0] if convert is not None else None
    if np.array_equal(actual, order):
        return
    if not np.array_equal(actual, ids):
        raise EngiBridgeError(ErrorCode.CONVERSION_FAILED, "无法确认 Gmsh 18 节点棱柱的节点顺序。")
    for block in mesh.cells:
        if block.type == "wedge18":
            block.data = block.data[:, order]


def _has_valid_gmsh_entities(mesh: Any) -> bool:
    """Return True if mesh already carries consistent Gmsh 4.1 entity tags for all blocks."""
    np = import_numpy()
    p_data = getattr(mesh, "point_data", None) or {}
    c_data = getattr(mesh, "cell_data", None) or {}
    if "gmsh:dim_tags" not in p_data or "gmsh:geometrical" not in c_data:
        return False
    geom = c_data["gmsh:geometrical"]
    cells = getattr(mesh, "cells", ())
    if len(geom) != len(cells):
        return False
    dim_tags = np.asarray(p_data["gmsh:dim_tags"])
    if dim_tags.ndim != 2 or dim_tags.shape[0] != len(mesh.points) or dim_tags.shape[1] != 2:
        return False
    node_pairs = {(int(r[0]), int(r[1])) for r in np.unique(dim_tags, axis=0)}
    seen_cell_pairs: set[tuple[int, int]] = set()
    for blk, g_arr in zip(cells, geom, strict=True):
        if len(g_arr) == 0:
            continue
        pair = (int(getattr(blk, "dim", _GMSH_CELL_DIM.get(blk.type, 3))), int(g_arr[0]))
        if pair in seen_cell_pairs or pair not in node_pairs:
            return False
        seen_cell_pairs.add(pair)
    return True


def _prepare_gmsh_mesh(mesh: Any) -> Any:
    """Synthesize valid Gmsh 4.1 entity tags for mixed-element meshes while keeping all fields."""
    copy_mesh = clone_mesh_shallow(mesh)
    cells = getattr(copy_mesh, "cells", ())
    np = import_numpy()
    for name in ("gmsh:physical", "gmsh:geometrical"):
        for i, values in enumerate(copy_mesh.cell_data.get(name, ())):
            tags = np.asarray(values).reshape(-1)
            if (
                len(tags) != len(cells[i].data)
                or tags.dtype.kind not in "iuf"
                or not np.isfinite(tags).all()
                or np.any(tags < 0)
                or np.any(tags > np.iinfo(np.int32).max)
                or np.any(tags != np.floor(tags))
            ):
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED, f"{name} 标签须为非负的 32 位整数。"
                )
            copy_mesh.cell_data[name][i] = tags.astype(np.int32, copy=False)
    if "gmsh:geometrical" in copy_mesh.cell_data and "gmsh:physical" not in copy_mesh.cell_data:
        copy_mesh.cell_data["gmsh:physical"] = [
            np.zeros(len(b.data), dtype=np.int32) for b in cells
        ]
    if _has_valid_gmsh_entities(copy_mesh):
        return copy_mesh
    if len(cells) == 1 and not copy_mesh.cell_data.keys() & {"gmsh:physical", "gmsh:geometrical"}:
        return copy_mesh

    n_pts = len(copy_mesh.points)
    dim_tags = np.full((n_pts, 2), -1, dtype=np.int32)
    dim_counters: dict[int, int] = {}
    geom_list: list[Any] = []
    phys_list: list[Any] = []
    block_pairs: list[tuple[int, int]] = []

    for blk in cells:
        dim = int(getattr(blk, "dim", _GMSH_CELL_DIM.get(blk.type, 3)))
        tag = dim_counters.get(dim, 0) + 1
        dim_counters[dim] = tag
        block_pairs.append((dim, tag))
        geom_list.append(np.full(len(blk.data), tag, dtype=np.int32))
        phys_list.append(np.full(len(blk.data), tag, dtype=np.int32))

    # First pass: assign unassigned nodes belonging to each block
    for blk, (dim, tag) in zip(cells, block_pairs, strict=True):
        if len(blk.data) == 0:
            continue
        for nid in np.unique(blk.data):
            idx = int(nid)
            if 0 <= idx < n_pts and dim_tags[idx, 0] < 0:
                dim_tags[idx, 0] = dim
                dim_tags[idx, 1] = tag

    # Second pass: guarantee every cell block's (dim, tag) exists in node dim_tags
    # (picking a node whose current entity still has >1 node so we don't starve another block).
    for blk, (dim, tag) in zip(cells, block_pairs, strict=True):
        if len(blk.data) == 0:
            continue
        if np.any((dim_tags[:, 0] == dim) & (dim_tags[:, 1] == tag)):
            continue
        chosen = int(blk.data[0, 0])
        for nid in np.unique(blk.data):
            idx = int(nid)
            cur_d, cur_t = int(dim_tags[idx, 0]), int(dim_tags[idx, 1])
            count = int(np.sum((dim_tags[:, 0] == cur_d) & (dim_tags[:, 1] == cur_t)))
            if count > 1:
                chosen = idx
                break
        dim_tags[chosen, 0] = dim
        dim_tags[chosen, 1] = tag

    unassigned = dim_tags[:, 0] < 0
    dim_tags[unassigned, 0] = 0
    dim_tags[unassigned, 1] = 1

    copy_mesh.point_data["gmsh:dim_tags"] = dim_tags
    copy_mesh.cell_data.setdefault("gmsh:geometrical", geom_list)
    if "gmsh:physical" not in copy_mesh.cell_data:
        copy_mesh.cell_data["gmsh:physical"] = phys_list
    return copy_mesh


def _align_node_fields(mesh: Any) -> None:
    """Meshio writes 4.1 nodes by entity, but writes NodeData in array order."""
    np = import_numpy()
    tags = mesh.point_data.get("gmsh:dim_tags")
    if tags is None:
        return
    order = np.lexsort((tags[:, 1], tags[:, 0]))
    if np.array_equal(order, np.arange(len(order))):
        return
    inverse = np.empty_like(order)
    inverse[order] = np.arange(len(order))
    mesh.points = mesh.points[order]
    mesh.point_data = {name: field[order] for name, field in mesh.point_data.items()}
    for block in mesh.cells:
        block.data = inverse[block.data]
    mesh.point_sets = {name: inverse[ids] for name, ids in mesh.point_sets.items()}


def _needs_element_tags(mesh: Any) -> bool:
    # In meshio's MSH 4.1 writer one entity carries only the first tag in a block.
    np = import_numpy()
    return any(
        len(tags) and np.any(tags != tags[0])
        for name in ("gmsh:physical", "gmsh:geometrical")
        for tags in mesh.cell_data.get(name, ())
    )


@register
class GmshReadConverter(BaseConverter):
    id: ClassVar[str] = "cae.gmsh_read"
    source: ClassVar[str] = "msh_gmsh"
    target: ClassVar[str] = "@mesh"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = ""

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        out = read_meshio_artifact(
            src,
            ctx,
            file_format="gmsh",
            source_format=self.source,
        )
        _align_wedge18(out.payload, writing=False)
        return out


@register
class GmshWriteConverter(BaseConverter):
    id: ClassVar[str] = "cae.gmsh_write"
    source: ClassVar[str] = "@mesh"
    target: ClassVar[str] = "msh_gmsh"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    requires: ClassVar[tuple[str, ...]] = ("py:meshio",)
    loss_note: ClassVar[str] = (
        "同一单元块含多种标签等情况会写出 MSH 2.2，节点实体分类或集合可能不保留。"
    )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        fmt = "gmsh"
        prepared = src
        if src.payload is not None:
            validate_mesh(src.payload)
            mesh = _prepare_gmsh_mesh(src.payload)
            if _needs_element_tags(mesh) or (
                "gmsh:dim_tags" in mesh.point_data and not _has_valid_gmsh_entities(mesh)
            ):
                # MSH 2.2 stores physical and geometrical labels per element.
                fmt = "gmsh22"
                mesh.point_data.pop("gmsh:dim_tags", None)
            else:
                _align_node_fields(mesh)
            _align_wedge18(mesh, writing=True)
            prepared = Artifact.memory("@mesh", mesh)
        return write_meshio_artifact(
            prepared,
            ctx,
            file_format=fmt,
            suffix=".msh",
            target_format=self.target,
        )
