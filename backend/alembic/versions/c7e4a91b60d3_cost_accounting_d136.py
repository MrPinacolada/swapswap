"""D-136: учёт себестоимости — счётчик кодов входа и признак платного пэкшота.

Обе колонки существуют ровно затем, чтобы вопрос «сколько мы потратили на этого человека» имел
ответ, а не оценку. До них две траты были неатрибутируемы в принципе: отправки кода жили только
в rate-limit'е Valkey, а «на ком сработал пэкшот» — в анонимном потоке аналитики, где user_id нет
by design (D-60).

Обе NULL/0 для существующих строк — «не знаем», а не «не было»: отчёт эти два состояния
различает и подписывает оценку оценкой.

Revision ID: c7e4a91b60d3
Revises: b6d1f3a28c47
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c7e4a91b60d3"
down_revision = "b6d1f3a28c47"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # server_default обязателен: таблица живая, а колонка NOT NULL. Дефолт оставляем и после
    # заливки — INSERT'ы юзера идут из нескольких мест (регистрация, посев, тесты).
    op.add_column(
        "users",
        sa.Column("sms_sent", sa.Integer(), nullable=False, server_default="0"),
    )
    # Nullable без дефолта: NULL здесь несёт смысл «не знаем» (вещь заведена до 2026-09-07 либо
    # пэкшот был выключен), и подменять его на false значило бы соврать в отчёте о деньгах.
    op.add_column("wardrobe_items", sa.Column("bg_packshot", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("wardrobe_items", "bg_packshot")
    op.drop_column("users", "sms_sent")
