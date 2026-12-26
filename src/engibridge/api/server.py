"""FastAPI application factory, token auth middleware, REST/WS routes, and ServerHandle."""

from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from engibridge import __version__
from engibridge.api.events import EventBus
from engibridge.api.schemas import (
    AppSettingsOut,
    AppSettingsPatch,
    BatchItemError,
    BatchJobCreate,
    BatchJobOut,
    BatchOut,
    DetectionOut,
    EngineOut,
    ErrorOut,
    FormatInfo,
    HealthOut,
    HistoryClearOut,
    HistoryListOut,
    HistoryRecordOut,
    InspectRequest,
    InspectResponse,
    InstallHintOut,
    JobCreate,
    JobOut,
    MixedBatchCreate,
    OutputDirOut,
    OutputDirUpdate,
    PathRequest,
    QuickPresetSchema,
    RouteOut,
    TargetOption,
)
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.detect import detect
from engibridge.core.errors import EngiBridgeError, ErrorCode, ErrorPayload
from engibridge.core.formats import CATALOG
from engibridge.core.graph import ConversionGraph, Route
from engibridge.core.history import HistoryEntry, HistoryStore
from engibridge.core.jobs import (
    BatchManager,
    BatchSnapshot,
    BatchValidationError,
    Job,
    JobManager,
)
from engibridge.core.output import resolve_output_dir, reveal_in_file_manager
from engibridge.core.safety import (
    cleanup_stale_temp_jobs,
    validate_output_directory,
    validate_source_file,
)
from engibridge.engines.base import EngineRegistry, build_default_registry
from engibridge.settings import (
    Settings,
    load_settings,
    reset_settings,
    save_output_dir,
    save_settings,
)

logger = logging.getLogger(__name__)
TOKEN_HEADER = "X-EngiBridge-Token"


@dataclass
class AppRuntime:
    settings: Settings
    token: str
    event_bus: EventBus
    registry: ConverterRegistry
    engines: EngineRegistry
    jobs: JobManager
    batches: BatchManager
    history: HistoryStore

    def graph(self) -> ConversionGraph:
        return ConversionGraph(self.registry.all(), self.engines.probe_all())


def _frontend_dist_dir() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if isinstance(meipass, str) and meipass:
        frozen_dist = Path(meipass) / "frontend" / "dist"
        if frozen_dist.is_dir():
            return frozen_dist
    return Path(__file__).resolve().parents[3] / "frontend" / "dist"


def _settings_to_out(settings: Settings) -> AppSettingsOut:
    resolved = resolve_output_dir(settings)
    return AppSettingsOut(
        language=settings.language,
        theme=settings.theme,
        accent=settings.accent,
        show_blueprint_grid=settings.show_blueprint_grid,
        enable_glass=settings.enable_glass,
        compact_mode=settings.compact_mode,
        output_dir=str(resolved),
        output_dir_is_default=settings.output_dir is None,
        conflict_policy=settings.conflict_policy,
        max_concurrency=settings.max_concurrency,
        default_cad_quality=settings.default_cad_quality,
        default_stl_ascii=settings.default_stl_ascii,
        drop_behavior=settings.drop_behavior,
        auto_preset_id=settings.auto_preset_id,
        notify_on_complete=settings.notify_on_complete,
        auto_open_output=settings.auto_open_output,
        history_enabled=settings.history_enabled,
        history_limit=settings.history_limit,
        close_behavior=settings.close_behavior,
        shortcuts=dict(settings.shortcuts),
        presets=[QuickPresetSchema(**p.to_dict()) for p in settings.presets],
    )


def _batch_to_out(snapshot: BatchSnapshot) -> BatchOut:
    return BatchOut(
        batch_id=snapshot.batch_id,
        state=snapshot.state,
        total=snapshot.total,
        completed=snapshot.completed,
        succeeded=snapshot.succeeded,
        failed=snapshot.failed,
        cancelled=snapshot.cancelled,
        progress=snapshot.progress,
        created_at=snapshot.created_at,
        finished_at=snapshot.finished_at,
        jobs=[JobOut.from_domain(j) for j in snapshot.jobs],
        errors=[
            BatchItemError(
                source_path=e.source_path,
                error=ErrorOut.from_domain(e.error),
            )
            for e in snapshot.errors
        ],
    )


def _history_entry_to_out(entry: HistoryEntry) -> HistoryRecordOut:
    rec = entry.record
    return HistoryRecordOut(
        id=rec.id,
        created_at=rec.created_at,
        finished_at=rec.finished_at,
        duration_ms=rec.duration_ms,
        state=rec.state,
        source_path=rec.source_path,
        source_name=rec.source_name,
        source_format=rec.source_format,
        source_category=rec.source_category,
        source_size_bytes=rec.source_size_bytes,
        target_format=rec.target_format,
        display_path=list(rec.display_path),
        primary_output=rec.primary_output,
        outputs=list(rec.outputs),
        output_size_bytes=rec.output_size_bytes,
        output_exists=entry.output_exists,
        error_message=rec.error_message,
        options=dict(rec.options),
    )


def _open_directory_in_file_manager(directory: Path) -> None:
    resolved = directory.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.Popen(["explorer", str(resolved)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(resolved)])
    else:
        subprocess.Popen(["xdg-open", str(resolved)])


def create_app(
    *,
    settings: Settings | None = None,
    token: str | None = None,
    engine_registry: EngineRegistry | None = None,
    converter_registry: ConverterRegistry | None = None,
    serve_static: bool = True,
) -> tuple[FastAPI, AppRuntime]:
    cfg = settings or load_settings()
    api_token = token or secrets.token_urlsafe(32)
    bus = EventBus()
    conv_reg = converter_registry or ConverterRegistry.discover(mock=cfg.mock)
    eng_reg = engine_registry or build_default_registry(cache_file=cfg.engine_cache_file)
    history_store = HistoryStore(cfg)

    def _on_job_event(event_type: str, payload: dict[str, Any]) -> None:
        if "job" in payload and isinstance(payload["job"], Job):
            job_obj = payload["job"]
            if event_type in {"job.succeeded", "job.failed", "job.cancelled"}:
                rec = history_store.record_job(job_obj)
                if rec is not None:
                    bus.emit("history.updated", {"action": "added", "id": rec.id})
            bus.emit(event_type, JobOut.from_domain(job_obj).model_dump())
        else:
            bus.emit(event_type, payload)

    def _on_batch_event(event_type: str, payload: dict[str, Any]) -> None:
        if "batch" in payload and isinstance(payload["batch"], BatchSnapshot):
            bus.emit(event_type, _batch_to_out(payload["batch"]).model_dump())
        else:
            bus.emit(event_type, payload)

    job_mgr = JobManager(cfg, on_event=_on_job_event, registry=conv_reg)
    batch_mgr = BatchManager(job_mgr, on_event=_on_batch_event)
    runtime = AppRuntime(
        settings=cfg,
        token=api_token,
        event_bus=bus,
        registry=conv_reg,
        engines=eng_reg,
        jobs=job_mgr,
        batches=batch_mgr,
        history=history_store,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        bus.bind_loop(asyncio.get_running_loop())
        cleanup_stale_temp_jobs()
        # A previous session may have used a different set of installed/disabled apps.
        runtime.engines.refresh()
        yield

    app = FastAPI(title="EngiBridge Local API", version=__version__, lifespan=lifespan)
    app.state.runtime = runtime

    @app.middleware("http")
    async def token_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.url.path.startswith("/api/"):
            supplied = request.headers.get(TOKEN_HEADER, "")
            if not hmac.compare_digest(supplied, api_token):
                return JSONResponse(
                    status_code=401,
                    content={
                        "code": "UNAUTHORIZED",
                        "message": "无效的本地访问令牌。",
                        "hint": "请重新启动 EngiBridge 窗口。",
                        "details": "",
                    },
                )
        return await call_next(request)

    @app.exception_handler(EngiBridgeError)
    async def handle_domain_error(_request: Request, exc: EngiBridgeError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.to_payload().to_dict())

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "code": str(ErrorCode.INTERNAL),
                "message": "服务内部发生异常，操作未能完成。",
                "hint": "请检查输入文件后重试。",
                "details": "",
            },
        )

    @app.get("/api/health", response_model=HealthOut)
    async def get_health() -> HealthOut:
        return HealthOut(status="ok", version=__version__, mock=runtime.settings.mock)

    @app.get("/api/formats", response_model=list[FormatInfo])
    async def list_formats() -> list[FormatInfo]:
        return [FormatInfo.from_spec(s) for s in CATALOG.public_formats()]

    @app.get("/api/engines", response_model=list[EngineOut])
    async def list_engines() -> list[EngineOut]:
        statuses = runtime.engines.probe_all(use_cache=True)
        return [EngineOut.from_domain(st) for st in statuses.values()]

    @app.post("/api/engines/rescan", response_model=list[EngineOut])
    async def rescan_engines() -> list[EngineOut]:
        statuses = runtime.engines.refresh()
        payload = [EngineOut.from_domain(st) for st in statuses.values()]
        bus.emit("engines.updated", [p.model_dump() for p in payload])
        return payload

    @app.get("/api/settings", response_model=AppSettingsOut)
    async def get_settings() -> AppSettingsOut:
        return _settings_to_out(runtime.settings)

    @app.put("/api/settings", response_model=AppSettingsOut)
    async def update_settings(req: AppSettingsPatch) -> AppSettingsOut:
        patch = req.model_dump(exclude_unset=True)
        reset_out = bool(patch.pop("reset_output_dir", False))
        if reset_out:
            patch["output_dir"] = None
        elif "output_dir" in patch:
            raw_out = patch["output_dir"]
            if raw_out is None or not str(raw_out).strip():
                patch["output_dir"] = None
            else:
                valid_dir = validate_output_directory(str(raw_out))
                patch["output_dir"] = str(valid_dir)

        runtime.settings = save_settings(runtime.settings, patch)
        runtime.jobs.update_settings(runtime.settings)
        runtime.history.update_settings(runtime.settings)
        out = _settings_to_out(runtime.settings)
        bus.emit("settings.updated", out.model_dump())
        return out

    @app.post("/api/settings/reset", response_model=AppSettingsOut)
    async def reset_app_settings() -> AppSettingsOut:
        runtime.settings = reset_settings(runtime.settings)
        runtime.jobs.update_settings(runtime.settings)
        runtime.history.update_settings(runtime.settings)
        out = _settings_to_out(runtime.settings)
        bus.emit("settings.updated", out.model_dump())
        return out

    @app.get("/api/system/output-dir", response_model=OutputDirOut)
    async def get_output_dir() -> OutputDirOut:
        resolved = resolve_output_dir(runtime.settings)
        return OutputDirOut(path=str(resolved), is_default=runtime.settings.output_dir is None)

    @app.put("/api/system/output-dir", response_model=OutputDirOut)
    async def update_output_dir(req: OutputDirUpdate) -> OutputDirOut:
        if req.path is None or not req.path.strip():
            runtime.settings = save_output_dir(runtime.settings, None)
        else:
            valid_dir = validate_output_directory(req.path)
            runtime.settings = save_output_dir(runtime.settings, valid_dir)
        runtime.jobs.update_settings(runtime.settings)
        runtime.history.update_settings(runtime.settings)
        resolved = resolve_output_dir(runtime.settings)
        return OutputDirOut(path=str(resolved), is_default=runtime.settings.output_dir is None)

    @app.post("/api/system/reveal", status_code=204)
    async def reveal_path(req: PathRequest) -> Response:
        p = validate_source_file(req.path, max_bytes=runtime.settings.max_file_bytes)
        reveal_in_file_manager(p)
        return Response(status_code=204)

    @app.post("/api/system/open-logs", status_code=204)
    async def open_logs() -> Response:
        log_dir = runtime.settings.log_dir
        log_dir.mkdir(parents=True, exist_ok=True)
        _open_directory_in_file_manager(log_dir)
        return Response(status_code=204)

    @app.post("/api/inspect", response_model=InspectResponse)
    async def inspect_file(req: InspectRequest) -> InspectResponse:
        p = validate_source_file(req.path, max_bytes=runtime.settings.max_file_bytes)
        det = detect(p)
        size_bytes = p.stat().st_size
        if det.format_id is None or not CATALOG.contains(det.format_id):
            return InspectResponse(
                source_path=str(p),
                file_name=p.name,
                size_bytes=size_bytes,
                detection=DetectionOut.from_domain(det),
                source_format=None,
                targets=[],
            )

        src_spec = CATALOG.get(det.format_id)
        engine_map = runtime.engines.probe_all(use_cache=True)
        graph = ConversionGraph(runtime.registry.all(), engine_map)
        routes = graph.routes_from(det.format_id)

        targets: list[TargetOption] = []
        for route in routes:
            hints: list[InstallHintOut] = []
            for eid in route.missing_engines:
                eng = engine_map.get(eid)
                if eng is not None and eng.install_hint is not None:
                    hints.append(InstallHintOut.from_domain(eng.install_hint))
            targets.append(
                TargetOption(
                    format=FormatInfo.from_spec(CATALOG.get(route.target)),
                    route=RouteOut.from_domain(route),
                    available=route.available,
                    missing_engines=list(route.missing_engines),
                    install_hints=hints,
                )
            )

        return InspectResponse(
            source_path=str(p),
            file_name=p.name,
            size_bytes=size_bytes,
            detection=DetectionOut.from_domain(det),
            source_format=FormatInfo.from_spec(src_spec),
            targets=targets,
        )

    @app.post("/api/jobs", response_model=JobOut, status_code=202)
    async def create_job(req: JobCreate) -> JobOut:
        p = validate_source_file(req.source_path, max_bytes=runtime.settings.max_file_bytes)
        det = detect(p)
        if det.format_id is None:
            raise EngiBridgeError(
                ErrorCode.DETECTION_FAILED,
                f"无法识别文件「{p.name}」的格式。",
            )
        graph = runtime.graph()
        route = (
            graph.route_by_id(det.format_id, req.route_id)
            if req.route_id
            else graph.find_route(det.format_id, req.target_format)
        )
        if route is None:
            raise EngiBridgeError(
                ErrorCode.NO_ROUTE,
                f"暂无从 {det.format_id.upper()} 到 {req.target_format.upper()} 的转换路径。",
            )
        job = runtime.jobs.submit(p, route, req.options)
        return JobOut.from_domain(job)

    @app.post("/api/jobs/batch", response_model=BatchJobOut, status_code=202)
    async def create_batch_jobs(req: BatchJobCreate) -> BatchJobOut:
        batch_id = uuid.uuid4().hex[:12]
        graph = runtime.graph()
        submitted_jobs: list[JobOut] = []
        item_errors: list[BatchItemError] = []

        for raw_path in req.source_paths:
            try:
                p = validate_source_file(raw_path, max_bytes=runtime.settings.max_file_bytes)
                det = detect(p)
                if det.format_id is None:
                    raise EngiBridgeError(
                        ErrorCode.DETECTION_FAILED,
                        f"无法识别文件「{p.name}」的格式。",
                        hint="请确认源文件扩展名和内容符合受支持的工程格式。",
                    )
                route = graph.find_route(det.format_id, req.target_format)
                if route is None:
                    src_upper = det.format_id.upper()
                    dst_upper = req.target_format.upper()
                    raise EngiBridgeError(
                        ErrorCode.NO_ROUTE,
                        f"暂无从 {src_upper} 到 {dst_upper} 的转换路径。",
                        hint="请选择该文件类型支持的目标格式。",
                    )
                job = runtime.jobs.submit(p, route, req.options)
                submitted_jobs.append(JobOut.from_domain(job))
            except EngiBridgeError as exc:
                item_errors.append(
                    BatchItemError(
                        source_path=raw_path,
                        error=ErrorOut.from_domain(exc.to_payload()),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Batch item pre-check failed for %s: %s", raw_path, exc)
                item_errors.append(
                    BatchItemError(
                        source_path=raw_path,
                        error=ErrorOut(
                            code=str(ErrorCode.INTERNAL),
                            message=f"文件预检失败：{Path(raw_path).name or raw_path}",
                            hint="请检查文件完整性后重试。",
                            details="",
                        ),
                    )
                )

        return BatchJobOut(
            batch_id=batch_id,
            target_format=req.target_format,
            jobs=submitted_jobs,
            errors=item_errors,
        )

    @app.get("/api/jobs/{job_id}", response_model=JobOut)
    async def get_job(job_id: str) -> JobOut:
        return JobOut.from_domain(runtime.jobs.get(job_id))

    @app.delete("/api/jobs/{job_id}", status_code=204)
    async def cancel_job(job_id: str) -> Response:
        runtime.jobs.cancel(job_id)
        return Response(status_code=204)

    @app.post("/api/batches", response_model=BatchOut, status_code=202)
    async def create_mixed_batch(req: MixedBatchCreate) -> BatchOut:
        graph = runtime.graph()
        valid_items: list[tuple[Path, Route, dict[str, Any]]] = []
        item_errors: list[BatchValidationError] = []

        for item in req.items:
            try:
                p = validate_source_file(
                    item.source_path, max_bytes=runtime.settings.max_file_bytes
                )
                det = detect(p)
                if det.format_id is None:
                    raise EngiBridgeError(
                        ErrorCode.DETECTION_FAILED,
                        f"无法识别文件「{p.name}」的格式。",
                        hint="请确认源文件扩展名和内容符合受支持的工程格式。",
                    )
                route = (
                    graph.route_by_id(det.format_id, item.route_id)
                    if item.route_id
                    else graph.find_route(det.format_id, item.target_format)
                )
                if route is None:
                    src_upper = det.format_id.upper()
                    dst_upper = item.target_format.upper()
                    raise EngiBridgeError(
                        ErrorCode.NO_ROUTE,
                        f"暂无从 {src_upper} 到 {dst_upper} 的转换路径。",
                        hint="请选择该文件类型支持的目标格式。",
                    )
                if not route.available:
                    raise EngiBridgeError(
                        ErrorCode.ENGINE_MISSING,
                        "目标格式所需本机引擎缺失。",
                        hint=f"缺失引擎：{', '.join(route.missing_engines)}",
                    )
                merged_opts: dict[str, Any] = {
                    "cad_quality": runtime.settings.default_cad_quality,
                    "stl_ascii": runtime.settings.default_stl_ascii,
                }
                merged_opts.update(item.options)
                valid_items.append((p, route, merged_opts))
            except EngiBridgeError as exc:
                item_errors.append(
                    BatchValidationError(
                        source_path=item.source_path,
                        error=exc.to_payload(),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Mixed batch pre-check failed for %s: %s", item.source_path, exc)
                item_errors.append(
                    BatchValidationError(
                        source_path=item.source_path,
                        error=ErrorPayload(
                            code=ErrorCode.INTERNAL,
                            message=(
                                f"文件预检失败：{Path(item.source_path).name or item.source_path}"
                            ),
                            hint="请检查文件完整性后重试。",
                            details="",
                        ),
                    )
                )

        snapshot = runtime.batches.create_mixed_batch(valid_items, graph, errors=item_errors)
        return _batch_to_out(snapshot)

    @app.get("/api/batches/{batch_id}", response_model=BatchOut)
    async def get_batch(batch_id: str) -> BatchOut:
        return _batch_to_out(runtime.batches.get_batch(batch_id))

    @app.post("/api/batches/{batch_id}/cancel", response_model=BatchOut)
    async def cancel_batch(batch_id: str) -> BatchOut:
        return _batch_to_out(runtime.batches.cancel_batch(batch_id))

    @app.post("/api/batches/{batch_id}/retry-failed", response_model=BatchOut)
    async def retry_batch_failed(batch_id: str) -> BatchOut:
        return _batch_to_out(runtime.batches.retry_batch_failed(batch_id, runtime.graph()))

    @app.get("/api/history", response_model=HistoryListOut)
    async def list_history(
        q: str = Query(default=""),
        category: str = Query(default=""),
        state: str = Query(default=""),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=50, ge=1, le=200),
    ) -> HistoryListOut:
        page_res = runtime.history.query(
            q=q,
            category=category,
            state=state,
            page=page,
            page_size=page_size,
        )
        return HistoryListOut(
            items=[_history_entry_to_out(entry) for entry in page_res.items],
            total=page_res.total,
            page=page_res.page,
            page_size=page_res.page_size,
        )

    @app.delete("/api/history/{record_id}", status_code=204)
    async def delete_history_record(record_id: str) -> Response:
        removed = runtime.history.delete(record_id)
        if not removed:
            raise EngiBridgeError(ErrorCode.FILE_NOT_FOUND, f"历史记录不存在：{record_id}")
        bus.emit("history.updated", {"action": "deleted", "id": record_id})
        return Response(status_code=204)

    @app.delete("/api/history", response_model=HistoryClearOut)
    async def clear_history() -> HistoryClearOut:
        removed = runtime.history.clear()
        bus.emit("history.updated", {"action": "cleared", "removed": removed})
        return HistoryClearOut(removed=removed)

    @app.post("/api/history/cleanup-missing", response_model=HistoryClearOut)
    async def cleanup_missing_history() -> HistoryClearOut:
        removed = runtime.history.cleanup_missing()
        bus.emit("history.updated", {"action": "cleaned", "removed": removed})
        return HistoryClearOut(removed=removed)

    async def _handle_events_ws(ws: WebSocket, token_val: str) -> None:
        if not hmac.compare_digest(token_val, api_token):
            await ws.close(code=4401)
            return
        await ws.accept()
        sub = bus.subscribe()
        try:
            while True:
                event = await sub.get()
                await ws.send_json(event)
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            bus.unsubscribe(sub)

    @app.websocket("/api/events")
    async def events_ws(ws: WebSocket, token: str = Query(default="")) -> None:
        await _handle_events_ws(ws, token)

    @app.websocket("/ws")
    async def events_ws_alias(ws: WebSocket, token: str = Query(default="")) -> None:
        await _handle_events_ws(ws, token)

    if serve_static:
        dist = _frontend_dist_dir()
        if dist.is_dir():
            app.mount("/", StaticFiles(directory=str(dist), html=True), name="static")
        else:

            @app.get("/")
            async def missing_dist() -> None:
                raise HTTPException(
                    status_code=503,
                    detail="前端未构建，请先运行 npm.cmd --prefix frontend run build",
                )

    return app, runtime


class ServerHandle:
    """Runs FastAPI/Uvicorn in a background thread bound to 127.0.0.1:<free_port>."""

    def __init__(self, app: FastAPI, runtime: AppRuntime, *, port: int = 0) -> None:
        self.app = app
        self.runtime = runtime
        self._requested_port = port
        self.port: int = 0
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def launch_url(self) -> str:
        return f"{self.base_url}/?token={self.runtime.token}"

    def start(self, timeout_s: float = 10.0) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", self._requested_port))
        sock.listen(64)
        self.port = int(sock.getsockname()[1])

        config = uvicorn.Config(
            self.app,
            host="127.0.0.1",
            port=self.port,
            log_config=None,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)
        self._server = server
        self._thread = threading.Thread(
            target=server.run,
            kwargs={"sockets": [sock]},
            name="engibridge-api",
            daemon=True,
        )
        self._thread.start()

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if server.started:
                return
            time.sleep(0.02)
        raise RuntimeError("EngiBridge local API server failed to start in time")

    def stop(self) -> None:
        self.runtime.jobs.shutdown_all(timeout=5.0)
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)
