"""Слейт «Образ дня»: сгенерировать один раз за день идержать его стабильным (§3.3).

Разделение обязанностей: правила комбинирования живут в `outfit_service` (чистый модуль, тесты
гоняют их напрямую), а здесь — только доступ к данным и решение «читаем готовое или генерируем».

**Почему слейт персистится, а не считается на каждый запрос.** Владелец выбрал писать образы дня в
таблицу `looks` (2026-08-25). Помимо того, что предложение можно сразу примерить, это даёт две
вещи даром:

- **Стабильность в течение дня.** Человек открыл утром, увидел комплект, вернулся в обед — комплект
  тот же. Пересчёт на каждый запрос выдавал бы новую тасовку и читался бы как поломка.
- **История показов.** Строки прошлых дней сами и есть ответ на «что уже выпадало» — отдельную
  таблицу заводить не пришлось. Без неё ротация была бы нечестной: при двух-трёх вещах в слоте
  чистый хеш от даты выдаёт одну и ту же пару неделями.

**Что происходит, когда вещь из образа уехала.** У нас, в отличие от чисто гардеробных приложений,
вещь можно ОТДАТЬ — это ядро продукта, а не редкий случай. Специального правила не понадобилось:
`LookItem.wardrobe_item_id` каскадный, поэтому исчезнувшая вещь уносит свою строку, слот пустеет, а
образ остаётся валидным. Дырки в карточке рисует клиент.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.look import Look
from app.models.look_item import LookItem
from app.services import outfit_service, wardrobe_service
from app.services.weather_score import Conditions

# Свой класс advisory-лока, чтобы не пересекаться с кассой (0x55D). 0x33 ≈ «§3.3».
_LOCK_CLASS = 0x33

#: Сколько дней назад смотрим, решая «это уже показывали». ДВЕ НЕДЕЛИ (owner 2026-08-26; до этого
#: была одна). Срок держит сразу три вещи, и развести их нельзя:
#:
#:  1. ротацию вещей — что двигать вперёд в мешке подбора;
#:  2. запрет на повтор СОСТАВА (`_shown_combos`) — сколько образ считается «уже виденным»;
#:  3. срок жизни строк образов дня (`_prune`), а вместе с ними и отрисованных кадров.
#:
#: Третье и есть причина, по которой они связаны: чистить историю раньше, чем кончится запрет на
#: повтор, значит проверять повторы не по чему. Цена удвоения — кадры образов дня лежат в хранилище
#: вдвое дольше: примерно 14 картинок на активного человека вместо 7.
LOOKBACK_DAYS = 14

#: Сколько образов в слейте. ОДИН (owner 2026-08-26): «образ дня — он должен быть 1, а не 3».
#:
#: Возражение по делу: три карточки — это не образ дня, а витрина, и человек оказывается перед
#: выбором там, где ему обещали ответ. Шесть у Whering, но у них и шкафы другие; на нашей медиане
#: в две вещи даже три карточки читались как «нам нечего показать, вот одно и то же».
#:
#: Побочно это делит расход на отрисовку втрое: каждый образ слейта рендерится на модели, а это
#: платный внешний вызов.
SLATE_SIZE = 1

#: Сколько РАЗНЫХ образов должно собираться из шкафа, чтобы образ дня вообще включился.
#: Обоснование — в `slate()`, у самой проверки.
MIN_VARIETY = 2

#: Сколько лишних вариантов просить у подбора, чтобы было из чего выбрать свежий состав.
_COMBO_SPARE = 8


async def _existing(session: AsyncSession, user_id: int, on_date: date) -> list[Look]:
    rows = await session.scalars(
        select(Look)
        .where(Look.user_id == user_id, Look.daily_on == on_date)
        .order_by(Look.id.asc())
    )
    return list(rows)


async def _recently_shown(session: AsyncSession, user_id: int, on_date: date) -> frozenset[int]:
    since = on_date - timedelta(days=LOOKBACK_DAYS)
    rows = await session.scalars(
        select(LookItem.wardrobe_item_id)
        .join(Look, Look.id == LookItem.look_id)
        .where(
            Look.user_id == user_id,
            Look.daily_on.is_not(None),
            Look.daily_on >= since,
            Look.daily_on < on_date,
        )
    )
    return frozenset(rows)


async def _shown_combos(session: AsyncSession, user_id: int, on_date: date) -> set[frozenset[int]]:
    """СОСТАВЫ образов дня, уже показанных в окне ротации.

    Ротация по вещам (`_recently_shown`) только двигает давно не показанное вперёд — она НЕ мешает
    собрать ту же самую пару второй раз, если больше собирать не из чего. Владелец потребовал
    жёстче (2026-08-26): «образы не должны повторяться; если два дня показали, а на третий уже
    нечего — не показываем и не генерим». Значит нужен запрет на ПОВТОР СОСТАВА, а не приоритет.

    Окно то же, что у ротации: через две недели состав снова считается свежим. Это и есть то, что
    делает правило конечным, а не выключающим фичу навсегда у маленького шкафа.
    """
    since = on_date - timedelta(days=LOOKBACK_DAYS)
    rows = await session.execute(
        select(Look.id, LookItem.wardrobe_item_id)
        .join(LookItem, LookItem.look_id == Look.id)
        .where(
            Look.user_id == user_id,
            Look.daily_on.is_not(None),
            Look.daily_on >= since,
            Look.daily_on < on_date,
        )
    )
    by_look: dict[int, set[int]] = {}
    for look_id, item_id in rows.all():
        by_look.setdefault(look_id, set()).add(item_id)
    return {frozenset(ids) for ids in by_look.values()}


async def _prune(session: AsyncSession, user_id: int, on_date: date) -> list[str]:
    """Удалить старые слейты и вернуть ключи их отрисованных кадров.

    Строки — иначе таблица образов растёт на образ в день на человека вечно. Граница та же, что у
    окна ротации: то, что старше, уже ни на что не влияет.

    ⚠️ Ключи возвращаются, а не удаляются здесь: файлы живут в хранилище, а не в БД, и удалять их
    надо ПОСЛЕ коммита — иначе откат транзакции оставит строку без картинки. Тот же порядок, что у
    ручного удаления образа (`api.delete_look`). Без этого отрисованные кадры оседали бы в
    хранилище навсегда: по кадру в день на человека, и никто бы не заметил.
    """
    cutoff = on_date - timedelta(days=LOOKBACK_DAYS)
    stale = select(Look.id, Look.tryon_result_key).where(
        Look.user_id == user_id, Look.daily_on.is_not(None), Look.daily_on < cutoff
    )
    rows = list(await session.execute(stale))
    if not rows:
        return []
    await session.execute(delete(Look).where(Look.id.in_([r[0] for r in rows])))
    return [r[1] for r in rows if r[1]]


async def slate(
    session: AsyncSession,
    *,
    user_id: int,
    on_date: date,
    c: Conditions | None,
    size: int = SLATE_SIZE,
    orphaned_keys: list[str] | None = None,
) -> tuple[list[Look], bool]:
    """Образы дня на дату и признак «только что создали». Второй вызов в тот же день вернёт ТЕ ЖЕ
    строки, а не новую тасовку.

    Признак нужен ровно для одного: отрисовка на модели стоит денег, и ставить её надо на СОЗДАНИЕ
    слейта, а не на каждое открытие экрана. Иначе человек, открывший гардероб пять раз за утро,
    оплатил бы пять рендеров вместо одного.

    `orphaned_keys` — сюда складываются ключи отрисованных кадров удалённых старых слейтов.
    Вызывающий удаляет их ПОСЛЕ коммита: файлы живут вне транзакции, и откат оставил бы строку
    без картинки.

    Пустой список — штатный ответ: либо шкаф не набирает скелет (`missing_for_skeleton` скажет,
    чего не хватает), либо всё, что есть, отсеяла погода.
    """
    # Лок на юзера: без него два запроса на первом открытии дня (холодный старт приложения легко
    # шлёт два) сгенерировали бы ДВА разных слейта, и человек увидел бы шесть образов вместо трёх.
    await session.execute(select(func.pg_advisory_xact_lock(_LOCK_CLASS, user_id)))

    ready = await _existing(session, user_id, on_date)
    if ready:
        # D-121: СКРЫТЫЕ ЗДЕСЬ НЕ ФИЛЬТРУЮТСЯ, и это важнее, чем кажется. `_existing` отвечает на
        # вопрос «слейт на сегодня уже собран», и спрятанная строка обязана продолжать отвечать
        # «да». Убери её отсюда — и следующее открытие гардероба молча соберёт и оплатит НОВЫЙ
        # образ взамен, то есть скрытие превратится в кнопку «нарисуй другой» без счётчика и без
        # решения по экономике. Отсев для показа стоит в роуте `daily_slate`.
        return ready, False

    items = await wardrobe_service.list_items(session, user_id=user_id)
    seed = _seed(user_id, on_date)

    # ПОРОГ ВХОДА (owner 2026-08-26): образ дня показывается только тем, у кого из шкафа набирается
    # хотя бы MIN_VARIETY разных образов.
    #
    # Смысл порога не в наполненности как таковой, а в том, что обещает слово «дня». Шкаф, из
    # которого собирается ровно один комплект, будет отдавать его каждый день — и это не подсказка,
    # а зеркало: человеку показывают единственное, что у него есть, и называют это выбором на
    # сегодня. Лучше честно сказать «добавь вещей», чем изображать подбор.
    #
    # Считается БЕЗ ротации и БЕЗ погоды: это свойство шкафа, а не сегодняшнего дня. С погодой
    # порог мигал бы — в дождь шкаф «переставал годиться», хотя вещей в нём не убавилось.
    if len(outfit_service.generate(items, None, count=MIN_VARIETY, seed=seed)) < MIN_VARIETY:
        return [], False

    shown = await _recently_shown(session, user_id, on_date)
    combos = await _shown_combos(session, user_id, on_date)
    # Просим С ЗАПАСОМ и отбрасываем уже показанные составы: первый же свежий и есть образ на
    # сегодня. Запас нужен потому, что `generate` не знает про историю СОСТАВОВ — она знает только
    # про вещи, и без запаса весь ответ мог бы оказаться повторами.
    candidates = outfit_service.generate(
        items, c, count=size + _COMBO_SPARE, recently_shown=shown, seed=seed
    )
    outfits = [o for o in candidates if frozenset(wi.id for _, wi in o.members) not in combos][
        :size
    ]
    if not outfits:
        # Свежих составов не осталось. Это ШТАТНЫЙ ответ, а не сбой: показывать вчерашнее ещё раз
        # значит выдавать повтор за подсказку, и платить за его отрисовку — тем более.
        return [], False

    orphaned = await _prune(session, user_id, on_date)
    if orphaned_keys is not None:
        orphaned_keys.extend(orphaned)
    created: list[Look] = []
    for outfit in outfits:
        look = Look(user_id=user_id, daily_on=on_date, title=None)
        session.add(look)
        await session.flush()
        for slot, wi in outfit.members:
            session.add(LookItem(look_id=look.id, wardrobe_item_id=wi.id, slot=slot))
        created.append(look)
    await session.flush()
    return created, True


def _seed(user_id: int, on_date: date) -> int:
    """Зерно тасовки. От юзера И от даты: одинаковое зерно у всех означало бы, что весь город
    сегодня одет одинаково, а зерно без даты — что слейт никогда не меняется."""
    return user_id * 1_000_003 + on_date.toordinal()


async def missing(session: AsyncSession, *, user_id: int) -> list[str]:
    """Каких групп не хватает, чтобы подбор заработал. Пусто — работает."""
    items = await wardrobe_service.list_items(session, user_id=user_id)
    return outfit_service.missing_for_skeleton(items)


async def drop_today_renders(
    session: AsyncSession, *, user_id: int, on_date: date
) -> list[tuple[int, str]]:
    """Сбросить отрисовку у сегодняшних образов дня. Возвращает пары (id образа, ключ кадра).

    Зачем: человек сменил фигуру. Кадр, нарисованный ДО выбора (на средней, `resolve_or_default`),
    показывает не ту фигуру, которую он только что выбрал, и до конца суток так и остался бы — вся
    отрисовка ставится только тем образам, у которых кадра ещё нет. Получалось «выбрал XL, вижу M»
    ровно на том экране, который и вёл к выбору.

    Ключи возвращаются, а не удаляются здесь: файлы живут вне транзакции, и удалять их надо ПОСЛЕ
    коммита (тот же порядок, что у `_prune` и ручного удаления образа).
    """
    rows = await session.execute(
        select(Look.id, Look.tryon_result_key).where(
            Look.user_id == user_id, Look.daily_on == on_date
        )
    )
    found = [(lid, key) for lid, key in rows.all()]
    if not found:
        return []
    await session.execute(
        update(Look)
        .where(Look.id.in_([lid for lid, _ in found]))
        .values(tryon_result_key=None, tryon_failed_slot=None)
    )
    return [(lid, key) for lid, key in found if key]
