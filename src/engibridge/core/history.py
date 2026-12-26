"""Thread-safe, atomic conversion history persistence (history.json)."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from engibridge.core.formats import CATALOG
from engibridge.core.jobs import Job, JobState
from engibridge.settings import Settings

logger = logging.getLogger(__name__)

HistoryState = Literal["succeeded", "failed", "cancelled"]
_VALID_HISTORY_STATES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})


def _json_safe_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): _json_safe_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe_value(v) for v in value]
    return str(value)


def _json_safe_options(options: Mapping[str, Any]) -> dict[str, Any]:
    return {str(k): _json_safe_value(v) for k, v in options.items()}


def _safe_file_size(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        return int(path.stat().st_size) if path.is_file() else 0
    except OSError:
        return 0


def _path_exists(raw: str | None) -> bool:
    if not raw:
        return False
    try:
        return Path(raw).exists()
    except OSError:
        return False


@dataclass(frozen=True, slots=True)
class HistoryRecord:
    id: str
    created_at: float
    finished_at: float
    duration_ms: int
    state: HistoryState
    source_path: str
    source_name: str
    source_format: str
    source_category: str
    source_size_bytes: int
    target_format: str
    display_path: tuple[str, ...]
    primary_output: str | None
    outputs: tuple[str, ...]
    output_size_bytes: int
    error_message: str = ""
    options: dict[str, Any] = field(default_factory=dict)

    def output_exists(self) -> bool:
        return _path_exists(self.primary_output)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "duration_ms": self.duration_ms,
            "state": self.state,
            "source_path": self.source_path,
            "source_name": self.source_name,
            "source_format": self.source_format,
            "source_category": self.source_category,
            "source_size_bytes": self.source_size_bytes,
            "target_format": self.target_format,
            "display_path": list(self.display_path),
            "primary_output": self.primary_output,
            "outputs": list(self.outputs),
            "output_size_bytes": self.output_size_bytes,
            "error_message": self.error_message,
            "options": _json_safe_options(self.options),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> HistoryRecord | None:
        rec_id = str(data.get("id", "")).strip()
        raw_state = str(data.get("state", "")).strip().lower()
        if not rec_id or raw_state not in _VALID_HISTORY_STATES:
            return None
        state: HistoryState = (
            "succeeded"
            if raw_state == "succeeded"
            else "failed"
            if raw_state == "failed"
            else "cancelled"
        )
        try:
            created_at = float(data.get("created_at", 0.0))
            finished_at = float(data.get("finished_at", created_at))
            duration_ms = max(0, int(data.get("duration_ms", 0)))
            source_size = max(0, int(data.get("source_size_bytes", 0)))
            output_size = max(0, int(data.get("output_size_bytes", 0)))
        except (TypeError, ValueError):
            return None

        raw_dp = data.get("display_path", [])
        display_path = tuple(str(x) for x in raw_dp) if isinstance(raw_dp, list) else ()
        raw_outs = data.get("outputs", [])
        outputs = tuple(str(x) for x in raw_outs) if isinstance(raw_outs, list) else ()
        raw_primary = data.get("primary_output")
        primary_output = str(raw_primary) if isinstance(raw_primary, str) and raw_primary else None
        raw_opts = data.get("options", {})
        options = dict(raw_opts) if isinstance(raw_opts, dict) else {}

        source_path = str(data.get("source_path", ""))
        source_name = str(data.get("source_name") or Path(source_path).name)
        return cls(
            id=rec_id,
            created_at=created_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
            state=state,
            source_path=source_path,
            source_name=source_name,
            source_format=str(data.get("source_format", "")),
            source_category=str(data.get("source_category", "data")),
            source_size_bytes=source_size,
            target_format=str(data.get("target_format", "")),
            display_path=display_path,
            primary_output=primary_output,
            outputs=outputs,
            output_size_bytes=output_size,
            error_message=str(data.get("error_message", "")),
            options=options,
        )

    @classmethod
    def from_job(cls, job: Job) -> HistoryRecord | None:
        if job.state == JobState.SUCCEEDED:
            state: HistoryState = "succeeded"
        elif job.state == JobState.FAILED:
            state = "failed"
        elif job.state == JobState.CANCELLED:
            state = "cancelled"
        else:
            return None

        finished_at = job.finished_at if job.finished_at is not None else time.time()
        duration_ms = max(0, int(round((finished_at - job.created_at) * 1000.0)))
        src_fmt = job.route.source
        src_cat = str(CATALOG.get(src_fmt).category) if CATALOG.contains(src_fmt) else "data"
        source_size = _safe_file_size(job.source_path)

        output_paths = tuple(str(p) for p in job.outputs)
        primary_out = str(job.primary_output) if job.primary_output is not None else None
        if job.outputs:
            output_size = sum(_safe_file_size(p) for p in job.outputs)
        else:
            output_size = _safe_file_size(job.primary_output)

        error_message = ""
        if job.error is not None:
            error_message = job.error.message
        elif state == "failed":
            error_message = job.message

        return cls(
            id=job.id,
            created_at=job.created_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
            state=state,
            source_path=str(job.source_path),
            source_name=job.source_path.name,
            source_format=src_fmt,
            source_category=src_cat,
            source_size_bytes=source_size,
            target_format=job.route.target,
            display_path=tuple(job.route.display_path),
            primary_output=primary_out,
            outputs=output_paths,
            output_size_bytes=output_size,
            error_message=error_message,
            options=_json_safe_options(job.options),
        )


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    record: HistoryRecord
    output_exists: bool


@dataclass(frozen=True, slots=True)
class HistoryPage:
    items: tuple[HistoryEntry, ...]
    total: int
    page: int
    page_size: int


class HistoryStore:
    """Thread-safe JSON-backed store for conversion history."""

    SCHEMA_VERSION = 1

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._records: list[HistoryRecord] = []
        self._load_locked()

    @property
    def history_file(self) -> Path:
        with self._lock:
            return self._settings.history_file

    def update_settings(self, settings: Settings) -> None:
        with self._lock:
            prev_file = self._settings.history_file
            self._settings = settings
            if settings.history_file != prev_file:
                self._load_locked()
            if self._trim_locked():
                self._save_locked()

    def record_job(self, job: Job) -> HistoryRecord | None:
        with self._lock:
            if not self._settings.history_enabled:
                return None
        record = HistoryRecord.from_job(job)
        if record is None:
            return None
        return self.add(record)

    def add(self, record: HistoryRecord) -> HistoryRecord | None:
        with self._lock:
            if not self._settings.history_enabled:
                return None
            self._records = [r for r in self._records if r.id != record.id]
            self._records.append(record)
            self._records.sort(key=lambda r: (r.finished_at, r.created_at), reverse=True)
            self._trim_locked()
            self._save_locked()
            return record

    def query(
        self,
        *,
        q: str = "",
        category: str = "",
        state: str = "",
        page: int = 1,
        page_size: int = 50,
    ) -> HistoryPage:
        with self._lock:
            snapshot = list(self._records)

        q_norm = q.strip().lower()
        cat_norm = category.strip().lower()
        state_norm = state.strip().lower()

        filtered: list[HistoryRecord] = []
        for rec in snapshot:
            if cat_norm and cat_norm != "all" and rec.source_category.lower() != cat_norm:
                continue
            if state_norm and state_norm != "all" and rec.state != state_norm:
                continue
            if q_norm:
                haystack = " ".join(
                    (
                        rec.source_name,
                        rec.source_path,
                        rec.source_format,
                        rec.target_format,
                        rec.primary_output or "",
                        rec.error_message,
                    )
                ).lower()
                if q_norm not in haystack:
                    continue
            filtered.append(rec)

        safe_page = max(1, int(page))
        safe_size = max(1, min(200, int(page_size)))
        total = len(filtered)
        start = (safe_page - 1) * safe_size
        sliced = filtered[start : start + safe_size]
        entries = tuple(
            HistoryEntry(record=rec, output_exists=rec.output_exists()) for rec in sliced
        )
        return HistoryPage(items=entries, total=total, page=safe_page, page_size=safe_size)

    def delete(self, record_id: str) -> bool:
        with self._lock:
            before = len(self._records)
            self._records = [r for r in self._records if r.id != record_id]
            if len(self._records) == before:
                return False
            self._save_locked()
            return True

    def clear(self) -> int:
        with self._lock:
            removed = len(self._records)
            self._records.clear()
            self._save_locked()
            return removed

    def cleanup_missing(self) -> int:
        with self._lock:
            kept: list[HistoryRecord] = []
            removed = 0
            for rec in self._records:
                missing_output = (rec.primary_output is not None and not rec.output_exists()) or (
                    rec.state == "succeeded" and not rec.primary_output
                )
                if missing_output:
                    removed += 1
                else:
                    kept.append(rec)
            if removed > 0:
                self._records = kept
                self._save_locked()
            return removed

    def _trim_locked(self) -> bool:
        limit = self._settings.history_max_entries()
        if limit is None or len(self._records) <= limit:
            return False
        self._records = self._records[:limit]
        return True

    def _load_locked(self) -> None:
        path = self._settings.history_file
        self._records = []
        if not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Failed to load history file %s; starting empty", path)
            return

        raw_items: Any
        if isinstance(raw, dict):
            raw_items = raw.get("items", [])
        elif isinstance(raw, list):
            raw_items = raw
        else:
            raw_items = []

        parsed: list[HistoryRecord] = []
        seen: set[str] = set()
        if isinstance(raw_items, list):
            for item in raw_items:
                if isinstance(item, Mapping):
                    rec = HistoryRecord.from_dict(item)
                    if rec is not None and rec.id not in seen:
                        seen.add(rec.id)
                        parsed.append(rec)
        parsed.sort(key=lambda r: (r.finished_at, r.created_at), reverse=True)
        self._records = parsed
        self._trim_locked()

    def _save_locked(self) -> None:
        path = self._settings.history_file
        payload = {
            "version": self.SCHEMA_VERSION,
            "items": [r.to_dict() for r in self._records],
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            logger.exception("Failed to persist history file %s", path)


__all__ = [
    "HistoryEntry",
    "HistoryPage",
    "HistoryRecord",
    "HistoryState",
    "HistoryStore",
]
