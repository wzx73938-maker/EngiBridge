"""Structured CGNS axes, cell order, and topology safety on reverse conversion."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from engibridge.converters.cae.cgns_structured import (
    check_structured_mesh,
    structured_cells,
    structured_shape,
)
from engibridge.core.errors import EngiBridgeError, ErrorCode

h5py = pytest.importorskip("h5py")
meshio = pytest.importorskip("meshio")


def _zone(f: Any, shape: tuple[int, ...]) -> Any:
    zone = f.create_group("Base/Zone")
    vertices = np.array(shape[::-1])
    zone[" data"] = np.stack((vertices, vertices - 1, vertices * 0))
    zone["ZoneType/ data"] = np.frombuffer(b"Structured", dtype="i1")
    for dim, axis in enumerate("XYZ"[: len(shape)]):
        zone[f"GridCoordinates/Coordinate{axis}/ data"] = np.indices(shape, dtype=float)[-1 - dim]
    return zone


@pytest.mark.parametrize(
    ("shape", "kind", "expected"),
    [
        ((4,), "line", [[0, 1], [1, 2], [2, 3]]),
        (
            (3, 4),
            "quad",
            [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [4, 5, 9, 8], [5, 6, 10, 9], [6, 7, 11, 10]],
        ),
        (
            (3, 2, 4),
            "hexahedron",
            [
                [0, 1, 5, 4, 8, 9, 13, 12],
                [1, 2, 6, 5, 9, 10, 14, 13],
                [2, 3, 7, 6, 10, 11, 15, 14],
                [8, 9, 13, 12, 16, 17, 21, 20],
                [9, 10, 14, 13, 17, 18, 22, 21],
                [10, 11, 15, 14, 18, 19, 23, 22],
            ],
        ),
    ],
)
def test_structured_axes_and_topology(
    tmp_path: Path, shape: tuple[int, ...], kind: str, expected: list[list[int]]
) -> None:
    with h5py.File(tmp_path / "zone.cgns", "w") as f:
        zone = _zone(f, shape)
        zone["GridCoordinates/Rind/ data"] = np.zeros(2 * len(shape), dtype="i4")
        assert structured_shape(zone) == shape
        actual, cells = structured_cells(shape)
        assert actual == kind
        assert cells.dtype == np.int64
        np.testing.assert_array_equal(cells, expected)
        points = np.indices(shape, dtype=float).reshape(len(shape), -1)[::-1].T
        mesh = meshio.Mesh(points, [(kind, cells[:1]), (kind, cells[1:])])
        check_structured_mesh(mesh, shape)
        if len(shape) == 3:
            vertices = points[cells]
            np.testing.assert_allclose(np.linalg.det(vertices[:, [1, 3, 4]] - vertices[:, :1]), 1)


@pytest.mark.parametrize(
    "error",
    [
        "cell_count",
        "boundary_count",
        "dtype",
        "transposed",
        "missing",
        "extra_planes",
        "rind",
        "flow_rind",
        "complex",
        "size_shape",
    ],
)
def test_bad_structured_grid_is_rejected(tmp_path: Path, error: str) -> None:
    with h5py.File(tmp_path / "zone.cgns", "w") as f:
        zone = _zone(f, (3, 2, 4))
        if error == "cell_count":
            zone[" data"][1, 1] = 4
        elif error == "boundary_count":
            zone[" data"][2, 0] = 1
        elif error == "dtype":
            data = zone[" data"][:].astype(float)
            del zone[" data"]
            zone[" data"] = data
        elif error == "size_shape":
            del zone[" data"]
            zone[" data"] = [4, 2, 3, 3, 1, 2, 0, 0, 0]
        elif error in ("rind", "flow_rind"):
            group = "GridCoordinates" if error == "rind" else "FlowSolution"
            zone[group + "/Rind/ data"] = [0, 0, 1, 0, 0, 0]
        else:
            del zone["GridCoordinates/CoordinateZ"]
            if error == "transposed":
                zone["GridCoordinates/CoordinateZ/ data"] = np.ones((4, 2, 3))
            if error == "extra_planes":
                zone["GridCoordinates/CoordinateZ/ data"] = np.ones((4, 2, 4))
            if error == "complex":
                zone["GridCoordinates/CoordinateZ/ data"] = np.ones((3, 2, 4), dtype=complex)
        with pytest.raises(EngiBridgeError) as exc:
            structured_shape(zone)
        assert exc.value.code == ErrorCode.CONVERSION_FAILED


@pytest.mark.parametrize(
    "fault", ["nodes", "kind", "flip", "order", "truncated", "duplicate", "float"]
)
def test_modified_grid_cannot_be_relabelled_structured(fault: str) -> None:
    shape = (3, 4)
    kind, cells = structured_cells(shape)
    mesh = meshio.Mesh(np.zeros((12, 3)), [(kind, cells[:2]), (kind, cells[2:])])
    if fault == "nodes":
        mesh.points = mesh.points[:-1]
    if fault == "kind":
        mesh.cells[1].type = "tetra"
    if fault == "flip":
        mesh.cells[1].data[1] = mesh.cells[1].data[1, ::-1]
    if fault == "order":
        mesh.cells.reverse()
    if fault == "truncated":
        mesh.cells.pop()
    if fault == "duplicate":
        mesh.cells.append(mesh.cells[-1])
    if fault == "float":
        mesh.cells[1].data = mesh.cells[1].data.astype(float)
    with pytest.raises(EngiBridgeError):
        check_structured_mesh(mesh, shape)


@pytest.mark.parametrize("shape", [(), (0,), (1, 3), (4, 3, 2, 2), (2, 3.5), (2, 2**63)])
def test_invalid_dimensions_fail_before_allocation(shape: tuple[int, ...]) -> None:
    with pytest.raises(EngiBridgeError):
        structured_cells(shape)


def test_structured_chunk_boundaries_preserve_i_fastest_order() -> None:
    shape = (13, 67, 92)
    kind, cells = structured_cells(shape)
    vertices = np.arange(np.prod(shape)).reshape(shape)
    corners = [
        vertices[k : k + 12, j : j + 66, i : i + 91].ravel()
        for k in (0, 1)
        for j, i in [(0, 0), (0, 1), (1, 1), (1, 0)]
    ]
    np.testing.assert_array_equal(cells, np.column_stack(corners))
    mesh = meshio.Mesh(np.zeros((vertices.size, 3)), [(kind, cells[:19]), (kind, cells[19:])])
    check_structured_mesh(mesh, shape)
    cells[-1, -1] -= 1
    with pytest.raises(EngiBridgeError):
        check_structured_mesh(mesh, shape)
