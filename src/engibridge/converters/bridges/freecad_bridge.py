"""FreeCAD Headless CLI bridge converters (FCStd -> STEP, STEP -> IGES)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.engines.apps import FreeCadProbe

SubprocessRunner = Callable[[Sequence[str], float], subprocess.CompletedProcess[str]]


def _default_subprocess_runner(
    cmd: Sequence[str],
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd),
        shell=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


class _FreeCadBridgeBase(BaseConverter):
    requires: ClassVar[tuple[str, ...]] = ("app:freecad",)
    timeout_s: ClassVar[float] = 600.0

    _target_suffix: ClassVar[str]
    _mode: ClassVar[str]  # "fcstd_to_step" | "step_to_iges"

    def __init__(
        self,
        *,
        executable: str | None = None,
        runner: SubprocessRunner | None = None,
    ) -> None:
        self._executable = executable
        self._runner: SubprocessRunner = runner or _default_subprocess_runner

    def _resolve_executable(self) -> str:
        if self._executable:
            return self._executable
        status = FreeCadProbe().probe()
        if not status.available or not status.location:
            raise EngiBridgeError(
                ErrorCode.ENGINE_MISSING,
                "未检测到 FreeCADCmd 命令行引擎。",
                hint="请安装免费的 FreeCAD 或将 FreeCADCmd 加入系统 PATH。",
            )
        return status.location

    def _build_script(self, src_path: Path, out_path: Path) -> str:
        src_lit = json.dumps(str(src_path.resolve()))
        out_lit = json.dumps(str(out_path.resolve()))
        if self._mode == "fcstd_to_step":
            return (
                "import FreeCAD\n"
                "import Part\n\n"
                f"doc = FreeCAD.openDocument({src_lit})\n"
                'objs = [o for o in doc.Objects if hasattr(o, "Shape") and not o.Shape.isNull()]\n'
                "if not objs:\n"
                '    raise RuntimeError("No valid shapes found in FCStd document")\n'
                f"Part.export(objs, {out_lit})\n"
                "FreeCAD.closeDocument(doc.Name)\n"
            )
        if self._mode == "cad_to_stl":
            return (
                "import FreeCAD\n"
                "import Mesh\n"
                "import Part\n\n"
                'doc = FreeCAD.newDocument("engibridge")\n'
                f"Part.insert({src_lit}, doc.Name)\n"
                'objs = [o for o in doc.Objects if hasattr(o, "Shape") and not o.Shape.isNull()]\n'
                "if not objs:\n"
                '    raise RuntimeError("No valid shapes imported from source file")\n'
                f"Mesh.export(objs, {out_lit})\n"
                "FreeCAD.closeDocument(doc.Name)\n"
            )
        return (
            "import FreeCAD\n"
            "import Part\n\n"
            'doc = FreeCAD.newDocument("engibridge")\n'
            f"Part.insert({src_lit}, doc.Name)\n"
            'objs = [o for o in doc.Objects if hasattr(o, "Shape") and not o.Shape.isNull()]\n'
            "if not objs:\n"
            '    raise RuntimeError("No valid shapes imported from source file")\n'
            f"Part.export(objs, {out_lit})\n"
            "FreeCAD.closeDocument(doc.Name)\n"
        )

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源模型文件不存在。")
        ctx.check_cancelled()

        exe = self._resolve_executable()
        out_path = ctx.output_path(self._target_suffix)
        script_path = ctx.work_dir / f"freecad_{self._mode}.py"
        script_path.write_text(self._build_script(src.path, out_path), encoding="utf-8")

        cmd = [exe, str(script_path)]
        ctx.report(0.2, f"调用 FreeCAD Headless 导出 {self.target.upper()}")
        try:
            proc = self._runner(cmd, self.timeout_s)
        except subprocess.TimeoutExpired as exc:
            raise EngiBridgeError(
                ErrorCode.TIMEOUT,
                f"FreeCAD Headless 转换超时（>{int(self.timeout_s)} 秒）。",
                details=str(exc),
            ) from exc
        except OSError as exc:
            raise EngiBridgeError(
                ErrorCode.ENGINE_FAILED,
                "无法启动 FreeCADCmd 可执行文件。",
                hint="请检查 FreeCAD 安装路径是否有效。",
                details=str(exc),
            ) from exc

        ctx.check_cancelled()
        if proc.returncode != 0:
            raise EngiBridgeError(
                ErrorCode.ENGINE_FAILED,
                f"FreeCAD Headless 执行失败（退出码 {proc.returncode}）。",
                details=(proc.stderr or proc.stdout or "").strip(),
            )

        if not out_path.is_file() or out_path.stat().st_size == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"FreeCAD Headless 未生成有效的 {self.target.upper()} 输出文件。",
                hint="请确认源文件包含有效的三维实体或曲面。",
            )

        ctx.report(1.0, "FreeCAD Headless 导出完成")
        return Artifact.file(self.target, out_path)


@register
class FreeCadFcstdToStepConverter(_FreeCadBridgeBase):
    id: ClassVar[str] = "bridges.freecad_fcstd_to_step"
    source: ClassVar[str] = "fcstd"
    target: ClassVar[str] = "step"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    _target_suffix: ClassVar[str] = ".step"
    _mode: ClassVar[str] = "fcstd_to_step"


@register
class FreeCadStepToIgesConverter(_FreeCadBridgeBase):
    id: ClassVar[str] = "bridges.freecad_step_to_iges"
    source: ClassVar[str] = "step"
    target: ClassVar[str] = "iges"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    cost_bias: ClassVar[float] = 2.0
    loss_note: ClassVar[str] = "经 FreeCAD Headless 导出 IGES，部分元数据不保留"
    _target_suffix: ClassVar[str] = ".iges"
    _mode: ClassVar[str] = "step_to_iges"


@register
class FreeCadIgesToStepConverter(_FreeCadBridgeBase):
    id: ClassVar[str] = "bridges.freecad_iges_to_step"
    source: ClassVar[str] = "iges"
    target: ClassVar[str] = "step"
    fidelity: ClassVar[Fidelity] = Fidelity.METADATA_LOSS
    cost_bias: ClassVar[float] = 2.0
    loss_note: ClassVar[str] = "经 FreeCAD Headless 将 IGES 导出为 STEP，部分元数据不保留"
    _target_suffix: ClassVar[str] = ".step"
    _mode: ClassVar[str] = "cad_to_cad"


@register
class FreeCadStepToBrepConverter(_FreeCadBridgeBase):
    id: ClassVar[str] = "bridges.freecad_step_to_brep"
    source: ClassVar[str] = "step"
    target: ClassVar[str] = "brep"
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    cost_bias: ClassVar[float] = 2.0
    loss_note: ClassVar[str] = ""
    _target_suffix: ClassVar[str] = ".brep"
    _mode: ClassVar[str] = "cad_to_cad"


@register
class FreeCadStepToStlConverter(_FreeCadBridgeBase):
    id: ClassVar[str] = "bridges.freecad_step_to_stl"
    source: ClassVar[str] = "step"
    target: ClassVar[str] = "stl"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    cost_bias: ClassVar[float] = 6.0
    loss_note: ClassVar[str] = "经 FreeCAD Headless 将 STEP 三角化导出为 STL 网格"
    _target_suffix: ClassVar[str] = ".stl"
    _mode: ClassVar[str] = "cad_to_stl"


@register
class FreeCadIgesToStlConverter(_FreeCadBridgeBase):
    id: ClassVar[str] = "bridges.freecad_iges_to_stl"
    source: ClassVar[str] = "iges"
    target: ClassVar[str] = "stl"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    cost_bias: ClassVar[float] = 6.0
    loss_note: ClassVar[str] = "经 FreeCAD Headless 将 IGES 三角化导出为 STL 网格"
    _target_suffix: ClassVar[str] = ".stl"
    _mode: ClassVar[str] = "cad_to_stl"


@register
class FreeCadBrepToStlConverter(_FreeCadBridgeBase):
    id: ClassVar[str] = "bridges.freecad_brep_to_stl"
    source: ClassVar[str] = "brep"
    target: ClassVar[str] = "stl"
    fidelity: ClassVar[Fidelity] = Fidelity.APPROXIMATE
    cost_bias: ClassVar[float] = 6.0
    loss_note: ClassVar[str] = "经 FreeCAD Headless 将 BREP 三角化导出为 STL 网格"
    _target_suffix: ClassVar[str] = ".stl"
    _mode: ClassVar[str] = "cad_to_stl"
