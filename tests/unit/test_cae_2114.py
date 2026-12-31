"""VTK interchange of tensor results and overlapping boundary conditions."""

from pathlib import Path

import meshio
import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact


def mixed() -> meshio.Mesh:
    return meshio.Mesh(
        np.eye(4, 3), [("triangle", [[0, 1, 2], [0, 1, 3]]), ("tetra", [[0, 1, 2, 3]])]
    )


@pytest.mark.parametrize("fmt", ["vtk", "vtu"])
def test_tensor_components_survive_mixed_blocks(tmp_path: Path, fmt: str) -> None:
    mesh = mixed()
    stress = np.arange(36, dtype=np.float64).reshape(4, 3, 3) / 7
    mesh.point_data["Stress"] = stress
    mesh.cell_data["Strain"] = [stress[:2], stress[2:3]]
    output = hop(f"cae.{fmt}_write", Artifact.memory("@mesh", mesh), tmp_path)
    # Other readers must see nine components per entity without private metadata.
    result = meshio.read(output.path)
    np.testing.assert_array_equal(result.point_data["Stress"], stress.reshape(4, 9))
    assert len(result.cell_data["Strain"]) == 2
    for actual, source in zip(result.cell_data["Strain"], mesh.cell_data["Strain"], strict=True):
        np.testing.assert_array_equal(actual, source.reshape(len(source), 9))
    assert mesh.point_data["Stress"].shape == (4, 3, 3)


def test_vtk_overlapping_sets_and_escaped_names(tmp_path: Path) -> None:
    mesh = mixed()
    mesh.point_sets = {"A": np.array([0, 1]), "B": np.array([1, 2])}
    mesh.cell_sets = {"固定 面": [np.array([1]), None], "load": [np.array([0, 1]), np.array([0])]}
    mesh.point_data["EngiBridge:NSET:A"] = np.arange(4)
    out = hop("cae.vtk_write", Artifact.memory("@mesh", mesh), tmp_path)
    result = hop("cae.vtk_read", out, tmp_path).payload
    for name, ids in mesh.point_sets.items():
        np.testing.assert_array_equal(result.point_sets[name], ids)
    for name, blocks in mesh.cell_sets.items():
        for actual, ids in zip(result.cell_sets[name], blocks, strict=True):
            np.testing.assert_array_equal(actual, [] if ids is None else ids)
    np.testing.assert_array_equal(result.point_data["EngiBridge:NSET:A"], np.arange(4))


def test_vtk_field_names_are_reversible_only_on_own_files(tmp_path: Path) -> None:
    mesh = mixed()
    for index, name in enumerate(["压力 Pa", "压力%20Pa", "EngiBridge:NSET:inlet"]):
        mesh.point_data[name] = np.arange(4) + index
    out = hop("cae.vtk_write", Artifact.memory("@mesh", mesh), tmp_path)
    result = hop("cae.vtk_read", out, tmp_path).payload
    for name, values in mesh.point_data.items():
        np.testing.assert_array_equal(result.point_data[name], values)
    del mesh.point_data["压力 Pa"]
    path = tmp_path / "external.vtk"
    meshio.write(path, mesh)
    external = hop("cae.vtk_read", Artifact.file("vtk", path), tmp_path).payload
    assert set(external.point_data) == set(mesh.point_data)
    assert not external.point_sets


def test_ascii_vtk_tensors_to_vtu_and_back(tmp_path: Path) -> None:
    path = tmp_path / "tensor.vtk"
    path.write_text(
        "# vtk DataFile Version 3.0\nAnalysis\nASCII\nDATASET UNSTRUCTURED_GRID\n"
        "POINTS 4 double\n0 0 0  1 0 0  0 1 0  0 0 1\n"
        "CELLS 1 5\n4 0 1 2 3\nCELL_TYPES 1\n10\n"
        "POINT_DATA 4\nTENSORS stress double\n" + " ".join(map(str, range(36))) + "\n",
        encoding="ascii",
    )
    mesh = hop("cae.vtk_read", Artifact.file("vtk", path), tmp_path)
    assert mesh.payload.point_data["stress"].shape == (4, 3, 3)
    for fmt in ("vtu", "vtk"):
        exported = hop(f"cae.{fmt}_write", mesh, tmp_path)
        mesh = hop(f"cae.{fmt}_read", exported, tmp_path)
        np.testing.assert_array_equal(
            mesh.payload.point_data["stress"], np.arange(36).reshape(4, 9)
        )


@pytest.mark.parametrize("reserved", ["", "METADATA"])
def test_vtk_reserved_field_name_roundtrips(tmp_path: Path, reserved: str) -> None:
    mesh = mixed()
    mesh.point_data[reserved] = np.arange(4)
    mesh.point_data["%"] = np.arange(4) + 1
    out = hop("cae.vtk_write", Artifact.memory("@mesh", mesh), tmp_path)
    result = hop("cae.vtk_read", out, tmp_path).payload
    for name, values in mesh.point_data.items():
        np.testing.assert_array_equal(result.point_data[name], values)
