"""Argon2id 密码哈希、JWT Access Token 与 Refresh Token 工具。"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from finbox.core.config import get_settings
from finbox.core.responses import AppException

_ph = PasswordHasher()


def hash_password(plain_password: str) -> str:
    """使用 Argon2id 对明文密码进行安全哈希。"""
    return _ph.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """验证明文密码与 Argon2id 哈希是否匹配。"""
    try:
        return _ph.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    role: str,
) -> tuple[str, int]:
    """签发短期 JWT Access Token，返回 (token, expires_in_seconds)。"""
    settings = get_settings()
    now = datetime.now(UTC)
    expires_seconds = settings.jwt_access_token_expire_minutes * 60
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "role": role,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_seconds)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_seconds


def decode_access_token(token: str) -> dict[str, Any]:
    """校验并解码 JWT Access Token。"""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppException(
            "登录令牌已过期，请重新登录或刷新令牌",
            error_code="TOKEN_EXPIRED",
            status_code=401,
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise AppException(
            "无效的身份令牌",
            error_code="UNAUTHORIZED",
            status_code=401,
        ) from exc

    if payload.get("type") != "access" or not payload.get("sub"):
        raise AppException(
            "身份令牌类型不合法",
            error_code="UNAUTHORIZED",
            status_code=401,
        )
    return payload


def generate_refresh_token() -> tuple[str, str, datetime]:
    """生成高熵 Refresh Token，返回 (raw_token, sha256_hash, expires_at)。"""
    settings = get_settings()
    raw = secrets.token_urlsafe(48)
    expires_at = datetime.now(UTC) + timedelta(days=settings.jwt_refresh_token_expire_days)
    return raw, hash_token(raw), expires_at


def hash_token(raw_token: str) -> str:
    """对 Refresh Token 进行 SHA-256 哈希存储。"""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
