"""Phase 8 私有化离线签名 License 数据表迁移。

Revision ID: 20261222_0007
Revises: 20261221_0006
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261222_0007"
down_revision: str | None = "20261221_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "system_licenses",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("license_id", sa.String(length=64), nullable=False),
        sa.Column("licensee_name", sa.String(length=128), nullable=False),
        sa.Column("deployment_mode", sa.String(length=16), nullable=False),
        sa.Column("plan", sa.String(length=32), nullable=False),
        sa.Column("max_books", sa.Integer(), nullable=False),
        sa.Column("max_members", sa.Integer(), nullable=False),
        sa.Column("storage_quota_mb", sa.Integer(), nullable=False),
        sa.Column("features", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hardware_fingerprint", sa.String(length=128), nullable=False),
        sa.Column("raw_license", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "deployment_mode IN ('SAAS','ON_PREMISE')",
            name=op.f("ck_system_licenses_deployment_mode_valid"),
        ),
        sa.CheckConstraint(
            "plan IN ('FREE','STARTER','PRO','ENTERPRISE','ON_PREMISE')",
            name=op.f("ck_system_licenses_plan_valid"),
        ),
        sa.CheckConstraint("max_books >= 1", name=op.f("ck_system_licenses_max_books_positive")),
        sa.CheckConstraint(
            "max_members >= 1", name=op.f("ck_system_licenses_max_members_positive")
        ),
        sa.CheckConstraint(
            "storage_quota_mb >= 1", name=op.f("ck_system_licenses_storage_quota_positive")
        ),
        sa.CheckConstraint(
            "expires_at > issued_at", name=op.f("ck_system_licenses_expires_after_issued")
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            name=op.f("fk_system_licenses_uploaded_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_system_licenses")),
        sa.UniqueConstraint("license_id", name=op.f("uq_system_licenses_license_id")),
    )
    op.create_index(op.f("ix_system_licenses_license_id"), "system_licenses", ["license_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_system_licenses_license_id"), table_name="system_licenses")
    op.drop_table("system_licenses")
