"""Load environment configuration for FastAPI, SQLAlchemy and future authentication.

Both root and backend .env files are supported. Real environment variables win;
backend/.env overrides the root file so each developer can configure locally.
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import EmailStr, Field, HttpUrl, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Validate infrastructure settings without requiring optional providers."""

    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8", extra="ignore",
    )
    app_name: str = "FirstGear API"
    app_env: str = "development"
    debug: bool = False
    database_url: str = "postgresql+psycopg://firstgear:firstgear_local@127.0.0.1:5432/firstgear"
    session_expire_minutes: int = Field(default=30, ge=1)
    session_cookie_secure: bool = False
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    upload_dir: Path = BACKEND_DIR / "private_uploads"
    api_prefix: str = "/api/v1"
    frontend_dist: Path | None = None
    firstgear_owner_setup_code: SecretStr | None = Field(default=None, min_length=24, max_length=128)
    public_app_url: HttpUrl | None = None
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "tls", "local"] = "starttls"
    smtp_sender: EmailStr | None = None
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None

    @field_validator("firstgear_owner_setup_code", mode="before")
    @classmethod
    def empty_setup_code_is_disabled(cls, value):
        return None if value == "" else value

    @field_validator("database_url", mode="before")
    @classmethod
    def use_psycopg(cls, value: str) -> str:
        # Managed databases supply a generic PostgreSQL URL.
        for scheme in ("postgresql://", "postgres://"):
            if value.startswith(scheme):
                return "postgresql+psycopg://" + value[len(scheme):]
        return value


@lru_cache
def get_settings() -> Settings:
    """Reuse validated settings during the process lifetime."""
    return Settings()
