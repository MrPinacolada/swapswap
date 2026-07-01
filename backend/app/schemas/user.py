"""User contract (source of truth for the mobile TS mirror)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    phone: str
    name: str | None
    # B-04: presigned in the endpoint (the column stores an opaque storage key); null = no photo.
    avatar_url: str | None
    bio: str | None
    rating: float
    # B-04: COMPLETED deal count, shown as «N сделок» beside the rating (and <3 → «Новый участник»).
    deals_done: int
    city: str | None
    district: str | None
    # 152-ФЗ post-login consent gate (B-08): consent_required = no consent on file OR a stale
    # version. The mobile ConsentGate keys off this; it's re-read on every /users/me.
    consent_required: bool
    consent_version: str | None
    # Цель 5 (B-13): true once the user granted the try-on body-photo trans-border consent
    # (point-of-use). The mobile try-on flow keys off this — false → show the consent sheet first.
    tryon_consent: bool


class UserUpdate(BaseModel):
    """Partial profile update (B-04). The endpoint keys off `model_fields_set`, so only the
    fields actually sent change (a field set to "" clears it). district = geo-denied fallback,
    server-validated against the supported set; name/bio = profile fields; lat/lon range-clamped
    + geo-consent-gated."""

    district: str | None = None
    lat: float | None = None
    lon: float | None = None
    name: str | None = Field(default=None, max_length=120)
    # 120 cap mirrors User.bio headroom (160) minus margin (UX + 152-ФЗ minimization).
    bio: str | None = Field(default=None, max_length=120)


class TryOnConsentIn(BaseModel):
    """Point-of-use Цель 5 consent (B-13/D-37), submitted when the user first taps «Примерить».
    No per-purpose flags — granting this endpoint IS the affirmative act; platform is audit-only."""

    platform: str | None = None  # 'android' | 'ios' | 'web'


class ConsentIn(BaseModel):
    """152-ФЗ consent submitted AFTER login via POST /users/me/consent (B-08). age18 + tos are
    required-to-proceed; geo_pd / trans_border are optional (limited functionality, not a block).
    phone_pd is audit-only now (phone runs on contract basis ст.6 ч.1 п.5, not consent)."""

    version: str
    phone_pd: bool
    geo_pd: bool
    trans_border: bool
    age18: bool
    tos: bool
    platform: str | None = None  # 'android' | 'ios' | 'web'
