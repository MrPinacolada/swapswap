"""Category catalogue (D-02/D-44) — wardrobe only, base ×3 scale. Final item price =
round(base × condition_factor) computed at publish (Sprint 2).

D-44: categories are ATOMIC (Джинсы, Юбки, Куртки…) bucketed into ~10 type-GROUPS. The user picks
an atomic category (sets the price); the neuromoderator classifies the photo to a GROUP, so
category-mismatch is judged at group granularity (see moderation._TAXONOMY = these group keys).
"""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.enums import SIZE_SCALE_MEMBERS, ItemSize, SizeScale

# Type-groups, in picker order. `key` is the group slug the moderator classifies to (mismatch is
# compared at THIS level, not the atomic one); `name` is the RU section header in the picker.
CATEGORY_GROUPS: list[dict[str, str]] = [
    {"key": "TOPS", "name": "Верх"},
    {"key": "BOTTOMS", "name": "Низ"},
    {"key": "DRESSES", "name": "Платья"},
    {"key": "OUTERWEAR", "name": "Верхняя одежда"},
    {"key": "FOOTWEAR", "name": "Обувь"},
    {"key": "BAGS", "name": "Сумки"},
    {"key": "ACCESSORIES", "name": "Аксессуары"},
    # D-56: нижнее бельё запрещено к передаче (гигиена) — группа осталась про домашнее/носки,
    # ключ не меняем (завязаны fashn-маппинг, промпт модерации и mobile group-гейты).
    {"key": "UNDERWEAR_HOME", "name": "Домашнее"},
    {"key": "SWIMWEAR", "name": "Пляжное"},
    {"key": "KIDS", "name": "Детское"},
]

# Atomic categories per group: (atomic key, RU name, base_price_points ×3, size_scale | None).
# Names use concrete garment nouns (ux gate: «Верх»/«Верхняя одежда» were confusable homonyms).
# size_scale (D-52) hangs off the atomic (kids clothing→рост, kids footwear→shoe — same group,
# different scale). None = no size axis (bags/accessories/socks/домашняя обувь — one-size).
_A = SizeScale.APPAREL
_S = SizeScale.SHOE
_KH = SizeScale.KIDS_HEIGHT
_KS = SizeScale.KIDS_SHOE
_ATOMICS: dict[str, list[tuple[str, str, int, SizeScale | None]]] = {
    "TOPS": [
        ("TOPS_TSHIRTS", "Футболки и майки", 6, _A),
        ("TOPS_SHIRTS", "Рубашки и блузки", 6, _A),
        ("TOPS_SWEATERS", "Свитеры и кофты", 6, _A),
        ("TOPS_HOODIES", "Худи и свитшоты", 6, _A),
        ("TOPS_TOPS", "Топы", 6, _A),
    ],
    "BOTTOMS": [
        ("BOTTOMS_JEANS", "Джинсы", 6, _A),
        ("BOTTOMS_PANTS", "Брюки", 6, _A),
        ("BOTTOMS_SKIRTS", "Юбки", 6, _A),
        ("BOTTOMS_SHORTS", "Шорты", 6, _A),
        ("BOTTOMS_LEGGINGS", "Легинсы", 6, _A),
    ],
    "DRESSES": [
        ("DRESSES_DRESSES", "Платья", 9, _A),
        ("DRESSES_JUMPSUITS", "Комбинезоны", 9, _A),
        ("DRESSES_SUNDRESSES", "Сарафаны", 9, _A),
    ],
    "OUTERWEAR": [
        ("OUTERWEAR_JACKETS", "Куртки", 12, _A),
        # D-0.17 (владелец 22.09): свой атомик жакетам и пиджакам. До него магазинные узлы
        # «Жакеты, пиджаки» (Ostin) и «Жакеты | Жилеты» (Love Republic) маппились группой, и
        # 115 карточек висели в очереди модератора. Цена 9, как у жилета: надевается поверх, но
        # это не куртка и не пальто за 12. Группа OUTERWEAR, а не TOPS: вещь носится поверх
        # другой, и нейромодератор (он классифицирует в ГРУППУ) видит на фото верхний слой.
        ("OUTERWEAR_COATS", "Пальто", 12, _A),
        ("OUTERWEAR_PUFFERS", "Пуховики и парки", 12, _A),
        ("OUTERWEAR_RAINCOATS", "Плащи и ветровки", 12, _A),
        ("OUTERWEAR_BLAZERS", "Жакеты и пиджаки", 9, _A),
        ("OUTERWEAR_VESTS", "Жилеты", 9, _A),
    ],
    "FOOTWEAR": [
        ("FOOTWEAR_SNEAKERS", "Кроссовки и кеды", 9, _S),
        ("FOOTWEAR_BOOTS", "Ботинки и сапоги", 9, _S),
        ("FOOTWEAR_SHOES", "Туфли", 9, _S),
        ("FOOTWEAR_SANDALS", "Босоножки", 9, _S),
        ("FOOTWEAR_HOME", "Домашняя обувь", 3, None),  # тапочки обычно one-size (BA call)
    ],
    "BAGS": [
        ("BAGS_BAGS", "Сумки", 9, None),
        ("BAGS_BACKPACKS", "Рюкзаки", 9, None),
        ("BAGS_CLUTCHES", "Клатчи и кошельки", 6, None),
    ],
    "ACCESSORIES": [
        ("ACC_HATS", "Шапки", 3, None),
        ("ACC_SCARVES", "Шарфы и платки", 3, None),
        ("ACC_GLOVES", "Перчатки", 3, None),
        ("ACC_BELTS", "Ремни", 3, None),
        ("ACC_GLASSES", "Очки", 3, None),
        ("ACC_JEWELRY", "Украшения", 3, None),
    ],
    "UNDERWEAR_HOME": [
        # D-56: UNDER_UNDERWEAR («Бельё») и UNDER_SOCKS («Носки…») удалены — нижнее бельё и
        # носки нельзя отдавать (гигиена, даже новые); колготки owner явно оставил. Купальники
        # (SWIM_SWIMSUITS) ретированы тем же правилом (D-71). Ретирование ключей — миграции
        # a1c9e7f2b8d4, b7e2d4a9c1f3 и c3f8a1d6e40b (сид никогда не удаляет).
        ("UNDER_SLEEPWEAR", "Пижамы и халаты", 3, _A),
        ("UNDER_TIGHTS", "Колготки", 3, None),  # one-size / нестандарт (BA call по носкам)
    ],
    "SWIMWEAR": [
        # D-71 (owner 2026-07-25): купальники запрещены к передаче (гигиена — надеваются на голое
        # тело, как бельё). SWIM_SWIMSUITS ретирован миграцией c3f8a1d6e40b; модерация помечает
        # купальник prohibited. Осталась пляжная одежда (парео/туники — надеваются ПОВЕРХ).
        ("SWIM_BEACHWEAR", "Пляжная одежда", 6, _A),
    ],
    # D-83 §2: KIDS остаётся ОДНОЙ группой — дробление на KIDS_APPAREL/KIDS_TOYS/… отклонено.
    # Первый экран пикера — список ГРУПП, и шесть детских групп вместо одной превратили бы 10
    # строк в 15 У ВСЕХ, включая бездетных. Это ровно то раздувание загрузки, против которого
    # директива владельца и принималась. Гранулярность живёт на уровне АТОМИКОВ, где её видит
    # только тот, кто зашёл в «Детское».
    #
    # Цена детской одежды = 6, как у взрослой (owner: «шмотка есть шмотка»). Новых ценовых
    # уровней внутри KIDS не заводим: разброс остаётся сегодняшним, 3 и 6.
    "KIDS": [
        ("KIDS_TOPS", "Детские футболки и кофты", 6, _KH),
        ("KIDS_BOTTOMS", "Детские штаны и шорты", 6, _KH),
        ("KIDS_DRESSES", "Детские платья и юбки", 6, _KH),
        ("KIDS_OUTERWEAR", "Детская верхняя одежда", 6, _KH),
        ("KIDS_FOOTWEAR", "Детская обувь", 6, _KS),
        # Ключ НЕ переименован, только подпись: по нему уже лежат опубликованные вещи, а сид —
        # upsert по key. Теперь это «остальное» рядом с гранулярными, а не единственный вариант.
        ("KIDS_CLOTHING", "Детская одежда (другое)", 6, _KH),
        ("KIDS_ACCESSORIES", "Детские аксессуары", 3, None),
        ("KIDS_TOYS", "Игрушки", 3, None),
        ("KIDS_TOYS_SETS", "Конструкторы и настольные игры", 6, None),
        ("KIDS_BOOKS", "Детские книги", 3, None),
    ],
}

# ── PR-3 (moderation-rework-spec §4.6): кодовая атомарная сверка (кейс А: Юбки↔Шорты) ────────
# Модель по-прежнему классифицирует только в ГРУППЫ (D-44 нетронут) — сверка целиком кодовая, по
# КУРИРУЕМОМУ токен-лексикону model-emitted лейблов. В лексиконе только однозначные слова: «брюки»
# намеренно НЕТ (визуально путается с джинсами, цены равны — вреда нет).
ATOMIC_LABEL_LEXICON: dict[str, tuple[str, ...]] = {
    "BOTTOMS_SHORTS": ("шорты",),
    "BOTTOMS_SKIRTS": ("юбка", "юбки"),
    "BOTTOMS_JEANS": ("джинсы",),
    "FOOTWEAR_HOME": ("тапочки", "тапки", "сланцы"),
    "OUTERWEAR_VESTS": ("жилет", "жилетка"),
    "OUTERWEAR_BLAZERS": ("жакет", "пиджак", "блейзер"),
    "BAGS_CLUTCHES": ("клатч", "кошелек", "кошелёк"),
    # D-83 §2.4: игрушки и книги стоят 3, а соседи по группе KIDS — 6, поэтому дешёвая сторона
    # ОБЯЗАНА быть опознаваема лексиконом, иначе «отдаю конструктор» под видом книги проходит
    # по цене конструктора. Слова только ОДНОСЛОВНЫЕ: `_atomic_mismatch` берёт лейбл целиком
    # только если он разложился ровно в один атомик, а «мягкая игрушка» даёт два токена.
    "KIDS_TOYS": ("игрушка", "кукла", "машинка", "мишка", "фигурка", "погремушка"),
    "KIDS_BOOKS": ("книга", "книжка", "раскраска", "сказки", "энциклопедия"),
}

# Дешёвые детские атомики, чью подмену дорогим ловит лексикон (см. ATOMIC_LABEL_LEXICON выше), и
# все шестибалльные соседи по группе. Выводится ИЗ КАТАЛОГА, а не переписывается руками: новый
# детский атомик за 6 сам попадает во все пары, и забыть его нельзя. KIDS_ACCESSORIES сюда не
# входит осознанно — «детский аксессуар» лексиконом не опознаётся (см. тест полноты).
_KIDS_CHEAP_KNOWN = ("KIDS_TOYS", "KIDS_BOOKS")
_KIDS_SIX = tuple(k for (k, _n, p, _s) in _ATOMICS["KIDS"] if p == 6)

# Пары «detected-атомик ↔ заявленный атомик», при которых мисматч СУЩЕСТВЕНЕН. Выведены из
# ФАКТИЧЕСКИХ base_price_points выше (тест полноты: каждая same-group пара с разными ценами
# обязана быть либо тут, либо в явном списке осознанно непокрытых). Равноценные пары внутри
# ACCESSORIES/TOPS не курируются — там вред только discoverability, не цена.
DISTINCT_ATOMIC_PAIRS: frozenset[frozenset[str]] = frozenset(
    {frozenset({cheap, six}) for cheap in _KIDS_CHEAP_KNOWN for six in _KIDS_SIX}
    | {
        # каталожные (цены равны 6↔6, вред — discoverability; подтверждённый кейс А):
        frozenset({"BOTTOMS_SKIRTS", "BOTTOMS_SHORTS"}),
        frozenset({"BOTTOMS_SKIRTS", "BOTTOMS_JEANS"}),
        # ценодвигающие — ПОЛНОЕ покрытие фактического прайса:
        frozenset({"FOOTWEAR_HOME", "FOOTWEAR_SNEAKERS"}),  # 3 vs 9
        frozenset({"FOOTWEAR_HOME", "FOOTWEAR_BOOTS"}),
        frozenset({"FOOTWEAR_HOME", "FOOTWEAR_SHOES"}),
        frozenset({"FOOTWEAR_HOME", "FOOTWEAR_SANDALS"}),
        frozenset({"OUTERWEAR_VESTS", "OUTERWEAR_JACKETS"}),  # 9 vs 12
        frozenset({"OUTERWEAR_VESTS", "OUTERWEAR_COATS"}),
        frozenset({"OUTERWEAR_VESTS", "OUTERWEAR_PUFFERS"}),
        frozenset({"OUTERWEAR_VESTS", "OUTERWEAR_RAINCOATS"}),
        frozenset({"OUTERWEAR_BLAZERS", "OUTERWEAR_JACKETS"}),  # 9 vs 12
        frozenset({"OUTERWEAR_BLAZERS", "OUTERWEAR_COATS"}),
        frozenset({"OUTERWEAR_BLAZERS", "OUTERWEAR_PUFFERS"}),
        frozenset({"OUTERWEAR_BLAZERS", "OUTERWEAR_RAINCOATS"}),
        frozenset({"BAGS_CLUTCHES", "BAGS_BAGS"}),  # 6 vs 9
        frozenset({"BAGS_CLUTCHES", "BAGS_BACKPACKS"}),
    }
)

# Осознанно НЕ покрытые ценодвигающие пары — ровно дешёвые стороны, чей лейбл лексикону не
# даётся. Живёт здесь, а не в тесте: это решение каталога, и тест обязан его читать, а не
# держать свою копию. Пустой лексикон + отсутствие пары = дыра, тест такое валит.
UNCOVERED_CHEAP_ATOMICS: frozenset[str] = frozenset(
    {
        # «Детские аксессуары» — не вещь, а мешок разнородного (шапка, рюкзачок, заколка).
        # Однословного токена, который бы их опознал и не бил в соседние атомики, нет; дельта
        # цены 3 против 6. Ловим downstream-телеметрией, не лексиконом (D-83 §2.4).
        "KIDS_ACCESSORIES",
    }
)

# atomic key → group key (двойная подсказка M0: атомик — только ВНУТРИ detected-группы).
ATOMIC_TO_GROUP: dict[str, str] = {
    key: group for group, rows in _ATOMICS.items() for (key, _n, _p, _s) in rows
}

# D-52: RU display labels for size chips (mobile does NOT hardcode these — served via
# GET /categories). APPAREL leads with the RU number + letter suffix (ux gate: number-first); shoes/
# kids-shoe = plain number; kids height = «N см». Order follows SIZE_SCALE_MEMBERS (ascending).
_APPAREL_LETTER: dict[str, str] = {
    "40": "XXS",
    "42": "XS",
    "44": "S",
    "46": "M",
    "48": "L",
    "50": "XL",
    "52": "XXL",
    "54": "3XL",
    "56": "4XL",
}


def _size_num(size: ItemSize) -> str:
    return size.value.rsplit("_", 1)[1]  # "APPAREL_44" → "44"


def _size_label(scale: SizeScale, size: ItemSize) -> str:
    num = _size_num(size)
    if scale is SizeScale.APPAREL:
        return f"{num} / {_APPAREL_LETTER[num]}"
    if scale is SizeScale.KIDS_HEIGHT:
        return f"{num} см"
    return num  # SHOE / KIDS_SHOE — plain RU number


# {scale: [(code, label)]} — the picker/filter chip source of truth (mirrored to mobile).
SIZE_SCALE_OPTIONS: dict[SizeScale, list[tuple[str, str]]] = {
    scale: [(s.value, _size_label(scale, s)) for s in members]
    for scale, members in SIZE_SCALE_MEMBERS.items()
}


def _build_seed() -> list[dict[str, object]]:
    """Flatten groups→atomics into the seed rows, stamping a global picker sort_order."""
    seed: list[dict[str, object]] = []
    order = 0
    for group in CATEGORY_GROUPS:
        for key, name, base, size_scale in _ATOMICS[group["key"]]:
            seed.append(
                {
                    "key": key,
                    "name": name,
                    "group_key": group["key"],
                    "base_price_points": base,
                    "sort_order": order,
                    "size_scale": size_scale,
                }
            )
            order += 1
    return seed


CATEGORY_SEED: list[dict[str, object]] = _build_seed()

# Distinct group slugs, in order — the moderator's classification target (D-44).
CATEGORY_GROUP_KEYS: list[str] = [g["key"] for g in CATEGORY_GROUPS]

# D-02: bases stay on the ×3 scale {3,6,9,12}. Soft guard against a typo (e.g. 10 for 9) that would
# break the pricing intuition + the 9-point signup bonus (D-01). Not a DB CHECK — owner tuning by
# telemetry stays open (BA gate FR-5.2).
if not all(
    isinstance(c["base_price_points"], int) and c["base_price_points"] % 3 == 0
    for c in CATEGORY_SEED
):
    raise ValueError("Category base_price_points must stay on the ×3 scale (D-02)")


async def seed_categories(session: AsyncSession) -> int:
    """Idempotent upsert of the catalogue (re-running updates name/price/group/order by key).
    Does NOT remove retired keys — that's a one-time data migration (D-44 backfill)."""
    stmt = pg_insert(Category).values(CATEGORY_SEED)
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={
            "name": stmt.excluded.name,
            "base_price_points": stmt.excluded.base_price_points,
            "group_key": stmt.excluded.group_key,
            "sort_order": stmt.excluded.sort_order,
            "size_scale": stmt.excluded.size_scale,
        },
    )
    await session.execute(stmt)
    return len(CATEGORY_SEED)
