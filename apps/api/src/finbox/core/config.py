"""FinBox 全局配置管理（基于 Pydantic Settings）。"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# apps/api/src/finbox/core/config.py -> repo root at parents[5]
REPO_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"
DEFAULT_TAX_RULES_DIR = REPO_ROOT / "packages" / "tax-rules"


class Settings(BaseSettings):
    """应用运行时配置。"""

    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    deployment_mode: Literal["SAAS", "ON_PREMISE"] = "SAAS"
    app_env: str = "development"
    app_name: str = "FinBox"
    app_version: str = "0.1.0"
    debug: bool = False
    log_level: str = "INFO"

    database_url: str = (
        "postgresql+asyncpg://finbox:finbox_dev_password@127.0.0.1:15432/finbox"
    )
    test_database_url: str = (
        "postgresql+asyncpg://finbox:finbox_dev_password@127.0.0.1:15432/finbox_test"
    )
    redis_url: str = "redis://127.0.0.1:16379/0"

    s3_endpoint_url: str = "http://127.0.0.1:19000"
    s3_access_key: str = "finbox_s3_key"
    s3_secret_key: str = "finbox_s3_secret"
    s3_bucket: str = "finbox-attachments"
    s3_region: str = "cn-hangzhou"
    max_attachment_size_bytes: int = 20 * 1024 * 1024
    pdf_browser_path: str | None = None

    jwt_secret_key: str = "change-me-in-production-finbox-jwt-secret-key-2026"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 120
    jwt_refresh_token_expire_days: int = 7

    # 私有化离线 License 校验（Ed25519）
    license_public_key_pem: str = ""
    license_file_path: str = ""
    machine_fingerprint_override: str = ""

    # 可选 LLM 兼容接口（用于合同条款智能提取；未配置时自动降级到内置规则引擎）
    finbox_llm_api_key: str = ""
    finbox_llm_base_url: str = "https://api.deepseek.com/v1"
    finbox_llm_model: str = "deepseek-chat"
    finbox_llm_timeout_seconds: float = 25.0

    api_host: str = "127.0.0.1"
    api_port: int = 8100
    cors_origins: str = "http://localhost:3100,http://127.0.0.1:3100"

    tax_rules_dir: Path = Field(default=DEFAULT_TAX_RULES_DIR)

    @field_validator("tax_rules_dir", mode="before")
    @classmethod
    def _resolve_tax_rules_dir(cls, value: str | Path | None) -> Path:
        if not value:
            return DEFAULT_TAX_RULES_DIR
        path = Path(value)
        if not path.is_absolute():
            return (REPO_ROOT / path).resolve()
        return path

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """获取单例配置实例。"""
    return Settings()
