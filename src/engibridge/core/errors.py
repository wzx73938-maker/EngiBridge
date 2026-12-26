"""Unified structured error codes and exception class."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ErrorCode(StrEnum):
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    DETECTION_FAILED = "DETECTION_FAILED"
    NO_ROUTE = "NO_ROUTE"
    ENGINE_MISSING = "ENGINE_MISSING"
    ENGINE_FAILED = "ENGINE_FAILED"
    CONVERSION_FAILED = "CONVERSION_FAILED"
    FILE_NOT_FOUND = "FILE_NOT_FOUND"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    OUTPUT_WRITE_FAILED = "OUTPUT_WRITE_FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"
    INVALID_REQUEST = "INVALID_REQUEST"
    INTERNAL = "INTERNAL"


HTTP_STATUS_MAP: dict[ErrorCode, int] = {
    ErrorCode.INVALID_REQUEST: 400,
    ErrorCode.UNSUPPORTED_FORMAT: 400,
    ErrorCode.DETECTION_FAILED: 400,
    ErrorCode.NO_ROUTE: 400,
    ErrorCode.PERMISSION_DENIED: 403,
    ErrorCode.FILE_NOT_FOUND: 404,
    ErrorCode.ENGINE_MISSING: 409,
    ErrorCode.FILE_TOO_LARGE: 413,
    ErrorCode.TIMEOUT: 504,
}


@dataclass(frozen=True, slots=True)
class ErrorPayload:
    code: ErrorCode
    message: str
    hint: str = ""
    details: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "code": str(self.code),
            "message": self.message,
            "hint": self.hint,
            "details": self.details,
        }


class EngiBridgeError(Exception):
    """Domain exception carrying machine code and Chinese user guidance."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        hint: str = "",
        details: str = "",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.details = details

    @property
    def http_status(self) -> int:
        return HTTP_STATUS_MAP.get(self.code, 500)

    def to_payload(self) -> ErrorPayload:
        return ErrorPayload(
            code=self.code,
            message=self.message,
            hint=self.hint,
            details=self.details,
        )
