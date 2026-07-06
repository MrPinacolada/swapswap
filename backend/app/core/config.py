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
_DEFAULT_ITEM_GEO_SECRET = "dev-item-geo-secret-change-me"  # noqa: S105 — dev default, prod-guarded (B-55)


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

    # 152-ФЗ consent version captured at first verification (D-28). A MAJOR bump (leading
    # digit) forces re-consent at next verify; the server validates the per-purpose flags.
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
    # Avatar (B-04): capped below item photos; square-ish 512px long side. Stays RF-resident,
    # never sent to the foreign moderation provider (legal: avatar = ordinary PD, not biometric).
    avatar_max_bytes: int = 5 * 1024 * 1024
    avatar_max_dimension: int = 512

    # Neuromoderation (D-05/D-29). `neuro_provider` is the kill-switch: "stub" (dev/test
    # default + revert target) | "gemini" (Google, FOREIGN/trans-border) | "anthropic" (Claude
    # vision, FOREIGN/trans-border). For anthropic, leave neuro_endpoint/neuro_model_id at the
    # Gemini defaults and they auto-resolve to https://api.anthropic.com + claude-sonnet-5; override
    # to point at a proxy (e.g. KZ) or pick claude-haiku-4-5-20251001. NEURO_API_KEY = the active
    # provider's key. Real-provider creds are env-only + prod-guarded (see _forbid_insecure_prod).
    neuro_provider: str = "stub"
    neuro_endpoint: str = "https://generativelanguage.googleapis.com"
    neuro_model_id: str = "gemini-flash-lite-latest"
    neuro_api_key: str = ""  # SECRET — env only, never committed (.env.example placeholder)
    neuro_timeout_sec: int = 30  # < p90 budget; timeout → manual queue (D-29 cost-guard)
    neuro_no_train: bool = True  # foreign provider MUST NOT train on users' photos
    # D-27: <threshold confidence (per axis) → manual review queue. Tunable, no migration.
    moderation_confidence_threshold: float = 0.80
    # B-53: resubmit attempts per item (was a route literal). The clarify-tap resubmit CONSUMES
    # this too — the counter doubles as an anti-injection/anti-spend rate limit (security gate).
    item_max_resubmits: int = 2
    # B-53 cost-guard: the escalation ladder multiplies vision calls (≤6/pass, ≤$0.75/item), so
    # per-USER spend must be bounded — daily create+resubmit cap (Valkey day-bucket, like try-on).
    # Generous: a decluttering session of 25 uploads in an afternoon is a TARGET persona, not abuse.
    items_max_uploads_per_day: int = 30
    # B-55: secret keying the per-item location-obfuscation shift (SECRET — env only, ротируемый,
    # НЕ jwt_secret). Without it the public «примерно здесь» circle could be reversed to the true
    # pickup point. Dev default is non-secret; prod MUST override (validated below).
    item_geo_secret: str = _DEFAULT_ITEM_GEO_SECRET

    # Virtual try-on (B-13/D-37). `tryon_provider` is the kill-switch: "disabled" (dev/test
    # default + revert target, no foreign call) | "fashn" (alpha real provider, fashn.ai —
    # FOREIGN/trans-border, reached via a KZ pass-through proxy; see memory ai-providers-kz-vps).
    # The body photo = sensitive PD: stored RF-first (Timeweb, ст.18 ч.5), EXIF-stripped, then
    # DELETED right after the result is fetched (delete-after-fetch). Цель 5 consent
    # (User.tryon_consent) gates every call; creds env-only + prod-guarded.
    tryon_provider: str = "disabled"  # "disabled" | "fashn"
    tryon_endpoint: str = "https://api.fashn.ai"  # base URL (or the KZ pass-through proxy)
    tryon_api_key: str = ""  # SECRET — env only, never committed
    tryon_model_id: str = "tryon-v1.6"  # fashn model name
    tryon_timeout_sec: int = 60  # run+poll budget; timeout → user-facing retry (no charge kept)
    tryon_no_train: bool = True  # foreign provider MUST NOT train on body photos
    tryon_max_per_user_per_day: int = 5  # cost-guard (~$0.075/successful call, D-37); Valkey daily
    tryon_poll_interval_sec: float = 1.5  # fashn status poll cadence

    # Rate limits (D-04: right-swipe antibot, Valkey sliding-window; tunable w/o migration)
    swipe_rate_user_per_window: int = 20
    swipe_rate_user_window_sec: int = 3600
    swipe_burst_user_per_window: int = 10
    swipe_burst_user_window_sec: int = 300
    swipe_rate_ip_per_window: int = 100
    swipe_rate_ip_window_sec: int = 3600

    # /auth/refresh throttle (B-07): per-IP, blocks DoS + brute-forcing the JWT secret. Generous
    # for legit clients (one refresh per ~access-TTL), tight enough to choke a guesser.
    auth_refresh_ip_per_window: int = 30
    auth_refresh_ip_window_sec: int = 300

    # Retention workers (D-32, Sprint 8). Tunable, no migration.
    photo_purge_days: int = 7  # delete S3 photos N days after item terminal (HANDED_OVER/REJECTED)
    chat_purge_days: int = 90  # delete chat N days after deal terminal (COMPLETED/CANCELLED)
    phone_pseudonymize_days: int = 30  # pseudonymize phone N days after account deletion
    phone_hash_ttl_days: int = 365  # keep the salted hash 12 months for anti-fraud, then purge
    phone_hash_salt: str = ""  # SECRET — HMAC salt for phone pseudonymization (prod-guarded)
    retention_batch_size: int = 500
    photo_purge_batch_size: int = 200
    swipe_left_retention_days: int = 7  # physical cleanup of old left-swipes

    # Left-swipe recovery (D-31, Sprint 8). Tunable, no migration.
    swipe_missed_window_hours: int = 72
    swipe_missed_max: int = 10

    # Push (D-10/D-30, Sprint 8). Kill-switch: "noop" (dev/test default, no delivery) |
    # "rustore" (RuStore Universal SDK primary + FCM data-only fallback). Creds env-only,
    # prod-guarded. Payload is event_type + entity_id ONLY (no PD).
    push_provider: str = "noop"
    push_rustore_project_id: str = ""  # SECRET
    push_rustore_service_token: str = ""  # SECRET
    push_fcm_server_key: str = ""  # SECRET — FCM data-only fallback

    # CORS — landing (5173) + Expo dev (8081)
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:8081",
        "http://localhost:19006",
    ]

    @property
    def is_prod(self) -> bool:
        return self.environment.lower() in {"prod", "production"}

    @property
    def neuro_is_trans_border(self) -> bool:
        """True unless the provider is on the explicit RF-resident allowlist (ст.12 152-ФЗ).
        FAIL-CLOSED (D-34, L3): a new/unknown provider is assumed trans-border so the ст.12
        gate fires by default; adding an RF-resident provider is a reviewable code change."""
        return self.neuro_provider not in {"stub", "yandex_vision"}

    @model_validator(mode="after")
    def _forbid_insecure_prod(self) -> Settings:
        if self.is_prod:
            if self.jwt_secret == _DEFAULT_JWT_SECRET:
                raise ValueError("JWT_SECRET must be set in production (not the dev default).")
            if len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be >= 32 chars in prod (openssl rand -hex 32).")
            if self.sms_dev_mode:
                raise ValueError("SMS_DEV_MODE must be false in production (it leaks auth codes).")
            # B-55: the geo-obfuscation secret guards users' real pickup points — a leaked/default
            # secret lets the public circle be reversed to the home address (physical-safety risk).
            if (
                self.item_geo_secret == _DEFAULT_ITEM_GEO_SECRET
                or len(self.item_geo_secret) < 32
            ):
                raise ValueError(
                    "ITEM_GEO_SECRET must be set in prod (>= 32 chars, not the dev default)."
                )
            # Neuromoderation prod-guards (D-29, license-engineer checklist).
            if self.neuro_provider != "stub":
                if not self.neuro_api_key or not self.neuro_endpoint:
                    raise ValueError(
                        "NEURO_API_KEY and NEURO_ENDPOINT must be set in prod for a real "
                        "moderation provider."
                    )
                if self.neuro_is_trans_border and not self.neuro_no_train:
                    raise ValueError(
                        "NEURO_NO_TRAIN must be true for a trans-border provider in prod "
                        "(no training on users' photos)."
                    )
            else:
                # Stub auto-approves everything → a prohibited-content hole in prod. Loud,
                # non-fatal (allows a pre-provider deploy); wire a real provider before launch.
                import warnings

                warnings.warn(
                    "neuro_provider=stub in production: ALL uploads auto-approve, no prohibited "
                    "screening. Wire a real provider before public testing (D-29).",
                    stacklevel=2,
                )
            # Try-on prod-guards (B-13/D-37, mirrors the neuro checklist). A live foreign provider
            # needs creds + endpoint; no-train is mandatory for a sensitive-PD trans-border call.
            if self.tryon_provider != "disabled":
                if not self.tryon_api_key or not self.tryon_endpoint:
                    raise ValueError(
                        "TRYON_API_KEY and TRYON_ENDPOINT must be set in prod when "
                        "tryon_provider is enabled (B-13)."
                    )
                if not self.tryon_no_train:
                    raise ValueError(
                        "TRYON_NO_TRAIN must be true for the foreign try-on provider in prod "
                        "(no training on users' body photos, D-37)."
                    )
            # Push prod-guard (D-30): a real provider must be fully configured.
            if self.push_provider == "rustore" and not (
                self.push_rustore_project_id and self.push_rustore_service_token
            ):
                raise ValueError(
                    "PUSH_RUSTORE_PROJECT_ID and PUSH_RUSTORE_SERVICE_TOKEN must be set in prod "
                    "when push_provider=rustore."
                )
            # Phone-pseudonymization needs a real HMAC salt (D-32) — without it the retention
            # worker can't honor the published Privacy Policy. Refuse to boot.
            if not self.phone_hash_salt:
                raise ValueError(
                    "PHONE_HASH_SALT must be set in production (retention pseudonymization, D-32)."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
