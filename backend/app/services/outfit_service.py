"""Автоподбор образов — ядро §3.3 «Образ дня».

Чистый модуль: на вход список вещей и погодные условия, на выход список комбинаций. Ни сессии, ни
запросов, ни времени — всё, что делает результат недетерминированным, приходит аргументом. Так
правила проверяются тестами напрямую, а не через три слоя HTTP.

**Скелет образа.** `TOP + BOTTOM` либо `DRESS`. Обувь, верхняя одежда и аксессуары — надстройка.

Обувь НЕ обязательна, и это решение, а не упрощение: два куска ресёрча противоречили друг другу
(один требовал обувь в скелете, второй нет), а замер локального шкафа показал шесть вещей и ноль
обуви. Обязательная обувь означала бы ноль образов у всех, у кого шкаф есть. Отдельно: «обувь без
одежды — не образ» держит `look_tryon.build_plan`, так что вырожденный случай закрыт и без нас.

**Слоистость разрешена.** `DRESS + TOP + BOTTOM` одновременно — легальная комбинация (D-98,
взаимоисключение снял владелец 2026-08-16), и генератор обязан УМЕТЬ её предлагать, а не просто не
запрещать. Поэтому она заведена отдельным скелетом, а не «получится случайно»: дефолтная реализация
без явного скелета тихо восстановила бы старое исключение.

**Погода отсеивает, а не сортирует** — FR-1 из спеки `docs/architecture/look-of-the-day.md`.
В шкафу вещь не по сезону опускается вниз, но остаётся; здесь — не попадает в кандидаты вовсе.
Разница в том, кто утверждает: в шкафу человек ищет своё и обязан найти, в образе утверждает
система, и утверждение обязано быть верным. Показать комплект с шубой при +30 — §5 п.1, единственный
антипаттерн, всплывший у трёх приложений независимо.

**Отсев спрашивает про ВЕЩЬ, а не про группу (D-118).** Здесь стояла обратная запись —
предупреждение, что сигнал групповой, свитер и майка обе `TOPS`, и шерстяной свитер при +30
остаётся валидным.
С появлением `WardrobeItem.warmth` этот предел снят: балл считается на вещь, и свитер при +30
получает 24 против 80 у майки, то есть не проходит порог вовсе.

Предел остался ровно один и он честный: **вещь без распознанного тепла считается по кривой
группы**, как и раньше. Так ведут себя все вещи, заведённые до D-118, и все, у кого распознавание
промолчало. Это не деградация до старого поведения по недосмотру, а его сознательное сохранение:
выдумать вещи утепление, которого мы не знаем, значило бы ошибаться увереннее, чем можем.
"""

from __future__ import annotations

import random
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.models.enums import LookSlot
from app.models.wardrobe_item import WardrobeItem
from app.services import style_dicts
from app.services.wardrobe_service import AUTO_SUGGEST_GROUPS, GROUP_TO_SLOT, slot_for_group
from app.services.weather_score import Conditions, score

#: Ниже этого балла группа в подбор не идёт вовсе — это и есть жёсткий отсев.
#: 30 выбрано по таблице D-116: при +30 верхняя одежда получает ~10 и отсекается, платья при −18
#: получают 15 и отсекаются, а сумки (ровные 60) проходят всегда — им сезона нет.
WEATHER_GATE = 30.0

#: Верхнюю одежду мало не отсеять — её надо ещё и не навязывать в тёплый день. Порог выше
#: пропускного: при +12 она получает ~60 и предлагается, при +25 ~15 и молчит.
OUTERWEAR_INCLUDE = 50.0

#: Аксессуар в образе один. Кап образа выше (`max_accessories`), но автоподбор — это предложение,
#: а не сборка: навесить человеку четыре аксессуара разом значит выдать не образ, а витрину.
MAX_AUTO_ACCESSORIES = 1

#: Границы сканирования полосы уместности — рабочий домен таблицы порогов.
_BAND_MIN = -30.0
_BAND_MAX = 40.0

#: Скелеты в порядке предпочтения. Слоистый (D-98) идёт последним: он законен и должен быть
#: достижим, но повседневный образ — всё-таки не три слоя.
SKELETONS: tuple[tuple[LookSlot, ...], ...] = (
    (LookSlot.TOP, LookSlot.BOTTOM),
    (LookSlot.DRESS,),
    (LookSlot.DRESS, LookSlot.TOP, LookSlot.BOTTOM),
)


@dataclass(frozen=True)
class Outfit:
    """Одна предложенная комбинация. `members` уже в порядке слоёв «от тела наружу» — тем же, что
    у примерки, чтобы карточка и цепочка не расходились."""

    members: tuple[tuple[LookSlot, WardrobeItem], ...]
    #: СРЕДНИЙ погодный балл участников. Годится СРАВНИВАТЬ образы между собой и не годится
    #: показывать человеку: это внутренний сигнал ранжирования, а не оценка вкуса (гейт UX).
    #:
    #: Среднее, а не сумма. Балл вещи лежит в [0, 100] (`weather_score.score`), поэтому сумма
    #: росла просто от ЧИСЛА вещей: скелеты дают 1, 2 и 3 базовые вещи, а верх, обувь и аксессуар
    #: добавляются всем одинаково — и слоистый образ (D-98) всплывал первым не потому, что он
    #: уместнее сегодня, а потому, что в нём на вещь больше. Систематически, при любой погоде.
    #:
    #: Это стоило денег, а не только качества выдачи: `SLATE_SIZE` равен единице, первый образ и
    #: есть тот, который заказывают у fashn, а каждая лишняя вещь в нём — лишний платный шаг
    #: цепочки. То есть сортировка по сумме покупала самый дорогой вариант из имеющихся.
    weather_score: float
    #: Образ прошёл НЕ по погоде, а как запасной вариант — по погоде собрать было не из чего.
    #: Такие показываются с честной подписью, а не молча: молчание здесь и есть §5 п.1.
    off_weather: bool = False

    @property
    def item_ids(self) -> frozenset[int]:
        return frozenset(wi.id for _, wi in self.members)


def item_score(wi: WardrobeItem, c: Conditions | None) -> float:
    """Балл уместности КОНКРЕТНОЙ вещи сегодня. Без погоды — ноль: сравнивать нечего, и
    единственный корректный ответ «порядок не меняем» (см. `_passes_weather`)."""
    if c is None:
        return 0.0
    # B-77: атомик несёт ось открытости — шорты перестают быть неотличимыми от джинсов.
    return score(wi.group_key, c, wi.warmth, category_key=wi.category_key)


def _passes_weather(wi: WardrobeItem, c: Conditions | None) -> bool:
    """Погоды нет — проходят все. Это тот же контракт, что у `weather.get()`: отсутствие погоды
    означает «не пересортировываем», а не «прячем всё подряд»."""
    if c is None:
        return True
    return item_score(wi, c) >= WEATHER_GATE


def eligible_by_slot(
    items: list[WardrobeItem], c: Conditions | None
) -> dict[LookSlot, list[WardrobeItem]]:
    """Кандидаты по слотам после двух отсевов: группа разрешена автоподбору и вещь проходит по
    погоде.

    Порядок внутри слота сохраняется — он приходит из `list_items` (ручной порядок шкафа), и
    ротация ниже перемешивает уже его, а не случайную выборку из БД.
    """
    out: dict[LookSlot, list[WardrobeItem]] = {}
    for wi in items:
        group = wi.group_key or ""
        if group not in AUTO_SUGGEST_GROUPS:
            continue
        if not _passes_weather(wi, c):
            continue
        out.setdefault(slot_for_group(group), []).append(wi)
    return out


def missing_for_skeleton(items: list[WardrobeItem]) -> list[str]:
    """Каких групп не хватает, чтобы подбор вообще заработал. Пусто — значит уже работает.

    Считается БЕЗ погоды намеренно: текст дефицита говорит «добавь низ», и он не должен меняться
    от того, что сегодня дождь. Погода режет уже собранное, а не то, чего у человека нет.
    """
    have = {wi.group_key for wi in items}
    if "DRESSES" in have or ("TOPS" in have and "BOTTOMS" in have):
        return []
    if "TOPS" in have:
        return ["BOTTOMS"]  # низ ближе к готовому образу, чем платье
    if "BOTTOMS" in have:
        return ["TOPS"]
    return ["TOPS", "BOTTOMS"]


def missing_in_look(items: list[WardrobeItem]) -> str | None:
    """Какого слота нет в образе (карточка образа, правило §27): сначала основа — верх и низ или
    платье, — потом обувь. Без погоды, как `missing_for_skeleton`: это состав образа, а не
    прогноз."""
    if not items:
        return None
    skeleton = missing_for_skeleton(items)
    if skeleton:
        return skeleton[0]
    if "FOOTWEAR" not in {wi.group_key for wi in items}:
        return "FOOTWEAR"
    return None


def _bag(
    pool: list[WardrobeItem], recently_shown: frozenset[int], rnd: random.Random
) -> list[WardrobeItem]:
    """Мешок ротации: сначала то, что давно не показывали, внутри каждой половины — вперемешку.

    Без него при шкафе из двух-трёх вещей в слоте одна и та же пара выпадала бы неделями — ровно
    то, на что жалуются в чужих приложениях. Чистый хеш от даты этого не решает: он стабилен, но
    ничего не знает о том, что уже показывали.
    """
    fresh = [wi for wi in pool if wi.id not in recently_shown]
    stale = [wi for wi in pool if wi.id in recently_shown]
    rnd.shuffle(fresh)
    rnd.shuffle(stale)
    return fresh + stale


def comfort_band(items: Iterable[WardrobeItem]) -> tuple[float | None, float | None] | None:
    """Полоса температур, в которой образ ХОРОШ: границы `T_ref`, где все его вещи держат
    `COMFORT_GATE`. `None` на конце — открытая граница, `None` вместо пары — полоса не ограничена
    вовсе.

    Зачем это в карточке (owner 2026-08-25). Жёсткий отсев при бедном шкафе выдаёт пустоту, а
    пустота человеку не помогает. Подпись снимает конфликт: показать несезонный образ МОЛЧА — это
    §5 п.1, а показать его с честной подписью «хорош для +18°…+25°» — это два факта рядом, и
    решает человек. Мы ничего не обещаем, поэтому и обмануть не можем.

    B-77 этап 2: полоса считается ПОВЕЩЕВО, а не по голым группам. Групповая редакция структурно
    не видела ни утепления, ни открытости — и потому у «верха с низом» полоса всегда была весь
    домен. Это больше не факт: шорты ограничивают её снизу exposure-штрафом, тёплый свитер —
    сверху завалом тепла. Прежнее правило honest-zero не тронуто: вещь без `category_key` и без
    `warmth` дельт не получает и считается по кривой группы, как раньше.

    Порог — `COMFORT_GATE`, НЕ `WEATHER_GATE`, и это не вкус, а замер (UX-гейт 2026-08-28).
    Отбор-порог 30 отвечает «можно ли это вообще предложить», и полоса по нему у «платье MID +
    куртка MID» выдаёт «+4…+20» — ровно тот диапазон-от-осени-до-лета, который владелец уже
    браковал как фигню (2026-08-25). Слово подписи — «хорош», это про комфорт; 62 откалиброван
    по границам, на которых человек сам меняет одежду (см. комментарий у `COMFORT_GATE`), и на
    том же пороге стоит бадж — подпись и бадж не могут разойтись в оценке одной и той же вещи.

    ⚠️ Полоса информативна всё же не всегда. Образ из «средних» вещей (рубашка MID + джинсы MID)
    держит комфорт на всём домене — «для любой погоды» был бы шумом. А смешанный сезон (лёгкая
    юбка + тёплый свитер) не имеет общего окна комфорта вовсе. В обоих случаях возвращаем `None`,
    и карточка держится на одной generic-подписи флага.
    """
    pool = [wi for wi in items if (wi.group_key or "") in AUTO_SUGGEST_GROUPS]
    if not pool:
        return None
    lo: float | None = None
    hi: float | None = None
    prev_ok = False
    # Шаг 0.5 °C: полосы задаются кусочно-линейными кривыми, границы получаются с точностью до
    # полуградуса — для подписи, округляемой до целого, этого с запасом.
    t = _BAND_MIN
    while t <= _BAND_MAX + 1e-9:
        c = Conditions(t_ref=t)
        ok = all(
            score(wi.group_key, c, wi.warmth, category_key=wi.category_key) >= COMFORT_GATE
            for wi in pool
        )
        if ok and not prev_ok and t > _BAND_MIN:
            lo = t
        if not ok and prev_ok:
            hi = t - 0.5
        prev_ok = ok
        t = round(t + 0.5, 1)
    if not prev_ok and hi is None and lo is None:
        return None  # ни одной комфортной точки — окна нет, сказать нечего
    if lo is None and hi is None:
        return None  # хорош всюду — подпись была бы шумом
    return (lo, hi)


#: Порог «мокро»: слабее этого дождь для одежды не событие.
WET_MM_H = 0.2

#: Порог КОМФОРТА для баджа. Строже, чем `WEATHER_GATE` (30), и это не разнобой, а два разных
#: вопроса. Гейт отбора отвечает «можно ли вообще это предложить» и намеренно мягкий: иначе в
#: маленьком шкафу предлагать станет нечего. Бадж отвечает «удобно ли будет прямо сейчас».
#:
#: Число выбрано по самой шкале, а не на глаз (замер 2026-08-26, balls/°C):
#:   лёгкий верх   +18…+26 → 82   +10 → 70   +5 → 59   0 → 49   −5 → 41
#:   тёплый верх   −10…+5 → 82    +14 → 66   +18 → 55  +22 → 45  +26 → 34
#:   средний верх  везде 68…80
#: При 62 лёгкая вещь предупреждает ниже примерно +6, тёплая — выше примерно +15, а средняя молчит
#: всегда. Это ровно те границы, на которых человек сам меняет одежду.
COMFORT_GATE = 62.0


_BADGE_GROUPS: frozenset[str] = frozenset({"TOPS", "OUTERWEAR", "BOTTOMS", "DRESSES", "FOOTWEAR"})


def weather_badge(items: Iterable[WardrobeItem], c: Conditions) -> tuple[str, str]:
    """Как этот образ соотносится с погодой ПРЯМО СЕЙЧАС. Возвращает (тон, текст).

    Смысл появился 2026-08-26 и он другой, чем у `weather_note`. Раньше подпись была оговоркой к
    запасному варианту: «собрать по погоде было не из чего, вот что есть». Владелец переопределил
    её роль: подбор делается ОДИН РАЗ, на первом входе за сутки, а на каждом следующем открытии
    пересчитывается только это — «сейчас норм», «будет прохладно», «жарко», «промокнешь».

    Порог здесь СВОЙ, строже отборочного (см. `COMFORT_GATE`). Соблазн переиспользовать
    `WEATHER_GATE` был, и он неверен: при 30 лёгкая футболка при нуле градусов набирает 49 и бадж
    молчит. Отбор мягкий намеренно, иначе в маленьком шкафу нечего будет предлагать вовсе; комфорт
    к этому отношения не имеет.

    Считается повещево и с учётом утепления (D-118), а не «плюс пять градусов от той погоды, при
    которой собирали»: свитер и футболка одинаково лежат в группе TOPS, и без утепления вердикт
    был бы одинаковым для обоих.

    Бадж может предупредить и у только что собранного образа — это не сбой, а честность: значит по
    погоде собрать было не из чего, и лучше сказать об этом, чем промолчать.

    Порядок проверок: сначала температура, потом осадки. Промокнуть неприятно, но замёрзнуть в
    майке при +4 хуже, и говорить об этом надо первым.

    Текст — со строчной буквы и без подлежащего: он не самостоятельная фраза, а ХВОСТ строки,
    которую собирает клиент («+15° · облачно · будет прохладно»). Владелец попросил ровно такую
    форму: сначала факт о погоде, потом следствие для этого образа. Собирать её на сервере значило
    бы завести здесь второй русский словарь состояний погоды — первый уже живёт на клиенте.
    """
    # B-77: сумки и аксессуары в вердикте НЕ участвуют — их кривые не согласованы с порогами
    # (плоские 60 у сумок < COMFORT_GATE всегда: любой образ с сумкой говорил «будет прохладно»
    # даже в +35, аксессуары выше ~+7 давали вечное «будет жарко»). Комфорт меряется по надетому.
    wearable = [wi for wi in items if (wi.group_key or "") in _BADGE_GROUPS]
    if not wearable:
        return "ok", "в этом норм"
    worst = min(wearable, key=lambda wi: item_score(wi, c))
    now = item_score(worst, c)
    if now < COMFORT_GATE:
        warmer = item_score(worst, Conditions(t_ref=c.t_ref + 5.0))
        return ("hot", "будет жарко") if warmer < now else ("cold", "будет прохладно")
    # Осадки — отдельная ось: балл уместности считает температуру, а не воду. Верхний слой здесь
    # единственная защита, которую мы вообще умеем видеть по составу образа.
    wet = c.rain_mm_h >= WET_MM_H or c.snow
    covered = any(GROUP_TO_SLOT.get(wi.group_key or "") is LookSlot.OUTERWEAR for wi in wearable)
    if wet and not covered:
        return "wet", "промокнешь"
    return "ok", "в этом норм"


def weather_note(items: Iterable[WardrobeItem], t_ref: float) -> str | None:
    """Чего образу не хватает ИМЕННО СЕГОДНЯ. `None` — всё в порядке, подписи не будет.

    Это утверждение про ОДНУ ТОЧКУ, а не про диапазон, и в этом всё дело. Диапазон уместности —
    пересечение кривых групп, и осмысленным он не бывает: платье хочет тепла, куртка холода, при
    мягком пороге пересечение растягивается от осени до лета («+4…+20» — владелец назвал это
    фигнёй, и справедливо), при жёстком схлопывается в два градуса или исчезает. В точке
    пересекать нечего: берём худшую группу и смотрим, в какую сторону она промахнулась.

    Направление определяется наклоном её кривой: если на пять градусов теплее вещь становится ещё
    менее уместной — значит она для холода, и сегодня будет жарко. И наоборот.

    D-118: худшая ВЕЩЬ, а не худшая группа. Раньше в образе «свитер + джинсы» при +30 худшей
    считалась группа `TOPS` с баллом 71, подписи не было, и человек читал молчание как одобрение.
    """
    # B-77: сумки и аксессуары в вердикте НЕ участвуют — их кривые не согласованы с порогами
    # (плоские 60 у сумок < COMFORT_GATE всегда: любой образ с сумкой говорил «будет прохладно»
    # даже в +35, аксессуары выше ~+7 давали вечное «будет жарко»). Комфорт меряется по надетому.
    wearable = [wi for wi in items if (wi.group_key or "") in _BADGE_GROUPS]
    if not wearable:
        return None
    here = Conditions(t_ref=t_ref)
    warmer_c = Conditions(t_ref=t_ref + 5.0)
    worst = min(wearable, key=lambda wi: item_score(wi, here))
    now = item_score(worst, here)
    if now >= WEATHER_GATE:
        return None
    warmer = item_score(worst, warmer_c)
    return "будет жарко" if warmer < now else "будет прохладно"


def generate(
    items: list[WardrobeItem],
    c: Conditions | None,
    *,
    count: int,
    recently_shown: frozenset[int] = frozenset(),
    seed: int = 0,
    cached_prefixes: frozenset[tuple[int, ...]] = frozenset(),
    style: Mapping[str, Any] | None = None,
    anchors: tuple[WardrobeItem, ...] = (),
    exclude_ids: frozenset[int] = frozenset(),
    exclude_slots: frozenset[LookSlot] = frozenset(),
    formality: str | None = None,
    source_rank: Mapping[int, int] | None = None,
) -> list[Outfit]:
    """До `count` разных комбинаций. Меньше — значит больше из этого шкафа не собирается.

    Принимает СЫРЫЕ условия, а не готовый словарь баллов по группам (так было до D-118). Готовый
    словарь по группам стал бы прямым запретом на вещевой сигнал: у свитера и майки один ключ.

    Пустой результат — штатный ответ, а не ошибка: он означает либо «скелет не набирается»
    (см. `missing_for_skeleton`), либо «всё, что есть, отсеяла погода».

    Волна 4 (Нить, `18-wave4-spec.md` 2.3) — параметры, без которых результат побайтно прежний:
    - `anchors` — вещи, которые обязаны войти («с чем носить это пальто»): занимают свой слот в
      каждом образе, погодный отсев их не убирает, образ тогда помечается `off_weather`;
    - `exclude_ids`, `exclude_slots` — «без пальто», «без этой вещи»;
    - `formality` — `dressier` / `simpler`: ключ сортировки сразу после погоды;
    - `source_rank` — id вещи → ранг источника (0 своё, 1 сохранённое, 2 каталог): мешок ротации
      сначала отдаёт своё, каталог закрывает места, на которые своего нет.
    """
    if count <= 0:
        return []
    # Волна 3 SWAP 2.0 (`14-wave3-spec.md` 4.1): с лупой профиля собираем пул пошире и сортируем —
    # при слейте из одного образа сортировать среди одного кандидата нечего.
    want = count if not style and not formality else max(count, STYLE_POOL)
    pool_items = [wi for wi in items if wi.id not in exclude_ids] if exclude_ids else items
    by_slot = eligible_by_slot(pool_items, c)
    for slot in exclude_slots:
        by_slot.pop(slot, None)
    anchored: dict[LookSlot, WardrobeItem] = {}
    anchor_off_weather = False
    for anchor in anchors:
        anchor_slot = slot_for_group(anchor.group_key or "")
        # «Без пальто» и «Чем заменить …» сильнее якоря (сверка 25.10): со «Сегодня» якоря — все
        # вещи образа, и пальто-якорь возвращалось в слот, который только что убрали.
        if anchor.id in exclude_ids or anchor_slot in exclude_slots:
            continue
        anchored[anchor_slot] = anchor
        by_slot[anchor_slot] = [anchor]
        anchor_off_weather = anchor_off_weather or not _passes_weather(anchor, c)
    # noqa: S311 — это не криптография, а воспроизводимая тасовка: тот же seed обязан давать тот
    # же порядок, иначе карточка «Сегодня» менялась бы при каждом обновлении экрана.
    rnd = random.Random(seed)  # noqa: S311

    outer_pool = by_slot.get(LookSlot.OUTERWEAR, [])
    # Порог смотрит на ЛУЧШУЮ имеющуюся верхнюю вещь, а не на группу (D-118): вопрос «навязывать
    # ли сегодня верх» решается тем, есть ли что навязать. У вещей без тепла балл равен групповому,
    # поэтому для старых шкафов поведение то же, что было. Якорь-верх входит всегда.
    add_outer = bool(outer_pool) and (
        LookSlot.OUTERWEAR in anchored
        or c is None
        or max(item_score(wi, c) for wi in outer_pool) >= OUTERWEAR_INCLUDE
    )
    shoes_pool = by_slot.get(LookSlot.FOOTWEAR, [])
    extra_pool = by_slot.get(LookSlot.ACCESSORY, [])

    bags = {slot: _bag(pool, recently_shown, rnd) for slot, pool in by_slot.items()}
    if source_rank:
        # Своё раньше сохранённого, сохранённое раньше каталога; внутри ранга — порядок ротации.
        for slot, bag in bags.items():
            bags[slot] = sorted(bag, key=lambda wi: source_rank.get(wi.id, 0))
    cursor: dict[LookSlot, int] = dict.fromkeys(bags, 0)
    skeletons = tuple(
        sk
        for sk in SKELETONS
        if not exclude_slots.intersection(sk)
        and all(slot in sk for slot in anchored if slot in _SKELETON_SLOTS)
    )
    if not skeletons:
        return []

    def take(slot: LookSlot) -> WardrobeItem | None:
        """Следующая вещь из мешка слота. Мешок закольцован: когда вещи кончились, идём по кругу —
        иначе при шкафе из одного верха и трёх низов вышел бы ровно один образ вместо трёх."""
        pool = bags.get(slot) or []
        if not pool:
            return None
        wi = pool[cursor[slot] % len(pool)]
        cursor[slot] += 1
        return wi

    outfits: list[Outfit] = []
    seen: set[frozenset[int]] = set()
    # Ограничение прохода: комбинаций может не хватить, и крутиться до посинения незачем. Три
    # попытки на образ с запасом покрывают дубли при маленьком шкафе.
    for attempt in range(want * 3):
        if len(outfits) >= want:
            break
        skeleton = skeletons[attempt % len(skeletons)]
        members: list[tuple[LookSlot, WardrobeItem]] = []
        for slot in skeleton:
            wi = take(slot)
            if wi is None:
                members = []
                break
            members.append((slot, wi))
        if not members:
            continue

        if add_outer:
            outer = take(LookSlot.OUTERWEAR)
            if outer is not None:
                members.append((LookSlot.OUTERWEAR, outer))
        if shoes_pool:
            shoes = take(LookSlot.FOOTWEAR)
            if shoes is not None:
                members.append((LookSlot.FOOTWEAR, shoes))
        for _ in range(MAX_AUTO_ACCESSORIES):
            if not extra_pool:
                break
            extra = take(LookSlot.ACCESSORY)
            if extra is not None and all(wi.id != extra.id for _, wi in members):
                members.append((LookSlot.ACCESSORY, extra))
        bag_anchor = anchored.get(LookSlot.BAG)
        if bag_anchor is not None:
            members.append((LookSlot.BAG, bag_anchor))

        ids = frozenset(wi.id for _, wi in members)
        if ids in seen:
            continue
        seen.add(ids)
        outfits.append(
            Outfit(
                members=tuple(sorted(members, key=lambda m: _LAYER_ORDER.index(m[0]))),
                # `members` здесь непуст — пустой состав отсеян `continue` выше.
                weather_score=sum(item_score(wi, c) for _, wi in members) / len(members),
                off_weather=anchor_off_weather,
            )
        )
    # Лучший по погоде — первым, по СРЕДНЕМУ баллу (см. поле `weather_score`): с суммой первым
    # всегда оказывался образ из большего числа вещей. Сортировка устойчивая: при равных баллах
    # сохраняется порядок ротации, а не всплывает случайный образ. Равенство после D-118 стало
    # реже (тепло разводит вещи одной группы), но никуда не делось — у вещей без распознанного
    # тепла балл групповой.
    #
    # Волна 0 SWAP 2.0 (§2.4): вторичный ключ — сколько шагов цепочки уже нарисовано в кэше
    # (`cached_prefixes` — префиксы id-шками от тела наружу). Среди РАВНЫХ по погоде впереди тот,
    # что дешевле дорисовать. Погода и ротация главнее: кэш не фильтрует и не навязывает.
    #
    # Волна 3: между ними — совпадение со стиль-профилем (грубо, три уровня, чтобы не спорить с
    # кэшем). Погода главнее: профиль переставляет только равные по погоде. Без лупы ключ у всех 0,
    # и порядок побайтно прежний. «Не хочу» у её вещи — вниз, но не вон: на бедном шкафе иначе
    # пусто.
    #
    # Волна 4: «наряднее / проще» (Нить) — сразу после погоды; без запроса ключ у всех 0.
    outfits.sort(
        key=lambda o: (
            -o.weather_score,
            -formality_score(o, formality),
            -style_bucket(o, style),
            -_cache_depth(o, cached_prefixes),
        )
    )
    del outfits[count:]

    # Ослабленный проход. Жёсткий отсев на бедном шкафе выдаёт пустоту, а пустота не помогает
    # (owner 2026-08-25: «не обязательно 1 в 1 по погоде, если у человека нет вещей»). Добираем
    # тем, что есть, и помечаем — карточка скажет «будет прохладно» вместо того, чтобы молчать.
    # Молчание здесь и есть §5 п.1: антипаттерн — не показ несезонной вещи, а МОЛЧАЛИВАЯ
    # рекомендация. С подписью мы кладём рядом два факта и ничего не обещаем.
    # ТОЛЬКО когда по погоде не собралось НИЧЕГО. Добирать до полного слейта, когда один-два
    # верных образа уже есть, — значит подмешивать неверные к верным: лучше один правильный ответ,
    # чем один правильный и два с оговорками. Владелец просил запасной вариант для случая «нет
    # вещей», а не «вещей меньше, чем карточек».
    if not outfits and c is not None:
        taken = {o.item_ids for o in outfits}
        # Имя не `extra`: оно занято выше под вещь-аксессуар, и переиспользование сделало бы
        # тип переменной союзом двух несвязанных сущностей.
        for fallback in generate(
            items,
            None,
            count=count,
            recently_shown=recently_shown,
            seed=seed,
            cached_prefixes=cached_prefixes,
            style=style,
            anchors=anchors,
            exclude_ids=exclude_ids,
            exclude_slots=exclude_slots,
            formality=formality,
            source_rank=source_rank,
        ):
            if len(outfits) >= count:
                break
            if fallback.item_ids in taken:
                continue
            taken.add(fallback.item_ids)
            outfits.append(
                Outfit(
                    members=fallback.members,
                    weather_score=fallback.weather_score,
                    off_weather=True,
                )
            )
    return outfits


#: Слоты скелета: якорь в одном из них оставляет только скелеты, где этот слот есть.
_SKELETON_SLOTS: frozenset[LookSlot] = frozenset({LookSlot.TOP, LookSlot.BOTTOM, LookSlot.DRESS})

#: Волна 4: нарядность вещи по стилевым тегам и группе — для «наряднее / проще» у Нити.
_FORMAL_TAGS: dict[str, float] = {
    "CLASSIC": 1.0,
    "ROMANTIC": 1.0,
    "MINIMAL": 0.5,
    "BOLD": 0.5,
    "CASUAL": -0.5,
    "SPORTY": -1.0,
}
_FORMAL_GROUPS: dict[str, float] = {"DRESSES": 0.5}


def item_formality(wi: WardrobeItem) -> float:
    """Нарядность вещи: теги стиля (`visual_attrs.style_tags`) плюс поправка группы. Вещь без
    тегов — 0, то есть нейтральна, а не «простая»."""
    tags = (wi.visual_attrs or {}).get("style_tags") or []
    tag_part = max((_FORMAL_TAGS.get(str(t), 0.0) for t in tags), default=0.0) if tags else 0.0
    return tag_part + _FORMAL_GROUPS.get(wi.group_key or "", 0.0)


def formality_score(outfit: Outfit, formality: str | None) -> float:
    """Ключ «наряднее / проще»: средняя нарядность вещей образа со знаком запроса. Без запроса —
    0 у всех, и порядок побайтно прежний."""
    if formality not in ("dressier", "simpler"):
        return 0.0
    avg = sum(item_formality(wi) for _, wi in outfit.members) / len(outfit.members)
    return avg if formality == "dressier" else -avg


#: Волна 3: сколько кандидатов собирать, когда есть лупа профиля (сортировать есть из чего).
STYLE_POOL = 8
#: Пороги вёдер совпадения: весь образ в её духе / наполовину / мимо.
STYLE_STRONG = 0.75
STYLE_WEAK = 0.4
#: Цвета палитры профиля: первые — её главные.
_STYLE_TOP_FAMILIES = 3
_STYLE_AXES: dict[str, str] = {
    "silhouette": "silhouette",
    "fit": "fit",
    "length": "length",
    "material_look": "material",
    "print": "print",
}


def item_style_score(wi: WardrobeItem, lens: Mapping[str, Any]) -> float:
    """Совпадение вещи с лупой профиля, 0..1: цвет по палитре и признаки по весам осей. Вещь без
    признаков — 0 (нейтрально, не минус)."""
    attrs = wi.visual_attrs or {}
    parts: list[float] = []
    families: list[str] = list(lens.get("families") or [])
    color = attrs.get("color_primary")
    if color and families:
        top = families[:_STYLE_TOP_FAMILIES]
        parts.append(1.0 if color in top else 0.6 if color in families else 0.0)
    axes: Mapping[str, Mapping[str, float]] = lens.get("axes") or {}
    for attr, axis in _STYLE_AXES.items():
        value = attrs.get(attr)
        if value and axes.get(axis):
            parts.append(float(axes[axis].get(value, 0.0)))
    tags = attrs.get("style_tags") or []
    if tags and axes.get("styles"):
        parts.append(max(float(axes["styles"].get(t, 0.0)) for t in tags))
    return sum(parts) / len(parts) if parts else 0.0


def style_bucket(outfit: Outfit, lens: Mapping[str, Any] | None) -> int:
    """Грубое совпадение образа с профилем: −1 — в образе её «не хочу», 0 / 1 / 2 — среднее
    совпадение вещей. Без лупы — 0 у всех."""
    if not lens:
        return 0
    known = style_dicts.DICTS.avoid
    chips = [known[k] for k in lens.get("avoid") or () if k in known]
    scores: list[float] = []
    for _, wi in outfit.members:
        if any(
            style_dicts.avoid_hit(
                chip,
                attrs=wi.visual_attrs,
                title=wi.title,
                group=wi.group_key,
                category=wi.category_key,
            )
            for chip in chips
        ):
            return -1
        scores.append(item_style_score(wi, lens))
    avg = sum(scores) / len(scores) if scores else 0.0
    return 2 if avg >= STYLE_STRONG else 1 if avg >= STYLE_WEAK else 0


#: Слоты, которые идут в цепочку примерки (обувь — вне её с волны 0 SWAP 2.0).
_CHAIN_SLOTS: frozenset[LookSlot] = frozenset(
    {LookSlot.BOTTOM, LookSlot.TOP, LookSlot.DRESS, LookSlot.OUTERWEAR}
)


def _cache_depth(outfit: Outfit, cached: frozenset[tuple[int, ...]]) -> int:
    """Длина самого длинного закэшированного префикса цепочки образа (0 — ничего)."""
    if not cached:
        return 0
    chain = tuple(wi.id for slot, wi in outfit.members if slot in _CHAIN_SLOTS)
    for k in range(len(chain), 0, -1):
        if chain[:k] in cached:
            return k
    return 0


#: Порядок слоёв «от тела наружу» — зеркало `look_tryon._CHAIN_ORDER`, расширенное неносимыми
#: слотами. Расхождение означало бы, что карточка образа и цепочка примерки рисуют разное.
_LAYER_ORDER: tuple[LookSlot, ...] = (
    LookSlot.BOTTOM,
    LookSlot.TOP,
    LookSlot.DRESS,
    LookSlot.OUTERWEAR,
    LookSlot.FOOTWEAR,
    LookSlot.BAG,
    LookSlot.ACCESSORY,
)

__all__ = [
    "GROUP_TO_SLOT",
    "MAX_AUTO_ACCESSORIES",
    "OUTERWEAR_INCLUDE",
    "SKELETONS",
    "WEATHER_GATE",
    "Outfit",
    "comfort_band",
    "eligible_by_slot",
    "generate",
    "item_score",
    "missing_for_skeleton",
    "weather_note",
]
