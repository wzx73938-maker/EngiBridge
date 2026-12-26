"""Converter plugin base interface, Artifact, Fidelity, and ConversionContext contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar, Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from engibridge.core.errors import EngiBridgeError, ErrorCode

CadQuality = Literal["draft", "standard", "high"]


class ConversionOptions(BaseModel):
    """Shared optional conversion parameters passed across hops."""

    model_config = ConfigDict(extra="allow")

    cad_quality: CadQuality = "standard"
    stl_ascii: bool = False


class Fidelity(StrEnum):
    LOSSLESS = "lossless"
    METADATA_LOSS = "metadata_loss"
    STRUCTURE_LOSS = "structure_loss"
    APPROXIMATE = "approximate"
    RASTERIZE = "rasterize"


FIDELITY_COST: Final[dict[Fidelity, float]] = {
    Fidelity.LOSSLESS: 1.0,
    Fidelity.METADATA_LOSS: 3.0,
    Fidelity.STRUCTURE_LOSS: 5.0,
    Fidelity.APPROXIMATE: 10.0,
    Fidelity.RASTERIZE: 20.0,
}

FIDELITY_RANK: Final[dict[Fidelity, int]] = {
    Fidelity.LOSSLESS: 0,
    Fidelity.METADATA_LOSS: 1,
    Fidelity.STRUCTURE_LOSS: 2,
    Fidelity.APPROXIMATE: 3,
    Fidelity.RASTERIZE: 4,
}


class Isolation(StrEnum):
    PROCESS = "process"
    COM = "com"


@dataclass(frozen=True, slots=True)
class Artifact:
    format_id: str
    path: Path | None = None
    payload: Any = None
    extra_files: tuple[Path, ...] = ()
    meta: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def file(
        cls,
        format_id: str,
        path: Path,
        *,
        extra_files: tuple[Path, ...] = (),
        **meta: Any,
    ) -> Artifact:
        return cls(format_id=format_id, path=path, extra_files=extra_files, meta=meta)

    @classmethod
    def memory(cls, format_id: str, payload: Any, **meta: Any) -> Artifact:
        return cls(format_id=format_id, payload=payload, meta=meta)


class ConversionContext(Protocol):
    job_id: str
    work_dir: Path
    options: Mapping[str, Any]
    source_stem: str

    def report(self, fraction: float, message: str = "") -> None: ...

    def log(
        self,
        level: Literal["debug", "info", "warning", "error"],
        message: str,
    ) -> None: ...

    def check_cancelled(self) -> None: ...

    def output_path(self, suffix: str) -> Path: ...


class BaseConverter(ABC):
    id: ClassVar[str]
    source: ClassVar[str]
    target: ClassVar[str]
    fidelity: ClassVar[Fidelity] = Fidelity.LOSSLESS
    cost_bias: ClassVar[float] = 0.0
    requires: ClassVar[tuple[str, ...]] = ()
    loss_note: ClassVar[str] = ""
    isolation: ClassVar[Isolation] = Isolation.PROCESS
    options_model: ClassVar[type[BaseModel] | None] = None
    timeout_s: ClassVar[float] = 600.0

    @abstractmethod
    def convert(self, src: Artifact, ctx: ConversionContext) -> Artifact:
        """Execute a single conversion hop."""

    def validate_output(self, out: Artifact) -> None:
        if out.format_id.startswith("@"):
            if out.payload is None:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    f"转换器 {self.id} 未产生有效的内存数据对象。",
                )
            return
        if out.path is None or not out.path.is_file() or out.path.stat().st_size == 0:
            raise EngiBridgeError(
                ErrorCode.CONVERSION_FAILED,
                f"转换器 {self.id} 未生成有效的输出文件。",
            )
        for extra in out.extra_files:
            if not extra.is_file() or extra.stat().st_size == 0:
                raise EngiBridgeError(
                    ErrorCode.CONVERSION_FAILED,
                    f"转换器 {self.id} 未生成有效的附属输出文件：{extra.name}。",
                )
