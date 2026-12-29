"""CGNS zone identity, local connectivity and solution location through VTU."""

from pathlib import Path

import numpy as np
import pytest
from test_engineering_accuracy import hop

from engibridge.converters.base import Artifact
from engibridge.converters.cae.common import import_meshio
from engibridge.core.errors import EngiBridgeError

h5py = pytest.importorskip("h5py")


def source(path: Path) -> Artifact:
    with h5py.File(path, "w") as f:
        base = f.create_group("Cooling")
        base[" data"] = [3, 3]
        for idx, name in enumerate(["Fluid", "Solid"]):
            zone = base.create_group(name)
            zone[" data"] = [[4], [1], [0]]
            zone["ZoneType/ data"] = np.frombuffer(b"Unstructured", dtype="i1")
            points = np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1.0]])
            if idx:
                points[:, 2] *= -1
            for axis, values in zip("XYZ", points.T, strict=True):
                zone[f"GridCoordinates/Coordinate{axis}/ data"] = values
            zone["Volume/ data"] = [10, 0]
            zone["Volume/ElementConnectivity/ data"] = [1, 3, 2, 4] if idx else [1, 2, 3, 4]
            zone["Volume/ElementRange/ data"] = [1, 1]
            zone["FlowSolution/Temperature/ data"] = np.arange(4.0) + 273.125 + idx * 10
            zone["FlowSolution2/GridLocation/ data"] = np.frombuffer(b"CellCenter", dtype="i1")
            zone["FlowSolution2/Pressure/ data"] = [100.125 + idx]
    return Artifact.file("cgns", path)


def via_vtu(tmp_path: Path, src: Artifact) -> Artifact:
    mesh = hop("cae.cgns_read", src, tmp_path)
    return hop("cae.vtu_read", hop("cae.vtu_write", mesh, tmp_path), tmp_path)


def test_multizone_coincident_interface_and_fields(tmp_path: Path) -> None:
    src = source(tmp_path / "cooling.cgns")
    merged = via_vtu(tmp_path, src)
    m = merged.payload
    np.testing.assert_array_equal(m.cells_dict["tetra"], [[0, 1, 2, 3], [4, 6, 5, 7]])
    np.testing.assert_array_equal(m.points[:3], m.points[4:7])
    np.testing.assert_array_equal(m.point_data["Temperature"][[0, 4]], [273.125, 283.125])
    back = hop("cae.cgns_write", merged, tmp_path)
    with h5py.File(back.path) as f:
        for i, name in enumerate(["Fluid", "Solid"]):
            z = f["Cooling"][name]
            assert z.attrs["label"] == b"Zone_t"
            np.testing.assert_array_equal(z[" data"][:], [[4], [1], [0]])
            np.testing.assert_array_equal(
                z["GridElements/ElementConnectivity/ data"][:], [1, 3, 2, 4] if i else [1, 2, 3, 4]
            )
            assert z["FlowSolution_CellCenter/Pressure/ data"][0] == 100.125 + i
    result = hop("cae.cgns_read", back, tmp_path).payload
    np.testing.assert_array_equal(result.points, m.points)
    np.testing.assert_array_equal(result.cell_data_dict["Pressure"]["tetra"], [100.125, 101.125])


def test_multizone_preserves_zone_specific_field(tmp_path: Path) -> None:
    src = source(tmp_path / "fields.cgns")
    with h5py.File(src.path, "r+") as f:
        del f["Cooling/Solid/FlowSolution2"]
    loaded = via_vtu(tmp_path, src)
    assert np.isnan(loaded.payload.cell_data_dict["Pressure"]["tetra"][1])
    out = hop("cae.cgns_write", loaded, tmp_path)
    with h5py.File(out.path) as f:
        assert "FlowSolution_CellCenter" not in f["Cooling/Solid"]
        assert f["Cooling/Fluid/FlowSolution_CellCenter/Pressure/ data"][0] == 100.125


@pytest.mark.parametrize("fault", ["cross", "missing", "wrong_id", "fractional"])
def test_zone_markers_and_cross_zone_connectivity(tmp_path: Path, fault: str) -> None:
    loaded = via_vtu(tmp_path, source(tmp_path / "bad.cgns"))
    m = loaded.payload
    key = next(k for k in m.point_data if k.startswith("EngiBridge:CGNS:"))
    if fault == "cross":
        m.cells[0].data[0, 0] = 4
    elif fault == "missing":
        del m.cell_data[key]
    elif fault == "fractional":
        m.point_data[key] = m.point_data[key].astype(float) + 0.1
    else:
        m.point_data[key][0] = 0
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_write", loaded, tmp_path)


@pytest.mark.parametrize("fault", ["local", "counts", "structured", "missing_coords"])
def test_bad_zone_is_not_accepted_after_merging(tmp_path: Path, fault: str) -> None:
    src = source(tmp_path / "bad.cgns")
    with h5py.File(src.path, "r+") as f:
        z = f["Cooling/Fluid"]
        if fault == "local":
            z["Volume/ElementConnectivity/ data"][0] = 5
        elif fault == "counts":
            z[" data"][0, 0] = 5
        elif fault == "missing_coords":
            z.attrs["label"] = b"Zone_t"
            del z["GridCoordinates"]
        else:
            del z["ZoneType/ data"]
            z["ZoneType/ data"] = np.frombuffer(b"Structured", dtype="i1")
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


@pytest.mark.parametrize(("kind", "n"), [("wedge15", 15), ("pyramid13", 13)])
def test_vtu_missing_meshio_dimension(tmp_path: Path, kind: str, n: int) -> None:
    mesh = import_meshio().Mesh(np.eye(n, 3), [(kind, np.arange(n)[None, :])])
    out = hop("cae.vtu_write", Artifact.memory("@mesh", mesh), tmp_path)
    back = hop("cae.vtu_read", out, tmp_path)
    np.testing.assert_array_equal(back.payload.cells_dict[kind], np.arange(n)[None, :])


def test_boundary_sections_and_volume_only_solution(tmp_path: Path) -> None:
    src = source(tmp_path / "faces.cgns")
    with h5py.File(src.path, "r+") as f:
        for name in ["Fluid", "Solid"]:
            zone = f["Cooling"][name]
            zone["Skin/ data"] = [5, 0]
            zone["Skin/ElementRange/ data"] = [2, 2]
            zone["Skin/ElementConnectivity/ data"] = [1, 2, 3]
    loaded = via_vtu(tmp_path, src)
    assert np.isnan(loaded.payload.cell_data_dict["Pressure"]["triangle"]).all()
    out = hop("cae.cgns_write", loaded, tmp_path)
    with h5py.File(out.path) as f:
        assert f["Cooling/Fluid/FlowSolution_CellCenter/Pressure/ data"].shape == (1,)
        assert f["Cooling/Fluid/GridElements_1/ data"][0] == 5


def test_cgns_has_native_hdf_nodes(tmp_path: Path) -> None:
    mesh = import_meshio().Mesh(np.vstack([np.zeros(3), np.eye(3)]), [("tetra", [[0, 1, 2, 3]])])
    out = hop("cae.cgns_write", Artifact.memory("@mesh", mesh), tmp_path)
    with h5py.File(out.path) as f:
        assert f.attrs["name"] == b"HDF5 MotherNode"
        assert f["Base"].attrs["label"] == b"CGNSBase_t"
        assert f["Base/Zone1/GridElements"].attrs["label"] == b"Elements_t"
        assert f["Base/Zone1/ZoneType/ data"][:].tobytes() == b"Unstructured"
        np.testing.assert_array_equal(f["Base/Zone1/ data"][:], [[4], [1], [0]])


def test_large_cgns_can_open_without_hdf5_compression_filters(tmp_path: Path) -> None:
    import gmsh

    # Independent 10-node tetrahedra with a connectivity array over 4 KiB.
    corners = np.vstack([np.zeros(3), np.eye(3)])
    mid = [
        (corners[i] + corners[j]) / 2 for i, j in [(0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)]
    ]
    one = np.vstack([corners, mid])
    pts = np.vstack([one + [i * 2, 0, 0] for i in range(64)])
    mesh = import_meshio().Mesh(pts, [("tetra10", np.arange(640).reshape(64, 10))])
    out = hop("cae.cgns_write", Artifact.memory("@mesh", mesh), tmp_path)
    with h5py.File(out.path) as f:
        assert f["Base/Zone1/GridElements/ElementConnectivity/ data"].compression is None
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        if "cgns" in gmsh.option.getString("General.BuildOptions").lower().split():
            gmsh.open(str(out.path))
            assert len(gmsh.model.mesh.getNodes()[0]) == 640
            assert len(gmsh.model.mesh.getElementsByType(11)[0]) == 64
    finally:
        gmsh.finalize()


def test_multi_zone_quadratic(tmp_path: Path) -> None:
    src = source(tmp_path / "quadratic.cgns")
    with h5py.File(src.path, "r+") as f:
        for z in f["Cooling"].values():
            if not isinstance(z, h5py.Group):
                continue
            for k in "XYZ":
                node = z["GridCoordinates/Coordinate" + k]
                v = node[" data"][:]
                del node[" data"]
                node[" data"] = np.r_[v, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
            z[" data"][0, 0] = 10
            z["Volume/ data"][0] = 11
            del z["Volume/ElementConnectivity/ data"]
            z["Volume/ElementConnectivity/ data"] = np.arange(1, 11)
            del z["FlowSolution/Temperature/ data"]
            z["FlowSolution/Temperature/ data"] = np.arange(10.0) + 273
    mesh = via_vtu(tmp_path, src)
    np.testing.assert_array_equal(mesh.payload.cells_dict["tetra10"], np.arange(20).reshape(2, 10))
    out = hop("cae.cgns_write", mesh, tmp_path)
    with h5py.File(out.path) as f:
        for zone in ["Fluid", "Solid"]:
            z = f["Cooling"][zone]
            np.testing.assert_array_equal(
                z["GridElements/ElementConnectivity/ data"][:], np.arange(1, 11)
            )
            np.testing.assert_array_equal(
                z["FlowSolution/Temperature/ data"][:], np.arange(10.0) + 273
            )


def test_bad_metadata_type_must_not_be_truncated(tmp_path: Path) -> None:
    src = source(tmp_path / "badtype.cgns")
    with h5py.File(src.path, "r+") as f:
        del f["Cooling/Solid/Volume/ data"]
        f["Cooling/Solid/Volume/ data"] = [10.5, 0]
    with pytest.raises(EngiBridgeError):
        hop("cae.cgns_read", src, tmp_path)


@pytest.mark.parametrize("fmt", ["gmsh", "vtu", "vtk", "xdmf"])
def test_multi_zone_text_sensitive_names(tmp_path: Path, fmt: str) -> None:
    src = source(tmp_path / "two.cgns")
    with h5py.File(src.path, "r+") as f:
        f["Cooling"].move("Fluid", "Air & coolant")
    first = hop("cae.cgns_read", src, tmp_path)
    middle = hop("cae." + fmt + "_write", first, tmp_path)
    back = hop("cae." + fmt + "_read", middle, tmp_path)
    result = hop("cae.cgns_write", back, tmp_path)
    with h5py.File(result.path) as f:
        fluid = f["Cooling/Air & coolant"]
        solid = f["Cooling/Solid"]
        np.testing.assert_array_equal(
            fluid["FlowSolution/Temperature/ data"][:], np.arange(4.0) + 273.125
        )
        assert solid["FlowSolution_CellCenter/Pressure/ data"][0] == 101.125


def test_zone_recovery_after_reordering(tmp_path: Path) -> None:
    loaded = via_vtu(tmp_path, source(tmp_path / "merged.cgns"))
    m = loaded.payload
    order = np.array([0, 4, 1, 5, 2, 6, 3, 7])
    m.points = m.points[order]
    for key in m.point_data:
        m.point_data[key] = m.point_data[key][order]
    m.cells[0].data = np.argsort(order)[m.cells[0].data[::-1]]
    for values in m.cell_data.values():
        values[0] = values[0][::-1]
    back = hop("cae.cgns_write", loaded, tmp_path)
    with h5py.File(back.path) as f:
        np.testing.assert_array_equal(
            f["Cooling/Solid/GridElements/ElementConnectivity/ data"][:], [1, 3, 2, 4]
        )
        assert f["Cooling/Fluid/FlowSolution_CellCenter/Pressure/ data"][0] == 100.125


@pytest.mark.parametrize("fmt", ["xdmf", "vtu", "gmsh", "vtk"])
def test_cooling_quadratic_multizone_exchange(tmp_path: Path, fmt: str) -> None:
    path = Path(__file__).resolve().parents[2] / "docs/samples/cooling.cgns"
    first = hop("cae.cgns_read", Artifact.file("cgns", path), tmp_path)
    mid = hop(f"cae.{fmt}_write", first, tmp_path)
    loaded = hop(f"cae.{fmt}_read", mid, tmp_path)
    result = hop("cae.cgns_write", loaded, tmp_path)
    with h5py.File(result.path) as f, h5py.File(path) as source_file:
        for name in ("Fluid", "Solid"):
            a, b = source_file["Cooling"][name], f["Cooling"][name]
            for key in [
                "GridElements/ElementConnectivity",
                "GridElements",
                "GridCoordinates/CoordinateX",
                "GridCoordinates/CoordinateY",
                "GridCoordinates/CoordinateZ",
                "FlowSolution/Temperature",
                "FlowSolution_CellCenter/Pressure",
            ]:
                np.testing.assert_array_equal(a[key + "/ data"][:], b[key + "/ data"][:])


def test_cgns_vector_fields_use_scalar_components(tmp_path: Path) -> None:
    mesh = import_meshio().Mesh(
        np.vstack([np.zeros(3), np.eye(3)]),
        [("tetra", [[0, 1, 2, 3]])],
        point_data={
            "gmsh:dim_tags": np.arange(8).reshape(4, 2),
            "Velocity": np.arange(12.0).reshape(4, 3),
        },
        cell_data={"Stress": [np.arange(9.0).reshape(1, 3, 3)]},
    )
    out = hop("cae.cgns_write", Artifact.memory("@mesh", mesh), tmp_path)
    with h5py.File(out.path) as f:
        zone = f["Base/Zone1"]
        for label in ["FlowSolution", "FlowSolution_CellCenter"]:
            for g in zone[label].values():
                if g.attrs["label"] == b"DataArray_t":
                    assert g[" data"].ndim == 1
        np.testing.assert_array_equal(zone["FlowSolution/VelocityX/ data"][:], [0, 3, 6, 9])
    back = hop("cae.cgns_read", out, tmp_path).payload
    for key in mesh.point_data:
        np.testing.assert_array_equal(back.point_data[key], mesh.point_data[key])
    np.testing.assert_array_equal(back.cell_data["Stress"][0], mesh.cell_data["Stress"][0])
