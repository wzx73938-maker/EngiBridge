"""Desktop output resolution (OneDrive-aware on Windows), unique naming, atomic delivery, reveal."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID

from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG, UGRID_BINARY_TAGS, FormatSpec
from engibridge.settings import Settings

_DELIVERY_LOCK = threading.Lock()
_FOLDERID_DESKTOP = UUID("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}")
ConflictPolicy = Literal["rename", "overwrite", "skip"]


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    outputs: tuple[Path, ...]
    primary: Path
    skipped: bool = False


def _windows_desktop_dir() -> Path | None:
    if sys.platform != "win32":
        return None
    try:

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_ulong),
                ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        guid = GUID()
        guid.Data1, guid.Data2, guid.Data3 = _FOLDERID_DESKTOP.fields[:3]
        raw_bytes = _FOLDERID_DESKTOP.bytes[8:]
        for idx, b in enumerate(raw_bytes):
            guid.Data4[idx] = b

        ptr = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(guid),
            0,
            None,
            ctypes.byref(ptr),
        )
        if hr == 0 and ptr.value:
            resolved = Path(ptr.value)
            ctypes.windll.ole32.CoTaskMemFree(ptr)
            if resolved.is_dir():
                return resolved
    except Exception:  # noqa: BLE001 - fallback to ~/Desktop
        return None
    return None


def resolve_output_dir(settings: Settings) -> Path:
    env_dir = os.environ.get("ENGIBRIDGE_OUTPUT_DIR")
    configured = Path(env_dir) if env_dir else settings.output_dir
    if configured is not None:
        try:
            configured.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise EngiBridgeError(
                ErrorCode.OUTPUT_WRITE_FAILED,
                f"无法打开输出目录：{configured}",
                hint="请在设置中选择可写的文件夹。",
                details=str(exc),
            ) from exc
        return configured
    win_desktop = _windows_desktop_dir()
    if win_desktop is not None:
        return win_desktop
    desktop = Path.home() / "Desktop"
    if desktop.is_dir():
        return desktop
    return Path.home()


def unique_path(directory: Path, filename: str) -> Path:
    """Resolve collision by appending ' (1)', ' (2)', ... before suffix."""
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    if filename.lower().endswith(".lb8.ugrid"):
        stem, suffix = Path(stem).stem, ".lb8.ugrid"
    counter = 1
    while True:
        alt = directory / f"{stem} ({counter}){suffix}"
        if not alt.exists():
            return alt
        counter += 1


def unique_dir(parent: Path, dirname: str) -> Path:
    candidate = parent / dirname
    if not candidate.exists():
        return candidate
    counter = 1
    while True:
        alt = parent / f"{dirname} ({counter})"
        if not alt.exists():
            return alt
        counter += 1


def build_output_name(source_stem: str, target: FormatSpec, source_format: str) -> str:
    ext = target.extensions[0] if target.extensions else f".{target.id}"
    if source_format == "ugrid_binary" and Path(source_stem).suffix.lower() in UGRID_BINARY_TAGS:
        source_stem = Path(source_stem).stem
    if target.id == "ugrid_binary":
        return f"{source_stem}.lb8.ugrid"
    if source_format == "mat" and target.id == "mat73":
        return f"{source_stem}_v73{ext}"
    if source_format == "mat73" and target.id == "mat":
        return f"{source_stem}_v5{ext}"
    if CATALOG.contains(source_format) and ext in CATALOG.get(source_format).extensions:
        return f"{source_stem}_{target.id}{ext}"
    return f"{source_stem}{ext}"


def deliver(
    files: Sequence[Path],
    primary: Path,
    *,
    source_stem: str,
    target: FormatSpec,
    source_format: str,
    out_dir: Path,
    conflict_policy: ConflictPolicy = "rename",
) -> DeliveryResult:
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        unique_files = [Path(f) for f in dict.fromkeys(files)]
        # Stage on the destination volume before touching any previous output.
        with tempfile.TemporaryDirectory(dir=out_dir, prefix=".engibridge-") as tmp:
            stage = Path(tmp) / "output"
            if target.multi_file or len(unique_files) > 1:
                stage.mkdir()
                for src_file in unique_files:
                    shutil.move(src_file, stage / src_file.name)
                with _DELIVERY_LOCK:
                    name = f"{source_stem}_{target.id}"
                    folder = out_dir / name
                    if conflict_policy == "skip" and folder.exists():
                        existing = tuple(folder / f.name for f in unique_files)
                        if not all(p.is_file() for p in existing):
                            raise OSError("同名目录缺少主文件或附属文件。")
                        return DeliveryResult(existing, folder / primary.name, skipped=True)
                    if conflict_policy == "overwrite" and folder.is_dir():
                        if folder.is_symlink() or folder.is_junction():
                            raise OSError("无法覆盖链接目录。")
                        for f in unique_files:
                            (stage / f.name).replace(folder / f.name)
                    else:
                        folder = unique_dir(out_dir, name)
                        stage.rename(folder)
                    outputs = tuple(folder / f.name for f in unique_files)
                    return DeliveryResult(outputs, folder / primary.name)

            shutil.move(primary, stage)
            filename = build_output_name(source_stem, target, source_format)
            with _DELIVERY_LOCK:
                dest = out_dir / filename
                if conflict_policy == "skip" and dest.exists():
                    return DeliveryResult(outputs=(dest,), primary=dest, skipped=True)
                if conflict_policy == "rename":
                    dest = unique_path(out_dir, filename)
                stage.replace(dest)
                return DeliveryResult(outputs=(dest,), primary=dest)
    except OSError as exc:
        raise EngiBridgeError(
            ErrorCode.OUTPUT_WRITE_FAILED,
            f"无法将转换结果写入输出目录：{out_dir}",
            hint="请检查磁盘剩余空间及目录写入权限。",
            details=str(exc),
        ) from exc


def reveal_in_file_manager(path: Path) -> None:
    resolved = path.resolve()
    if not resolved.exists():
        raise EngiBridgeError(
            ErrorCode.FILE_NOT_FOUND,
            f"目标文件已不存在：{resolved.name}",
            hint="文件可能已被移动或删除。",
        )
    if sys.platform == "win32":
        subprocess.Popen(["explorer", f"/select,{resolved}"])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(resolved)])
    else:
        subprocess.Popen(["xdg-open", str(resolved.parent)])
