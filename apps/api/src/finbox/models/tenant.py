"""租户、用户与成员权限（RBAC）模型。"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finbox.core.database import Base, TimestampMixin, UUIDMixin


class TenantPlan(StrEnum):
    FREE = "FREE"
    STARTER = "STARTER"
    PRO = "PRO"
    ENTERPRISE = "ENTERPRISE"
    ON_PREMISE = "ON_PREMISE"


class TenantStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    EXPIRED = "EXPIRED"


class MemberRole(StrEnum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    CHIEF_ACCOUNTANT = "CHIEF_ACCOUNTANT"
    ACCOUNTANT = "ACCOUNTANT"
    CASHIER = "CASHIER"
    VIEWER = "VIEWER"


class Tenant(Base, UUIDMixin, TimestampMixin):
    """商业租户（购买 SaaS 订阅的企业/代账公司，或私有化部署主体）。"""

    __tablename__ = "tenants"
    __table_args__ = (
        CheckConstraint(
            "plan IN ('FREE','STARTER','PRO','ENTERPRISE','ON_PREMISE')",
            name="plan_valid",
        ),
        CheckConstraint(
            "status IN ('ACTIVE','SUSPENDED','EXPIRED')",
            name="status_valid",
        ),
        CheckConstraint("max_books >= 1", name="max_books_positive"),
        CheckConstraint("max_members >= 1", name="max_members_positive"),
        CheckConstraint("storage_quota_mb >= 1", name="storage_quota_positive"),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    plan: Mapped[str] = mapped_column(String(32), nullable=False, default=TenantPlan.FREE.value)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=TenantStatus.ACTIVE.value
    )
    max_books: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_members: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    storage_quota_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=1024)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    members: Mapped[list["TenantMember"]] = relationship(back_populates="tenant")


class User(Base, UUIDMixin, TimestampMixin):
    """平台用户账号（可归属多个租户，支持代账多公司协作）。"""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    full_name: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    memberships: Mapped[list["TenantMember"]] = relationship(back_populates="user")


class TenantMember(Base, UUIDMixin, TimestampMixin):
    """租户成员关系与角色绑定。"""

    __tablename__ = "tenant_members"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_tenant_members_tenant_user"),
        CheckConstraint(
            "role IN ('OWNER','ADMIN','CHIEF_ACCOUNTANT','ACCOUNTANT','CASHIER','VIEWER')",
            name="role_valid",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, default=MemberRole.VIEWER.value)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    tenant: Mapped["Tenant"] = relationship(back_populates="members")
    user: Mapped["User"] = relationship(back_populates="memberships")
