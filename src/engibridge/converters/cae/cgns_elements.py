"""Local numbering between CGNS SIDS and the meshio mesh hub."""

from __future__ import annotations

from typing import Any

# https://cgns.org/standard/SIDS/grid.html — ElementType_t
MESHIO_TO_CGNS_TYPE: dict[str, tuple[int, int]] = {
    "vertex": (2, 1),
    "line": (3, 2),
    "line3": (4, 3),
    "triangle": (5, 3),
    "triangle6": (6, 6),
    "quad": (7, 4),
    "quad8": (8, 8),
    "quad9": (9, 9),
    "tetra": (10, 4),
    "tetra10": (11, 10),
    "pyramid": (12, 5),
    "pyramid14": (13, 14),
    "wedge": (14, 6),
    "wedge15": (15, 15),
    "wedge18": (16, 18),
    "hexahedron": (17, 8),
    "hexahedron20": (18, 20),
    "hexahedron27": (19, 27),
    "pyramid13": (21, 13),
}
CGNS_TYPE_TO_MESHIO = {code: (kind, width) for kind, (code, width) in MESHIO_TO_CGNS_TYPE.items()}

# CGNS numbers vertical edges before top edges. VTK uses the opposite order.
# See VTK/IO/CGNS/vtkCGNSReaderInternal.cxx and CGNS SIDS §3.3.
_WEDGE = (*range(9), 12, 13, 14, 9, 10, 11)
_HEX = (*range(12), 16, 17, 18, 19, 12, 13, 14, 15)
_FROM_CGNS: dict[str, tuple[int, ...]] = {
    "wedge15": _WEDGE,
    "wedge18": (*_WEDGE, 15, 16, 17),
    "hexahedron20": _HEX,
    "hexahedron27": (*_HEX, 24, 22, 21, 23, 20, 25, 26),
    # No VTK pyramid14. meshio uses native Gmsh type 14 local coordinates.
    "pyramid14": (*range(6), 8, 9, 6, 10, 7, 11, 12, 13),
}
_TO_CGNS = {
    kind: tuple(order.index(i) for i in range(len(order))) for kind, order in _FROM_CGNS.items()
}


def _reorder(kind: str, nodes: Any, orders: dict[str, tuple[int, ...]]) -> Any:
    if nodes.ndim != 2 or nodes.shape[1] != MESHIO_TO_CGNS_TYPE[kind][1]:
        raise ValueError(f"Unexpected CGNS connectivity width for {kind}")
    return nodes[:, orders[kind]] if kind in orders else nodes


def from_cgns(kind: str, nodes: Any) -> Any:
    return _reorder(kind, nodes, _FROM_CGNS)


def to_cgns(kind: str, nodes: Any) -> Any:
    return _reorder(kind, nodes, _TO_CGNS)
