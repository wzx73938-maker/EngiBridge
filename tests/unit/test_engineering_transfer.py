"""Engineering round trips with curved faces, node fields and entity labels."""

from pathlib import Path

import meshio
import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact


def _brick(size: int) -> np.ndarray:
    corners = np.array(
        [[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0], [0, 0, 2], [2, 0, 2], [2, 2, 2], [0, 2, 2]],
        dtype=float,
    )
    edges = [
        (0, 1),
        (1, 2),
        (2, 3),
        (3, 0),
        (4, 5),
        (5, 6),
        (6, 7),
        (7, 4),
        (0, 4),
        (1, 5),
        (2, 6),
        (3, 7),
    ]
    other = [[0, 1, 1], [2, 1, 1], [1, 0, 1], [1, 2, 1], [1, 1, 0], [1, 1, 2], [1, 1, 1]]
    return np.vstack([corners, [(corners[i] + corners[j]) / 2 for i, j in edges], other])[:size]


@pytest.mark.parametrize("size,faces", [(20, 36), (27, 48)])
def test_curved_hex_skin(tmp_path: Path, size: int, faces: int) -> None:
    points = _brick(size)
    points[12, 2] += 0.125
    if size == 27:
        points[25, 2] += 0.375
    mesh = meshio.Mesh(points, [(f"hexahedron{size}", np.arange(size)[None, :])])
    surface = hop("cae.mesh_to_trimesh", Artifact.memory("@mesh", mesh), tmp_path)
    assert surface.payload.is_volume and len(surface.payload.faces) == faces
    out = hop("mesh.obj_write", surface, tmp_path)
    back = hop("mesh.obj_read", out, tmp_path).payload
    assert set(map(tuple, back.vertices)) == set(map(tuple, points[:26]))


def test_two_bricks_no_internal_faces(tmp_path: Path) -> None:
    a = _brick(27)
    points, indices = np.unique(np.vstack([a, a + [2, 0, 0]]), axis=0, return_inverse=True)
    mesh = meshio.Mesh(points, [("hexahedron27", indices.reshape(2, 27))])
    model = hop("cae.mesh_to_trimesh", Artifact.memory("@mesh", mesh), tmp_path).payload
    assert model.is_volume and model.volume == pytest.approx(16)
    assert len(model.faces) == 80 and len(model.vertices) == 42


@pytest.mark.parametrize("physical", [[71, 82], [71, 71]])
def test_gmsh_per_cell_labels(tmp_path: Path, physical: list[int]) -> None:
    mesh = meshio.Mesh(
        np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, -1]]),
        [("tetra", [[0, 1, 2, 3], [0, 2, 1, 4]])],
        point_data={"T": np.arange(5.0) + 298},
        cell_data={
            "gmsh:physical": [np.array(physical)],
            "gmsh:geometrical": [np.array([5, 6])],
            "Stress": [np.array([17.5, 21.25])],
        },
        field_data={"Solid": np.array([71, 3])},
    )
    out = hop("cae.gmsh_write", Artifact.memory("@mesh", mesh), tmp_path)
    back = hop("cae.gmsh_read", out, tmp_path).payload
    np.testing.assert_array_equal(back.cell_data_dict["gmsh:physical"]["tetra"], physical)
    np.testing.assert_array_equal(back.cell_data_dict["gmsh:geometrical"]["tetra"], [5, 6])
    np.testing.assert_array_equal(back.field_data["Solid"], [71, 3])
    np.testing.assert_array_equal(back.cell_data_dict["Stress"]["tetra"], [17.5, 21.25])
    np.testing.assert_array_equal(back.cells_dict["tetra"], mesh.cells_dict["tetra"])


def test_gmsh_node_fields_follow_reordered_points(tmp_path: Path) -> None:
    x = np.arange(6, dtype=float)
    mesh = meshio.Mesh(
        np.column_stack([x, x**2, x**3]),
        [("triangle", [[1, 3, 5]]), ("tetra", [[0, 1, 2, 4]])],
        point_data={"T": 300 + x, "U": np.column_stack([x, x + 1, x + 2])},
    )
    out = hop("cae.gmsh_write", Artifact.memory("@mesh", mesh), tmp_path)
    back = meshio.read(out.path)
    np.testing.assert_array_equal(back.point_data["T"], 300 + back.points[:, 0])
    np.testing.assert_array_equal(back.point_data["U"][:, 1], back.points[:, 0] + 1)
    for typ, ids in mesh.cells_dict.items():
        np.testing.assert_array_equal(back.points[back.cells_dict[typ]], mesh.points[ids])
    np.testing.assert_array_equal(mesh.points[:, 0], x)
    np.testing.assert_array_equal(mesh.point_data["T"], x + 300)


def test_uniform_physical_group_without_entities(tmp_path: Path) -> None:
    mesh = meshio.Mesh(
        _brick(20)[:8],
        [("hexahedron", [list(range(8))])],
        cell_data={"gmsh:physical": [np.array([91])]},
    )
    out = hop("cae.gmsh_write", Artifact.memory("@mesh", mesh), tmp_path)
    back = meshio.read(out.path)
    assert back.cell_data_dict["gmsh:physical"]["hexahedron"].tolist() == [91]


def test_real_entity_nodes_follow_fields(tmp_path: Path) -> None:
    coords = _brick(20)[:8]
    mesh = meshio.Mesh(
        coords,
        [("hexahedron", [list(range(8))])],
        point_data={"gmsh:dim_tags": np.array([[3, 4], [2, 7]] * 4), "P": np.arange(8.0)},
        cell_data={"gmsh:geometrical": [np.array([4])], "gmsh:physical": [np.array([76])]},
    )
    out = hop("cae.gmsh_write", Artifact.memory("@mesh", mesh), tmp_path)
    assert b"4.1" in out.path.read_bytes()[:20]
    back = meshio.read(out.path)
    np.testing.assert_array_equal(back.points, coords[back.point_data["P"].astype(int)])
    assert back.cell_data_dict["gmsh:physical"]["hexahedron"].tolist() == [76]


def test_gmsh_geometry_without_physical_group(tmp_path: Path) -> None:
    mesh = meshio.Mesh(
        _brick(20)[:8],
        [("hexahedron", [list(range(8))])],
        point_data={"gmsh:dim_tags": np.array([[3, 45]] * 8)},
        cell_data={"gmsh:geometrical": [np.array([45])]},
    )
    out = hop("cae.gmsh_write", Artifact.memory("@mesh", mesh), tmp_path)
    back = meshio.read(out.path)
    assert back.cell_data_dict["gmsh:geometrical"]["hexahedron"].tolist() == [45]
    assert back.cell_data_dict["gmsh:physical"]["hexahedron"].tolist() == [0]


@pytest.mark.parametrize("tag", [2**33, 7.5])
def test_bad_tag_is_not_silently_truncated(tmp_path: Path, tag: float) -> None:
    from engibridge.core.errors import EngiBridgeError

    mesh = meshio.Mesh(
        _brick(20)[:8],
        [("hexahedron", [list(range(8))])],
        cell_data={"gmsh:physical": [np.array([tag])]},
    )
    with pytest.raises(EngiBridgeError, match="标签"):
        hop("cae.gmsh_write", Artifact.memory("@mesh", mesh), tmp_path)


def test_occ_step_header_and_solid_round_trip(tmp_path: Path) -> None:
    import gmsh

    src = tmp_path / "cube.brep"
    gmsh.initialize()
    try:
        gmsh.model.occ.addBox(0, 0, 0, 40, 25, 15)
        gmsh.model.occ.synchronize()
        gmsh.write(str(src))
    finally:
        gmsh.finalize()
    step = hop("cad.gmsh_brep_to_step", Artifact.file("brep", src), tmp_path)
    header = step.path.read_bytes().split(b"ENDSEC;", 1)[0]
    assert b"'2;1');" in header
    assert b"FILE_SCHEMA((''))" not in header
    assert (
        header.index(b"FILE_DESCRIPTION")
        < header.index(b"FILE_NAME")
        < header.index(b"FILE_SCHEMA")
    )
    back = hop("cad.gmsh_step_to_trimesh", step, tmp_path).payload
    assert back.is_volume
    assert back.volume == pytest.approx(15000)
