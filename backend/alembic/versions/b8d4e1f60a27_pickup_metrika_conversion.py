"""D-84: ClientID Метрики на заявке + отметка выгрузки офлайн-конверсии.

Зачем колонки. Клиентская цель Метрики не уходит у людей с блокировщиками, а кампания в
Директе на оплате за конверсии откручивается ровно до тех пор, пока видит конверсии. То есть
блокировщик у посетительницы тихо душит рекламу. Лечится отправкой конверсии С СЕРВЕРА: там
заявка уже лежит в базе и точно настоящая.

`ym_client_id` — идентификатор браузера от счётчика, снятый на форме; NULL, если счётчик был
заблокирован или не успел ответить (тогда выгружать нечем, и это нормально).
`conversion_uploaded_at` — единственная защита от повторной отправки: воркер берёт строки с
NULL. Дедуп при этом точный, потому что повторная заявка с того же телефона новой строки не
создаёт вовсе (дедуп в api/pickup.py).

Revision ID: b8d4e1f60a27
Revises: a71f2c9db480
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4e1f60a27"
down_revision: str | None = "a71f2c9db480"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column("pickup_requests", sa.Column("ym_client_id", sa.String(length=32), nullable=True))
    op.add_column(
        "pickup_requests",
        sa.Column("conversion_uploaded_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Очередь выгрузки: строки с ClientID, которые ещё не отправляли. Партиальный индекс, потому
    # что после отправки строка из выборки уходит навсегда — держать её в индексе незачем.
    op.create_index(
        "ix_pickup_conversion_pending",
        "pickup_requests",
        ["created_at"],
        postgresql_where=sa.text("ym_client_id IS NOT NULL AND conversion_uploaded_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_pickup_conversion_pending", table_name="pickup_requests")
    op.drop_column("pickup_requests", "conversion_uploaded_at")
    op.drop_column("pickup_requests", "ym_client_id")
