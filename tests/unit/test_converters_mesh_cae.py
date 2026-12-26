"""Unit and round-trip tests for 3D Mesh (@trimesh) and CAE (@mesh) converters."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import pytest

from engibridge.converters.base import Artifact, Fidelity
from engibridge.converters.cae.bridges import _extract_surface_triangles
from engibridge.converters.cae.cdb_conv import parse_cdb_text
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.graph import ConversionGraph
from engibridge.engines.base import EngineKind, EngineStatus

EXPECTED_MESH_IDS: set[str] = {
    "mesh.stl_read",
    "mesh.stl_write",
    "mesh.obj_read",
    "mesh.obj_write",
    "mesh.ply_read",
    "mesh.ply_write",
    "mesh.off_read",
    "mesh.off_write",
    "mesh.threemf_read",
    "mesh.threemf_write",
    "mesh.glb_read",
    "mesh.glb_write",
    "mesh.gltf_read",
    "mesh.gltf_write",
}

EXPECTED_CAE_IDS: set[str] = {
    "cae.gmsh_read",
    "cae.gmsh_write",
    "cae.fluent_read",
    "cae.fluent_write",
    "cae.vtk_read",
    "cae.vtk_write",
    "cae.vtu_read",
    "cae.vtu_write",
    "cae.inp_read",
    "cae.inp_write",
    "cae.bdf_read",
    "cae.bdf_write",
    "cae.cgns_read",
    "cae.cgns_write",
    "cae.med_read",
    "cae.med_write",
    "cae.cdb_read",
    "cae.mesh_to_trimesh",
    "cae.trimesh_to_mesh",
    "cae.mesh_to_table",
}


@dataclass
class DummyContext:
    """Minimal ConversionContext implementation for unit tests."""

    work_dir: Path
    source_stem: str = "sample"
    job_id: str = "test-job"
    options: Mapping[str, Any] = field(default_factory=dict)
    cancelled: bool = False
    logs: list[tuple[str, str]] = field(default_factory=list)
    progress: list[tuple[float, str]] = field(default_factory=list)

    def report(self, fraction: float, message: str = "") -> None:
        self.progress.append((fraction, message))

    def log(
        self,
        level: Literal["debug", "info", "warning", "error"],
        message: str,
    ) -> None:
        self.logs.append((level, message))

    def check_cancelled(self) -> None:
        if self.cancelled:
            raise EngiBridgeError(ErrorCode.CANCELLED, "任务已取消。")

    def output_path(self, suffix: str) -> Path:
        norm = suffix if suffix.startswith(".") else f".{suffix}"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        return self.work_dir / f"{self.source_stem}{norm}"


def _sample_cdb_tet_and_hex() -> str:
    """Generate a valid ANSYS MAPDL CDB snippet with NBLOCK, ET, and EBLOCK."""
    hex_row = "".join(f"{v:8d}" for v in (1, 1, 1, 1, 0, 0, 0, 0, 8, 0, 1, 1, 2, 3, 4, 5, 6, 7, 8))
    deg_tet_row = "".join(
        f"{v:8d}" for v in (1, 1, 1, 1, 0, 0, 0, 0, 8, 0, 2, 1, 2, 3, 3, 5, 5, 5, 5)
    )
    quad_row = "".join(f"{v:8d}" for v in (1, 2, 1, 1, 0, 0, 0, 0, 4, 0, 3, 1, 2, 3, 4))
    return "\n".join(
        [
            "! Synthetic ANSYS MAPDL CDB fixture",
            "ET,1,SOLID185",
            "ET,2,SHELL181",
            "NBLOCK,6,SOLID,         8,         8",
            "(3i8,6e20.13)",
            "       1       0       0 0.0000000000000E+00 0.0000000000000E+00 0.0000000000000E+00",
            "       2       0       0 1.0000000000000E+00 0.0000000000000E+00 0.0000000000000E+00",
            "       3       0       0 1.0000000000000E+00 1.0000000000000E+00 0.0000000000000E+00",
            "       4       0       0 0.0000000000000E+00 1.0000000000000E+00 0.0000000000000E+00",
            "       5                 0.0000000000000D+00 0.0000000000000D+00 1.0000000000000D+00",
            "       6                 1.0000000000000D+00 0.0000000000000D+00 1.0000000000000D+00",
            "       7                 1.0000000000000D+00 1.0000000000000D+00 1.0000000000000D+00",
            "       8                 0.0000000000000D+00 1.0000000000000D+00 1.0000000000000D+00",
            "N,R5.3,LOC,       -1,",
            "EBLOCK,19,SOLID,         3,         3",
            "(19i8)",
            hex_row,
            deg_tet_row,
            quad_row,
            "-1",
            "FINISH",
            "",
        ]
    )


def _sample_cdb_tet10_continuation() -> str:
    """Generate a CDB snippet with a 10-node tetrahedron spanning a continuation line."""
    lines = [
        "ET,1,SOLID187",
        "NBLOCK,6,SOLID,10,10",
        "(3i8,6e20.13)",
        "1 0 0 0.0 0.0 0.0",
        "2 0 0 1.0 0.0 0.0",
        "3 0 0 0.0 1.0 0.0",
        "4 0 0 0.0 0.0 1.0",
        "5 0 0 0.5 0.0 0.0",
        "6 0 0 0.5 0.5 0.0",
        "7 0 0 0.0 0.5 0.0",
        "8 0 0 0.0 0.0 0.5",
        "9 0 0 0.5 0.0 0.5",
        "10 0 0 0.0 0.5 0.5",
        "-1",
        "EBLOCK,19,SOLID,1,1",
        "(19i8)",
        "1 1 1 1 0 0 0 0 10 0 1 1 2 3 4 5 6 7 8",
        "9 10",
        "-1",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 1. Lazy import & registry contract tests (always run)
# ---------------------------------------------------------------------------


def test_zero_heavy_top_level_imports() -> None:
    """Discovering mesh and cae packages must not import heavy numeric/mesh libraries."""
    code = (
        "import sys\n"
        "from engibridge.converters.registry import ConverterRegistry\n"
        "reg = ConverterRegistry.discover(package='engibridge.converters.mesh')\n"
        "reg2 = ConverterRegistry.discover(package='engibridge.converters.cae')\n"
        "heavy = {'trimesh', 'meshio', 'h5py', 'numpy'}\n"
        "loaded = sorted(heavy.intersection(sys.modules))\n"
        "assert not loaded, f'Unexpected top-level imports: {loaded}'\n"
        "print(len(reg.all()), len(reg2.all()))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"


def test_all_mesh_and_cae_converters_registered_with_valid_contracts() -> None:
    """Verify all 14 mesh + 20 cae converters register with valid fidelity and loss notes."""
    reg = ConverterRegistry.discover(mock=False)
    ids = {cls.id for cls in reg.all()}
    assert EXPECTED_MESH_IDS.issubset(ids)
    assert EXPECTED_CAE_IDS.issubset(ids)

    for cid in EXPECTED_MESH_IDS | EXPECTED_CAE_IDS:
        cls = reg.get(cid)
        if cls.fidelity == Fidelity.LOSSLESS:
            assert cls.loss_note == "", f"{cid} is LOSSLESS but has loss_note"
        else:
            assert cls.loss_note.strip(), f"{cid} is lossy but missing loss_note"
        assert len(cls.requires) > 0, f"{cid} must declare engine requirements"

    # Spot-check specific required metadata & engines
    assert reg.get("mesh.stl_write").fidelity == Fidelity.METADATA_LOSS
    assert reg.get("cae.fluent_write").fidelity == Fidelity.METADATA_LOSS
    assert reg.get("cae.inp_write").fidelity == Fidelity.METADATA_LOSS
    assert reg.get("cae.bdf_write").fidelity == Fidelity.METADATA_LOSS
    assert reg.get("cae.cgns_read").requires == ("py:meshio", "py:h5py")
    assert reg.get("cae.med_write").requires == ("py:meshio", "py:h5py")
    assert reg.get("cae.cdb_read").requires == ("py:meshio",)
    assert reg.get("cae.mesh_to_trimesh").fidelity == Fidelity.STRUCTURE_LOSS
    assert reg.get("cae.trimesh_to_mesh").fidelity == Fidelity.METADATA_LOSS
    assert reg.get("cae.mesh_to_table").fidelity == Fidelity.STRUCTURE_LOSS


def test_conversion_graph_routes_across_mesh_and_cae_hubs() -> None:
    """Verify ConversionGraph resolves direct and cross-hub routes deterministically."""
    reg = ConverterRegistry.discover(mock=False)
    engines = {
        eid: EngineStatus(id=eid, name=eid, kind=EngineKind.PYTHON_LIB, available=True)
        for eid in ("py:trimesh", "py:meshio", "py:h5py", "py:numpy")
    }
    graph = ConversionGraph(reg.all(), engines)

    stl_routes = {r.target: r for r in graph.routes_from("stl")}
    assert "glb" in stl_routes and stl_routes["glb"].available
    assert "vtu" in stl_routes and stl_routes["vtu"].available
    assert [h.converter_id for h in stl_routes["vtu"].hops] == [
        "mesh.stl_read",
        "cae.trimesh_to_mesh",
        "cae.vtu_write",
    ]

    cdb_routes = {r.target: r for r in graph.routes_from("cdb")}
    assert "vtu" in cdb_routes and cdb_routes["vtu"].available
    assert "glb" in cdb_routes and cdb_routes["glb"].available
    assert [h.converter_id for h in cdb_routes["glb"].hops] == [
        "cae.cdb_read",
        "cae.mesh_to_trimesh",
        "mesh.glb_write",
    ]


# ---------------------------------------------------------------------------
# 2. Pure-Python CDB parser & surface extraction tests (always run)
# ---------------------------------------------------------------------------


def test_parse_cdb_text_hex_degenerate_tet_and_shell() -> None:
    """Pure-Python CDB parser extracts nodes, hex, degenerate tet, and quad cells."""
    points, cell_groups = parse_cdb_text(_sample_cdb_tet_and_hex())
    assert len(points) == 8
    assert points[0] == (0.0, 0.0, 0.0)
    assert points[7] == (0.0, 1.0, 1.0)
    assert "hexahedron" in cell_groups and len(cell_groups["hexahedron"]) == 1
    assert "tetra" in cell_groups and len(cell_groups["tetra"]) == 1
    assert "quad" in cell_groups and len(cell_groups["quad"]) == 1
    assert cell_groups["hexahedron"][0] == [0, 1, 2, 3, 4, 5, 6, 7]
    assert cell_groups["tetra"][0] == [0, 1, 2, 4]


def test_parse_cdb_text_continuation_line_tet10() -> None:
    """Pure-Python CDB parser joins multi-line 10-node tetrahedron connectivity."""
    points, cell_groups = parse_cdb_text(_sample_cdb_tet10_continuation())
    assert len(points) == 10
    assert "tetra10" in cell_groups
    assert cell_groups["tetra10"] == [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9]]


def test_parse_cdb_text_missing_nblock_raises() -> None:
    """Missing or empty NBLOCK must raise EngiBridgeError(CONVERSION_FAILED)."""
    with pytest.raises(EngiBridgeError) as exc_info:
        parse_cdb_text("! Just a comment\nFINISH\n")
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED

    with pytest.raises(EngiBridgeError) as exc_info2:
        parse_cdb_text("NBLOCK,6,SOLID\n(3i8,6e20.13)\nN,R5.3,LOC,-1,\n")
    assert exc_info2.value.code == ErrorCode.CONVERSION_FAILED


def test_parse_cdb_text_invalid_node_ref_raises() -> None:
    """Element referencing an undefined node ID must raise CONVERSION_FAILED."""
    bad = (
        "NBLOCK,6,SOLID\n(3i8,6e20.13)\n"
        "1 0 0 0.0 0.0 0.0\n2 0 0 1.0 0.0 0.0\n3 0 0 0.0 1.0 0.0\n-1\n"
        "EBLOCK,19,SOLID\n(19i8)\n"
        "1 1 1 1 0 0 0 0 3 0 1 1 2 999\n-1\n"
    )
    with pytest.raises(EngiBridgeError) as exc_info:
        parse_cdb_text(bad)
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


def test_extract_surface_triangles_eliminates_shared_internal_face() -> None:
    """Two tetrahedra sharing a face should yield 6 exterior triangles, not 8."""

    @dataclass
    class _Block:
        type: str
        data: list[list[int]]

    @dataclass
    class _FakeMesh:
        cells: list[_Block]

    two_tets = _FakeMesh(
        cells=[_Block(type="tetra", data=[[0, 1, 2, 3], [0, 2, 1, 4]])],
    )
    tris = _extract_surface_triangles(two_tets)
    assert len(tris) == 6

    single_hex = _FakeMesh(
        cells=[_Block(type="hexahedron", data=[[0, 1, 2, 3, 4, 5, 6, 7]])],
    )
    hex_tris = _extract_surface_triangles(single_hex)
    assert len(hex_tris) == 12

    quad_surf = _FakeMesh(cells=[_Block(type="quad", data=[[0, 1, 2, 3]])])
    assert len(_extract_surface_triangles(quad_surf)) == 2


def test_missing_file_raises_file_not_found(tmp_path: Path) -> None:
    """Both mesh and CAE readers raise FILE_NOT_FOUND when source file is absent."""
    reg = ConverterRegistry.discover(mock=False)
    missing = tmp_path / "does_not_exist.stl"
    ctx = DummyContext(work_dir=tmp_path / "work")

    for cid, fmt in (("mesh.stl_read", "stl"), ("cae.vtk_read", "vtk"), ("cae.cdb_read", "cdb")):
        conv = reg.get(cid)()
        with pytest.raises(EngiBridgeError) as exc_info:
            conv.convert(Artifact.file(fmt, missing), ctx)
        assert exc_info.value.code == ErrorCode.FILE_NOT_FOUND


# ---------------------------------------------------------------------------
# 3. 3D Mesh round-trip & corrupt input tests (requires trimesh)
# ---------------------------------------------------------------------------


def _make_box_trimesh() -> Any:
    trimesh = pytest.importorskip("trimesh")
    return trimesh.creation.box(extents=(2.0, 3.0, 4.0))


@pytest.mark.parametrize(
    ("fmt", "write_id", "read_id"),
    [
        ("stl", "mesh.stl_write", "mesh.stl_read"),
        ("obj", "mesh.obj_write", "mesh.obj_read"),
        ("ply", "mesh.ply_write", "mesh.ply_read"),
        ("off", "mesh.off_write", "mesh.off_read"),
        ("glb", "mesh.glb_write", "mesh.glb_read"),
        ("gltf", "mesh.gltf_write", "mesh.gltf_read"),
    ],
)
def test_mesh_roundtrip(
    tmp_path: Path,
    fmt: str,
    write_id: str,
    read_id: str,
) -> None:
    """Round-trip write and read for each @trimesh format preserves bounding box & faces."""
    trimesh = pytest.importorskip("trimesh")
    box = _make_box_trimesh()
    reg = ConverterRegistry.discover(mock=False)

    writer = reg.get(write_id)()
    reader = reg.get(read_id)()
    w_ctx = DummyContext(work_dir=tmp_path / f"write_{fmt}", source_stem="box")
    written = writer.convert(Artifact.memory("@trimesh", box), w_ctx)
    writer.validate_output(written)
    assert written.path is not None and written.path.stat().st_size > 0

    if fmt == "gltf":
        # Any companion .bin files emitted beside .gltf must be tracked in extra_files.
        disk_extras = [
            p
            for p in written.path.parent.iterdir()
            if p.is_file() and p.resolve() != written.path.resolve()
        ]
        assert {p.resolve() for p in written.extra_files} == {p.resolve() for p in disk_extras}

    r_ctx = DummyContext(work_dir=tmp_path / f"read_{fmt}", source_stem="box")
    reloaded = reader.convert(written, r_ctx)
    reader.validate_output(reloaded)

    loaded_obj = reloaded.payload
    if isinstance(loaded_obj, trimesh.Scene):
        loaded_mesh = loaded_obj.dump(concatenate=True)
    else:
        loaded_mesh = loaded_obj
    assert len(loaded_mesh.faces) == len(box.faces)
    assert loaded_mesh.bounding_box.extents == pytest.approx(box.bounding_box.extents, rel=1e-4)


def test_mesh_3mf_roundtrip(tmp_path: Path) -> None:
    """Round-trip write and read for 3MF (requires trimesh + lxml)."""
    trimesh = pytest.importorskip("trimesh")
    pytest.importorskip("lxml")
    box = _make_box_trimesh()
    reg = ConverterRegistry.discover(mock=False)

    writer = reg.get("mesh.threemf_write")()
    reader = reg.get("mesh.threemf_read")()
    written = writer.convert(
        Artifact.memory("@trimesh", box),
        DummyContext(work_dir=tmp_path / "write_3mf", source_stem="box"),
    )
    writer.validate_output(written)

    reloaded = reader.convert(
        written,
        DummyContext(work_dir=tmp_path / "read_3mf", source_stem="box"),
    )
    loaded_obj = reloaded.payload
    loaded_mesh = (
        loaded_obj.dump(concatenate=True) if isinstance(loaded_obj, trimesh.Scene) else loaded_obj
    )
    assert len(loaded_mesh.faces) == len(box.faces)


def test_mesh_scene_writes_to_single_mesh_formats(tmp_path: Path) -> None:
    """A multi-geometry trimesh.Scene concatenates safely when writing STL/OFF/PLY."""
    trimesh = pytest.importorskip("trimesh")
    scene = trimesh.Scene()
    scene.add_geometry(trimesh.creation.box(extents=(1.0, 1.0, 1.0)), node_name="b1")
    b2 = trimesh.creation.box(extents=(1.0, 1.0, 1.0))
    b2.apply_translation((2.0, 0.0, 0.0))
    scene.add_geometry(b2, node_name="b2")

    reg = ConverterRegistry.discover(mock=False)
    for write_id, read_id in (
        ("mesh.stl_write", "mesh.stl_read"),
        ("mesh.off_write", "mesh.off_read"),
        ("mesh.ply_write", "mesh.ply_read"),
    ):
        w_out = reg.get(write_id)().convert(
            Artifact.memory("@trimesh", scene),
            DummyContext(work_dir=tmp_path / write_id, source_stem="pair"),
        )
        reloaded = reg.get(read_id)().convert(
            w_out,
            DummyContext(work_dir=tmp_path / read_id, source_stem="pair"),
        )
        assert len(reloaded.payload.faces) == 24


@pytest.mark.parametrize(
    ("fmt", "read_id", "ext"),
    [
        ("stl", "mesh.stl_read", ".stl"),
        ("obj", "mesh.obj_read", ".obj"),
        ("ply", "mesh.ply_read", ".ply"),
        ("off", "mesh.off_read", ".off"),
        ("3mf", "mesh.threemf_read", ".3mf"),
        ("glb", "mesh.glb_read", ".glb"),
        ("gltf", "mesh.gltf_read", ".gltf"),
    ],
)
def test_mesh_corrupt_input_raises_conversion_failed(
    tmp_path: Path,
    fmt: str,
    read_id: str,
    ext: str,
) -> None:
    """Garbage/corrupt mesh files must raise EngiBridgeError(CONVERSION_FAILED)."""
    pytest.importorskip("trimesh")
    bad_file = tmp_path / f"corrupt{ext}"
    bad_file.write_bytes(b"\x00\xff\xfeNOT_A_VALID_MESH_PAYLOAD\x01\x02\x03")

    reg = ConverterRegistry.discover(mock=False)
    reader = reg.get(read_id)()
    with pytest.raises(EngiBridgeError) as exc_info:
        reader.convert(
            Artifact.file(fmt, bad_file),
            DummyContext(work_dir=tmp_path / f"work_{fmt}"),
        )
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


# ---------------------------------------------------------------------------
# 4. CAE simulation mesh round-trip, CDB & corrupt tests (requires meshio)
# ---------------------------------------------------------------------------


def _make_tet_meshio() -> Any:
    meshio = pytest.importorskip("meshio")
    import numpy as np

    points = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
            [1.0, 1.0, 1.0],
        ],
        dtype=np.float64,
    )
    cells = [("tetra", np.array([[0, 1, 2, 3], [1, 2, 3, 4]], dtype=np.int64))]
    return meshio.Mesh(points=points, cells=cells)


@pytest.mark.parametrize(
    ("fmt", "write_id", "read_id"),
    [
        ("msh_gmsh", "cae.gmsh_write", "cae.gmsh_read"),
        ("msh_fluent", "cae.fluent_write", "cae.fluent_read"),
        ("vtk", "cae.vtk_write", "cae.vtk_read"),
        ("vtu", "cae.vtu_write", "cae.vtu_read"),
        ("inp", "cae.inp_write", "cae.inp_read"),
        ("bdf", "cae.bdf_write", "cae.bdf_read"),
    ],
)
def test_cae_roundtrip_meshio(
    tmp_path: Path,
    fmt: str,
    write_id: str,
    read_id: str,
) -> None:
    """Round-trip write and read for meshio CAE formats preserves node & cell counts."""
    mesh = _make_tet_meshio()
    reg = ConverterRegistry.discover(mock=False)

    writer = reg.get(write_id)()
    reader = reg.get(read_id)()
    written = writer.convert(
        Artifact.memory("@mesh", mesh),
        DummyContext(work_dir=tmp_path / f"w_{fmt}", source_stem="tet"),
    )
    writer.validate_output(written)

    reloaded = reader.convert(
        written,
        DummyContext(work_dir=tmp_path / f"r_{fmt}", source_stem="tet"),
    )
    reader.validate_output(reloaded)

    out_mesh = reloaded.payload
    assert len(out_mesh.points) == len(mesh.points)
    total_tets = sum(len(b.data) for b in out_mesh.cells if b.type == "tetra")
    assert total_tets == 2


@pytest.mark.parametrize(
    ("fmt", "write_id", "read_id"),
    [
        ("cgns", "cae.cgns_write", "cae.cgns_read"),
        ("med", "cae.med_write", "cae.med_read"),
    ],
)
def test_cae_roundtrip_hdf5_formats(
    tmp_path: Path,
    fmt: str,
    write_id: str,
    read_id: str,
) -> None:
    """Round-trip write and read for HDF5-backed CAE formats (CGNS & MED)."""
    pytest.importorskip("h5py")
    mesh = _make_tet_meshio()
    reg = ConverterRegistry.discover(mock=False)

    writer = reg.get(write_id)()
    reader = reg.get(read_id)()
    written = writer.convert(
        Artifact.memory("@mesh", mesh),
        DummyContext(work_dir=tmp_path / f"w_{fmt}", source_stem="tet"),
    )
    writer.validate_output(written)

    reloaded = reader.convert(
        written,
        DummyContext(work_dir=tmp_path / f"r_{fmt}", source_stem="tet"),
    )
    out_mesh = reloaded.payload
    assert len(out_mesh.points) == len(mesh.points)
    total_tets = sum(len(b.data) for b in out_mesh.cells if b.type == "tetra")
    assert total_tets == 2


def test_cae_cdb_read_end_to_end(tmp_path: Path) -> None:
    """CdbReadConverter parses a dynamically generated .cdb file into meshio.Mesh."""
    pytest.importorskip("meshio")
    cdb_path = tmp_path / "model.cdb"
    cdb_path.write_text(_sample_cdb_tet_and_hex(), encoding="utf-8")

    reg = ConverterRegistry.discover(mock=False)
    reader = reg.get("cae.cdb_read")()
    art = reader.convert(
        Artifact.file("cdb", cdb_path),
        DummyContext(work_dir=tmp_path / "work_cdb"),
    )
    reader.validate_output(art)
    mesh = art.payload
    assert len(mesh.points) == 8
    cell_counts = {b.type: len(b.data) for b in mesh.cells}
    assert cell_counts["hexahedron"] == 1
    assert cell_counts["tetra"] == 1
    assert cell_counts["quad"] == 1


@pytest.mark.parametrize(
    ("fmt", "read_id", "ext"),
    [
        ("msh_gmsh", "cae.gmsh_read", ".msh"),
        ("msh_fluent", "cae.fluent_read", ".msh"),
        ("vtk", "cae.vtk_read", ".vtk"),
        ("vtu", "cae.vtu_read", ".vtu"),
        ("inp", "cae.inp_read", ".inp"),
        ("bdf", "cae.bdf_read", ".bdf"),
        ("cdb", "cae.cdb_read", ".cdb"),
    ],
)
def test_cae_corrupt_input_raises_conversion_failed(
    tmp_path: Path,
    fmt: str,
    read_id: str,
    ext: str,
) -> None:
    """Garbage CAE files must raise EngiBridgeError(CONVERSION_FAILED)."""
    pytest.importorskip("meshio")
    bad_file = tmp_path / f"broken{ext}"
    bad_file.write_bytes(b"<<<GARBAGE_CAE_DATA_0123456789>>>")

    reg = ConverterRegistry.discover(mock=False)
    reader = reg.get(read_id)()
    with pytest.raises(EngiBridgeError) as exc_info:
        reader.convert(
            Artifact.file(fmt, bad_file),
            DummyContext(work_dir=tmp_path / f"work_{fmt}"),
        )
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


# ---------------------------------------------------------------------------
# 5. Cross-hub bridge tests (@mesh <-> @trimesh, @mesh -> @table)
# ---------------------------------------------------------------------------


def test_bridge_mesh_to_trimesh_and_back(tmp_path: Path) -> None:
    """Verify @mesh -> @trimesh extracts exterior faces and @trimesh -> @mesh converts back."""
    pytest.importorskip("trimesh")
    mesh = _make_tet_meshio()
    reg = ConverterRegistry.discover(mock=False)

    m2t = reg.get("cae.mesh_to_trimesh")()
    tm_art = m2t.convert(
        Artifact.memory("@mesh", mesh),
        DummyContext(work_dir=tmp_path / "m2t"),
    )
    m2t.validate_output(tm_art)
    # Two tetrahedra sharing 1 internal face -> 6 exterior triangles.
    assert len(tm_art.payload.faces) == 6
    assert len(tm_art.payload.vertices) == 5

    t2m = reg.get("cae.trimesh_to_mesh")()
    mesh_art = t2m.convert(tm_art, DummyContext(work_dir=tmp_path / "t2m"))
    t2m.validate_output(mesh_art)
    assert len(mesh_art.payload.points) == 5
    tri_count = sum(len(b.data) for b in mesh_art.payload.cells if b.type == "triangle")
    assert tri_count == 6


def test_bridge_mesh_to_table(tmp_path: Path) -> None:
    """Verify @mesh -> @table exports nodes and cells tables cleanly."""
    mesh = _make_tet_meshio()
    reg = ConverterRegistry.discover(mock=False)

    conv = reg.get("cae.mesh_to_table")()
    out = conv.convert(
        Artifact.memory("@mesh", mesh),
        DummyContext(work_dir=tmp_path / "m2tbl"),
    )
    conv.validate_output(out)
    bundle = out.payload
    assert "nodes" in bundle.tables
    assert "cells" in bundle.tables
    assert bundle.tables["nodes"].shape == (5, 4)
    assert bundle.tables["cells"].shape == (2, 6)


# ---------------------------------------------------------------------------
# 6. Dependency-independent mocked orchestration tests (always run)
# ---------------------------------------------------------------------------


def test_gltf_write_collects_companion_bin_files_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GltfWriteConverter collects companion .bin buffer files into Artifact.extra_files."""
    import types

    class _FakeTrimesh:
        def __init__(self) -> None:
            self.vertices = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
            self.faces = [(0, 1, 2)]

        def export(self, file_obj: str, file_type: str) -> dict[str, bytes]:
            assert file_type == "gltf"
            return {
                "model.gltf": b'{"asset":{"version":"2.0"}}',
                "gltf_buffer_0.bin": b"\x00\x01\x02\x03",
            }

    class _FakeScene:
        geometry: dict[str, Any] = {}

    class _FakePointCloud:
        vertices: list[Any] = []

    fake_mod = types.ModuleType("trimesh")
    fake_mod.Trimesh = _FakeTrimesh  # type: ignore[attr-defined]
    fake_mod.Scene = _FakeScene  # type: ignore[attr-defined]
    fake_mod.PointCloud = _FakePointCloud  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "trimesh", fake_mod)

    reg = ConverterRegistry.discover(mock=False)
    writer = reg.get("mesh.gltf_write")()
    out = writer.convert(
        Artifact.memory("@trimesh", _FakeTrimesh()),
        DummyContext(work_dir=tmp_path / "gltf_out", source_stem="part"),
    )
    writer.validate_output(out)
    assert out.path is not None and out.path.name == "part.gltf"
    assert [p.name for p in out.extra_files] == ["gltf_buffer_0.bin"]
    assert out.extra_files[0].read_bytes() == b"\x00\x01\x02\x03"


def test_cdb_and_mesh_to_table_mocked_meshio(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CdbReadConverter + MeshToTableConverter work end-to-end with mocked meshio."""
    import types

    class _CellBlock:
        def __init__(self, cell_type: str, data: Any) -> None:
            self.type = cell_type
            self.data = data

    class _FakeMesh:
        def __init__(self, points: Any, cells: list[tuple[str, Any]]) -> None:
            self.points = points
            self.cells = [_CellBlock(ct, arr) for ct, arr in cells]

    fake_meshio = types.ModuleType("meshio")
    fake_meshio.Mesh = _FakeMesh  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "meshio", fake_meshio)

    cdb_file = tmp_path / "sample.cdb"
    cdb_file.write_text(_sample_cdb_tet_and_hex(), encoding="utf-8")

    reg = ConverterRegistry.discover(mock=False)
    cdb_art = reg.get("cae.cdb_read")().convert(
        Artifact.file("cdb", cdb_file),
        DummyContext(work_dir=tmp_path / "cdb_work"),
    )
    assert len(cdb_art.payload.points) == 8

    tbl_art = reg.get("cae.mesh_to_table")().convert(
        cdb_art,
        DummyContext(work_dir=tmp_path / "tbl_work"),
    )
    bundle = tbl_art.payload
    assert bundle.tables["nodes"].shape == (8, 4)
    # 1 hex (8 nodes) + 1 tet (4 nodes) + 1 quad (4 nodes) -> 3 rows, 2 + 8 cols
    assert bundle.tables["cells"].shape == (3, 10)
    assert bundle.headers["nodes"] == ["node_id", "x", "y", "z"]
    assert bundle.headers["cells"][:2] == ["cell_id", "type_id"]
