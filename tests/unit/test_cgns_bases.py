"""CGNS multibase and structured exchange through the public conversion routes."""

from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact
from engibridge.core.errors import EngiBridgeError

h5py = pytest.importorskip("h5py")


def _source(tmp_path: Path, shapes: tuple[tuple[int, ...], ...]) -> Artifact:
    path = tmp_path / "冷却块.cgns"
    with h5py.File(path, "w") as f:
        for i, shape in enumerate(shapes):
            dim = len(shape)
            base = f.create_group(f"Base{i}")
            base[" data"] = [dim, dim]
            zone = base.create_group("Block")
            size = np.array(shape[::-1])
            zone[" data"] = np.array([size, size - 1, size * 0])
            zone["ZoneType/ data"] = np.frombuffer(b"Structured", dtype="i1")
            idx = np.indices(shape, dtype=float)
            for axis, v in zip("XYZ"[:dim], idx[::-1], strict=True):
                zone[f"GridCoordinates/Coordinate{axis}/ data"] = v + 0.125 * idx[0] + i
            zone["FlowSolution/Temperature/ data"] = (
                np.arange(np.prod(shape)).reshape(shape) + 273.125 + i * 100
            )
            cell_shape = tuple(n - 1 for n in shape)
            zone["FlowSolution2/GridLocation/ data"] = np.frombuffer(b"CellCenter", dtype="i1")
            zone["FlowSolution2/Pressure/ data"] = (
                np.arange(np.prod(cell_shape)).reshape(cell_shape) + 10.25 + i
            )
    return Artifact.file("cgns", path)


def _via(src: Artifact, tmp_path: Path, fmt: str = "vtu") -> Artifact:
    mesh = hop("cae.cgns_read", src, tmp_path)
    return hop(f"cae.{fmt}_read", hop(f"cae.{fmt}_write", mesh, tmp_path), tmp_path)


@pytest.mark.parametrize("shapes", [((4,),), ((3, 5),), ((3, 4, 5),), ((3, 5), (3, 4, 5))])
def test_structured_arrays_and_base_dimensions(
    tmp_path: Path, shapes: tuple[tuple[int, ...], ...]
) -> None:
    src = _source(tmp_path, shapes)
    intermediate = _via(src, tmp_path)
    m = intermediate.payload
    assert len(m.points) == sum(np.prod(shape) for shape in shapes)
    assert [c.type for c in m.cells] == [
        ("line", "quad", "hexahedron")[len(shape) - 1] for shape in shapes
    ]
    if len(shapes) == 2:
        np.testing.assert_array_equal(m.cells_dict["quad"][0], [0, 1, 6, 5])
        np.testing.assert_array_equal(
            m.cells_dict["hexahedron"][0], np.array([0, 1, 6, 5, 20, 21, 26, 25]) + 15
        )
        assert m.point_data["Temperature"][15] == 373.125
    out = hop("cae.cgns_write", intermediate, tmp_path)
    with h5py.File(src.path) as original, h5py.File(out.path) as result:
        for name in original:
            np.testing.assert_array_equal(result[name][" data"][:], original[name][" data"][:])
            a, b = original[name]["Block"], result[name]["Block"]
            assert b["ZoneType/ data"][:].tobytes() == b"Structured"
            assert "GridElements" not in b
            np.testing.assert_array_equal(a[" data"][:], b[" data"][:])
            assert set(a["GridCoordinates"]) == set(b["GridCoordinates"])
            for key in a["GridCoordinates"]:
                np.testing.assert_array_equal(
                    a[f"GridCoordinates/{key}/ data"][:], b[f"GridCoordinates/{key}/ data"][:]
                )
            np.testing.assert_array_equal(
                a["FlowSolution/Temperature/ data"][:], b["FlowSolution/Temperature/ data"][:]
            )
            np.testing.assert_array_equal(
                a["FlowSolution2/Pressure/ data"][:], b["FlowSolution_CellCenter/Pressure/ data"][:]
            )
    back = hop("cae.cgns_read", out, tmp_path).payload
    np.testing.assert_array_equal(back.points, m.points)


@pytest.mark.parametrize("fault", ["transposed", "field", "cell_dim", "physical_dim", "rind"])
def test_ambiguous_structured_grid_fails(tmp_path: Path, fault: str) -> None:
    src = _source(tmp_path, ((3, 5),))
    with h5py.File(src.path, "r+") as f:
        zone = f["Base0/Block"]
        if fault in ("transposed", "field"):
            g = zone[
                "GridCoordinates/CoordinateX" if fault == "transposed" else "FlowSolution2/Pressure"
            ]
            arr = g[" data"][:].T
            del g[" data"]
            g[" data"] = arr
        elif fault == "rind":
            zone["FlowSolution/Rind/ data"] = [1, 0, 0, 0]
        else:
            f["Base0/ data"][0 if fault == "cell_dim" else 1] = 1
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


@pytest.mark.parametrize("fault", ["node", "connectivity", "zone_order"])
def test_altered_structure_not_silently_rebuilt(tmp_path: Path, fault: str) -> None:
    m = _via(_source(tmp_path, ((3, 5),)), tmp_path)
    if fault == "node":
        m.payload.points[1, 2] = 0.5
    elif fault == "connectivity":
        m.payload.cells[0].data[0, 1] = 6
    else:
        m.payload.cells[0].data = m.payload.cells[0].data[::-1]
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_write", m, tmp_path)


def test_vector_field_preserves_structured_axes(tmp_path: Path) -> None:
    mesh = _via(_source(tmp_path, ((3, 4, 5),)), tmp_path)
    vectors = np.arange(180, dtype=float).reshape(60, 3)
    mesh.payload.point_data["Velocity"] = vectors
    out = hop("cae.cgns_write", mesh, tmp_path)
    with h5py.File(out.path) as h:
        np.testing.assert_array_equal(
            h["Base0/Block/FlowSolution/VelocityX/ data"][:], vectors[:, 0].reshape(3, 4, 5)
        )
    read = hop("cae.cgns_read", out, tmp_path)
    np.testing.assert_array_equal(read.payload.point_data["Velocity"], vectors)


def test_legacy_zone_marker_keeps_old_names(tmp_path: Path) -> None:
    import meshio

    key = "EngiBridge:CGNS:v1:[%22Cooling%22,[%22A%22,%22B%22],{},{}]"
    mesh = meshio.Mesh(
        np.eye(6, 3),
        [("triangle", [[0, 1, 2], [3, 4, 5]])],
        point_data={key: np.repeat([1, 2], 3)},
        cell_data={key: [np.array([1, 2])]},
    )
    result = hop("cae.cgns_write", Artifact.memory("@mesh", mesh), tmp_path)
    with h5py.File(result.path) as f:
        for zone in ["A", "B"]:
            np.testing.assert_array_equal(
                f[f"Cooling/{zone}/GridElements/ElementConnectivity/ data"][:], [1, 2, 3]
            )


@pytest.mark.parametrize("fmt", ["vtu", "vtk", "gmsh", "xdmf"])
def test_two_bases_and_duplicate_zone_names(tmp_path: Path, fmt: str) -> None:
    path = Path(__file__).resolve().parents[2] / "docs/samples/blocks.cgns"
    out = hop("cae.cgns_write", _via(Artifact.file("cgns", path), tmp_path, fmt), tmp_path)
    with h5py.File(path) as a, h5py.File(out.path) as b:
        for base in ("Base0", "Base1"):
            np.testing.assert_array_equal(a[base][" data"][:], b[base][" data"][:])
            left, right = a[base]["Block"], b[base]["Block"]
            for key in [
                " data",
                "ZoneType/ data",
                "FlowSolution/Temperature/ data",
                "FlowSolution_CellCenter/Pressure/ data",
            ]:
                np.testing.assert_array_equal(left[key][:], right[key][:])
            for key in left["GridCoordinates"]:
                np.testing.assert_array_equal(
                    left["GridCoordinates"][key][" data"][:],
                    right["GridCoordinates"][key][" data"][:],
                )


def test_default_grid_location_uses_vertex_for_named_solution(tmp_path: Path) -> None:
    src = _source(tmp_path, ((3, 5),))
    with h5py.File(src.path, "r+") as f:
        z = f["Base0/Block"]
        z.move("FlowSolution", "CellWall")
        z["CellWall"].attrs["label"] = b"FlowSolution_t"
    mesh = _via(src, tmp_path)
    np.testing.assert_array_equal(mesh.payload.point_data["Temperature"], np.arange(15) + 273.125)


def test_preserve_unlabelled_legacy_numeric_solutions(tmp_path: Path) -> None:
    from test_cgns_zones import source

    src = source(tmp_path / "legacy.cgns")
    with h5py.File(src.path, "r+") as f:
        for z in ("Fluid", "Solid"):
            f["Cooling"][z].move("FlowSolution", "LastIteration")
    mesh = _via(src, tmp_path)
    assert mesh.payload.point_data["Temperature"][4] == 283.125


def test_both_structured_and_unstructured_zone_same_base(tmp_path: Path) -> None:
    src = _source(tmp_path, ((2, 3, 4),))
    with h5py.File(src.path, "r+") as f:
        z = f.create_group("Base0/Body")
        for axis, arr in zip("XYZ", np.vstack([np.zeros(3), np.eye(3)]).T, strict=True):
            z[f"GridCoordinates/Coordinate{axis}/ data"] = arr
        z["Volume/ data"] = [10, 0]
        z["Volume/ElementRange/ data"] = [1, 1]
        z["Volume/ElementConnectivity/ data"] = [1, 2, 3, 4]
    out = hop("cae.cgns_write", _via(src, tmp_path), tmp_path)
    with h5py.File(out.path) as f:
        assert f["Base0/Body/ZoneType/ data"][:].tobytes() == b"Unstructured"
        assert f["Base0/Block/ZoneType/ data"][:].tobytes() == b"Structured"
        assert f["Base0/Block/FlowSolution_CellCenter/Pressure/ data"].shape == (1, 2, 3)
        assert "FlowSolution" not in f["Base0/Body"]
