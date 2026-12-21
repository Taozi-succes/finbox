"""统一 API 响应信封与业务异常体系。"""

from contextvars import ContextVar
from typing import Any

from pydantic import BaseModel, Field

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="")


def get_request_id() -> str:
    return request_id_ctx.get()


class ApiResponse[T](BaseModel):
    """统一接口响应结构。"""

    code: str = "OK"
    message: str = "success"
    data: T | None = None
    request_id: str = Field(default_factory=get_request_id)


def ok[T](data: T | None = None, message: str = "success") -> ApiResponse[T]:
    return ApiResponse(code="OK", message=message, data=data, request_id=get_request_id())


class AppException(Exception):
    """业务异常基类。"""

    status_code: int = 400
    error_code: str = "BAD_REQUEST"

    def __init__(
        self,
        message: str,
        *,
        error_code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if error_code is not None:
            self.error_code = error_code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}


class ValidationAppError(AppException):
    status_code = 422
    error_code = "VALIDATION_ERROR"


class NotFoundAppError(AppException):
    status_code = 404
    error_code = "NOT_FOUND"


class ConflictAppError(AppException):
    status_code = 409
    error_code = "CONFLICT"


class ForbiddenAppError(AppException):
    status_code = 403
    error_code = "FORBIDDEN"


class AccountingInvariantError(AppException):
    """违反会计核算恒等式或不可变原则时抛出。"""

    status_code = 409
    error_code = "ACCOUNTING_INVARIANT_VIOLATION"
