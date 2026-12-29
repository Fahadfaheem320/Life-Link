"""Environment-based configuration classes for LifeLink."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _normalize_database_url(raw_url: str | None) -> str:
    if not raw_url:
        return f"sqlite:///{(INSTANCE_DIR / 'lifelink.db').as_posix()}"
    # Heroku/legacy provider URL compatibility
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql+psycopg://", 1)
    if raw_url.startswith("postgresql://"):
        return raw_url.replace("postgresql://", "postgresql+psycopg://", 1)
    # Keep relative sqlite:///lifelink.db inside instance/
    if raw_url == "sqlite:///lifelink.db":
        return f"sqlite:///{(INSTANCE_DIR / 'lifelink.db').as_posix()}"
    return raw_url


class BaseConfig:
    """Shared base configuration."""

    APP_NAME = "LifeLink"
    SECRET_KEY = os.getenv("SECRET_KEY") or ""
    SQLALCHEMY_DATABASE_URI = _normalize_database_url(os.getenv("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
    }

    # Security & session cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", False)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    REMEMBER_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", False)
    REMEMBER_COOKIE_DURATION = timedelta(days=14)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    PREFERRED_URL_SCHEME = os.getenv("PREFERRED_URL_SCHEME", "http")
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB request limit

    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = _env_int("WTF_CSRF_TIME_LIMIT", 3600)

    # Domain policies
    AVAILABILITY_STALE_DAYS = _env_int("AVAILABILITY_STALE_DAYS", 30)
    DEFAULT_REQUEST_EXPIRY_DAYS = _env_int("DEFAULT_REQUEST_EXPIRY_DAYS", 7)
    MAX_EMERGENCY_EXPIRY_DAYS = _env_int("MAX_EMERGENCY_EXPIRY_DAYS", 3)
    MAX_MATCH_NOTIFICATIONS = _env_int("MAX_MATCH_NOTIFICATIONS", 50)
    LOGIN_RATE_LIMIT_MAX = _env_int("LOGIN_RATE_LIMIT_MAX", 10)
    LOGIN_RATE_LIMIT_WINDOW_SECONDS = _env_int("LOGIN_RATE_LIMIT_WINDOW_SECONDS", 900)
    REQUEST_RATE_LIMIT_MAX = _env_int("REQUEST_RATE_LIMIT_MAX", 10)
    REQUEST_RATE_LIMIT_WINDOW_SECONDS = _env_int("REQUEST_RATE_LIMIT_WINDOW_SECONDS", 3600)
    ITEMS_PER_PAGE = _env_int("ITEMS_PER_PAGE", 12)
    RECOVERY_TOKEN_EXPIRY_HOURS = _env_int("RECOVERY_TOKEN_EXPIRY_HOURS", 24)

    # Optional public contact info (empty hides unconfigured values)
    SUPPORT_EMAIL = (os.getenv("SUPPORT_EMAIL") or "").strip()
    SUPPORT_PHONE = (os.getenv("SUPPORT_PHONE") or "").strip()
    SUPPORT_HOURS = (
        os.getenv("SUPPORT_HOURS") or "Monday - Saturday, 9:00 AM - 6:00 PM PKT"
    ).strip()

    # Logging
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
    LOG_TO_STDOUT = _env_bool("LOG_TO_STDOUT", True)


class DevelopmentConfig(BaseConfig):
    """Local development configuration."""

    DEBUG = True
    TESTING = False
    SECRET_KEY = os.getenv("SECRET_KEY") or "dev-only-ephemeral-key-change-in-env"


class TestingConfig(BaseConfig):
    """Automated testing configuration using isolated in-memory SQLite."""

    DEBUG = False
    TESTING = True
    SECRET_KEY = "testing-secret-key-not-for-production"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = True
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False
    LOGIN_RATE_LIMIT_MAX = 5
    REQUEST_RATE_LIMIT_MAX = 5
    LOG_LEVEL = "WARNING"


class ProductionConfig(BaseConfig):
    """Production configuration requiring an explicit secret key."""

    DEBUG = False
    TESTING = False
    SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", True)
    REMEMBER_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", True)

    @classmethod
    def validate(cls) -> None:
        secret = (os.getenv("SECRET_KEY") or cls.SECRET_KEY or "").strip()
        insecure_values = {
            "",
            "replace-with-a-64-character-random-hex-secret",
            "dev-only-ephemeral-key-change-in-env",
            "change-me",
        }
        if secret in insecure_values or len(secret) < 24:
            raise RuntimeError(
                "SECRET_KEY must be set to a strong random value (at least 24 characters) in production."
            )
        cls.SECRET_KEY = secret


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
