"""商业化套餐能力矩阵、配额校验与 FeatureGuard 门控底座。"""

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.responses import ForbiddenAppError
from finbox.core.scope import bypass_scope
from finbox.models.book import Book
from finbox.models.contract import Contract
from finbox.models.invoice import Invoice
from finbox.models.ledger import VoucherAttachment
from finbox.models.tenant import Tenant, TenantMember, TenantStatus

ALL_FEATURES: tuple[str, ...] = (
    "CORE_LEDGER",
    "DUAL_STANDARD",
    "OPENING_BALANCE",
    "EINVOICE_PARSE",
    "BANKING_PIPELINE",
    "ASSET_DEPRECIATION",
    "PAYROLL_IIT",
    "TAX_PREP",
    "MULTI_BOOK_AGENCY",
    "TAX_HEALTH_SCAN",
    "API_EXPORT",
    "ON_PREMISE_LICENSE",
)


@dataclass(frozen=True, slots=True)
class PlanSpec:
    display_name: str
    default_max_books: int
    default_max_members: int
    default_storage_quota_mb: int
    monthly_price_cny: str
    description: str
    features: frozenset[str]


PLAN_CONFIG: dict[str, PlanSpec] = {
    "FREE": PlanSpec(
        display_name="免费体验版",
        default_max_books=1,
        default_max_members=3,
        default_storage_quota_mb=512,
        monthly_price_cny="0.00",
        description="适合个体工商户或试用评估，含基础复式记账与双准则建账。",
        features=frozenset({"CORE_LEDGER", "DUAL_STANDARD", "OPENING_BALANCE"}),
    ),
    "STARTER": PlanSpec(
        display_name="标准版",
        default_max_books=5,
        default_max_members=10,
        default_storage_quota_mb=5120,
        monthly_price_cny="199.00",
        description="覆盖数电票解析、银行流水、资产折旧、薪酬个税与全税种核算。",
        features=frozenset(
            {
                "CORE_LEDGER",
                "DUAL_STANDARD",
                "OPENING_BALANCE",
                "EINVOICE_PARSE",
                "BANKING_PIPELINE",
                "ASSET_DEPRECIATION",
                "PAYROLL_IIT",
                "TAX_PREP",
            }
        ),
    ),
    "PRO": PlanSpec(
        display_name="专业版",
        default_max_books=20,
        default_max_members=50,
        default_storage_quota_mb=20480,
        monthly_price_cny="599.00",
        description="新增代账多账套管理、8 项税务风控体检与 API 开放导出。",
        features=frozenset(
            {
                "CORE_LEDGER",
                "DUAL_STANDARD",
                "OPENING_BALANCE",
                "EINVOICE_PARSE",
                "BANKING_PIPELINE",
                "ASSET_DEPRECIATION",
                "PAYROLL_IIT",
                "TAX_PREP",
                "MULTI_BOOK_AGENCY",
                "TAX_HEALTH_SCAN",
                "API_EXPORT",
            }
        ),
    ),
    "ENTERPRISE": PlanSpec(
        display_name="企业集团版",
        default_max_books=200,
        default_max_members=500,
        default_storage_quota_mb=102400,
        monthly_price_cny="1999.00",
        description="面向大型集团与代账机构，开放全部功能与高额存储配额。",
        features=frozenset(ALL_FEATURES),
    ),
    "ON_PREMISE": PlanSpec(
        display_name="私有化部署版",
        default_max_books=500,
        default_max_members=1000,
        default_storage_quota_mb=512000,
        monthly_price_cny="0.00",
        description="支持内网 Docker 一键交付与 Ed25519 离线签名 License 授权。",
        features=frozenset(ALL_FEATURES),
    ),
}


def get_plan_catalog() -> list[dict[str, Any]]:
    order = ("FREE", "STARTER", "PRO", "ENTERPRISE", "ON_PREMISE")
    return [
        {
            "plan": code,
            "display_name": PLAN_CONFIG[code].display_name,
            "default_max_books": PLAN_CONFIG[code].default_max_books,
            "default_max_members": PLAN_CONFIG[code].default_max_members,
            "default_storage_quota_mb": PLAN_CONFIG[code].default_storage_quota_mb,
            "monthly_price_cny": PLAN_CONFIG[code].monthly_price_cny,
            "description": PLAN_CONFIG[code].description,
            "features": sorted(PLAN_CONFIG[code].features),
        }
        for code in order
    ]


def is_subscription_expired(tenant: Tenant, now: datetime | None = None) -> bool:
    if tenant.status == TenantStatus.EXPIRED.value:
        return True
    if tenant.expires_at is None:
        return False
    ref_now = (now or datetime.now(UTC)).astimezone(UTC)
    exp = tenant.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=UTC)
    return exp.astimezone(UTC) <= ref_now


def days_until_expiry(tenant: Tenant, now: datetime | None = None) -> int | None:
    if tenant.expires_at is None:
        return None
    ref_now = (now or datetime.now(UTC)).astimezone(UTC)
    exp = tenant.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=UTC)
    delta_secs = (exp.astimezone(UTC) - ref_now).total_seconds()
    if delta_secs <= 0:
        return 0
    return math.ceil(delta_secs / 86400)


async def get_tenant_storage_used_bytes(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    """汇总租户已占用的凭证附件与发票原件存储字节数。"""
    with bypass_scope():
        att_bytes = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(VoucherAttachment.file_size), 0)).where(
                        VoucherAttachment.tenant_id == tenant_id
                    )
                )
            ).scalar_one()
        )
        inv_bytes = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Invoice.file_size), 0)).where(
                        Invoice.tenant_id == tenant_id
                    )
                )
            ).scalar_one()
        )
        contract_bytes = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Contract.file_size), 0)).where(
                        Contract.tenant_id == tenant_id
                    )
                )
            ).scalar_one()
        )
    return att_bytes + inv_bytes + contract_bytes


async def enforce_storage_quota(
    db: AsyncSession, tenant: Tenant, incoming_bytes: int
) -> int:
    """校验租户存储空间上限，超限抛出 403 STORAGE_QUOTA_EXCEEDED。"""
    used_bytes = await get_tenant_storage_used_bytes(db, tenant.id)
    quota_bytes = tenant.storage_quota_mb * 1024 * 1024
    if used_bytes + incoming_bytes > quota_bytes:
        raise ForbiddenAppError(
            f"租户存储空间已达配额上限（{tenant.storage_quota_mb} MB），"
            "请升级套餐或清理历史附件",
            error_code="STORAGE_QUOTA_EXCEEDED",
            details={
                "resource": "storage",
                "used_bytes": used_bytes,
                "incoming_bytes": incoming_bytes,
                "limit_bytes": quota_bytes,
                "limit_mb": tenant.storage_quota_mb,
            },
        )
    return used_bytes


def get_plan_features(plan: str) -> list[str]:
    spec = PLAN_CONFIG.get(plan, PLAN_CONFIG["FREE"])
    return sorted(spec.features)


def has_feature(tenant: Tenant, feature: str) -> bool:
    spec = PLAN_CONFIG.get(tenant.plan, PLAN_CONFIG["FREE"])
    return feature in spec.features


def ensure_feature(tenant: Tenant, feature: str) -> None:
    if not has_feature(tenant, feature):
        raise ForbiddenAppError(
            f"当前套餐（{tenant.plan}）未包含功能：{feature}，请升级订阅版本",
            error_code="FEATURE_NOT_AVAILABLE",
            details={"plan": tenant.plan, "feature": feature},
        )


async def enforce_book_quota(db: AsyncSession, tenant: Tenant) -> int:
    """校验租户账套数量上限，返回当前已建活跃账套数。"""
    with bypass_scope():
        count = (
            await db.execute(
                select(func.count(Book.id)).where(
                    Book.tenant_id == tenant.id,
                    Book.status == "ACTIVE",
                )
            )
        ).scalar_one()
    if count >= tenant.max_books:
        raise ForbiddenAppError(
            f"当前套餐最多允许创建 {tenant.max_books} 个活跃账套，请升级套餐或归档旧账套",
            error_code="QUOTA_EXCEEDED",
            details={"resource": "books", "used": count, "limit": tenant.max_books},
        )
    return int(count)


async def enforce_member_quota(db: AsyncSession, tenant: Tenant) -> int:
    """校验租户活跃成员数量上限，返回当前活跃成员数。"""
    with bypass_scope():
        count = (
            await db.execute(
                select(func.count(TenantMember.id)).where(
                    TenantMember.tenant_id == tenant.id,
                    TenantMember.is_active.is_(True),
                )
            )
        ).scalar_one()
    if count >= tenant.max_members:
        raise ForbiddenAppError(
            f"当前套餐最多允许 {tenant.max_members} 名活跃成员，请升级套餐",
            error_code="QUOTA_EXCEEDED",
            details={"resource": "members", "used": count, "limit": tenant.max_members},
        )
    return int(count)
