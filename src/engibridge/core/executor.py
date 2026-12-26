"""Worker-process route executor (runs in spawned subprocess for isolation)."""

from __future__ import annotations

import traceback
from collections.abc import Mapping
from dataclasses import dataclass, replace
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Event
from pathlib import Path
from typing import Any, Literal

from engibridge.converters.base import Artifact, Isolation
from engibridge.converters.registry import ConverterRegistry
from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.graph import ConversionGraph
from engibridge.engines.base import EngineRegistry
from engibridge.engines.python_libs import PYTHON_LIB_PROBES


@dataclass(frozen=True, slots=True)
class ExecutionSpec:
    job_id: str
    source_path: str
    source_format: str
    converter_ids: tuple[str, ...]
    work_dir: str
    options: dict[str, Any]
    mock: bool = False


class _WorkerContext:
    def __init__(
        self,
        *,
        job_id: str,
        work_dir: Path,
        options: Mapping[str, Any],
        source_stem: str,
        queue: Queue[dict[str, Any]],
        cancel_event: Event,
        progress_base: float,
        progress_span: float,
    ) -> None:
        self.job_id = job_id
        self.work_dir = work_dir
        self.options = options
        self.source_stem = source_stem
        self._queue = queue
        self._cancel = cancel_event
        self._base = progress_base
        self._span = progress_span

    def report(self, fraction: float, message: str = "") -> None:
        clamped = max(0.0, min(1.0, float(fraction)))
        overall = min(0.99, self._base + clamped * self._span)
        self._queue.put({"t": "progress", "v": round(overall, 4), "msg": message})

    def log(
        self,
        level: Literal["debug", "info", "warning", "error"],
        message: str,
    ) -> None:
        self._queue.put({"t": "log", "level": level, "msg": message})

    def check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise EngiBridgeError(ErrorCode.CANCELLED, "任务已取消。")

    def output_path(self, suffix: str) -> Path:
        norm = suffix if suffix.startswith(".") else f".{suffix}"
        return self.work_dir / f"{self.source_stem}{norm}"


def run_route(
    spec: ExecutionSpec,
    queue: Queue[dict[str, Any]],
    cancel_event: Event,
) -> None:
    """Subprocess entry point executing all hops of a conversion route sequentially."""
    com_initialized = False
    try:
        registry = ConverterRegistry.discover(mock=spec.mock)
        converters = [registry.get(cid)() for cid in spec.converter_ids]
        needs_com = any(c.isolation == Isolation.COM for c in converters)

        if needs_com:
            try:
                import pythoncom  # type: ignore[import-untyped]

                pythoncom.CoInitialize()
                com_initialized = True
            except ImportError:
                pass

        src_path = Path(spec.source_path)
        source_stem = src_path.stem
        root_work = Path(spec.work_dir)
        root_work.mkdir(parents=True, exist_ok=True)

        weights = [
            0.5 if (c.source.startswith("@") or c.target.startswith("@")) else 1.0
            for c in converters
        ]
        total_w = sum(weights) or 1.0
        artifact = Artifact.file(spec.source_format, src_path)
        warnings: list[str] = []

        cursor = 0.0
        for idx, (conv, w) in enumerate(zip(converters, weights, strict=True)):
            if cancel_event.is_set():
                raise EngiBridgeError(ErrorCode.CANCELLED, "任务已取消。")
            hop_dir = root_work / f"hop_{idx:02d}"
            hop_dir.mkdir(parents=True, exist_ok=True)
            span = w / total_w

            opts: dict[str, Any] = dict(spec.options)
            if conv.options_model is not None:
                validated = conv.options_model.model_validate(spec.options)
                opts.update(validated.model_dump())

            ctx = _WorkerContext(
                job_id=spec.job_id,
                work_dir=hop_dir,
                options=opts,
                source_stem=source_stem,
                queue=queue,
                cancel_event=cancel_event,
                progress_base=cursor,
                progress_span=span,
            )
            queue.put(
                {
                    "t": "progress",
                    "v": round(min(0.97, cursor + 0.02 * span), 4),
                    "msg": f"阶段 {idx + 1}/{len(converters)}：{conv.source} → {conv.target}",
                }
            )
            ctx.log(
                "info",
                f"执行第 {idx + 1}/{len(converters)} 跳：{conv.id} ({conv.source} → {conv.target})",
            )
            try:
                artifact = conv.convert(artifact, ctx)
                conv.validate_output(artifact)
            except EngiBridgeError as exc:
                # Retry only a failed first external hop. No external edge is usable on retry.
                if (
                    idx
                    or not {"app:freecad", "app:word"}.intersection(conv.requires)
                    or exc.code
                    not in {
                        ErrorCode.ENGINE_MISSING,
                        ErrorCode.ENGINE_FAILED,
                        ErrorCode.CONVERSION_FAILED,
                    }
                ):
                    raise
                ctx.check_cancelled()
                engines = EngineRegistry(PYTHON_LIB_PROBES).refresh()
                fallback = ConversionGraph(registry.all(), engines).find_route(
                    spec.source_format, converters[-1].target
                )
                if fallback is None or not fallback.available:
                    raise
                ctx.log("warning", f"{exc.message} 正在切换至内置引擎。")
                queue.put({"t": "fallback", "route": fallback})
                retry = replace(
                    spec,
                    converter_ids=tuple(h.converter_id for h in fallback.hops),
                    work_dir=str(root_work / "offline"),
                )
                run_route(retry, queue, cancel_event)
                return
            if conv.loss_note:
                warnings.append(conv.loss_note)
            cursor += span
            queue.put(
                {
                    "t": "progress",
                    "v": round(min(0.98, cursor), 4),
                    "msg": f"已完成 {conv.source} → {conv.target}",
                }
            )

        if artifact.path is None:
            raise EngiBridgeError(
                ErrorCode.INTERNAL,
                "转换结束但未产生文件输出产物。",
            )
        all_files = [str(artifact.path), *(str(p) for p in artifact.extra_files)]
        queue.put(
            {
                "t": "done",
                "files": all_files,
                "primary": str(artifact.path),
                "warnings": warnings,
            }
        )
    except EngiBridgeError as exc:
        queue.put(
            {
                "t": "error",
                "code": str(exc.code),
                "message": exc.message,
                "hint": exc.hint,
                "details": exc.details,
            }
        )
    except SystemExit as exc:
        queue.put(
            {
                "t": "error",
                "code": str(ErrorCode.CONVERSION_FAILED),
                "message": "底层解析器遇到无法处理的损坏文件或异常退出。",
                "hint": "请确认源文件完整无损且扩展名与实际格式一致。",
                "details": f"SystemExit({exc.code})",
            }
        )
    except Exception as exc:  # noqa: BLE001 - isolate worker exceptions
        queue.put(
            {
                "t": "error",
                "code": str(ErrorCode.CONVERSION_FAILED),
                "message": f"转换执行失败：{exc}",
                "hint": "请检查源文件完整性或查看技术详情。",
                "details": traceback.format_exc()[-2000:],
            }
        )
    finally:
        if com_initialized:
            try:
                import pythoncom

                pythoncom.CoUninitialize()
            except Exception:  # noqa: BLE001
                pass
