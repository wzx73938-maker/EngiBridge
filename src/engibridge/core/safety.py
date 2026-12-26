"""Boundary safety checks, path validation, and stale temp job cleanup."""

from __future__ import annotations

import logging
import shutil
import tempfile
import time
from pathlib import Path

from engibridge.core.errors import EngiBridgeError, ErrorCode

logger = logging.getLogger(__name__)

_RESERVED_WIN_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def _strip_win_long_prefix(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("\\\\?\\UNC\\"):
        return "\\\\" + cleaned[8:]
    if cleaned.startswith("\\\\?\\"):
        return cleaned[4:]
    return cleaned


def _has_reserved_device_name(path: Path) -> bool:
    for part in path.parts:
        stem = part.split(".", 1)[0].upper()
        if stem in _RESERVED_WIN_NAMES:
            return True
    return False


def validate_source_file(raw_path: str, *, max_bytes: int) -> Path:
    """Validate an incoming user file path safely across Unicode, spaces, and long paths."""
    cleaned = _strip_win_long_prefix(raw_path)
    if not cleaned:
        raise EngiBridgeError(ErrorCode.INVALID_REQUEST, "文件路径不能为空。")

    p = Path(cleaned)
    if _has_reserved_device_name(p):
        raise EngiBridgeError(
            ErrorCode.INVALID_REQUEST,
            "检测到系统保留设备路径，已拒绝访问。",
            hint="请选择常规本地工程文件。",
        )
    if not p.is_absolute():
        raise EngiBridgeError(
            ErrorCode.INVALID_REQUEST,
            "仅接受绝对文件路径。",
            hint="请通过拖放或文件对话框选择本地工程文件。",
        )
    try:
        exists = p.exists()
    except OSError as exc:
        raise EngiBridgeError(
            ErrorCode.INVALID_REQUEST,
            "文件路径格式非法或无法访问。",
            hint="请检查路径中是否包含系统不允许的字符。",
            details=str(exc),
        ) from exc

    if not exists:
        raise EngiBridgeError(
            ErrorCode.FILE_NOT_FOUND,
            f"文件不存在：{p.name}",
            hint="请确认文件未被移动或删除。",
        )
    if not p.is_file():
        raise EngiBridgeError(
            ErrorCode.INVALID_REQUEST,
            "目标路径是文件夹而非文件。",
            hint="请拖入单个工程文件。",
        )
    size = p.stat().st_size
    if size == 0:
        raise EngiBridgeError(
            ErrorCode.DETECTION_FAILED,
            f"文件「{p.name}」为空文件（0 B），无法识别或转换。",
            hint="请确认源文件已在原软件中完整保存后再试。",
        )
    if size > max_bytes:
        raise EngiBridgeError(
            ErrorCode.FILE_TOO_LARGE,
            f"文件体积超过限制（最大 {max_bytes // (1024 * 1024)} MB）。",
            hint="请先拆分或压缩源文件后重试。",
        )
    return p


def validate_output_directory(raw_path: str) -> Path:
    """Validate and ensure a user-selected custom output directory is writable."""
    cleaned = _strip_win_long_prefix(raw_path)
    if not cleaned:
        raise EngiBridgeError(ErrorCode.INVALID_REQUEST, "输出目录路径不能为空。")
    p = Path(cleaned)
    if _has_reserved_device_name(p) or not p.is_absolute():
        raise EngiBridgeError(
            ErrorCode.INVALID_REQUEST,
            "输出目录必须是合法的本地绝对路径。",
            hint="请选择本机硬盘上的有效文件夹。",
        )
    if p.exists() and not p.is_dir():
        raise EngiBridgeError(
            ErrorCode.INVALID_REQUEST,
            "所选输出路径是文件而非文件夹。",
            hint="请选择一个文件夹作为输出位置。",
        )
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".engibridge_write_probe.tmp"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        raise EngiBridgeError(
            ErrorCode.OUTPUT_WRITE_FAILED,
            f"输出目录不可写：{p}",
            hint="请选择具有写入权限的文件夹，或恢复默认桌面。",
            details=str(exc),
        ) from exc
    return p


def cleanup_stale_temp_jobs(
    *,
    base_dir: Path | None = None,
    max_age_hours: float = 24.0,
) -> int:
    """Remove leftover %TEMP%/EngiBridge/jobs/* directories older than max_age_hours."""
    jobs_root = base_dir or (Path(tempfile.gettempdir()) / "EngiBridge" / "jobs")
    if not jobs_root.is_dir():
        return 0
    cutoff = time.time() - max_age_hours * 3600.0
    removed = 0
    for child in list(jobs_root.iterdir()):
        try:
            if child.stat().st_mtime < cutoff:
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
                removed += 1
        except OSError:
            logger.debug("Skipping stale temp cleanup for %s", child)
    return removed
