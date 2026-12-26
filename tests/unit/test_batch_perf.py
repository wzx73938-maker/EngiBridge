"""Batch API, 30MB /api/inspect performance, and 20-conversion zero-leak soak tests."""

from __future__ import annotations

import ctypes
import gc
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import ezdxf
import meshio
import numpy as np
import trimesh  # type: ignore[import-untyped]
from fastapi.testclient import TestClient

from engibridge.api.server import TOKEN_HEADER, create_app
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.graph import ConversionGraph
from engibridge.core.jobs import JobManager, JobState
from engibridge.engines.base import build_default_registry
from engibridge.settings import Settings


def _get_process_rss_mb() -> float:
    """Return current process working set / RSS in MB without external dependencies."""
    if sys.platform == "win32":

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi = ctypes.windll.psapi
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
            ctypes.c_ulong,
        ]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        handle = k32.GetCurrentProcess()
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return counters.WorkingSetSize / (1024.0 * 1024.0)
    return 0.0


def _create_sample_csv(path: Path) -> Path:
    path.write_text(
        "time_s,pressure_pa,temp_k\n0.0,101325.0,300.0\n0.5,102100.5,305.2\n1.0,103450.0,312.8\n",
        encoding="utf-8",
    )
    return path


def _create_sample_stl(path: Path) -> Path:
    mesh = trimesh.creation.box(extents=(10.0, 20.0, 30.0))
    mesh.export(str(path))
    return path


def _create_sample_gmsh(path: Path) -> Path:
    points = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=float,
    )
    cells = [("tetra", np.array([[0, 1, 2, 3]], dtype=int))]
    mesh = meshio.Mesh(points=points, cells=cells)
    meshio.write(str(path), mesh, file_format="gmsh22", binary=False)
    return path


def _create_sample_dxf(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0))
    msp.add_line((100, 0), (100, 50))
    msp.add_circle((50, 25), radius=15)
    doc.saveas(str(path))
    return path


def test_inspect_30mb_file_under_150ms(tmp_path: Path) -> None:
    """30MB+ engineering file must be inspected in < 150 ms via 4 KB header sniffing."""
    big_step = tmp_path / "large_assembly_32mb.step"
    header = (
        b"ISO-10303-21;\n"
        b"HEADER;\n"
        b"FILE_DESCRIPTION(('EngiBridge 32MB perf fixture'),'2;1');\n"
        b"FILE_NAME('large.step','2026-01-01',('EngiBridge'),(''),(''),'','');\n"
        b"FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\n"
        b"ENDSEC;\nDATA;\n"
    )
    target_size = 32 * 1024 * 1024  # 32 MB (> 30 MB)
    pad_chunk = b"/* padding line for 32MB STEP benchmark */\n" * 1024
    with big_step.open("wb") as fh:
        fh.write(header)
        written = len(header)
        while written < target_size:
            fh.write(pad_chunk)
            written += len(pad_chunk)
        fh.write(b"ENDSEC;\nEND-ISO-10303-21;\n")

    assert big_step.stat().st_size >= 30 * 1024 * 1024

    app, _runtime = create_app(
        settings=Settings(mock=False, config_dir=tmp_path / "cfg", data_dir=tmp_path / "data"),
        token="perf-tok",
        serve_static=False,
    )
    headers = {TOKEN_HEADER: "perf-tok"}

    with TestClient(app) as client:
        # Lifespan has already warmed engine probe cache; measure pure /api/inspect latency
        t0 = time.perf_counter()
        resp = client.post("/api/inspect", json={"path": str(big_step)}, headers=headers)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert resp.status_code == 200
    body = resp.json()
    assert body["detection"]["format_id"] == "step"
    assert body["size_bytes"] >= 30 * 1024 * 1024
    print(f"[PERF] 32MB /api/inspect elapsed: {elapsed_ms:.2f} ms")
    assert elapsed_ms < 150.0, f"/api/inspect took {elapsed_ms:.2f} ms (limit 150 ms)"


def test_batch_api_partial_failure_does_not_block_valid_files(tmp_path: Path) -> None:
    """POST /api/jobs/batch: 3 valid files + 1 broken/missing file -> 3 succeed, 1 fails cleanly."""
    valid_paths = [_create_sample_stl(tmp_path / f"part_{i}.stl") for i in range(1, 4)]
    missing_path = tmp_path / "does_not_exist_broken.stl"

    app, runtime = create_app(
        settings=Settings(mock=False, config_dir=tmp_path / "cfg", data_dir=tmp_path / "data"),
        token="batch-tok",
        serve_static=False,
    )
    headers = {TOKEN_HEADER: "batch-tok"}

    with TestClient(app) as client:
        resp = client.post(
            "/api/jobs/batch",
            json={
                "source_paths": [
                    str(valid_paths[0]),
                    str(missing_path),
                    str(valid_paths[1]),
                    str(valid_paths[2]),
                ],
                "target_format": "glb",
                "options": {"cad_quality": "standard", "stl_ascii": False},
            },
            headers=headers,
        )

    assert resp.status_code == 202, resp.text
    data = resp.json()
    assert data["batch_id"]
    assert data["target_format"] == "glb"
    assert len(data["jobs"]) == 3
    assert len(data["errors"]) == 1
    assert data["errors"][0]["source_path"] == str(missing_path)
    assert data["errors"][0]["error"]["code"] == "FILE_NOT_FOUND"

    # Wait for all 3 valid jobs and verify every single one succeeds independently
    finished = [runtime.jobs.wait_for(j["id"], timeout=30.0) for j in data["jobs"]]
    for job in finished:
        assert job.state == JobState.SUCCEEDED, job.error
        assert job.primary_output is not None
        assert job.primary_output.exists()
        assert job.primary_output.stat().st_size > 0
        assert job.primary_output.suffix.lower() == ".glb"

    assert len(runtime.jobs._processes) == 0
    assert len(runtime.jobs._threads) == 0


def test_20_consecutive_real_conversions_zero_leak_and_progress_ticks(tmp_path: Path) -> None:
    """20 consecutive real conversions leave 0 child procs, 0 temp dirs, and bounded RSS."""
    csv_src = _create_sample_csv(tmp_path / "sensor.csv")
    stl_src = _create_sample_stl(tmp_path / "bracket.stl")
    msh_src = _create_sample_gmsh(tmp_path / "tet_domain.msh")
    dxf_src = _create_sample_dxf(tmp_path / "plate.dxf")

    reg = ConverterRegistry.discover(mock=False)
    engines = build_default_registry(cache_file=tmp_path / "engines.json").probe_all(
        use_cache=False
    )
    graph = ConversionGraph(reg.all(), engines)

    cases = [
        ("csv", "xlsx", csv_src),
        ("stl", "glb", stl_src),
        ("msh_gmsh", "vtu", msh_src),
        ("dxf", "svg", dxf_src),
    ]
    resolved_cases = []
    for src_fmt, dst_fmt, src_path in cases:
        route = graph.find_route(src_fmt, dst_fmt)
        assert route is not None and route.available, f"Route {src_fmt}->{dst_fmt} unavailable"
        resolved_cases.append((src_fmt, dst_fmt, src_path, route))

    progress_messages: list[str] = []

    def _capture_event(event_type: str, payload: dict[str, Any]) -> None:
        if event_type == "job.progress" and "job" in payload:
            progress_messages.append(str(payload["job"].message))

    out_dir = tmp_path / "batch_20_out"
    mgr = JobManager(Settings(mock=False, output_dir=out_dir), on_event=_capture_event)

    gc.collect()
    rss_before_mb = _get_process_rss_mb()
    t0 = time.perf_counter()

    submitted_ids: list[str] = []
    for _round in range(5):
        round_jobs = []
        for _src_fmt, _dst_fmt, src_path, route in resolved_cases:
            job = mgr.submit(src_path, route)
            round_jobs.append(job)
            submitted_ids.append(job.id)
        for job in round_jobs:
            done = mgr.wait_for(job.id, timeout=30.0)
            assert done.state == JobState.SUCCEEDED, f"Job {done.id} failed: {done.error}"
            assert done.primary_output is not None
            assert done.primary_output.exists()
            assert done.primary_output.stat().st_size > 0

    elapsed_s = time.perf_counter() - t0
    gc.collect()
    rss_after_mb = _get_process_rss_mb()
    rss_delta_mb = rss_after_mb - rss_before_mb

    assert len(submitted_ids) == 20
    # Verify real fine-grained progress included the pre-delivery write tick
    assert any("正在写入目标目录" in msg for msg in progress_messages)

    # Zero active child processes & zero lingering worker threads
    assert len(mgr._processes) == 0, f"Leaked processes: {mgr._processes}"
    assert len(mgr._threads) == 0, f"Leaked threads: {mgr._threads}"

    # Zero lingering temp job directories (both EngiBridge/jobs/<id> and eb_job_*)
    jobs_temp_root = Path(tempfile.gettempdir()) / "EngiBridge" / "jobs"
    for jid in submitted_ids:
        assert not (jobs_temp_root / jid).exists(), f"Lingering temp dir for {jid}"
    lingering_eb_jobs = list(Path(tempfile.gettempdir()).glob("eb_job_*"))
    assert len(lingering_eb_jobs) == 0, f"Lingering eb_job_* dirs: {lingering_eb_jobs}"

    print(
        f"[SOAK] 20 real conversions elapsed: {elapsed_s:.2f}s | "
        f"RSS before={rss_before_mb:.1f}MB after={rss_after_mb:.1f}MB "
        f"delta={rss_delta_mb:+.1f}MB | active_procs={len(mgr._processes)}"
    )
    if sys.platform == "win32":
        assert rss_before_mb > 0.0 and rss_after_mb > 0.0
    # Main process only supervises spawned workers; RSS growth must remain tightly bounded
    assert rss_delta_mb < 80.0, f"Excessive main-process RSS growth: {rss_delta_mb:.1f} MB"
