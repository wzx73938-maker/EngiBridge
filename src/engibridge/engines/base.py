"""Engine probe base contracts and cached EngineRegistry."""

from __future__ import annotations

import json
import os
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import ClassVar


def _external_apps_disabled() -> bool:
    return os.environ.get("ENGIBRIDGE_DISABLE_EXTERNAL_APPS", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


class EngineKind(StrEnum):
    PYTHON_LIB = "py"
    DESKTOP_APP = "app"
    CLI_TOOL = "cli"


@dataclass(frozen=True, slots=True)
class InstallHint:
    title: str
    url: str
    free_alternative: str = ""


@dataclass(frozen=True, slots=True)
class EngineStatus:
    id: str
    name: str
    kind: EngineKind
    available: bool
    version: str = ""
    location: str = ""
    detail: str = ""
    install_hint: InstallHint | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> EngineStatus:
        raw_hint = data.get("install_hint")
        hint: InstallHint | None = None
        if isinstance(raw_hint, dict):
            hint = InstallHint(
                title=str(raw_hint.get("title", "")),
                url=str(raw_hint.get("url", "")),
                free_alternative=str(raw_hint.get("free_alternative", "")),
            )
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            kind=EngineKind(str(data["kind"])),
            available=bool(data["available"]),
            version=str(data.get("version", "")),
            location=str(data.get("location", "")),
            detail=str(data.get("detail", "")),
            install_hint=hint,
        )


class EngineProbe(ABC):
    id: ClassVar[str]
    name: ClassVar[str]
    kind: ClassVar[EngineKind]

    @abstractmethod
    def probe(self) -> EngineStatus:
        """Fast (<500ms) read-only availability check. Must never raise or launch GUI."""


class EngineRegistry:
    CACHE_TTL_S: ClassVar[float] = 24 * 3600.0

    def __init__(
        self,
        probes: Sequence[EngineProbe],
        *,
        cache_file: Path | None = None,
    ) -> None:
        self._probes = tuple(probes)
        self._cache_file = cache_file
        self._offline = _external_apps_disabled()
        self._mem_cache: dict[str, EngineStatus] | None = None

    def probe_all(self, *, use_cache: bool = True) -> dict[str, EngineStatus]:
        if use_cache and self._offline == _external_apps_disabled():
            if self._mem_cache is not None:
                return dict(self._mem_cache)
            disk = self._load_cache()
            if disk is not None:
                # Always probe fast py:* libraries live (<10ms) so new wheels/frozen exe stay fresh
                merged = dict(disk)
                for probe in self._probes:
                    if probe.kind == EngineKind.PYTHON_LIB:
                        merged[probe.id] = self._safe_probe(probe)
                self._mem_cache = merged
                return dict(merged)
        return self.refresh()

    @staticmethod
    def _safe_probe(probe: EngineProbe) -> EngineStatus:
        try:
            return probe.probe()
        except Exception as exc:  # noqa: BLE001 - probes must never crash discovery
            return EngineStatus(
                id=probe.id,
                name=probe.name,
                kind=probe.kind,
                available=False,
                detail=f"探测异常：{exc}",
            )

    def refresh(self) -> dict[str, EngineStatus]:
        result: dict[str, EngineStatus] = {}
        for probe in self._probes:
            status = self._safe_probe(probe)
            result[status.id] = status
        self._offline = _external_apps_disabled()
        self._mem_cache = result
        self._save_cache(result)
        return dict(result)

    def _load_cache(self) -> dict[str, EngineStatus] | None:
        if self._cache_file is None or not self._cache_file.is_file():
            return None
        try:
            raw = json.loads(self._cache_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("offline") is not self._offline:
                return None
            if raw.get("executable") != sys.executable:
                return None
            ts = float(raw.get("timestamp", 0.0))
            if time.time() - ts > self.CACHE_TTL_S:
                return None
            items = raw.get("engines", {})
            if not isinstance(items, dict):
                return None
            parsed = {k: EngineStatus.from_dict(v) for k, v in items.items() if isinstance(v, dict)}
            expected_ids = {p.id for p in self._probes}
            if set(parsed.keys()) != expected_ids:
                return None
            return parsed
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_cache(self, statuses: dict[str, EngineStatus]) -> None:
        if self._cache_file is None:
            return
        try:
            self._cache_file.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "timestamp": time.time(),
                "offline": self._offline,
                "executable": sys.executable,
                "engines": {k: v.to_dict() for k, v in statuses.items()},
            }
            self._cache_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass


def build_default_registry(*, cache_file: Path | None = None) -> EngineRegistry:
    from engibridge.engines.apps import APP_PROBES
    from engibridge.engines.python_libs import PYTHON_LIB_PROBES

    return EngineRegistry([*PYTHON_LIB_PROBES, *APP_PROBES], cache_file=cache_file)
