from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "CX-BOT"
    app_env: str = "local"
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"
    gemini_api_key: SecretStr | None = None
    gemini_provider: Literal["developer_api", "vertex_ai"] = "developer_api"
    gemini_model: str = "gemini-3.8-flash"
    google_cloud_project: str | None = None
    google_cloud_location: str = "global"
    gemini_request_timeout_ms: int = Field(default=20000, ge=1000, le=60000)
    gemini_retry_attempts: int = Field(default=2, ge=1, le=3)
    agency_profile: str = (
        "You are the customer assistant for a marketing agency. "
        "Use only active services and verified agency knowledge supplied from the database. "
        "Do not guess services, pricing, policies or commitments; ask the team to confirm "
        "details that are not in the verified agency context."
    )
    agent_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: SecretStr | None = None
    telegram_agent_enabled: bool = False
    telegram_production_rollout_approved: bool = False
    telegram_allowed_user_id: int | None = None
    telegram_customer_access_mode: Literal["allowlist", "public"] = "allowlist"
    telegram_register_webhook_on_startup: bool = False
    telegram_webhook_url: str | None = None
    agency_timezone: str = "Africa/Nairobi"
    database_url: SecretStr | None = None
    supabase_url: str | None = None
    supabase_anon_key: SecretStr | None = None
    staff_demo_password_auth_enabled: bool = False

    @field_validator("agency_timezone")
    @classmethod
    def validate_agency_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("AGENCY_TIMEZONE must be a valid IANA timezone.") from exc
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
