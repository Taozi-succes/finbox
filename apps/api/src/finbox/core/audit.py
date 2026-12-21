"""不可变操作审计日志写入辅助函数。"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.responses import get_request_id
from finbox.models.audit import AuditLog


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)


async def record_audit(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID | None,
    book_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID,
    before_data: dict[str, Any] | None = None,
    after_data: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """在当前数据库事务内追加一条审计日志。"""
    entry = AuditLog(
        tenant_id=tenant_id,
        book_id=book_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        before_data=_json_safe(before_data) if before_data is not None else None,
        after_data=_json_safe(after_data) if after_data is not None else None,
        ip_address=ip_address,
        request_id=get_request_id() or None,
    )
    db.add(entry)
    await db.flush()
    return entry
