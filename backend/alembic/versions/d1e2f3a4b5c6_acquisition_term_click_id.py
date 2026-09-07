"""P2/P5: utm_term + click_id в атрибуции, UTM в заявках, агрегат acquisition_daily

Одна ревизия на оба пакета (marketing/ads/2026-09-07-plan/code-fixes.md, P2.6 и P5.1): все
колонки nullable, бэкфилла нет, старый лендинг и старый APK продолжают слать прежнюю форму.

Чего здесь СОЗНАТЕЛЬНО нет: `users.acq_click_id` / `acq_click_id_kind`. В `users` они жили бы
бессрочно, в отличие от `acquisition_clicks` под retention-политикой, и связали бы рекламный
идентификатор площадки с аккаунтом навсегда - это решение владельца по сроку хранения, а не
разработки (BA A1-FR-05, вопрос В-4).

`acquisition_daily` - агрегат «кампания × день», живёт бессрочно и ПД не содержит: ни ip_hash,
ни utm_term, ни click_id (legal-гейт §2.2 п. 4). Метки в нём NOT NULL с пустой строкой, потому
что под уникальным индексом NULL не равен NULL и связки «без меток» плодили бы по строке на
каждый пересчёт.

Revision ID: d1e2f3a4b5c6
Revises: c4d5e6f7a8b9
Create Date: 2026-09-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d1e2f3a4b5c6"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None

# (имя, длина) новых колонок атрибуции — одинаковы в acquisition_clicks и pickup_requests.
_MARK_COLS = (
    ("utm_term", 128),
    ("click_id", 128),
    ("click_id_kind", 16),
)
_UTM_COLS = (
    ("utm_source", 64),
    ("utm_medium", 64),
    ("utm_campaign", 64),
    ("utm_content", 64),
)


def upgrade() -> None:
    for name, length in _MARK_COLS:
        op.add_column("acquisition_clicks", sa.Column(name, sa.String(length=length), nullable=True))
    # P2.1: фраза кампании в users. Клик-идентификатора рядом нет намеренно (см. докстринг).
    op.add_column("users", sa.Column("acq_term", sa.String(length=128), nullable=True))
    # P2.4: метки визита в заявке с /zaberem — до этого лид не знал, какая кампания его привела.
    for name, length in (*_UTM_COLS, *_MARK_COLS):
        op.add_column("pickup_requests", sa.Column(name, sa.String(length=length), nullable=True))

    op.create_table(
        "acquisition_daily",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("utm_source", sa.String(length=64), server_default="", nullable=False),
        sa.Column("utm_medium", sa.String(length=64), server_default="", nullable=False),
        sa.Column("utm_campaign", sa.String(length=64), server_default="", nullable=False),
        sa.Column("utm_content", sa.String(length=64), server_default="", nullable=False),
        sa.Column("clicks", sa.Integer(), server_default="0", nullable=False),
        sa.Column("attributed_users", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    # Уникальность и есть механизм идемпотентного пересчёта (ON CONFLICT DO UPDATE в
    # acquisition_service.rollup_daily).
    op.create_index(
        "uq_acquisition_daily_key",
        "acquisition_daily",
        ["day", "utm_source", "utm_medium", "utm_campaign", "utm_content"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_acquisition_daily_key", table_name="acquisition_daily")
    op.drop_table("acquisition_daily")
    for name, _ in (*_UTM_COLS, *_MARK_COLS):
        op.drop_column("pickup_requests", name)
    op.drop_column("users", "acq_term")
    for name, _ in _MARK_COLS:
        op.drop_column("acquisition_clicks", name)
