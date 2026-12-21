"""Idempotency-Key 写操作幂等重放与冲突拦截测试。"""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.models.auth import IdempotencyRecord


async def test_book_creation_idempotency_replay_and_conflict(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "idem@finbox-test.cn",
                "password": "Password123!",
                "full_name": "幂等测试员",
                "tenant_name": "幂等测试企业",
            },
        )
    ).json()["data"]
    token = reg["access_token"]
    payload = {
        "name": "幂等测试账套",
        "credit_code": "91310000MA1IDEM01X",
        "accounting_standard": "SMALL_ENTERPRISE",
        "taxpayer_type": "SMALL_SCALE",
        "start_period": "2026-01",
    }
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "create-book-key-001"}

    first = await client.post("/api/v1/books", headers=headers, json=payload)
    assert first.status_code == 201
    assert first.headers.get("X-Idempotent-Replayed") is None
    first_id = first.json()["data"]["id"]

    # 相同幂等键 + 相同请求体：重放首次结果，仅创建 1 套账
    replay = await client.post("/api/v1/books", headers=headers, json=payload)
    assert replay.status_code == 201
    assert replay.headers.get("X-Idempotent-Replayed") == "true"
    assert replay.json()["data"]["id"] == first_id

    books = (
        await client.get("/api/v1/books", headers={"Authorization": f"Bearer {token}"})
    ).json()["data"]
    assert len(books) == 1

    # 相同幂等键 + 不同请求体：必须返回 409 IDEMPOTENCY_CONFLICT
    modified = {**payload, "name": "被篡改的企业名"}
    conflict = await client.post("/api/v1/books", headers=headers, json=modified)
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"


async def test_expired_idempotency_record_is_evicted_and_reexecuted(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    reg = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "idem-exp@finbox-test.cn",
                "password": "Password123!",
                "full_name": "过期幂等测试员",
                "tenant_name": "过期幂等测试企业",
            },
        )
    ).json()["data"]
    token = reg["access_token"]
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "expired-key-001"}

    first_payload = {
        "name": "首次账套",
        "credit_code": "91310000MA1IDEM02X",
        "accounting_standard": "SMALL_ENTERPRISE",
        "taxpayer_type": "SMALL_SCALE",
        "start_period": "2026-01",
    }
    first = await client.post("/api/v1/books", headers=headers, json=first_payload)
    assert first.status_code == 201

    # 将该幂等记录人工置为已过期
    await db.execute(
        update(IdempotencyRecord)
        .where(IdempotencyRecord.idempotency_key == "expired-key-001")
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=5))
    )
    await db.flush()

    # 过期后同一幂等键应清理旧记录并允许重新执行新请求
    second_payload = {
        "name": "过期后新账套",
        "credit_code": "91310000MA1IDEM03X",
        "accounting_standard": "SMALL_ENTERPRISE",
        "taxpayer_type": "SMALL_SCALE",
        "start_period": "2026-01",
    }
    second = await client.post("/api/v1/books", headers=headers, json=second_payload)
    assert second.status_code == 201
    assert second.headers.get("X-Idempotent-Replayed") is None
    assert second.json()["data"]["name"] == "过期后新账套"
