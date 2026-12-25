from typing import Any, Optional


class ServiceError(Exception):
    """A business-rule failure. REST maps it to an HTTP error, MCP to a tool error.

    `code` is stable and machine-readable; `message` is written so an agent can
    explain it to the user or decide what to ask next.
    """

    STATUS = {
        "UNAUTHORIZED": 401,
        "NOT_FOUND": 404,
        "CONFIRMATION_NOT_FOUND": 404,
        "EMAIL_TAKEN": 409,
        "CART_CHANGED": 409,
        "CONFIRMATION_USED": 409,
        "CONFIRMATION_EXPIRED": 409,
        "CANNOT_CANCEL": 409,
        "REVIEW_NOT_ALLOWED": 409,
        "ALREADY_REVIEWED": 409,
        "CHAT_LIMIT": 429,
        "CHAT_UNAVAILABLE": 503,
        "TOO_MANY_STREAMS": 429,
    }

    def __init__(self, code: str, message: str, details: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    @property
    def http_status(self) -> int:
        return self.STATUS.get(self.code, 422)

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}
