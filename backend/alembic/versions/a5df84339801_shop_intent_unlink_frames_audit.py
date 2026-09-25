"""shop_out_intents без товара и точного времени + admin_audit_action += SHOP_FRAMES_BUDGET

Security-ревью 24.09, линия B.

M-1 (D-60). Клик (`shop_out_clicks`, хэш сессии) и намерение (`shop_out_intents`, `user_id`)
писались одной транзакцией с одинаковым `product_id` и одинаковым `now()`, и
`JOIN … ON product_id AND created_at` восстанавливал пару subid → человек. Здесь:
- `product_id` (FK + индекс) снимается, вместо него `product_token` — HMAC пары (человек, товар)
  под секретом сервера (`models/shop_out_intent.product_token`); ранжированию он нужен только как
  ключ пары, и этот ключ у него остаётся;
- `created_at` у существующих строк огрубляется до суток UTC (новые пишутся так сразу).
Существующим строкам токен не посчитать (секрет в окружении, не в миграции) — они остаются с
NULL и считаются каждая своей парой до выхода из 120-дневного окна. На проде фазы B ещё нет, так
что это строки дев-баз.

M-4. Изменение бюджета разбора кадров пишется в журнал аудита (`SHOP_FRAMES_BUDGET`).
ADD VALUE допустим внутри транзакции на PG12+; значение в этой же миграции не используется.

Revision ID: a5df84339801
Revises: eb73818ce9b9
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a5df84339801"
down_revision = "eb73818ce9b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shop_out_intents", sa.Column("product_token", sa.String(32), nullable=True))
    op.drop_index("ix_shop_out_intents_product_id", table_name="shop_out_intents")
    op.drop_column("shop_out_intents", "product_id")
    op.execute(
        "UPDATE shop_out_intents SET created_at = date_trunc('day', created_at AT TIME ZONE 'UTC') "
        "AT TIME ZONE 'UTC'"
    )
    op.execute("ALTER TYPE admin_audit_action ADD VALUE IF NOT EXISTS 'SHOP_FRAMES_BUDGET'")


def downgrade() -> None:
    # Товар по токену не восстановить: колонка возвращается пустой (как после снятия карточки).
    # Значение enum не удаляется (прецедент b7d2e4f19c53: пересоздание типа на живом журнале
    # опаснее лишнего значения).
    op.add_column(
        "shop_out_intents",
        sa.Column(
            "product_id",
            sa.BigInteger(),
            sa.ForeignKey("shop_products.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_shop_out_intents_product_id", "shop_out_intents", ["product_id"])
    op.drop_column("shop_out_intents", "product_token")
