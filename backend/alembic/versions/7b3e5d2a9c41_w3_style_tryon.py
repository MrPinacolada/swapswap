"""SWAP 2.0, волна 3 (m14): анкета стиля и фоновая примерка на сохранённой фигуре.

Спека `14-wave3-spec.md` 7.1:

1. `style_profiles` += completed_at (анкета собрана — профиль действует в подборе), answers_rev
   (ревизия ответов: два устройства не перезаписывают друг друга вслепую).
2. `looks` += client_req_id (идемпотентность `POST /tryon/saved`: повтор того же запроса не
   списывает второй раз) с частичным уникальным (user_id, client_req_id); surfaced_at (готовая
   примерка уже показана карточкой в ленте).
3. `ck_looks_kind` += 'tryon' — образ из примерки одной вещи.

Колонки nullable (или с серверным default), без бэкфилла. `looks` небольшая — снять и поставить
CHECK быстро. Откат: CHECK без 'tryon' встанет, только если строк 'tryon' нет — их удаляем первыми.

Revision ID: 7b3e5d2a9c41
Revises: 88eaf4bc0861
Create Date: 2026-10-21
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "7b3e5d2a9c41"
down_revision = "88eaf4bc0861"
branch_labels = None
depends_on = None

_KINDS_OLD = "kind IN ('manual', 'daily', 'week', 'onboarding', 'stylist', 'stars')"
_KINDS_NEW = "kind IN ('manual', 'daily', 'week', 'onboarding', 'stylist', 'stars', 'tryon')"


def upgrade() -> None:
    op.add_column("style_profiles", sa.Column("completed_at", sa.DateTime(timezone=True)))
    op.add_column(
        "style_profiles",
        sa.Column("answers_rev", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("looks", sa.Column("client_req_id", sa.String(36)))
    op.add_column("looks", sa.Column("surfaced_at", sa.DateTime(timezone=True)))
    op.create_index(
        "uq_looks_user_client_req",
        "looks",
        ["user_id", "client_req_id"],
        unique=True,
        postgresql_where=sa.text("client_req_id IS NOT NULL"),
    )
    op.drop_constraint("ck_looks_kind", "looks", type_="check")
    op.create_check_constraint("ck_looks_kind", "looks", _KINDS_NEW)


def downgrade() -> None:
    # Примерки становятся обычными образами, а не стираются: откат не должен терять образы
    # людей (security 21.10, INFO). Кадры и вещи остаются при них.
    op.execute("UPDATE looks SET kind = 'manual' WHERE kind = 'tryon'")
    op.drop_constraint("ck_looks_kind", "looks", type_="check")
    op.create_check_constraint("ck_looks_kind", "looks", _KINDS_OLD)
    op.drop_index("uq_looks_user_client_req", table_name="looks")
    op.drop_column("looks", "surfaced_at")
    op.drop_column("looks", "client_req_id")
    op.drop_column("style_profiles", "answers_rev")
    op.drop_column("style_profiles", "completed_at")
