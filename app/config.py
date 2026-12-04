from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr, field_validator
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
    google_cloud_project: str | None = None
    google_cloud_location: str = "africa-south1"
    vertex_ai_model: str | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash"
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
    telegram_allowed_user_id: int | None = None
    telegram_customer_access_mode: Literal["allowlist", "public"] = "allowlist"
    agency_timezone: str = "Africa/Nairobi"
    cloud_tasks_location: str | None = None
    cloud_tasks_queue: str | None = None
    telegram_task_target_url: str | None = None
    telegram_task_service_account_email: str | None = None
    telegram_task_oidc_audience: str | None = None
    database_url: SecretStr | None = None

    @field_validator("agency_timezone")
    @classmethod
    def validate_agency_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("AGENCY_TIMEZONE must be a valid IANA timezone.") from exc
        return value

    @field_validator("telegram_task_target_url", "telegram_task_oidc_audience")
    @classmethod
    def require_https_for_task_urls(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("https://"):
            raise ValueError("Cloud Tasks URLs must use HTTPS")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
