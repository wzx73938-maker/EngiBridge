"""CGNS mixed connectivity and physical-field integrity."""

from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact
from engibridge.core.errors import EngiBridgeError

h5py = pytest.importorskip("h5py")


def _source(tmp_path: Path, *, mixed: bool = False) -> Artifact:
    path = tmp_path / "网格.cgns"
    with h5py.File(path, "w") as hf:
        zone = hf.create_group("Base/Zone1")
        for axis, coords in zip("XYZ", ([0, 1, 1, 0], [0, 0, 1, 1], [0, 0, 0, 0]), strict=True):
            zone[f"GridCoordinates/Coordinate{axis}/ data"] = coords
        sol = zone.create_group("FlowSolution")
        sol["GridLocation/ data"] = np.frombuffer(b"CellCenter", dtype="S1")
        sol["Pressure/ data"] = np.array([0.25, 1.5, 2.75, 3.125], dtype=np.float64)
        if mixed:
            zone["Faces/ data"] = [20, 0]
            zone["Faces/ElementRange/ data"] = [1, 4]
            zone["Faces/ElementStartOffset/ data"] = [0, 4, 8, 13, 17]
            triangles = [5, 1, 2, 3, 5, 3, 4, 1]
            quad = [7, 1, 2, 3, 4]
            zone["Faces/ElementConnectivity/ data"] = triangles + quad + [5, 2, 3, 4]
        else:
            for name, low in (("Z", 1), ("A", 3)):
                zone[f"{name}/ data"] = [5, 0]
                zone[f"{name}/ElementRange/ data"] = [low, low + 1]
                zone[f"{name}/ElementConnectivity/ data"] = [1, 2, 3, 2, 3, 4]
    return Artifact.file("cgns", path)


def test_cgns_character_array_location_does_not_turn_pressure_into_point_data(
    tmp_path: Path,
) -> None:
    mesh = hop("cae.cgns_read", _source(tmp_path), tmp_path).payload
    assert "Pressure" not in mesh.point_data
    np.testing.assert_array_equal(
        np.concatenate(mesh.cell_data["Pressure"]), [0.25, 1.5, 2.75, 3.125]
    )


@pytest.mark.parametrize("offsets", [False, True])
def test_cgns_mixed_preserves_cell_order_and_fields(tmp_path: Path, offsets: bool) -> None:
    src = _source(tmp_path, mixed=True)
    if not offsets:
        with h5py.File(src.path, "r+") as hf:
            del hf["Base/Zone1/Faces/ElementStartOffset"]
    result = hop("cae.cgns_read", src, tmp_path)
    out = hop("cae.cgns_write", result, tmp_path)
    for mesh in (result.payload, hop("cae.cgns_read", out, tmp_path).payload):
        assert [b.type for b in mesh.cells] == ["triangle", "quad", "triangle"]
        assert [b.data.tolist() for b in mesh.cells] == [
            [[0, 1, 2], [2, 3, 0]],
            [[0, 1, 2, 3]],
            [[1, 2, 3]],
        ]
        assert [chunk.tolist() for chunk in mesh.cell_data["Pressure"]] == [
            [0.25, 1.5],
            [2.75],
            [3.125],
        ]


@pytest.mark.parametrize("start", [0, 2, 4])
def test_cgns_invalid_cell_ranges_cannot_reassign_fields(tmp_path: Path, start: int) -> None:
    src = _source(tmp_path)
    with h5py.File(src.path, "r+") as hf:
        hf["Base/Zone1/A/ElementRange/ data"][:] = [start, start + 1]
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


@pytest.mark.parametrize("corrupt", ["offset", "code", "truncated", "extra"])
def test_cgns_bad_mixed_records_are_rejected(tmp_path: Path, corrupt: str) -> None:
    src = _source(tmp_path, mixed=True)
    with h5py.File(src.path, "r+") as hf:
        faces = hf["Base/Zone1/Faces"]
        if corrupt == "offset":
            faces["ElementStartOffset/ data"][1] = 5
        elif corrupt == "code":
            faces["ElementConnectivity/ data"][4] = 999
        else:
            del faces["ElementStartOffset"]
            faces["ElementRange/ data"][1] = 5 if corrupt == "truncated" else 3
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


def test_cgns_bad_cell_field_length_cannot_disappear(tmp_path: Path) -> None:
    src = _source(tmp_path)
    with h5py.File(src.path, "r+") as hf:
        hf["Base/Zone1/FlowSolution/Velocity/ data"] = [4.0, 5.0]
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


def test_cgns_repeated_solution_cannot_overwrite_pressure(tmp_path: Path) -> None:
    src = _source(tmp_path)
    with h5py.File(src.path, "r+") as hf:
        zone = hf["Base/Zone1"]
        zone.copy("FlowSolution", "FlowSolution2")
        zone["FlowSolution2/Pressure/ data"][0] = 12345.5
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


def test_cgns_ambiguous_sanitized_cell_names_cannot_overwrite(tmp_path: Path) -> None:
    meshio = pytest.importorskip("meshio")
    mesh = meshio.Mesh(
        np.array([[0, 0], [1, 0], [0, 1]]),
        [("triangle", [[0, 1, 2]])],
        cell_data={"Force/X": [np.array([1.0])], "Force_X": [np.array([2.0])]},
    )
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_write", Artifact.memory("@mesh", mesh), tmp_path)


def test_cgns_vertex_field_with_bad_length_cannot_disappear(tmp_path: Path) -> None:
    src = _source(tmp_path)
    with h5py.File(src.path, "r+") as hf:
        hf["Base/Zone1/FlowSolution2/Temperature/ data"] = [273.0, 300.0]
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


def test_cgns_multiple_zones_cannot_silently_export_first_only(tmp_path: Path) -> None:
    src = _source(tmp_path)
    with h5py.File(src.path, "r+") as hf:
        hf["Base"].copy("Zone1", "Zone2")
    both = hop("cae.cgns_read", src, tmp_path).payload
    np.testing.assert_array_equal(both.points[:4], both.points[4:])
    np.testing.assert_array_equal(
        both.cells_dict["triangle"][:4] + 4, both.cells_dict["triangle"][4:]
    )
    np.testing.assert_array_equal(
        np.concatenate(both.cell_data["Pressure"]), [0.25, 1.5, 2.75, 3.125] * 2
    )
    with h5py.File(src.path, "r+") as hf:
        hf.copy("Base", "OtherBase")
    merged = hop("cae.cgns_read", src, tmp_path)
    assert len(merged.payload.points) == 16
    saved = hop("cae.cgns_write", merged, tmp_path)
    with h5py.File(saved.path) as f:
        for base in ("Base", "OtherBase"):
            for zone in ("Zone1", "Zone2"):
                np.testing.assert_array_equal(
                    f[f"{base}/{zone}/FlowSolution_CellCenter/Pressure/ data"][:],
                    [0.25, 1.5, 2.75, 3.125],
                )
    with h5py.File(src.path, "r+") as f:
        del f["OtherBase/Zone2/GridCoordinates"]
        f["OtherBase/Zone2"].attrs["label"] = b"Zone_t"
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


def test_cgns_indexed_solution_cannot_be_treated_as_dense(tmp_path: Path) -> None:
    src = _source(tmp_path)
    with h5py.File(src.path, "r+") as hf:
        points = hf.create_group("Base/Zone1/FlowSolution/PointList")
        points.attrs["label"] = b"IndexArray_t"
        points[" data"] = [4, 3, 2, 1]
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


@pytest.mark.parametrize("field", ["ElementRange", "ElementConnectivity"])
def test_cgns_fractional_indices_never_truncate(tmp_path: Path, field: str) -> None:
    src = _source(tmp_path)
    with h5py.File(src.path, "r+") as hf:
        group = hf[f"Base/Zone1/A/{field}"]
        data = group[" data"][:].astype(float)
        data[0] += 0.5
        del group[" data"]
        group[" data"] = data
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


@pytest.mark.parametrize("kind", ["bad_points", "bad_blocks", "shift", "unsupported"])
def test_cgns_invalid_export_cannot_drop_or_shift_pressure(tmp_path: Path, kind: str) -> None:
    src = hop("cae.cgns_read", _source(tmp_path), tmp_path)
    mesh = src.payload
    if kind == "bad_points":
        mesh.point_data["Velocity"] = np.zeros((3, 3))
    elif kind == "bad_blocks":
        mesh.cell_data["Pressure"].pop()
    elif kind == "shift":
        mesh.cell_data["Pressure"] = [np.zeros(1), np.ones(3)]
    else:
        mesh.cell_data["Pressure"] = [np.zeros(2, dtype=complex)] * 2
    with pytest.raises(EngiBridgeError, match="Velocity|Pressure"):
        hop("cae.cgns_write", src, tmp_path)
