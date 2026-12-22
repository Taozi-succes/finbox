"""Ed25519 私有化离线 License 签发与验签引擎。"""

import base64
import hashlib
import json
import math
import platform
import socket
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from finbox.core.config import get_settings
from finbox.core.responses import ForbiddenAppError, ValidationAppError

LICENSE_PREFIX = "FINBOX-LIC-V1"
VALID_PLANS = frozenset({"FREE", "STARTER", "PRO", "ENTERPRISE", "ON_PREMISE"})
VALID_MODES = frozenset({"SAAS", "ON_PREMISE"})


@dataclass(frozen=True, slots=True)
class VerifiedLicense:
    license_id: str
    licensee_name: str
    deployment_mode: str
    plan: str
    max_books: int
    max_members: int
    storage_quota_mb: int
    features: list[str]
    issued_at: datetime
    expires_at: datetime
    hardware_fingerprint: str
    days_remaining: int


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def _canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def _parse_iso_datetime(val: Any, field_name: str) -> datetime:
    if not isinstance(val, str) or not val.strip():
        raise ValidationAppError(
            f"License 字段 {field_name} 缺失或格式非法",
            error_code="LICENSE_INVALID_FORMAT",
        )
    text = val.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationAppError(
            f"License 时间字段 {field_name} 解析失败",
            error_code="LICENSE_INVALID_FORMAT",
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def generate_keypair() -> tuple[str, str]:
    """生成 Ed25519 密钥对，返回 (private_key_pem, public_key_pem)。"""
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    return private_pem, public_pem


def compute_machine_fingerprint() -> str:
    """计算宿主机/容器硬件指纹（支持配置覆盖，用于私有化绑定）。"""
    settings = get_settings()
    if settings.machine_fingerprint_override.strip():
        return settings.machine_fingerprint_override.strip().upper()
    raw = f"{socket.gethostname()}|{platform.node()}|{platform.machine()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24].upper()


def load_configured_public_key_pem() -> str:
    """读取配置的 Ed25519 公钥 PEM，自动还原字面量换行符。"""
    raw = get_settings().license_public_key_pem.strip()
    if not raw:
        return ""
    return raw.replace("\\n", "\n")


def sign_license(payload: dict[str, Any], private_key_pem: str) -> str:
    """使用 Ed25519 私钥离线签发 License 令牌。"""
    private_key = serialization.load_pem_private_key(
        private_key_pem.replace("\\n", "\n").encode("ascii"),
        password=None,
    )
    if not isinstance(private_key, Ed25519PrivateKey):
        raise ValueError("仅支持 Ed25519 私钥")
    payload_bytes = _canonical_json_bytes(payload)
    signature = private_key.sign(payload_bytes)
    return f"{LICENSE_PREFIX}.{_b64url_encode(payload_bytes)}.{_b64url_encode(signature)}"


def verify_license(
    token: str,
    *,
    public_key_pem: str,
    now: datetime | None = None,
    machine_fingerprint: str | None = None,
) -> VerifiedLicense:
    """严格校验离线 License 格式、Ed25519 签名、配额字段、硬件指纹与有效期。"""
    cleaned = "".join(token.strip().split())
    parts = cleaned.split(".")
    if len(parts) != 3 or parts[0] != LICENSE_PREFIX:
        raise ValidationAppError(
            f"License 格式无效，必须以 {LICENSE_PREFIX} 开头且包含三段内容",
            error_code="LICENSE_INVALID_FORMAT",
        )
    try:
        payload_bytes = _b64url_decode(parts[1])
        sig_bytes = _b64url_decode(parts[2])
    except Exception as exc:
        raise ValidationAppError(
            "License Base64URL 解码失败", error_code="LICENSE_INVALID_FORMAT"
        ) from exc

    try:
        pub_key = serialization.load_pem_public_key(
            public_key_pem.replace("\\n", "\n").encode("ascii")
        )
    except Exception as exc:
        raise ValidationAppError(
            "服务端 License 公钥配置无效", error_code="LICENSE_PUBLIC_KEY_INVALID"
        ) from exc
    if not isinstance(pub_key, Ed25519PublicKey):
        raise ValidationAppError(
            "服务端 License 公钥必须为 Ed25519 格式",
            error_code="LICENSE_PUBLIC_KEY_INVALID",
        )

    try:
        pub_key.verify(sig_bytes, payload_bytes)
    except InvalidSignature as exc:
        raise ValidationAppError(
            "License 数字签名校验失败，令牌可能被篡改或公钥不匹配",
            error_code="LICENSE_SIGNATURE_INVALID",
        ) from exc

    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationAppError(
            "License 载荷 JSON 解析失败", error_code="LICENSE_INVALID_FORMAT"
        ) from exc
    if not isinstance(payload, dict):
        raise ValidationAppError(
            "License 载荷必须为 JSON 对象", error_code="LICENSE_INVALID_FORMAT"
        )

    license_id = str(payload.get("license_id", "")).strip()
    licensee_name = str(payload.get("licensee_name", "")).strip()
    deployment_mode = str(payload.get("deployment_mode", "ON_PREMISE")).strip().upper()
    plan = str(payload.get("plan", "")).strip().upper()
    hw_fp = str(payload.get("hardware_fingerprint", "") or "").strip().upper()

    if not license_id or not licensee_name:
        raise ValidationAppError(
            "License 缺少 license_id 或 licensee_name", error_code="LICENSE_INVALID_FORMAT"
        )
    if deployment_mode not in VALID_MODES:
        raise ValidationAppError(
            f"License deployment_mode 非法：{deployment_mode}",
            error_code="LICENSE_INVALID_FORMAT",
        )
    if plan not in VALID_PLANS:
        raise ValidationAppError(
            f"License plan 非法：{plan}", error_code="LICENSE_INVALID_FORMAT"
        )

    try:
        max_books = int(payload["max_books"])
        max_members = int(payload["max_members"])
        storage_quota_mb = int(payload["storage_quota_mb"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationAppError(
            "License 配额字段缺失或格式非法", error_code="LICENSE_INVALID_FORMAT"
        ) from exc
    if max_books < 1 or max_members < 1 or storage_quota_mb < 1:
        raise ValidationAppError(
            "License 配额数值必须大于等于 1", error_code="LICENSE_INVALID_FORMAT"
        )

    raw_features = payload.get("features") or []
    if not isinstance(raw_features, list):
        raise ValidationAppError(
            "License features 必须为数组", error_code="LICENSE_INVALID_FORMAT"
        )
    features = sorted({str(f).strip() for f in raw_features if str(f).strip()})

    issued_at = _parse_iso_datetime(payload.get("issued_at"), "issued_at")
    expires_at = _parse_iso_datetime(payload.get("expires_at"), "expires_at")
    if expires_at <= issued_at:
        raise ValidationAppError(
            "License 到期时间必须晚于签发时间", error_code="LICENSE_INVALID_FORMAT"
        )

    current_fp = (machine_fingerprint or compute_machine_fingerprint()).strip().upper()
    if hw_fp and hw_fp != current_fp:
        raise ForbiddenAppError(
            f"License 硬件指纹不匹配（授权指纹 {hw_fp}，当前机器 {current_fp}）",
            error_code="LICENSE_FINGERPRINT_MISMATCH",
            details={"expected_fingerprint": hw_fp, "current_fingerprint": current_fp},
        )

    ref_now = (now or datetime.now(UTC)).astimezone(UTC)
    if ref_now < issued_at:
        raise ForbiddenAppError(
            f"License 尚未生效（生效时间：{issued_at.isoformat()}）",
            error_code="LICENSE_NOT_YET_VALID",
        )
    if ref_now > expires_at:
        raise ForbiddenAppError(
            f"License 已过期（到期时间：{expires_at.isoformat()}）",
            error_code="LICENSE_EXPIRED",
            details={"expires_at": expires_at.isoformat()},
        )

    days_remaining = max(0, math.ceil((expires_at - ref_now).total_seconds() / 86400))
    return VerifiedLicense(
        license_id=license_id,
        licensee_name=licensee_name,
        deployment_mode=deployment_mode,
        plan=plan,
        max_books=max_books,
        max_members=max_members,
        storage_quota_mb=storage_quota_mb,
        features=features,
        issued_at=issued_at,
        expires_at=expires_at,
        hardware_fingerprint=hw_fp,
        days_remaining=days_remaining,
    )
