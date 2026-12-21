"""认证、令牌轮换吊销、RBAC 权限矩阵、最后拥有者保护与账套配额测试。"""

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.models.tenant import Tenant


async def _register(client: AsyncClient, email: str, tenant_name: str) -> dict:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "测试负责人",
            "tenant_name": tenant_name,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def test_register_login_me_refresh_rotation_and_logout(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    reg = await _register(client, "owner@finbox-test.cn", "星辰科技测试租户")
    assert reg["active_role"] == "OWNER"
    assert reg["active_tenant"]["plan"] == "STARTER"
    assert reg["active_tenant"]["max_books"] == 5

    # 重复邮箱注册必须 409
    dup = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@finbox-test.cn",
            "password": "StrongPassword123!",
            "full_name": "重复用户",
            "tenant_name": "重复租户",
        },
    )
    assert dup.status_code == 409

    # 错误密码登录必须 401
    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "owner@finbox-test.cn", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    # /me 携带 Access Token
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["data"]["user"]["email"] == "owner@finbox-test.cn"

    # Refresh 轮换
    old_refresh = reg["refresh_token"]
    ref = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert ref.status_code == 200
    new_refresh = ref.json()["data"]["refresh_token"]
    assert new_refresh != old_refresh

    # 旧 Refresh Token 必须已被吊销
    reused = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert reused.status_code == 401
    assert reused.json()["code"] == "TOKEN_REVOKED"

    # Logout 吊销新令牌
    out = await client.post("/api/v1/auth/logout", json={"refresh_token": new_refresh})
    assert out.status_code == 200
    after_out = await client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh})
    assert after_out.status_code == 401


async def test_rbac_matrix_last_owner_and_book_quota(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    owner = await _register(client, "boss@finbox-test.cn", "配额与权限测试企业")
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}

    # 查看成员列表得到 OWNER member id
    mems = (await client.get("/api/v1/tenants/members", headers=owner_headers)).json()["data"]
    assert len(mems) == 1
    owner_member_id = mems[0]["id"]

    # 禁止降级最后一个 OWNER
    demote = await client.patch(
        f"/api/v1/tenants/members/{owner_member_id}",
        headers=owner_headers,
        json={"role": "ACCOUNTANT"},
    )
    assert demote.status_code == 409
    assert demote.json()["code"] == "LAST_OWNER_REQUIRED"

    # 添加 ACCOUNTANT 与 VIEWER 成员
    add_acct = await client.post(
        "/api/v1/tenants/members",
        headers=owner_headers,
        json={
            "email": "acct@finbox-test.cn",
            "role": "ACCOUNTANT",
            "full_name": "王会计",
            "password": "AcctPassword123!",
        },
    )
    assert add_acct.status_code == 201

    add_viewer = await client.post(
        "/api/v1/tenants/members",
        headers=owner_headers,
        json={
            "email": "viewer@finbox-test.cn",
            "role": "VIEWER",
            "full_name": "李老板只读",
            "password": "ViewPassword123!",
        },
    )
    assert add_viewer.status_code == 201

    acct_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "acct@finbox-test.cn", "password": "AcctPassword123!"},
        )
    ).json()["data"]
    viewer_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": "viewer@finbox-test.cn", "password": "ViewPassword123!"},
        )
    ).json()["data"]

    acct_headers = {"Authorization": f"Bearer {acct_login['access_token']}"}
    viewer_headers = {"Authorization": f"Bearer {viewer_login['access_token']}"}

    # 将租户账套上限改为 1 测试配额守卫
    await db.execute(
        update(Tenant)
        .where(Tenant.id == owner["active_tenant"]["id"])
        .values(max_books=1)
    )
    await db.flush()

    # ACCOUNTANT 不能建账
    forbidden_book = await client.post(
        "/api/v1/books",
        headers=acct_headers,
        json={
            "name": "会计越权建账",
            "credit_code": "91310000MA1RBAC01X",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "start_period": "2026-01",
        },
    )
    assert forbidden_book.status_code == 403

    # OWNER 成功建第 1 个账套
    ok_book = await client.post(
        "/api/v1/books",
        headers=owner_headers,
        json={
            "name": "第一家合规企业",
            "credit_code": "91310000MA1RBAC02X",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "start_period": "2026-01",
        },
    )
    assert ok_book.status_code == 201
    book_id = ok_book.json()["data"]["id"]

    # OWNER 建第 2 个账套触发 QUOTA_EXCEEDED
    quota_book = await client.post(
        "/api/v1/books",
        headers=owner_headers,
        json={
            "name": "超出配额企业",
            "credit_code": "91310000MA1RBAC03X",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "start_period": "2026-01",
        },
    )
    assert quota_book.status_code == 403
    assert quota_book.json()["code"] == "QUOTA_EXCEEDED"

    # VIEWER 可以只读科目表，不能新增辅助核算
    view_accts = await client.get(f"/api/v1/books/{book_id}/accounts", headers=viewer_headers)
    assert view_accts.status_code == 200
    view_write = await client.post(
        f"/api/v1/books/{book_id}/aux-items",
        headers=viewer_headers,
        json={"aux_type": "CUSTOMER", "code": "C01", "name": "越权客户"},
    )
    assert view_write.status_code == 403

    # ACCOUNTANT 可以新增辅助核算，但不能查询审计日志
    acct_aux = await client.post(
        f"/api/v1/books/{book_id}/aux-items",
        headers=acct_headers,
        json={"aux_type": "CUSTOMER", "code": "C01", "name": "合规客户"},
    )
    assert acct_aux.status_code == 201
    acct_audit = await client.get("/api/v1/audit-logs", headers=acct_headers)
    assert acct_audit.status_code == 403
