"""Автопостинг в Telegram-канал (D-175 образ дня, D-176 сделка Даром).

Четыре таблицы (спека docs/research/tg-autopost-2026-10-07 §1), значения `admin_audit_action`
для аудита CRM и сид стартовых шаблонов текста (§8; дальше правятся в CRM).

§12 (вторая итерация, 07.10, миграция ещё не выкачена — поэтому правка этой же ревизии, а не
новая): у поста `out_of_turn` (внеочередной образ, вне «одного образа на день») и `packshots`
(состояние пэкшотов вещей образа), значение аудита `AUTOPOST_POST_PACKSHOT`.

Аддитивная: новые таблицы, ничего существующего не трогает. `kind`/`status` — строки с CHECK,
поэтому откат не тянет `DROP TYPE`. Значения enum аудита при откате остаются (прецедент
43432f3470ca: PG не удаляет значения enum); `ALTER TYPE ... ADD VALUE` в транзакции допустим,
пока значение в ней не используется — здесь не используется.

Revision ID: c5e1a9f3d7b2
Revises: a7c4e1f9b2d3
Create Date: 2026-10-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c5e1a9f3d7b2"
down_revision = "a7c4e1f9b2d3"
branch_labels = None
depends_on = None

_AUDIT_VALUES = (
    "AUTOPOST_TEMPLATE_CREATE",
    "AUTOPOST_TEMPLATE_UPDATE",
    "AUTOPOST_TEMPLATE_ARCHIVE",
    "AUTOPOST_POST_EDIT",
    "AUTOPOST_POST_REGENERATE",
    "AUTOPOST_POST_APPROVE",
    "AUTOPOST_POST_UNAPPROVE",
    "AUTOPOST_POST_REJECT",
    "AUTOPOST_POST_RETRY",
    "AUTOPOST_POST_MARK_PUBLISHED",
    "AUTOPOST_POST_REMOVE",
    "AUTOPOST_POST_GENERATE",
    "AUTOPOST_POST_PACKSHOT",
)

_KIND_CHECK = "kind IN ('daily_look', 'deal_done')"
#: Как `app.models.autopost.DAILY_LOOK_DAY_WHERE` (миграция не импортирует модели).
_DAILY_LOOK_DAY_WHERE = (
    "kind = 'daily_look' AND status NOT IN ('rejected', 'expired') AND NOT out_of_turn"
)
_STATUS_CHECK = (
    "status IN ('draft', 'approved', 'publishing', 'published', 'failed', 'rejected', "
    "'expired', 'removed')"
)

# §8: стартовые шаблоны. Порядок = номер в спеке.
SEED_TEMPLATES: tuple[tuple[str, str, str], ...] = (
    (
        "daily_look",
        "Образ дня 1",
        "Образ {{weekday}}: {{items}}.\n{{temps}}, {{weather}}.\n"
        "Собрали под погоду, все вещи в приложении.",
    ),
    ("daily_look", "Образ дня 2", "{{temps}}. По прогнозу {{weather}}, так что сегодня {{items}}."),
    ("daily_look", "Образ дня 3", "Что надеть {{weekday}}? {{items}}.\nПогода: {{temps}}."),
    (
        "daily_look",
        "Образ дня 4",
        "{{date}}, {{weather}}.\n{{temps}}.\nОбраз дня: {{items}}. Сохрани и примерь в приложении.",
    ),
    ("daily_look", "Образ дня 5", "Утро, {{temps}}. Под такую погоду мы бы выбрали {{items}}."),
    (
        "deal_done",
        "Сделка 1",
        "{{city}}: ещё одна вещь нашла новую хозяйку.\nНе пылится в шкафу, а носится дальше.",
    ),
    (
        "deal_done",
        "Сделка 2",
        "Ещё одна вещь {{city_in}} поменяла шкаф: {{category}}.\n"
        "Отдать то, что не носишь, проще, чем кажется.",
    ),
    (
        "deal_done",
        "Сделка 3",
        "{{city}}. Вещь отдали, и её забрали {{days_text}}.\nТвоя тоже может кому-то пригодиться.",
    ),
    ("deal_done", "Сделка 4", "Вещь {{city_from}} теперь у новой хозяйки: {{category}}."),
    (
        "deal_done",
        "Сделка 5",
        "Минус одна вещь в шкафу, плюс одна радость. {{city}}, {{category}}.",
    ),
)


def upgrade() -> None:
    for value in _AUDIT_VALUES:
        op.execute(f"ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS '{value}'")

    op.create_table(
        "autopost_text_templates",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(_KIND_CHECK, name="ck_autopost_text_templates_kind"),
    )
    op.create_index("ix_autopost_text_templates_kind", "autopost_text_templates", ["kind"])

    op.create_table(
        "autopost_creative_templates",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("png_key", sa.String(300), nullable=False),
        sa.Column("geometry", postgresql.JSONB(), nullable=False),
        sa.Column("layouts", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.CheckConstraint(_KIND_CHECK, name="ck_autopost_creative_templates_kind"),
        sa.UniqueConstraint("key", name="autopost_creative_templates_key_key"),
    )

    op.create_table(
        "post_looks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("public_id", sa.String(16), nullable=False),
        sa.Column("for_date", sa.Date(), nullable=False),
        sa.Column("temps", postgresql.JSONB(), nullable=False),
        sa.Column("members", postgresql.JSONB(), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.UniqueConstraint("public_id", name="post_looks_public_id_key"),
    )

    op.create_table(
        "autopost_posts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column(
            "text_template_id",
            sa.BigInteger(),
            sa.ForeignKey("autopost_text_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "creative_template_id",
            sa.BigInteger(),
            sa.ForeignKey("autopost_creative_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "data", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("image_key", sa.String(300), nullable=True),
        sa.Column("source_photo_key", sa.String(300), nullable=True),
        sa.Column(
            "post_look_id",
            sa.BigInteger(),
            sa.ForeignKey("post_looks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "deal_id",
            sa.BigInteger(),
            sa.ForeignKey("deals.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("for_date", sa.Date(), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tg_chat_id", sa.String(64), nullable=True),
        sa.Column("tg_message_id", sa.BigInteger(), nullable=True),
        sa.Column("fail_reason", sa.String(300), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "decided_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("out_of_turn", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "packshots",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(_KIND_CHECK, name="ck_autopost_posts_kind"),
        sa.CheckConstraint(_STATUS_CHECK, name="ck_autopost_posts_status"),
    )
    op.create_index(
        "uq_autopost_posts_daily_look_day",
        "autopost_posts",
        ["for_date"],
        unique=True,
        postgresql_where=sa.text(_DAILY_LOOK_DAY_WHERE),
    )
    op.create_index(
        "uq_autopost_posts_deal",
        "autopost_posts",
        ["deal_id"],
        unique=True,
        postgresql_where=sa.text("deal_id IS NOT NULL"),
    )
    op.create_index("ix_autopost_posts_status_kind", "autopost_posts", ["status", "kind"])

    templates = sa.table(
        "autopost_text_templates",
        sa.column("kind", sa.String),
        sa.column("name", sa.String),
        sa.column("body", sa.Text),
    )
    op.bulk_insert(templates, [{"kind": k, "name": n, "body": b} for k, n, b in SEED_TEMPLATES])


def downgrade() -> None:
    op.drop_index("ix_autopost_posts_status_kind", table_name="autopost_posts")
    op.drop_index("uq_autopost_posts_deal", table_name="autopost_posts")
    op.drop_index("uq_autopost_posts_daily_look_day", table_name="autopost_posts")
    op.drop_table("autopost_posts")
    op.drop_table("post_looks")
    op.drop_table("autopost_creative_templates")
    op.drop_index("ix_autopost_text_templates_kind", table_name="autopost_text_templates")
    op.drop_table("autopost_text_templates")
