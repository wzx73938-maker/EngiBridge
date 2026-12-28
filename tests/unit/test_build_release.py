"""Packaging must leave running jobs and prior releases intact."""

import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_promote_keeps_existing_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    build = runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "build_win.py"))
    promote = build["promote_staged_dist"]
    dist = tmp_path / "dist" / "EngiBridge"
    stage = tmp_path / "build" / "dist_stage" / "EngiBridge"
    stage.mkdir(parents=True)
    dist.mkdir(parents=True)
    (tmp_path / "build" / "keep.txt").write_text("ok")
    (dist / "EngiBridge.exe").write_text("old")
    (stage / "EngiBridge.exe").write_text("new")
    promote.__globals__.update(
        ROOT=tmp_path,
        DIST_DIR=dist,
        DIST_EXE=dist / "EngiBridge.exe",
        STAGE_DIR=stage,
        STAGE_EXE=stage / "EngiBridge.exe",
    )

    def stop(*args: object, **kwargs: object) -> None:
        pytest.fail("A build must not kill running applications")

    monkeypatch.setattr(build["subprocess"], "run", stop)
    promote()
    assert (tmp_path / "build" / "keep.txt").read_text() == "ok"
    assert (dist / "EngiBridge.exe").read_text() == "new"
    assert any(p.read_text() == "old" for p in dist.parent.glob("*/EngiBridge.exe"))


def test_frozen_check_isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    build = runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "build_win.py"))
    monkeypatch.setenv("WIN_PD_OVERRIDE_LOCAL_APPDATA", "existing")
    monkeypatch.setenv("ENGIBRIDGE_MOCK", "1")

    class Checked(Exception):
        pass

    def inspect(*args: object, env: dict[str, str], **kwargs: object) -> None:
        tmp = Path(env["ENGIBRIDGE_OUTPUT_DIR"]).parent
        assert Path(env["WIN_PD_OVERRIDE_LOCAL_APPDATA"]).parent == tmp
        assert Path(env["TEMP"]) == tmp
        assert env["ENGIBRIDGE_MOCK"] == "0"
        assert env["ENGIBRIDGE_DISABLE_EXTERNAL_APPS"] == "1"
        raise Checked

    # Imported CAD libraries can use subprocess for Windows version detection.
    namespace = build["smoke_test_frozen_exe"].__globals__
    monkeypatch.setitem(namespace, "subprocess", SimpleNamespace(Popen=inspect))
    with pytest.raises(Checked):
        build["smoke_test_frozen_exe"](tmp_path / "EngiBridge.exe")


def test_packaging_avoids_blocking_windows_wmi_probe() -> None:
    # A stalled WMI provider can hang platform.machine() during mesh worker imports.
    import ast

    spec = Path(__file__).parents[2] / "packaging" / "engibridge.spec"
    tree = ast.parse(spec.read_text(encoding="utf-8"))
    exclusions = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "excludes" for t in node.targets)
    )
    assert "_wmi" in ast.literal_eval(exclusions)
