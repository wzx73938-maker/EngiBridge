"""Main-process JobManager and BatchManager supervising concurrent worker processes."""

from __future__ import annotations

import contextlib
import logging
import multiprocessing
import queue as std_queue
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from multiprocessing.synchronize import Event
from pathlib import Path
from typing import Any, Final, Literal

from engibridge.converters.base import Isolation
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.errors import EngiBridgeError, ErrorCode, ErrorPayload
from engibridge.core.executor import ExecutionSpec, run_route
from engibridge.core.formats import CATALOG
from engibridge.core.graph import ConversionGraph, Route
from engibridge.core.output import deliver, resolve_output_dir
from engibridge.settings import Settings

logger = logging.getLogger(__name__)

_COM_ENGINES: Final[frozenset[str]] = frozenset({"app:solidworks", "app:catia", "app:word"})


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_JOB_STATES: Final[frozenset[JobState]] = frozenset(
    {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}
)


@dataclass
class Job:
    id: str
    source_path: Path
    route: Route
    options: dict[str, Any]
    state: JobState
    progress: float = 0.0
    message: str = "排队等待执行"
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    outputs: list[Path] = field(default_factory=list)
    primary_output: Path | None = None
    error: ErrorPayload | None = None
    batch_id: str | None = None


EventCallback = Callable[[str, dict[str, Any]], None]

BatchState = Literal["queued", "running", "completed", "partial", "failed", "cancelled"]
_TERMINAL_BATCH_STATES: Final[frozenset[str]] = frozenset(
    {"completed", "partial", "failed", "cancelled"}
)


@dataclass(frozen=True, slots=True)
class BatchValidationError:
    source_path: str
    error: ErrorPayload


@dataclass
class BatchRecord:
    batch_id: str
    job_ids: list[str]
    errors: list[BatchValidationError]
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    ready: bool = False


@dataclass(frozen=True, slots=True)
class BatchSnapshot:
    batch_id: str
    state: BatchState
    total: int
    completed: int
    succeeded: int
    failed: int
    cancelled: int
    progress: float
    created_at: float
    finished_at: float | None
    jobs: tuple[Job, ...]
    errors: tuple[BatchValidationError, ...]


class _DynamicSlotLimiter:
    """Thread-safe concurrency limiter supporting live max_concurrency updates and cancellation."""

    def __init__(self, limit: int) -> None:
        self._cond = threading.Condition()
        self._limit = max(1, min(4, int(limit)))
        self._active = 0

    @property
    def limit(self) -> int:
        with self._cond:
            return self._limit

    @property
    def active_count(self) -> int:
        with self._cond:
            return self._active

    def set_limit(self, new_limit: int) -> None:
        with self._cond:
            self._limit = max(1, min(4, int(new_limit)))
            self._cond.notify_all()

    def wake_all(self) -> None:
        with self._cond:
            self._cond.notify_all()

    def acquire(self, cancel_ev: Event | None = None) -> bool:
        with self._cond:
            while self._active >= self._limit:
                if cancel_ev is not None and cancel_ev.is_set():
                    return False
                self._cond.wait(timeout=0.05)
            if cancel_ev is not None and cancel_ev.is_set():
                return False
            self._active += 1
            return True

    def release(self) -> None:
        with self._cond:
            self._active = max(0, self._active - 1)
            self._cond.notify_all()


class JobManager:
    MAX_CONCURRENT: Final[int] = 4

    def __init__(
        self,
        settings: Settings,
        *,
        on_event: EventCallback | None = None,
        timeout_s: float = 600.0,
        registry: ConverterRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._on_event = on_event
        self._listeners: list[EventCallback] = []
        self._timeout_s = timeout_s
        self._registry = registry
        self._cached_registry: tuple[bool, ConverterRegistry] | None = None
        self._lock = threading.Lock()
        self._com_lock = threading.Lock()
        self._slots = _DynamicSlotLimiter(settings.max_concurrency)
        self._jobs: dict[str, Job] = {}
        self._cancel_events: dict[str, Event] = {}
        self._processes: dict[str, multiprocessing.process.BaseProcess] = {}
        self._proc_locks: dict[str, threading.Lock] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._shutting_down = False

    def add_event_listener(self, callback: EventCallback) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def update_settings(self, settings: Settings) -> None:
        with self._lock:
            self._settings = settings
        self._slots.set_limit(settings.max_concurrency)

    def _get_settings(self) -> Settings:
        with self._lock:
            return self._settings

    def _get_registry(self, mock: bool) -> ConverterRegistry:
        if self._registry is not None:
            return self._registry
        with self._lock:
            if self._cached_registry is not None and self._cached_registry[0] == mock:
                return self._cached_registry[1]
        discovered = ConverterRegistry.discover(mock=mock)
        with self._lock:
            self._cached_registry = (mock, discovered)
        return discovered

    def _route_needs_com(self, route: Route, mock: bool) -> bool:
        for hop in route.hops:
            if any(req in _COM_ENGINES for req in hop.requires):
                return True
        reg = self._get_registry(mock)
        for hop in route.hops:
            try:
                conv_cls = reg.get(hop.converter_id)
            except KeyError:
                continue
            if conv_cls.isolation == Isolation.COM:
                return True
        return False

    def _acquire_com_lock(self, cancel_ev: Event) -> bool:
        while True:
            if cancel_ev.is_set():
                return False
            if self._com_lock.acquire(timeout=0.05):
                if cancel_ev.is_set():
                    self._com_lock.release()
                    return False
                return True

    def submit(
        self,
        source_path: Path,
        route: Route,
        options: Mapping[str, Any] | None = None,
        *,
        job_id: str | None = None,
        batch_id: str | None = None,
    ) -> Job:
        if not route.available:
            raise EngiBridgeError(
                ErrorCode.ENGINE_MISSING,
                "目标格式所需本机引擎缺失。",
                hint=f"缺失引擎：{', '.join(route.missing_engines)}",
            )
        with self._lock:
            if self._shutting_down:
                raise EngiBridgeError(
                    ErrorCode.INVALID_REQUEST,
                    "应用正在关闭，已停止接收新任务。",
                )
        resolved_id = job_id or uuid.uuid4().hex[:12]
        job = Job(
            id=resolved_id,
            source_path=source_path,
            route=route,
            options=dict(options or {}),
            state=JobState.QUEUED,
            batch_id=batch_id,
        )
        ctx = multiprocessing.get_context("spawn")
        cancel_ev = ctx.Event()
        proc_lock = threading.Lock()
        with self._lock:
            self._jobs[resolved_id] = job
            self._cancel_events[resolved_id] = cancel_ev
            self._proc_locks[resolved_id] = proc_lock

        self._emit("job.created", {"job": job})
        worker_thread = threading.Thread(
            target=self._supervise,
            args=(resolved_id, cancel_ev, proc_lock),
            name=f"job-{resolved_id}",
            daemon=True,
        )
        with self._lock:
            self._threads[resolved_id] = worker_thread
        worker_thread.start()
        return job

    def cancel(self, job_id: str) -> None:
        self.cancel_many([job_id], strict=True, wait_timeout=4.0)

    def cancel_many(
        self,
        job_ids: Sequence[str],
        *,
        strict: bool = False,
        wait_timeout: float = 4.0,
    ) -> None:
        unique_ids = list(dict.fromkeys(job_ids))
        if not unique_ids:
            return

        targets: list[tuple[str, Event | None, threading.Lock | None, threading.Thread | None]] = []
        with self._lock:
            for jid in unique_ids:
                job = self._jobs.get(jid)
                if job is None:
                    if strict:
                        raise EngiBridgeError(ErrorCode.INVALID_REQUEST, f"任务不存在：{jid}")
                    continue
                ev = self._cancel_events.get(jid)
                if ev is not None:
                    ev.set()
                targets.append((jid, ev, self._proc_locks.get(jid), self._threads.get(jid)))

        # Immediately wake any queued jobs waiting on concurrency slots.
        self._slots.wake_all()

        # Give active workers a brief grace window to exit cleanly on cancel_ev.
        grace_deadline = time.monotonic() + 0.5
        while time.monotonic() < grace_deadline:
            alive_any = False
            for _jid, _ev, _plock, thread in targets:
                if thread is not None and thread.is_alive():
                    alive_any = True
                    break
            if not alive_any:
                break
            time.sleep(0.02)

        # Synchronously terminate any still-running child processes under per-job proc_lock
        # so supervisor finally-block proc.close() never races with terminate().
        for jid, _ev, plock, _thread in targets:
            if plock is None:
                continue
            with plock:
                with self._lock:
                    proc = self._processes.get(jid)
                if proc is not None:
                    with contextlib.suppress(ValueError, OSError):
                        if proc.is_alive():
                            proc.terminate()

        # Join worker threads within bounded total timeout so cleanup completes cleanly.
        join_deadline = time.monotonic() + max(0.2, wait_timeout)
        for _jid, _ev, _plock, thread in targets:
            if thread is None:
                continue
            remaining = join_deadline - time.monotonic()
            if remaining <= 0:
                break
            thread.join(timeout=remaining)

    def shutdown_all(self, timeout: float = 5.0) -> None:
        """Cancel and cleanly terminate every queued or running conversion worker."""
        with self._lock:
            self._shutting_down = True
            active_ids = list(
                set(self._processes.keys())
                | set(self._threads.keys())
                | set(self._cancel_events.keys())
            )
        if active_ids:
            self.cancel_many(active_ids, strict=False, wait_timeout=timeout)

        # Final sweep: force-kill any stubborn process still tracked.
        with self._lock:
            rem_items = [
                (jid, self._processes.get(jid), self._proc_locks.get(jid))
                for jid in list(self._processes.keys())
            ]
        for jid, proc, plock in rem_items:
            if proc is None:
                continue
            lock_ctx: contextlib.AbstractContextManager[Any] = (
                plock if plock is not None else contextlib.nullcontext()
            )
            with lock_ctx, contextlib.suppress(ValueError, OSError):
                if proc.is_alive():
                    kill_fn = getattr(proc, "kill", proc.terminate)
                    kill_fn()
                    proc.join(timeout=1.0)
            with self._lock:
                self._processes.pop(jid, None)

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise EngiBridgeError(ErrorCode.INVALID_REQUEST, f"任务不存在：{job_id}")
        return job

    def get_optional(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        with self._lock:
            return list(self._jobs.values())

    def wait_for(self, job_id: str, timeout: float = 30.0) -> Job:
        with self._lock:
            thread = self._threads.get(job_id)
        if thread is not None:
            thread.join(timeout=timeout)
        return self.get(job_id)

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._on_event is not None:
            try:
                self._on_event(event_type, payload)
            except Exception:  # noqa: BLE001
                logger.exception("Event callback error for %s", event_type)
        with self._lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(event_type, payload)
            except Exception:  # noqa: BLE001
                logger.exception("Event listener error for %s", event_type)

    def _supervise(self, job_id: str, cancel_ev: Event, proc_lock: threading.Lock) -> None:
        work_dir = Path(tempfile.gettempdir()) / "EngiBridge" / "jobs" / job_id
        job = self.get(job_id)
        settings = self._get_settings()
        needs_com = self._route_needs_com(job.route, settings.mock)

        com_acquired = False
        slot_acquired = False
        proc: multiprocessing.process.BaseProcess | None = None
        msg_queue: Any = None

        try:
            if needs_com:
                com_acquired = self._acquire_com_lock(cancel_ev)
                if not com_acquired:
                    self._finish_cancelled(job, work_dir)
                    return

            slot_acquired = self._slots.acquire(cancel_ev)
            if not slot_acquired or cancel_ev.is_set():
                self._finish_cancelled(job, work_dir)
                return

            settings = self._get_settings()
            job.state = JobState.RUNNING
            job.progress = 0.05
            job.message = "正在读取源文件并初始化转换进程"
            self._emit("job.progress", {"job": job})

            mp_ctx = multiprocessing.get_context("spawn")
            msg_queue = mp_ctx.Queue()
            spec = ExecutionSpec(
                job_id=job_id,
                source_path=str(job.source_path),
                source_format=job.route.source,
                converter_ids=tuple(h.converter_id for h in job.route.hops),
                work_dir=str(work_dir),
                options=job.options,
                mock=settings.mock,
            )
            proc = mp_ctx.Process(target=run_route, args=(spec, msg_queue, cancel_ev))
            with self._lock:
                self._processes[job_id] = proc
            proc.start()

            deadline = time.monotonic() + self._timeout_s
            cancel_grace_deadline: float | None = None
            used_fallback = False
            done_msg: dict[str, Any] | None = None
            err_msg: dict[str, Any] | None = None

            while True:
                now = time.monotonic()
                if cancel_ev.is_set():
                    if cancel_grace_deadline is None:
                        cancel_grace_deadline = now + 0.5
                    elif now >= cancel_grace_deadline:
                        with proc_lock, contextlib.suppress(ValueError, OSError):
                            if proc.is_alive():
                                proc.terminate()
                        break

                if now > deadline:
                    with proc_lock, contextlib.suppress(ValueError, OSError):
                        if proc.is_alive():
                            proc.terminate()
                    err_msg = {
                        "code": str(ErrorCode.TIMEOUT),
                        "message": f"转换超时（超过 {int(self._timeout_s)} 秒）。",
                        "hint": "请尝试精简模型或直接在对应工程软件中分步导出。",
                        "details": "",
                    }
                    break

                try:
                    msg = msg_queue.get(timeout=0.05)
                except std_queue.Empty:
                    with proc_lock:
                        alive = False
                        with contextlib.suppress(ValueError, OSError):
                            alive = proc.is_alive()
                    if not alive:
                        break
                    continue

                kind = msg.get("t")
                if kind == "progress":
                    raw_val = float(msg.get("v", job.progress))
                    job.progress = max(job.progress, min(0.95, raw_val))
                    job.message = str(msg.get("msg") or job.message)
                    self._emit("job.progress", {"job": job})
                elif kind == "log":
                    self._emit(
                        "job.log",
                        {
                            "job_id": job_id,
                            "level": msg.get("level", "info"),
                            "message": str(msg.get("msg", "")),
                            "ts": time.time(),
                        },
                    )
                elif kind == "fallback":
                    used_fallback = True
                    job.route = msg["route"]
                    job.message = "原生引擎不可用，正在使用内置引擎重试"
                    self._emit("job.progress", {"job": job})
                elif kind == "done":
                    msg["used_fallback"] = used_fallback
                    done_msg = msg
                    break
                elif kind == "error":
                    err_msg = msg
                    break

            with proc_lock, contextlib.suppress(ValueError, OSError):
                proc.join(timeout=3.0)
                if proc.is_alive():
                    proc.terminate()
                    proc.join(timeout=2.0)

            exit_code: int | None = None
            with proc_lock, contextlib.suppress(ValueError, OSError):
                exit_code = proc.exitcode

            if cancel_ev.is_set() or (err_msg and err_msg.get("code") == str(ErrorCode.CANCELLED)):
                self._finish_cancelled(job, work_dir)
            elif err_msg is not None:
                self._finish_failed(job, err_msg, work_dir)
            elif done_msg is not None:
                self._finish_succeeded(job, done_msg, work_dir)
            else:
                self._finish_failed(
                    job,
                    {
                        "code": str(ErrorCode.ENGINE_FAILED),
                        "message": f"转换工作进程异常退出（exit code {exit_code}）。",
                        "hint": "底层转换引擎可能崩溃，请检查源文件是否损坏。",
                        "details": "",
                    },
                    work_dir,
                )
        finally:
            if proc is not None:
                with proc_lock:
                    with contextlib.suppress(Exception):
                        if proc.is_alive():
                            proc.terminate()
                            proc.join(timeout=2.0)
                    with self._lock:
                        self._processes.pop(job_id, None)
                    with contextlib.suppress(ValueError, OSError):
                        proc.close()
            if msg_queue is not None:
                with contextlib.suppress(Exception):
                    msg_queue.close()
                    msg_queue.cancel_join_thread()
            shutil.rmtree(work_dir, ignore_errors=True)
            with self._lock:
                self._processes.pop(job_id, None)
                self._proc_locks.pop(job_id, None)
                self._cancel_events.pop(job_id, None)
                self._threads.pop(job_id, None)
            if slot_acquired:
                self._slots.release()
            if com_acquired:
                self._com_lock.release()

    def _finish_succeeded(self, job: Job, done_msg: dict[str, Any], work_dir: Path) -> None:
        try:
            settings = self._get_settings()
            target_spec = CATALOG.get(job.route.target)
            out_dir = resolve_output_dir(settings)
            files = [Path(p) for p in done_msg.get("files", [])]
            primary = Path(str(done_msg["primary"]))
            job.progress = max(job.progress, 0.96)
            job.message = "正在写入目标目录"
            self._emit("job.progress", {"job": job})
            result = deliver(
                files,
                primary,
                source_stem=job.source_path.stem,
                target=target_spec,
                source_format=job.route.source,
                out_dir=out_dir,
                conflict_policy=settings.conflict_policy,
            )
            job.outputs = list(result.outputs)
            job.primary_output = result.primary
            job.progress = 1.0
            job.state = JobState.SUCCEEDED
            if result.skipped:
                job.message = f"目标文件已存在，已跳过覆盖（{result.primary.name}）"
            else:
                job.message = f"转换完成，已保存至 {out_dir}"
                if done_msg.get("used_fallback"):
                    job.message = f"已改用内置引擎。{job.message}"
            job.finished_at = time.time()
            self._emit("job.succeeded", {"job": job})
        except EngiBridgeError as exc:
            self._finish_failed(job, exc.to_payload().to_dict(), work_dir)

    def _finish_failed(self, job: Job, err_msg: dict[str, Any], _work_dir: Path) -> None:
        code_str = str(err_msg.get("code") or ErrorCode.CONVERSION_FAILED)
        try:
            code = ErrorCode(code_str)
        except ValueError:
            code = ErrorCode.CONVERSION_FAILED
        job.error = ErrorPayload(
            code=code,
            message=str(err_msg.get("message") or "转换失败。"),
            hint=str(err_msg.get("hint") or ""),
            details=str(err_msg.get("details") or ""),
        )
        job.state = JobState.FAILED
        job.message = job.error.message
        job.finished_at = time.time()
        self._emit("job.failed", {"job": job})

    def _finish_cancelled(self, job: Job, _work_dir: Path) -> None:
        job.state = JobState.CANCELLED
        job.message = "已由用户取消转换任务"
        job.finished_at = time.time()
        self._emit("job.cancelled", {"job": job})


class BatchManager:
    """Tracks mixed-format concurrent batches, cancellation, and selective retries."""

    def __init__(
        self,
        job_manager: JobManager,
        *,
        on_event: EventCallback | None = None,
    ) -> None:
        self._jobs = job_manager
        self._on_event = on_event
        self._lock = threading.Lock()
        self._batches: dict[str, BatchRecord] = {}
        self._job_to_batch: dict[str, str] = {}
        self._jobs.add_event_listener(self._on_job_event)

    def create_mixed_batch(
        self,
        items: Sequence[tuple[Path, Route, Mapping[str, Any]]],
        graph: ConversionGraph | None = None,
        *,
        errors: Sequence[BatchValidationError] = (),
    ) -> BatchSnapshot:
        _ = graph
        batch_id = uuid.uuid4().hex[:12]
        planned: list[tuple[str, Path, Route, Mapping[str, Any]]] = [
            (uuid.uuid4().hex[:12], src, route, opts) for src, route, opts in items
        ]
        record = BatchRecord(
            batch_id=batch_id,
            job_ids=[jid for jid, _, _, _ in planned],
            errors=list(errors),
            created_at=time.time(),
            finished_at=None,
            ready=False,
        )
        with self._lock:
            self._batches[batch_id] = record
            for jid, _, _, _ in planned:
                self._job_to_batch[jid] = batch_id

        for jid, src_path, route, opts in planned:
            try:
                self._jobs.submit(src_path, route, opts, job_id=jid, batch_id=batch_id)
            except EngiBridgeError as exc:
                with self._lock:
                    if jid in record.job_ids:
                        record.job_ids.remove(jid)
                    self._job_to_batch.pop(jid, None)
                    record.errors.append(
                        BatchValidationError(
                            source_path=str(src_path),
                            error=exc.to_payload(),
                        )
                    )

        with self._lock:
            record.ready = True

        snapshot = self._snapshot_batch(batch_id)
        self._emit("batch.updated", {"batch": snapshot})
        return snapshot

    def get_batch(self, batch_id: str) -> BatchSnapshot:
        return self._snapshot_batch(batch_id)

    def list_batches(self) -> list[BatchSnapshot]:
        with self._lock:
            ids = list(self._batches.keys())
        return [self._snapshot_batch(bid) for bid in ids]

    def cancel_batch(self, batch_id: str) -> BatchSnapshot:
        with self._lock:
            record = self._batches.get(batch_id)
            if record is None:
                raise EngiBridgeError(ErrorCode.INVALID_REQUEST, f"批次不存在：{batch_id}")
            job_ids = list(record.job_ids)

        active_ids: list[str] = []
        for jid in job_ids:
            job = self._jobs.get_optional(jid)
            if job is not None and job.state not in TERMINAL_JOB_STATES:
                active_ids.append(jid)

        if active_ids:
            self._jobs.cancel_many(active_ids, strict=False, wait_timeout=5.0)

        snapshot = self._snapshot_batch(batch_id)
        self._emit("batch.updated", {"batch": snapshot})
        return snapshot

    def retry_batch_failed(
        self,
        batch_id: str,
        graph: ConversionGraph | None = None,
    ) -> BatchSnapshot:
        with self._lock:
            record = self._batches.get(batch_id)
            if record is None:
                raise EngiBridgeError(ErrorCode.INVALID_REQUEST, f"批次不存在：{batch_id}")
            job_ids = list(record.job_ids)

        retry_targets: list[tuple[int, Job]] = []
        for idx, jid in enumerate(job_ids):
            job = self._jobs.get_optional(jid)
            if job is not None and job.state in {JobState.FAILED, JobState.CANCELLED}:
                retry_targets.append((idx, job))

        if not retry_targets:
            return self._snapshot_batch(batch_id)

        planned_retries: list[tuple[int, str, str, Path, Route, dict[str, Any]]] = []
        for idx, old_job in retry_targets:
            route = old_job.route
            if graph is not None:
                resolved = graph.find_route(old_job.route.source, old_job.route.target)
                if resolved is not None:
                    route = resolved
            new_jid = uuid.uuid4().hex[:12]
            planned_retries.append(
                (idx, old_job.id, new_jid, old_job.source_path, route, dict(old_job.options))
            )

        with self._lock:
            record.ready = False
            record.finished_at = None
            for idx, _old_jid, new_jid, _src, _route, _opts in planned_retries:
                record.job_ids[idx] = new_jid
                self._job_to_batch[new_jid] = batch_id

        try:
            for idx, old_jid, new_jid, src_path, route, opts in planned_retries:
                try:
                    self._jobs.submit(src_path, route, opts, job_id=new_jid, batch_id=batch_id)
                except EngiBridgeError:
                    with self._lock:
                        record.job_ids[idx] = old_jid
                        self._job_to_batch.pop(new_jid, None)
                    raise
        finally:
            with self._lock:
                record.ready = True

        snapshot = self._snapshot_batch(batch_id)
        self._emit("batch.updated", {"batch": snapshot})
        return snapshot

    def wait_for_batch(self, batch_id: str, timeout: float = 60.0) -> BatchSnapshot:
        with self._lock:
            record = self._batches.get(batch_id)
            if record is None:
                raise EngiBridgeError(ErrorCode.INVALID_REQUEST, f"批次不存在：{batch_id}")
            job_ids = list(record.job_ids)

        deadline = time.monotonic() + timeout
        for jid in job_ids:
            remaining = max(0.05, deadline - time.monotonic())
            self._jobs.wait_for(jid, timeout=remaining)
        return self._snapshot_batch(batch_id)

    def _on_job_event(self, event_type: str, payload: dict[str, Any]) -> None:
        if event_type not in {"job.progress", "job.succeeded", "job.failed", "job.cancelled"}:
            return
        job = payload.get("job")
        if not isinstance(job, Job):
            return
        with self._lock:
            batch_id = self._job_to_batch.get(job.id)
            if batch_id is None:
                return
            record = self._batches.get(batch_id)
            if record is None or not record.ready:
                return
        snapshot = self._snapshot_batch(batch_id)
        self._emit("batch.updated", {"batch": snapshot})

    def _snapshot_batch(self, batch_id: str) -> BatchSnapshot:
        with self._lock:
            record = self._batches.get(batch_id)
            if record is None:
                raise EngiBridgeError(ErrorCode.INVALID_REQUEST, f"批次不存在：{batch_id}")
            job_ids = list(record.job_ids)
            errors = tuple(record.errors)
            created_at = record.created_at

        jobs = tuple(job for jid in job_ids if (job := self._jobs.get_optional(jid)) is not None)
        err_count = len(errors)
        total = len(jobs) + err_count
        succeeded = sum(1 for j in jobs if j.state == JobState.SUCCEEDED)
        failed_jobs = sum(1 for j in jobs if j.state == JobState.FAILED)
        failed = failed_jobs + err_count
        cancelled = sum(1 for j in jobs if j.state == JobState.CANCELLED)
        running = sum(1 for j in jobs if j.state == JobState.RUNNING)
        queued = sum(1 for j in jobs if j.state == JobState.QUEUED)
        completed = succeeded + failed + cancelled

        if total == 0:
            progress = 1.0
        else:
            acc = float(err_count)
            for j in jobs:
                if j.state in TERMINAL_JOB_STATES:
                    acc += 1.0
                else:
                    acc += max(0.0, min(1.0, float(j.progress)))
            progress = round(min(1.0, acc / total), 4)

        state: BatchState
        if running > 0:
            state = "running"
        elif queued > 0:
            state = "running" if (succeeded + failed_jobs + cancelled) > 0 else "queued"
        elif total == 0 or succeeded == total:
            state = "completed"
        elif cancelled == total:
            state = "cancelled"
        elif failed == total:
            state = "failed"
        elif succeeded > 0:
            state = "partial"
        elif cancelled > 0:
            state = "cancelled"
        else:
            state = "failed"

        with self._lock:
            rec = self._batches[batch_id]
            if state in _TERMINAL_BATCH_STATES:
                if rec.finished_at is None:
                    rec.finished_at = time.time()
            else:
                rec.finished_at = None
            finished_at = rec.finished_at

        return BatchSnapshot(
            batch_id=batch_id,
            state=state,
            total=total,
            completed=completed,
            succeeded=succeeded,
            failed=failed,
            cancelled=cancelled,
            progress=progress,
            created_at=created_at,
            finished_at=finished_at,
            jobs=jobs,
            errors=errors,
        )

    def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._on_event is not None:
            try:
                self._on_event(event_type, payload)
            except Exception:  # noqa: BLE001
                logger.exception("Batch event callback error for %s", event_type)


__all__ = [
    "BatchManager",
    "BatchRecord",
    "BatchSnapshot",
    "BatchState",
    "BatchValidationError",
    "EventCallback",
    "Job",
    "JobManager",
    "JobState",
    "TERMINAL_JOB_STATES",
]
