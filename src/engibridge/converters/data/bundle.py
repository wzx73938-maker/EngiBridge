"""Shared ``@table`` hub payload and pure-stdlib helper utilities."""

from __future__ import annotations

import importlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from engibridge.converters.base import Artifact
from engibridge.core.errors import EngiBridgeError, ErrorCode

_MATLAB_INVALID_RE = re.compile(r"[^A-Za-z0-9_]")
_EXCEL_INVALID_RE = re.compile(r"[\\/?*\[\]:]")
_FILENAME_INVALID_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_MATLAB_MAX_LEN = 63
_EXCEL_MAX_LEN = 31


@dataclass(slots=True)
class DataBundle:
    """In-memory scientific/tabular data payload exchanged via the ``@table`` hub."""

    tables: dict[str, Any]
    headers: dict[str, list[str]] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)


def lazy_import(module_name: str, engine_id: str) -> Any:
    """Lazily import an optional third-party library inside ``convert()``."""
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        raise EngiBridgeError(
            ErrorCode.ENGINE_MISSING,
            f"缺少可选依赖库 {module_name}（引擎 {engine_id}）。",
            hint="请运行 uv sync --extra data 安装数据转换依赖。",
            details=str(exc),
        ) from exc


def require_source_file(src: Artifact) -> Path:
    """Validate that ``src`` carries an existing non-empty file path."""
    if src.path is None or not src.path.is_file():
        raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, "源文件不存在。")
    try:
        size = src.path.stat().st_size
    except OSError as exc:
        raise EngiBridgeError(
            ErrorCode.FILE_NOT_FOUND,
            "无法访问源文件。",
            details=str(exc),
        ) from exc
    if size == 0:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "源文件为空，无法解析。",
            hint="请确认源文件包含有效数据。",
        )
    return src.path


def require_bundle(src: Artifact) -> DataBundle:
    """Extract and validate a non-empty :class:`DataBundle` from ``src``."""
    if src.payload is None:
        raise EngiBridgeError(ErrorCode.INTERNAL, "缺少中间数据对象。")
    if not isinstance(src.payload, DataBundle):
        raise EngiBridgeError(
            ErrorCode.INTERNAL,
            "中间数据对象类型无效，期望 DataBundle。",
            details=type(src.payload).__name__,
        )
    if not src.payload.tables:
        raise EngiBridgeError(
            ErrorCode.CONVERSION_FAILED,
            "中间数据不包含任何可导出的表格或数组。",
        )
    return src.payload


def primary_table_entry(bundle: DataBundle) -> tuple[str, Any, list[str] | None]:
    """Return ``(name, array, headers)`` for the primary (first) table in ``bundle``."""
    name, array = next(iter(bundle.tables.items()))
    return name, array, bundle.headers.get(name)


def to_2d_array(value: Any) -> Any:
    """Coerce an array-like object into a 2D NumPy ndarray."""
    import numpy as np

    arr = np.asarray(value)
    if arr.ndim == 0:
        return arr.reshape((1, 1))
    if arr.ndim == 1:
        return arr.reshape((-1, 1))
    if arr.ndim == 2:
        return arr
    return arr.reshape((arr.shape[0], -1))


def to_safe_numpy_array(value: Any) -> Any:
    """Convert to a NumPy array without ``dtype=object`` so pickle-free IO always works."""
    import numpy as np

    arr = np.asarray(value)
    if arr.dtype.names is not None:
        return np.asarray(arr.astype(str))
    if arr.dtype == object:
        decoded = decode_bytes_array(arr)
        if decoded.dtype != object:
            return decoded
        return np.asarray(arr.astype(str))
    return arr


def _unwrap_scalar_item(item: Any) -> Any:
    """Unwrap 0D or 1-element NumPy arrays nested inside MATLAB cell arrays."""
    import numpy as np

    cur = item
    while isinstance(cur, np.ndarray) and cur.size == 1 and cur.dtype.names is None:
        cur = cur.flat[0]
    if isinstance(cur, (bytes, bytearray)):
        return cur.decode("utf-8", errors="replace")
    if isinstance(cur, np.ndarray) and cur.size == 0:
        return ""
    if hasattr(cur, "item") and not isinstance(cur, (bytes, bytearray, str)):
        try:
            return cur.item()
        except Exception:  # noqa: BLE001
            return cur
    return cur


def decode_bytes_array(value: Any) -> Any:
    """Convert byte-string and single-string object arrays (from HDF5/MAT) into clean Unicode."""
    import numpy as np

    arr = np.asarray(value)
    if arr.dtype.kind == "S":
        return np.char.decode(arr, "utf-8", errors="replace")
    if arr.dtype == object:
        unwrapped = [_unwrap_scalar_item(item) for item in arr.flat]
        if unwrapped and all(isinstance(item, str) for item in unwrapped):
            return np.array(unwrapped, dtype=str).reshape(arr.shape)
        if unwrapped and all(
            isinstance(item, (int, float, np.integer, np.floating)) and not isinstance(item, bool)
            for item in unwrapped
        ):
            if all(isinstance(item, (int, np.integer)) for item in unwrapped):
                return np.array(unwrapped, dtype=np.int64).reshape(arr.shape)
            return np.array(unwrapped, dtype=np.float64).reshape(arr.shape)
        if unwrapped and all(
            isinstance(item, (int, float, complex, np.number)) and not isinstance(item, bool)
            for item in unwrapped
        ):
            return np.array(unwrapped, dtype=np.complex128).reshape(arr.shape)
    return arr


def try_parse_float(raw: str) -> tuple[bool, float]:
    """Attempt to parse a trimmed string token as a finite/NaN float."""
    token = raw.strip()
    if token == "":
        return True, math.nan
    try:
        return True, float(token)
    except ValueError:
        return False, 0.0


def sanitize_matlab_identifier(name: str, used: set[str]) -> str:
    """Convert an arbitrary table key into a unique, valid MATLAB variable name."""
    cleaned = _MATLAB_INVALID_RE.sub("_", name.strip())
    if not cleaned:
        cleaned = "var"
    if not cleaned[0].isascii() or not cleaned[0].isalpha():
        cleaned = f"v_{cleaned.lstrip('_')}"
    base = cleaned[:_MATLAB_MAX_LEN]
    candidate = base
    suffix = 1
    while candidate in used:
        tag = f"_{suffix}"
        candidate = f"{base[: _MATLAB_MAX_LEN - len(tag)]}{tag}"
        suffix += 1
    used.add(candidate)
    return candidate


def sanitize_sheet_name(name: str, used_lower: set[str]) -> str:
    """Convert a table name into a unique, valid Excel worksheet title (<=31 chars)."""
    cleaned = _EXCEL_INVALID_RE.sub("_", name).strip().strip("'")
    if not cleaned:
        cleaned = "Sheet"
    base = cleaned[:_EXCEL_MAX_LEN]
    candidate = base
    suffix = 1
    while candidate.lower() in used_lower:
        tag = f"_{suffix}"
        candidate = f"{base[: _EXCEL_MAX_LEN - len(tag)]}{tag}"
        suffix += 1
    used_lower.add(candidate.lower())
    return candidate


def sanitize_filename_component(
    name: str,
    used_lower: set[str],
    *,
    max_len: int = 80,
) -> str:
    """Sanitize a table/sheet name into a safe Windows filename stem preserving Chinese text."""
    cleaned = _FILENAME_INVALID_RE.sub("_", name.strip()).strip(" .")
    if not cleaned:
        cleaned = "table"
    if cleaned.upper() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"table_{cleaned}"
    base = cleaned[:max_len].rstrip(" .") or "table"
    candidate = base
    suffix = 1
    while candidate.lower() in used_lower:
        tag = f"_{suffix}"
        candidate = f"{base[: max(1, max_len - len(tag))]}{tag}"
        suffix += 1
    used_lower.add(candidate.lower())
    return candidate


def scalar_to_python(value: Any) -> Any:
    """Convert a NumPy scalar or Python value into a plain JSON/Excel-friendly scalar."""
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, complex):
        return str(value)
    return value


def sanitize_json_value(value: Any) -> Any:
    """Recursively convert values (including NumPy arrays/scalars) into RFC 8259 JSON objects."""
    if hasattr(value, "tolist"):
        return sanitize_json_value(value.tolist())
    if isinstance(value, dict):
        return {str(k): sanitize_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_json_value(v) for v in value]
    val = scalar_to_python(value)
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return None
    if isinstance(val, (str, int, float, bool)) or val is None:
        return val
    return str(val)
