"""Pydantic v2 API DTOs (single source of truth, extra='forbid')."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from engibridge.core.detect import Detection
from engibridge.core.errors import ErrorPayload
from engibridge.core.formats import FormatSpec
from engibridge.core.graph import Route
from engibridge.core.jobs import Job
from engibridge.engines.base import EngineStatus, InstallHint


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HealthOut(StrictModel):
    status: Literal["ok"] = "ok"
    version: str
    mock: bool


class FormatInfo(StrictModel):
    id: str
    label: str
    extensions: list[str]
    category: str
    ecosystems: list[str]
    description: str

    @classmethod
    def from_spec(cls, spec: FormatSpec) -> FormatInfo:
        return cls(
            id=spec.id,
            label=spec.label,
            extensions=list(spec.extensions),
            category=str(spec.category),
            ecosystems=list(spec.ecosystems),
            description=spec.description,
        )


class DetectionOut(StrictModel):
    format_id: str | None
    confidence: float
    method: Literal["magic", "extension", "heuristic", "none"]
    candidates: list[str]
    notes: str

    @classmethod
    def from_domain(cls, det: Detection) -> DetectionOut:
        return cls(
            format_id=det.format_id,
            confidence=det.confidence,
            method=det.method,
            candidates=list(det.candidates),
            notes=det.notes,
        )


class RouteHopOut(StrictModel):
    converter_id: str
    source: str
    target: str
    fidelity: str
    requires: list[str]


class RouteOut(StrictModel):
    id: str
    display_path: list[str]
    hops: list[RouteHopOut]
    fidelity: str
    cost: float
    loss_notes: list[str]

    @classmethod
    def from_domain(cls, route: Route) -> RouteOut:
        return cls(
            id=route.id,
            display_path=list(route.display_path),
            hops=[
                RouteHopOut(
                    converter_id=h.converter_id,
                    source=h.source,
                    target=h.target,
                    fidelity=str(h.fidelity),
                    requires=list(h.requires),
                )
                for h in route.hops
            ],
            fidelity=str(route.fidelity),
            cost=route.cost,
            loss_notes=list(route.loss_notes),
        )


class InstallHintOut(StrictModel):
    title: str
    url: str
    free_alternative: str

    @classmethod
    def from_domain(cls, hint: InstallHint) -> InstallHintOut:
        return cls(
            title=hint.title,
            url=hint.url,
            free_alternative=hint.free_alternative,
        )


class TargetOption(StrictModel):
    format: FormatInfo
    route: RouteOut
    available: bool
    missing_engines: list[str]
    install_hints: list[InstallHintOut]


class InspectRequest(StrictModel):
    path: str


class InspectResponse(StrictModel):
    source_path: str
    file_name: str
    size_bytes: int
    detection: DetectionOut
    source_format: FormatInfo | None
    targets: list[TargetOption]


class JobCreate(StrictModel):
    source_path: str
    target_format: str
    route_id: str | None = None
    options: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional parameters: cad_quality (draft|standard|high), stl_ascii (bool).",
    )


class BatchJobCreate(StrictModel):
    source_paths: list[str] = Field(..., min_length=1)
    target_format: str
    options: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional parameters: cad_quality (draft|standard|high), stl_ascii (bool).",
    )


class ErrorOut(StrictModel):
    code: str
    message: str
    hint: str
    details: str

    @classmethod
    def from_domain(cls, err: ErrorPayload) -> ErrorOut:
        return cls(
            code=str(err.code),
            message=err.message,
            hint=err.hint,
            details=err.details,
        )


class BatchItemError(StrictModel):
    source_path: str
    error: ErrorOut


class JobOut(StrictModel):
    id: str
    state: str
    progress: float
    message: str
    source_path: str
    target_format: str
    route: RouteOut
    outputs: list[str]
    primary_output: str | None
    error: ErrorOut | None
    created_at: float
    finished_at: float | None

    @classmethod
    def from_domain(cls, job: Job) -> JobOut:
        return cls(
            id=job.id,
            state=str(job.state),
            progress=job.progress,
            message=job.message,
            source_path=str(job.source_path),
            target_format=job.route.target,
            route=RouteOut.from_domain(job.route),
            outputs=[str(p) for p in job.outputs],
            primary_output=str(job.primary_output) if job.primary_output else None,
            error=ErrorOut.from_domain(job.error) if job.error else None,
            created_at=job.created_at,
            finished_at=job.finished_at,
        )


class BatchJobOut(StrictModel):
    batch_id: str
    target_format: str
    jobs: list[JobOut]
    errors: list[BatchItemError]


class EngineOut(StrictModel):
    id: str
    name: str
    kind: str
    available: bool
    version: str
    location: str
    detail: str
    install_hint: InstallHintOut | None

    @classmethod
    def from_domain(cls, st: EngineStatus) -> EngineOut:
        return cls(
            id=st.id,
            name=st.name,
            kind=str(st.kind),
            available=st.available,
            version=st.version,
            location=st.location,
            detail=st.detail,
            install_hint=InstallHintOut.from_domain(st.install_hint) if st.install_hint else None,
        )


class PathRequest(StrictModel):
    path: str


class OutputDirOut(StrictModel):
    path: str
    is_default: bool = True


class OutputDirUpdate(StrictModel):
    path: str | None = None


class QuickPresetSchema(StrictModel):
    id: str
    name: str
    description: str = ""
    target_format: str
    source_categories: list[str] = Field(default_factory=list)
    options: dict[str, Any] = Field(default_factory=dict)
    builtin: bool = False
    icon: str = "box"


class AppSettingsOut(StrictModel):
    language: Literal["zh-CN", "en-US"]
    theme: Literal["dark", "light", "system"]
    accent: Literal["signal-orange", "blueprint-blue", "emerald", "violet", "amber"]
    show_blueprint_grid: bool
    enable_glass: bool
    compact_mode: bool
    output_dir: str
    output_dir_is_default: bool
    conflict_policy: Literal["rename", "overwrite", "skip"]
    max_concurrency: int
    default_cad_quality: Literal["draft", "standard", "high"]
    default_stl_ascii: bool
    drop_behavior: Literal["manual", "auto_with_preset"]
    auto_preset_id: str | None
    notify_on_complete: bool
    auto_open_output: bool
    history_enabled: bool
    history_limit: Literal["50", "200", "1000", "unlimited"]
    close_behavior: Literal["ask", "tray", "exit"]
    shortcuts: dict[str, str]
    presets: list[QuickPresetSchema]


class AppSettingsPatch(StrictModel):
    language: Literal["zh-CN", "en-US"] | None = None
    theme: Literal["dark", "light", "system"] | None = None
    accent: Literal["signal-orange", "blueprint-blue", "emerald", "violet", "amber"] | None = None
    show_blueprint_grid: bool | None = None
    enable_glass: bool | None = None
    compact_mode: bool | None = None
    output_dir: str | None = None
    reset_output_dir: bool | None = None
    conflict_policy: Literal["rename", "overwrite", "skip"] | None = None
    max_concurrency: int | None = Field(default=None, ge=1, le=4)
    default_cad_quality: Literal["draft", "standard", "high"] | None = None
    default_stl_ascii: bool | None = None
    drop_behavior: Literal["manual", "auto_with_preset"] | None = None
    auto_preset_id: str | None = None
    notify_on_complete: bool | None = None
    auto_open_output: bool | None = None
    history_enabled: bool | None = None
    history_limit: Literal["50", "200", "1000", "unlimited"] | None = None
    close_behavior: Literal["ask", "tray", "exit"] | None = None
    shortcuts: dict[str, str] | None = None
    presets: list[QuickPresetSchema] | None = None


class MixedBatchItem(StrictModel):
    source_path: str
    target_format: str
    route_id: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class MixedBatchCreate(StrictModel):
    items: list[MixedBatchItem] = Field(min_length=1)


class BatchOut(StrictModel):
    batch_id: str
    state: Literal["queued", "running", "completed", "partial", "failed", "cancelled"]
    total: int
    completed: int
    succeeded: int
    failed: int
    cancelled: int
    progress: float
    created_at: float
    finished_at: float | None
    jobs: list[JobOut]
    errors: list[BatchItemError]


class HistoryRecordOut(StrictModel):
    id: str
    created_at: float
    finished_at: float
    duration_ms: int
    state: Literal["succeeded", "failed", "cancelled"]
    source_path: str
    source_name: str
    source_format: str
    source_category: str
    source_size_bytes: int
    target_format: str
    display_path: list[str]
    primary_output: str | None
    outputs: list[str]
    output_size_bytes: int
    output_exists: bool
    error_message: str = ""
    options: dict[str, Any] = Field(default_factory=dict)


class HistoryListOut(StrictModel):
    items: list[HistoryRecordOut]
    total: int
    page: int
    page_size: int


class HistoryClearOut(StrictModel):
    removed: int


class ServerEvent(StrictModel):
    type: str
    ts: float
    payload: Any
