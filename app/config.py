from functools import lru_cache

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
    agent_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: SecretStr | None = None
    telegram_agent_enabled: bool = False
    erpnext_base_url: str | None = None
    erpnext_api_key: SecretStr | None = None
    erpnext_api_secret: SecretStr | None = None
    database_url: SecretStr | None = None

    @field_validator("erpnext_base_url")
    @classmethod
    def normalize_erpnext_url(cls, value: str | None) -> str | None:
        return value.rstrip("/") if value else value


@lru_cache
def get_settings() -> Settings:
    return Settings()
