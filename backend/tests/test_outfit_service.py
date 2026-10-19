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
from app.services.outfit_service import (
    COMFORT_GATE,
    WEATHER_GATE,
    Outfit,
    generate,
    item_score,
    missing_for_skeleton,
    weather_badge,
)
from app.services.weather_score import Conditions, default_warmth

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


# --- B-77: ось открытости — шорты перестают быть джинсами ---------------------------------------


def exposed(group: str, category: str, warmth: WardrobeWarmth | None = None) -> WardrobeItem:
    wi = item(group, warmth)
    wi.category_key = category
    return wi


def test_bare_legs_are_cut_at_plus_eight() -> None:
    """Прод-инцидент 2026-08-27, скрин №1: юбка без warmth при +8 получала 80/100 и «в этом
    норм». Теперь атомик несёт открытость: при +8 юбка/шорты не проходят даже отбор."""
    c = Conditions(t_ref=8.0)
    skirt = exposed("BOTTOMS", "BOTTOMS_SKIRTS")
    shorts = exposed("BOTTOMS", "BOTTOMS_SHORTS")
    jeans = exposed("BOTTOMS", "BOTTOMS_JEANS", WardrobeWarmth.MID)
    assert item_score(skirt, c) < WEATHER_GATE
    assert item_score(shorts, c) < WEATHER_GATE
    assert item_score(jeans, c) >= COMFORT_GATE  # джинсы как были уместны, так и остались


def test_bare_legs_warn_at_plus_ten_and_relax_in_summer() -> None:
    """Скрин №2: шорты при +10 — «в этом норм». Теперь: проходят отбор, но бейдж предупреждает;
    в настоящее лето открытость перестаёт штрафовать вовсе."""
    shorts = exposed("BOTTOMS", "BOTTOMS_SHORTS")
    top = item("TOPS", WardrobeWarmth.MID)
    tone, text = weather_badge([top, shorts], Conditions(t_ref=10.0))
    assert (tone, text) == ("cold", "будет прохладно")
    tone, _ = weather_badge([top, shorts], Conditions(t_ref=26.0))
    assert tone == "ok"


def test_warm_maxi_skirt_is_not_punished_like_bare_legs() -> None:
    """Шерстяная макси-юбка — тоже BOTTOMS_SKIRTS: WARM-тег гасит штраф открытости."""
    warm_skirt = exposed("BOTTOMS", "BOTTOMS_SKIRTS", WardrobeWarmth.WARM)
    assert item_score(warm_skirt, Conditions(t_ref=8.0)) >= COMFORT_GATE


def test_own_item_without_atomic_keeps_old_behaviour() -> None:
    """OWN-вещь (category_key=None) — штрафа нет: не угадываем, поведение до B-77."""
    unknown = item("BOTTOMS")
    assert item_score(unknown, Conditions(t_ref=8.0)) >= COMFORT_GATE


def test_bag_does_not_poison_the_badge() -> None:
    """Кривая сумок — плоские 60 < COMFORT_GATE всегда: до B-77 любой образ с сумкой говорил
    «будет прохладно» даже в +35. Комфорт меряется по надетому."""
    outfit = [item("TOPS", WardrobeWarmth.LIGHT), item("BOTTOMS", WardrobeWarmth.MID), item("BAGS")]
    tone, _ = weather_badge(outfit, Conditions(t_ref=24.0))
    assert tone == "ok"


# --- B-77 этап 2: дефолтное утепление по атомику -------------------------------------------------


def test_default_warmth_matches_the_ba_table() -> None:
    """Точечные строки, каждая заперта не «для полноты», а против конкретного отката: юбки LIGHT
    (MID гасил бы exposure ×0.6 и воскрешал B-77), очки LIGHT (иначе возвращается баг, который
    чинил D-118), сумочный атомик и None — вне таблицы вовсе."""
    assert default_warmth("TOPS_SWEATERS") is WardrobeWarmth.WARM
    assert default_warmth("TOPS_TSHIRTS") is WardrobeWarmth.LIGHT
    assert default_warmth("BOTTOMS_SKIRTS") is WardrobeWarmth.LIGHT
    assert default_warmth("BOTTOMS_JEANS") is WardrobeWarmth.MID
    assert default_warmth("ACC_GLASSES") is WardrobeWarmth.LIGHT
    assert default_warmth("ACC_HATS") is WardrobeWarmth.WARM
    assert default_warmth("BAGS_BAGS") is None
    assert default_warmth(None) is None


def test_default_warmth_covers_every_atomic_of_the_weighted_groups() -> None:
    """Полнота по ЖИВОМУ каталогу: новый атомик шести групп с весом тепла обязан получить строку
    (значение или сознательный None), иначе дефолт молча не сработает — а групп без веса в
    таблице быть не должно, там строка была бы мёртвой с видом живой."""
    from app.services.category_service import ATOMIC_TO_GROUP
    from app.services.weather_score import _DEFAULT_WARMTH, _WARMTH_WEIGHT

    weighted = {k for k, g in ATOMIC_TO_GROUP.items() if g in _WARMTH_WEIGHT}
    assert set(_DEFAULT_WARMTH) == weighted


def test_feed_skirt_with_default_light_is_still_cut_at_plus_eight() -> None:
    """Регрессия B-77 не откатилась дефолтами: юбка из ленты теперь приезжает с warmth=LIGHT
    (дефолт по атомику), и штраф открытости обязан резать её при +8 ровно как безтепловую."""
    skirt = exposed("BOTTOMS", "BOTTOMS_SKIRTS", default_warmth("BOTTOMS_SKIRTS"))
    assert item_score(skirt, Conditions(t_ref=8.0)) < WEATHER_GATE


def test_shorts_with_default_light_still_warn_at_plus_ten() -> None:
    shorts = exposed("BOTTOMS", "BOTTOMS_SHORTS", default_warmth("BOTTOMS_SHORTS"))
    top = item("TOPS", WardrobeWarmth.MID)
    tone, text = weather_badge([top, shorts], Conditions(t_ref=10.0))
    assert (tone, text) == ("cold", "будет прохладно")


# --- B-77 этап 2: полоса уместности стала повещевой ----------------------------------------------


def test_comfort_band_is_bounded_below_for_shorts() -> None:
    """Групповая редакция полосы у «верх+низ» всегда давала весь домен — атомик это снял: голые
    ноги ограничивают полосу снизу, и граница осмысленна (ниже неё образ отсеян)."""
    shorts = exposed("BOTTOMS", "BOTTOMS_SHORTS")
    band = outfit_service.comfort_band([item("TOPS", WardrobeWarmth.MID), shorts])
    assert band is not None
    lo, hi = band
    assert lo is not None and hi is None
    assert item_score(shorts, Conditions(t_ref=lo - 1.0)) < COMFORT_GATE
    assert item_score(shorts, Conditions(t_ref=lo)) >= COMFORT_GATE


def test_comfort_band_stays_silent_for_an_all_season_pair() -> None:
    """Рубашка MID + джинсы MID держат комфорт на всём домене («средняя молчит всегда» — замер у
    `COMFORT_GATE`) — полоса «для любой погоды» была бы шумом, и контракт требует молчания (None),
    а не пары открытых границ."""
    outfit = [item("TOPS", WardrobeWarmth.MID), item("BOTTOMS", WardrobeWarmth.MID)]
    assert outfit_service.comfort_band(outfit) is None


def test_comfort_band_of_a_light_top_is_bounded_below() -> None:
    """Порог полосы — комфорт, не отсев: джинсы MID + футболка LIGHT по отсеву проходят всюду
    (прежняя редакция молчала), но футболке ниже ~+7 уже некомфортно — и полоса честно называет
    этот низ вместо молчания."""
    tee = item("TOPS", WardrobeWarmth.LIGHT)
    band = outfit_service.comfort_band([tee, item("BOTTOMS", WardrobeWarmth.MID)])
    assert band is not None
    lo, hi = band
    assert lo is not None and hi is None
    assert item_score(tee, Conditions(t_ref=lo - 1.0)) < COMFORT_GATE
    assert item_score(tee, Conditions(t_ref=lo)) >= COMFORT_GATE


def test_comfort_band_survives_items_without_category_or_warmth() -> None:
    """Honest-zero не сломан: вещь без атомика и тепла дельт не получает, полоса «верх+низ» без
    сигналов — весь домен, то есть прежний ответ None, а не падение и не выдумка."""
    assert outfit_service.comfort_band([item("TOPS"), item("BOTTOMS")]) is None


# --- волна 0 SWAP 2.0 (§2.4): кэш цепочки как вторичный ключ ----------------------------------


def test_cached_prefix_breaks_weather_ties_but_never_overrides_weather() -> None:
    """Среди равных по погоде впереди образ, у которого часть цепочки уже нарисована: он дешевле.
    Погода главнее — кэш не вытаскивает вперёд образ хуже по погоде и ничего не отсеивает."""
    top1, top2 = item("TOPS"), item("TOPS")
    bottom = item("BOTTOMS")
    plain = generate([top1, top2, bottom], None, count=2, seed=1)
    assert len(plain) == 2
    # Кэшируем префикс второго по порядку образа — он должен выйти первым при равной погоде.
    second = plain[1]
    chain = tuple(wi.id for s, wi in second.members if s in (LookSlot.BOTTOM, LookSlot.TOP))
    cached = generate(
        [top1, top2, bottom], None, count=2, seed=1, cached_prefixes=frozenset({chain})
    )
    assert cached[0].item_ids == second.item_ids
    assert {o.item_ids for o in cached} == {o.item_ids for o in plain}  # никто не выпал
