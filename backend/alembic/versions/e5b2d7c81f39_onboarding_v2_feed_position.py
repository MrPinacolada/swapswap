"""onboarding_v2_feed_position — онбординг v2, серверная позиция ленты и разовые подсказки Shop
(08-ui-final §1.5–1.6, D-0.3 / D-0.29 / D-0.30).

Четыре колонки в `users`:

- `onboarding_version` int NOT NULL DEFAULT 0 — какую версию онбординга человек прошёл. 0 у всех
  существующих строк = «старый»: единый обязательный проход (версия 2) показывается всем, включая
  существующих (D-0.29), поэтому бэкфилла нет намеренно.
- `feed_position` varchar(8) NOT NULL DEFAULT 'free' — серверная позиция ленты. `free` у
  существующих: до переворота единственная лента и была Даром; `main` клиент ставит сам после
  онбординга v2.
- `shop_switcher_hint_seen_at`, `free_disc_tip_seen_at` timestamptz NULL — разовые подсказки
  (тултип переключателя при первом открытии Shop, тултип диска при первом входе в Даром).
  NULL = не показывали.

Revision ID: e5b2d7c81f39
Revises: a7c3e9f1d2b4
Create Date: 2026-09-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5b2d7c81f39"
down_revision: str | None = "a7c3e9f1d2b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("onboarding_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "users",
        sa.Column("feed_position", sa.String(length=8), nullable=False, server_default="free"),
    )
    op.add_column(
        "users",
        sa.Column("shop_switcher_hint_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users", sa.Column("free_disc_tip_seen_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "free_disc_tip_seen_at")
    op.drop_column("users", "shop_switcher_hint_seen_at")
    op.drop_column("users", "feed_position")
    op.drop_column("users", "onboarding_version")
