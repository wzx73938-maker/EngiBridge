"""Unit tests for CAD B-Rep, 2D Drawing, COM Session Manager, and Commercial Bridges."""

from __future__ import annotations

import ast
import subprocess
import sys
import types
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import ValidationError

from engibridge.converters.base import Artifact, Fidelity, Isolation
from engibridge.converters.bridges.catia_bridge import (
    CatiaCatpartToStepConverter,
    CatiaCatproductToStepConverter,
)
from engibridge.converters.bridges.freecad_bridge import (
    FreeCadFcstdToStepConverter,
    FreeCadStepToIgesConverter,
)
from engibridge.converters.bridges.solidworks_bridge import (
    SwSldasmToStepConverter,
    SwSldasmToXtConverter,
    SwSlddrwToDxfConverter,
    SwSlddrwToPdfConverter,
    SwSldprtToStepConverter,
    SwSldprtToXtConverter,
)
from engibridge.converters.cad.ocp_conv import (
    BrepReadConverter,
    BrepWriteConverter,
    IgesReadConverter,
    IgesWriteConverter,
    ShapeBundle,
    StepReadConverter,
    StepWriteConverter,
    extract_shape,
)
from engibridge.converters.cad.tessellate import (
    GmshVolumeMeshConverter,
    ShapeTessellateConverter,
    TessellateOptions,
)
from engibridge.converters.drawing.dxf_svg_conv import (
    DxfReadConverter,
    DxfWriteConverter,
    SvgReadConverter,
    SvgWriteConverter,
    _parse_svg_path_subpaths,
    _populate_msp_from_svg_root,
)
from engibridge.converters.drawing.oda_dwg import (
    OdaDwgToDxfConverter,
    OdaDxfToDwgConverter,
)
from engibridge.converters.drawing.pdf_png_conv import PdfReadConverter
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.engines.apps import FreeCadProbe, OdaProbe
from engibridge.engines.base import EngineKind, EngineStatus
from engibridge.engines.com_session import ComAppSession

# --------------------------------------------------------------------------- helpers


class _StubContext:
    def __init__(
        self,
        work_dir: Path,
        *,
        source_stem: str = "sample",
        options: Mapping[str, Any] | None = None,
        job_id: str = "job-test",
    ) -> None:
        self.job_id = job_id
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.options: Mapping[str, Any] = dict(options or {})
        self.source_stem = source_stem
        self.progress: list[tuple[float, str]] = []
        self.logs: list[tuple[str, str]] = []

    def report(self, fraction: float, message: str = "") -> None:
        self.progress.append((fraction, message))

    def log(
        self,
        level: Literal["debug", "info", "warning", "error"],
        message: str,
    ) -> None:
        self.logs.append((level, message))

    def check_cancelled(self) -> None:
        return None

    def output_path(self, suffix: str) -> Path:
        norm = suffix if suffix.startswith(".") else f".{suffix}"
        return self.work_dir / f"{self.source_stem}{norm}"


class _FakePythonCom:
    def __init__(self) -> None:
        self.events: list[str] = []

    def CoInitialize(self) -> None:
        self.events.append("CoInitialize")

    def CoUninitialize(self) -> None:
        self.events.append("CoUninitialize")


class _FakeSwExtension:
    def __init__(self, *, succeed: bool = True, boom: Exception | None = None) -> None:
        self.succeed = succeed
        self.boom = boom
        self.saved_paths: list[str] = []

    def SaveAs3(
        self,
        out_path: str,
        _version: int,
        _options: int,
        _export_data: Any,
        _advanced: Any,
        _errors: int,
        _warnings: int,
    ) -> tuple[bool, int, int]:
        self.saved_paths.append(out_path)
        if self.boom is not None:
            raise self.boom
        if self.succeed:
            Path(out_path).write_bytes(b"FAKE-SOLIDWORKS-EXPORT-DATA")
            return (True, 0, 0)
        return (False, 1, 0)


class _FakeSwModel:
    def __init__(
        self,
        title: str,
        *,
        save_succeed: bool = True,
        save_boom: Exception | None = None,
    ) -> None:
        self._title = title
        self.Extension = _FakeSwExtension(succeed=save_succeed, boom=save_boom)

    def GetTitle(self) -> str:
        return self._title


class _FakeSwApp:
    def __init__(
        self,
        *,
        open_succeed: bool = True,
        save_succeed: bool = True,
        save_boom: Exception | None = None,
    ) -> None:
        self.Visible: bool = True
        self.open_succeed = open_succeed
        self.save_succeed = save_succeed
        self.save_boom = save_boom
        self.opened: list[tuple[str, int]] = []
        self.closed_docs: list[str] = []
        self.exit_called = 0

    def OpenDoc6(
        self,
        path: str,
        doc_type: int,
        _options: int,
        _config: str,
        _errors: int,
        _warnings: int,
    ) -> tuple[Any, int, int]:
        self.opened.append((path, doc_type))
        if not self.open_succeed:
            return (None, 2, 0)
        model = _FakeSwModel(
            Path(path).name,
            save_succeed=self.save_succeed,
            save_boom=self.save_boom,
        )
        return (model, 0, 0)

    def CloseDoc(self, title: str) -> None:
        self.closed_docs.append(title)

    def ExitApp(self) -> None:
        self.exit_called += 1


class _FakeCatiaDoc:
    def __init__(self, *, boom: Exception | None = None, write_output: bool = True) -> None:
        self.boom = boom
        self.write_output = write_output
        self.exports: list[tuple[str, str]] = []
        self.closed = 0

    def ExportData(self, out_path: str, fmt: str) -> None:
        self.exports.append((out_path, fmt))
        if self.boom is not None:
            raise self.boom
        if self.write_output:
            Path(out_path).write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

    def Close(self) -> None:
        self.closed += 1


class _FakeCatiaDocuments:
    def __init__(self, doc: _FakeCatiaDoc | None) -> None:
        self.doc = doc
        self.opened: list[str] = []

    def Open(self, path: str) -> _FakeCatiaDoc | None:
        self.opened.append(path)
        return self.doc


class _FakeCatiaApp:
    def __init__(self, doc: _FakeCatiaDoc | None) -> None:
        self.Visible: bool = True
        self.DisplayFileAlerts: bool = True
        self.Documents = _FakeCatiaDocuments(doc)
        self.quit_called = 0

    def Quit(self) -> None:
        self.quit_called += 1


# ----------------------------------------------------------------------- 1. Lazy import & registry


def test_zero_heavy_top_level_imports() -> None:
    """Importing all CAD/Drawing/Bridges/COM modules must not pull heavy libs into sys.modules."""
    probe_code = """
import sys
modules = [
    "engibridge.engines.com_session",
    "engibridge.converters.cad.ocp_conv",
    "engibridge.converters.cad.gmsh_occ_conv",
    "engibridge.converters.cad.tessellate",
    "engibridge.converters.drawing.dxf_svg_conv",
    "engibridge.converters.drawing.pdf_png_conv",
    "engibridge.converters.drawing.oda_dwg",
    "engibridge.converters.bridges.solidworks_bridge",
    "engibridge.converters.bridges.catia_bridge",
    "engibridge.converters.bridges.freecad_bridge",
]
for m in modules:
    __import__(m)

forbidden = [
    "OCP", "gmsh", "trimesh", "meshio", "ezdxf",
    "matplotlib", "fitz", "win32com", "pythoncom",
]
leaked = [lib for lib in forbidden if lib in sys.modules]
assert not leaked, f"Leaked top-level imports: {leaked}"
print("CLEAN")
"""
    proc = subprocess.run(
        [sys.executable, "-c", probe_code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "CLEAN" in proc.stdout


def test_all_expected_converters_registered() -> None:
    reg = ConverterRegistry.discover(mock=False)
    expected_ids = {
        "cad.step_read",
        "cad.step_write",
        "cad.iges_read",
        "cad.iges_write",
        "cad.brep_read",
        "cad.brep_write",
        "cad.shape_tessellate",
        "cad.gmsh_volume_mesh",
        "drawing.dxf_read",
        "drawing.dxf_write",
        "drawing.svg_write",
        "drawing.svg_read",
        "drawing.pdf_write",
        "drawing.png_write",
        "drawing.pdf_read",
        "drawing.oda_dwg_to_dxf",
        "drawing.oda_dxf_to_dwg",
        "bridges.sw_sldprt_to_step",
        "bridges.sw_sldasm_to_step",
        "bridges.sw_sldprt_to_xt",
        "bridges.sw_sldasm_to_xt",
        "bridges.sw_slddrw_to_pdf",
        "bridges.sw_slddrw_to_dxf",
        "bridges.catia_catpart_to_step",
        "bridges.catia_catproduct_to_step",
        "bridges.freecad_fcstd_to_step",
        "bridges.freecad_step_to_iges",
    }
    discovered = {c.id for c in reg.all()}
    assert expected_ids.issubset(discovered)

    assert reg.get("cad.iges_write").fidelity == Fidelity.METADATA_LOSS
    assert reg.get("cad.shape_tessellate").options_model is TessellateOptions
    assert reg.get("bridges.sw_sldprt_to_step").isolation == Isolation.COM
    assert reg.get("bridges.catia_catpart_to_step").isolation == Isolation.COM
    assert reg.get("bridges.freecad_step_to_iges").cost_bias == 2.0


def test_shape_bundle_extract_helper() -> None:
    sentinel = object()
    bundle = ShapeBundle(shape=sentinel, units="mm", meta={"source": "step"})
    assert extract_shape(bundle) is sentinel
    assert extract_shape(sentinel) is sentinel


# --------------------------------------------------------------------------- 2. TessellateOptions


def test_tessellate_options_validation() -> None:
    default_opts = TessellateOptions()
    assert default_opts.linear_deflection == pytest.approx(0.1)
    assert default_opts.angular_deflection == pytest.approx(0.5)

    custom = TessellateOptions(linear_deflection=0.05, angular_deflection=0.25)
    assert custom.linear_deflection == pytest.approx(0.05)

    with pytest.raises(ValidationError):
        TessellateOptions(linear_deflection=0.0)
    with pytest.raises(ValidationError):
        TessellateOptions(linear_deflection=-0.1)
    with pytest.raises(ValidationError):
        TessellateOptions(angular_deflection=0.0)
    with pytest.raises(ValidationError):
        TessellateOptions(angular_deflection=-0.5)


# --------------------------------------------------------------------------- 3. ComAppSession


def test_com_session_new_instance_calls_exit_and_uninitialize() -> None:
    fake_com = _FakePythonCom()
    fake_app = _FakeSwApp()

    session = ComAppSession(
        "SldWorks.Application",
        app_name="SOLIDWORKS",
        dispatch_factory=lambda _pid: fake_app,
        pythoncom_module=fake_com,
    )
    with session as app:
        assert app is fake_app
        assert session.started_new is True
        assert fake_app.Visible is False

    assert fake_app.exit_called == 1
    assert fake_com.events == ["CoInitialize", "CoUninitialize"]


def test_com_session_attached_instance_never_kills_user_app() -> None:
    fake_com = _FakePythonCom()
    existing_app = _FakeSwApp()
    existing_app.Visible = True
    dispatch_called = False

    def _never_dispatch(_pid: str) -> Any:
        nonlocal dispatch_called
        dispatch_called = True
        return _FakeSwApp()

    session = ComAppSession(
        "SldWorks.Application",
        app_name="SOLIDWORKS",
        active_factory=lambda _pid: existing_app,
        dispatch_factory=_never_dispatch,
        pythoncom_module=fake_com,
    )
    with session as app:
        assert app is existing_app
        assert session.started_new is False
        assert existing_app.Visible is True

    assert dispatch_called is False
    assert existing_app.exit_called == 0
    assert fake_com.events == ["CoInitialize", "CoUninitialize"]


def test_com_session_uninitializes_even_when_body_raises() -> None:
    fake_com = _FakePythonCom()
    fake_app = _FakeSwApp()

    session = ComAppSession(
        "SldWorks.Application",
        app_name="SOLIDWORKS",
        dispatch_factory=lambda _pid: fake_app,
        pythoncom_module=fake_com,
    )
    with pytest.raises(RuntimeError, match="boom"), session:
        raise RuntimeError("boom")

    assert fake_app.exit_called == 1
    assert fake_com.events == ["CoInitialize", "CoUninitialize"]


def test_com_session_dispatch_error_translates_and_uninitializes() -> None:
    fake_com = _FakePythonCom()

    def _failing_dispatch(_pid: str) -> Any:
        raise OSError("CLSID not registered")

    session = ComAppSession(
        "SldWorks.Application",
        app_name="SOLIDWORKS",
        dispatch_factory=_failing_dispatch,
        pythoncom_module=fake_com,
    )
    with pytest.raises(EngiBridgeError) as exc_info, session:
        pass

    assert exc_info.value.code == ErrorCode.ENGINE_FAILED
    assert fake_com.events == ["CoInitialize", "CoUninitialize"]


# --------------------------------------------------------------------------- 4. SolidWorks bridges


@pytest.mark.parametrize(
    ("conv_cls", "src_name", "expected_doc_type", "expected_suffix"),
    [
        (SwSldprtToStepConverter, "part.sldprt", 1, ".step"),
        (SwSldasmToStepConverter, "assy.sldasm", 2, ".step"),
        (SwSldprtToXtConverter, "part.sldprt", 1, ".x_t"),
        (SwSldasmToXtConverter, "assy.sldasm", 2, ".x_t"),
        (SwSlddrwToPdfConverter, "sheet.slddrw", 3, ".pdf"),
        (SwSlddrwToDxfConverter, "sheet.slddrw", 3, ".dxf"),
    ],
)
def test_solidworks_bridges_happy_path_attached_instance(
    tmp_path: Path,
    conv_cls: type[Any],
    src_name: str,
    expected_doc_type: int,
    expected_suffix: str,
) -> None:
    src_file = tmp_path / src_name
    src_file.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1fake-sw")
    fake_com = _FakePythonCom()
    fake_app = _FakeSwApp()

    conv = conv_cls(
        session_factory=lambda: ComAppSession(
            "SldWorks.Application",
            app_name="SOLIDWORKS",
            active_factory=lambda _pid: fake_app,
            pythoncom_module=fake_com,
        )
    )
    ctx = _StubContext(tmp_path / "work", source_stem=src_file.stem)
    out = conv.convert(Artifact.file(conv.source, src_file), ctx)

    assert out.path is not None and out.path.is_file()
    assert out.path.suffix == expected_suffix
    assert out.path.stat().st_size > 0
    assert fake_app.opened == [(str(src_file.resolve()), expected_doc_type)]
    assert fake_app.closed_docs == [src_name]
    assert fake_app.exit_called == 0  # Attached to user's running instance
    assert fake_com.events == ["CoInitialize", "CoUninitialize"]


def test_solidworks_bridge_errors_close_doc_and_translate(tmp_path: Path) -> None:
    src_file = tmp_path / "broken.sldprt"
    src_file.write_bytes(b"corrupt")
    ctx = _StubContext(tmp_path / "work", source_stem="broken")

    # 1) OpenDoc6 returns None -> CONVERSION_FAILED
    fake_com_1 = _FakePythonCom()
    fake_app_1 = _FakeSwApp(open_succeed=False)
    conv_1 = SwSldprtToStepConverter(
        session_factory=lambda: ComAppSession(
            "SldWorks.Application",
            app_name="SOLIDWORKS",
            dispatch_factory=lambda _pid: fake_app_1,
            pythoncom_module=fake_com_1,
        )
    )
    with pytest.raises(EngiBridgeError) as exc1:
        conv_1.convert(Artifact.file("sldprt", src_file), ctx)
    assert exc1.value.code == ErrorCode.CONVERSION_FAILED
    assert fake_app_1.exit_called == 1
    assert fake_com_1.events == ["CoInitialize", "CoUninitialize"]

    # 2) Raw COM exception during SaveAs3 -> ENGINE_FAILED + CloseDoc + CoUninitialize
    fake_com_2 = _FakePythonCom()
    fake_app_2 = _FakeSwApp(save_boom=RuntimeError("RPC_E_SERVERFAULT"))
    conv_2 = SwSldprtToStepConverter(
        session_factory=lambda: ComAppSession(
            "SldWorks.Application",
            app_name="SOLIDWORKS",
            dispatch_factory=lambda _pid: fake_app_2,
            pythoncom_module=fake_com_2,
        )
    )
    with pytest.raises(EngiBridgeError) as exc2:
        conv_2.convert(Artifact.file("sldprt", src_file), ctx)
    assert exc2.value.code == ErrorCode.ENGINE_FAILED
    assert fake_app_2.closed_docs == ["broken.sldprt"]
    assert fake_app_2.exit_called == 1
    assert fake_com_2.events == ["CoInitialize", "CoUninitialize"]


# --------------------------------------------------------------------------- 5. CATIA bridges


@pytest.mark.parametrize(
    ("conv_cls", "src_name"),
    [
        (CatiaCatpartToStepConverter, "bracket.catpart"),
        (CatiaCatproductToStepConverter, "assembly.catproduct"),
    ],
)
def test_catia_bridges_happy_path_and_cleanup(
    tmp_path: Path,
    conv_cls: type[Any],
    src_name: str,
) -> None:
    src_file = tmp_path / src_name
    src_file.write_bytes(b"fake-catia-binary")
    fake_com = _FakePythonCom()
    fake_doc = _FakeCatiaDoc()
    fake_app = _FakeCatiaApp(fake_doc)

    conv = conv_cls(
        session_factory=lambda: ComAppSession(
            "CATIA.Application",
            app_name="CATIA V5",
            quit_methods=("Quit",),
            active_factory=lambda _pid: fake_app,
            pythoncom_module=fake_com,
        )
    )
    ctx = _StubContext(tmp_path / "work", source_stem=src_file.stem)
    out = conv.convert(Artifact.file(conv.source, src_file), ctx)

    assert out.path is not None and out.path.is_file()
    assert out.path.suffix == ".step"
    assert fake_doc.exports == [(str(out.path.resolve()), "stp")]
    assert fake_doc.closed == 1
    assert fake_app.DisplayFileAlerts is True  # Restored
    assert fake_app.quit_called == 0  # Attached to user's instance
    assert fake_com.events == ["CoInitialize", "CoUninitialize"]


def test_catia_bridge_com_error_translates_and_restores(tmp_path: Path) -> None:
    src_file = tmp_path / "part.catpart"
    src_file.write_bytes(b"fake")
    fake_com = _FakePythonCom()
    fake_doc = _FakeCatiaDoc(boom=RuntimeError("CATIA license expired"))
    fake_app = _FakeCatiaApp(fake_doc)

    conv = CatiaCatpartToStepConverter(
        session_factory=lambda: ComAppSession(
            "CATIA.Application",
            app_name="CATIA V5",
            quit_methods=("Quit",),
            dispatch_factory=lambda _pid: fake_app,
            pythoncom_module=fake_com,
        )
    )
    ctx = _StubContext(tmp_path / "work", source_stem="part")
    with pytest.raises(EngiBridgeError) as exc_info:
        conv.convert(Artifact.file("catpart", src_file), ctx)

    assert exc_info.value.code == ErrorCode.ENGINE_FAILED
    assert fake_doc.closed == 1
    assert fake_app.DisplayFileAlerts is True
    assert fake_app.quit_called == 1
    assert fake_com.events == ["CoInitialize", "CoUninitialize"]


# --------------------------------------------------------------------------- 6. ODA CLI bridges


def test_oda_dwg_to_dxf_and_dxf_to_dwg_fake_runner(tmp_path: Path) -> None:
    dwg_file = tmp_path / "floorplan.dwg"
    dwg_file.write_bytes(b"AC1032fake-dwg")
    seen_cmds: list[list[str]] = []

    def _fake_runner(cmd: Sequence[str], _timeout: float) -> subprocess.CompletedProcess[str]:
        cmd_list = list(cmd)
        seen_cmds.append(cmd_list)
        out_dir = Path(cmd_list[2])
        out_type = cmd_list[4]
        ext = ".dxf" if out_type == "DXF" else ".dwg"
        (out_dir / f"floorplan{ext}").write_bytes(b"0\nSECTION\n2\nEOF\n")
        return subprocess.CompletedProcess(cmd_list, 0, stdout="ok", stderr="")

    ctx_1 = _StubContext(tmp_path / "work1", source_stem="floorplan")
    c1 = OdaDwgToDxfConverter(executable="C:/ODA/ODAFileConverter.exe", runner=_fake_runner)
    out_dxf = c1.convert(Artifact.file("dwg", dwg_file), ctx_1)
    assert out_dxf.path is not None and out_dxf.path.suffix == ".dxf"
    assert seen_cmds[0][0] == "C:/ODA/ODAFileConverter.exe"
    assert seen_cmds[0][4] == "DXF"

    ctx_2 = _StubContext(tmp_path / "work2", source_stem="floorplan")
    c2 = OdaDxfToDwgConverter(executable="C:/ODA/ODAFileConverter.exe", runner=_fake_runner)
    out_dwg = c2.convert(Artifact.file("dxf", out_dxf.path), ctx_2)
    assert out_dwg.path is not None and out_dwg.path.suffix == ".dwg"
    assert seen_cmds[1][4] == "DWG"


def test_oda_errors_missing_engine_failure_and_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dwg_file = tmp_path / "drawing.dwg"
    dwg_file.write_bytes(b"AC1032")
    ctx = _StubContext(tmp_path / "work", source_stem="drawing")

    # Missing executable via probe
    monkeypatch.setattr(
        OdaProbe,
        "probe",
        lambda _self: EngineStatus(
            id="cli:oda",
            name="ODA",
            kind=EngineKind.CLI_TOOL,
            available=False,
        ),
    )
    with pytest.raises(EngiBridgeError) as exc_missing:
        OdaDwgToDxfConverter().convert(Artifact.file("dwg", dwg_file), ctx)
    assert exc_missing.value.code == ErrorCode.ENGINE_MISSING

    # Non-zero exit code
    def _fail_runner(cmd: Sequence[str], _timeout: float) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(cmd), 2, stdout="", stderr="invalid dwg")

    with pytest.raises(EngiBridgeError) as exc_fail:
        OdaDwgToDxfConverter(executable="oda.exe", runner=_fail_runner).convert(
            Artifact.file("dwg", dwg_file), ctx
        )
    assert exc_fail.value.code == ErrorCode.ENGINE_FAILED

    # Timeout
    def _timeout_runner(cmd: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(list(cmd), timeout)

    with pytest.raises(EngiBridgeError) as exc_to:
        OdaDwgToDxfConverter(executable="oda.exe", runner=_timeout_runner).convert(
            Artifact.file("dwg", dwg_file), ctx
        )
    assert exc_to.value.code == ErrorCode.TIMEOUT


# --------------------------------------------------------------------------- 7. FreeCAD bridges


@pytest.mark.parametrize(
    ("conv_cls", "src_name", "expected_suffix", "expected_snippet"),
    [
        (FreeCadFcstdToStepConverter, "housing.fcstd", ".step", "FreeCAD.openDocument"),
        (FreeCadStepToIgesConverter, "housing.step", ".iges", "Part.insert"),
    ],
)
def test_freecad_bridges_generate_valid_script_and_export(
    tmp_path: Path,
    conv_cls: type[Any],
    src_name: str,
    expected_suffix: str,
    expected_snippet: str,
) -> None:
    src_file = tmp_path / src_name
    src_file.write_bytes(b"PK\x03\x04fake-cad")
    ctx = _StubContext(tmp_path / "work", source_stem="housing")
    expected_out = ctx.output_path(expected_suffix)
    captured_script = ""

    def _fake_runner(cmd: Sequence[str], _timeout: float) -> subprocess.CompletedProcess[str]:
        nonlocal captured_script
        assert cmd[0] == "C:/FreeCAD/bin/FreeCADCmd.exe"
        script_path = Path(cmd[1])
        assert script_path.is_file()
        assert script_path.parent == ctx.work_dir
        captured_script = script_path.read_text(encoding="utf-8")
        # Ensure generated Python script parses cleanly
        ast.parse(captured_script)
        expected_out.write_text("EXPORTED-BY-FAKE-FREECAD\n", encoding="utf-8")
        return subprocess.CompletedProcess(list(cmd), 0, stdout="", stderr="")

    conv = conv_cls(executable="C:/FreeCAD/bin/FreeCADCmd.exe", runner=_fake_runner)
    out = conv.convert(Artifact.file(conv.source, src_file), ctx)
    assert out.path == expected_out
    assert expected_snippet in captured_script
    assert "Part.export" in captured_script


def test_freecad_missing_engine_raises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_file = tmp_path / "model.fcstd"
    src_file.write_bytes(b"PK\x03\x04")
    ctx = _StubContext(tmp_path / "work", source_stem="model")
    monkeypatch.setattr(
        FreeCadProbe,
        "probe",
        lambda _self: EngineStatus(
            id="app:freecad",
            name="FreeCAD",
            kind=EngineKind.DESKTOP_APP,
            available=False,
        ),
    )
    with pytest.raises(EngiBridgeError) as exc_info:
        FreeCadFcstdToStepConverter().convert(Artifact.file("fcstd", src_file), ctx)
    assert exc_info.value.code == ErrorCode.ENGINE_MISSING


# ----------------------------------------------------------------------- 8. SVG & PDF & Gmsh logic


def test_svg_stdlib_parser_handles_primitives_and_paths() -> None:
    svg_xml = """
    <svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">
      <line x1="0" y1="0" x2="10" y2="20" />
      <rect x="5" y="5" width="20" height="10" />
      <circle cx="15" cy="15" r="7.5" />
      <polyline points="0,0 10,5 20,0" />
      <polygon points="0,0 10,0 5,10" />
      <path d="M 0 0 L 10 0 H 20 V 10 h -5 v -5 Z" />
    </svg>
    """
    root = ET.fromstring(svg_xml)

    class _FakeMsp:
        def __init__(self) -> None:
            self.items: list[tuple[str, Any]] = []

        def add_line(self, p1: Any, p2: Any) -> None:
            self.items.append(("line", (p1, p2)))

        def add_lwpolyline(self, pts: Any, close: bool = False) -> None:
            self.items.append(("lwpolyline", (list(pts), close)))

        def add_circle(self, center: Any, radius: float) -> None:
            self.items.append(("circle", (center, radius)))

    msp = _FakeMsp()
    count = _populate_msp_from_svg_root(root, msp)
    assert count == 6
    kinds = [k for k, _ in msp.items]
    assert kinds == ["line", "lwpolyline", "circle", "lwpolyline", "lwpolyline", "lwpolyline"]

    subpaths = _parse_svg_path_subpaths("M 1 2 L 3 4 H 10 V 20 Z")
    assert len(subpaths) == 1
    pts, closed = subpaths[0]
    assert closed is True
    assert pts == [(1.0, -2.0), (3.0, -4.0), (10.0, -4.0), (10.0, -20.0)]


def test_pdf_read_raster_only_raises_expected_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf_file = tmp_path / "scan.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n%%EOF\n")

    class _FakePage:
        rect = types.SimpleNamespace(height=800.0)

        def get_drawings(self) -> list[Any]:
            return []

    class _FakePdfDoc:
        def __init__(self) -> None:
            self.closed = False

        def __iter__(self) -> Any:
            return iter([_FakePage()])

        def close(self) -> None:
            self.closed = True

    fake_doc = _FakePdfDoc()
    fake_fitz = types.ModuleType("fitz")
    fake_fitz.open = lambda _path: fake_doc  # type: ignore[attr-defined]

    fake_ezdxf = types.ModuleType("ezdxf")
    fake_ezdxf.new = lambda _ver="R2010": types.SimpleNamespace(  # type: ignore[attr-defined]
        modelspace=lambda: types.SimpleNamespace()
    )

    monkeypatch.setitem(sys.modules, "pymupdf", fake_fitz)
    monkeypatch.setitem(sys.modules, "ezdxf", fake_ezdxf)

    ctx = _StubContext(tmp_path / "work", source_stem="scan")
    with pytest.raises(EngiBridgeError) as exc_info:
        PdfReadConverter().convert(Artifact.file("pdf", pdf_file), ctx)

    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED
    assert exc_info.value.message == "未检测到可提取的矢量图形。"
    assert fake_doc.closed is True


def test_gmsh_volume_mesh_always_finalizes_on_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    step_file = tmp_path / "bad.step"
    step_file.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")
    events: list[str] = []

    fake_gmsh = types.ModuleType("gmsh")
    fake_gmsh.initialize = lambda: events.append("init")  # type: ignore[attr-defined]
    fake_gmsh.finalize = lambda: events.append("finalize")  # type: ignore[attr-defined]
    fake_gmsh.option = types.SimpleNamespace(setNumber=lambda *_a: None)  # type: ignore[attr-defined]

    def _boom_generate(_dim: int) -> None:
        raise RuntimeError("self-intersecting faces")

    fake_gmsh.model = types.SimpleNamespace(  # type: ignore[attr-defined]
        add=lambda _name: None,
        occ=types.SimpleNamespace(importShapes=lambda _p: None, synchronize=lambda: None),
        mesh=types.SimpleNamespace(generate=_boom_generate),
    )
    fake_meshio = types.ModuleType("meshio")

    monkeypatch.setitem(sys.modules, "gmsh", fake_gmsh)
    monkeypatch.setitem(sys.modules, "meshio", fake_meshio)

    ctx = _StubContext(tmp_path / "work", source_stem="bad")
    with pytest.raises(EngiBridgeError) as exc_info:
        GmshVolumeMeshConverter().convert(Artifact.file("step", step_file), ctx)

    assert exc_info.value.code == ErrorCode.CONVERSION_FAILED
    assert events == ["init", "finalize"]


# ------------------------------------------------------------------ 9. Optional library round-trips


def test_ezdxf_dxf_svg_roundtrip(tmp_path: Path) -> None:
    ezdxf = pytest.importorskip("ezdxf")

    src_dxf = tmp_path / "part2d.dxf"
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0, 0), (50, 0))
    msp.add_circle((25, 25), 10)
    doc.saveas(str(src_dxf))

    ctx = _StubContext(tmp_path / "work", source_stem="part2d")
    drawing_art = DxfReadConverter().convert(Artifact.file("dxf", src_dxf), ctx)
    svg_art = SvgWriteConverter().convert(drawing_art, ctx)
    assert svg_art.path is not None and svg_art.path.is_file()
    assert "<svg" in svg_art.path.read_text(encoding="utf-8").lower()

    reloaded_art = SvgReadConverter().convert(svg_art, ctx)
    ctx_out = _StubContext(tmp_path / "work_out", source_stem="part2d_rt")
    dxf_out = DxfWriteConverter().convert(reloaded_art, ctx_out)
    assert dxf_out.path is not None and dxf_out.path.is_file()
    rt_doc = ezdxf.readfile(str(dxf_out.path))
    assert len(list(rt_doc.modelspace())) >= 2

    # Corrupt DXF & SVG must raise CONVERSION_FAILED
    bad_dxf = tmp_path / "bad.dxf"
    bad_dxf.write_bytes(b"\x00\xffcorrupt-dxf")
    with pytest.raises(EngiBridgeError) as exc_dxf:
        DxfReadConverter().convert(Artifact.file("dxf", bad_dxf), ctx)
    assert exc_dxf.value.code == ErrorCode.CONVERSION_FAILED

    bad_svg = tmp_path / "bad.svg"
    bad_svg.write_text("<not-closed-xml", encoding="utf-8")
    with pytest.raises(EngiBridgeError) as exc_svg:
        SvgReadConverter().convert(Artifact.file("svg", bad_svg), ctx)
    assert exc_svg.value.code == ErrorCode.CONVERSION_FAILED


def test_ocp_step_iges_brep_roundtrip_and_tessellate(tmp_path: Path) -> None:
    pytest.importorskip("OCP")
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # type: ignore[import-untyped]

    box = BRepPrimAPI_MakeBox(10.0, 20.0, 30.0).Shape()
    shape_art = Artifact.memory("@shape", ShapeBundle(shape=box, units="mm"))

    ctx = _StubContext(tmp_path / "work", source_stem="box")
    step_art = StepWriteConverter().convert(shape_art, ctx)
    assert step_art.path is not None and step_art.path.stat().st_size > 0
    step_back = StepReadConverter().convert(step_art, ctx)
    assert not extract_shape(step_back.payload).IsNull()

    iges_art = IgesWriteConverter().convert(shape_art, ctx)
    assert iges_art.path is not None and iges_art.path.stat().st_size > 0
    iges_back = IgesReadConverter().convert(iges_art, ctx)
    assert not extract_shape(iges_back.payload).IsNull()

    brep_art = BrepWriteConverter().convert(shape_art, ctx)
    assert brep_art.path is not None and brep_art.path.stat().st_size > 0
    brep_back = BrepReadConverter().convert(brep_art, ctx)
    assert not extract_shape(brep_back.payload).IsNull()

    # Corrupt STEP must raise CONVERSION_FAILED
    bad_step = tmp_path / "corrupt.step"
    bad_step.write_text("NOT A STEP FILE", encoding="utf-8")
    with pytest.raises(EngiBridgeError) as exc_step:
        StepReadConverter().convert(Artifact.file("step", bad_step), ctx)
    assert exc_step.value.code == ErrorCode.CONVERSION_FAILED

    pytest.importorskip("trimesh")
    mesh_art = ShapeTessellateConverter().convert(step_back, ctx)
    assert len(mesh_art.payload.vertices) > 0
    assert len(mesh_art.payload.faces) > 0
    assert mesh_art.payload.extents == pytest.approx([10, 20, 30])
    assert mesh_art.payload.is_watertight
    assert mesh_art.payload.volume == pytest.approx(6000)
