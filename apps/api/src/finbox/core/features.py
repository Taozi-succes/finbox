"""商业化套餐能力矩阵、配额校验与 FeatureGuard 门控底座。"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.responses import ForbiddenAppError
from finbox.core.scope import bypass_scope
from finbox.models.book import Book
from finbox.models.tenant import Tenant, TenantMember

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
    default_max_books: int
    default_max_members: int
    features: frozenset[str]


PLAN_CONFIG: dict[str, PlanSpec] = {
    "FREE": PlanSpec(
        default_max_books=1,
        default_max_members=3,
        features=frozenset({"CORE_LEDGER", "DUAL_STANDARD", "OPENING_BALANCE"}),
    ),
    "STARTER": PlanSpec(
        default_max_books=5,
        default_max_members=10,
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
        default_max_books=20,
        default_max_members=50,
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
        default_max_books=200,
        default_max_members=500,
        features=frozenset(ALL_FEATURES),
    ),
    "ON_PREMISE": PlanSpec(
        default_max_books=500,
        default_max_members=1000,
        features=frozenset(ALL_FEATURES),
    ),
}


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
