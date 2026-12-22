"""Phase 9 账号资料/改密/注销、企业账套编辑/归档/彻底删除与成员移除生命周期测试。"""

import uuid
from datetime import date
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.models.banking import BankAccount, BankTransaction
from finbox.models.book import Book
from finbox.models.invoice import Invoice
from finbox.models.ledger import Account, Voucher
from finbox.models.tenant import Tenant, TenantMember, User


async def _register(
    client: AsyncClient, tag: str, password: str = "Password123!"
) -> tuple[dict[str, str], dict]:
    suffix = uuid.uuid4().hex[:8]
    email = f"life_{tag}_{suffix}@finbox.cn"
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": f"测试用户_{tag}",
            "tenant_name": f"生命周期_{tag}_{suffix}",
        },
    )
    assert reg.status_code == 201, reg.text
    data = reg.json()["data"]
    headers = {
        "Authorization": f"Bearer {data['access_token']}",
        "X-Tenant-ID": data["active_tenant"]["id"],
    }
    return headers, data


async def test_profile_update_password_change_and_member_removal(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, _db = api_db_client
    owner_headers, owner_data = await _register(client, "owner")
    owner_email = owner_data["user"]["email"]
    owner_refresh = owner_data["refresh_token"]
    other_headers, _other_data = await _register(client, "other")

    # 1. 更新个人资料 + 手机号重复 409
    phone_a = f"138{uuid.uuid4().int % 100000000:08d}"
    p_res = await client.patch(
        "/api/v1/auth/profile",
        headers=owner_headers,
        json={"full_name": "已更新老板姓名", "phone": phone_a},
    )
    assert p_res.status_code == 200, p_res.text
    assert p_res.json()["data"]["full_name"] == "已更新老板姓名"
    assert p_res.json()["data"]["phone"] == phone_a

    dup_p = await client.patch(
        "/api/v1/auth/profile",
        headers=other_headers,
        json={"phone": phone_a},
    )
    assert dup_p.status_code == 409
    assert dup_p.json()["code"] == "PHONE_EXISTS"

    # 2. 修改密码：错密码 401、同密码 422、成功后旧密码 401 / 旧 refresh 401 / 新密码 200
    bad_cur = await client.post(
        "/api/v1/auth/change-password",
        headers=owner_headers,
        json={"current_password": "WrongPassword!", "new_password": "NewPassword456!"},
    )
    assert bad_cur.status_code == 401
    assert bad_cur.json()["code"] == "INVALID_PASSWORD"

    same_pwd = await client.post(
        "/api/v1/auth/change-password",
        headers=owner_headers,
        json={"current_password": "Password123!", "new_password": "Password123!"},
    )
    assert same_pwd.status_code == 422
    assert same_pwd.json()["code"] == "PASSWORD_UNCHANGED"

    ok_pwd = await client.post(
        "/api/v1/auth/change-password",
        headers=owner_headers,
        json={"current_password": "Password123!", "new_password": "NewPassword456!"},
    )
    assert ok_pwd.status_code == 200, ok_pwd.text

    old_refresh = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": owner_refresh},
    )
    assert old_refresh.status_code == 401

    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": owner_email, "password": "Password123!"},
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": owner_email, "password": "NewPassword456!"},
    )
    assert new_login.status_code == 200, new_login.text
    owner_headers = {
        "Authorization": f"Bearer {new_login.json()['data']['access_token']}",
        "X-Tenant-ID": owner_data["active_tenant"]["id"],
    }

    # 3. 成员管理：添加 ADMIN 与 ACCOUNTANT -> 权限边界与移出
    admin_email = f"adm_{uuid.uuid4().hex[:6]}@finbox.cn"
    acct_email = f"act_{uuid.uuid4().hex[:6]}@finbox.cn"
    adm_res = await client.post(
        "/api/v1/tenants/members",
        headers=owner_headers,
        json={
            "email": admin_email,
            "role": "ADMIN",
            "full_name": "测试管理员",
            "password": "AdminPassword123!",
        },
    )
    assert adm_res.status_code == 201, adm_res.text
    adm_member_id = adm_res.json()["data"]["id"]

    acct_res = await client.post(
        "/api/v1/tenants/members",
        headers=owner_headers,
        json={
            "email": acct_email,
            "role": "ACCOUNTANT",
            "full_name": "测试会计",
            "password": "AcctPassword123!",
        },
    )
    assert acct_res.status_code == 201, acct_res.text
    acct_member_id = acct_res.json()["data"]["id"]

    mems = (await client.get("/api/v1/tenants/members", headers=owner_headers)).json()["data"]
    owner_member_id = next(m["id"] for m in mems if m["email"] == owner_email)

    adm_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": admin_email, "password": "AdminPassword123!"},
        )
    ).json()["data"]
    adm_headers = {"Authorization": f"Bearer {adm_login['access_token']}"}

    # ADMIN 不能移除 OWNER 或把自己提权为 OWNER
    deny_rm_owner = await client.delete(
        f"/api/v1/tenants/members/{owner_member_id}",
        headers=adm_headers,
    )
    assert deny_rm_owner.status_code == 403
    assert deny_rm_owner.json()["code"] == "ROLE_FORBIDDEN"

    deny_promo = await client.patch(
        f"/api/v1/tenants/members/{adm_member_id}",
        headers=adm_headers,
        json={"role": "OWNER"},
    )
    assert deny_promo.status_code == 403
    assert deny_promo.json()["code"] == "ROLE_FORBIDDEN"

    # OWNER 不能移除最后一个活跃 OWNER
    deny_last_owner = await client.delete(
        f"/api/v1/tenants/members/{owner_member_id}",
        headers=owner_headers,
    )
    assert deny_last_owner.status_code == 409
    assert deny_last_owner.json()["code"] == "LAST_OWNER_REQUIRED"

    # OWNER 成功移除 ACCOUNTANT
    rm_acct = await client.delete(
        f"/api/v1/tenants/members/{acct_member_id}",
        headers=owner_headers,
    )
    assert rm_acct.status_code == 200, rm_acct.text

    # 4. 团队内唯一 OWNER 注销账号被拦截
    blocked_del = await client.post(
        "/api/v1/auth/delete-account",
        headers=owner_headers,
        json={
            "password": "NewPassword456!",
            "confirm_email": owner_email,
            "destroy_solo_tenants": True,
        },
    )
    assert blocked_del.status_code == 409
    assert blocked_del.json()["code"] == "LAST_OWNER_TRANSFER_REQUIRED"

    # 移除 ADMIN 后成为唯一成员 -> 未勾选 destroy_solo_tenants 拦截 409 -> 勾选后彻底注销
    assert (
        await client.delete(f"/api/v1/tenants/members/{adm_member_id}", headers=owner_headers)
    ).status_code == 200

    need_confirm = await client.post(
        "/api/v1/auth/delete-account",
        headers=owner_headers,
        json={
            "password": "NewPassword456!",
            "confirm_email": owner_email,
            "destroy_solo_tenants": False,
        },
    )
    assert need_confirm.status_code == 409
    assert need_confirm.json()["code"] == "SOLO_TENANT_CONFIRM_REQUIRED"

    wrong_email = await client.post(
        "/api/v1/auth/delete-account",
        headers=owner_headers,
        json={
            "password": "NewPassword456!",
            "confirm_email": "wrong@finbox.cn",
            "destroy_solo_tenants": True,
        },
    )
    assert wrong_email.status_code == 422
    assert wrong_email.json()["code"] == "CONFIRM_EMAIL_MISMATCH"

    del_ok = await client.post(
        "/api/v1/auth/delete-account",
        headers=owner_headers,
        json={
            "password": "NewPassword456!",
            "confirm_email": owner_email,
            "destroy_solo_tenants": True,
        },
    )
    assert del_ok.status_code == 200, del_ok.text
    assert del_ok.json()["data"]["deleted"] is True
    assert owner_data["active_tenant"]["name"] in del_ok.json()["data"]["purged_tenants"]

    after_login = await client.post(
        "/api/v1/auth/login",
        json={"email": owner_email, "password": "NewPassword456!"},
    )
    assert after_login.status_code == 401


async def test_book_edit_archive_restore_quota_and_deep_delete(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, auth_data = await _register(client, "bookdel")
    tenant_id = uuid.UUID(auth_data["active_tenant"]["id"])

    # 初始 STARTER 套餐支持全税种；稍后再切到 FREE（max_books = 1）验证归档释放与恢复校验配额
    b1 = (
        await client.post(
            "/api/v1/books",
            headers=headers,
            json={
                "name": "待删全量数据测试账套",
                "credit_code": "91310115MA9DEL001X",
                "accounting_standard": "SMALL_ENTERPRISE",
                "taxpayer_type": "SMALL_SCALE",
                "vat_filing_frequency": "QUARTERLY",
                "start_period": "2026-12",
            },
        )
    ).json()["data"]
    book1_id = b1["id"]
    book1_uuid = uuid.UUID(book1_id)

    # 填充多表关联数据：子科目、辅助核算、凭证+过账+红冲、发票、银行账户与流水、印花税、增值税底稿
    accts = (
        await db.execute(select(Account).where(Account.book_id == book1_uuid))
    ).scalars().all()
    amap = {a.code: str(a.id) for a in accts}

    sub_res = await client.post(
        f"/api/v1/books/{book1_id}/accounts",
        headers=headers,
        json={"parent_code": "5602", "code": "560299", "name": "删除测试自定义费"},
    )
    assert sub_res.status_code == 201, sub_res.text

    v_res = await client.post(
        f"/api/v1/books/{book1_id}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-10",
            "summary": "增资测试",
            "lines": [
                {"account_id": amap["1002"], "summary": "收款", "debit_amount": "50000.00"},
                {"account_id": amap["3001"], "summary": "实收", "credit_amount": "50000.00"},
            ],
        },
    )
    vid = v_res.json()["data"]["id"]
    assert (
        await client.post(f"/api/v1/books/{book1_id}/vouchers/{vid}/approve", headers=headers)
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/books/{book1_id}/vouchers/{vid}/post", headers=headers)
    ).status_code == 200
    rev = await client.post(
        f"/api/v1/books/{book1_id}/vouchers/{vid}/reverse",
        headers=headers,
        json={"voucher_date": "2026-12-11", "reason": "测试红冲"},
    )
    assert rev.status_code == 201, rev.text

    db.add(
        Invoice(
            tenant_id=tenant_id,
            book_id=book1_uuid,
            direction="OUTPUT",
            invoice_type="DIGITAL_NORMAL",
            invoice_no="2699998888",
            issue_date=date(2026, 12, 10),
            period="2026-12",
            amount_excl_tax=Decimal("1000.00"),
            tax_rate=Decimal("0.01"),
            tax_amount=Decimal("10.00"),
            total_amount=Decimal("1010.00"),
            file_format="MANUAL",
            file_size=0,
        )
    )
    bank_acct = BankAccount(
        tenant_id=tenant_id,
        book_id=book1_uuid,
        bank_name="测试银行",
        account_name="基本户",
        account_no="6222000011112222",
        account_id=uuid.UUID(amap["1002"]),
        opening_bank_balance=Decimal("0.00"),
    )
    db.add(bank_acct)
    await db.flush()
    db.add(
        BankTransaction(
            tenant_id=tenant_id,
            book_id=book1_uuid,
            bank_account_id=bank_acct.id,
            txn_date=date(2026, 12, 12),
            period="2026-12",
            direction="IN",
            amount=Decimal("1000.00"),
            dedup_hash=uuid.uuid4().hex * 2,
            status="IMPORTED",
        )
    )
    await db.commit()

    assert (
        await client.post(
            f"/api/v1/books/{book1_id}/tax/stamp-duty",
            headers=headers,
            json={
                "tax_kind": "STAMP_DUTY",
                "tax_item_code": "SALES_PURCHASE",
                "sign_date": "2026-12-10",
                "taxable_amount": "100000.00",
            },
        )
    ).status_code == 201
    assert (
        await client.post(
            f"/api/v1/books/{book1_id}/tax/vat/calculate",
            headers=headers,
            json={"period_key": "2026-Q4"},
        )
    ).status_code == 200

    # 切到 FREE 套餐（max_books = 1）验证归档释放配额与恢复校验配额
    assert (
        await client.put(
            "/api/v1/tenants/subscription",
            headers=headers,
            json={"plan": "FREE", "renew_days": 30},
        )
    ).status_code == 200

    # 编辑 + 归档释放配额 -> 创建第二套账 -> 恢复第一套被配额拦截
    edited = await client.patch(
        f"/api/v1/books/{book1_id}",
        headers=headers,
        json={"name": "改名后待删账套", "status": "ARCHIVED"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["name"] == "改名后待删账套"
    assert edited.json()["data"]["status"] == "ARCHIVED"

    b2_res = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": "第二套活跃账套",
            "credit_code": "91310115MA9DEL002X",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "start_period": "2026-12",
        },
    )
    assert b2_res.status_code == 201, b2_res.text

    restore_blocked = await client.patch(
        f"/api/v1/books/{book1_id}",
        headers=headers,
        json={"status": "ACTIVE"},
    )
    assert restore_blocked.status_code == 403
    assert restore_blocked.json()["code"] == "QUOTA_EXCEEDED"

    # 删除确认校验：错名称 422 / 错密码 401 / 正确级联清空全部子表
    bad_name = await client.post(
        f"/api/v1/books/{book1_id}/delete",
        headers=headers,
        json={"confirm_name": "错误名称", "password": "Password123!"},
    )
    assert bad_name.status_code == 422
    assert bad_name.json()["code"] == "CONFIRM_NAME_MISMATCH"

    bad_pwd = await client.post(
        f"/api/v1/books/{book1_id}/delete",
        headers=headers,
        json={"confirm_name": "改名后待删账套", "password": "WrongPassword!"},
    )
    assert bad_pwd.status_code == 401
    assert bad_pwd.json()["code"] == "INVALID_PASSWORD"

    del_res = await client.post(
        f"/api/v1/books/{book1_id}/delete",
        headers=headers,
        json={"confirm_name": "改名后待删账套", "password": "Password123!"},
    )
    assert del_res.status_code == 200, del_res.text
    assert del_res.json()["data"]["deleted"] is True

    # 验证账套与凭证已彻底删除且租户仍存在
    rem_books = int(
        (await db.execute(select(func.count(Book.id)).where(Book.id == book1_uuid))).scalar_one()
    )
    rem_vouchers = int(
        (
            await db.execute(select(func.count(Voucher.id)).where(Voucher.book_id == book1_uuid))
        ).scalar_one()
    )
    rem_tenant = (
        await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    rem_members = int(
        (
            await db.execute(
                select(func.count(TenantMember.id)).where(TenantMember.tenant_id == tenant_id)
            )
        ).scalar_one()
    )
    rem_user = (
        await db.execute(select(User).where(User.id == uuid.UUID(auth_data["user"]["id"])))
    ).scalar_one_or_none()
    assert rem_books == 0
    assert rem_vouchers == 0
    assert rem_tenant is not None
    assert rem_members == 1
    assert rem_user is not None
