"""Application-specific exceptions and consistent API error responses."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    """Expected business error that should be safe to return to API clients."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)

        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def _request_id(
    request: Request,
) -> str | None:
    """Return the request ID attached by request middleware."""

    return getattr(
        request.state,
        "request_id",
        None,
    )


def _json_safe(
    value: Any,
) -> Any:
    """Convert arbitrary API error details into JSON-safe values.

    Pydantic validation errors can include Python exception objects
    inside the ``ctx`` dictionary.

    Example:

        {
            "ctx": {
                "error": ValueError("Field cannot be null")
            }
        }

    ``JSONResponse`` uses the standard JSON encoder and cannot
    serialize a raw ``ValueError`` object.

    FastAPI's ``jsonable_encoder`` already knows how to serialize
    normal API values such as datetime, date, Decimal and enums.

    The custom Exception encoder additionally converts exception
    objects to their safe human-readable string representation.

    This keeps the existing Ampec Register API error structure while
    preventing valid 422 validation responses from becoming 500
    errors during response serialization.
    """

    return jsonable_encoder(
        value,
        custom_encoder={
            Exception: lambda exc: str(exc),
        },
    )


def register_exception_handlers(
    app: FastAPI,
) -> None:
    """Register the application's consistent JSON error handlers."""

    @app.exception_handler(
        AppError
    )
    async def handle_app_error(
        request: Request,
        exc: AppError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": _json_safe(
                        exc.details
                    ),
                },
                "request_id": _request_id(
                    request
                ),
            },
        )

    @app.exception_handler(
        RequestValidationError
    )
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        """Return validation failures using the normal API envelope.

        Important:

        ``exc.errors()`` may contain non-JSON-serializable exception
        objects inside ``ctx``.

        Those values are sanitized before constructing JSONResponse so
        client input errors remain proper HTTP 422 responses instead of
        accidentally becoming HTTP 500 responses.
        """

        validation_details = (
            _json_safe(
                exc.errors()
            )
        )

        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": (
                        "Request validation failed"
                    ),
                    "details": (
                        validation_details
                    ),
                },
                "request_id": _request_id(
                    request
                ),
            },
        )

    @app.exception_handler(
        StarletteHTTPException
    )
    async def handle_http_error(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": "http_error",
                    "message": str(
                        exc.detail
                    ),
                    "details": None,
                },
                "request_id": _request_id(
                    request
                ),
            },
        )