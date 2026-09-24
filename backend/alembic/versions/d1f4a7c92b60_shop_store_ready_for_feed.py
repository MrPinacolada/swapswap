"""shop: магазин выпускается в ленту отдельной необратимой галкой (D-0.48)

Владелец 23.09: «галка, что магаз готов к появлению в ленте; если галка поставлена, снять её
нельзя, чтобы не было приколов, что вещь из магаза уже у кого-то в избранном».

До этой правки магазин попадал в ленту сразу после первого снятия фида: строка `shop_stores`
создаётся с `enabled = true`, и карточки видны, как только у них появилась категория. То есть
между «задеплоили коннектор» и «на людей поехал непроверенный каталог» не было ни одного шага,
который делает человек. Теперь их три, и они отвечают на РАЗНЫЕ вопросы:

  env `SHOP_DISABLED_CONNECTORS` — «этот коннектор не трогать вовсе» (сильнее всех, D-0.34);
  `enabled`                      — «показывать ли прямо сейчас» (обратимо, гасит каталог);
  `ready_for_feed`               — «можно ли показывать когда-либо» (необратимо, ставит человек).

Почему трём нынешним магазинам галка ставится ЯВНЫМ СПИСКОМ, а не «всем, у кого `enabled = true`».
Finn Flare, Ostin и Love Republic уже отдают карточки; снять их с витрины деплоем нельзя — это
ровно тот баг, который фича предотвращает. А Спортмастер (подключён 23.09, тот же день) к моменту
выката тоже будет `enabled = true` — и именно он повод всё это заводить, ему галку ставит владелец
руками. Эвристика «кто включён» пропустила бы его молча.

Необратимость держит триггер, а не CHECK: CHECK умеет ограничить ЗНАЧЕНИЕ, а нам нужно запретить
ПЕРЕХОД `true → false`. Проверка дублируется в сервисе (`admin_shop_service.patch_store` отвечает
409), но последнее слово за базой: мимо сервиса ходят и psql, и будущие скрипты.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d1f4a7c92b60"
down_revision = "c5a8e3d17b46"
branch_labels = None
depends_on = None

# Магазины, которые на момент выката УЖЕ в ленте. Список именно здесь, а не в коде: он про
# исторический факт на конкретную дату, а не про правило.
LIVE_ON_MIGRATION = ("admitad_finn_flare", "admitad_ostin", "admitad_love_republic")

_GUARD = """
CREATE OR REPLACE FUNCTION shop_store_ready_is_one_way() RETURNS trigger AS $$
BEGIN
    IF OLD.ready_for_feed AND NOT NEW.ready_for_feed THEN
        -- Без плейсхолдеров в тексте: строка едет через SQLAlchemy DDL, и одиночный процент
        -- она принимает за подстановку параметра.
        RAISE EXCEPTION 'shop_stores.ready_for_feed is one-way, store cannot be unpublished'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


def upgrade() -> None:
    op.add_column(
        "shop_stores",
        sa.Column("ready_for_feed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "shop_stores", sa.Column("ready_for_feed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("shop_stores", sa.Column("ready_for_feed_by", sa.BigInteger(), nullable=True))
    # Состояние прогона «обработать все фото» (D-0.48). JSONB, а не своя таблица: прогон на
    # магазин ровно один, полей пять, и отдельная таблица на одну строку к магазину — лишняя
    # сущность. Прогресс в этой колонке НЕ хранится: его считает SQL по `shop_products.pictures`,
    # и единственный источник правды тут — сами кадры, а не счётчик, который может разойтись.
    op.add_column("shop_stores", sa.Column("media_backfill", postgresql.JSONB(), nullable=True))
    op.create_foreign_key(
        "fk_shop_stores_ready_by_users",
        "shop_stores",
        "users",
        ["ready_for_feed_by"],
        ["id"],
        ondelete="SET NULL",
    )
    # Уже живые магазины остаются живыми. `ready_for_feed_by` = NULL: галку ставил не человек, а
    # эта миграция, и врать в аудите чужим id мы не будем.
    op.execute(
        sa.text(
            "UPDATE shop_stores SET ready_for_feed = true, ready_for_feed_at = now() "
            "WHERE connector_key = ANY(:keys)"
        ).bindparams(sa.bindparam("keys", value=list(LIVE_ON_MIGRATION)))
    )
    op.execute(_GUARD)
    op.execute(
        "CREATE TRIGGER shop_store_ready_one_way BEFORE UPDATE ON shop_stores "
        "FOR EACH ROW EXECUTE FUNCTION shop_store_ready_is_one_way()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS shop_store_ready_one_way ON shop_stores")
    op.execute("DROP FUNCTION IF EXISTS shop_store_ready_is_one_way()")
    op.drop_constraint("fk_shop_stores_ready_by_users", "shop_stores", type_="foreignkey")
    op.drop_column("shop_stores", "media_backfill")
    op.drop_column("shop_stores", "ready_for_feed_by")
    op.drop_column("shop_stores", "ready_for_feed_at")
    op.drop_column("shop_stores", "ready_for_feed")
