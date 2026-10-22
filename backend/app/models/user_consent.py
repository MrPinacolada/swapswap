"""UserConsent — append-only audit record of 152-ФЗ consent (ст.9, D-28).

One row per consent event (registration, re-consent on version bump). Per-purpose booleans
prove WHICH purposes the subject accepted (geo + trans-border are separate purposes, ст.9 /
ст.12). `created_at` (from the mixin, server now()) is the authoritative capture timestamp.
doc_hash_* pin which document text the subject saw at that version. Never updated/deleted.
User.consent_given_at / consent_version are the denormalized fast snapshot of the latest row.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class UserConsent(Base, IdCreatedMixin):
    __tablename__ = "user_consents"

    # SET NULL (not CASCADE): the consent audit must SURVIVE account deletion as proof of
    # lawful processing (ст.9, D-33). When the user row is physically purged (12mo, D-32),
    # user_id → NULL but the per-purpose flags + doc-hash + timestamp remain as evidence.
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    consent_version: Mapped[str] = mapped_column(String(20), nullable=False)
    # Per-purpose (ст.9): phone/age/tos gate registration; geo + trans_border are separable.
    phone_pd: Mapped[bool] = mapped_column(Boolean, nullable=False)
    geo_pd: Mapped[bool] = mapped_column(Boolean, nullable=False)
    trans_border: Mapped[bool] = mapped_column(Boolean, nullable=False)
    age18: Mapped[bool] = mapped_column(Boolean, nullable=False)
    tos: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Цель 5 (B-13/D-37): separable trans-border purpose for the try-on body photo (fashn.ai).
    # server_default false → pre-B-13 audit rows read as "no try-on consent" without a backfill.
    tryon: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false", default=False
    )
    # Telegram-канал (D-65 FR-6 / D-55 PR-B2): separable trans-border purpose — chat_id + факты
    # событий уходят в Telegram FZ-LLC (ОАЭ). server_default false → старые строки «нет согласия».
    telegram: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false", default=False
    )
    # Волна 5 (m16): её фото с лицом → Higgsfield (США) для коллажа мудборда, отдельная цель
    # (гейт legal 22.10). `mood_face_v` — версия текста экрана M10⁰, который она видела.
    mood_face: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false", default=False
    )
    mood_face_v: Mapped[str | None] = mapped_column(String(16))
    # D-129: доставка пушей через FCM (Google LLC, США) / APNs (Apple Inc., США).
    #
    # ⚠️ С 2026-08-31 (owner) это НЕ самостоятельная цель, а часть трансграничной: все галки
    # сведены в одну. Колонка остаётся, потому что журнал append-only и строки, написанные до
    # объединения (там `push_transborder` и `trans_border` расходятся), — доказательство того,
    # что и когда человек разрешал; переписывать их нельзя. В НОВЫХ строках значение просто
    # повторяет `trans_border`: иначе журнал утверждал бы «на доставку не соглашался» про людей,
    # которым мы уведомления шлём, — и работал бы доказательством против нас.
    #
    # Гейт доставки читает `User.trans_border_consent`, а не эту колонку и не её зеркало на users.
    push_transborder: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false", default=False
    )
    # Audit: SHA-256 of the Privacy Policy / ToS text at the accepted version.
    doc_hash_pp: Mapped[str | None] = mapped_column(String(64))
    doc_hash_tos: Mapped[str | None] = mapped_column(String(64))
    # SWAP 2.0 (волна 0, m8): оферта подписки — своя цель и свой хэш текста. NULL — строки до
    # подписки (оферта тогда не предлагалась). Возраст — существующая `age18`, дубль не заводим.
    oferta: Mapped[bool | None] = mapped_column(Boolean)
    doc_hash_oferta: Mapped[str | None] = mapped_column(String(64))
    platform: Mapped[str | None] = mapped_column(String(20))  # 'android' | 'ios' | 'web'
