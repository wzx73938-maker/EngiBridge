"""Offline & zero-commercial-software conversion tests (FCStd B-Rep, PDF vector, full graph)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import ezdxf
import gmsh
import numpy as np
import pytest
import trimesh

from engibridge.converters.base import Artifact
from engibridge.converters.cad.gmsh_occ_conv import (
    GmshBrepToTrimeshConverter,
    GmshFcstdToBrepConverter,
)
from engibridge.converters.drawing.pdf_png_conv import PdfBuiltinReadConverter, PdfWriteConverter
from engibridge.converters.mesh.stl_conv import StlWriteConverter
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.errors import EngiBridgeError
from engibridge.core.formats import CATALOG
from engibridge.core.graph import ConversionGraph
from engibridge.engines.apps import APP_PROBES
from engibridge.engines.base import EngineRegistry
from engibridge.engines.python_libs import PYTHON_LIB_PROBES


class _TestCtx:
    def __init__(self, work_dir: Path, source_stem: str = "sample") -> None:
        self.job_id = "test-offline"
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.options: dict[str, object] = {}
        self.source_stem = source_stem

    def report(self, fraction: float, message: str = "") -> None:
        _ = (fraction, message)

    def log(self, level: str, message: str) -> None:
        _ = (level, message)

    def check_cancelled(self) -> None:
        return None

    def output_path(self, suffix: str) -> Path:
        return self.work_dir / f"{self.source_stem}{suffix}"


def _make_sample_brep(path: Path) -> None:
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.model.add("fcstd_box")
        gmsh.model.occ.addBox(0.0, 0.0, 0.0, 40.0, 25.0, 15.0)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def test_offline_fcstd_to_brep_and_stl_without_freecad(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", "1")
    brp_src = tmp_path / "PartShape.brep"
    _make_sample_brep(brp_src)

    fcstd_path = tmp_path / "离线支架_测试.fcstd"
    with zipfile.ZipFile(fcstd_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Document.xml", "<Document SchemaVersion='4'></Document>")
        zf.write(brp_src, arcname="PartShape.brp")

    ctx = _TestCtx(tmp_path / "work", "离线支架_测试")
    res = GmshFcstdToBrepConverter().convert(Artifact.file("fcstd", fcstd_path), ctx)
    assert res.path is not None and res.path.is_file() and res.path.stat().st_size > 100

    # Verify the extracted BREP converts cleanly to STL via built-in OpenCASCADE
    mesh_art = GmshBrepToTrimeshConverter().convert(res, ctx)
    stl_art = StlWriteConverter().convert(mesh_art, ctx)
    assert stl_art.path is not None
    loaded = trimesh.load(str(stl_art.path), force="mesh")
    assert len(loaded.faces) >= 12
    assert np.allclose(np.sort(loaded.extents), [15.0, 25.0, 40.0], atol=0.05)


def test_offline_fcstd_without_brep_raises_clean_error(tmp_path: Path) -> None:
    fcstd_path = tmp_path / "empty_sketch.fcstd"
    with zipfile.ZipFile(fcstd_path, "w") as zf:
        zf.writestr("Document.xml", "<Document></Document>")

    ctx = _TestCtx(tmp_path / "work", "empty")
    with pytest.raises(EngiBridgeError, match="B-Rep"):
        GmshFcstdToBrepConverter().convert(Artifact.file("fcstd", fcstd_path), ctx)


def test_offline_pdf_builtin_vector_roundtrip_without_pymupdf(tmp_path: Path) -> None:
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True)
    msp.add_circle((50, 30), radius=15)
    msp.add_line((0, 0), (100, 60))

    ctx = _TestCtx(tmp_path / "work", "drawing")
    pdf_art = PdfWriteConverter().convert(Artifact.memory("@drawing", doc), ctx)
    assert pdf_art.path is not None and pdf_art.path.stat().st_size > 1000

    extracted = PdfBuiltinReadConverter().convert(pdf_art, ctx)
    assert extracted.payload is not None
    out_dxf = tmp_path / "rebuilt_from_pdf.dxf"
    extracted.payload.saveas(str(out_dxf))
    reread = ezdxf.readfile(str(out_dxf))
    entities = list(reread.modelspace())
    assert len(entities) >= 3


def test_offline_pdf_encrypted_and_empty_raise_clear_errors(tmp_path: Path) -> None:
    ctx = _TestCtx(tmp_path / "work", "err")

    enc_pdf = tmp_path / "encrypted.pdf"
    enc_pdf.write_bytes(b"%PDF-1.7\n1 0 obj << /Encrypt 2 0 R >> endobj\n%%EOF\n")
    with pytest.raises(EngiBridgeError, match="加密"):
        PdfBuiltinReadConverter().convert(Artifact.file("pdf", enc_pdf), ctx)

    blank_pdf = tmp_path / "scanned.pdf"
    blank_pdf.write_bytes(b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n")
    with pytest.raises(EngiBridgeError, match="矢量"):
        PdfBuiltinReadConverter().convert(Artifact.file("pdf", blank_pdf), ctx)


def test_zero_commercial_software_offline_format_coverage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", "1")
    reg = ConverterRegistry.discover()
    engines = EngineRegistry([*PYTHON_LIB_PROBES, *APP_PROBES])
    statuses = engines.probe_all(use_cache=False)

    # Confirm all external desktop/CLI apps are disabled
    for ext_id in ("app:solidworks", "app:catia", "app:freecad", "cli:oda"):
        assert statuses[ext_id].available is False

    graph = ConversionGraph(reg.all(), statuses)

    # All 38 built-in open-standard / extractable source formats must be convertible offline!
    expected_offline_ready = {
        "step",
        "iges",
        "brep",
        "fcstd",
        "stl",
        "obj",
        "ply",
        "off",
        "3mf",
        "glb",
        "gltf",
        "amf",
        "msh_gmsh",
        "msh_fluent",
        "vtk",
        "vtu",
        "inp",
        "cdb",
        "cgns",
        "med",
        "bdf",
        "su2",
        "avsucd",
        "tecplot",
        "dxf",
        "svg",
        "pdf",
        "mat",
        "mat73",
        "csv",
        "xlsx",
        "json",
        "hdf5",
        "npy",
        "npz",
        "tsv",
        "txt_table",
        "dat_table",
    }
    for fmt_id in expected_offline_ready:
        assert CATALOG.contains(fmt_id)
        avail = [r for r in graph.routes_from(fmt_id) if r.available]
        assert len(avail) >= 1, f"Format {fmt_id} has 0 offline targets without commercial apps!"

    # Proprietary formats must expose missing_engines with clear install_hint rather than crashing
    for prop_id in ("sldprt", "dwg", "catpart"):
        routes = graph.routes_from(prop_id)
        assert len(routes) >= 1
        assert all(not r.available for r in routes)
        missing = routes[0].missing_engines
        assert missing
        hint = statuses[missing[0]].install_hint
        assert hint is not None and hint.free_alternative


def test_startup_ignores_previous_native_engine_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from engibridge.api.server import create_app
    from engibridge.engines.apps import FreeCadProbe
    from engibridge.settings import Settings

    cfg = Settings(config_dir=tmp_path, data_dir=tmp_path)
    with monkeypatch.context() as native:
        native.delenv("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", raising=False)
        native.setattr("engibridge.engines.winreg_utils.which", lambda *_: "FreeCADCmd.exe")
        reg = EngineRegistry([FreeCadProbe()], cache_file=cfg.engine_cache_file)
        assert reg.refresh()["app:freecad"].available
    monkeypatch.setenv("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", "1")
    offline = EngineRegistry([FreeCadProbe()], cache_file=cfg.engine_cache_file)
    app, runtime = create_app(settings=cfg, engine_registry=offline, serve_static=False)
    with TestClient(app):
        assert not runtime.engines.probe_all()["app:freecad"].available


def test_native_fcstd_route_falls_back_when_command_disappears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from engibridge.core.jobs import JobManager, JobState
    from engibridge.settings import Settings

    monkeypatch.setenv("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", "1")
    statuses = EngineRegistry([*PYTHON_LIB_PROBES, *APP_PROBES]).refresh()
    statuses["app:freecad"] = replace(statuses["app:freecad"], available=True)
    graph = ConversionGraph(ConverterRegistry.discover().all(), statuses)
    route = graph.find_route("fcstd", "stl")
    assert route and route.hops[0].converter_id == "bridges.freecad_fcstd_to_step"
    shape = tmp_path / "Box.brep"
    _make_sample_brep(shape)
    source = tmp_path / "支架.fcstd"
    with zipfile.ZipFile(source, "w") as zf:
        zf.write(shape, "Box.Shape.brp")
    manager = JobManager(Settings(config_dir=tmp_path, data_dir=tmp_path))
    job = manager.wait_for(manager.submit(source, route, {}).id)
    assert job.state == JobState.SUCCEEDED, job.error
    assert job.route.hops[0].converter_id == "cad.gmsh_fcstd_to_brep"
    assert job.route.loss_notes and "内置" in job.message
    assert job.primary_output is not None
    mesh = trimesh.load(str(job.primary_output), force="mesh")
    assert mesh.is_watertight
    assert np.allclose(mesh.extents, [40, 25, 15], atol=0.05)


@pytest.mark.parametrize("include_valid", [True, False])
def test_fcstd_never_silently_omits_damaged_parts(tmp_path: Path, include_valid: bool) -> None:
    from engibridge.core.errors import ErrorCode

    source = tmp_path / "broken.fcstd"
    with zipfile.ZipFile(source, "w") as zf:
        if include_valid:
            shape = tmp_path / "Box.brep"
            _make_sample_brep(shape)
            zf.write(shape, "Box.Shape.brp")
        zf.writestr("Damaged.Shape.brp", b"DBRep_DrawableShape\nCASCADE Topology V1\n")
    with pytest.raises(EngiBridgeError) as exc:
        GmshFcstdToBrepConverter().convert(Artifact.file("fcstd", source), _TestCtx(tmp_path))
    assert exc.value.code == ErrorCode.CONVERSION_FAILED


def test_fluent_output_is_detected_and_read_back(tmp_path: Path) -> None:
    import meshio

    from engibridge.core.detect import detect

    reg = ConverterRegistry.discover()
    points = np.array([[0.0, 0, 0], [40.0, 0, 0], [0.0, 25, 0], [0.0, 0, 15]])
    mesh = meshio.Mesh(points, [("tetra", np.array([[0, 1, 2, 3]]))])
    ctx = _TestCtx(tmp_path)
    output = reg.get("cae.fluent_write")().convert(Artifact.memory("@mesh", mesh), ctx)
    assert output.path is not None and detect(output.path).format_id == "msh_fluent"
    reloaded = reg.get("cae.fluent_read")().convert(output, ctx).payload
    np.testing.assert_allclose(reloaded.points, points)
    np.testing.assert_array_equal(reloaded.cells_dict["tetra"], [[0, 1, 2, 3]])


@pytest.mark.parametrize(("unit", "scale"), [("2,2HMM", 1.0), ("1,2HIN", 25.4), ("6,1HM", 1000.0)])
def test_cold_iges_worker_preserves_millimetres(tmp_path: Path, unit: str, scale: float) -> None:
    from engibridge.core.jobs import JobManager, JobState
    from engibridge.settings import Settings

    source = tmp_path / "初次导入.igs"
    _make_sample_brep(source)
    lines = source.read_text(encoding="latin1").splitlines()
    assert any(",2,2HMM," in line for line in lines)
    source.write_text(
        "\n".join(
            line[:72].replace(",2,2HMM,", f",{unit},").ljust(72) + line[72:] for line in lines
        )
        + "\n",
        encoding="latin1",
    )
    statuses = EngineRegistry(PYTHON_LIB_PROBES).refresh()
    route = ConversionGraph(ConverterRegistry.discover().all(), statuses).find_route("iges", "stl")
    assert route and route.available
    manager = JobManager(Settings(config_dir=tmp_path, data_dir=tmp_path))
    job = manager.wait_for(manager.submit(source, route, {}).id)
    assert job.state == JobState.SUCCEEDED, job.error
    assert job.primary_output
    mesh = trimesh.load(str(job.primary_output), force="mesh")
    assert mesh.is_watertight
    np.testing.assert_allclose(mesh.extents, np.array([40, 25, 15]) * scale, rtol=1e-5)
