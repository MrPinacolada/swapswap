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

# Atomic categories per group: (atomic key, RU name, size_scale | None).
# Names use concrete garment nouns (ux gate: «Верх»/«Верхняя одежда» were confusable homonyms).
# size_scale (D-52) hangs off the atomic (kids clothing→рост, kids footwear→shoe — same group,
# different scale). None = no size axis (bags/accessories/socks/домашняя обувь — one-size).
_A = SizeScale.APPAREL
_S = SizeScale.SHOE
_KH = SizeScale.KIDS_HEIGHT
_KS = SizeScale.KIDS_SHOE
_ATOMICS: dict[str, list[tuple[str, str, SizeScale | None]]] = {
    "TOPS": [
        ("TOPS_TSHIRTS", "Футболки и майки", _A),
        ("TOPS_SHIRTS", "Рубашки и блузки", _A),
        ("TOPS_SWEATERS", "Свитеры и кофты", _A),
        ("TOPS_HOODIES", "Худи и свитшоты", _A),
        ("TOPS_TOPS", "Топы", _A),
    ],
    "BOTTOMS": [
        ("BOTTOMS_JEANS", "Джинсы", _A),
        ("BOTTOMS_PANTS", "Брюки", _A),
        ("BOTTOMS_SKIRTS", "Юбки", _A),
        ("BOTTOMS_SHORTS", "Шорты", _A),
        ("BOTTOMS_LEGGINGS", "Легинсы", _A),
    ],
    "DRESSES": [
        ("DRESSES_DRESSES", "Платья", _A),
        ("DRESSES_JUMPSUITS", "Комбинезоны", _A),
        ("DRESSES_SUNDRESSES", "Сарафаны", _A),
    ],
    "OUTERWEAR": [
        ("OUTERWEAR_JACKETS", "Куртки", _A),
        # D-0.17 (владелец 22.09): свой атомик жакетам и пиджакам. До него магазинные узлы
        # «Жакеты, пиджаки» (Ostin) и «Жакеты | Жилеты» (Love Republic) маппились группой, и
        # 115 карточек висели в очереди модератора. Цена 9, как у жилета: надевается поверх, но
        # это не куртка и не пальто за 12. Группа OUTERWEAR, а не TOPS: вещь носится поверх
        # другой, и нейромодератор (он классифицирует в ГРУППУ) видит на фото верхний слой.
        ("OUTERWEAR_COATS", "Пальто", _A),
        ("OUTERWEAR_PUFFERS", "Пуховики и парки", _A),
        ("OUTERWEAR_RAINCOATS", "Плащи и ветровки", _A),
        ("OUTERWEAR_BLAZERS", "Жакеты и пиджаки", _A),
        ("OUTERWEAR_VESTS", "Жилеты", _A),
    ],
    "FOOTWEAR": [
        ("FOOTWEAR_SNEAKERS", "Кроссовки и кеды", _S),
        ("FOOTWEAR_BOOTS", "Ботинки и сапоги", _S),
        ("FOOTWEAR_SHOES", "Туфли", _S),
        ("FOOTWEAR_SANDALS", "Босоножки", _S),
        ("FOOTWEAR_HOME", "Домашняя обувь", None),  # тапочки обычно one-size (BA call)
    ],
    "BAGS": [
        ("BAGS_BAGS", "Сумки", None),
        ("BAGS_BACKPACKS", "Рюкзаки", None),
        ("BAGS_CLUTCHES", "Клатчи и кошельки", None),
    ],
    "ACCESSORIES": [
        ("ACC_HATS", "Шапки", None),
        ("ACC_SCARVES", "Шарфы и платки", None),
        ("ACC_GLOVES", "Перчатки", None),
        ("ACC_BELTS", "Ремни", None),
        ("ACC_GLASSES", "Очки", None),
        ("ACC_JEWELRY", "Украшения", None),
    ],
    "UNDERWEAR_HOME": [
        # D-56: UNDER_UNDERWEAR («Бельё») и UNDER_SOCKS («Носки…») удалены — нижнее бельё и
        # носки нельзя отдавать (гигиена, даже новые); колготки owner явно оставил. Купальники
        # (SWIM_SWIMSUITS) ретированы тем же правилом (D-71). Ретирование ключей — миграции
        # a1c9e7f2b8d4, b7e2d4a9c1f3 и c3f8a1d6e40b (сид никогда не удаляет).
        ("UNDER_SLEEPWEAR", "Пижамы и халаты", _A),
        ("UNDER_TIGHTS", "Колготки", None),  # one-size / нестандарт (BA call по носкам)
    ],
    "SWIMWEAR": [
        # D-71 (owner 2026-07-25): купальники запрещены к передаче (гигиена — надеваются на голое
        # тело, как бельё). SWIM_SWIMSUITS ретирован миграцией c3f8a1d6e40b; модерация помечает
        # купальник prohibited. Осталась пляжная одежда (парео/туники — надеваются ПОВЕРХ).
        ("SWIM_BEACHWEAR", "Пляжная одежда", _A),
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
        ("KIDS_TOPS", "Детские футболки и кофты", _KH),
        ("KIDS_BOTTOMS", "Детские штаны и шорты", _KH),
        ("KIDS_DRESSES", "Детские платья и юбки", _KH),
        ("KIDS_OUTERWEAR", "Детская верхняя одежда", _KH),
        ("KIDS_FOOTWEAR", "Детская обувь", _KS),
        # Ключ НЕ переименован, только подпись: по нему уже лежат опубликованные вещи, а сид —
        # upsert по key. Теперь это «остальное» рядом с гранулярными, а не единственный вариант.
        ("KIDS_CLOTHING", "Детская одежда (другое)", _KH),
        ("KIDS_ACCESSORIES", "Детские аксессуары", None),
        ("KIDS_TOYS", "Игрушки", None),
        ("KIDS_TOYS_SETS", "Конструкторы и настольные игры", None),
        ("KIDS_BOOKS", "Детские книги", None),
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

# atomic key → group key (двойная подсказка M0: атомик — только ВНУТРИ detected-группы).
ATOMIC_TO_GROUP: dict[str, str] = {
    key: group for group, rows in _ATOMICS.items() for (key, _n, _s) in rows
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
        for key, name, size_scale in _ATOMICS[group["key"]]:
            seed.append(
                {
                    "key": key,
                    "name": name,
                    "group_key": group["key"],
                    "sort_order": order,
                    "size_scale": size_scale,
                }
            )
            order += 1
    return seed


CATEGORY_SEED: list[dict[str, object]] = _build_seed()

# Distinct group slugs, in order — the moderator's classification target (D-44).
CATEGORY_GROUP_KEYS: list[str] = [g["key"] for g in CATEGORY_GROUPS]


async def seed_categories(session: AsyncSession) -> int:
    """Idempotent upsert of the catalogue (re-running updates name/group/order/scale by key).
    Does NOT remove retired keys — that's a one-time data migration (D-44 backfill)."""
    stmt = pg_insert(Category).values(CATEGORY_SEED)
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={
            "name": stmt.excluded.name,
            "group_key": stmt.excluded.group_key,
            "sort_order": stmt.excluded.sort_order,
            "size_scale": stmt.excluded.size_scale,
        },
    )
    await session.execute(stmt)
    return len(CATEGORY_SEED)
