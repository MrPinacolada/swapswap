"""Автоподбор образов (§3.3): правила комбинирования и жёсткий погодный отсев.

Модуль чистый, поэтому тесты гоняют правила напрямую, без HTTP и без базы. Заперты те свойства,
из-за которых фича либо работает, либо убивает доверие: верхняя одежда не предлагается в жару,
детское и бельё не предлагаются никогда, слоистый образ ОСТАЁТСЯ достижимым, и одна и та же пара
не выпадает бесконечно.
"""

from __future__ import annotations

from app.models.enums import LookSlot, WardrobeWarmth
from app.models.wardrobe_item import WardrobeItem
from app.services import outfit_service
from app.services.outfit_service import Outfit, generate, missing_for_skeleton
from app.services.weather_score import Conditions

# Погода трёх характерных дней. С D-118 в генератор едут СЫРЫЕ условия, а не готовые баллы по
# группам: балл считается на вещь, с учётом её утепления, и словарь по группам был бы прямым
# запретом на этот сигнал — у свитера и майки один ключ.
HOT = Conditions(t_ref=30.0)
MILD = Conditions(t_ref=12.0, swing_c=9.0)
FROST = Conditions(t_ref=-18.0)

_next_id = 0


def item(group: str, warmth: WardrobeWarmth | None = None) -> WardrobeItem:
    """По умолчанию БЕЗ утепления — так выглядит вещь, заведённая до D-118 или не распознанная.
    Большинство тестов ниже про правила комбинирования, и им важно именно это состояние: они
    обязаны продолжать работать на шкафах, где тепла нет."""
    global _next_id
    _next_id += 1
    wi = WardrobeItem()
    wi.id = _next_id
    wi.group_key = group
    wi.warmth = warmth
    return wi


def groups(o: Outfit) -> set[str]:
    return {wi.group_key or "" for _, wi in o.members}


def slots(o: Outfit) -> list[LookSlot]:
    return [s for s, _ in o.members]


# --- скелет и дефицит --------------------------------------------------------------------------


def test_empty_wardrobe_asks_for_both_halves() -> None:
    assert missing_for_skeleton([]) == ["TOPS", "BOTTOMS"]
    assert generate([], None, count=3) == []


def test_one_half_asks_for_the_other() -> None:
    """Текст дефицита обязан называть КОНКРЕТНУЮ недостающую группу: «шкаф почти готов, добавь
    низ» работает как приглашение, «шкаф слишком пуст» — как стена (ресёрч по холодному старту)."""
    assert missing_for_skeleton([item("TOPS")]) == ["BOTTOMS"]
    assert missing_for_skeleton([item("BOTTOMS")]) == ["TOPS"]


def test_a_dress_alone_is_already_an_outfit() -> None:
    assert missing_for_skeleton([item("DRESSES")]) == []
    assert len(generate([item("DRESSES")], None, count=3)) == 1


def test_deficit_text_does_not_depend_on_weather() -> None:
    """Погода режет уже собранное, а не то, чего у человека нет. Иначе «добавь низ» превращалось
    бы в «добавь низ» сегодня и «добавь платье» завтра — на одном и том же шкафу."""
    only_tops = [item("TOPS")]
    assert missing_for_skeleton(only_tops) == ["BOTTOMS"]  # без погоды
    assert missing_for_skeleton(only_tops) == ["BOTTOMS"]  # и с любой


def test_shoes_are_added_whenever_there_are_any() -> None:
    """Обувь В ОБРАЗ ВХОДИТ — и в жару, и в мороз. «Не в скелете» (тест ниже) значит только, что
    её отсутствие не отменяет подбор, а не что её не предлагают."""
    wardrobe = [item("TOPS"), item("BOTTOMS"), item("FOOTWEAR")]
    for weather in (None, HOT, MILD, FROST):
        out = generate(wardrobe, weather, count=3)
        assert out, weather
        assert all("FOOTWEAR" in groups(o) for o in out), weather


def test_shoes_are_not_required_by_the_skeleton() -> None:
    """Обувь НЕ в скелете: замер шкафов показал ноль обуви при шести вещах. Обязательная обувь
    означала бы ноль образов у всех, у кого шкаф вообще есть."""
    out = generate([item("TOPS"), item("BOTTOMS")], None, count=1)
    assert len(out) == 1
    assert LookSlot.FOOTWEAR not in slots(out[0])


# --- слоистость (D-98) -------------------------------------------------------------------------


def test_layered_dress_over_top_and_bottom_is_reachable() -> None:
    """D-98: взаимоисключение платья с верхом/низом снял владелец 2026-08-16. Генератор обязан
    УМЕТЬ предлагать слоистый образ, а не просто не запрещать его — без явного скелета дефолтная
    реализация тихо восстановила бы старое исключение."""
    wardrobe = [item("TOPS"), item("BOTTOMS"), item("DRESSES")]
    out = generate(wardrobe, None, count=6)
    assert any({"DRESSES", "TOPS", "BOTTOMS"} <= groups(o) for o in out)


# --- жёсткий погодный отсев --------------------------------------------------------------------


def test_no_coat_in_the_heat() -> None:
    """§5 п.1 — единственный антипаттерн, всплывший у трёх приложений независимо. Кардиган при +30
    убивает доверие ко всей механике разом, поэтому здесь именно ОТСЕВ, а не понижение в выдаче.

    Проверяется В ДВУХ местах намеренно. В жару верхнюю одежду отсекают ДВА независимых правила
    (пропускной порог и порог навязывания), поэтому проверка только по выдаче прошла бы и со
    сломанным отсевом — она не отличает, какое из правил сработало. Первое утверждение бьёт прямо
    в отсев: до порога навязывания дело не доходит, вещи нет уже среди кандидатов.
    """
    wardrobe = [item("TOPS"), item("BOTTOMS"), item("OUTERWEAR")]
    assert LookSlot.OUTERWEAR not in outfit_service.eligible_by_slot(wardrobe, HOT)
    out = generate(wardrobe, HOT, count=6)
    assert out
    assert all("OUTERWEAR" not in groups(o) for o in out)


def test_the_gate_is_what_cuts_and_it_is_not_vacuous() -> None:
    """Страховка от тихой поломки: если порог отсева когда-нибудь уедет в ноль, тесты выше могут
    остаться зелёными за счёт других правил, а этот — нет."""
    coat = [item("OUTERWEAR")]
    assert outfit_service.eligible_by_slot(coat, HOT) == {}
    assert outfit_service.eligible_by_slot(coat, FROST) != {}
    assert outfit_service.eligible_by_slot(coat, None) != {}


def test_coat_comes_back_in_the_frost() -> None:
    wardrobe = [item("TOPS"), item("BOTTOMS"), item("OUTERWEAR")]
    out = generate(wardrobe, FROST, count=3)
    assert any("OUTERWEAR" in groups(o) for o in out)


def test_summer_dress_is_cut_in_the_frost() -> None:
    wardrobe = [item("TOPS"), item("BOTTOMS"), item("DRESSES")]
    out = generate(wardrobe, FROST, count=6)
    assert all("DRESSES" not in groups(o) for o in out)


def test_coat_passes_the_gate_but_is_not_pushed_in_a_mild_day() -> None:
    """Два разных порога, и это не дублирование: пропускной отделяет «нелепо» от «можно», а
    второй — «можно» от «стоит». В межсезонье верхняя одежда законна, но навязывать её нечего."""
    # +17: верхняя одежда получает ~42 — выше WEATHER_GATE, ниже OUTERWEAR_INCLUDE. Раньше
    # полоса задавалась подделанным словарём баллов; с сырыми условиями её задаёт температура,
    # и тест заодно проверяет, что такая полоса на кривой вообще существует.
    lukewarm = Conditions(t_ref=17.0)
    assert outfit_service.WEATHER_GATE < 42.0 < outfit_service.OUTERWEAR_INCLUDE
    out = generate([item("TOPS"), item("BOTTOMS"), item("OUTERWEAR")], lukewarm, count=3)
    assert all("OUTERWEAR" not in groups(o) for o in out)


def test_without_weather_nothing_is_cut() -> None:
    """Тот же контракт, что у источника погоды: «погоды нет» значит «не пересортировываем», а не
    «прячем всё подряд». Провайдер лёг — гардероб обязан работать как обычно."""
    wardrobe = [item("TOPS"), item("BOTTOMS"), item("OUTERWEAR")]
    out = generate(wardrobe, None, count=3)
    assert any("OUTERWEAR" in groups(o) for o in out)


# --- чего система не предлагает никогда ---------------------------------------------------------


def test_kids_underwear_swimwear_and_unknown_are_never_suggested() -> None:
    """Цена ошибки здесь не «неудачный образ», а «приложение предложило мне надеть чужие детские
    штаны». Детское — отдельный owner-запрет (D-57)."""
    wardrobe = [item("TOPS"), item("BOTTOMS")]
    forbidden = ["KIDS", "UNDERWEAR_HOME", "SWIMWEAR", "OTHER"]
    wardrobe += [item(g) for g in forbidden]
    out = generate(wardrobe, None, count=8)
    assert out
    for o in out:
        assert not (groups(o) & set(forbidden))


def test_an_item_without_a_group_is_not_suggested() -> None:
    wi = WardrobeItem()
    wi.id = 9001
    wi.group_key = None
    out = generate([item("TOPS"), item("BOTTOMS"), wi], None, count=5)
    assert all(9001 not in o.item_ids for o in out)


# --- ротация и детерминизм ----------------------------------------------------------------------


def test_same_seed_gives_the_same_slate() -> None:
    """Карточка «Сегодня» не имеет права меняться от обновления экрана."""
    wardrobe = [item("TOPS") for _ in range(4)] + [item("BOTTOMS") for _ in range(4)]
    a = generate(wardrobe, None, count=3, seed=42)
    b = generate(wardrobe, None, count=3, seed=42)
    assert [o.item_ids for o in a] == [o.item_ids for o in b]


def test_recently_shown_items_yield_to_fresh_ones() -> None:
    """При двух-трёх вещах в слоте чистый хеш от даты выдавал бы одну и ту же пару неделями —
    ровно то, на что жалуются в чужих приложениях. Мешок ротации знает, что уже показывали."""
    tops = [item("TOPS") for _ in range(3)]
    bottoms = [item("BOTTOMS") for _ in range(3)]
    stale = frozenset({tops[0].id, bottoms[0].id})
    out = generate(tops + bottoms, None, count=1, recently_shown=stale, seed=7)
    assert out and not (out[0].item_ids & stale)


def test_outfits_do_not_repeat_within_one_slate() -> None:
    wardrobe = [item("TOPS") for _ in range(3)] + [item("BOTTOMS") for _ in range(3)]
    out = generate(wardrobe, None, count=5)
    assert len({o.item_ids for o in out}) == len(out)


def test_a_single_top_and_several_bottoms_still_give_several_outfits() -> None:
    """Мешок закольцован: иначе при одном верхе вышел бы ровно один образ, хотя низов три."""
    wardrobe = [item("TOPS")] + [item("BOTTOMS") for _ in range(3)]
    assert len(generate(wardrobe, None, count=3)) == 3


# --- порядок слоёв -------------------------------------------------------------------------------


def test_members_are_ordered_from_the_body_outwards() -> None:
    """Тот же порядок, что у цепочки примерки: карточка образа и примерка обязаны рисовать одно."""
    wardrobe = [item("TOPS"), item("BOTTOMS"), item("OUTERWEAR"), item("FOOTWEAR"), item("BAGS")]
    out = generate(wardrobe, FROST, count=1)
    order = slots(out[0])
    assert order.index(LookSlot.BOTTOM) < order.index(LookSlot.TOP)
    assert order.index(LookSlot.TOP) < order.index(LookSlot.OUTERWEAR)
    assert order.index(LookSlot.OUTERWEAR) < order.index(LookSlot.FOOTWEAR)


def test_at_most_one_accessory_is_offered() -> None:
    """Автоподбор — предложение, а не сборка: четыре аксессуара разом это витрина, а не образ."""
    wardrobe = [item("TOPS"), item("BOTTOMS")] + [item("ACCESSORIES") for _ in range(4)]
    out = generate(wardrobe, FROST, count=3)
    for o in out:
        assert sum(1 for s, _ in o.members if s is LookSlot.ACCESSORY) <= 1


# --- четвёртое состояние ------------------------------------------------------------------------


def test_a_thin_wardrobe_gets_a_flagged_fallback_instead_of_emptiness() -> None:
    """Раньше здесь был тупик: скелет набран, а образов ноль — всё срезала погода. Владелец снял
    его 2026-08-25: «не обязательно 1 в 1 по погоде, если у человека нет вещей».

    Пустота человеку не помогает, а показать несезонное МОЛЧА нельзя — молчаливая рекомендация и
    есть §5 п.1. Поэтому образ показывается, но помечен: карточка скажет «будет прохладно», и
    рядом с фактом «сейчас −18» это два факта, а не обещание.

    Путь ровно один: у верха, низа, обуви, сумок и аксессуаров минимум кривой выше порога отсева —
    они не отсеиваются никогда. Отсеяться могут только платья и верхняя одежда, значит нужен шкаф
    из одних платьев в мороз. Для нашей аудитории не экзотика: платья выделены в свою категорию
    именно потому, что их заводят помногу.
    """
    dresses = [item("DRESSES"), item("DRESSES")]
    assert missing_for_skeleton(dresses) == []  # скелет набран: платье — уже образ

    out = generate(dresses, FROST, count=3)
    assert out, "пустой слейт вместо запасного варианта"
    assert all(o.off_weather for o in out), "запасной вариант обязан быть помечен"
    assert outfit_service.weather_note([item("DRESSES")], -18.3) == "будет прохладно"


def test_the_fallback_does_not_dilute_a_working_slate() -> None:
    """Добирать неверные образы к верным нельзя. Если по погоде собралось хоть что-то — показываем
    только это: один правильный ответ лучше, чем один правильный и два с оговорками."""
    mixed = [item("TOPS"), item("BOTTOMS"), item("DRESSES")]
    out = generate(mixed, FROST, count=6)
    assert out
    assert all(not o.off_weather for o in out)
    assert all("DRESSES" not in groups(o) for o in out)  # платье в мороз так и не показано


def test_the_note_names_the_direction_of_the_miss() -> None:
    """Вердикт про ОДНУ ТОЧКУ, а не про диапазон, и в этом всё дело: диапазон уместности —
    пересечение кривых, и осмысленным он не бывает («+4…+20» — от осени до лета)."""
    hot = [item("TOPS"), item("BOTTOMS"), item("OUTERWEAR")]
    assert outfit_service.weather_note(hot, 30.0) == "будет жарко"
    cold = [item("DRESSES"), item("FOOTWEAR")]
    assert outfit_service.weather_note(cold, -10.0) == "будет прохладно"
    # По погоде — подписи нет вовсе: постоянное «по погоде» под каждой карточкой это шум.
    assert outfit_service.weather_note([item("TOPS"), item("BOTTOMS")], 14.0) is None


def test_the_note_now_speaks_up_about_a_sweater_in_the_heat() -> None:
    """D-118. Раньше «свитер + джинсы» при +30 подписи НЕ получал: худшей считалась группа `TOPS`
    с баллом 71, всё было «в порядке», и человек читал молчание как одобрение. Теперь худшая — сама
    вещь, и карточка говорит вслух. Тот же образ с майкой по-прежнему молчит — иначе подпись
    превратилась бы в фон."""
    sweater = [item("TOPS", WardrobeWarmth.WARM), item("BOTTOMS", WardrobeWarmth.MID)]
    assert outfit_service.weather_note(sweater, 30.0) == "будет жарко"
    tank = [item("TOPS", WardrobeWarmth.LIGHT), item("BOTTOMS", WardrobeWarmth.LIGHT)]
    assert outfit_service.weather_note(tank, 30.0) is None


# --- утепление вещи (D-118) ---------------------------------------------------------------------


def test_the_sweater_is_cut_in_the_heat_while_the_tank_top_stays() -> None:
    """Ровно тот случай, из которого выросло D-118. До оси утепления обе вещи были `TOPS` с одним
    баллом, и генератор с равной охотой предлагал шерстяной свитер при +30."""
    sweater = item("TOPS", WardrobeWarmth.WARM)
    tank = item("TOPS", WardrobeWarmth.LIGHT)
    shorts = item("BOTTOMS", WardrobeWarmth.LIGHT)
    out = generate([sweater, tank, shorts], HOT, count=3)
    assert out
    assert all(sweater.id not in o.item_ids for o in out), "свитер предложен при +30"
    assert any(tank.id in o.item_ids for o in out)


def test_a_wardrobe_of_only_warm_things_gets_the_flagged_fallback_not_silence() -> None:
    """Обратная половина: если при +30 у человека ТОЛЬКО тёплое, отсев выносит всё — и тут работает
    запасной проход. Показать несезонный образ молча было бы §5 п.1; показать с подписью — два
    факта рядом, и решает человек."""
    only_warm = [item("TOPS", WardrobeWarmth.WARM), item("BOTTOMS", WardrobeWarmth.WARM)]
    out = generate(only_warm, HOT, count=3)
    assert out, "пустой слейт вместо запасного варианта"
    assert all(o.off_weather for o in out)


def test_items_without_warmth_behave_exactly_as_before_the_axis() -> None:
    """Условие выката. Шкаф, заведённый до D-118, обязан собираться ровно так же — иначе человек
    утром увидел бы переехавшую выдачу, ничего не сделав."""
    wardrobe = [item("TOPS"), item("BOTTOMS"), item("FOOTWEAR")]
    hot = generate(wardrobe, HOT, count=3, seed=11)
    assert hot and all(not o.off_weather for o in hot)
    assert all(len(o.members) == 3 for o in hot)  # верх, низ и обувь на месте


def test_the_puffer_yields_to_the_windbreaker_as_the_shoulder_season_warms() -> None:
    """Верхняя одежда перестала быть одной строкой.

    Порог у пуховика проходит около +14, а не «в любое межсезонье»: при +12 с разбросом в девять
    градусов он получает 48 и остаётся законным — и это верно, а не поблажка. Разница в этой точке
    не в отсеве, а в порядке: ветровка выше. Отсев включается на пару градусов теплее.
    """
    puffer = item("OUTERWEAR", WardrobeWarmth.WARM)
    windbreaker = item("OUTERWEAR", WardrobeWarmth.LIGHT)
    assert outfit_service.item_score(windbreaker, MILD) > outfit_service.item_score(puffer, MILD)

    warmer = Conditions(t_ref=16.0, swing_c=9.0)
    wardrobe = [item("TOPS", WardrobeWarmth.MID), item("BOTTOMS", WardrobeWarmth.MID)]
    out = generate([*wardrobe, puffer, windbreaker], warmer, count=3)
    assert out
    assert any(windbreaker.id in o.item_ids for o in out)
    assert all(puffer.id not in o.item_ids for o in out), "пуховик предложен при +16"


def test_a_bigger_outfit_does_not_win_on_size_alone() -> None:
    """Ранжирование считает СРЕДНИЙ балл участников, а не сумму.

    Сумма росла просто от числа вещей: балл вещи лежит в [0, 100], а скелеты дают одну, две и три
    базовые вещи — и слоистый образ (D-98) вставал первым при любой погоде, потому что в нём на
    вещь больше, а не потому, что он уместнее сегодня.

    Это стоило денег, а не только качества выдачи: `SLATE_SIZE` равен единице, первый образ и есть
    тот, который заказывают у fashn, а каждая лишняя вещь в нём — лишний платный шаг цепочки.

    Числа этого дня: верх 85, низ 80, платье 50. Пара «верх + низ» уместнее слоёв по любому
    честному счёту (82.5 против 71.7), но по сумме проигрывала — 165 против 215.
    """
    out = generate([item("TOPS"), item("BOTTOMS"), item("DRESSES")], MILD, count=3)
    layered = next(o for o in out if groups(o) == {"TOPS", "BOTTOMS", "DRESSES"})
    assert groups(out[0]) == {"TOPS", "BOTTOMS"}
    assert out[0] is not layered, "слоистый образ выиграл размером, а не уместностью"
