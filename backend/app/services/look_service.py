"""Wardrobe looks (D-66): saved outfits — slot CRUD over a user's WardrobeItems.

A Look groups WardrobeItems into slots (TOP/BOTTOM/DRESS/OUTERWEAR/FOOTWEAR/BAG/ACCESSORY). One item
per single slot (partial unique in the DB mirrors this); ACCESSORY is the open slot (multiple,
capped by max_accessories). D-98: слоистость РАЗРЕШЕНА — платье сосуществует с верхом, низом и
верхней одеждой (прежнее взаимоисключение DRESS ⟂ TOP/BOTTOM снято owner'ом 2026-08-16).
A garment appears at most once per look — re-slotting moves it, never duplicates.

This is the COMPOSE layer only. Trying a look on via fashn (variant A, chained calls) is a separate
later slice, gated on the econ-review + fashn price check (wardrobe.md §4.1) — nothing here calls
out to fashn.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError
from app.models.enums import LookSlot
from app.models.look import Look
from app.models.look_item import LookItem
from app.models.wardrobe_item import WardrobeItem
from app.services import wardrobe_service


async def _owned_look(
    session: AsyncSession, user_id: int, look_id: int, *, lock: bool = False
) -> Look:
    # lock=True holds the look row FOR UPDATE — every slot mutation takes it first, so concurrent
    # edits to the same look serialize and can't race the single-slot / accessory-cap checks below.
    look = await session.get(Look, look_id, with_for_update=lock)
    if look is None or look.user_id != user_id:
        raise AppError("not_found", "Образ не найден.", 404)
    return look


async def _editable_look(
    session: AsyncSession, user_id: int, look_id: int, *, lock: bool = False
) -> Look:
    """Образ, который человек вправе переделывать. Образ дня — не он (D-121).

    Зеркало `set_hidden`: там скрыть можно ТОЛЬКО образ дня, здесь править можно ТОЛЬКО свой. До
    этого гейта не было ни у одной мутирующей ручки, и дыр получилось две.

    ПЕРВАЯ — удаление. Строка образа дня и есть память ротации: `_recently_shown` и
    `_shown_combos` читают её две недели, чтобы не предлагать то же самое. Стереть строку значит
    вернуть отвергнутый состав как новый. И дороже: следующий `GET /wardrobe/daily` не найдёт
    сегодняшний слейт, соберёт новый и закажет новую ПЛАТНУЮ цепочку отрисовки. Корзина
    конструктора образ дня уже различает (B-72) — но она не единственный вход: конструктор сам
    удаляет «опустевший безымянный» образ при выходе, а состав можно опустошить вручную.

    ВТОРАЯ — правка состава. Кадр примерки уже оплачен и нарисован по СТАРОМУ составу; сменив
    вещи, человек получает карточку, где картинка и содержимое — про разные образы. Плюс та же
    порча памяти ротации: `_shown_combos` считает состав по текущим строкам, а не по показанному.

    Что делать вместо правки — есть: скрыть (`set_hidden`) или положить к себе копией
    (`copy_look`), и копию правь сколько угодно. Поэтому здесь именно отказ, а не тихий no-op:
    молчание выглядело бы как «сохранилось», и человек потерял бы работу, не узнав об этом.

    Раскладка и манекен (`set_layout`, `set_mannequin`) НАМЕРЕННО остались открытыми: они не
    трогают ни состав, ни оплаченный кадр — это то, как человек разложил вещи на сцене. Запрет
    там сломал бы тумблер силуэта на образе дня и не купил бы ничего.
    """
    look = await _owned_look(session, user_id, look_id, lock=lock)
    if look.daily_on is not None:
        raise AppError(
            "look_is_daily",
            "Это подбор на сегодня. Его можно скрыть или сохранить к себе, но не переделать.",
            400,
        )
    return look


async def create_look(session: AsyncSession, *, user_id: int, title: str | None) -> Look:
    """Сохранённый образ. Потолка нет (решение владельца 14.10, волна 2): ежедневные «Нравится»
    копятся без лимита, хранение и цена — вместе с подпиской."""
    look = Look(user_id=user_id, title=title.strip() if title else None)
    session.add(look)
    await session.flush()
    return look


#: Полка без `limit` (волна 2): потолок образов снят, и без предела список рос бы бесконечно,
#: а каждый кадр на чтении подписывается (presign). Старые клиенты больше двадцати и не показывали.
LOOKS_PAGE_MAX = 100


def shelf_where(user_id: int) -> list[ColumnElement[bool]]:
    """Что лежит на полке «Образы» — одно правило для списка и для счётчика «Все N ›» (гейт tester
    21.10, L-A: счётчик считал неудачные примерки, которых на полке нет)."""
    return [
        Look.user_id == user_id,
        Look.daily_on.is_(None),
        # Волна 1 (§4): скрытый образ входа («Не очень») в лукбуке не показываем.
        Look.hidden_at.is_(None),
        # Волна 3: фоновая примерка на полке — только готовая. Идущая и неудавшаяся (каждое
        # «Повторить» — новый образ) копились пустыми карточками (гейт tester 21.10, M-7).
        or_(Look.kind != "tryon", Look.render_state.in_(("ready", "partial"))),
    ]


async def list_looks(
    session: AsyncSession, *, user_id: int, limit: int | None = None, before_id: int | None = None
) -> list[Look]:
    """Лукбук — только сохранённые. Образы дня в него не попадают: человек их не собирал, и
    видеть в своей коллекции тридцать вчерашних подсказок он не должен. Новые сверху; страница —
    `limit` образов с id меньше `before_id` (волна 2, «Все образы»)."""
    q = (
        select(Look)
        .where(*shelf_where(user_id))
        .order_by(Look.id.desc())
        .limit(min(limit or LOOKS_PAGE_MAX, LOOKS_PAGE_MAX))
    )
    if before_id is not None:
        q = q.where(Look.id < before_id)
    return list(await session.scalars(q))


async def source_kinds(session: AsyncSession, looks: list[Look]) -> dict[int, str]:
    """Вид исходного образа у копий «Нравится» (`src_look_id`): день, неделя, вход. Исходный
    образ уже вычищен — ключа нет, копия просто «Понравился»."""
    src_ids = {lk.src_look_id for lk in looks if lk.src_look_id is not None}
    if not src_ids:
        return {}
    rows = await session.execute(select(Look.id, Look.kind).where(Look.id.in_(src_ids)))
    return {int(i): str(k) for i, k in rows.all()}


async def get_look(session: AsyncSession, *, user_id: int, look_id: int) -> Look:
    return await _owned_look(session, user_id, look_id)


async def members_for(
    session: AsyncSession, look_ids: list[int]
) -> dict[int, list[tuple[LookItem, WardrobeItem]]]:
    """(LookItem, WardrobeItem) pairs per look, in insertion order. No ORM relationships (house
    style — explicit joins) → one query covers a whole list of looks for the feed."""
    out: dict[int, list[tuple[LookItem, WardrobeItem]]] = {lid: [] for lid in look_ids}
    if not look_ids:
        return out
    rows = await session.execute(
        select(LookItem, WardrobeItem)
        .join(WardrobeItem, WardrobeItem.id == LookItem.wardrobe_item_id)
        .where(LookItem.look_id.in_(look_ids))
        .order_by(LookItem.id.asc())
    )
    for li, wi in rows.all():
        out[li.look_id].append((li, wi))
    return out


async def rename_look(
    session: AsyncSession, *, user_id: int, look_id: int, title: str | None
) -> Look:
    look = await _editable_look(session, user_id, look_id)
    look.title = title.strip() if title else None
    return look


async def delete_look(session: AsyncSession, *, user_id: int, look_id: int) -> list[str]:
    """Удаляет лук; возвращает S3-ключ примерочного композита (лицо/тело юзера на кадре) —
    роут обязан best-effort удалить его из storage ПОСЛЕ commit (security-review MEDIUM:
    likeness не живёт дольше своей ссылки, D-15-дисциплина как у delete_item).

    Образ дня сюда не пускается вовсе (`_editable_look`, D-121): его строка — память ротации, и
    удалить её значит и предложить отвергнутое заново, и оплатить сборку нового слейта."""
    look = await _editable_look(session, user_id, look_id)
    # 2.0: у образа входа есть ещё видео на ней (`tryon-video/`) — тот же класс ПД, что и кадр.
    keys = [k for k in (look.tryon_result_key, look.video_key) if k]
    if look.src_look_id is not None:
        # Копия образа дня (`copy_look` идемпотентен — копия на исходный одна, она же копия
        # «Нравится»). Убрали её — снимается и «Нравится» у исходного, иначе на «Сегодня» сердце
        # осталось бы залитым, а повторный лайк не создал бы копию (tester 20.10).
        src = await session.scalar(
            select(Look).where(Look.id == look.src_look_id, Look.user_id == user_id)
        )
        if src is not None and src.reaction == "like":
            src.reaction = None
            src.reaction_reasons = None
            src.reacted_at = None
    await session.delete(look)  # LookItem FKs CASCADE → slots free with it
    return keys


async def set_hidden(session: AsyncSession, *, user_id: int, look_id: int, hidden: bool) -> Look:
    """D-121: убрать предложение из ленты (или вернуть его обратно кнопкой «Отменить»).

    ТОЛЬКО ДЛЯ ОБРАЗОВ ДНЯ. Свой образ человек собрал сам, и для него есть удаление — второй,
    более мягкий способ убрать то же самое с глаз плодил бы два похожих действия рядом и вопрос
    «а куда оно делось», на который у нас не было бы честного ответа.

    Строка при этом ЖИВЁТ. Она же и есть память ротации: `_recently_shown` и `_shown_combos`
    читают образы дня за 14 дней, и удалить отвергнутый состав значит разрешить предложить его
    заново через несколько дней — ровно то, от чего человек и отказался.
    """
    look = await _owned_look(session, user_id, look_id)
    if look.daily_on is None:
        raise AppError(
            "not_daily",
            "Этот образ ты собрала сама — его можно удалить, но не скрыть.",
            400,
        )
    look.hidden_at = datetime.now(UTC) if hidden else None
    return look


async def set_item(
    session: AsyncSession,
    *,
    user_id: int,
    look_id: int,
    wardrobe_item_id: int,
    slot: LookSlot,
    max_accessories: int,
) -> Look:
    """Place a garment into a slot. Idempotent per (look, garment): if the garment is already in the
    look it MOVES to the new slot; a single slot's current occupant is evicted; ACCESSORY appends up
    to the cap. Одна вещь на одиночный слот — единственное структурное правило образа (D-98)."""
    look = await _editable_look(session, user_id, look_id, lock=True)
    wi = await session.get(WardrobeItem, wardrobe_item_id)
    if wi is None or wi.user_id != user_id:
        raise AppError("not_found", "Вещь не найдена.", 404)

    # Слот обязан соответствовать группе — но ТОЛЬКО когда группа что-то говорит. До 2026-08-25
    # проверки не было вовсе: слот брался из тела запроса как есть, и прямым PUT кроссовок ложился
    # в слот `DRESS`, откуда уезжал в цепочку примерки с категорией «one-pieces» — то есть в
    # ПЛАТНЫЙ вызов с заведомо неверным параметром.
    #
    # Проверяются только пять надеваемых групп (`GROUP_TO_SLOT`). Вещь без группы или из группы
    # вне карты не ограничивается ничем, и это не недосмотр: `group_key` бывает NULL у старых
    # строк и у промаха детекта, а запрет по признаку, которого нет, отверг бы законную укладку.
    # Ограничение ровно настолько сильное, насколько надёжны данные — и покрывает именно тот
    # случай, где ошибка стоит денег.
    expected = wardrobe_service.GROUP_TO_SLOT.get(wi.group_key or "")
    if expected is not None and slot != expected:
        raise AppError("look_slot_mismatch", "Эта вещь не кладётся в такой слот.", 422)

    existing = list(await session.scalars(select(LookItem).where(LookItem.look_id == look_id)))
    same = next((li for li in existing if li.wardrobe_item_id == wardrobe_item_id), None)
    if same is not None and same.slot == slot:
        return look  # already there — no-op

    # Rows to evict: the garment's own prior placement (we re-insert it in the new slot) and, for a
    # single slot, whatever currently occupies it.
    to_remove: list[LookItem] = []
    if same is not None:
        to_remove.append(same)
    if slot != LookSlot.ACCESSORY:
        occupant = next((li for li in existing if li.slot == slot and li is not same), None)
        if occupant is not None:
            to_remove.append(occupant)

    # D-98 (owner 2026-08-16): взаимоисключения DRESS ⟂ TOP/BOTTOM больше НЕТ. Оно было
    # инженерным дефолтом, принятым без owner'а (wardrobe.md §4.1 «BA-open»), и запрещало
    # реальные слоистые образы: платье поверх водолазки, платье поверх юбки/джинсов, платье
    # с пальто. Единственное структурное правило — одна вещь на одиночный слот.

    if slot == LookSlot.ACCESSORY:
        remaining = [li for li in existing if li.slot == LookSlot.ACCESSORY and li not in to_remove]
        if len(remaining) >= max_accessories:
            raise AppError(
                "look_accessories_full", f"В образе уже {max_accessories} аксессуаров.", 422
            )

    for li in to_remove:
        await session.delete(li)
    if to_remove:
        await session.flush()  # clear the slot(s) before re-insert → respects the partial unique
    session.add(LookItem(look_id=look_id, wardrobe_item_id=wardrobe_item_id, slot=slot))
    await session.flush()
    return look


async def remove_item(
    session: AsyncSession, *, user_id: int, look_id: int, wardrobe_item_id: int
) -> Look:
    look = await _editable_look(session, user_id, look_id, lock=True)
    li = await session.scalar(
        select(LookItem).where(
            LookItem.look_id == look_id, LookItem.wardrobe_item_id == wardrobe_item_id
        )
    )
    if li is None:
        raise AppError("not_found", "Этой вещи нет в образе.", 404)
    await session.delete(li)
    return look


async def set_layout(
    session: AsyncSession,
    *,
    user_id: int,
    look_id: int,
    layouts: dict[int, tuple[float, float, float, float, int | None]],
) -> Look:
    """D-119: применяет ручную раскладку ко ВСЕМ вещам образа разом.

    Набор целиком, а не по вещи: раскладка — одно состояние сцены, и применять её половинами
    бессмысленно. Вещь, которой нет в `layouts`, свою раскладку теряет — отсюда «Сложить как было»
    получается пустым словарём, без отдельного эндпоинта.

    Вещь из `layouts`, которой нет в образе, молча пропускаем. Это не небрежность: пока человек
    возит вещи по сцене, состав образа может измениться с другого устройства, и падать 404 на
    сохранении раскладки — значит терять всю его работу из-за строки, которая и так уже не нужна.
    """
    look = await _owned_look(session, user_id, look_id, lock=True)
    rows = await session.scalars(select(LookItem).where(LookItem.look_id == look.id))
    for li in rows:
        v = layouts.get(li.wardrobe_item_id)
        li.layout_dx = v[0] if v else None
        li.layout_dy = v[1] if v else None
        li.layout_scale = v[2] if v else None
        li.layout_deg = v[3] if v else None
        li.layout_z = v[4] if v else None
    return look


async def set_mannequin(session: AsyncSession, *, user_id: int, look_id: int, on: bool) -> Look:
    """D-119: показывать ли силуэт формы под вещами этого образа."""
    look = await _owned_look(session, user_id, look_id)
    look.mannequin = on
    return look


async def copy_look(
    session: AsyncSession, *, user_id: int, look_id: int
) -> tuple[Look, str | None]:
    """D-119: положить образ дня к себе. Возвращает новый образ и ключ кадра-ИСТОЧНИКА.

    КОПИЯ, А НЕ КОНВЕРСИЯ, и это не вкусовщина. Обнулить `daily_on` у самой строки было дешевле
    всего, но тогда `slate()` перестаёт видеть сегодняшний слейт (он ищет строго по
    `daily_on == сегодня`), следующее открытие гардероба собирает ВТОРОЙ слейт и заказывает второй
    платный рендер. То есть человек, нажавший «сохранить», штрафует нас деньгами за это. Плюс
    строки образов дня — это ещё и история показов для ротации: конверсия стирала бы её как раз у
    самых маленьких шкафов, где ротация нужнее всего.

    Кадр примерки не переносится ключом, а КОПИРУЕТСЯ вызывающим под новый ключ: и удаление
    образа, и чистка старых слейтов стирают файл по своему ключу, не зная о втором владельце.
    Здесь мы только возвращаем, что копировать.

    Раскладка (D-119) едет вместе с вещами: она часть того, как образ выглядит, и потерять её на
    сохранении значило бы отдать человеку не то, что он видел.
    """
    src = await _owned_look(session, user_id, look_id)
    if src.daily_on is None:
        raise AppError("look_not_daily", "Этот образ уже твой.", 422)

    # Идемпотентность (D-120). Второй тап по «Сохранить в образы» обязан вернуть ТУ ЖЕ копию, а не
    # положить в лукбук второй такой же образ. Клиентская защита эту дыру не закрывает: она живёт в
    # открытом экране и умирает при его переоткрытии, а входов в сохранение теперь два — просмотр
    # кадра и полноэкранный экран образа дня.
    existing = await session.scalar(
        select(Look).where(Look.user_id == user_id, Look.src_look_id == src.id)
    )
    if existing is not None:
        return existing, None  # кадр уже скопирован при первом сохранении

    copy = Look(
        user_id=user_id,
        title=src.title,
        daily_on=None,
        mannequin=src.mannequin,
        # B-77 этап 2: подпись «собран мимо погоды» — часть того, чем этот образ был, как и
        # раскладка: потерять её на сохранении значило бы выдать оговорку за одобрение.
        off_weather=src.off_weather,
        src_look_id=src.id,
        # Кадр копируется под новым ключом (см. `save_daily_look`), а на ком он нарисован —
        # свойство кадра, и оно едет вместе с ним: иначе CRM судила бы о копии по текущей фигуре.
        rendered_on_preset=src.rendered_on_preset,
    )
    session.add(copy)
    await session.flush()

    rows = await session.scalars(select(LookItem).where(LookItem.look_id == src.id))
    for li in rows:
        session.add(
            LookItem(
                look_id=copy.id,
                wardrobe_item_id=li.wardrobe_item_id,
                slot=li.slot,
                layout_dx=li.layout_dx,
                layout_dy=li.layout_dy,
                layout_scale=li.layout_scale,
                layout_deg=li.layout_deg,
                layout_z=li.layout_z,
            )
        )
    await session.flush()
    return copy, src.tryon_result_key


async def saved_sources(
    session: AsyncSession, *, user_id: int, src_look_ids: list[int]
) -> set[int]:
    """Какие из этих образов дня человек уже сохранил к себе (D-120).

    Нужно кнопке: молчащая кнопка «Сохранить в образы» на уже сохранённом образе и есть причина,
    по которой её жмут второй раз."""
    if not src_look_ids:
        return set()
    rows = await session.scalars(
        select(Look.src_look_id).where(Look.user_id == user_id, Look.src_look_id.in_(src_look_ids))
    )
    return {r for r in rows if r is not None}
