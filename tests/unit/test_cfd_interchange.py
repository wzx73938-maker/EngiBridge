"""Physical checks on mixed and quadratic CFD interchange files."""

from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError, ErrorCode

meshio = pytest.importorskip("meshio")


@pytest.mark.parametrize("fmt", ["netgen", "ugrid"])
def test_mixed_boundaries_and_float64_coordinates(fmt: str, tmp_path: Path) -> None:
    points = (
        np.array([[0.0, 0, 0], [1.0, 0, 0], [1, 1, 0], [0, 1, 0], [0.5, 0.5, 0.00123456789]]) + 1e6
    )
    blocks = [
        ("triangle", [[0, 1, 4]]),
        ("pyramid", [[0, 1, 2, 3, 4]]),
        ("quad", [[0, 3, 2, 1]]),
        ("triangle", [[1, 2, 4]]),
    ]
    mesh = meshio.Mesh(points, blocks, cell_data={"gmsh:physical": [[12], [30], [45], [16]]})
    result = hop(f"cae.{fmt}_write", Artifact.memory("@mesh", mesh), tmp_path)
    assert result.path and detect(result.path).format_id == fmt
    loaded = hop(f"cae.{fmt}_read", result, tmp_path)
    file = hop("cae.vtu_write", loaded, tmp_path)
    back = meshio.read(file.path)
    np.testing.assert_array_equal(back.points, points)
    labels = back.cell_data_dict["netgen:index" if fmt == "netgen" else "ugrid:ref"]
    np.testing.assert_array_equal(labels["triangle"], [12, 16])
    np.testing.assert_array_equal(labels["quad"], [45])
    np.testing.assert_array_equal(labels["pyramid"], [30 if fmt == "netgen" else 0])
    for kind, indices in mesh.cells_dict.items():
        np.testing.assert_array_equal(back.cells_dict[kind], indices)
        np.testing.assert_array_equal(meshio.read(result.path).cells_dict[kind], indices)


def test_netgen_quadratic_tetra_and_ugrid_rejection(tmp_path: Path) -> None:
    pts = np.array(
        [
            [0.0, 0, 0],
            [2, 0, 0],
            [0, 2, 0],
            [0, 0, 2],
            [1, 0, 0],
            [1, 1, 0],
            [0, 1, 0],
            [0, 0, 1],
            [1, 0, 1],
            [0, 1, 1],
        ]
    )
    mesh = meshio.Mesh(pts, [("tetra10", [np.arange(10)])], cell_data={"gmsh:geometrical": [[9]]})
    src = Artifact.memory("@mesh", mesh)
    out = hop("cae.netgen_write", src, tmp_path)
    back = hop("cae.netgen_read", out, tmp_path).payload
    np.testing.assert_array_equal(back.cells_dict["tetra10"], [np.arange(10)])
    np.testing.assert_array_equal(back.cell_data["netgen:index"][0], [9])
    with pytest.raises(EngiBridgeError, match="tetra10"):
        hop("cae.ugrid_write", src, tmp_path)


@pytest.mark.parametrize(
    ("fmt", "name", "bad"),
    [
        ("netgen", "空.vol", "mesh3d\ndimension\n3\nendmesh\n"),
        ("ugrid", "残缺.ugrid", "4 0 0 1 0 0 0\n0 0 0"),
        ("ugrid", "越界.ugrid", "3 1 0 0 0 0 0\n0 0 0 1 0 0 0 1 0\n1 2 4\n2"),
        ("ugrid", "异常.ugrid", "-1 0 0 0 0 0 0"),
    ],
)
def test_reject_bad_grid(tmp_path: Path, fmt: str, name: str, bad: str) -> None:
    p = tmp_path / name
    p.write_text(bad, encoding="ascii")
    with pytest.raises(EngiBridgeError) as error:
        hop(f"cae.{fmt}_read", Artifact.file(fmt, p), tmp_path)
    assert error.value.code == ErrorCode.CONVERSION_FAILED


def test_ugrid_surface_references_survive_netgen(tmp_path: Path) -> None:
    src = Path(__file__).resolve().parents[2] / "docs" / "samples" / "channel.ugrid"
    mesh = hop("cae.ugrid_read", Artifact.file("ugrid", src), tmp_path)
    vol = hop("cae.netgen_write", mesh, tmp_path)
    back = hop("cae.netgen_read", vol, tmp_path)
    np.testing.assert_array_equal(back.payload.cell_data_dict["netgen:index"]["tetra"], [1, 1])
    out = hop("cae.ugrid_write", back, tmp_path)
    result = meshio.read(out.path)
    np.testing.assert_array_equal(
        result.cell_data_dict["ugrid:ref"]["triangle"], [11] * 3 + [22] * 3
    )
    points = result.points[result.cells_dict["tetra"]].astype(float)
    np.testing.assert_allclose(np.linalg.det(points[:, 1:] - points[:, :1]) / 6, [4, 5])


def test_reject_reserved_binary_ugrid_name(tmp_path: Path) -> None:
    from test_offline_zero_software import _TestCtx

    from engibridge.converters.registry import ConverterRegistry

    mesh = meshio.Mesh(np.eye(3), [("triangle", [[0, 1, 2]])])
    writer = ConverterRegistry.discover().get("cae.ugrid_write")()
    with pytest.raises(EngiBridgeError, match="二进制"):
        writer.convert(Artifact.memory("@mesh", mesh), _TestCtx(tmp_path, "part.lb8"))


def test_reject_unbounded_netgen_region_table(tmp_path: Path) -> None:
    mesh = meshio.Mesh(
        np.eye(3), [("triangle", [[0, 1, 2]])], cell_data={"netgen:index": [[100001]]}
    )
    with pytest.raises(EngiBridgeError, match="范围"):
        hop("cae.netgen_write", Artifact.memory("@mesh", mesh), tmp_path)
