"""写操作强幂等执行引擎（基于 Idempotency-Key 与请求体 SHA-256 指纹）。"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.responses import ConflictAppError
from finbox.core.scope import bypass_scope
from finbox.models.auth import IdempotencyRecord

IDEMPOTENCY_TTL_HOURS = 24


def compute_request_hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def execute_idempotent(
    db: AsyncSession,
    *,
    scope_key: str,
    idempotency_key: str | None,
    method: str,
    path: str,
    payload: Any,
    handler: Callable[[], Awaitable[tuple[int, dict[str, Any]]]],
) -> tuple[int, dict[str, Any], bool]:
    """执行幂等写操作，返回 (status_code, response_body, is_replayed)。"""
    cleaned_key = idempotency_key.strip() if idempotency_key else ""
    if not cleaned_key:
        status_code, body = await handler()
        return status_code, body, False

    if len(cleaned_key) > 128:
        raise ConflictAppError("Idempotency-Key 长度不能超过 128 字符")

    request_hash = compute_request_hash(payload)
    now_utc = datetime.now(UTC)
    lock_key = f"finbox:idem:{scope_key}:{method.upper()}:{path}:{cleaned_key}"

    # 事务级咨询锁串行化同幂等键并发请求，避免 SELECT 与 INSERT 间竞态冲突
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": lock_key},
    )

    with bypass_scope():
        existing = (
            await db.execute(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.scope_key == scope_key,
                    IdempotencyRecord.idempotency_key == cleaned_key,
                    IdempotencyRecord.method == method.upper(),
                    IdempotencyRecord.path == path,
                )
            )
        ).scalar_one_or_none()

    if existing is not None:
        if existing.expires_at <= now_utc:
            await db.delete(existing)
            await db.flush()
        elif existing.request_hash != request_hash:
            raise ConflictAppError(
                "幂等键已绑定其他请求内容，请更换 Idempotency-Key",
                error_code="IDEMPOTENCY_CONFLICT",
            )
        else:
            return existing.response_status, existing.response_body, True

    status_code, body = await handler()
    record = IdempotencyRecord(
        scope_key=scope_key,
        idempotency_key=cleaned_key,
        method=method.upper(),
        path=path,
        request_hash=request_hash,
        response_status=status_code,
        response_body=body,
        expires_at=now_utc + timedelta(hours=IDEMPOTENCY_TTL_HOURS),
    )
    db.add(record)
    await db.flush()
    return status_code, body, False
