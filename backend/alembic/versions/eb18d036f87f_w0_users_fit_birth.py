"""SWAP 2.0, волна 0 (m6): мерки, дата рождения, знаки и счётчик своих вещей.

Спека §1.2, §3.6. Колонки nullable или с быстрым дефолтом (без перезаписи `users`). CHECK
диапазонов — `NOT VALID` и отдельный `VALIDATE`: валидация берёт SHARE UPDATE EXCLUSIVE и не
блокирует запись в `users` (architect 19.10). `own_items_added` — монотонный счётчик своих вещей,
от него растут бесплатные допуски.

Откат: колонки и ограничения снимаются (мерки и даты теряются).

Revision ID: eb18d036f87f
Revises: 590360d0edcd
Create Date: 2026-10-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "eb18d036f87f"
down_revision = "590360d0edcd"
branch_labels = None
depends_on = None

_CHECKS = (
    ("ck_users_birth_day", "birth_day IS NULL OR birth_day BETWEEN 1 AND 31"),
    ("ck_users_birth_month", "birth_month IS NULL OR birth_month BETWEEN 1 AND 12"),
    ("ck_users_birth_year", "birth_year IS NULL OR birth_year BETWEEN 1900 AND 2020"),
    ("ck_users_height_cm", "height_cm IS NULL OR height_cm BETWEEN 120 AND 220"),
)


def upgrade() -> None:
    for name, type_ in (
        ("figure", sa.String(16)),
        ("height_cm", sa.SmallInteger()),
        ("size_top", sa.String(16)),
        ("size_bottom", sa.String(16)),
        ("size_shoe", sa.String(16)),
        ("birth_day", sa.SmallInteger()),
        ("birth_month", sa.SmallInteger()),
        ("birth_year", sa.SmallInteger()),
        ("sun_sign", sa.String(12)),
        ("venus_sign", sa.String(12)),
    ):
        op.add_column("users", sa.Column(name, type_, nullable=True))
    op.add_column(
        "users",
        sa.Column("daily_on_me_enabled", sa.Boolean(), nullable=False, server_default="true"),
    )
    op.add_column(
        "users", sa.Column("own_items_added", sa.Integer(), nullable=False, server_default="0")
    )
    for name, expr in _CHECKS:
        op.execute(f"ALTER TABLE users ADD CONSTRAINT {name} CHECK ({expr}) NOT VALID")
        op.execute(f"ALTER TABLE users VALIDATE CONSTRAINT {name}")


def downgrade() -> None:
    for name, _ in _CHECKS:
        op.drop_constraint(name, "users", type_="check")
    for name in (
        "own_items_added",
        "daily_on_me_enabled",
        "venus_sign",
        "sun_sign",
        "birth_year",
        "birth_month",
        "birth_day",
        "size_shoe",
        "size_bottom",
        "size_top",
        "height_cm",
        "figure",
    ):
        op.drop_column("users", name)
