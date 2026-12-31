"""Engine availability must reflect the active desktop environment."""

from pathlib import Path

import pytest

from engibridge.engines import winreg_utils
from engibridge.engines.apps import FreeCadProbe, SolidWorksProbe
from engibridge.engines.base import EngineRegistry


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("initially_offline", [False, True])
def test_engine_cache_respects_app_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, restart: bool, initially_offline: bool
) -> None:
    flag = "ENGIBRIDGE_DISABLE_EXTERNAL_APPS"
    monkeypatch.setattr(winreg_utils, "which", lambda *_: "FreeCADCmd.exe")
    monkeypatch.setenv(flag, str(int(initially_offline)))
    cache = tmp_path / "engines.json"
    registry = EngineRegistry([FreeCadProbe()], cache_file=cache)
    assert registry.probe_all()["app:freecad"].available != initially_offline
    monkeypatch.setenv(flag, str(int(not initially_offline)))
    if restart:
        registry = EngineRegistry([FreeCadProbe()], cache_file=cache)
    assert registry.probe_all()["app:freecad"].available == initially_offline


def test_solidworks_leftovers_cannot_enable_com_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", raising=False)
    monkeypatch.setattr(winreg_utils, "is_windows", lambda: True)
    monkeypatch.setattr(winreg_utils, "list_reg_subkeys", lambda *_: ["SOLIDWORKS 2025"])
    values = {r"SldWorks.Application\CurVer": "SldWorks.Application.33"}
    monkeypatch.setattr(
        winreg_utils, "read_reg_value", lambda h, k, v="": values.get(k) if not v else str(tmp_path)
    )
    status = SolidWorksProbe().probe()
    assert not status.available
    assert status.install_hint and "COM" in status.detail
    values[r"SldWorks.Application.33\CLSID"] = "{test-clsid}"
    assert SolidWorksProbe().probe().available
