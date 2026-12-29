"""Shared HTTP error handling without importing feature routers."""

from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def private_validation[**P, R](detail: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Replace validation details that could echo credentials from the request body."""

    def mark(endpoint: Callable[P, R]) -> Callable[P, R]:
        endpoint.__dict__["_private_validation_detail"] = detail
        return endpoint

    return mark


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = getattr(request.scope.get("endpoint"), "_private_validation_detail", None)
        if detail is not None:
            return JSONResponse({"detail": detail}, status_code=422)
        return await request_validation_exception_handler(request, exc)
