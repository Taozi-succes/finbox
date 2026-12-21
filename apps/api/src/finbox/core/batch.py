"""统一批量动作执行框架（基于 SAVEPOINT 隔离单条失败并输出逐条报告）。"""

import uuid
from collections.abc import Awaitable, Callable, Sequence

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.responses import AppException, ValidationAppError

MAX_BATCH_SIZE = 200


class BatchItemResult(BaseModel):
    item_id: str
    label: str | None = None
    success: bool
    error_code: str | None = None
    message: str | None = None


class BatchActionResult(BaseModel):
    action: str
    total: int
    succeeded: int
    failed: int
    results: list[BatchItemResult]


async def run_batch_action(
    db: AsyncSession,
    *,
    action: str,
    item_ids: Sequence[uuid.UUID],
    handler: Callable[[uuid.UUID], Awaitable[str | None]],
) -> BatchActionResult:
    """按序在独立 SAVEPOINT 内执行批量项，返回逐条成功/失败明细。"""
    unique_ids = list(dict.fromkeys(item_ids))
    if not unique_ids:
        raise ValidationAppError("请至少选择一条记录", error_code="BATCH_EMPTY")
    if len(unique_ids) > MAX_BATCH_SIZE:
        raise ValidationAppError(
            f"单次批量操作最多支持 {MAX_BATCH_SIZE} 条记录",
            error_code="BATCH_LIMIT_EXCEEDED",
        )

    results: list[BatchItemResult] = []
    succeeded = 0
    failed = 0

    for item_id in unique_ids:
        try:
            async with db.begin_nested():
                label = await handler(item_id)
            succeeded += 1
            results.append(
                BatchItemResult(
                    item_id=str(item_id),
                    label=label,
                    success=True,
                )
            )
        except AppException as exc:
            failed += 1
            results.append(
                BatchItemResult(
                    item_id=str(item_id),
                    success=False,
                    error_code=exc.error_code,
                    message=exc.message,
                )
            )

    return BatchActionResult(
        action=action,
        total=len(unique_ids),
        succeeded=succeeded,
        failed=failed,
        results=results,
    )
