"""Unit tests verifying PyInstaller packaging spec hygiene and converter coverage."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "packaging" / "engibridge.spec"


def test_pyinstaller_spec_collects_converters_frontend_and_excludes_dev() -> None:
    text = SPEC.read_text(encoding="utf-8")
    assert 'collect_submodules("engibridge.converters")' in text
    assert 'collect_submodules("engibridge.engines")' in text
    assert "frontend/dist" in text
    assert "console=False" in text
    for excluded in ('"pytest"', '"ruff"', '"mypy"', '"playwright"', '"tkinter"'):
        assert excluded in text
