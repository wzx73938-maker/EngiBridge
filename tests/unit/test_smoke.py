"""Smoke tests for the EngiBridge Python package scaffold."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


def test_python_version_is_312() -> None:
    assert sys.version_info[:2] == (3, 12)


def test_package_exposes_version() -> None:
    import tomllib

    import engibridge

    assert isinstance(engibridge.__version__, str)
    assert engibridge.__version__ == "2.1.14"
    project = Path(__file__).resolve().parents[2] / "pyproject.toml"
    assert (
        engibridge.__version__
        == tomllib.loads(project.read_text(encoding="utf8"))["project"]["version"]
    )


def test_output_dir_is_redirected_to_tmp(tmp_path: Path) -> None:
    env_dir = os.environ.get("ENGIBRIDGE_OUTPUT_DIR")
    assert env_dir is not None
    out_path = Path(env_dir)
    assert out_path.is_dir()
    assert out_path.parent == tmp_path


@pytest.mark.slow
def test_slow_marker_registered() -> None:
    assert True


@pytest.mark.e2e
def test_e2e_marker_registered() -> None:
    assert True


@pytest.mark.engine("solidworks")
def test_engine_marker_registered() -> None:
    assert True
