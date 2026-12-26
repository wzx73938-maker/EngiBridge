"""Unit tests for Phase 2 core backbone (formats, detect, graph, output, jobs, app)."""

from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

import pytest

from engibridge.app import NativeApi, extract_dropped_paths, parse_args
from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG
from engibridge.core.graph import ConversionGraph
from engibridge.core.jobs import JobManager, JobState
from engibridge.core.output import (
    build_output_name,
    deliver,
    resolve_output_dir,
    reveal_in_file_manager,
    unique_path,
)
from engibridge.engines import winreg_utils
from engibridge.engines.apps import CatiaProbe, FreeCadProbe, OdaProbe, SolidWorksProbe
from engibridge.engines.base import EngineKind, EngineRegistry, EngineStatus
from engibridge.engines.python_libs import PYTHON_LIB_PROBES
from engibridge.settings import Settings


def test_catalog_has_five_hidden_hubs_and_public_formats() -> None:
    public = CATALOG.public_formats()
    assert all(not f.hidden for f in public)
    assert len(public) >= 35
    for hub in ("@table", "@trimesh", "@mesh", "@shape", "@drawing"):
        assert CATALOG.get(hub).hidden is True
    assert CATALOG.get("gltf").multi_file is True
    assert any(f.id == "step" for f in CATALOG.by_extension(".STP"))


def test_detect_magic_disambiguation_in_tmp_path(tmp_path: Path) -> None:
    # STEP without extension
    step_no_ext = tmp_path / "model_blob"
    step_no_ext.write_bytes(b"ISO-10303-21;\nHEADER;\nENDSEC;\n")
    assert detect(step_no_ext).format_id == "step"

    # MAT v5 vs MAT v7.3 (HDF5 at offset 512)
    mat_v5 = tmp_path / "a.mat"
    mat_v5.write_bytes(b"MATLAB 5.0 MAT-file, Platform: PCWIN64" + b"\x00" * 100)
    assert detect(mat_v5).format_id == "mat"

    mat_v73 = tmp_path / "b.mat"
    mat_v73.write_bytes(
        b"MATLAB 7.3 MAT-file" + b" " * (512 - 19) + b"\x89HDF\r\n\x1a\n" + b"\x00" * 64
    )
    assert detect(mat_v73).format_id == "mat73"

    # Gmsh vs Fluent .msh
    gmsh = tmp_path / "g.msh"
    gmsh.write_text("$MeshFormat\n4.1 0 8\n$EndMeshFormat\n", encoding="utf-8")
    assert detect(gmsh).format_id == "msh_gmsh"

    fluent = tmp_path / "f.msh"
    fluent.write_text('(0 "Fluent Mesh")\n(2 3)\n', encoding="utf-8")
    assert detect(fluent).format_id == "msh_fluent"

    # Binary STL exact size check
    stl_bin = tmp_path / "tri.stl"
    stl_bin.write_bytes(b"\x00" * 80 + struct.pack("<I", 1) + b"\x00" * 50)
    assert detect(stl_bin).format_id == "stl"

    # Unknown bytes
    unk = tmp_path / "mystery.xyz"
    unk.write_bytes(b"random_garbage_12345")
    assert detect(unk).format_id is None


def test_registry_import_is_light() -> None:
    script = (
        "import sys; "
        "from engibridge.converters.registry import ConverterRegistry; "
        "from engibridge.engines.base import build_default_registry; "
        "reg_m = ConverterRegistry.discover(mock=True); "
        "reg_r = ConverterRegistry.discover(mock=False); "
        "build_default_registry().probe_all(use_cache=False); "
        "assert len(reg_m.all()) >= 4 and len(reg_r.all()) >= 70; "
        "heavy = ('scipy','h5py','trimesh','meshio','OCP','gmsh','ezdxf','win32com'); "
        "loaded = [h for h in heavy if h in sys.modules]; "
        "assert not loaded, f'Heavy modules loaded at import time: {loaded}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_engine_probes_and_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_file = tmp_path / "engines.json"
    reg = EngineRegistry(PYTHON_LIB_PROBES, cache_file=cache_file)
    first = reg.probe_all(use_cache=True)
    assert first["py:numpy"].available is True
    assert cache_file.is_file()
    # Second call reads cache without error
    second = reg.probe_all(use_cache=True)
    assert set(second.keys()) == set(first.keys())

    # App probes mocked cleanly via winreg_utils
    monkeypatch.delenv("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", raising=False)
    monkeypatch.setattr(winreg_utils, "is_windows", lambda: True)
    monkeypatch.setattr(winreg_utils, "read_reg_value", lambda *_a, **_k: "SldWorks.Application.32")
    monkeypatch.setattr(winreg_utils, "list_reg_subkeys", lambda *_a, **_k: ["SOLIDWORKS 2024"])
    assert SolidWorksProbe().probe().available is True
    assert CatiaProbe().probe().available is True

    monkeypatch.setattr(winreg_utils, "is_windows", lambda: False)
    assert SolidWorksProbe().probe().available is False
    assert SolidWorksProbe().probe().install_hint is not None

    monkeypatch.setattr(winreg_utils, "which", lambda _exe: None)
    monkeypatch.setattr(winreg_utils, "find_first_glob", lambda _p: None)
    assert OdaProbe().probe().available is False
    assert FreeCadProbe().probe().available is False


def test_conversion_graph_two_phase_dijkstra_and_determinism() -> None:
    reg = ConverterRegistry.discover(mock=True)
    convs = list(reg.all())

    sw_ok = {
        "app:solidworks": EngineStatus("app:solidworks", "SW", EngineKind.DESKTOP_APP, True),
    }
    sw_missing = {
        "app:solidworks": EngineStatus("app:solidworks", "SW", EngineKind.DESKTOP_APP, False),
    }

    g1 = ConversionGraph(convs, sw_ok)
    g2 = ConversionGraph(list(reversed(convs)), sw_ok)
    r1 = g1.find_route("sldprt", "glb")
    r2 = g2.find_route("sldprt", "glb")
    assert r1 is not None and r2 is not None
    assert r1.id == r2.id
    assert r1.available is True
    assert r1.display_path == ("sldprt", "step", "glb")
    assert r1.fidelity == Fidelity.APPROXIMATE
    assert len(r1.loss_notes) == 1

    # When SolidWorks is missing, route is still derived as unavailable with missing_engines
    g_miss = ConversionGraph(convs, sw_missing)
    r_miss = g_miss.find_route("sldprt", "glb")
    assert r_miss is not None
    assert r_miss.available is False
    assert r_miss.missing_engines == ("app:solidworks",)


def test_output_service_unique_delivery_and_reveal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_dir = resolve_output_dir(Settings())
    assert out_dir.parent == tmp_path

    # Single file + collision increment
    src1 = tmp_path / "part.glb"
    src1.write_bytes(b"glTF1")
    res1 = deliver(
        [src1],
        src1,
        source_stem="part",
        target=CATALOG.get("glb"),
        source_format="step",
        out_dir=out_dir,
    )
    assert res1.primary.name == "part.glb"

    src2 = tmp_path / "part2.glb"
    src2.write_bytes(b"glTF2")
    res2 = deliver(
        [src2],
        src2,
        source_stem="part",
        target=CATALOG.get("glb"),
        source_format="step",
        out_dir=out_dir,
    )
    assert res2.primary.name == "part (1).glb"
    assert unique_path(out_dir, "part.glb").name == "part (2).glb"
    assert build_output_name("data", CATALOG.get("mat73"), "mat") == "data_v73.mat"

    # Multi-file delivery creates dedicated folder
    g_main = tmp_path / "scene.gltf"
    g_bin = tmp_path / "scene.bin"
    g_main.write_text("{}", encoding="utf-8")
    g_bin.write_bytes(b"\x01\x02")
    res_multi = deliver(
        [g_main, g_bin],
        g_main,
        source_stem="scene",
        target=CATALOG.get("gltf"),
        source_format="stl",
        out_dir=out_dir,
    )
    assert res_multi.primary.parent.name == "scene_gltf"
    assert len(res_multi.outputs) == 2

    # Reveal uses argument list without shell=True
    captured: list[list[str]] = []

    def _fake_popen(cmd: list[str], **_kwargs: object) -> object:
        captured.append(cmd)
        return object()

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    reveal_in_file_manager(res1.primary)
    assert len(captured) == 1
    assert captured[0][0] in {"explorer", "open", "xdg-open"}


def test_job_manager_spawn_success_failure_and_cancel(tmp_path: Path) -> None:
    step_file = tmp_path / "housing.step"
    step_file.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

    reg = ConverterRegistry.discover(mock=True)
    graph = ConversionGraph(reg.all(), {})
    route = graph.find_route("step", "glb")
    assert route is not None

    events: list[str] = []
    mgr = JobManager(Settings(mock=True), on_event=lambda et, _p: events.append(et))

    # 1. Success path
    job = mgr.submit(step_file, route)
    done = mgr.wait_for(job.id, timeout=20.0)
    assert done.state == JobState.SUCCEEDED
    assert done.primary_output is not None and done.primary_output.is_file()
    assert "job.succeeded" in events

    # 2. Failure path
    fail_job = mgr.submit(step_file, route, options={"force_fail": True})
    failed = mgr.wait_for(fail_job.id, timeout=20.0)
    assert failed.state == JobState.FAILED
    assert failed.error is not None and failed.error.code == ErrorCode.CONVERSION_FAILED

    # 3. Cancel path
    slow_job = mgr.submit(step_file, route, options={"delay_s": 5.0})
    mgr.cancel(slow_job.id)
    cancelled = mgr.wait_for(slow_job.id, timeout=15.0)
    assert cancelled.state == JobState.CANCELLED


def test_app_cli_and_drop_extraction() -> None:
    args = parse_args(["--browser", "--mock", "--port", "8765"])
    assert args.browser is True and args.mock is True and args.port == 8765
    paths = extract_dropped_paths(
        {"dataTransfer": {"files": [{"pywebviewFullPath": "C:\\CAD\\a.step"}]}}
    )
    assert paths == ["C:\\CAD\\a.step"]

    # NativeApi smoke with dummy window
    calls: list[str] = []

    class _FakeWin:
        def minimize(self) -> None:
            calls.append("min")

        def maximize(self) -> None:
            calls.append("max")

        def restore(self) -> None:
            calls.append("restore")

        def destroy(self) -> None:
            calls.append("close")

    native = NativeApi()
    native.attach(_FakeWin())
    native.minimize()
    native.toggle_maximize()
    native.toggle_maximize()
    native.close()
    assert calls == ["min", "max", "restore", "close"]


def test_dummy_lossless_validation_guard() -> None:
    with pytest.raises(EngiBridgeError):
        detect(Path("C:/definitely/does/not/exist/file.step"))

    # BaseConverter validate_output catches empty memory payload
    class _CheckConv(BaseConverter):
        id = "test.noop"
        source = "step"
        target = "@shape"
        fidelity = Fidelity.LOSSLESS

        def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
            return Artifact.memory("@shape", None)

    with pytest.raises(EngiBridgeError):
        _CheckConv().validate_output(Artifact.memory("@shape", None))


def test_same_extension_overwrite_preserves_source(tmp_path: Path) -> None:
    original = tmp_path / "grid.msh"
    original.write_bytes(b"$MeshFormat")
    converted = tmp_path / "fluent.msh"
    converted.write_bytes(b'(1 "meshio")')
    result = deliver(
        [converted],
        converted,
        source_stem="grid",
        target=CATALOG.get("msh_fluent"),
        source_format="msh_gmsh",
        out_dir=tmp_path,
        conflict_policy="overwrite",
    )
    assert original.read_bytes() == b"$MeshFormat"
    assert result.primary.read_bytes() == b'(1 "meshio")'


def test_overwrite_bundle_preserves_unrelated_files(tmp_path: Path) -> None:
    bundle = tmp_path / "part_gltf"
    bundle.mkdir()
    drawing = bundle / "customer.dxf"
    drawing.write_bytes(b"preserve")
    primary = tmp_path / "part.gltf"
    primary.write_text("{}", encoding="utf8")
    output = deliver(
        [primary],
        primary,
        source_stem="part",
        target=CATALOG.get("gltf"),
        source_format="stl",
        out_dir=tmp_path,
        conflict_policy="overwrite",
    )
    assert output.primary.is_file()
    assert drawing.read_bytes() == b"preserve"


def test_failed_overwrite_keeps_previous_file(tmp_path: Path) -> None:
    original = tmp_path / "part.glb"
    original.write_bytes(b"previous")
    missing = tmp_path / "missing.glb"
    with pytest.raises(EngiBridgeError):
        deliver(
            [missing],
            missing,
            source_stem="part",
            target=CATALOG.get("glb"),
            source_format="stl",
            out_dir=tmp_path,
            conflict_policy="overwrite",
        )
    assert original.read_bytes() == b"previous"


def test_output_directory_failure_terminates_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from engibridge.engines.base import build_default_registry

    src = tmp_path / "in.csv"
    src.write_text("a,b\n1,2\n", encoding="utf8")
    monkeypatch.setenv("ENGIBRIDGE_OUTPUT_DIR", str(src))
    graph = ConversionGraph(ConverterRegistry.discover().all(), build_default_registry().refresh())
    route = graph.find_route("csv", "json")
    assert route and route.available
    manager = JobManager(Settings(config_dir=tmp_path, data_dir=tmp_path))
    job = manager.wait_for(manager.submit(src, route, {}).id)
    assert job.state == JobState.FAILED
    assert job.error and job.error.code == ErrorCode.OUTPUT_WRITE_FAILED
