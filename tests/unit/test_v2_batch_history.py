"""v2.0 tests: parallel mixed-ecosystem batches, COM lock, cancel/retry, history, and settings."""

from __future__ import annotations

import json
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, ClassVar

import ezdxf
import gmsh  # type: ignore[import-untyped]
import meshio
import numpy as np
import openpyxl
import pytest
import scipy.io
import trimesh  # type: ignore[import-untyped]
from fastapi.testclient import TestClient

from engibridge.api.server import TOKEN_HEADER, create_app
from engibridge.converters.base import (
    Artifact,
    BaseConverter,
    ConversionContext,
    Fidelity,
    Isolation,
)
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.graph import ConversionGraph, Route, RouteHop
from engibridge.core.history import HistoryRecord, HistoryStore
from engibridge.core.jobs import Job, JobManager, JobState
from engibridge.engines.base import EngineKind, EngineStatus
from engibridge.settings import Settings, load_settings

# --------------------------------------------------------------------------- fixture helpers


def _make_real_step(path: Path) -> Path:
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("v2_box")
        gmsh.model.occ.addBox(0.0, 0.0, 0.0, 10.0, 15.0, 20.0)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    return path


def _make_real_mat(path: Path) -> Path:
    scipy.io.savemat(
        str(path),
        {
            "time_s": np.array([[0.0], [0.5], [1.0]], dtype=float),
            "stress_mpa": np.array([[12.5, 14.2], [25.0, 28.4], [31.1, 35.8]], dtype=float),
        },
    )
    return path


def _make_real_csv(path: Path, body: str | None = None) -> Path:
    content = body or "id,temp_c,pressure_kpa\n1,25.5,101.3\n2,31.2,102.8\n3,38.0,104.1\n"
    path.write_text(content, encoding="utf-8")
    return path


def _make_real_dxf(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0, 0), (120, 0))
    msp.add_line((120, 0), (120, 60))
    msp.add_line((120, 60), (0, 60))
    msp.add_line((0, 60), (0, 0))
    msp.add_circle((60, 30), radius=18)
    doc.saveas(str(path))
    return path


def _make_real_gmsh(path: Path) -> Path:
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
    meshio.write(str(path), meshio.Mesh(points=points, cells=cells), file_format="gmsh22")
    return path


def _make_real_stl(path: Path) -> Path:
    trimesh.creation.box(extents=(10.0, 10.0, 10.0)).export(str(path))
    return path


# --------------------------------------------------------------------------- 1. True parallel batch


def test_mixed_5_ecosystem_parallel_batch_max_concurrency_3(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """5 real mixed-ecosystem jobs run truly in parallel (max_concurrency=3) and record history."""
    monkeypatch.delenv("ENGIBRIDGE_OUTPUT_DIR", raising=False)
    out_dir = tmp_path / "mixed_out"
    out_dir.mkdir(parents=True, exist_ok=True)

    step_file = _make_real_step(tmp_path / "housing.step")
    mat_file = _make_real_mat(tmp_path / "modal.mat")
    csv_file = _make_real_csv(tmp_path / "telemetry.csv")
    dxf_file = _make_real_dxf(tmp_path / "flange.dxf")
    msh_file = _make_real_gmsh(tmp_path / "domain.msh")

    cfg = Settings(
        mock=False,
        output_dir=out_dir,
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        max_concurrency=3,
    )
    app, runtime = create_app(settings=cfg, token="v2-tok", serve_static=False)
    headers = {TOKEN_HEADER: "v2-tok"}

    # Observe live concurrency & intervals directly on JobManager
    obs_lock = threading.Lock()
    active_ids: set[str] = set()
    peak_concurrent = 0
    intervals: dict[str, list[float]] = {}
    batch_events: list[dict[str, Any]] = []

    def _observe(event_type: str, payload: dict[str, Any]) -> None:
        nonlocal peak_concurrent
        job = payload.get("job")
        if not isinstance(job, Job):
            return
        now = time.monotonic()
        with obs_lock:
            if event_type == "job.progress" and job.state == JobState.RUNNING:
                if job.id not in active_ids:
                    active_ids.add(job.id)
                    intervals.setdefault(job.id, [now, now])
                    peak_concurrent = max(peak_concurrent, len(active_ids))
            elif event_type in {"job.succeeded", "job.failed", "job.cancelled"}:
                active_ids.discard(job.id)
                if job.id in intervals:
                    intervals[job.id][1] = now

    runtime.jobs.add_event_listener(_observe)

    orig_emit = runtime.event_bus.emit

    def _spy_emit(event_type: str, payload: Any) -> None:
        if event_type == "batch.updated" and isinstance(payload, dict):
            batch_events.append(payload)
        orig_emit(event_type, payload)

    monkeypatch.setattr(runtime.event_bus, "emit", _spy_emit)

    with TestClient(app) as client:
        resp = client.post(
            "/api/batches",
            json={
                "items": [
                    {"source_path": str(step_file), "target_format": "stl"},
                    {"source_path": str(mat_file), "target_format": "xlsx"},
                    {"source_path": str(csv_file), "target_format": "json"},
                    {"source_path": str(dxf_file), "target_format": "pdf"},
                    {"source_path": str(msh_file), "target_format": "vtk"},
                ]
            },
            headers=headers,
        )
        assert resp.status_code == 202, resp.text
        created = resp.json()
        batch_id = created["batch_id"]
        assert created["total"] == 5
        assert len(created["jobs"]) == 5
        assert created["errors"] == []

        snap = runtime.batches.wait_for_batch(batch_id, timeout=90.0)
        assert snap.state == "completed", [j.error for j in snap.jobs if j.error]
        assert snap.succeeded == 5
        assert snap.failed == 0
        assert snap.cancelled == 0
        assert snap.completed == 5
        assert snap.progress == 1.0
        assert snap.finished_at is not None

        # Verify GET /api/batches/{batch_id}
        r_get = client.get(f"/api/batches/{batch_id}", headers=headers)
        assert r_get.status_code == 200
        body = r_get.json()
        assert body["state"] == "completed"
        assert body["succeeded"] == 5

        # Verify all 5 outputs exist and are structurally valid
        outputs_by_fmt = {j.route.target: j.primary_output for j in snap.jobs}
        stl_out = outputs_by_fmt["stl"]
        xlsx_out = outputs_by_fmt["xlsx"]
        json_out = outputs_by_fmt["json"]
        pdf_out = outputs_by_fmt["pdf"]
        vtk_out = outputs_by_fmt["vtk"]

        assert stl_out is not None and stl_out.is_file() and stl_out.stat().st_size > 84
        loaded_stl = trimesh.load(str(stl_out), force="mesh")
        assert len(loaded_stl.faces) > 0

        assert xlsx_out is not None and xlsx_out.is_file() and xlsx_out.stat().st_size > 0
        wb = openpyxl.load_workbook(str(xlsx_out), read_only=True)
        assert len(wb.sheetnames) >= 1
        wb.close()

        assert json_out is not None and json_out.is_file()
        parsed_json = json.loads(json_out.read_text(encoding="utf-8"))
        assert parsed_json

        assert pdf_out is not None and pdf_out.is_file()
        assert pdf_out.read_bytes().startswith(b"%PDF-")

        assert vtk_out is not None and vtk_out.is_file()
        assert b"# vtk DataFile" in vtk_out.read_bytes()[:128]

        # Verify true overlapping parallel execution under max_concurrency=3
        assert peak_concurrent >= 2, f"Expected parallel execution, got peak={peak_concurrent}"
        assert peak_concurrent <= 3, f"Exceeded max_concurrency=3: peak={peak_concurrent}"
        spans = list(intervals.values())
        overlap_pairs = 0
        for i in range(len(spans)):
            for j in range(i + 1, len(spans)):
                if min(spans[i][1], spans[j][1]) > max(spans[i][0], spans[j][0]):
                    overlap_pairs += 1
        assert overlap_pairs >= 1, f"No overlapping execution intervals found: {spans}"

        # Verify batch.updated WebSocket events were emitted including terminal state
        assert any(ev.get("state") == "completed" for ev in batch_events)

        # Verify all 5 jobs were automatically recorded in HistoryStore
        r_hist = client.get("/api/history?page_size=20", headers=headers)
        assert r_hist.status_code == 200
        hist_data = r_hist.json()
        assert hist_data["total"] == 5
        assert all(item["state"] == "succeeded" for item in hist_data["items"])
        assert all(item["output_exists"] is True for item in hist_data["items"])

    assert len(runtime.jobs._processes) == 0
    assert len(runtime.jobs._threads) == 0


# --------------------------------------------------------------------------- 2. COM lock test


class _FakeComConverter(BaseConverter):
    id: ClassVar[str] = "test.fake_com_only"
    source: ClassVar[str] = "step"
    target: ClassVar[str] = "stl"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    loss_note: ClassVar[str] = "测试 COM 隔离标记"
    isolation: ClassVar[Isolation] = Isolation.COM

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        raise NotImplementedError


def test_com_isolation_serializes_com_jobs_while_non_com_runs_parallel(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2 COM jobs never overlap; a non-COM job still executes in parallel with COM job 1."""
    monkeypatch.delenv("ENGIBRIDGE_OUTPUT_DIR", raising=False)
    out_dir = tmp_path / "com_out"
    out_dir.mkdir(parents=True, exist_ok=True)

    # First verify Isolation.COM detection works even without app:solidworks in requires
    custom_reg = ConverterRegistry([_FakeComConverter])
    mgr_check = JobManager(Settings(mock=True, max_concurrency=3), registry=custom_reg)
    fake_route = Route(
        id="r-com",
        source="step",
        target="stl",
        hops=(
            RouteHop(
                converter_id="test.fake_com_only",
                source="step",
                target="stl",
                fidelity=Fidelity.APPROXIMATE,
                requires=(),
            ),
        ),
        cost=1.0,
        fidelity=Fidelity.APPROXIMATE,
        available=True,
        missing_engines=(),
        display_path=("step", "stl"),
        loss_notes=(),
    )
    assert mgr_check._route_needs_com(fake_route, mock=True) is True

    # Now execute 2 real spawned mock COM routes (sldprt -> glb) + 1 non-COM route (step -> glb)
    sw1 = tmp_path / "part_a.sldprt"
    sw2 = tmp_path / "part_b.sldprt"
    stp = tmp_path / "part_c.step"
    sw1.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1mock-sldprt-a")
    sw2.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1mock-sldprt-b")
    stp.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

    mock_reg = ConverterRegistry.discover(mock=True)
    engines = {
        "app:solidworks": EngineStatus(
            id="app:solidworks",
            name="SOLIDWORKS",
            kind=EngineKind.DESKTOP_APP,
            available=True,
            version="2024",
            location="mock",
            detail="mock",
        )
    }
    graph = ConversionGraph(mock_reg.all(), engines)
    com_route = graph.find_route("sldprt", "glb")
    non_com_route = graph.find_route("step", "glb")
    assert com_route is not None and com_route.available
    assert non_com_route is not None and non_com_route.available

    lock = threading.Lock()
    active_com: set[str] = set()
    peak_com = 0
    active_all: set[str] = set()
    peak_all = 0
    com_spans: dict[str, list[float]] = {}

    mgr = JobManager(
        Settings(mock=True, output_dir=out_dir, max_concurrency=3),
        registry=mock_reg,
    )
    assert mgr._route_needs_com(com_route, mock=True) is True
    assert mgr._route_needs_com(non_com_route, mock=True) is False

    com_job_ids: set[str] = set()

    def _track(event_type: str, payload: dict[str, Any]) -> None:
        nonlocal peak_com, peak_all
        job = payload.get("job")
        if not isinstance(job, Job):
            return
        now = time.monotonic()
        with lock:
            if event_type == "job.progress" and job.state == JobState.RUNNING:
                active_all.add(job.id)
                peak_all = max(peak_all, len(active_all))
                if job.id in com_job_ids and job.id not in active_com:
                    active_com.add(job.id)
                    peak_com = max(peak_com, len(active_com))
                    com_spans[job.id] = [now, now]
            elif event_type in {"job.succeeded", "job.failed", "job.cancelled"}:
                active_all.discard(job.id)
                if job.id in com_job_ids:
                    active_com.discard(job.id)
                    if job.id in com_spans:
                        com_spans[job.id][1] = now

    mgr.add_event_listener(_track)

    j_com1 = mgr.submit(sw1, com_route, options={"delay_s": 0.6})
    com_job_ids.add(j_com1.id)
    j_com2 = mgr.submit(sw2, com_route, options={"delay_s": 0.6})
    com_job_ids.add(j_com2.id)
    j_std = mgr.submit(stp, non_com_route, options={"delay_s": 0.6})

    done_com1 = mgr.wait_for(j_com1.id, timeout=30.0)
    done_com2 = mgr.wait_for(j_com2.id, timeout=30.0)
    done_std = mgr.wait_for(j_std.id, timeout=30.0)

    assert done_com1.state == JobState.SUCCEEDED, done_com1.error
    assert done_com2.state == JobState.SUCCEEDED, done_com2.error
    assert done_std.state == JobState.SUCCEEDED, done_std.error

    # COM jobs strictly serialized (never >1 active COM job, non-overlapping spans)
    assert peak_com == 1, f"COM jobs overlapped! peak_com={peak_com}, spans={com_spans}"
    s1, s2 = sorted(com_spans.values(), key=lambda x: x[0])
    assert s1[1] <= s2[0] + 0.02, f"COM spans overlapped: {s1} vs {s2}"
    # Non-COM job overlapped concurrently with COM job 1
    assert peak_all >= 2, f"Expected non-COM job to overlap with COM job, peak_all={peak_all}"


# --------------------------------------------------------------------------- 3. Cancel & retry


def test_batch_cancel_retry_failed_and_shutdown_all(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """cancel_batch cleanly stops queued+running jobs; retry-failed preserves succeeded jobs."""
    monkeypatch.delenv("ENGIBRIDGE_OUTPUT_DIR", raising=False)
    out_dir = tmp_path / "batch_ops_out"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Part A: cancel_batch on 4 slow mock jobs (max_concurrency=2 -> 2 running + 2 queued)
    step_files = []
    for idx in range(4):
        p = tmp_path / f"slow_{idx}.step"
        p.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")
        step_files.append(p)

    cfg_mock = Settings(
        mock=True,
        output_dir=out_dir,
        config_dir=tmp_path / "cfg_mock",
        data_dir=tmp_path / "data_mock",
        max_concurrency=2,
    )
    app_mock, rt_mock = create_app(settings=cfg_mock, token="tok-m", serve_static=False)
    h_mock = {TOKEN_HEADER: "tok-m"}

    with TestClient(app_mock) as client:
        r_create = client.post(
            "/api/batches",
            json={
                "items": [
                    {
                        "source_path": str(p),
                        "target_format": "glb",
                        "options": {"delay_s": 8.0},
                    }
                    for p in step_files
                ]
            },
            headers=h_mock,
        )
        assert r_create.status_code == 202
        bid = r_create.json()["batch_id"]
        time.sleep(0.25)

        r_cancel = client.post(f"/api/batches/{bid}/cancel", headers=h_mock)
        assert r_cancel.status_code == 200
        cancelled_body = r_cancel.json()
        assert cancelled_body["state"] == "cancelled"
        assert cancelled_body["cancelled"] == 4
        assert cancelled_body["succeeded"] == 0
        assert cancelled_body["finished_at"] is not None

    jobs_temp_root = Path(tempfile.gettempdir()) / "EngiBridge" / "jobs"
    for j in cancelled_body["jobs"]:
        assert not (jobs_temp_root / j["id"]).exists()
    assert len(rt_mock.jobs._processes) == 0
    assert len(rt_mock.jobs._threads) == 0

    # Part B: retry-failed on real mixed batch (1 succeeds, 1 fails -> fix -> retry failed)
    good_csv = _make_real_csv(tmp_path / "good_data.csv")
    repairable_stl = tmp_path / "repairable.stl"
    repairable_stl.write_text("CORRUPT NOT A REAL STL PAYLOAD", encoding="utf-8")

    cfg_real = Settings(
        mock=False,
        output_dir=out_dir,
        config_dir=tmp_path / "cfg_real",
        data_dir=tmp_path / "data_real",
        max_concurrency=2,
    )
    app_real, rt_real = create_app(settings=cfg_real, token="tok-r", serve_static=False)
    h_real = {TOKEN_HEADER: "tok-r"}

    with TestClient(app_real) as client:
        r_b = client.post(
            "/api/batches",
            json={
                "items": [
                    {"source_path": str(good_csv), "target_format": "json"},
                    {"source_path": str(repairable_stl), "target_format": "glb"},
                ]
            },
            headers=h_real,
        )
        assert r_b.status_code == 202
        real_bid = r_b.json()["batch_id"]
        first_snap = rt_real.batches.wait_for_batch(real_bid, timeout=45.0)
        assert first_snap.state == "partial"
        assert first_snap.succeeded == 1
        assert first_snap.failed == 1

        ok_job = next(j for j in first_snap.jobs if j.state == JobState.SUCCEEDED)
        bad_job = next(j for j in first_snap.jobs if j.state == JobState.FAILED)
        ok_id = ok_job.id
        ok_finished_at = ok_job.finished_at
        bad_id = bad_job.id

        # Repair the broken STL file on disk and call retry-failed
        _make_real_stl(repairable_stl)
        r_retry = client.post(f"/api/batches/{real_bid}/retry-failed", headers=h_real)
        assert r_retry.status_code == 200

        second_snap = rt_real.batches.wait_for_batch(real_bid, timeout=45.0)
        assert second_snap.state == "completed", [j.error for j in second_snap.jobs if j.error]
        assert second_snap.succeeded == 2
        assert second_snap.failed == 0

        # Succeeded job preserved untouched (same ID & finished_at); failed job replaced & succeeded
        preserved = next(j for j in second_snap.jobs if j.source_path == good_csv)
        retried = next(j for j in second_snap.jobs if j.source_path == repairable_stl)
        assert preserved.id == ok_id
        assert preserved.finished_at == ok_finished_at
        assert retried.id != bad_id
        assert retried.state == JobState.SUCCEEDED
        assert retried.primary_output is not None and retried.primary_output.is_file()

    # Part C: shutdown_all terminates active child processes with zero zombies
    mgr_shut = JobManager(Settings(mock=True, output_dir=out_dir, max_concurrency=2))
    mock_reg = ConverterRegistry.discover(mock=True)
    route = ConversionGraph(mock_reg.all(), {}).find_route("step", "glb")
    assert route is not None
    j_a = mgr_shut.submit(step_files[0], route, options={"delay_s": 8.0})
    j_b = mgr_shut.submit(step_files[1], route, options={"delay_s": 8.0})
    time.sleep(0.25)
    mgr_shut.shutdown_all(timeout=5.0)
    assert mgr_shut.get(j_a.id).state == JobState.CANCELLED
    assert mgr_shut.get(j_b.id).state == JobState.CANCELLED
    assert len(mgr_shut._processes) == 0
    assert len(mgr_shut._threads) == 0


# --------------------------------------------------------------------------- 4. HistoryStore


def test_history_store_persistence_search_filter_pagination_trim_and_cleanup(
    tmp_path: Path,
) -> None:
    """HistoryStore persists atomically, trims to limit, filters, paginates, and cleans missing."""
    out_a = tmp_path / "gear.stl"
    out_b = tmp_path / "results.xlsx"
    out_a.write_bytes(b"solid a\nendsolid a\n")
    out_b.write_bytes(b"PK\x03\x04fake-xlsx")

    cfg = Settings(
        mock=True,
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        history_enabled=True,
        history_limit="50",
    )
    store = HistoryStore(cfg)

    now = time.time()
    rec_cad = HistoryRecord(
        id="rec-cad-1",
        created_at=now - 30.0,
        finished_at=now - 29.0,
        duration_ms=1000,
        state="succeeded",
        source_path=str(tmp_path / "gear.step"),
        source_name="gear.step",
        source_format="step",
        source_category="cad",
        source_size_bytes=2048,
        target_format="stl",
        display_path=("step", "stl"),
        primary_output=str(out_a),
        outputs=(str(out_a),),
        output_size_bytes=out_a.stat().st_size,
    )
    rec_data = HistoryRecord(
        id="rec-data-2",
        created_at=now - 20.0,
        finished_at=now - 19.0,
        duration_ms=500,
        state="succeeded",
        source_path=str(tmp_path / "results.mat"),
        source_name="results.mat",
        source_format="mat",
        source_category="data",
        source_size_bytes=4096,
        target_format="xlsx",
        display_path=("mat", "xlsx"),
        primary_output=str(out_b),
        outputs=(str(out_b),),
        output_size_bytes=out_b.stat().st_size,
    )
    rec_fail = HistoryRecord(
        id="rec-fail-3",
        created_at=now - 10.0,
        finished_at=now - 9.0,
        duration_ms=250,
        state="failed",
        source_path=str(tmp_path / "broken.dxf"),
        source_name="broken.dxf",
        source_format="dxf",
        source_category="drawing",
        source_size_bytes=512,
        target_format="pdf",
        display_path=("dxf", "pdf"),
        primary_output=None,
        outputs=(),
        output_size_bytes=0,
        error_message="解析失败",
    )
    store.add(rec_cad)
    store.add(rec_data)
    store.add(rec_fail)

    # Reload from disk and verify newest-first order
    reloaded = HistoryStore(cfg)
    page_all = reloaded.query(page=1, page_size=10)
    assert page_all.total == 3
    assert [e.record.id for e in page_all.items] == ["rec-fail-3", "rec-data-2", "rec-cad-1"]
    assert page_all.items[1].output_exists is True
    assert page_all.items[2].output_exists is True

    # Search, category, state, and pagination
    assert [e.record.id for e in reloaded.query(q="gear").items] == ["rec-cad-1"]
    assert [e.record.id for e in reloaded.query(category="data").items] == ["rec-data-2"]
    assert [e.record.id for e in reloaded.query(state="failed").items] == ["rec-fail-3"]
    p1 = reloaded.query(page=1, page_size=2)
    p2 = reloaded.query(page=2, page_size=2)
    assert p1.total == 3 and len(p1.items) == 2
    assert p2.total == 3 and len(p2.items) == 1
    assert p2.items[0].record.id == "rec-cad-1"

    # Live output_exists + cleanup_missing
    out_a.unlink()
    check_missing = reloaded.query(q="gear")
    assert check_missing.items[0].output_exists is False
    removed_missing = reloaded.cleanup_missing()
    assert removed_missing == 1
    assert reloaded.query().total == 2

    # Delete single + clear
    assert reloaded.delete("rec-fail-3") is True
    assert reloaded.delete("nonexistent") is False
    assert reloaded.query().total == 1
    assert reloaded.clear() == 1
    assert reloaded.query().total == 0

    # Trim to history_limit="50"
    for i in range(65):
        reloaded.add(
            HistoryRecord(
                id=f"bulk-{i:03d}",
                created_at=now + i,
                finished_at=now + i,
                duration_ms=10,
                state="succeeded",
                source_path=str(tmp_path / f"f_{i}.csv"),
                source_name=f"f_{i}.csv",
                source_format="csv",
                source_category="data",
                source_size_bytes=100,
                target_format="json",
                display_path=("csv", "json"),
                primary_output=str(out_b),
                outputs=(str(out_b),),
                output_size_bytes=10,
            )
        )
    after_trim = HistoryStore(cfg)
    trimmed_page = after_trim.query(page=1, page_size=100)
    assert trimmed_page.total == 50
    assert trimmed_page.items[0].record.id == "bulk-064"
    assert trimmed_page.items[-1].record.id == "bulk-015"

    # history_enabled=False ignores new additions
    after_trim.update_settings(
        Settings(
            mock=True,
            config_dir=tmp_path / "cfg",
            data_dir=tmp_path / "data",
            history_enabled=False,
            history_limit="50",
        )
    )
    assert after_trim.add(rec_cad) is None
    assert after_trim.query().total == 50


def test_history_rest_endpoints_delete_cleanup_clear(tmp_path: Path) -> None:
    """REST /api/history GET/DELETE/cleanup-missing/clear operate cleanly with token auth."""
    out_ok = tmp_path / "keep.json"
    out_gone = tmp_path / "gone.json"
    out_ok.write_text('{"ok": true}', encoding="utf-8")
    out_gone.write_text('{"gone": true}', encoding="utf-8")

    cfg = Settings(mock=True, config_dir=tmp_path / "cfg", data_dir=tmp_path / "data")
    app, rt = create_app(settings=cfg, token="hist-tok", serve_static=False)
    headers = {TOKEN_HEADER: "hist-tok"}

    now = time.time()
    for rid, out_p in (("h1", out_ok), ("h2", out_gone)):
        rt.history.add(
            HistoryRecord(
                id=rid,
                created_at=now,
                finished_at=now,
                duration_ms=15,
                state="succeeded",
                source_path=str(tmp_path / f"{rid}.csv"),
                source_name=f"{rid}.csv",
                source_format="csv",
                source_category="data",
                source_size_bytes=10,
                target_format="json",
                display_path=("csv", "json"),
                primary_output=str(out_p),
                outputs=(str(out_p),),
                output_size_bytes=10,
            )
        )

    out_gone.unlink()

    with TestClient(app) as client:
        r_clean = client.post("/api/history/cleanup-missing", headers=headers)
        assert r_clean.status_code == 200
        assert r_clean.json() == {"removed": 1}

        r_del_404 = client.delete("/api/history/does-not-exist", headers=headers)
        assert r_del_404.status_code == 404

        r_del_ok = client.delete("/api/history/h1", headers=headers)
        assert r_del_ok.status_code == 204

        r_clear = client.delete("/api/history", headers=headers)
        assert r_clear.status_code == 200
        assert r_clear.json() == {"removed": 0}


# --------------------------------------------------------------------------- 5. Settings & Policy


def test_settings_api_persistence_reset_open_logs_and_conflict_policies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET/PUT/reset /api/settings persist cleanly; conflict_policy rename/overwrite/skip work."""
    monkeypatch.delenv("ENGIBRIDGE_OUTPUT_DIR", raising=False)
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    custom_out = tmp_path / "custom_v2_out"

    cfg = load_settings(mock=False, config_dir=cfg_dir, data_dir=data_dir)
    app, rt = create_app(settings=cfg, token="set-tok", serve_static=False)
    headers = {TOKEN_HEADER: "set-tok"}

    opened_dirs: list[Path] = []
    monkeypatch.setattr(
        "engibridge.api.server._open_directory_in_file_manager",
        lambda p: opened_dirs.append(p),
    )

    with TestClient(app) as client:
        # 1. GET defaults
        r0 = client.get("/api/settings", headers=headers)
        assert r0.status_code == 200
        s0 = r0.json()
        assert s0["theme"] == "dark"
        assert s0["max_concurrency"] == 2
        assert s0["conflict_policy"] == "rename"
        assert s0["output_dir_is_default"] is True

        # 2. PUT partial patch
        r1 = client.put(
            "/api/settings",
            json={
                "theme": "light",
                "accent": "blueprint-blue",
                "max_concurrency": 3,
                "conflict_policy": "overwrite",
                "output_dir": str(custom_out),
                "history_limit": "50",
                "compact_mode": True,
            },
            headers=headers,
        )
        assert r1.status_code == 200, r1.text
        s1 = r1.json()
        assert s1["theme"] == "light"
        assert s1["accent"] == "blueprint-blue"
        assert s1["max_concurrency"] == 3
        assert s1["conflict_policy"] == "overwrite"
        assert s1["output_dir"] == str(custom_out)
        assert s1["output_dir_is_default"] is False
        assert s1["history_limit"] == "50"
        assert s1["compact_mode"] is True
        assert rt.jobs._slots.limit == 3

        # Persists across fresh load_settings
        reloaded = load_settings(mock=False, config_dir=cfg_dir, data_dir=data_dir)
        assert reloaded.theme == "light"
        assert reloaded.max_concurrency == 3
        assert reloaded.conflict_policy == "overwrite"
        assert reloaded.output_dir == custom_out

        # 3. POST /api/system/open-logs creates log_dir and invokes file manager
        r_logs = client.post("/api/system/open-logs", headers=headers)
        assert r_logs.status_code == 204
        assert rt.settings.log_dir.is_dir()
        assert opened_dirs == [rt.settings.log_dir]

        # 4. Exercise conflict_policy: rename -> overwrite -> skip on real CSV->JSON jobs
        csv_src = _make_real_csv(tmp_path / "policy_sample.csv", "k,v\na,1\n")

        # 4a. rename: two conversions produce policy_sample.json and policy_sample (1).json
        client.put("/api/settings", json={"conflict_policy": "rename"}, headers=headers)
        j1 = client.post(
            "/api/jobs",
            json={"source_path": str(csv_src), "target_format": "json"},
            headers=headers,
        ).json()
        done1 = rt.jobs.wait_for(j1["id"], timeout=30.0)
        assert done1.state == JobState.SUCCEEDED
        assert done1.primary_output == custom_out / "policy_sample.json"

        _make_real_csv(csv_src, "k,v\na,2\n")
        j2 = client.post(
            "/api/jobs",
            json={"source_path": str(csv_src), "target_format": "json"},
            headers=headers,
        ).json()
        done2 = rt.jobs.wait_for(j2["id"], timeout=30.0)
        assert done2.state == JobState.SUCCEEDED
        assert done2.primary_output == custom_out / "policy_sample (1).json"

        # 4b. overwrite: updates policy_sample.json in place with v=3
        client.put("/api/settings", json={"conflict_policy": "overwrite"}, headers=headers)
        _make_real_csv(csv_src, "k,v\na,3\n")
        j3 = client.post(
            "/api/jobs",
            json={"source_path": str(csv_src), "target_format": "json"},
            headers=headers,
        ).json()
        done3 = rt.jobs.wait_for(j3["id"], timeout=30.0)
        assert done3.state == JobState.SUCCEEDED
        assert done3.primary_output == custom_out / "policy_sample.json"
        assert "3" in (custom_out / "policy_sample.json").read_text(encoding="utf-8")

        # 4c. skip: keeps v=3 content untouched even though source now has v=999
        client.put("/api/settings", json={"conflict_policy": "skip"}, headers=headers)
        _make_real_csv(csv_src, "k,v\na,999\n")
        j4 = client.post(
            "/api/jobs",
            json={"source_path": str(csv_src), "target_format": "json"},
            headers=headers,
        ).json()
        done4 = rt.jobs.wait_for(j4["id"], timeout=30.0)
        assert done4.state == JobState.SUCCEEDED
        assert done4.primary_output == custom_out / "policy_sample.json"
        kept_text = (custom_out / "policy_sample.json").read_text(encoding="utf-8")
        assert "999" not in kept_text
        assert "3" in kept_text

        # 5. POST /api/settings/reset restores defaults
        r_reset = client.post("/api/settings/reset", headers=headers)
        assert r_reset.status_code == 200
        s_reset = r_reset.json()
        assert s_reset["theme"] == "dark"
        assert s_reset["accent"] == "signal-orange"
        assert s_reset["max_concurrency"] == 2
        assert s_reset["conflict_policy"] == "rename"
        assert s_reset["output_dir_is_default"] is True
        assert rt.jobs._slots.limit == 2
