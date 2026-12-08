"""Application errors with a consistent HTTP response shape."""

from typing import Any


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details if details is not None else {}


class BadRequest(AppError):
    def __init__(
        self,
        message: str = "The request is invalid.",
        details: dict[str, Any] | list[dict[str, Any]] | None = None,
        code: str = "bad_request",
    ) -> None:
        super().__init__(400, code, message, details)


class NotFound(AppError):
    def __init__(self, message: str = "Campaign not found.") -> None:
        super().__init__(404, "not_found", message)


class PayloadTooLarge(AppError):
    def __init__(self, message: str = "The uploaded file exceeds the 10 MB limit.") -> None:
        super().__init__(413, "payload_too_large", message)


class UnsupportedMedia(AppError):
    def __init__(self, message: str = "The uploaded file must be a CSV.") -> None:
        super().__init__(415, "unsupported_media_type", message)
