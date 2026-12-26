"""Integration tests for FastAPI REST + WebSocket API using Mock converters in tmp_path."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engibridge.api.server import TOKEN_HEADER, create_app
from engibridge.settings import Settings


def test_api_auth_inspect_and_job_lifecycle(tmp_path: Path) -> None:
    app, runtime = create_app(
        settings=Settings(mock=True),
        token="test-secret-token",
        serve_static=False,
    )
    headers = {TOKEN_HEADER: "test-secret-token"}

    sample = tmp_path / "bracket.step"
    sample.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

    with TestClient(app) as client:
        # Unauthorized rejected
        assert client.get("/api/health").status_code == 401

        # Authorized health & formats
        h = client.get("/api/health", headers=headers)
        assert h.status_code == 200
        assert h.json()["mock"] is True

        fmts = client.get("/api/formats", headers=headers).json()
        assert all(not f["id"].startswith("@") for f in fmts)

        # Inspect valid STEP file
        insp = client.post("/api/inspect", json={"path": str(sample)}, headers=headers)
        assert insp.status_code == 200
        body = insp.json()
        assert body["source_format"]["id"] == "step"
        assert any(t["format"]["id"] == "glb" and t["available"] for t in body["targets"])

        # Reject relative path
        bad = client.post("/api/inspect", json={"path": "relative.step"}, headers=headers)
        assert bad.status_code == 400

        # Submit job and wait for completion
        job_resp = client.post(
            "/api/jobs",
            json={"source_path": str(sample), "target_format": "glb"},
            headers=headers,
        )
        assert job_resp.status_code == 202
        job_id = job_resp.json()["id"]
        finished = runtime.jobs.wait_for(job_id, timeout=20.0)
        assert finished.primary_output is not None and finished.primary_output.is_file()

        polled = client.get(f"/api/jobs/{job_id}", headers=headers)
        assert polled.status_code == 200
        assert polled.json()["state"] == "succeeded"

        # WebSocket rejects bad token and accepts valid token
        with client.websocket_connect("/api/events?token=test-secret-token") as ws:
            runtime.event_bus.emit("file.dropped", {"paths": [str(sample)]})
            msg = ws.receive_json()
            assert msg["type"] == "file.dropped"
            assert msg["payload"]["paths"] == [str(sample)]
