"""SWAP 2.0, выпил Даром (m20): перенос вещей в Шкаф и дроп таблиц Даром одной транзакцией.

`docs/research/new-accent-2026-10-13/29-darom-removal.md`, шаг 2 (решения владельца 25.10).
Порядок «сначала перенос, потом дроп» держит сама миграция: на старте бэка `alembic upgrade` не
может дропнуть таблицы раньше, чем из них забрали вещи.

По шагам:

1. Три временные таблицы дня релиза (`models/darom_release.py`).
2. Посевные аккаунты (D-86) мягко удаляются — как `account_service.delete_account`: личные поля,
   согласия, токены, устройства, привязка Telegram.
3. Вещи, которые у человека на руках, переезжают в Шкаф строкой OWN: ACTIVE, PENDING,
   NEEDS_REVIEW, WITHDRAWN, CHARITY_PENDING, а также PENDING_ACCEPTANCE и RESERVED, если сделка не
   дошла до «Я отдала» и не в споре. Только у живых не посевных аккаунтов, не детские (группа
   KIDS), с фото и без своей строки Шкафа (вещь, опубликованная из Шкафа, там уже есть). Первое
   фото — тем же ключом; в приватный бакет Шкафа его переносит `scripts/darom_purge.py`. Признаки
   вещи (`item_features`) — в `visual_attrs` и `warmth` строки Шкафа.
   3б. Адресаты разового пуша дня релиза — в `darom_release_notices` (владелицы перенесённых вещей и
   участницы живых сделок); шлёт `scripts/darom_release_push.py`.
4. Строки Шкафа: опубликованные и отданные (вещь HANDED_OVER или сделка дошла до «Я отдала»)
   удаляются; FEED_ITEM, полученные по сделке, становятся OWN, остальные FEED_ITEM удаляются.
5. Посты канала о сделках (`deal_done`, D-176) и их шаблоны удаляются целиком, вместе с
   опубликованными: в канале они остаются, в CRM им больше нечем управлять. Вид снимается из
   CHECK трёх таблиц автопостинга.
6. Ключи S3, которые после дропа никому не принадлежат, — в `darom_purge_keys` для скрипта.
7. Вкус, накопленный на Даром, удаляется: детская линия `KIDS_DAROM`, строки подложки живого
   профиля без `@shop` и база источника `darom`, срезы вкуса категорий до осени 2026 (Shop вышел
   24.09.2026; осенний срез смешанный и остаётся).
8. Дроп колонок, таблиц и типов Даром.

Живые сделки исчезают вместе с таблицами: баллов больше нет, возвращать холды некуда (решение 4).
Откат — только из снапшота БД (порядок T-0, точка невозврата).

Revision ID: d1d2826d2af3
Revises: b5e1d7c3a9f4
Create Date: 2026-10-25
"""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "d1d2826d2af3"
down_revision = "b5e1d7c3a9f4"
branch_labels = None
depends_on = None

#: Вещь у человека на руках при любой сделке (или без неё).
_IN_HAND = ("ACTIVE", "PENDING", "NEEDS_REVIEW", "WITHDRAWN", "CHARITY_PENDING")
#: Вещь под заявкой или принятой сделкой — на руках, пока сделка не дошла до «Я отдала».
_UNDER_DEAL = ("PENDING_ACCEPTANCE", "RESERVED")
#: Сделка, после которой вещь уже не у отдающей (или это спорно).
_GONE_DEALS = ("GIVER_CONFIRMED", "COMPLETED", "DISPUTED")
#: Сделка, по которой вещь у получательницы.
_RECEIVED_DEALS = ("GIVER_CONFIRMED", "COMPLETED")
#: Живая сделка на день релиза: её участницы получают разовый пуш (шаг 2 п. 4).
_LIVE_DEALS = ("REQUESTED", "AGREED", "GIVER_CONFIRMED", "DISPUTED")

_ATTR_AXES = (
    "color_primary",
    "color_secondary",
    "print",
    "fit",
    "length",
    "silhouette",
    "material_look",
)
_WARMTH = ("LIGHT", "MID", "WARM")

_USER_COLUMNS = (
    "avatar_url",
    "bio",
    "daily_look_promo_seen_at",
    "favorite_hint_seen_at",
    "feed_position",
    "free_disc_tip_seen_at",
    "is_seed",
    "name_cases",
    "public_hidden",
    "rating",
    "rating_penalty",
    "request_hint_seen_at",
    "seed_disabled_at",
    "shop_switcher_hint_seen_at",
)
# Порядок — от зависимых к тем, на кого ссылаются (внешние ключи между таблицами Даром).
_TABLES = (
    "user_reports",
    "chat_messages",
    "deals",
    "favorites",
    "swipe_lefts",
    "item_features",
    "item_interactions",
    "items",
    "points_transactions",
    "pickup_requests",
    "promo_campaign_redemptions",
    "promo_campaigns",
    "promo_codes",
    "user_blocks",
)
_TYPES = (
    "deal_cancel_reason",
    "deal_settled_by",
    "deal_status",
    "interaction_outcome",
    "item_condition",
    "item_status",
    "item_type",
    "pickup_items_estimate",
    "pickup_request_status",
    "points_tx_type",
    "post_dispute_outcome",
    "user_report_reason",
    "user_report_resolution",
    "wardrobe_review_decision",
)


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _purge(bind: Any, keys: set[str], source: str) -> None:
    for key in sorted(k for k in keys if k):
        bind.execute(
            sa.text(
                "INSERT INTO darom_purge_keys (key, source) VALUES (:k, :s) "
                "ON CONFLICT (key) DO NOTHING"
            ),
            {"k": key, "s": source},
        )


def _attrs(row: Any) -> str | None:
    """Признаки вещи → `visual_attrs` строки Шкафа в форме `moderation.parse_visual_attrs`.
    Пусто (ни одной оси, ни одного тега) — NULL: «не распознано», как у вещи без детекта."""
    tags = [t for t in (row["style_tags"] or []) if isinstance(t, str)][:2]
    axes = {name: row[name] for name in _ATTR_AXES}
    if not tags and not any(axes.values()):
        return None
    conf = row["attrs_confidence"]
    return json.dumps({**axes, "style_tags": tags, "attrs_confidence": conf})


def upgrade() -> None:
    bind = op.get_bind()

    # ── 1. Временные таблицы дня релиза ──────────────────────────────────────────────────────
    op.create_table(
        "darom_item_transfers",
        sa.Column("item_id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "wardrobe_item_id",
            sa.BigInteger(),
            sa.ForeignKey("wardrobe_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_key", sa.String(), nullable=False),
        sa.Column("copied_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_darom_item_transfers_wardrobe_item_id", "darom_item_transfers", ["wardrobe_item_id"]
    )
    op.create_index("ix_darom_item_transfers_user_id", "darom_item_transfers", ["user_id"])
    op.create_table(
        "darom_purge_keys",
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "darom_release_notices",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    # ── 2. Посевные аккаунты ─────────────────────────────────────────────────────────────────
    seeds = "SELECT id FROM users WHERE is_seed"
    bind.execute(sa.text(f"DELETE FROM device_tokens WHERE user_id IN ({seeds})"))  # noqa: S608
    bind.execute(
        sa.text(
            "UPDATE telegram_links SET chat_id = NULL, state = 'DISABLED', "
            "disabled_at = coalesce(disabled_at, now()) "
            f"WHERE user_id IN ({seeds})"  # noqa: S608
        )
    )
    bind.execute(
        sa.text(
            "UPDATE users SET deleted_at = now(), name = NULL, city = NULL, district = NULL, "
            "lat = NULL, lon = NULL, consent_given_at = NULL, consent_version = NULL, "
            "trans_border_consent = false, geo_consent = false, telegram_consent = false, "
            "mood_face_consent = NULL, token_version = token_version + 1, "
            "onboarding_state = NULL, push_ask_state = NULL, acq_source = NULL, "
            "acq_medium = NULL, acq_campaign = NULL, acq_content = NULL, acq_term = NULL "
            "WHERE is_seed AND deleted_at IS NULL"
        )
    )

    # ── 3. Вещи на руках → Шкаф ──────────────────────────────────────────────────────────────
    rows = (
        bind.execute(
            sa.text(
                "SELECT i.id, i.owner_id, i.photos[1] AS photo_key, i.title, "
                "c.key AS category_key, c.group_key, f.color_primary, f.color_secondary, "
                "f.print, f.fit, f.length, f.silhouette, f.material_look, f.style_tags, "
                "f.attrs_confidence, f.warmth "
                "FROM items i "
                "JOIN users u ON u.id = i.owner_id "
                "JOIN categories c ON c.id = i.category_id "
                "LEFT JOIN item_features f ON f.item_id = i.id "
                "WHERE u.deleted_at IS NULL AND NOT u.is_seed "
                "AND c.group_key <> 'KIDS' "
                "AND cardinality(i.photos) > 0 "
                "AND NOT EXISTS (SELECT 1 FROM wardrobe_items w WHERE w.published_item_id = i.id) "
                f"AND (i.status::text IN ({_in(_IN_HAND)}) "
                f"  OR (i.status::text IN ({_in(_UNDER_DEAL)}) AND NOT EXISTS ("
                "    SELECT 1 FROM deals d WHERE d.item_id = i.id "
                f"    AND d.status::text IN ({_in(_GONE_DEALS)})))) "
                "ORDER BY i.id"
            )
        )
        .mappings()
        .all()
    )
    for r in rows:
        warmth = r["warmth"] if r["warmth"] in _WARMTH else None
        wardrobe_id = bind.execute(
            sa.text(
                "INSERT INTO wardrobe_items (user_id, source_type, original_photo_key, bg_status, "
                "display_mode, group_key, category_key, title, warmth, visual_attrs) "
                "VALUES (:u, 'OWN', :k, 'PENDING', 'AUTO', :g, :c, :t, "
                "CAST(:w AS wardrobe_warmth), CAST(:a AS jsonb)) RETURNING id"
            ),
            {
                "u": r["owner_id"],
                "k": r["photo_key"],
                "g": r["group_key"],
                "c": r["category_key"],
                "t": (r["title"] or None) and r["title"][:120],
                "w": warmth,
                "a": _attrs(r),
            },
        ).scalar_one()
        bind.execute(
            sa.text(
                "INSERT INTO darom_item_transfers (item_id, wardrobe_item_id, user_id, source_key) "
                "VALUES (:i, :w, :u, :k)"
            ),
            {"i": r["id"], "w": wardrobe_id, "u": r["owner_id"], "k": r["photo_key"]},
        )

    # ── 3б. Адресаты пуша дня релиза (шаг 2 п. 4) ────────────────────────────────────────────
    # До дропа `deals`: потом участниц живых сделок не найти. Владелицы перенесённых вещей —
    # `items` («вещи в Шкафу»), остальные участницы живых сделок — `closed`.
    bind.execute(
        sa.text(
            "INSERT INTO darom_release_notices (user_id, kind) "
            "SELECT DISTINCT user_id, 'items' FROM darom_item_transfers "
            "ON CONFLICT (user_id) DO NOTHING"
        )
    )
    bind.execute(
        sa.text(
            "INSERT INTO darom_release_notices (user_id, kind) "
            "SELECT DISTINCT p.uid, 'closed' FROM ("
            f"  SELECT giver_id AS uid FROM deals WHERE status::text IN ({_in(_LIVE_DEALS)}) "
            f"  UNION SELECT receiver_id FROM deals WHERE status::text IN ({_in(_LIVE_DEALS)})"
            ") p JOIN users u ON u.id = p.uid "
            "WHERE u.deleted_at IS NULL AND NOT u.is_seed "
            "ON CONFLICT (user_id) DO NOTHING"
        )
    )

    # ── 4. Строки Шкафа, завязанные на Даром ─────────────────────────────────────────────────
    gone = bind.execute(
        sa.text(
            "DELETE FROM wardrobe_items w USING items i "
            "WHERE w.published_item_id = i.id AND (i.status::text = 'HANDED_OVER' "
            "  OR EXISTS (SELECT 1 FROM deals d WHERE d.item_id = i.id "
            f"    AND d.status::text IN ({_in(_RECEIVED_DEALS)}))) "
            "RETURNING w.original_photo_key, w.cutout_photo_key"
        )
    ).all()
    bind.execute(
        sa.text(
            "UPDATE wardrobe_items w SET source_type = 'OWN', updated_at = now() "
            "WHERE w.source_type::text = 'FEED_ITEM' AND EXISTS ("
            "  SELECT 1 FROM deals d WHERE d.item_id = w.item_id AND d.receiver_id = w.user_id "
            f"  AND d.status::text IN ({_in(_RECEIVED_DEALS)}))"
        )
    )
    gone += bind.execute(
        sa.text(
            "DELETE FROM wardrobe_items WHERE source_type::text = 'FEED_ITEM' "
            "RETURNING original_photo_key, cutout_photo_key"
        )
    ).all()
    _purge(bind, {k for pair in gone for k in pair if k}, "wardrobe")

    # ── 5. Посты канала о сделках ────────────────────────────────────────────────────────────
    posts = bind.execute(
        sa.text(
            "DELETE FROM autopost_posts WHERE kind = 'deal_done' "
            "RETURNING image_key, custom_image_key, source_photo_key"
        )
    ).all()
    sources = bind.execute(
        sa.text("SELECT source_photo_key FROM autopost_posts WHERE source_photo_key IS NOT NULL")
    ).all()
    bind.execute(sa.text("DELETE FROM autopost_text_templates WHERE kind = 'deal_done'"))
    creatives = bind.execute(
        sa.text(
            "DELETE FROM autopost_creative_templates WHERE kind = 'deal_done' RETURNING png_key"
        )
    ).all()
    _purge(
        bind,
        {k for row in posts for k in row if k}
        | {r[0] for r in sources}
        | {r[0] for r in creatives},
        "autopost",
    )
    for table in ("autopost_text_templates", "autopost_creative_templates", "autopost_posts"):
        name = f"ck_{table}_kind"
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, "kind IN ('daily_look', 'zodiac_look')")

    # ── 6. Ключи S3 без владельца ────────────────────────────────────────────────────────────
    # Фото вещей — все, кроме первого у перенесённых: его скрипт сначала скопирует в Шкаф.
    bind.execute(
        sa.text(
            "INSERT INTO darom_purge_keys (key, source) "
            "SELECT DISTINCT p.key, 'item' FROM items i, unnest(i.photos) WITH ORDINALITY "
            "AS p(key, n) WHERE p.key IS NOT NULL AND NOT (p.n = 1 AND EXISTS ("
            "  SELECT 1 FROM darom_item_transfers t WHERE t.item_id = i.id)) "
            "ON CONFLICT (key) DO NOTHING"
        )
    )
    bind.execute(
        sa.text(
            "INSERT INTO darom_purge_keys (key, source) "
            "SELECT DISTINCT image_key, 'chat' FROM chat_messages WHERE image_key IS NOT NULL "
            "ON CONFLICT (key) DO NOTHING"
        )
    )
    bind.execute(
        sa.text(
            "INSERT INTO darom_purge_keys (key, source) "
            "SELECT DISTINCT avatar_url, 'avatar' FROM users WHERE avatar_url IS NOT NULL "
            "ON CONFLICT (key) DO NOTHING"
        )
    )

    # ── 7. Вкус, накопленный на Даром ────────────────────────────────────────────────────────
    for table in ("user_feature_taste", "user_category_taste", "user_store_taste"):
        bind.execute(sa.text(f"DELETE FROM {table} WHERE lane = 'KIDS_DAROM'"))  # noqa: S608
    # Подложка живого профиля: признак Shop хранится с суффиксом `@shop`, без него — решения Даром;
    # база источника `darom` — тоже его. Иначе их «наблюдалось» и дальше двигало бы ленту Shop.
    bind.execute(
        sa.text(
            "DELETE FROM user_feature_taste WHERE feature NOT IN ('_base', '_lane', '_dwell') "
            "AND feature NOT LIKE '%@shop'"
        )
    )
    bind.execute(
        sa.text("DELETE FROM user_feature_taste WHERE feature = '_base' AND value = 'darom'")
    )
    # Срезы вкуса категорий до осени 2026 собраны только на Даром: Shop вышел 24.09.2026, внутри
    # осеннего захода (`TasteSeason`: зима N — декабрь N…февраль N+1). Осенний срез смешанный и
    # остаётся: разделить его по источнику нечем.
    bind.execute(
        sa.text(
            "DELETE FROM user_category_taste WHERE season_year < 2026 "
            "OR (season_year = 2026 AND season IN ('SPRING', 'SUMMER'))"
        )
    )

    # ── 8. Дроп ──────────────────────────────────────────────────────────────────────────────
    # Колонки со ссылками на таблицы Даром — первыми: вместе с ними уходят их ключи и индексы.
    for table, column in (
        ("wardrobe_items", "item_id"),
        ("wardrobe_items", "published_item_id"),
        ("wardrobe_items", "reviewed_at"),
        ("wardrobe_items", "review_decision"),
        ("tryon_results", "item_id"),
        ("analytics_events", "item_id"),
        ("analytics_events", "deal_id"),
        ("autopost_posts", "deal_id"),
        ("autopost_posts", "source_photo_key"),
        ("categories", "base_price_points"),
        ("user_category_taste", "ladder_favorited"),
        ("user_category_taste", "ladder_requested"),
        ("user_category_taste", "ladder_completed"),
        ("user_category_taste", "ladder_wardrobe"),
        ("user_category_taste", "ladder_cancelled"),
        ("user_category_taste", "ladder_disputed"),
        ("wardrobe_drawer_prefs", "drawer_colors"),
    ):
        op.drop_column(table, column)
    # Партиал под колоду разбора «Отдать даром» (D-142): разбор ушёл вместе с Даром.
    op.drop_index("ix_wardrobe_items_review_deck", table_name="wardrobe_items", if_exists=True)
    for column in _USER_COLUMNS:
        op.drop_column("users", column)
    for table in _TABLES:
        op.drop_table(table)
    for type_name in _TYPES:
        op.execute(f"DROP TYPE IF EXISTS {type_name}")


def downgrade() -> None:
    raise RuntimeError(
        "m20 необратима: таблицы и данные Даром удалены. Откат — из снапшота БД дня релиза."
    )
