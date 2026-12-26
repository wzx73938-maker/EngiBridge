"""Red-team verification suite for CAD (Gmsh OCC) & 3D Mesh (@trimesh) converters.

Covers:
1. Multi-solid STEP assemblies (3 disjoint solids: shaft + bearing housing + bolt)
   across STEP <-> IGES <-> BREP and STEP -> STL/OBJ/GLB/3MF.
2. Unit Zero-Drift Audit (MM, M, INCH STEP + IGES + OCCT static-state leak immunity).
3. 3-Tier CAD discretization quality (draft / standard / high) + Binary/ASCII STL.
4. Complex multi-submesh 3D scenes (nested transforms, mirror, mixed visuals/colors)
   and 100k+ face STL stress tests (STL -> GLB, STL -> OBJ).
5. Zero-bloat ISO/ASTM 52915 AMF real roundtrip & lazy-import compliance.
"""

from __future__ import annotations

import math
import re
import subprocess
import sys
import time
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest

from engibridge.converters.base import Artifact
from engibridge.converters.cad.gmsh_occ_conv import (
    CANONICAL_OCC_UNIT,
    GmshBrepToIgesConverter,
    GmshBrepToStepConverter,
    GmshIgesToBrepConverter,
    GmshIgesToStepConverter,
    GmshStepToBrepConverter,
    GmshStepToIgesConverter,
    GmshStepToTrimeshConverter,
    _ensure_outward_normals,
    detect_step_length_unit,
)
from engibridge.converters.mesh.common import as_single_trimesh
from engibridge.converters.mesh.extra_formats import (
    AMF_FORMAT_SPEC,
    EXTRA_MESH_CONVERTERS,
    EXTRA_MESH_FORMAT_SPECS,
    AmfReadConverter,
    AmfWriteConverter,
)
from engibridge.converters.mesh.gltf_conv import GlbReadConverter, GlbWriteConverter
from engibridge.converters.mesh.obj_conv import ObjReadConverter, ObjWriteConverter
from engibridge.converters.mesh.ply_conv import PlyReadConverter, PlyWriteConverter
from engibridge.converters.mesh.stl_conv import StlReadConverter, StlWriteConverter
from engibridge.converters.mesh.threemf_conv import ThreeMfReadConverter, ThreeMfWriteConverter
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG


@dataclass
class _Ctx:
    work_dir: Path
    source_stem: str = "redteam"
    job_id: str = "redteam-job"
    options: Mapping[str, Any] = field(default_factory=dict)

    def report(self, fraction: float, message: str = "") -> None:
        pass

    def log(
        self,
        level: Literal["debug", "info", "warning", "error"],
        message: str,
    ) -> None:
        pass

    def check_cancelled(self) -> None:
        pass

    def output_path(self, suffix: str) -> Path:
        norm = suffix if suffix.startswith(".") else f".{suffix}"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        return self.work_dir / f"{self.source_stem}{norm}"


def _inspect_occ_solids(
    path: Path,
) -> tuple[int, float, tuple[float, float, float, float, float, float]]:
    """Load B-Rep via Gmsh OCC in canonical MM and return (solid_count, total_volume, bbox)."""
    gmsh = pytest.importorskip("gmsh")
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.option.setNumber("Geometry.OCCScaling", 1.0)
        gmsh.option.setNumber("Geometry.OCCBoundsUseStl", 1)
        gmsh.model.add("inspect")
        gmsh.model.occ.importShapes(str(path))
        gmsh.model.occ.synchronize()
        vols = gmsh.model.getEntities(3)
        total_vol = float(sum(gmsh.model.occ.getMass(3, t) for _, t in vols))
        bb = tuple(float(v) for v in gmsh.model.getBoundingBox(-1, -1))
        return len(vols), total_vol, (bb[0], bb[1], bb[2], bb[3], bb[4], bb[5])
    finally:
        gmsh.finalize()


def _build_3solid_assembly_step(
    dst: Path,
) -> tuple[float, tuple[float, float, float, float, float, float]]:
    """Build a 3-solid STEP assembly (shaft + bearing housing + bolt) in mm."""
    gmsh = pytest.importorskip("gmsh")
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.option.setNumber("Geometry.OCCScaling", 1.0)
        gmsh.model.add("asm3")
        # 1) Shaft: cylinder R=10, L=80
        gmsh.model.occ.addCylinder(0.0, 0.0, 0.0, 0.0, 0.0, 80.0, 10.0)
        # 2) Bearing housing: hollow cylinder Ro=25, Ri=12, L=30 at z=25..55 (2mm radial clearance)
        h_out = gmsh.model.occ.addCylinder(0.0, 0.0, 25.0, 0.0, 0.0, 30.0, 25.0)
        h_in = gmsh.model.occ.addCylinder(0.0, 0.0, 25.0, 0.0, 0.0, 30.0, 12.0)
        gmsh.model.occ.cut([(3, h_out)], [(3, h_in)])
        # 3) Bolt: fused head (R=8, H=6) + shank (R=4, H=20) at x=45
        b_head = gmsh.model.occ.addCylinder(45.0, 0.0, 0.0, 0.0, 0.0, 6.0, 8.0)
        b_shank = gmsh.model.occ.addCylinder(45.0, 0.0, 6.0, 0.0, 0.0, 20.0, 4.0)
        gmsh.model.occ.fuse([(3, b_head)], [(3, b_shank)])
        gmsh.model.occ.synchronize()
        assert len(gmsh.model.getEntities(3)) == 3
        gmsh.write(str(dst))
    finally:
        gmsh.finalize()

    theoretical_vol = (
        math.pi * 10.0**2 * 80.0
        + math.pi * (25.0**2 - 12.0**2) * 30.0
        + math.pi * 8.0**2 * 6.0
        + math.pi * 4.0**2 * 20.0
    )
    theoretical_bbox = (-25.0, -25.0, 0.0, 53.0, 25.0, 80.0)
    return theoretical_vol, theoretical_bbox


def _build_unit_cube_step(dst: Path, edge: float, unit_kind: Literal["MM", "M", "INCH"]) -> None:
    """Create a real ISO-10303-21 STEP cube explicitly declaring MM, M, or INCH."""
    gmsh = pytest.importorskip("gmsh")
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.option.setNumber("Geometry.OCCScaling", 1.0)
        gmsh.model.add(f"cube_{unit_kind}")
        gmsh.model.occ.addBox(0.0, 0.0, 0.0, edge, edge, edge)
        gmsh.model.occ.synchronize()
        gmsh.write(str(dst))
    finally:
        gmsh.finalize()

    if unit_kind == "MM":
        return

    text = dst.read_text(encoding="utf-8")
    if unit_kind == "M":
        updated = text.replace("SI_UNIT(.MILLI.,.METRE.)", "SI_UNIT($,.METRE.)")
        assert updated != text
        dst.write_text(updated, encoding="utf-8")
        return

    # INCH: CONVERSION_BASED_UNIT('INCH', LENGTH_MEASURE_WITH_UNIT(25.4, MM))
    m = re.search(
        r"#(\d+)\s*=\s*\(\s*LENGTH_UNIT\(\)\s*NAMED_UNIT\(\*\)\s*SI_UNIT\(\.MILLI\.,\.METRE\.\)\s*\);",
        text,
    )
    assert m is not None, "Expected SI_UNIT(.MILLI.,.METRE.) in generated STEP"
    uid = int(m.group(1))
    max_id = max(int(x) for x in re.findall(r"#(\d+)\s*=", text))
    si_id, dm_id, mu_id = max_id + 1, max_id + 2, max_id + 3
    inch_block = (
        f"#{uid} = ( CONVERSION_BASED_UNIT('INCH',#{mu_id}) LENGTH_UNIT() NAMED_UNIT(#{dm_id}) );\n"
        f"#{si_id} = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );\n"
        f"#{dm_id} = DIMENSIONAL_EXPONENTS(1.,0.,0.,0.,0.,0.,0.);\n"
        f"#{mu_id} = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#{si_id});"
    )
    dst.write_text(text.replace(m.group(0), inch_block, 1), encoding="utf-8")


# ---------------------------------------------------------------------------
# Mission 1: Multi-Solid STEP Assembly
# ---------------------------------------------------------------------------


def test_mission1_multisolid_step_assembly_brep_and_meshes(tmp_path: Path) -> None:
    """3-solid STEP assembly preserves all 3 solids, volume, and bbox across B-Rep & mesh."""
    pytest.importorskip("gmsh")
    pytest.importorskip("trimesh")
    pytest.importorskip("lxml")

    step_in = tmp_path / "asm3.step"
    ref_vol, ref_bbox = _build_3solid_assembly_step(step_in)

    # Path A: STEP -> IGES -> BREP -> STEP
    iges_a = GmshStepToIgesConverter().convert(
        Artifact.file("step", step_in), _Ctx(tmp_path / "pA_igs", "asm3")
    )
    brep_a = GmshIgesToBrepConverter().convert(iges_a, _Ctx(tmp_path / "pA_brp", "asm3"))
    step_a = GmshBrepToStepConverter().convert(brep_a, _Ctx(tmp_path / "pA_stp", "asm3"))

    # Path B: STEP -> BREP -> IGES -> STEP
    brep_b = GmshStepToBrepConverter().convert(
        Artifact.file("step", step_in), _Ctx(tmp_path / "pB_brp", "asm3")
    )
    iges_b = GmshBrepToIgesConverter().convert(brep_b, _Ctx(tmp_path / "pB_igs", "asm3"))
    step_b = GmshIgesToStepConverter().convert(iges_b, _Ctx(tmp_path / "pB_stp", "asm3"))

    for label, art in (
        ("IGES->BREP", brep_a),
        ("BREP->STEP", step_a),
        ("STEP->BREP", brep_b),
        ("IGES->STEP", step_b),
    ):
        assert art.path is not None
        n_solids, vol, bb = _inspect_occ_solids(art.path)
        assert n_solids == 3, f"{label} dropped/collapsed solids: {n_solids}"
        assert abs(vol - ref_vol) / ref_vol < 1e-4, f"{label} volume drift: {vol} vs {ref_vol}"
        assert max(abs(a - b) for a, b in zip(bb, ref_bbox, strict=True)) < 0.001, (
            f"{label} bbox drift: {bb} vs {ref_bbox}"
        )

    # STEP -> STL / OBJ / GLB / 3MF (standard quality)
    tm_art = GmshStepToTrimeshConverter().convert(
        Artifact.file("step", step_in),
        _Ctx(tmp_path / "tess", "asm3", options={"cad_quality": "standard"}),
    )
    for fmt, writer, reader in (
        ("stl", StlWriteConverter(), StlReadConverter()),
        ("obj", ObjWriteConverter(), ObjReadConverter()),
        ("glb", GlbWriteConverter(), GlbReadConverter()),
        ("3mf", ThreeMfWriteConverter(), ThreeMfReadConverter()),
    ):
        w_out = writer.convert(tm_art, _Ctx(tmp_path / f"mesh_{fmt}", "asm3"))
        r_out = reader.convert(w_out, _Ctx(tmp_path / f"mesh_{fmt}", "asm3"))
        mesh = as_single_trimesh(r_out.payload)
        parts = mesh.split(only_watertight=False)
        assert len(parts) == 3, f"STEP->{fmt} expected 3 disjoint solids, got {len(parts)}"
        assert all(p.is_watertight and float(p.volume) > 0.0 for p in parts), (
            f"STEP->{fmt} non-watertight or inverted solid"
        )
        assert abs(float(mesh.volume) - ref_vol) / ref_vol < 0.005, (
            f"STEP->{fmt} volume error >= 0.5%"
        )
        bb_flat = (*mesh.bounds[0].tolist(), *mesh.bounds[1].tolist())
        assert max(abs(a - b) for a, b in zip(bb_flat, ref_bbox, strict=True)) < 0.05, (
            f"STEP->{fmt} bbox error >= 0.05mm"
        )
        assert int(np.sum(mesh.area_faces <= 1e-12)) == 0


# ---------------------------------------------------------------------------
# Mission 2: Unit Zero-Drift Audit (MM / M / INCH + Static Leak Immunity)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("unit_kind", "edge_src", "expected_mm"),
    [
        ("MM", 100.0, 100.0),
        ("M", 1.0, 1000.0),
        ("INCH", 2.0, 50.8),
    ],
)
def test_mission2_unit_zero_drift_step_iges_brep_and_mesh(
    tmp_path: Path,
    unit_kind: Literal["MM", "M", "INCH"],
    edge_src: float,
    expected_mm: float,
) -> None:
    """MM / M / INCH STEP files preserve exact physical scale across B-Rep & mesh hops."""
    pytest.importorskip("gmsh")
    pytest.importorskip("trimesh")

    step_in = tmp_path / f"cube_{unit_kind}.step"
    _build_unit_cube_step(step_in, edge_src, unit_kind)
    assert detect_step_length_unit(step_in) == unit_kind

    expected_vol = expected_mm**3
    expected_bbox = (0.0, 0.0, 0.0, expected_mm, expected_mm, expected_mm)

    # STEP -> IGES -> BREP -> STEP
    iges_art = GmshStepToIgesConverter().convert(
        Artifact.file("step", step_in), _Ctx(tmp_path / f"igs_{unit_kind}", "cube")
    )
    assert iges_art.meta["units"] == CANONICAL_OCC_UNIT
    brep_art = GmshIgesToBrepConverter().convert(
        iges_art, _Ctx(tmp_path / f"brp_{unit_kind}", "cube")
    )
    step2_art = GmshBrepToStepConverter().convert(
        brep_art, _Ctx(tmp_path / f"stp2_{unit_kind}", "cube")
    )

    for label, path in (("BREP", brep_art.path), ("STEP2", step2_art.path)):
        assert path is not None
        n_solids, vol, bb = _inspect_occ_solids(path)
        assert n_solids == 1
        assert math.isclose(vol, expected_vol, rel_tol=1e-4), (
            f"{unit_kind} {label} vol={vol} expected={expected_vol}"
        )
        assert max(abs(a - b) for a, b in zip(bb, expected_bbox, strict=True)) < 1e-3

    # STEP -> STL / OBJ / GLB
    tm_art = GmshStepToTrimeshConverter().convert(
        Artifact.file("step", step_in), _Ctx(tmp_path / f"tm_{unit_kind}", "cube")
    )
    for fmt, writer, reader in (
        ("stl", StlWriteConverter(), StlReadConverter()),
        ("obj", ObjWriteConverter(), ObjReadConverter()),
        ("glb", GlbWriteConverter(), GlbReadConverter()),
    ):
        w_out = writer.convert(tm_art, _Ctx(tmp_path / f"{fmt}_{unit_kind}", "cube"))
        r_out = reader.convert(w_out, _Ctx(tmp_path / f"{fmt}_{unit_kind}", "cube"))
        mesh = as_single_trimesh(r_out.payload)
        assert np.allclose(mesh.bounding_box.extents, [expected_mm] * 3, atol=1e-3), (
            f"{unit_kind}->{fmt} extents drift: {mesh.bounding_box.extents}"
        )
        assert math.isclose(float(mesh.volume), expected_vol, rel_tol=1e-3)


def test_mission2_occt_static_unit_leak_immunity_and_iges_units(tmp_path: Path) -> None:
    """Prior Gmsh session mutating OCCTargetUnit to INCH/M must never poison converters."""
    gmsh = pytest.importorskip("gmsh")

    step_100mm = tmp_path / "cube_100mm.step"
    _build_unit_cube_step(step_100mm, 100.0, "MM")

    # Simulate an external caller poisoning OCCT's process-wide xstep.cascade.unit to INCH & M
    for poisoned_unit in ("INCH", "M"):
        gmsh.initialize(interruptible=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", poisoned_unit)
            gmsh.model.add("poison")
            gmsh.model.occ.importShapes(str(step_100mm))
            gmsh.model.occ.synchronize()
        finally:
            gmsh.finalize()

        # Our converter MUST still yield exact 100.0 mm (zero 25.4x / 1000x drift!)
        brep_out = GmshStepToBrepConverter().convert(
            Artifact.file("step", step_100mm),
            _Ctx(tmp_path / f"after_{poisoned_unit}", "cube"),
        )
        assert brep_out.path is not None
        _, vol, bb = _inspect_occ_solids(brep_out.path)
        assert math.isclose(vol, 1_000_000.0, rel_tol=1e-4), (
            f"Leaked {poisoned_unit} caused volume drift: {vol}"
        )
        assert math.isclose(bb[3] - bb[0], 100.0, abs_tol=1e-3)

    # Also verify IGES files explicitly declaring INCH (1,2HIN) & METRE (6,1HM)
    igs_base = GmshStepToIgesConverter().convert(
        Artifact.file("step", step_100mm), _Ctx(tmp_path / "igs_src", "cube")
    )
    assert igs_base.path is not None
    base_lines = igs_base.path.read_text(encoding="utf-8").splitlines()
    for tag, tok, expected_edge in (("in", ",1,2HIN,", 2540.0), ("m", ",6,1HM,", 100_000.0)):
        patched_lines: list[str] = []
        for line in base_lines:
            if len(line) >= 73 and line[72] == "G" and ",2,2HMM," in line[:72]:
                body = line[:72].replace(",2,2HMM,", tok, 1).ljust(72)[:72]
                line = body + line[72:]
            patched_lines.append(line)
        igs_u = tmp_path / f"cube_{tag}.igs"
        igs_u.write_text("\n".join(patched_lines) + "\n", encoding="utf-8")
        step_out = GmshIgesToStepConverter().convert(
            Artifact.file("iges", igs_u), _Ctx(tmp_path / f"igs2stp_{tag}", "cube")
        )
        assert step_out.path is not None
        _, _, bb = _inspect_occ_solids(step_out.path)
        assert math.isclose(bb[3] - bb[0], expected_edge, rel_tol=1e-4)


# ---------------------------------------------------------------------------
# Mission 3: 3-Tier cad_quality + Outward Normals + Binary/ASCII STL
# ---------------------------------------------------------------------------


def test_mission3_cad_quality_tiers_and_chordal_precision(tmp_path: Path) -> None:
    """draft < standard < high face counts, watertight, zero degenerate faces, high < 0.01mm."""
    pytest.importorskip("gmsh")
    pytest.importorskip("trimesh")

    step_in = tmp_path / "asm3_quality.step"
    ref_vol, _ = _build_3solid_assembly_step(step_in)

    face_counts: dict[str, int] = {}
    vol_errors: dict[str, float] = {}
    chord_errors: dict[str, float] = {}

    for tier in ("draft", "standard", "high"):
        art = GmshStepToTrimeshConverter().convert(
            Artifact.file("step", step_in),
            _Ctx(tmp_path / f"q_{tier}", "asm3", options={"cad_quality": tier}),
        )
        mesh = art.payload
        assert art.meta["cad_quality"] == tier
        assert mesh.is_watertight, f"{tier} mesh is not watertight"
        assert int(np.sum(mesh.area_faces <= 1e-12)) == 0, f"{tier} has zero-area triangles"

        parts = mesh.split(only_watertight=False)
        assert len(parts) == 3
        assert all(p.is_watertight and float(p.volume) > 0.0 for p in parts)

        face_counts[tier] = len(mesh.faces)
        vol_errors[tier] = abs(float(mesh.volume) - ref_vol) / ref_vol

        # Measure edge-midpoint chordal sagitta on outer bearing housing cylinder (R=25 mm)
        edges = mesh.edges_unique
        mids = 0.5 * (mesh.vertices[edges[:, 0]] + mesh.vertices[edges[:, 1]])
        emask = (
            (mids[:, 2] > 26.0)
            & (mids[:, 2] < 54.0)
            & (np.hypot(mids[:, 0], mids[:, 1]) > 20.0)
            & (mids[:, 0] < 30.0)
        )
        assert bool(np.any(emask))
        chord_errors[tier] = float(np.max(np.abs(25.0 - np.hypot(mids[emask, 0], mids[emask, 1]))))

    assert face_counts["draft"] < face_counts["standard"] < face_counts["high"]
    assert vol_errors["high"] < vol_errors["standard"] < vol_errors["draft"]
    assert vol_errors["standard"] < 0.005
    assert vol_errors["high"] < 0.001
    assert chord_errors["high"] < 0.01, f"high tier chordal error >= 0.01mm: {chord_errors['high']}"


def test_mission3_per_solid_outward_normal_repair() -> None:
    """An inverted solid inside a multi-solid mesh is flipped even when net volume > 0."""
    trimesh = pytest.importorskip("trimesh")

    big = trimesh.creation.box(extents=(10.0, 10.0, 10.0))  # vol = +1000
    small_inv = trimesh.creation.box(extents=(2.0, 2.0, 2.0))
    small_inv.apply_translation([30.0, 0.0, 0.0])
    small_inv.invert()  # vol = -8

    combined = trimesh.util.concatenate([big, small_inv])
    assert float(combined.volume) == pytest.approx(992.0, abs=1e-4)

    fixed = _ensure_outward_normals(combined, trimesh)
    parts = fixed.split(only_watertight=False)
    assert len(parts) == 2
    assert all(p.is_watertight and float(p.volume) > 0.0 for p in parts)
    assert float(fixed.volume) == pytest.approx(1008.0, abs=1e-4)


def test_mission3_stl_binary_and_ascii_options_roundtrip(tmp_path: Path) -> None:
    """StlWriteConverter honors stl_ascii=False (Binary) and stl_ascii=True (ASCII)."""
    trimesh = pytest.importorskip("trimesh")
    box = trimesh.creation.box(extents=(12.0, 18.0, 24.0))

    bin_art = StlWriteConverter().convert(
        Artifact.memory("@trimesh", box),
        _Ctx(tmp_path / "stl_bin", "part", options={"stl_ascii": False}),
    )
    asc_art = StlWriteConverter().convert(
        Artifact.memory("@trimesh", box),
        _Ctx(tmp_path / "stl_asc", "part", options={"stl_ascii": True}),
    )
    assert bin_art.path is not None and asc_art.path is not None

    bin_bytes = bin_art.path.read_bytes()
    asc_bytes = asc_art.path.read_bytes()
    assert len(bin_bytes) == 84 + len(box.faces) * 50
    assert asc_bytes.lstrip().startswith(b"solid") and b"facet normal" in asc_bytes
    assert CATALOG.get("stl").sniff is not None
    assert CATALOG.get("stl").sniff(bin_bytes[:2048], bin_art.path) > 0.9
    assert CATALOG.get("stl").sniff(asc_bytes[:2048], asc_art.path) > 0.9

    m_bin = StlReadConverter().convert(bin_art, _Ctx(tmp_path / "r_bin", "part")).payload
    m_asc = StlReadConverter().convert(asc_art, _Ctx(tmp_path / "r_asc", "part")).payload
    for m in (m_bin, m_asc):
        assert m.is_watertight
        assert len(m.faces) == len(box.faces)
        assert len(m.vertices) == len(box.vertices)
        assert np.allclose(m.bounds, box.bounds, atol=1e-5)
        assert math.isclose(float(m.volume), float(box.volume), rel_tol=1e-5)


# ---------------------------------------------------------------------------
# Mission 4: Complex Transformed Scenes + 100k-Face STL Stress Test
# ---------------------------------------------------------------------------


def test_mission4_complex_scene_transforms_colors_and_cross_conversion(tmp_path: Path) -> None:
    """Nested transforms, mirror reflection, shared instances, and mixed visuals stay intact."""
    trimesh = pytest.importorskip("trimesh")
    pytest.importorskip("lxml")

    scene = trimesh.Scene()
    parent_tf = trimesh.transformations.translation_matrix(
        [10.0, -5.0, 3.0]
    ) @ trimesh.transformations.rotation_matrix(math.radians(35.0), [0.0, 0.0, 1.0])
    scene.graph.update(frame_from="world", frame_to="assembly_root", matrix=parent_tf)

    # Submesh 1: Red vertex-colored box with non-uniform scale
    b1 = trimesh.creation.box(extents=(4.0, 6.0, 8.0))
    b1.visual = trimesh.visual.ColorVisuals(
        mesh=b1, vertex_colors=np.tile([220, 40, 40, 255], (len(b1.vertices), 1))
    )
    scene.add_geometry(
        b1,
        node_name="scaled_box",
        geom_name="box_geom",
        parent_node_name="assembly_root",
        transform=np.diag([1.5, 0.75, 2.0, 1.0]),
    )

    # Submesh 2: Mirrored (det < 0) shared instance of box_geom translated elsewhere
    t_mirror = trimesh.transformations.translation_matrix([0.0, 22.0, -4.0]) @ np.diag(
        [-1.0, 1.0, 1.0, 1.0]
    )
    scene.add_geometry(
        b1,
        node_name="mirrored_box",
        geom_name="box_geom",
        parent_node_name="assembly_root",
        transform=t_mirror,
    )

    # Submesh 3: PBR-textured green cylinder rotated around X
    cyl = trimesh.creation.cylinder(radius=3.0, height=14.0, sections=32)
    mat = trimesh.visual.material.PBRMaterial(
        baseColorFactor=[0.1, 0.85, 0.3, 1.0], metallicFactor=0.2, roughnessFactor=0.5
    )
    cyl.visual = trimesh.visual.TextureVisuals(material=mat)
    t_cyl = trimesh.transformations.translation_matrix(
        [-18.0, 4.0, 7.0]
    ) @ trimesh.transformations.rotation_matrix(math.radians(90.0), [1.0, 0.0, 0.0])
    scene.add_geometry(cyl, node_name="pbr_cyl", geom_name="cyl_geom", transform=t_cyl)

    ref_flat = as_single_trimesh(scene)
    ref_faces = len(ref_flat.faces)
    ref_vol = float(ref_flat.volume)
    ref_bounds = np.asarray(ref_flat.bounds, dtype=np.float64)
    ref_parts = ref_flat.split(only_watertight=False)
    assert len(ref_parts) == 3
    assert all(p.is_watertight and float(p.volume) > 0.0 for p in ref_parts)

    def _assert_matches(label: str, payload: Any) -> None:
        m = as_single_trimesh(payload)
        assert len(m.faces) == ref_faces, f"{label} face count mismatch"
        assert np.allclose(m.bounds, ref_bounds, atol=1e-3), f"{label} bounds shifted"
        assert math.isclose(float(m.volume), ref_vol, rel_tol=1e-3), f"{label} volume drift"
        pts = m.split(only_watertight=False)
        assert len(pts) == 3, f"{label} split expected 3 parts, got {len(pts)}"
        assert all(p.is_watertight and float(p.volume) > 0.0 for p in pts), (
            f"{label} inverted or open submesh"
        )

    # GLB -> OBJ / STL / 3MF / PLY
    glb_file = GlbWriteConverter().convert(
        Artifact.memory("@trimesh", scene), _Ctx(tmp_path / "src_glb", "sc")
    )
    glb_mem = GlbReadConverter().convert(glb_file, _Ctx(tmp_path / "src_glb", "sc"))
    _assert_matches("GLB_RT", glb_mem.payload)

    for tag, writer, reader in (
        ("GLB->OBJ", ObjWriteConverter(), ObjReadConverter()),
        ("GLB->STL", StlWriteConverter(), StlReadConverter()),
        ("GLB->3MF", ThreeMfWriteConverter(), ThreeMfReadConverter()),
        ("GLB->PLY", PlyWriteConverter(), PlyReadConverter()),
    ):
        w = writer.convert(glb_mem, _Ctx(tmp_path / tag.replace("->", "_"), "out"))
        r = reader.convert(w, _Ctx(tmp_path / tag.replace("->", "_"), "out"))
        _assert_matches(tag, r.payload)

    # 3MF -> GLB / OBJ / STL
    tmf_file = ThreeMfWriteConverter().convert(
        Artifact.memory("@trimesh", scene), _Ctx(tmp_path / "src_3mf", "sc")
    )
    tmf_mem = ThreeMfReadConverter().convert(tmf_file, _Ctx(tmp_path / "src_3mf", "sc"))
    _assert_matches("3MF_RT", tmf_mem.payload)

    for tag, writer, reader in (
        ("3MF->GLB", GlbWriteConverter(), GlbReadConverter()),
        ("3MF->OBJ", ObjWriteConverter(), ObjReadConverter()),
        ("3MF->STL", StlWriteConverter(), StlReadConverter()),
    ):
        w = writer.convert(tmf_mem, _Ctx(tmp_path / tag.replace("->", "_"), "out"))
        r = reader.convert(w, _Ctx(tmp_path / tag.replace("->", "_"), "out"))
        _assert_matches(tag, r.payload)

    # OBJ -> GLB / STL / 3MF
    obj_file = ObjWriteConverter().convert(glb_mem, _Ctx(tmp_path / "src_obj", "sc"))
    obj_mem = ObjReadConverter().convert(obj_file, _Ctx(tmp_path / "src_obj", "sc"))
    for tag, writer, reader in (
        ("OBJ->GLB", GlbWriteConverter(), GlbReadConverter()),
        ("OBJ->STL", StlWriteConverter(), StlReadConverter()),
        ("OBJ->3MF", ThreeMfWriteConverter(), ThreeMfReadConverter()),
    ):
        w = writer.convert(obj_mem, _Ctx(tmp_path / tag.replace("->", "_"), "out"))
        r = reader.convert(w, _Ctx(tmp_path / tag.replace("->", "_"), "out"))
        _assert_matches(tag, r.payload)


def test_mission4_100k_face_stl_stress_test(tmp_path: Path) -> None:
    """102,400-face watertight STL converts cleanly & quickly to GLB and OBJ."""
    trimesh = pytest.importorskip("trimesh")

    s1 = trimesh.creation.icosphere(subdivisions=6, radius=50.0)  # 81,920 faces
    s2 = trimesh.creation.icosphere(subdivisions=5, radius=20.0)  # 20,480 faces
    s2.apply_translation([120.0, 0.0, 0.0])
    big = trimesh.util.concatenate([s1, s2])
    assert len(big.faces) == 102_400
    assert big.is_watertight

    stl_path = tmp_path / "stress_100k.stl"
    big.export(str(stl_path), file_type="stl")

    t0 = time.perf_counter()
    stl_mem = StlReadConverter().convert(
        Artifact.file("stl", stl_path), _Ctx(tmp_path / "read", "big")
    )
    assert stl_mem.payload.is_watertight
    assert len(stl_mem.payload.faces) == 102_400
    assert len(stl_mem.payload.vertices) == len(big.vertices)

    glb_out = GlbWriteConverter().convert(stl_mem, _Ctx(tmp_path / "glb", "big"))
    obj_out = ObjWriteConverter().convert(stl_mem, _Ctx(tmp_path / "obj", "big"))
    elapsed = time.perf_counter() - t0
    assert elapsed < 15.0, f"100k-face STL->GLB+OBJ too slow: {elapsed:.2f}s"

    glb_back = as_single_trimesh(
        GlbReadConverter().convert(glb_out, _Ctx(tmp_path / "glb", "big")).payload
    )
    obj_back = as_single_trimesh(
        ObjReadConverter().convert(obj_out, _Ctx(tmp_path / "obj", "big")).payload
    )

    for label, mesh in (("GLB", glb_back), ("OBJ", obj_back)):
        assert len(mesh.faces) == 102_400, f"{label} face count drift"
        assert mesh.is_watertight, f"{label} lost watertightness"
        assert np.allclose(mesh.bounds, big.bounds, atol=1e-3), f"{label} bounds drift"
        assert math.isclose(float(mesh.volume), float(big.volume), rel_tol=1e-4)


# ---------------------------------------------------------------------------
# Mission 5: Zero-Bloat Format Expansion (.amf) + Lazy-Import Verification
# ---------------------------------------------------------------------------


def test_mission5_amf_roundtrip_single_scene_zip_units_and_corrupt(tmp_path: Path) -> None:
    """ISO/ASTM 52915 AMF converter passes single, multi-object scene, ZIP, unit, & error tests."""
    trimesh = pytest.importorskip("trimesh")
    pytest.importorskip("lxml")

    assert AMF_FORMAT_SPEC in EXTRA_MESH_FORMAT_SPECS
    assert AmfReadConverter in EXTRA_MESH_CONVERTERS
    assert AmfWriteConverter in EXTRA_MESH_CONVERTERS

    # 1) Single watertight colored mesh roundtrip
    box = trimesh.creation.box(extents=(10.0, 20.0, 30.0))
    box.visual.face_colors = [255, 64, 32, 255]
    amf_out = AmfWriteConverter().convert(
        Artifact.memory("@trimesh", box), _Ctx(tmp_path / "amf_box", "box")
    )
    assert amf_out.path is not None
    assert AMF_FORMAT_SPEC.sniff is not None
    assert AMF_FORMAT_SPEC.sniff(amf_out.path.read_bytes()[:1024], amf_out.path) > 0.9

    reloaded = AmfReadConverter().convert(amf_out, _Ctx(tmp_path / "amf_box", "box")).payload
    assert isinstance(reloaded, trimesh.Trimesh)
    assert len(reloaded.faces) == len(box.faces)
    assert len(reloaded.vertices) == len(box.vertices)
    assert reloaded.is_watertight
    assert np.allclose(reloaded.bounds, box.bounds, atol=1e-6)
    assert math.isclose(float(reloaded.volume), float(box.volume), rel_tol=1e-6)
    assert tuple(int(c) for c in reloaded.visual.face_colors[0]) == (255, 64, 32, 255)

    # 2) Multi-submesh transformed scene roundtrip
    sc = trimesh.Scene()
    sc.add_geometry(
        trimesh.creation.box(extents=(4.0, 4.0, 4.0)),
        node_name="b1",
        transform=trimesh.transformations.translation_matrix([10.0, 0.0, 0.0]),
    )
    sc.add_geometry(
        trimesh.creation.cylinder(radius=2.0, height=10.0, sections=24),
        node_name="c1",
        transform=trimesh.transformations.translation_matrix([-10.0, 5.0, 0.0]),
    )
    ref_sc = as_single_trimesh(sc)
    sc_amf = AmfWriteConverter().convert(
        Artifact.memory("@trimesh", sc), _Ctx(tmp_path / "amf_sc", "sc")
    )
    sc_back = as_single_trimesh(
        AmfReadConverter().convert(sc_amf, _Ctx(tmp_path / "amf_sc", "sc")).payload
    )
    assert len(sc_back.faces) == len(ref_sc.faces)
    assert np.allclose(sc_back.bounds, ref_sc.bounds, atol=1e-5)
    assert math.isclose(float(sc_back.volume), float(ref_sc.volume), rel_tol=1e-5)

    # 3) ZIP-compressed AMF with unit="inch" and <constellation> translation
    inch_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<amf unit="inch" version="1.1">\n'
        '  <object id="1"><mesh><vertices>\n'
        "    <vertex><coordinates><x>0</x><y>0</y><z>0</z></coordinates></vertex>\n"
        "    <vertex><coordinates><x>1</x><y>0</y><z>0</z></coordinates></vertex>\n"
        "    <vertex><coordinates><x>0</x><y>1</y><z>0</z></coordinates></vertex>\n"
        "    <vertex><coordinates><x>0</x><y>0</y><z>1</z></coordinates></vertex>\n"
        "  </vertices><volume>\n"
        "    <triangle><v1>0</v1><v2>2</v2><v3>1</v3></triangle>\n"
        "    <triangle><v1>0</v1><v2>1</v2><v3>3</v3></triangle>\n"
        "    <triangle><v1>1</v1><v2>2</v2><v3>3</v3></triangle>\n"
        "    <triangle><v1>2</v1><v2>0</v2><v3>3</v3></triangle>\n"
        "  </volume></mesh></object>\n"
        '  <constellation id="c0"><instance objectid="1">'
        "    <deltax>2</deltax><deltay>0</deltay><deltaz>0</deltaz>"
        "  </instance></constellation>\n"
        "</amf>\n"
    )
    zip_amf = tmp_path / "compressed.amf"
    with zipfile.ZipFile(zip_amf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("model.amf", inch_xml)
    assert AMF_FORMAT_SPEC.sniff(zip_amf.read_bytes()[:64], zip_amf) > 0.9
    z_mesh = as_single_trimesh(
        AmfReadConverter()
        .convert(Artifact.file("amf", zip_amf), _Ctx(tmp_path / "z_read", "z"))
        .payload
    )
    assert len(z_mesh.faces) == 4
    # Translated by +2 in = +50.8 mm, width = 1 in = 25.4 mm -> x in [50.8, 76.2]
    assert np.allclose(z_mesh.bounds[0], [50.8, 0.0, 0.0], atol=1e-4)
    assert np.allclose(z_mesh.bounds[1], [76.2, 25.4, 25.4], atol=1e-4)

    # 4) Corrupt AMF raises EngiBridgeError(CONVERSION_FAILED)
    bad_amf = tmp_path / "corrupt.amf"
    bad_amf.write_bytes(b"<not-amf><broken")
    with pytest.raises(EngiBridgeError) as exc_info:
        AmfReadConverter().convert(Artifact.file("amf", bad_amf), _Ctx(tmp_path / "bad_amf", "bad"))
    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED


def test_mission5_zero_heavy_top_level_imports_cad_and_mesh() -> None:
    """Importing CAD + Mesh packages (incl. extra_formats) must not load heavy libs."""
    code = (
        "import sys\n"
        "from engibridge.converters.registry import ConverterRegistry\n"
        "ConverterRegistry.discover(package='engibridge.converters.cad')\n"
        "ConverterRegistry.discover(package='engibridge.converters.mesh')\n"
        "heavy = {'gmsh', 'trimesh', 'lxml', 'numpy'}\n"
        "loaded = sorted(heavy.intersection(sys.modules))\n"
        "assert not loaded, f'Unexpected top-level heavy imports: {loaded}'\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"
