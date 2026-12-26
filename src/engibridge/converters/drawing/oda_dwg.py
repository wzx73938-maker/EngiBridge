"""ODA File Converter CLI bridge for DWG <-> DXF conversion."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import ClassVar

from engibridge.converters.base import Artifact, BaseConverter, ConversionContext, Fidelity
from engibridge.converters.registry import register
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.engines.apps import OdaProbe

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


class _OdaBridgeBase(BaseConverter):
    requires: ClassVar[tuple[str, ...]] = ("cli:oda",)
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    loss_note: ClassVar[str] = ""
    timeout_s: ClassVar[float] = 300.0

    _oda_output_type: ClassVar[str]
    _target_suffix: ClassVar[str]

    def __init__(
        self,
        *,
        executable: str | None = None,
        runner: SubprocessRunner | None = None,
        oda_version: str = "ACAD2018",
    ) -> None:
        self._executable = executable
        self._runner: SubprocessRunner = runner or _default_subprocess_runner
        self._oda_version = oda_version

    def _resolve_executable(self) -> str:
        if self._executable:
            return self._executable
        status = OdaProbe().probe()
        if not status.available or not status.location:
            raise EngiBridgeError(
                ErrorCode.ENGINE_MISSING,
                "未检测到 ODAFileConverter.exe，无法执行 DWG/DXF 转换。",
                hint="请安装免费的 ODA File Converter 或在 CAD 中直接另存为 DXF。",
            )
        return status.location

    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        if src.path is None or not src.path.is_file():
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源工程图纸文件不存在。")
        ctx.check_cancelled()

        exe = self._resolve_executable()
        in_dir = ctx.work_dir / "oda_in"
        out_dir = ctx.work_dir / "oda_out"
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        staged_input = in_dir / src.path.name
        shutil.copy2(src.path, staged_input)

        cmd = [
            exe,
            str(in_dir),
            str(out_dir),
            self._oda_version,
            self._oda_output_type,
            "0",
            "1",
            staged_input.name,
        ]

        ctx.report(0.2, f"调用 ODA File Converter 转换为 {self._oda_output_type}")
        try:
            proc = self._runner(cmd, self.timeout_s)
        except subprocess.TimeoutExpired as exc:
            raise EngiBridgeError(
                ErrorCode.TIMEOUT,
                f"ODA File Converter 转换超时（>{int(self.timeout_s)} 秒）。",
                details=str(exc),
            ) from exc
        except OSError as exc:
            raise EngiBridgeError(
                ErrorCode.ENGINE_FAILED,
                "无法启动 ODAFileConverter.exe。",
                hint="请检查 ODA File Converter 安装路径是否有效。",
                details=str(exc),
            ) from exc

        ctx.check_cancelled()
        if proc.returncode != 0:
            raise EngiBridgeError(
                ErrorCode.ENGINE_FAILED,
                f"ODA File Converter 执行失败（退出码 {proc.returncode}）。",
                details=(proc.stderr or proc.stdout or "").strip(),
            )

        candidates = sorted(
            p
            for p in out_dir.iterdir()
            if p.is_file() and p.suffix.lower() == self._target_suffix.lower()
        )
        if not candidates:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"ODA File Converter 未生成目标 {self._oda_output_type} 文件。",
                hint="请确认源文件未损坏且版本受 ODA 支持。",
            )

        out_path: Path = ctx.output_path(self._target_suffix)
        shutil.copy2(candidates[0], out_path)
        if out_path.stat().st_size == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"ODA File Converter 输出的 {self._oda_output_type} 文件为空。",
            )

        ctx.report(1.0, f"ODA {self._oda_output_type} 转换完成")
        return Artifact.file(self.target, out_path)


@register
class OdaDwgToDxfConverter(_OdaBridgeBase):
    id: ClassVar[str] = "drawing.oda_dwg_to_dxf"
    source: ClassVar[str] = "dwg"
    target: ClassVar[str] = "dxf"
    _oda_output_type: ClassVar[str] = "DXF"
    _target_suffix: ClassVar[str] = ".dxf"


@register
class OdaDxfToDwgConverter(_OdaBridgeBase):
    id: ClassVar[str] = "drawing.oda_dxf_to_dwg"
    source: ClassVar[str] = "dxf"
    target: ClassVar[str] = "dwg"
    _oda_output_type: ClassVar[str] = "DWG"
    _target_suffix: ClassVar[str] = ".dwg"
