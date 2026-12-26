"""Phase 5 boundary safety, output-dir persistence, cancel/timeout zero-leak, and WebView2 tests."""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engibridge.api.server import TOKEN_HEADER, create_app
from engibridge.app import show_webview2_missing_dialog
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.graph import ConversionGraph
from engibridge.core.jobs import JobManager, JobState
from engibridge.core.safety import cleanup_stale_temp_jobs, validate_source_file
from engibridge.engines.base import build_default_registry
from engibridge.settings import Settings, load_settings


def test_unicode_spaces_parentheses_long_path_real_conversion(tmp_path: Path) -> None:
    import trimesh  # type: ignore[import-untyped]

    deep_dir = (
        tmp_path
        / "2026 工程项目 (第一阶段)"
        / "涡轮装配体 [含空格与括号] (Rev 04)"
        / "子目录_输出测试_长路径校验_ABCDEFGH"
    )
    deep_dir.mkdir(parents=True, exist_ok=True)
    src_stl = deep_dir / "涡轮壳体 (终版 v2).stl"
    trimesh.creation.box().export(str(src_stl))

    reg = ConverterRegistry.discover(mock=False)
    engines = build_default_registry(cache_file=tmp_path / "engines.json").probe_all(
        use_cache=False
    )
    route = ConversionGraph(reg.all(), engines).find_route("stl", "glb")
    assert route is not None and route.available

    out_dir = tmp_path / "导出结果 (含中文 空格)"
    settings = Settings(mock=False, output_dir=out_dir)
    # Remove conftest env override locally so settings.output_dir is exercised directly
    prev = os.environ.pop("ENGIBRIDGE_OUTPUT_DIR", None)
    try:
        mgr = JobManager(settings)
        job = mgr.wait_for(mgr.submit(src_stl, route).id, timeout=25.0)
    finally:
        if prev is not None:
            os.environ["ENGIBRIDGE_OUTPUT_DIR"] = prev

    assert job.state == JobState.SUCCEEDED, job.error
    assert job.primary_output is not None
    assert job.primary_output.parent == out_dir
    assert job.primary_output.name == "涡轮壳体 (终版 v2).glb"
    assert job.primary_output.stat().st_size > 0


def test_empty_corrupt_fake_extension_and_device_paths_no_raw_traceback(tmp_path: Path) -> None:
    app, _runtime = create_app(
        settings=Settings(mock=False, config_dir=tmp_path / "cfg", data_dir=tmp_path / "data"),
        token="tok",
        serve_static=False,
    )
    headers = {TOKEN_HEADER: "tok"}

    # 1. Reserved Windows device path rejected
    with pytest.raises(EngiBridgeError) as dev_exc:
        validate_source_file(r"C:\Temp\CON.step", max_bytes=1024 * 1024)
    assert dev_exc.value.code == ErrorCode.INVALID_REQUEST

    # 2. Empty 0-byte file rejected cleanly with Chinese message
    empty_file = tmp_path / "empty.stl"
    empty_file.write_bytes(b"")

    # 3. Renamed fake-extension garbage file (.stl containing plain text)
    fake_stl = tmp_path / "fake_renamed.stl"
    fake_stl.write_text("NOT A REAL STL MESH FILE JUST GARBAGE", encoding="utf-8")

    # 4. Oversized check
    with pytest.raises(EngiBridgeError) as size_exc:
        validate_source_file(str(fake_stl), max_bytes=4)
    assert size_exc.value.code == ErrorCode.FILE_TOO_LARGE

    with TestClient(app) as client:
        r_empty = client.post("/api/inspect", json={"path": str(empty_file)}, headers=headers)
        assert r_empty.status_code == 400
        body = r_empty.json()
        assert body["code"] == "DETECTION_FAILED"
        assert "空文件" in body["message"]
        assert "Traceback" not in str(body)

        # Fake STL fails gracefully during conversion with Chinese error, zero raw traceback leak
        r_job = client.post(
            "/api/jobs",
            json={"source_path": str(fake_stl), "target_format": "glb"},
            headers=headers,
        )
        assert r_job.status_code == 202
        job_id = r_job.json()["id"]
        finished = app.state.runtime.jobs.wait_for(job_id, timeout=20.0)
        assert finished.state == JobState.FAILED
        assert finished.error is not None
        assert finished.error.code == ErrorCode.CONVERSION_FAILED
        assert finished.error.message


def test_cancel_and_timeout_leave_zero_temp_dirs_and_zero_zombies(tmp_path: Path) -> None:
    step_file = tmp_path / "slow_part.step"
    step_file.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

    reg = ConverterRegistry.discover(mock=True)
    route = ConversionGraph(reg.all(), {}).find_route("step", "glb")
    assert route is not None

    jobs_temp_root = Path(tempfile.gettempdir()) / "EngiBridge" / "jobs"

    # 1. Cancel mid-run
    mgr_cancel = JobManager(Settings(mock=True))
    j1 = mgr_cancel.submit(step_file, route, options={"delay_s": 8.0})
    time.sleep(0.2)
    mgr_cancel.cancel(j1.id)
    done1 = mgr_cancel.wait_for(j1.id, timeout=15.0)
    assert done1.state == JobState.CANCELLED
    assert not (jobs_temp_root / j1.id).exists()
    assert j1.id not in mgr_cancel._processes

    # 2. Timeout hard-kill
    mgr_timeout = JobManager(Settings(mock=True), timeout_s=0.4)
    j2 = mgr_timeout.submit(step_file, route, options={"delay_s": 8.0})
    done2 = mgr_timeout.wait_for(j2.id, timeout=15.0)
    assert done2.state == JobState.FAILED
    assert done2.error is not None and done2.error.code == ErrorCode.TIMEOUT
    assert not (jobs_temp_root / j2.id).exists()
    assert j2.id not in mgr_timeout._processes


def test_output_dir_persistence_and_restore_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ENGIBRIDGE_OUTPUT_DIR", raising=False)
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    custom_dir = tmp_path / "custom_exports"

    settings = load_settings(mock=True, config_dir=cfg_dir, data_dir=data_dir)
    app, _runtime = create_app(settings=settings, token="tok", serve_static=False)
    headers = {TOKEN_HEADER: "tok"}

    with TestClient(app) as client:
        # Initially default
        r0 = client.get("/api/system/output-dir", headers=headers)
        assert r0.status_code == 200
        assert r0.json()["is_default"] is True

        # Update to custom directory
        r1 = client.put(
            "/api/system/output-dir",
            json={"path": str(custom_dir)},
            headers=headers,
        )
        assert r1.status_code == 200
        assert r1.json()["path"] == str(custom_dir)
        assert r1.json()["is_default"] is False

        # Persists across fresh load_settings()
        reloaded = load_settings(mock=True, config_dir=cfg_dir, data_dir=data_dir)
        assert reloaded.output_dir == custom_dir

        # Restore default Desktop
        r2 = client.put("/api/system/output-dir", json={"path": None}, headers=headers)
        assert r2.status_code == 200
        assert r2.json()["is_default"] is True
        assert load_settings(mock=True, config_dir=cfg_dir, data_dir=data_dir).output_dir is None


def test_stale_temp_cleanup_and_webview2_dialog_mock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_jobs = tmp_path / "jobs"
    old_job = fake_jobs / "old_job"
    fresh_job = fake_jobs / "fresh_job"
    old_job.mkdir(parents=True)
    fresh_job.mkdir(parents=True)
    old_ts = time.time() - 48 * 3600
    os.utime(old_job, (old_ts, old_ts))

    removed = cleanup_stale_temp_jobs(base_dir=fake_jobs, max_age_hours=24.0)
    assert removed == 1
    assert not old_job.exists()
    assert fresh_job.exists()

    # Mock MessageBoxW on Windows
    import ctypes
    import sys

    if sys.platform == "win32":
        calls: list[tuple[object, ...]] = []
        monkeypatch.setattr(ctypes.windll.user32, "MessageBoxW", lambda *a: calls.append(a))
        show_webview2_missing_dialog("WebView2 runtime missing")
        assert len(calls) == 1
        assert "WebView2" in str(calls[0][1])
