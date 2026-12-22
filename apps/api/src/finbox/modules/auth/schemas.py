"""认证与会话 Pydantic 模型定义。"""

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_RE.match(cleaned):
        raise ValueError("邮箱格式不正确")
    return cleaned


class RegisterRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=64)
    tenant_name: str = Field(min_length=2, max_length=128)
    phone: str | None = Field(default=None, max_length=32)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, v: str) -> str:
        return _normalize_email(v)

    @field_validator("full_name", "tenant_name")
    @classmethod
    def _strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned

    @field_validator("phone")
    @classmethod
    def _normalize_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=1, max_length=128)
    tenant_id: uuid.UUID | None = None

    @field_validator("email")
    @classmethod
    def _validate_email(cls, v: str) -> str:
        return _normalize_email(v)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10, max_length=512)
    tenant_id: uuid.UUID | None = None


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=10, max_length=512)


class UserSummary(BaseModel):
    id: uuid.UUID
    email: str
    phone: str | None = None
    full_name: str
    is_active: bool
    last_login_at: datetime | None = None


class TenantSummary(BaseModel):
    id: uuid.UUID
    name: str
    code: str
    plan: str
    status: str
    max_books: int
    max_members: int
    storage_quota_mb: int
    features: list[str]
    expires_at: datetime | None = None
    subscription_expired: bool = False


class MembershipSummary(BaseModel):
    tenant_id: uuid.UUID
    tenant_name: str
    tenant_code: str
    plan: str
    role: str


class AuthTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserSummary
    active_tenant: TenantSummary
    active_role: str
    memberships: list[MembershipSummary]


class MeResponse(BaseModel):
    user: UserSummary
    active_tenant: TenantSummary
    active_role: str
    memberships: list[MembershipSummary]


class UpdateProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=64)
    phone: str | None = Field(default=None, max_length=32)

    @field_validator("full_name")
    @classmethod
    def _strip_full_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("姓名不能为空")
        return cleaned

    @field_validator("phone")
    @classmethod
    def _normalize_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    confirm_email: str = Field(min_length=3, max_length=255)
    destroy_solo_tenants: bool = False


class DeleteAccountResponse(BaseModel):
    deleted: bool
    purged_tenants: list[str]
