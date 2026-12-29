"""Numerical acceptance cases for CAD, surface and simulation interchange."""

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import gmsh
import meshio
import numpy as np
import pytest
import trimesh
from test_offline_zero_software import _TestCtx

from engibridge.converters.base import Artifact
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.graph import ConversionGraph
from engibridge.engines.base import EngineRegistry
from engibridge.engines.python_libs import PYTHON_LIB_PROBES


def hop(name: str, source: Artifact, root: Path, **opts: object) -> Artifact:
    converter = ConverterRegistry.discover().get(name)()
    ctx = _TestCtx(root / name, "精度样件")
    ctx.options.update(opts)
    out = converter.convert(source, ctx)
    converter.validate_output(out)
    return out


@pytest.mark.parametrize("cavity", [False, True])
def test_cad_preserves_submillimetres_and_voids(tmp_path: Path, cavity: bool) -> None:
    path = tmp_path / "实体.brep"
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        if cavity:
            occ.cut([(3, occ.addBox(0, 0, 0, 10, 10, 10))], [(3, occ.addBox(2, 2, 2, 6, 6, 6))])
        else:
            occ.addBox(1e6, 2e6, 3e6, 1.2345, 2.3456, 0.1234)
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    mesh = hop("cad.gmsh_brep_to_trimesh", Artifact.file("brep", path), tmp_path).payload
    assert mesh.is_watertight and mesh.is_winding_consistent
    if cavity:
        assert mesh.volume == pytest.approx(1000 - 216, abs=1e-7)
    else:
        np.testing.assert_allclose(mesh.extents, [1.2345, 2.3456, 0.1234], rtol=0, atol=1e-8)


@pytest.mark.parametrize(("unit", "factor"), [("inch", 25.4), ("micron", 0.001), ("meter", 1000.0)])
def test_3mf_units_include_instance_offsets(tmp_path: Path, unit: str, factor: float) -> None:
    mesh = trimesh.creation.box(extents=[2, 4, 6])
    scene = trimesh.Scene()
    scene.add_geometry(mesh, transform=trimesh.transformations.translation_matrix([3, 7, 11]))
    src = tmp_path / "source.3mf"
    scene.export(str(src))
    path = tmp_path / "单位.3mf"
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(path, "w") as out:
        for name in z.namelist():
            out.writestr(
                name, z.read(name).replace(b'unit="millimeter"', f'unit="{unit}"'.encode())
            )
    result = hop("mesh.threemf_read", Artifact.file("3mf", path), tmp_path)
    np.testing.assert_allclose(
        result.payload.bounds, np.array([[2, 5, 8], [4, 9, 14]]) * factor, rtol=1e-11
    )
    back = hop("mesh.threemf_write", result, tmp_path)
    np.testing.assert_allclose(trimesh.load(back.path).bounds, result.payload.bounds, rtol=1e-10)


@pytest.mark.parametrize("fmt", ["obj", "off", "amf"])
def test_fine_mesh_coordinates(tmp_path: Path, fmt: str) -> None:
    mesh = trimesh.creation.box(extents=[1.1234567890123, 2.1234567890123, 3.25])
    mesh.apply_translation([1e5, 2e5, 0])
    out = hop("mesh." + fmt + "_write", Artifact.memory("@trimesh", mesh), tmp_path)
    back = hop("mesh." + fmt + "_read", out, tmp_path)
    np.testing.assert_allclose(back.payload.bounds, mesh.bounds, atol=1e-12, rtol=0)


def test_textured_obj_includes_its_material_and_texture(tmp_path: Path) -> None:
    from PIL import Image

    mesh = trimesh.creation.box()
    mesh.visual = trimesh.visual.TextureVisuals(
        uv=np.zeros((8, 2)), image=Image.new("RGB", (8, 8), "red")
    )
    result = hop("mesh.obj_write", Artifact.memory("@trimesh", mesh), tmp_path)
    assert any(p.suffix == ".mtl" for p in result.extra_files)
    assert any(p.suffix.lower() == ".png" for p in result.extra_files)
    assert set(result.extra_files) == set(result.path.parent.iterdir()) - {result.path}


def tet() -> meshio.Mesh:
    return meshio.Mesh(
        np.array([[0.0, 0, 0], [1.234567890123456, 0, 0], [0, 1, 0], [0, 0, 3]]),
        [("tetra", np.array([[0, 1, 2, 3]]))],
        point_data={"温度": np.array([0.5, 3.3, -2.1, 1234.567890123456])},
        cell_data={"medit:ref": [np.array([71])]},
    )


@pytest.mark.parametrize("fmt", ["xdmf", "medit"])
def test_cae_exchange(tmp_path: Path, fmt: str) -> None:
    m = tet()
    out = hop(f"cae.{fmt}_write", Artifact.memory("@mesh", m), tmp_path)
    assert detect(out.path).format_id == fmt
    if fmt == "xdmf":
        assert all(el.get("Format") == "XML" for el in ET.parse(out.path).iter("DataItem"))
    back = hop(f"cae.{fmt}_read", out, tmp_path).payload
    np.testing.assert_array_equal(back.points, m.points)
    np.testing.assert_array_equal(back.cells_dict["tetra"], m.cells_dict["tetra"])
    np.testing.assert_array_equal(back.cell_data["medit:ref"][0], [71])
    if fmt == "xdmf":
        np.testing.assert_array_equal(back.point_data["温度"], m.point_data["温度"])
    reg = ConverterRegistry.discover()
    graph = ConversionGraph(reg.all(), EngineRegistry(PYTHON_LIB_PROBES).refresh())
    for source, target in [(fmt, "vtu"), ("vtu", fmt), (fmt, "stl"), ("step", fmt)]:
        route = graph.find_route(source, target)
        assert route and route.available and graph.find_route(source, target).id == route.id


@pytest.mark.parametrize("fmt", ["xdmf", "medit"])
def test_invalid_exchange(tmp_path: Path, fmt: str) -> None:
    bad = tmp_path / "bad.mesh"
    bad.write_bytes(b"<truncated>")
    with pytest.raises(EngiBridgeError) as exc:
        hop(f"cae.{fmt}_read", Artifact.file(fmt, bad), tmp_path)
    assert exc.value.code == ErrorCode.CONVERSION_FAILED
    with pytest.raises(EngiBridgeError):
        hop(
            f"cae.{fmt}_write",
            Artifact.memory("@mesh", meshio.Mesh(np.zeros((0, 3)), [])),
            tmp_path,
        )


@pytest.mark.parametrize("fault", ["negative", "overflow", "nan"])
def test_corrupt_cae_does_not_export(tmp_path: Path, fault: str) -> None:
    m = tet()
    if fault == "nan":
        m.points[0, 0] = np.nan
    else:
        m.cells[0].data[0, 0] = -1 if fault == "negative" else 4
    for name in ["cae.vtu_write", "cae.mesh_to_trimesh", "cae.mesh_to_table"]:
        with pytest.raises(EngiBridgeError) as exc:
            hop(name, Artifact.memory("@mesh", m), tmp_path)
        assert exc.value.code == ErrorCode.CONVERSION_FAILED


def test_quadratic_surface_keeps_midpoints(tmp_path: Path) -> None:
    pts = np.array(
        [[0.0, 0, 0], [1.0, 0, 0], [0, 1, 0], [0.5, 0, 0.1], [0.5, 0.5, 0.2], [0, 0.5, 0.1]]
    )
    mesh = meshio.Mesh(pts, [("triangle6", np.arange(6)[None, :])])
    result = hop("cae.mesh_to_trimesh", Artifact.memory("@mesh", mesh), tmp_path).payload
    assert len(result.faces) == 4
    np.testing.assert_array_equal(result.vertices, pts)


def test_two_tetrahedra_opposite_winding(tmp_path: Path) -> None:
    mesh = meshio.Mesh(
        np.array([[0.0, 0, 0], [1.0, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, -1]]),
        [("tetra", np.array([[0, 1, 2, 3], [0, 1, 2, 4]]))],
    )
    result = hop("cae.mesh_to_trimesh", Artifact.memory("@mesh", mesh), tmp_path).payload
    assert result.is_watertight and result.is_winding_consistent
    assert result.volume == pytest.approx(1 / 3)


def test_stl_refuses_collapsed_binary_facets(tmp_path: Path) -> None:
    part = trimesh.creation.box(extents=[0.01, 1.0, 1.0])
    part.apply_translation([1e6, 1e6, 1e6])
    a = Artifact.memory("@trimesh", part)
    with pytest.raises(EngiBridgeError, match="ASCII"):
        hop("mesh.stl_write", a, tmp_path)
    text = hop("mesh.stl_write", a, tmp_path, stl_ascii=True)
    result = hop("mesh.stl_read", text, tmp_path)
    np.testing.assert_allclose(result.payload.extents, part.extents, rtol=1e-8)


def test_reject_invalid_surface_index(tmp_path: Path) -> None:
    m = trimesh.Trimesh(
        vertices=[[0.0, 0, 0], [1, 0, 0], [0, 1, 0]], faces=[[0, 1, 3]], process=False
    )
    with pytest.raises(EngiBridgeError):
        hop("mesh.obj_write", Artifact.memory("@trimesh", m), tmp_path)


def test_medit_rejects_partial_mesh(tmp_path: Path) -> None:
    m = meshio.Mesh(
        np.zeros((6, 3)),
        [("triangle", np.array([[0, 1, 2]])), ("triangle6", np.arange(6)[None, :])],
    )
    with pytest.raises(EngiBridgeError, match="triangle6"):
        hop("cae.medit_write", Artifact.memory("@mesh", m), tmp_path)


def test_tetra10_curved_skin(tmp_path: Path) -> None:
    points = np.array(
        [
            [0.0, 0, 0],
            [1, 0, 0],
            [0, 1, 0],
            [0, 0, 1],
            [0.5, 0, 0],
            [0.5, 0.5, 0],
            [0, 0.5, 0],
            [0, 0, 0.5],
            [0.5, 0, 0.5],
            [0, 0.5, 0.5],
        ]
    )
    m = meshio.Mesh(points, [("tetra10", np.arange(10)[None, :])])
    tm = hop("cae.mesh_to_trimesh", Artifact.memory("@mesh", m), tmp_path).payload
    assert len(tm.vertices) == 10 and len(tm.faces) == 16 and tm.is_volume
    assert tm.volume == pytest.approx(1 / 6)


def test_su2_boundary_labels_remain_attached_to_faces(tmp_path: Path) -> None:
    m = meshio.Mesh(
        tet().points,
        [("tetra", [[0, 1, 2, 3]]), ("triangle", [[0, 1, 2], [0, 1, 3], [1, 2, 3]])],
        cell_data={"su2:tag": [np.array([0]), np.array([91, 7, 91])]},
    )
    path = hop("cae.su2_write", Artifact.memory("@mesh", m), tmp_path)
    back = hop("cae.su2_read", path, tmp_path).payload
    pairs = {
        tuple(row): tag
        for row, tag in zip(
            back.cells_dict["triangle"], back.cell_data_dict["su2:tag"]["triangle"], strict=True
        )
    }
    assert pairs == {(0, 1, 2): 91, (0, 1, 3): 7, (1, 2, 3): 91}


def test_cgns_field_order_follows_element_range(tmp_path: Path) -> None:
    points = np.arange(36 * 3, dtype=float).reshape(36, 3)
    cells = [("triangle", np.array([[i, i + 1, i + 2]])) for i in range(0, 36, 3)]
    m = meshio.Mesh(points, cells, cell_data={"stress": [np.array([i * 3]) for i in range(12)]})
    path = hop("cae.cgns_write", Artifact.memory("@mesh", m), tmp_path)
    back = hop("cae.cgns_read", path, tmp_path).payload
    np.testing.assert_array_equal(
        back.cells_dict["triangle"][:, 0], back.cell_data_dict["stress"]["triangle"]
    )


@pytest.mark.parametrize("fmt", ["su2", "cgns"])
def test_mixed_unsupported_cell_never_disappears(tmp_path: Path, fmt: str) -> None:
    # CGNS supports quadratic faces now, so exercise a cubic face there.
    kind, width = ("triangle10", 10) if fmt == "cgns" else ("triangle6", 6)
    m = meshio.Mesh(
        np.zeros((width, 3)),
        [("tetra", np.array([[0, 1, 2, 3]])), (kind, np.arange(width)[None, :])],
    )
    with pytest.raises(EngiBridgeError, match=kind):
        hop(f"cae.{fmt}_write", Artifact.memory("@mesh", m), tmp_path)


def test_bad_manufacturing_units(tmp_path: Path) -> None:
    part = trimesh.creation.box()
    a = hop("mesh.amf_write", Artifact.memory("@trimesh", part), tmp_path)
    a.path.write_bytes(a.path.read_bytes().replace(b"millimeter", b"unrecognized"))
    with pytest.raises(EngiBridgeError, match="单位"):
        hop("mesh.amf_read", a, tmp_path)


SURFACE = ("stl", "obj", "ply", "off", "amf", "3mf", "gltf", "glb")
VOLUME = (
    "msh_gmsh",
    "msh_fluent",
    "vtk",
    "vtu",
    "inp",
    "bdf",
    "cgns",
    "med",
    "su2",
    "avsucd",
    "tecplot",
    "xdmf",
    "medit",
    "netgen",
    "ugrid",
    "ugrid_binary",
)


@pytest.mark.parametrize("src", SURFACE + VOLUME)
def test_directed_exchange_matrix(tmp_path: Path, src: str) -> None:
    """Every ordered pair in the same family must re-open with the expected geometry."""
    reg = ConverterRegistry.discover()
    edges = {(c.source, c.target): c.id for c in reg.all()}
    if src in VOLUME:
        hub = "@mesh"
        raw = meshio.Mesh(
            np.array([[0.0, 0, 0], [40.0, 0, 0], [0, 25.0, 0], [0, 0, 15.0]]),
            [("tetra", [[0, 1, 2, 3]])],
        )
        family = VOLUME
    else:
        hub = "@trimesh"
        raw = trimesh.creation.box(extents=[40.0, 25.0, 15.0])
        family = SURFACE
    first = hop(edges[hub, src], Artifact.memory(hub, raw), tmp_path)
    for target in family:
        if src == target:
            continue
        work = tmp_path / target
        loaded = hop(edges[src, hub], first, work)
        saved = hop(edges[hub, target], loaded, work)
        assert detect(saved.path).format_id == target
        result = hop(edges[target, hub], saved, work).payload
        if target in VOLUME:
            assert result.cells_dict["tetra"].shape == (1, 4)
            vertices = result.points[result.cells_dict["tetra"][0]]
            assert abs(np.linalg.det(vertices[1:] - vertices[0])) / 6 == pytest.approx(2500.0)
            np.testing.assert_allclose(result.points.max(axis=0), [40, 25, 15])
        else:
            mesh = result.to_geometry() if isinstance(result, trimesh.Scene) else result
            assert len(mesh.faces) == 12 and mesh.volume == pytest.approx(15000.0)
            np.testing.assert_allclose(mesh.extents, [40, 25, 15])


def test_tecplot_node_and_cell_fields_can_share_name(tmp_path: Path) -> None:
    m = tet()
    m.point_data = {"medit:ref": np.array([7, 3, 5, 4])}
    out = hop("cae.tecplot_write", Artifact.memory("@mesh", m), tmp_path)
    back = hop("cae.tecplot_read", out, tmp_path).payload
    np.testing.assert_array_equal(back.point_data["medit:ref"], [7, 3, 5, 4])
    np.testing.assert_array_equal(back.cell_data["medit:ref_cell"][0], [71])


def test_open_shell_cannot_create_empty_su2(tmp_path: Path) -> None:
    sheet = trimesh.Trimesh(
        vertices=[[0.0, 0, 0], [1.0, 0, 1.0], [0, 1.0, 0]], faces=[[0, 1, 2]], process=False
    )
    with pytest.raises(EngiBridgeError, match="封闭"):
        hop("cae.surface_su2", Artifact.memory("@trimesh", sheet), tmp_path)
    mesh = hop("cae.trimesh_to_mesh", Artifact.memory("@trimesh", sheet), tmp_path)
    with pytest.raises(EngiBridgeError, match="体单元"):
        hop("cae.su2_write", mesh, tmp_path)


def test_su2_no_bypass_when_volume_engine_missing() -> None:
    reg = ConverterRegistry.discover()
    engines = EngineRegistry(PYTHON_LIB_PROBES).refresh()
    del engines["py:gmsh"]
    graph = ConversionGraph(reg.all(), engines)
    assert not graph.find_route("stl", "su2").available
    assert graph.find_route("vtu", "su2").available


@pytest.mark.parametrize("src", SURFACE + VOLUME)
def test_surface_simulation_matrix(tmp_path: Path, src: str) -> None:
    reg = ConverterRegistry.discover()
    graph = ConversionGraph(reg.all(), EngineRegistry(PYTHON_LIB_PROBES).refresh())
    edges = {(c.source, c.target): c.id for c in reg.all()}
    if src in SURFACE:
        hub = "@trimesh"
        raw = trimesh.creation.box(extents=[40.0, 25.0, 15.0])
        targets = VOLUME
    else:
        hub = "@mesh"
        raw = meshio.Mesh(
            np.array([[0.0, 0, 0], [40.0, 0, 0], [0, 25.0, 0], [0, 0, 15.0]]),
            [("tetra", [[0, 1, 2, 3]])],
        )
        targets = SURFACE
    first = hop(edges[hub, src], Artifact.memory(hub, raw), tmp_path)
    for dst in targets:
        route = graph.find_route(src, dst)
        assert route and route.available and route.id == graph.find_route(src, dst).id
        work = tmp_path / dst
        a = first
        for step in route.hops:
            a = hop(step.converter_id, a, work)
        assert detect(a.path).format_id == dst
        if dst in SURFACE:
            result = hop(edges[dst, "@trimesh"], a, work).payload
            m = result.to_geometry() if isinstance(result, trimesh.Scene) else result
            assert len(m.faces) == 4 and m.volume == pytest.approx(2500)
            np.testing.assert_allclose(m.extents, [40, 25, 15])
        else:
            back = hop(edges[dst, "@mesh"], a, work).payload
            assert back.cells_dict["triangle"].shape == (12, 3)
            np.testing.assert_allclose(np.ptp(back.points, axis=0), [40, 25, 15])
            if dst == "su2":
                t = back.points[back.cells_dict["tetra"]]
                vols = np.linalg.det(t[:, 1:] - t[:, :1]) / 6
                assert vols.min() > 0 and vols.sum() == pytest.approx(15000)


def test_su2_desktop_without_scipy_graph(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trimesh.graph, "csgraph", None)
    sphere = trimesh.creation.icosphere(subdivisions=2, radius=10)
    output = hop("cae.surface_su2", Artifact.memory("@trimesh", sphere), tmp_path)
    back = meshio.read(output.path)
    assert len(back.cells_dict["triangle"]) == len(sphere.faces)
    assert len(back.cells_dict["tetra"]) > 0
    other = sphere.copy().apply_translation([35.0, 0, 0])
    with pytest.raises(EngiBridgeError, match="单个封闭"):
        hop(
            "cae.surface_su2",
            Artifact.memory("@trimesh", trimesh.util.concatenate([sphere, other])),
            tmp_path,
        )


def test_vtu_field_names_survive_windows_codepage(tmp_path: Path) -> None:
    name = '温度 & "测点" <μm>'
    mesh = meshio.Mesh(
        np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]]),
        [("triangle", [[0, 1, 2]])],
        point_data={name: np.array([1.0, 2.0, 3.0])},
        cell_data={"应力": [np.array([2.5])]},
    )
    saved = hop("cae.vtu_write", Artifact.memory("@mesh", mesh), tmp_path)
    assert saved.path.read_bytes().isascii()
    restored = meshio.vtu.read(saved.path)
    np.testing.assert_array_equal(restored.point_data[name], mesh.point_data[name])
    np.testing.assert_array_equal(restored.cell_data["应力"][0], [2.5])
    assert list(mesh.point_data) == [name]
