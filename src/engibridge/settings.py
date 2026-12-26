"""Application settings loaded from environment variables and persisted JSON config."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from platformdirs import user_config_path, user_data_path

APP_NAME = "EngiBridge"

Language = Literal["zh-CN", "en-US"]
ThemeMode = Literal["dark", "light", "system"]
AccentPreset = Literal["signal-orange", "blueprint-blue", "emerald", "violet", "amber"]
ConflictPolicy = Literal["rename", "overwrite", "skip"]
CadQuality = Literal["draft", "standard", "high"]
DropBehavior = Literal["manual", "auto_with_preset"]
HistoryLimit = Literal["50", "200", "1000", "unlimited"]
CloseBehavior = Literal["ask", "tray", "exit"]

VALID_LANGUAGES: frozenset[str] = frozenset({"zh-CN", "en-US"})
VALID_THEMES: frozenset[str] = frozenset({"dark", "light", "system"})
VALID_ACCENTS: frozenset[str] = frozenset(
    {"signal-orange", "blueprint-blue", "emerald", "violet", "amber"}
)
VALID_CONFLICT_POLICIES: frozenset[str] = frozenset({"rename", "overwrite", "skip"})
VALID_CAD_QUALITIES: frozenset[str] = frozenset({"draft", "standard", "high"})
VALID_DROP_BEHAVIORS: frozenset[str] = frozenset({"manual", "auto_with_preset"})
VALID_HISTORY_LIMITS: frozenset[str] = frozenset({"50", "200", "1000", "unlimited"})
VALID_CLOSE_BEHAVIORS: frozenset[str] = frozenset({"ask", "tray", "exit"})


@dataclass(frozen=True, slots=True)
class QuickPreset:
    id: str
    name: str
    description: str
    target_format: str
    source_categories: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    builtin: bool = False
    icon: str = "box"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "target_format": self.target_format,
            "source_categories": list(self.source_categories),
            "options": dict(self.options),
            "builtin": self.builtin,
            "icon": self.icon,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QuickPreset | None:
        pid = str(data.get("id", "")).strip()
        name = str(data.get("name", "")).strip()
        tgt = str(data.get("target_format", "")).strip().lower()
        if not pid or not name or not tgt:
            return None
        cats_raw = data.get("source_categories", [])
        cats = tuple(str(c) for c in cats_raw) if isinstance(cats_raw, list) else ()
        opts_raw = data.get("options", {})
        opts = dict(opts_raw) if isinstance(opts_raw, dict) else {}
        return cls(
            id=pid,
            name=name,
            description=str(data.get("description", "")),
            target_format=tgt,
            source_categories=cats,
            options=opts,
            builtin=bool(data.get("builtin", False)),
            icon=str(data.get("icon", "box")),
        )


DEFAULT_PRESETS: tuple[QuickPreset, ...] = (
    QuickPreset(
        id="preset-3d-print-stl",
        name="3D 打印直出（高精度水密 STL）",
        description="将 CAD 实体或网格按高精度水密三角化输出为二进制 STL",
        target_format="stl",
        source_categories=("cad", "mesh"),
        options={"cad_quality": "high", "stl_ascii": False},
        builtin=True,
        icon="printer",
    ),
    QuickPreset(
        id="preset-web-glb",
        name="网页预览轻量化（GLB）",
        description="将三维模型或 CAD 零件快速转为单文件 Web3D GLB",
        target_format="glb",
        source_categories=("cad", "mesh"),
        options={"cad_quality": "standard"},
        builtin=True,
        icon="globe",
    ),
    QuickPreset(
        id="preset-excel-xlsx",
        name="Excel 工程表（多 Sheet 无损 XLSX）",
        description="将 MATLAB / HDF5 / CSV / JSON 等科学数据转为中文兼容 XLSX",
        target_format="xlsx",
        source_categories=("data",),
        options={},
        builtin=True,
        icon="table",
    ),
    QuickPreset(
        id="preset-drawing-pdf",
        name="图纸快速出图（高清矢量 PDF）",
        description="将 DXF / SVG 二维工程图自动反色并嵌入中文字体导出 PDF",
        target_format="pdf",
        source_categories=("drawing",),
        options={},
        builtin=True,
        icon="file-text",
    ),
)

DEFAULT_SHORTCUTS: dict[str, str] = {
    "open_files": "Ctrl+O",
    "start_convert": "Ctrl+Enter",
    "clear_queue": "Ctrl+Shift+Backspace",
    "nav_workspace": "Ctrl+1",
    "nav_history": "Ctrl+2",
    "nav_presets": "Ctrl+3",
    "nav_engines": "Ctrl+4",
    "nav_settings": "Ctrl+,",
    "toggle_theme": "Ctrl+Shift+T",
}


@dataclass(frozen=True, slots=True)
class Settings:
    dev: bool = False
    mock: bool = False
    output_dir: Path | None = None
    max_file_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GiB
    config_dir: Path = user_config_path(APP_NAME, appauthor=False)
    data_dir: Path = user_data_path(APP_NAME, appauthor=False)
    # v2.0 persisted user preferences
    language: Language = "zh-CN"
    theme: ThemeMode = "dark"
    accent: AccentPreset = "signal-orange"
    show_blueprint_grid: bool = True
    enable_glass: bool = True
    compact_mode: bool = False
    conflict_policy: ConflictPolicy = "rename"
    max_concurrency: int = 2
    default_cad_quality: CadQuality = "standard"
    default_stl_ascii: bool = False
    drop_behavior: DropBehavior = "manual"
    auto_preset_id: str | None = None
    notify_on_complete: bool = True
    auto_open_output: bool = False
    history_enabled: bool = True
    history_limit: HistoryLimit = "200"
    close_behavior: CloseBehavior = "ask"
    shortcuts: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_SHORTCUTS))
    presets: tuple[QuickPreset, ...] = DEFAULT_PRESETS

    @property
    def settings_file(self) -> Path:
        return self.config_dir / "settings.json"

    @property
    def engine_cache_file(self) -> Path:
        return self.data_dir / "engines.json"

    @property
    def history_file(self) -> Path:
        return self.data_dir / "history.json"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    def history_max_entries(self) -> int | None:
        if self.history_limit == "unlimited":
            return None
        try:
            return int(self.history_limit)
        except ValueError:
            return 200

    def to_persisted_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "language": self.language,
            "theme": self.theme,
            "accent": self.accent,
            "show_blueprint_grid": self.show_blueprint_grid,
            "enable_glass": self.enable_glass,
            "compact_mode": self.compact_mode,
            "conflict_policy": self.conflict_policy,
            "max_concurrency": self.max_concurrency,
            "default_cad_quality": self.default_cad_quality,
            "default_stl_ascii": self.default_stl_ascii,
            "drop_behavior": self.drop_behavior,
            "auto_preset_id": self.auto_preset_id,
            "notify_on_complete": self.notify_on_complete,
            "auto_open_output": self.auto_open_output,
            "history_enabled": self.history_enabled,
            "history_limit": self.history_limit,
            "close_behavior": self.close_behavior,
            "shortcuts": dict(self.shortcuts),
            "presets": [p.to_dict() for p in self.presets],
        }
        if self.output_dir is not None:
            payload["output_dir"] = str(self.output_dir)
        return payload


def _parse_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _pick(val: Any, valid: frozenset[str], default: Any) -> Any:
    return val if isinstance(val, str) and val in valid else default


def _clamp_concurrency(val: Any, default: int = 2) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return max(1, min(4, n))


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_settings(
    *,
    dev: bool | None = None,
    mock: bool | None = None,
    config_dir: Path | None = None,
    data_dir: Path | None = None,
) -> Settings:
    cfg_dir = config_dir or user_config_path(APP_NAME, appauthor=False)
    dat_dir = data_dir or user_data_path(APP_NAME, appauthor=False)
    settings_path = cfg_dir / "settings.json"

    file_data: dict[str, Any] = {}
    if settings_path.is_file():
        try:
            loaded = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                file_data = loaded
        except (OSError, ValueError):
            file_data = {}

    env_out = os.environ.get("ENGIBRIDGE_OUTPUT_DIR")
    raw_out: Path | None = None
    if env_out:
        raw_out = Path(env_out)
    elif isinstance(file_data.get("output_dir"), str) and file_data["output_dir"]:
        raw_out = Path(str(file_data["output_dir"]))

    resolved_dev = _parse_bool(os.environ.get("ENGIBRIDGE_DEV"), False) if dev is None else dev
    resolved_mock = _parse_bool(os.environ.get("ENGIBRIDGE_MOCK"), False) if mock is None else mock

    raw_shortcuts = file_data.get("shortcuts")
    shortcuts = dict(DEFAULT_SHORTCUTS)
    if isinstance(raw_shortcuts, dict):
        for k, v in raw_shortcuts.items():
            if k in DEFAULT_SHORTCUTS and isinstance(v, str) and v.strip():
                shortcuts[k] = v.strip()

    raw_presets = file_data.get("presets")
    presets = DEFAULT_PRESETS
    if isinstance(raw_presets, list) and raw_presets:
        parsed: list[QuickPreset] = []
        seen_ids: set[str] = set()
        for item in raw_presets:
            if isinstance(item, dict):
                qp = QuickPreset.from_dict(item)
                if qp is not None and qp.id not in seen_ids:
                    seen_ids.add(qp.id)
                    parsed.append(qp)
        if parsed:
            presets = tuple(parsed)

    auto_preset = file_data.get("auto_preset_id")
    auto_preset_id = (
        str(auto_preset).strip() if isinstance(auto_preset, str) and auto_preset else None
    )

    return Settings(
        dev=resolved_dev,
        mock=resolved_mock,
        output_dir=raw_out,
        config_dir=cfg_dir,
        data_dir=dat_dir,
        language=_pick(file_data.get("language"), VALID_LANGUAGES, "zh-CN"),
        theme=_pick(file_data.get("theme"), VALID_THEMES, "dark"),
        accent=_pick(file_data.get("accent"), VALID_ACCENTS, "signal-orange"),
        show_blueprint_grid=bool(file_data.get("show_blueprint_grid", True)),
        enable_glass=bool(file_data.get("enable_glass", True)),
        compact_mode=bool(file_data.get("compact_mode", False)),
        conflict_policy=_pick(file_data.get("conflict_policy"), VALID_CONFLICT_POLICIES, "rename"),
        max_concurrency=_clamp_concurrency(file_data.get("max_concurrency"), 2),
        default_cad_quality=_pick(
            file_data.get("default_cad_quality"), VALID_CAD_QUALITIES, "standard"
        ),
        default_stl_ascii=bool(file_data.get("default_stl_ascii", False)),
        drop_behavior=_pick(file_data.get("drop_behavior"), VALID_DROP_BEHAVIORS, "manual"),
        auto_preset_id=auto_preset_id,
        notify_on_complete=bool(file_data.get("notify_on_complete", True)),
        auto_open_output=bool(file_data.get("auto_open_output", False)),
        history_enabled=bool(file_data.get("history_enabled", True)),
        history_limit=_pick(file_data.get("history_limit"), VALID_HISTORY_LIMITS, "200"),
        close_behavior=_pick(file_data.get("close_behavior"), VALID_CLOSE_BEHAVIORS, "ask"),
        shortcuts=shortcuts,
        presets=presets,
    )


def save_settings(settings: Settings, patch: dict[str, Any]) -> Settings:
    """Apply validated partial updates and persist atomically to settings.json."""
    updates: dict[str, Any] = {}
    if "output_dir" in patch:
        raw = patch["output_dir"]
        updates["output_dir"] = Path(str(raw)) if isinstance(raw, str) and raw.strip() else None
    if "language" in patch:
        updates["language"] = _pick(patch["language"], VALID_LANGUAGES, settings.language)
    if "theme" in patch:
        updates["theme"] = _pick(patch["theme"], VALID_THEMES, settings.theme)
    if "accent" in patch:
        updates["accent"] = _pick(patch["accent"], VALID_ACCENTS, settings.accent)
    for bfield in (
        "show_blueprint_grid",
        "enable_glass",
        "compact_mode",
        "default_stl_ascii",
        "notify_on_complete",
        "auto_open_output",
        "history_enabled",
    ):
        if bfield in patch and patch[bfield] is not None:
            updates[bfield] = bool(patch[bfield])
    if "conflict_policy" in patch:
        updates["conflict_policy"] = _pick(
            patch["conflict_policy"], VALID_CONFLICT_POLICIES, settings.conflict_policy
        )
    if "max_concurrency" in patch and patch["max_concurrency"] is not None:
        updates["max_concurrency"] = _clamp_concurrency(
            patch["max_concurrency"], settings.max_concurrency
        )
    if "default_cad_quality" in patch:
        updates["default_cad_quality"] = _pick(
            patch["default_cad_quality"], VALID_CAD_QUALITIES, settings.default_cad_quality
        )
    if "drop_behavior" in patch:
        updates["drop_behavior"] = _pick(
            patch["drop_behavior"], VALID_DROP_BEHAVIORS, settings.drop_behavior
        )
    if "auto_preset_id" in patch:
        raw_ap = patch["auto_preset_id"]
        updates["auto_preset_id"] = (
            str(raw_ap).strip() if isinstance(raw_ap, str) and raw_ap.strip() else None
        )
    if "history_limit" in patch:
        updates["history_limit"] = _pick(
            patch["history_limit"], VALID_HISTORY_LIMITS, settings.history_limit
        )
    if "close_behavior" in patch:
        updates["close_behavior"] = _pick(
            patch["close_behavior"], VALID_CLOSE_BEHAVIORS, settings.close_behavior
        )
    if "shortcuts" in patch and isinstance(patch["shortcuts"], dict):
        merged_sc = dict(settings.shortcuts)
        for k, v in patch["shortcuts"].items():
            if k in DEFAULT_SHORTCUTS and isinstance(v, str) and v.strip():
                merged_sc[k] = v.strip()
        updates["shortcuts"] = merged_sc
    if "presets" in patch and isinstance(patch["presets"], list):
        parsed: list[QuickPreset] = []
        seen: set[str] = set()
        for item in patch["presets"]:
            qp = (
                item
                if isinstance(item, QuickPreset)
                else QuickPreset.from_dict(item)
                if isinstance(item, dict)
                else None
            )
            if qp is not None and qp.id not in seen:
                seen.add(qp.id)
                parsed.append(qp)
        updates["presets"] = tuple(parsed)

    updated = replace(settings, **updates)
    _atomic_write_json(updated.settings_file, updated.to_persisted_dict())
    return updated


def reset_settings(settings: Settings) -> Settings:
    """Restore all persisted user preferences to factory defaults."""
    fresh = Settings(
        dev=settings.dev,
        mock=settings.mock,
        output_dir=None,
        max_file_bytes=settings.max_file_bytes,
        config_dir=settings.config_dir,
        data_dir=settings.data_dir,
    )
    _atomic_write_json(fresh.settings_file, fresh.to_persisted_dict())
    return fresh


def save_output_dir(settings: Settings, output_dir: Path | None) -> Settings:
    """Persist custom output directory (or None to restore default Desktop) atomically."""
    return save_settings(settings, {"output_dir": str(output_dir) if output_dir else None})


__all__ = [
    "APP_NAME",
    "DEFAULT_PRESETS",
    "DEFAULT_SHORTCUTS",
    "QuickPreset",
    "Settings",
    "asdict",
    "load_settings",
    "reset_settings",
    "save_output_dir",
    "save_settings",
]
