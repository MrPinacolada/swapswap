"""Поиск по каталогу Shop (02.10.2026, `docs/research/shop-search-2026-10-02/04-architecture.md`):
`shop_products.search_tsv` (генерируемая tsvector-колонка + GIN) и текстовые оси признаков
`shop_product_features.text_print / text_fit / text_silhouette / text_length`.

Аддитивная: старый код колонок не читает, новый переживает их пустоту (текстовые оси заполнит
ближайшее ночное снятие, `search_tsv` считает сам Postgres). `ADD COLUMN … GENERATED STORED`
переписывает `shop_products` под ACCESS EXCLUSIVE (на 10⁵ строк — секунды, и всё это время
лента Shop ждёт): `lock_timeout` наследуется из `alembic/env.py` (3 с, security 02.10 MEDIUM-1:
пока ALTER ждёт замок за живым чтением, за ним встают все запросы к `shop_products`; 30 с тут
заморозили бы ленту на полминуты на каждом круге краш-петли). Не получили замок за 3 с —
миграция падает, `start-api.sh` перезапустит контейнер, и следующая попытка пройдёт, когда
снятие фидов отпустит строки. Деплоить вне окна 02:10 UTC (`worker.py`, крон `shop_sync_all`).
GIN с `fastupdate = off`: записи идут пачками ночью, pending list на запросе был бы линейным
проходом.

Revision ID: d8f1a2c4b7e9
Revises: c7d4a9e1f2b3
Create Date: 2026-10-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d8f1a2c4b7e9"
down_revision = "c7d4a9e1f2b3"
branch_labels = None
depends_on = None

_TSV_EXPR = (
    "setweight(to_tsvector('russian', coalesce(title, '')), 'A') || "
    "setweight(to_tsvector('russian', coalesce(description, '')), 'B')"
)


def upgrade() -> None:
    op.execute(
        f"ALTER TABLE shop_products ADD COLUMN search_tsv tsvector "
        f"GENERATED ALWAYS AS ({_TSV_EXPR}) STORED"
    )
    op.execute(
        "CREATE INDEX ix_shop_products_search_tsv ON shop_products "
        "USING gin (search_tsv) WITH (fastupdate = off)"
    )
    for col in ("text_print", "text_fit", "text_silhouette", "text_length"):
        op.add_column("shop_product_features", sa.Column(col, sa.String(16), nullable=True))


def downgrade() -> None:
    for col in ("text_length", "text_silhouette", "text_fit", "text_print"):
        op.drop_column("shop_product_features", col)
    op.drop_index("ix_shop_products_search_tsv", table_name="shop_products")
    op.drop_column("shop_products", "search_tsv")
