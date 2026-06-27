"""Application settings (pydantic-settings). Single source of env truth.

Dev-friendly defaults so the app imports without a .env; prod is guarded
(`_forbid_insecure_prod`) so it refuses to boot with the default JWT secret
or with SMS dev-mode left on.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_JWT_SECRET = "dev-insecure-change-me-not-for-production"  # noqa: S105 — dev default, prod-guarded


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = "dev"

    # Datastores
    database_url: str = "postgresql+asyncpg://swap:change-me@localhost:5432/swap"
    redis_url: str = "redis://localhost:6379/0"

    # JWT
    jwt_secret: str = _DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_min: int = 30
    refresh_token_ttl_days: int = 30

    # SMS auth (D-11: SMS on HOLD — dev mode returns the code to the client)
    sms_dev_mode: bool = True
    sms_code_length: int = 4
    sms_code_ttl_sec: int = 600
    sms_max_requests_per_day: int = 3
    sms_max_verify_attempts: int = 5
    sms_resend_cooldown_sec: int = 60
    sms_lockout_sec: int = 1800  # 30-min lockout after max failed verify attempts

    # 152-ФЗ consent version captured at first verification
    consent_version: str = "1.0"

    # Economy (D-01: signup bonus = 9, ×3 scale)
    signup_bonus_points: int = 9

    # Deal disputes (D-22: confirmed fraud → rating penalty + temp-ban; magnitudes owner-locked,
    # ban window tunable). The penalty feeds User.rating_penalty; rating recomputes around it.
    fraud_rating_penalty: float = 1.0
    fraud_ban_days: int = 30

    # Deal timeouts + cancel penalties (D-20/D-22/D-26; Settings-tunable, no migration).
    deal_request_timeout_hours: int = 6  # T1c accept window (owner-locked 6ч)
    deal_agreed_timeout_hours: int = 72  # T5 AGREED backstop
    deal_giver_confirmed_timeout_hours: int = 72  # T6 auto-settle in the giver's favour
    deal_reminder_hours: list[int] = [4, 24, 48, 71]  # receiver reminder ladder (D-26 M-1)
    giver_cancel_penalty: float = 0.1  # T4a giver-cancel after accept (D-22)
    receiver_cancel_penalty: float = 0.05  # T4b receiver-cancel (D-22)
    agreed_timeout_penalty: float = 0.05  # T5 backstop, receiver unconditional (D-22)

    # Storage (Sprint 2, D-06: Timeweb S3 prod, MinIO dev, memory in tests)
    storage_backend: str = "memory"  # "s3" | "memory"
    s3_endpoint: str = "http://localhost:9000"
    s3_region: str = "ru-central1"
    s3_bucket: str = "swap-photos"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"  # noqa: S105 — MinIO dev default; real creds via env
    presigned_url_ttl_sec: int = 3600
    max_photos: int = 5
    max_photo_bytes: int = 8 * 1024 * 1024
    image_max_dimension: int = 1200

    # Neuromoderation (Sprint 2 stub; real provider in Sprint 7, D-05)
    neuro_provider: str = "stub"

    # Rate limits (D-04: right-swipe antibot, Valkey sliding-window; tunable w/o migration)
    swipe_rate_user_per_window: int = 20
    swipe_rate_user_window_sec: int = 3600
    swipe_burst_user_per_window: int = 10
    swipe_burst_user_window_sec: int = 300
    swipe_rate_ip_per_window: int = 100
    swipe_rate_ip_window_sec: int = 3600

    # CORS — landing (5173) + Expo dev (8081)
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:8081",
        "http://localhost:19006",
    ]

    @property
    def is_prod(self) -> bool:
        return self.environment.lower() in {"prod", "production"}

    @model_validator(mode="after")
    def _forbid_insecure_prod(self) -> Settings:
        if self.is_prod:
            if self.jwt_secret == _DEFAULT_JWT_SECRET:
                raise ValueError("JWT_SECRET must be set in production (not the dev default).")
            if len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be >= 32 chars in prod (openssl rand -hex 32).")
            if self.sms_dev_mode:
                raise ValueError("SMS_DEV_MODE must be false in production (it leaks auth codes).")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
