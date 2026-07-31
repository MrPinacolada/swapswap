"""Сумма возврата — в копейках (ревью D-76)

`refunded_rub` из a4c91e73b8d2 хранил целые рубли, но возврат в кабинете ЮKassa оформляется на
ЛЮБУЮ сумму: «вернуть 174.30 ₽». Целыми рублями такой возврат не измеряется — вебхук уходил в
вечный 503, клавбек не случался, деньги возвращены, а примерки оставались у пользователя.

Отдельной миграцией, а не правкой предыдущей: та уже в origin/main. Данных в колонке нет
(возвраты до сегодня не обрабатывались вообще), поэтому конверсия значений не нужна.

Revision ID: c3e5a90f4721
Revises: b7d2f61c084e
"""

from __future__ import annotations

from alembic import op

revision = "c3e5a90f4721"
down_revision = "b7d2f61c084e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Страховка на случай, если предыдущая миграция уже уехала в прод и там успели накопиться
    # рубли: ×100 переводит их в копейки без потери смысла.
    op.execute("UPDATE payments SET refunded_rub = refunded_rub * 100 WHERE refunded_rub <> 0")
    op.alter_column("payments", "refunded_rub", new_column_name="refunded_kop")
    # ON DELETE SET NULL по items.id без индекса на tryon_results.item_id — сканирование всей
    # таблицы на каждом удалении вещи (ревью D-76).
    op.create_index("ix_tryon_results_item", "tryon_results", ["item_id"])


def downgrade() -> None:
    op.drop_index("ix_tryon_results_item", table_name="tryon_results")
    op.alter_column("payments", "refunded_kop", new_column_name="refunded_rub")
    op.execute("UPDATE payments SET refunded_rub = refunded_rub / 100 WHERE refunded_rub <> 0")
