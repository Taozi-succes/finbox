"""全局 ORM TenantBookScope 自动隔离与 HTTP 跨租户防越权测试。"""

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.scope import tenant_book_scope
from finbox.models.book import AuxiliaryItem
from finbox.models.ledger import Account


async def test_global_orm_scope_and_http_cross_tenant_isolation(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client

    # 注册两个独立租户
    t1 = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "tenant1@iso-test.cn",
                "password": "Password123!",
                "full_name": "租户一",
                "tenant_name": "隔离测试甲公司",
            },
        )
    ).json()["data"]
    t2 = (
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "tenant2@iso-test.cn",
                "password": "Password123!",
                "full_name": "租户二",
                "tenant_name": "隔离测试乙公司",
            },
        )
    ).json()["data"]

    h1 = {"Authorization": f"Bearer {t1['access_token']}"}
    h2 = {"Authorization": f"Bearer {t2['access_token']}"}

    # 租户一建两套账，租户二建一套账
    b1a = (
        await client.post(
            "/api/v1/books",
            headers=h1,
            json={
                "name": "甲公司账套A",
                "credit_code": "91310000MA1ISO001X",
                "accounting_standard": "SMALL_ENTERPRISE",
                "taxpayer_type": "SMALL_SCALE",
                "start_period": "2026-01",
            },
        )
    ).json()["data"]
    b1b = (
        await client.post(
            "/api/v1/books",
            headers=h1,
            json={
                "name": "甲公司账套B",
                "credit_code": "91310000MA1ISO002X",
                "accounting_standard": "ENTERPRISE",
                "taxpayer_type": "GENERAL",
                "start_period": "2026-01",
            },
        )
    ).json()["data"]
    b2 = (
        await client.post(
            "/api/v1/books",
            headers=h2,
            json={
                "name": "乙公司账套",
                "credit_code": "91310000MA1ISO003X",
                "accounting_standard": "SMALL_ENTERPRISE",
                "taxpayer_type": "SMALL_SCALE",
                "start_period": "2026-01",
            },
        )
    ).json()["data"]

    await client.post(
        f"/api/v1/books/{b1a['id']}/aux-items",
        headers=h1,
        json={"aux_type": "CUSTOMER", "code": "A1", "name": "甲A专属客户"},
    )
    await client.post(
        f"/api/v1/books/{b1b['id']}/aux-items",
        headers=h1,
        json={"aux_type": "CUSTOMER", "code": "B1", "name": "甲B专属客户"},
    )
    await client.post(
        f"/api/v1/books/{b2['id']}/aux-items",
        headers=h2,
        json={"aux_type": "CUSTOMER", "code": "C2", "name": "乙专属客户"},
    )

    # HTTP 跨租户访问必须返回 404（不泄漏存在性）
    cross_get = await client.get(f"/api/v1/books/{b1a['id']}", headers=h2)
    assert cross_get.status_code == 404
    cross_accts = await client.get(f"/api/v1/books/{b1a['id']}/accounts", headers=h2)
    assert cross_accts.status_code == 404

    # 验证无 WHERE 条件的裸 select(Account) / select(AuxiliaryItem) 被全局作用域自动隔离
    t1_uuid = uuid.UUID(t1["active_tenant"]["id"])
    b1a_uuid = uuid.UUID(b1a["id"])
    b1b_uuid = uuid.UUID(b1b["id"])

    with tenant_book_scope(tenant_id=t1_uuid, book_id=b1a_uuid):
        accts_a = (await db.execute(select(Account))).scalars().all()
        aux_a = (await db.execute(select(AuxiliaryItem))).scalars().all()
        assert len(accts_a) == 115
        assert all(a.book_id == b1a_uuid and a.tenant_id == t1_uuid for a in accts_a)
        assert [x.name for x in aux_a] == ["甲A专属客户"]

    with tenant_book_scope(tenant_id=t1_uuid, book_id=b1b_uuid):
        accts_b = (await db.execute(select(Account))).scalars().all()
        aux_b = (await db.execute(select(AuxiliaryItem))).scalars().all()
        assert len(accts_b) == 131
        assert all(a.book_id == b1b_uuid and a.tenant_id == t1_uuid for a in accts_b)
        assert [x.name for x in aux_b] == ["甲B专属客户"]

    with tenant_book_scope(tenant_id=t1_uuid):
        aux_all_t1 = (await db.execute(select(AuxiliaryItem))).scalars().all()
        assert {x.name for x in aux_all_t1} == {"甲A专属客户", "甲B专属客户"}
