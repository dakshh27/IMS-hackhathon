"""Application configuration using Pydantic Settings."""

from functools import lru_cache
import os
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "InterviewFlow"
    APP_ENV: str = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    BASE_URL: str = os.getenv("RENDER_EXTERNAL_URL") or "http://localhost:8000"
    TIMEZONE: str = "Asia/Kolkata"
    DEBUG: bool = True

    SECRET_KEY: str = "interviewflow-hackathon-super-secret-jwt-key-2026"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720

    DATABASE_URL: str = (
        "mysql+pymysql://interviewflow:interviewflow_pass@mysql:3306/interviewflow_db?charset=utf8mb4"
    )

    SMTP_HOST: str = "mailpit"
    SMTP_PORT: int = 1025
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_USE_TLS: bool = False
    SMTP_USE_SSL: bool = False
    SMTP_FROM_EMAIL: str = "noreply@interviewflow.dev"
    SMTP_FROM_NAME: str = "InterviewFlow Scheduling"
    MAILPIT_API_URL: str = "http://mailpit:8025"
    EMAIL_DRY_RUN: bool = False

    REMINDER_CHECK_INTERVAL_SECONDS: int = 60
    REMINDER_LEAD_HOURS: int = 24
    ENABLE_SCHEDULER: bool = True
    AUTO_SEED_SAMPLE_DATA: bool = True

    FRONTEND_DIR: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=(
            str(Path(__file__).resolve().parents[2] / ".env"),
            str(Path(__file__).resolve().parents[1] / ".env"),
            ".env",
        ),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def resolved_frontend_dir(self) -> Path:
        if self.FRONTEND_DIR:
            return Path(self.FRONTEND_DIR).resolve()
        # Look relative to backend/app/config.py -> ../../frontend or /app/frontend in Docker
        candidates = [
            Path(__file__).resolve().parents[2] / "frontend",
            Path(__file__).resolve().parents[1] / "frontend",
            Path("/app/frontend"),
        ]
        for p in candidates:
            if p.exists():
                return p
        return candidates[0]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()
