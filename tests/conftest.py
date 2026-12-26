"""Global pytest fixtures for EngiBridge."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def redirect_output_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Force every test's output directory into tmp_path (never touch real Desktop)."""
    out_dir = tmp_path / "engibridge_output"
    out_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ENGIBRIDGE_OUTPUT_DIR", str(out_dir))
    return out_dir
