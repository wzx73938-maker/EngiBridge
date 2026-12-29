"""CGNS SIDS element codes and independent one-based node-order fixtures."""

from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact

h5py = pytest.importorskip("h5py")

# CGNS node numbers listed at the corresponding meshio local positions.
# PYRA_14 has no VTK cell and follows the native Gmsh pyramid14 convention.
_CASES = [
    (2, "vertex", [1]),
    (3, "line", [1, 2]),
    (4, "line3", [1, 2, 3]),
    (5, "triangle", [1, 2, 3]),
    (6, "triangle6", list(range(1, 7))),
    (7, "quad", list(range(1, 5))),
    (8, "quad8", list(range(1, 9))),
    (9, "quad9", list(range(1, 10))),
    (10, "tetra", list(range(1, 5))),
    (11, "tetra10", list(range(1, 11))),
    (12, "pyramid", list(range(1, 6))),
    (13, "pyramid14", [1, 2, 3, 4, 5, 6, 9, 10, 7, 11, 8, 12, 13, 14]),
    (14, "wedge", list(range(1, 7))),
    (15, "wedge15", [*range(1, 10), 13, 14, 15, 10, 11, 12]),
    (16, "wedge18", [*range(1, 10), 13, 14, 15, 10, 11, 12, 16, 17, 18]),
    (17, "hexahedron", list(range(1, 9))),
    (18, "hexahedron20", [*range(1, 13), 17, 18, 19, 20, 13, 14, 15, 16]),
    (
        19,
        "hexahedron27",
        [*range(1, 13), 17, 18, 19, 20, 13, 14, 15, 16, 25, 23, 22, 24, 21, 26, 27],
    ),
    (21, "pyramid13", list(range(1, 14))),
]


@pytest.mark.parametrize(("code", "kind", "order"), _CASES, ids=[case[1] for case in _CASES])
def test_external_cgns_element_order(
    tmp_path: Path, code: int, kind: str, order: list[int]
) -> None:
    width = len(order)
    path = tmp_path / "单元.cgns"
    native = np.arange(1, 2 * width + 1).reshape(2, width)
    with h5py.File(path, "w") as hf:
        zone = hf.create_group("Base/Zone1")
        for axis in "XYZ":
            zone[f"GridCoordinates/Coordinate{axis}/ data"] = np.arange(2 * width, dtype=float)
        zone["Cells/ data"] = [code, 0]
        zone["Cells/ElementRange/ data"] = [1, 2]
        zone["Cells/ElementConnectivity/ data"] = native.ravel()
    result = hop("cae.cgns_read", Artifact.file("cgns", path), tmp_path)
    (block,) = result.payload.cells
    assert block.type == kind
    expected = np.array(order) - 1
    np.testing.assert_array_equal(block.data, [expected, expected + width])
    out = hop("cae.cgns_write", result, tmp_path)
    with h5py.File(out.path, "r") as hf:
        group = hf["Base/Zone1/GridElements"]
        np.testing.assert_array_equal(group[" data"][:], [code, 0])
        np.testing.assert_array_equal(group["ElementConnectivity/ data"][:], native.ravel())


def test_cgns_mixed_quadratic_boundary_nodes_keep_pressure_order(tmp_path: Path) -> None:
    path = tmp_path / "高阶混合.cgns"
    records = [[4, 2, 4, 3], [19, *range(1, 28)], [15, *range(1, 16)], [2, 6]]
    with h5py.File(path, "w") as hf:
        zone = hf.create_group("Base/Zone1")
        for axis in "XYZ":
            zone[f"GridCoordinates/Coordinate{axis}/ data"] = np.arange(27, dtype=float)
        zone["Cells/ data"] = [20, 0]
        zone["Cells/ElementRange/ data"] = [1, 4]
        zone["Cells/ElementStartOffset/ data"] = [0, 4, 32, 48, 50]
        zone["Cells/ElementConnectivity/ data"] = np.concatenate(records)
        zone["FlowSolution/GridLocation/ data"] = np.frombuffer(b"CellCenter", dtype="S1")
        zone["FlowSolution/Pressure/ data"] = [1.25, 3.75, 5.5, 7.0]

    result = hop("cae.cgns_read", Artifact.file("cgns", path), tmp_path)
    blocks = result.payload.cells
    assert [b.type for b in blocks] == ["line3", "hexahedron27", "wedge15", "vertex"]
    assert blocks[1].data[0, 20:].tolist() == [24, 22, 21, 23, 20, 25, 26]
    assert blocks[2].data[0, 9:].tolist() == [12, 13, 14, 9, 10, 11]
    out = hop("cae.cgns_write", result, tmp_path)
    with h5py.File(out.path, "r") as hf:
        zone = hf["Base/Zone1"]
        for i, record in enumerate(records):
            section = zone["GridElements" if i == 0 else f"GridElements_{i}"]
            np.testing.assert_array_equal(section["ElementConnectivity/ data"][:], record[1:])
        np.testing.assert_array_equal(
            zone["FlowSolution_CellCenter/Pressure/ data"][:], [3.75, 5.5]
        )
        np.testing.assert_array_equal(zone["EngiBridgeBoundaryData/Pressure/ data"][:], [1.25, 7.0])

    check = hop("cae.cgns_read", out, tmp_path).payload
    np.testing.assert_array_equal(
        np.concatenate(check.cell_data["Pressure"]), [1.25, 3.75, 5.5, 7.0]
    )


@pytest.mark.parametrize("kind", ["hexahedron27", "triangle6"])
def test_cgns_wrong_width_never_truncates_nodes(kind: str) -> None:
    from engibridge.converters.cae.cgns_elements import from_cgns, to_cgns

    for reorder in (from_cgns, to_cgns):
        with pytest.raises(ValueError):
            reorder(kind, np.arange(28).reshape(1, 28))
