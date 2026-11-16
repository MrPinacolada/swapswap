"""Быстрые вопросы и уточнения Нити — закрытый словарь сервера (волна 4, `18-wave4-spec.md` 2.7).

Клиент шлёт только `chip_id`; объявить свой текст бесплатным он не может. Два вида:

- **быстрые вопросы** (`Kind.ASK`) — намерение известно заранее, разбор вопроса (шаг А) не нужен,
  ответ пишет модель (шаг Б); лимит не тратят, у них свой суточный потолок и кэш на день;
- **уточнения** (`Kind.REFINE`) — действие над прошлым ответом: подборщик с правкой и шаблонный
  текст, без модели (решение владельца 21.10).

Подписи — голосом Нити: без прошедшего времени о себе, без длинного тире.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Final


class Kind(StrEnum):
    ASK = "ask"
    REFINE = "refine"
    #: Переход на клиенте (12д и «Снять свою вещь»): сервер такой вопрос не принимает.
    ROUTE = "route"


@dataclass(frozen=True)
class Intent:
    """Что известно о вопросе без разбора: задача, повод, день, сдвиг."""

    task: str = "outfit"
    occasion: str | None = None
    day: str = "unspecified"
    shift: str = "none"
    looks_wanted: int = 2
    capsule_days: int = 0
    own_only: bool = False
    exclude_slots: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Chip:
    id: str
    label: str
    kind: Kind
    intent: Intent
    #: Где показывать: первый заход, вход из «Сегодня», вход из вещи.
    surfaces: tuple[str, ...] = ()


_CHIPS: Final[tuple[Chip, ...]] = (
    # Первый заход (холст 12, макет Д4 16.11): над полем. Первая — «С чем носить…»: переход на
    # клиенте к выбору вещи (шторка Д5), сервер такой вопрос не принимает. Остальные тап сразу
    # отправляет. «С чем носить пальто» (`ask_pair_outer`) со входа снята: главный спрос —
    # «с чем носить МОЮ вещь», а не угаданное пальто (SPEC-0-1, шаг 3, B4).
    Chip("pick_item", "С чем носить…", Kind.ROUTE, Intent(), ("start",)),
    Chip(
        "ask_tomorrow",
        "Что надеть завтра",
        Kind.ASK,
        Intent(day="tomorrow"),
        ("start", "start_empty"),
    ),
    Chip("ask_pair_outer", "С чем носить пальто", Kind.ASK, Intent(task="pair_with")),
    Chip("ask_missing", "Чего не хватает в Шкафу", Kind.ASK, Intent(task="missing"), ("start",)),
    Chip(
        "ask_weekend",
        "Образ на выходные",
        Kind.ASK,
        Intent(occasion="everyday", day="weekend"),
        ("start", "start_empty"),
    ),
    # Шкаф пуст (макет Д6): вместо «С чем носить…» на экране кнопка «Прислать фото вещи», а про
    # «чего не хватает» спрашивать нечего. Подпись — по сезону, см. `base_label`.
    Chip("ask_base", "База из магазинов", Kind.ASK, Intent(task="shop"), ("start_empty",)),
    # Вход из «Сегодня» (12з).
    Chip("ask_today_dressier", "Наряднее", Kind.ASK, Intent(shift="dressier"), ("today",)),
    Chip(
        "ask_today_no_outer",
        "Без пальто",
        Kind.ASK,
        Intent(exclude_slots=("OUTERWEAR",)),
        ("today",),
    ),
    Chip("ask_today_simpler", "Попроще", Kind.ASK, Intent(shift="simpler"), ("today",)),
    # Вход из своей вещи (12е → 12ж).
    Chip("ask_item_pair", "С чем носить", Kind.ASK, Intent(task="pair_with"), ("item",)),
    Chip(
        "ask_item_occasion",
        "Куда это надеть",
        Kind.ASK,
        Intent(task="pair_with", looks_wanted=3),
        ("item",),
    ),
    # Уточнения под ответом — без модели.
    Chip("more", "Ещё варианты", Kind.REFINE, Intent(shift="more")),
    Chip("simpler", "Попроще", Kind.REFINE, Intent(shift="simpler")),
    Chip("dressier", "Наряднее", Kind.REFINE, Intent(shift="dressier")),
    Chip("warmer", "Теплее", Kind.REFINE, Intent(shift="warmer")),
    Chip("own_only", "Только из моего", Kind.REFINE, Intent(own_only=True)),
    Chip("what_missing", "Чего не хватает", Kind.REFINE, Intent(task="missing")),
    Chip("base_from_shops", "Подбери базу из магазинов", Kind.REFINE, Intent(task="shop")),
    Chip("everyday", "На каждый день", Kind.REFINE, Intent(occasion="everyday")),
    Chip("office", "В офис", Kind.REFINE, Intent(occasion="office")),
    Chip("date", "На свидание", Kind.REFINE, Intent(occasion="date")),
    Chip("party", "На вечеринку", Kind.REFINE, Intent(occasion="party")),
)

_ROUTES: Final[tuple[Chip, ...]] = (
    # Пути из 12д («Нужно хоть что-то одно») и «Снять свою вещь» — переходы на клиенте.
    Chip("shoot_item", "Снять свою вещь", Kind.ROUTE, Intent()),
    Chip("build_mood", "Собрать мудборд", Kind.ROUTE, Intent()),
    Chip("browse_shops", "Полистать магазины", Kind.ROUTE, Intent()),
    # Шаг 4: после ответа на вопрос с фото — нынешний путь добавления в Шкаф с этим фото (12в).
    Chip("add_photo_item", "Добавить вещь в Шкаф", Kind.ROUTE, Intent()),
)

CHIPS: Final[dict[str, Chip]] = {c.id: c for c in (*_CHIPS, *_ROUTES)}


def get(chip_id: str) -> Chip | None:
    return CHIPS.get(chip_id)


_SEASON_WORD: Final[tuple[str, ...]] = ("зиму", "весну", "лето", "осень")


def base_label(day: date) -> str:
    """Подпись `ask_base`: «База на осень». Сезон — по местной дате человека."""
    return f"База на {_SEASON_WORD[(day.month % 12) // 3]}"


def for_surface(surface: str) -> list[Chip]:
    return [c for c in _CHIPS if surface in c.surfaces]
