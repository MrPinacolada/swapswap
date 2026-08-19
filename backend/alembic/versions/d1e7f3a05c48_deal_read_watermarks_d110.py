"""deals.giver_read_up_to / receiver_read_up_to — водяные знаки прочтения чата (D-110).

Пара колонок прямо на `deals`, а не отдельная таблица: у сделки ровно два участника, роль
детерминирована `giver_id`/`receiver_id`, и отдельная строка на каждого читателя дала бы лишний
JOIN на КАЖДОЕ чтение списка сделок ради нулевой дополнительной гибкости.

ID сообщения, а не timestamp (гейт BA):
  · существующий `ix_chat_deal_id (deal_id, id)` покрывает сравнение `id > watermark` без новой
    миграции индекса; по `created_at` пришлось бы завести второй индекс;
  · курсорная пагинация чата уже устроена по `id` — водяной знак того же типа, что и остальной
    протокол;
  · два сообщения с совпавшим `created_at` теоретически возможны, с совпавшим `id` — никогда.

НЕ ForeignKey на `chat_messages.id` СОЗНАТЕЛЬНО: `workers/retention.py purge_chats` физически
удаляет сообщения через 90 дней после терминального статуса сделки. FK заставил бы выбирать между
`SET NULL` (водяной знак ложно откатывается к «никогда не читал») и `RESTRICT` (ретеншн-джоб
начинает зависеть от `deals`, чего он знать не должен).

`NOT NULL DEFAULT 0` — как `rating_exempt` в этой же таблице: без COALESCE в каждом запросе.

БЭКФИЛЛ «ВСЁ ПРОЧИТАНО» — не косметика. Оставить дефолт 0 значит в момент деплоя зажечь счётчик
непрочитанного у КАЖДОЙ живой сделки с перепиской: все прошлые сообщения партнёра, которые люди
давно видели (иначе сделка не дошла бы до своего статуса). Ложная тревога в день запуска — худший
первый опыт с доверительным сигналом, ровно то, от чего фича должна защищать.

Revision ID: d1e7f3a05c48
Revises: c7a1e4b82d05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d1e7f3a05c48"
down_revision = "c7a1e4b82d05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "deals",
        sa.Column(
            "giver_read_up_to", sa.BigInteger(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "deals",
        sa.Column(
            "receiver_read_up_to", sa.BigInteger(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.execute(
        """
        UPDATE deals d
        SET giver_read_up_to = sub.max_id,
            receiver_read_up_to = sub.max_id
        FROM (SELECT deal_id, MAX(id) AS max_id FROM chat_messages GROUP BY deal_id) sub
        WHERE d.id = sub.deal_id
        """
    )


def downgrade() -> None:
    op.drop_column("deals", "receiver_read_up_to")
    op.drop_column("deals", "giver_read_up_to")
