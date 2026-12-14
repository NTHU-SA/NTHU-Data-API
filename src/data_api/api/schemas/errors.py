"""Reusable public error responses."""

from typing import Any

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    detail: str


class ValidationIssue(BaseModel):
    loc: list[str | int]
    msg: str
    type: str
    input: Any = None
    ctx: dict[str, Any] | None = None


class ValidationErrorResponse(BaseModel):
    detail: str | list[ValidationIssue]


VALIDATION_ERROR_RESPONSES = {
    422: {
        "model": ValidationErrorResponse,
        "description": "Invalid request parameter, body, or regular expression",
        # FastAPI can omit the model-derived content on some platforms.
        "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/ValidationErrorResponse"}}
        },
    },
}


LIVE_ERROR_RESPONSES = {
    500: {"model": ErrorResponse, "description": "Unexpected internal error"},
    502: {"model": ErrorResponse, "description": "Upstream unavailable or invalid response"},
    504: {"model": ErrorResponse, "description": "Upstream request timed out"},
}

OPTIONAL_LIVE_ERROR_RESPONSES = {
    **LIVE_ERROR_RESPONSES,
    503: {
        "model": ErrorResponse,
        "description": "Optional live integration is disabled or not configured",
    },
}
