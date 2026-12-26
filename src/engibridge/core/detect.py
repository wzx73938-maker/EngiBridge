"""Format detector using extension matching plus 4 KB magic-byte sniffing."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from engibridge.core.errors import EngiBridgeError, ErrorCode
from engibridge.core.formats import CATALOG, FormatCatalog

HEAD_BYTES = 4096


@dataclass(frozen=True, slots=True)
class Detection:
    format_id: str | None
    confidence: float
    method: Literal["magic", "extension", "heuristic", "none"]
    candidates: tuple[str, ...]
    notes: str = ""


def detect(path: Path, *, catalog: FormatCatalog = CATALOG) -> Detection:
    if not path.exists():
        raise EngiBridgeError(
            ErrorCode.FILE_NOT_FOUND,
            f"文件不存在：{path.name}",
            hint="请确认文件未被移动或删除。",
        )
    if not path.is_file():
        raise EngiBridgeError(
            ErrorCode.INVALID_REQUEST,
            "仅支持拖入单个工程文件，不支持文件夹。",
            hint="请拖入具体工程文件。",
        )

    try:
        with path.open("rb") as fh:
            head = fh.read(HEAD_BYTES)
    except PermissionError as exc:
        raise EngiBridgeError(
            ErrorCode.PERMISSION_DENIED,
            f"无权限读取文件：{path.name}",
            hint="请检查文件是否被其他软件独占打开。",
            details=str(exc),
        ) from exc
    except OSError as exc:
        raise EngiBridgeError(
            ErrorCode.FILE_NOT_FOUND,
            f"无法读取文件：{path.name}",
            details=str(exc),
        ) from exc

    ext = path.suffix.lower()
    ext_matches = catalog.by_extension(ext) if ext else ()
    candidate_ids = tuple(spec.id for spec in ext_matches)

    # 1. Sniff among extension-matched candidates first (disambiguates .mat / .msh)
    if ext_matches:
        scored = [(spec.sniff(head, path), spec) for spec in ext_matches if spec.sniff is not None]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        if scored and scored[0][0] > 0.0:
            score, best = scored[0]
            method: Literal["magic", "heuristic"] = "magic" if score >= 0.9 else "heuristic"
            return Detection(
                format_id=best.id,
                confidence=round(score, 2),
                method=method,
                candidates=candidate_ids,
                notes=f"通过文件头特征识别为 {best.label}",
            )
        # No magic sniffer matched; fall back to sole extension match or first candidate
        best = ext_matches[0]
        confidence = 0.85 if len(ext_matches) == 1 else 0.65
        return Detection(
            format_id=best.id,
            confidence=confidence,
            method="extension",
            candidates=candidate_ids,
            notes=f"通过扩展名 {ext.upper()} 匹配为 {best.label}",
        )

    # 2. Extension unknown or missing: sniff across all public formats
    global_scored = [
        (spec.sniff(head, path), spec)
        for spec in catalog.public_formats()
        if spec.sniff is not None
    ]
    global_scored.sort(key=lambda pair: pair[0], reverse=True)
    if global_scored and global_scored[0][0] >= 0.9:
        score, best = global_scored[0]
        return Detection(
            format_id=best.id,
            confidence=round(score, 2),
            method="magic",
            candidates=(best.id,),
            notes=f"无标准扩展名，通过文件头魔数识别为 {best.label}",
        )

    return Detection(
        format_id=None,
        confidence=0.0,
        method="none",
        candidates=(),
        notes="未匹配已知工程格式扩展名或文件头魔数",
    )
