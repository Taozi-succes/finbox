"""Phase 8 商业化套餐配额、存储上限、订阅到期只读降级与 Ed25519 离线 License 测试。"""

import base64
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.config import get_settings
from finbox.core.license import generate_keypair, sign_license
from finbox.models.invoice import Invoice
from finbox.models.ledger import Account
from finbox.models.tenant import Tenant


async def _setup_owner_and_book(client: AsyncClient) -> tuple[dict[str, str], str, str]:
    suffix = uuid.uuid4().hex[:8]
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"comm_{suffix}@finbox.cn",
            "password": "Password123!",
            "full_name": "商业化测试主管",
            "tenant_name": f"商业化_{suffix}",
        },
    )
    assert reg.status_code == 201, reg.text
    auth = reg.json()["data"]
    headers = {
        "Authorization": f"Bearer {auth['access_token']}",
        "X-Tenant-ID": auth["active_tenant"]["id"],
    }
    book_res = await client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "name": f"配额授权企业_{suffix}",
            "credit_code": "91310115MA8LIC001X",
            "accounting_standard": "SMALL_ENTERPRISE",
            "taxpayer_type": "SMALL_SCALE",
            "vat_filing_frequency": "QUARTERLY",
            "start_period": "2026-12",
        },
    )
    assert book_res.status_code == 201, book_res.text
    return headers, book_res.json()["data"]["id"], auth["active_tenant"]["id"]


def _tamper_token_payload(token: str) -> str:
    prefix, b64_payload, b64_sig = token.split(".")
    pad = "=" * (-len(b64_payload) % 4)
    data = json.loads(base64.urlsafe_b64decode(b64_payload + pad).decode("utf-8"))
    data["max_books"] = 9999
    new_raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    new_b64 = base64.urlsafe_b64encode(new_raw).decode("ascii").rstrip("=")
    return f"{prefix}.{new_b64}.{b64_sig}"


async def test_ed25519_license_activation_tamper_expiry_and_fingerprint(
    api_db_client: tuple[AsyncClient, AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _db = api_db_client
    headers, _book_id, _tenant_id = await _setup_owner_and_book(client)

    priv_pem, pub_pem = generate_keypair()
    monkeypatch.setenv("LICENSE_PUBLIC_KEY_PEM", pub_pem.replace("\n", "\\n"))
    monkeypatch.setenv("MACHINE_FINGERPRINT_OVERRIDE", "TEST-FP-001")
    get_settings.cache_clear()
    try:
        now = datetime.now(UTC)
        valid_payload = {
            "license_id": f"LIC-{uuid.uuid4().hex[:8].upper()}",
            "licensee_name": "上海星辰信息技术有限公司",
            "deployment_mode": "ON_PREMISE",
            "plan": "ON_PREMISE",
            "max_books": 88,
            "max_members": 160,
            "storage_quota_mb": 204800,
            "features": ["CORE_LEDGER", "TAX_HEALTH_SCAN", "ON_PREMISE_LICENSE"],
            "issued_at": (now - timedelta(hours=1)).isoformat(),
            "expires_at": (now + timedelta(days=365)).isoformat(),
            "hardware_fingerprint": "TEST-FP-001",
        }
        valid_token = sign_license(valid_payload, priv_pem)

        # 1. 载荷被篡改 -> 422 LICENSE_SIGNATURE_INVALID
        tampered = _tamper_token_payload(valid_token)
        bad_sig = await client.post(
            "/api/v1/tenants/license/activate",
            headers=headers,
            json={"license_key": tampered},
        )
        assert bad_sig.status_code == 422
        assert bad_sig.json()["code"] == "LICENSE_SIGNATURE_INVALID"

        # 2. 过期 License -> 403 LICENSE_EXPIRED
        exp_token = sign_license(
            {
                **valid_payload,
                "license_id": f"LIC-EXP-{uuid.uuid4().hex[:6]}",
                "issued_at": (now - timedelta(days=10)).isoformat(),
                "expires_at": (now - timedelta(days=1)).isoformat(),
            },
            priv_pem,
        )
        bad_exp = await client.post(
            "/api/v1/tenants/license/activate",
            headers=headers,
            json={"license_key": exp_token},
        )
        assert bad_exp.status_code == 403
        assert bad_exp.json()["code"] == "LICENSE_EXPIRED"

        # 3. 硬件指纹不匹配 -> 403 LICENSE_FINGERPRINT_MISMATCH
        fp_token = sign_license(
            {
                **valid_payload,
                "license_id": f"LIC-FP-{uuid.uuid4().hex[:6]}",
                "hardware_fingerprint": "OTHER-MACHINE-999",
            },
            priv_pem,
        )
        bad_fp = await client.post(
            "/api/v1/tenants/license/activate",
            headers=headers,
            json={"license_key": fp_token},
        )
        assert bad_fp.status_code == 403
        assert bad_fp.json()["code"] == "LICENSE_FINGERPRINT_MISMATCH"

        # 4. 合法 License 激活并同步租户配额
        ok_res = await client.post(
            "/api/v1/tenants/license/activate",
            headers=headers,
            json={"license_key": valid_token},
        )
        assert ok_res.status_code == 200, ok_res.text
        lic_data = ok_res.json()["data"]
        assert lic_data["status"] == "VALID"
        assert lic_data["plan"] == "ON_PREMISE"

        cur = (await client.get("/api/v1/tenants/current", headers=headers)).json()["data"]
        assert cur["plan"] == "ON_PREMISE"
        assert cur["max_books"] == 88
        assert cur["max_members"] == 160
        assert cur["storage_quota_mb"] == 204800
    finally:
        get_settings.cache_clear()


async def test_subscription_upgrade_expiry_readonly_and_storage_quota(
    api_db_client: tuple[AsyncClient, AsyncSession],
) -> None:
    client, db = api_db_client
    headers, book_id, tenant_id = await _setup_owner_and_book(client)

    # 1. 套餐目录查询 + ACCOUNTANT 越权变更订阅拦截 403
    plans = (await client.get("/api/v1/tenants/plans", headers=headers)).json()["data"]
    assert {p["plan"] for p in plans} == {"FREE", "STARTER", "PRO", "ENTERPRISE", "ON_PREMISE"}

    acct_email = f"acct_{uuid.uuid4().hex[:6]}@finbox.cn"
    await client.post(
        "/api/v1/tenants/members",
        headers=headers,
        json={
            "email": acct_email,
            "role": "ACCOUNTANT",
            "full_name": "普通会计",
            "password": "AcctPassword123!",
        },
    )
    acct_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"email": acct_email, "password": "AcctPassword123!"},
        )
    ).json()["data"]
    acct_headers = {"Authorization": f"Bearer {acct_login['access_token']}"}
    deny_sub = await client.put(
        "/api/v1/tenants/subscription",
        headers=acct_headers,
        json={"plan": "PRO", "renew_days": 365},
    )
    assert deny_sub.status_code == 403
    assert deny_sub.json()["code"] == "ROLE_FORBIDDEN"

    # 2. OWNER 升级至 PRO 并续费 365 天
    up = await client.put(
        "/api/v1/tenants/subscription",
        headers=headers,
        json={"plan": "PRO", "renew_days": 365},
    )
    assert up.status_code == 200, up.text
    assert up.json()["data"]["plan"] == "PRO"
    assert "TAX_HEALTH_SCAN" in up.json()["data"]["features"]

    # 3. 订阅到期只读降级：GET 放行，业务写 403 SUBSCRIPTION_EXPIRED，续费后恢复写入
    await db.execute(
        update(Tenant)
        .where(Tenant.id == uuid.UUID(tenant_id))
        .values(expires_at=datetime.now(UTC) - timedelta(days=1))
    )
    await db.flush()

    ro_get = await client.get(f"/api/v1/books/{book_id}/dashboard/overview", headers=headers)
    assert ro_get.status_code == 200
    assert ro_get.json()["data"]["subscription"]["subscription_expired"] is True

    ro_write = await client.post(
        f"/api/v1/books/{book_id}/aux-items",
        headers=headers,
        json={"aux_type": "CUSTOMER", "code": "EXP1", "name": "到期拦截测试"},
    )
    assert ro_write.status_code == 403
    assert ro_write.json()["code"] == "SUBSCRIPTION_EXPIRED"

    renew_res = await client.put(
        "/api/v1/tenants/subscription",
        headers=headers,
        json={"renew_days": 30},
    )
    assert renew_res.status_code == 200, renew_res.text
    assert renew_res.json()["data"]["subscription_expired"] is False

    ok_write = await client.post(
        f"/api/v1/books/{book_id}/aux-items",
        headers=headers,
        json={"aux_type": "CUSTOMER", "code": "OK1", "name": "续费恢复写入"},
    )
    assert ok_write.status_code == 201, ok_write.text

    # 4. 存储配额联合计量（发票原件 + 凭证附件）拦截 403 STORAGE_QUOTA_EXCEEDED
    await db.execute(
        update(Tenant).where(Tenant.id == uuid.UUID(tenant_id)).values(storage_quota_mb=1)
    )
    db.add(
        Invoice(
            tenant_id=uuid.UUID(tenant_id),
            book_id=uuid.UUID(book_id),
            direction="OUTPUT",
            invoice_type="DIGITAL_NORMAL",
            invoice_no="2699990001",
            issue_date=date(2026, 12, 10),
            period="2026-12",
            amount_excl_tax=Decimal("100.00"),
            tax_rate=Decimal("0.01"),
            tax_amount=Decimal("1.00"),
            total_amount=Decimal("101.00"),
            file_format="MANUAL",
            file_size=1024 * 1024 - 100,
        )
    )
    await db.flush()

    accts = (
        await db.execute(select(Account).where(Account.book_id == uuid.UUID(book_id)))
    ).scalars().all()
    amap = {a.code: str(a.id) for a in accts}
    v_res = await client.post(
        f"/api/v1/books/{book_id}/vouchers",
        headers=headers,
        json={
            "voucher_date": "2026-12-10",
            "summary": "配额测试凭证",
            "lines": [
                {"account_id": amap["1002"], "summary": "收款", "debit_amount": "100.00"},
                {"account_id": amap["3001"], "summary": "增资", "credit_amount": "100.00"},
            ],
        },
    )
    vid = v_res.json()["data"]["id"]
    up_att = await client.post(
        f"/api/v1/books/{book_id}/vouchers/{vid}/attachments",
        headers=headers,
        files={"file": ("over.txt", b"x" * 200, "text/plain")},
    )
    assert up_att.status_code == 403
    assert up_att.json()["code"] == "STORAGE_QUOTA_EXCEEDED"
