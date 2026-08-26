"""Погодная сортировка гардероба (§3.3-owner): инварианты таблицы порогов.

Здесь почти нет тестов «функция вернула ожидаемое число». Числа в таблице ресёрч сам называет
калибровочными — их будут двигать по живым данным. Держать их тестами значило бы запереть черновик
и заставлять править тесты при каждой подкрутке.

Заперты СВОЙСТВА, которые двигать нельзя ни при какой калибровке: верхняя одежда не всплывает в
жару, аксессуары не проваливаются в мороз, оценка не прыгает от сотой доли градуса. Первая
редакция таблицы прошла глазами и провалила ровно их — поэтому проверка идёт прогоном по сетке при
всех сочетаниях условий, а не точечными примерами.
"""

from __future__ import annotations

from itertools import product

import pytest

from app.models.enums import WardrobeWarmth
from app.services.wardrobe_service import _ALLOWED_GROUP_KEYS
from app.services.weather import WeatherSnapshot
from app.services.weather_score import (
    GROUPS,
    Conditions,
    conditions_from,
    score,
)

#: Все состояния оси утепления, включая «не распознано». D-118: прогоны по сетке идут по ВСЕМ —
#: инвариант, проверенный только на базовой кривой, ничего не говорит про вещи с теплом.
WARMTHS: tuple[WardrobeWarmth | None, ...] = (None, *WardrobeWarmth)

#: Утепления, при которых кривая обязана остаться МОНОТОННОЙ. Лёгкой вещи монотонность не
#: положена по смыслу: у ветровки и панамы есть пик, и требовать от них падения к морозу —
#: требовать неверного (см. шапку `weather_score`, «Два инварианта пришлось переформулировать»).
MONOTONE_WARMTHS: tuple[WardrobeWarmth | None, ...] = (
    None,
    WardrobeWarmth.MID,
    WardrobeWarmth.WARM,
)

# Сетка из ресёрча: весь рабочий домен с шагом 0.1 °C.
GRID = [round(-30 + i * 0.1, 1) for i in range(701)]

# Сочетания условий: сухо / морось / ливень × снег × гололёд × штиль-ветер.
MODS = [
    {"rain_mm_h": r, "snow": s, "ice": i, "wind_ms": w}
    for r, s, i, w in product((0.0, 0.5, 3.0), (False, True), (False, True), (0.0, 10.0))
]
SWINGS = (0.0, 5.0, 5.5, 9.0)


def _c(t_ref: float, swing: float = 0.0, **mods: object) -> Conditions:
    return Conditions(t_ref=t_ref, swing_c=swing, **mods)  # type: ignore[arg-type]


def test_every_allowed_group_key_has_a_curve() -> None:
    """Два списка групп обязаны совпадать: тот, что принимается на запись, и тот, у которого есть
    кривая. Рассинхрон не падает и не логируется — незнакомая группа молча получает нейтральные 50
    и навсегда встаёт посередине выдачи при любой погоде. Ловить это по жалобе «странно сортирует»
    дороже, чем уронить CI."""
    assert GROUPS == set(_ALLOWED_GROUP_KEYS)


# --- Инварианты (ресёрч §F; 1-4 и 8 объявлены блокирующими релиз) ------------------------------


def test_outerwear_never_rises_as_it_warms() -> None:
    """Инвариант 1. Главный отказ первой редакции жил именно здесь: правило-минимум без верхнего
    гарда выносило верхнюю одежду на 1-е место из 11 при +30 с грозой.

    Отдельно ловится вторая, более тихая поломка: премия за слои с нижним гейтом [5, 16] включалась
    на подъёме от +3 к +5, и куртка РОСЛА по мере потепления. Содержательно это тоже неверно —
    при +3 пальто нужнее, чем при +5.
    """
    for w in MONOTONE_WARMTHS:
        for m in MODS:
            for swing in SWINGS:
                prev = None
                for t in GRID:
                    s = score("OUTERWEAR", _c(t, swing, **m), w)
                    if prev is not None:
                        assert s <= prev + 1e-9, f"выросла при {t} °C, {w}, условия {m}"
                    prev = s


def test_accessories_never_fall_as_it_cools() -> None:
    """Инвариант 3. В первой редакции аксессуары достигали пика около −5 и к −18 ПАДАЛИ до 80 —
    для шапки и перчаток это прямо противоположно смыслу."""
    for w in MONOTONE_WARMTHS:
        for m in MODS:
            for swing in SWINGS:
                prev = None
                for t in reversed(GRID):  # идём от жары к морозу
                    s = score("ACCESSORIES", _c(t, swing, **m), w)
                    if prev is not None:
                        assert s >= prev - 1e-9, f"упали при {t} °C, {w}, условия {m}"
                    prev = s


def test_swimwear_never_falls_as_it_warms() -> None:
    """Инвариант 2."""
    for m in MODS:
        prev = None
        for t in GRID:
            s = score("SWIMWEAR", _c(t, 0.0, **m))
            if prev is not None:
                assert s >= prev - 1e-9
            prev = s


def test_outerwear_is_strictly_last_in_the_heat() -> None:
    """Инвариант 4 — тот самый кардиган при +30, единственный антипаттерн, всплывший у трёх
    приложений независимо. «При любом наборе модификаторов» здесь не фигура речи: проверяются все
    сочетания, включая физически абсурдные (снег с ливнем при +35), потому что провайдер отдаёт
    коды состояния, а не здравый смысл.

    Формулировка про ГРУППУ и без утепления — она и осталась ровно такой, какой была. Вещевую
    половину инварианта держат два теста ниже; развести их пришлось потому, что на уровне вещи
    «верхняя одежда строго последняя» просто неверно: шерстяной свитер при +35 хуже ветровки, и
    требовать обратного значило бы запирать тестом ошибку.
    """
    for t in [x for x in GRID if x >= 27.0]:
        for m in MODS:
            for swing in (0.0, 9.0):
                outer = score("OUTERWEAR", _c(t, swing, **m))
                for group in GROUPS - {"OUTERWEAR"}:
                    other = score(group, _c(t, swing, **m))
                    assert outer < other, f"{group} ниже верхней одежды при {t} °C, условия {m}"


def test_in_the_heat_outerwear_loses_to_every_light_thing() -> None:
    """Инвариант 4, вещевая половина (D-118). Продуктовая гарантия не «группа OUTERWEAR внизу», а
    «нам не предложат укутаться в жару»: верхняя одежда ЛЮБОГО утепления обязана проиграть любой
    лёгкой вещи. Это строго сильнее прежней формулировки — раньше сравнение шло с группой, где
    свитер и майка были одной строкой."""
    light_groups = ("TOPS", "BOTTOMS", "DRESSES", "FOOTWEAR", "ACCESSORIES")
    for t in [x for x in GRID if x >= 27.0]:
        for m in MODS:
            for w in WARMTHS:
                outer = score("OUTERWEAR", _c(t, 9.0, **m), w)
                for group in light_groups:
                    light = score(group, _c(t, 9.0, **m), WardrobeWarmth.LIGHT)
                    assert outer < light, f"{group}/LIGHT ниже верхней одежды {w} при {t} °C"


def test_in_the_heat_nothing_warm_survives_the_gate() -> None:
    """Инвариант 4, вторая вещевая половина — и ровно тот вопрос, с которого D-118 начался:
    «почему свитер и майка неразличимы для шкалы?». При +30 и выше ни одна тёплая вещь не имеет
    права пройти порог отсева автоподбора, в какой бы группе она ни лежала."""
    from app.services.outfit_service import WEATHER_GATE

    for t in [x for x in GRID if x >= 30.0]:
        for m in MODS:
            for group in ("TOPS", "BOTTOMS", "DRESSES", "FOOTWEAR", "ACCESSORIES", "OUTERWEAR"):
                s = score(group, _c(t, 9.0, **m), WardrobeWarmth.WARM)
                assert s < WEATHER_GATE, f"{group}/WARM прошла отсев при {t} °C с {s:.1f}"


def test_score_never_leaves_the_scale() -> None:
    """Инвариант 5."""
    for t in GRID:
        for m in MODS:
            for group in GROUPS:
                for w in WARMTHS:
                    s = score(group, _c(t, 9.0, **m), w)
                    assert 0.0 <= s <= 100.0


def test_no_modifier_is_arithmetically_dead() -> None:
    """Инвариант 6, и это несущая конструкция, а не придирка. Потолок базовой кривой 82, а не 100,
    ровно затем, чтобы модификаторам было куда двигать: упёршись в 100, верхняя одежда переставала
    реагировать на снег и ветер во ВСЕЙ минусовой зоне."""
    cold = _c(-2.0)
    assert score("OUTERWEAR", _c(-2.0, snow=True)) > score("OUTERWEAR", cold)
    assert score("ACCESSORIES", _c(-2.0, snow=True)) > score("ACCESSORIES", cold)
    assert score("DRESSES", _c(12.0, rain_mm_h=1.0)) < score("DRESSES", _c(12.0))
    assert score("SWIMWEAR", _c(30.0, rain_mm_h=1.0)) < score("SWIMWEAR", _c(30.0))


def test_score_is_lipschitz_across_the_whole_domain() -> None:
    """Инвариант 8. В первой редакции полосы порогов давали 15 баллов разницы на СОТУЮ долю
    градуса: вещь перепрыгивала через полшкафа от шума округления в ответе провайдера. Предел —
    1 балл на 0.1 °C; фактический максимум таблицы 0.85."""
    worst = 0.0
    for group in GROUPS:
        for m in MODS:
            for swing in SWINGS:
                for w in WARMTHS:
                    prev = None
                    for t in GRID:
                        s = score(group, _c(t, swing, **m), w)
                        if prev is not None:
                            worst = max(worst, abs(s - prev))
                        prev = s
    assert worst <= 1.0, f"скачок {worst:.3f} балла на 0.1 °C"


# --- Три характерных дня (ресёрч §«Три характерных дня») ---------------------------------------


def _order(now: float, lo: float, hi: float, swing: float, **m: object) -> list[str]:
    t_ref = 0.5 * now + 0.3 * lo + 0.2 * hi
    return sorted(GROUPS, key=lambda g: -score(g, _c(t_ref, swing, **m)))


def test_summer_day_puts_winter_gear_last() -> None:
    """+30, ясно. Летние категории наверху, верхняя одежда строго последняя."""
    order = _order(30.0, 22.0, 31.0, 9.0)
    assert order[0] == "FOOTWEAR"
    assert order.index("DRESSES") < order.index("TOPS")
    assert order[-1] == "OUTERWEAR"
    assert order.index("SWIMWEAR") < order.index("ACCESSORIES")


def test_shoulder_season_day_rewards_layers() -> None:
    """+12 с разбросом 9 °C. Премия за слои поднимает верх и верхнюю одежду; купальник на дне."""
    order = _order(12.0, 8.0, 17.0, 9.0)
    assert order[0] == "TOPS"
    assert order[-1] == "SWIMWEAR"
    assert order.index("OUTERWEAR") < order.index("DRESSES")


def test_hard_frost_day_puts_the_hat_first() -> None:
    """−18, сухо. Шапка/шарф/перчатки на пике в самый мороз, верхняя одежда следом."""
    order = _order(-18.0, -21.0, -15.0, 6.0)
    assert order[0] == "ACCESSORIES"
    assert order[1] == "OUTERWEAR"
    assert order[-1] == "SWIMWEAR"
    assert order.index("DRESSES") > order.index("TOPS")


# --- Снимок погоды → входы таблицы -------------------------------------------------------------


def _snap(**kw: object) -> WeatherSnapshot:
    base: dict[str, object] = {
        "temp_c": 10.0,
        "feels_like_c": 10.0,
        "wind_ms": 2.0,
        "condition": "clear",
    }
    return WeatherSnapshot(**{**base, **kw})  # type: ignore[arg-type]


def test_reference_temperature_leans_on_the_cold_end() -> None:
    """Вес минимума (0.3) больше веса максимума (0.2) намеренно: недобрать тепла на улице хуже и
    менее обратимо, чем перебрать. Лишнюю кофту снимают, недостающую не достают."""
    c = conditions_from(
        _snap(feels_like_c=12.0, window_min_feels_c=8.0, window_max_feels_c=17.0, window_hours=8)
    )
    assert c.t_ref == pytest.approx(0.5 * 12 + 0.3 * 8 + 0.2 * 17)


def test_without_a_forecast_the_window_collapses_to_now() -> None:
    """Прогноза нет — минимум и максимум схлопываются в «сейчас», разброс ноль, премия молчит.
    Честная деградация: без окна нам просто нечего сказать про слои."""
    c = conditions_from(_snap(feels_like_c=7.0))
    assert c.t_ref == 7.0
    assert c.swing_c == 0.0
    assert score("OUTERWEAR", c) == score("OUTERWEAR", Conditions(t_ref=7.0))


def test_snow_is_not_counted_as_rain() -> None:
    """Те же миллиметры при снеге — это снег. Иначе платью прилетает и снежная поправка, и
    дождевая за одни и те же осадки."""
    c = conditions_from(_snap(condition="snow", precip_max_mm_h=1.0, temp_c=-3.0))
    assert c.snow is True
    assert c.rain_mm_h == 0.0


def test_layer_premium_reads_air_spread_not_felt_spread() -> None:
    """Порог премии калибровался на суточную амплитуду ВОЗДУХА. Ощущаемый разброс шире воздушного
    как раз в ветреном холоде, где премия и живёт, — мерить премию в нём значило бы сравнивать с
    числом, выведенным для другой величины."""
    c = conditions_from(
        _snap(
            feels_like_c=6.0,
            window_min_feels_c=0.0,
            window_max_feels_c=14.0,  # ощущаемый разброс 14 °C
            window_swing_c=3.0,  # воздушный разброс 3 °C — ниже порога
            window_hours=8,
        )
    )
    assert c.swing_c == 3.0
    assert score("OUTERWEAR", c) == score("OUTERWEAR", _c(c.t_ref, 0.0))


def test_worst_of_the_window_drives_the_modifiers_not_the_current_minute() -> None:
    """Сухо сейчас, ливень через три часа — это зонт и куртка. Решение принимается на 8 часов
    вперёд, и переспросить человек не придёт."""
    c = conditions_from(_snap(precip_mm_h=0.0, precip_max_mm_h=1.4, window_hours=8))
    assert c.rain_mm_h == 1.4


def test_unknown_warmth_scores_exactly_like_before_the_axis_existed() -> None:
    """D-118, и это условие выката, а не деталь. У всех вещей, заведённых до появления оси, тепла
    нет; сдвинься их балл хоть на десятую, человек утром увидел бы переехавший шкаф без единой
    своей правки. `None` и `MID` обязаны совпадать ПОБИТОВО на всей сетке."""
    for group in GROUPS:
        for m in MODS:
            for t in GRID[::7]:  # каждая седьмая точка — сетка тут избыточна, важна полнота групп
                assert score(group, _c(t, 9.0, **m), None) == score(
                    group, _c(t, 9.0, **m), WardrobeWarmth.MID
                )


def test_unknown_group_lands_in_the_middle() -> None:
    """Вещь без распознанной группы не всплывает и не тонет."""
    assert score(None, _c(25.0)) == 50.0
    assert score("НЕИЗВЕСТНО", _c(-20.0)) == 50.0


# --- Ось утепления (D-118) ---------------------------------------------------------------------


def test_the_sweater_and_the_tank_top_are_finally_different() -> None:
    """Вопрос владельца 2026-08-25 дословно: «а почему свитер и майка неразличимы для шкалы?».
    Ответ был — потому что обе `TOPS`, и другого сигнала у вещи не было. Этот тест и есть новый
    ответ: при +30 свитер не проходит отсев, майка идёт наверх, разрыв больше полушкалы."""
    hot = _c(30.0)
    sweater = score("TOPS", hot, WardrobeWarmth.WARM)
    tank = score("TOPS", hot, WardrobeWarmth.LIGHT)
    assert sweater < 30.0 <= tank
    assert tank - sweater > 50.0

    frost = _c(-15.0)
    # В мороз порядок обратный, и это не симметрия ради красоты: майка ПРОХОДИТ и там — зимой её
    # носят под свитером, и выкидывать её из подбора значило бы врать про то, как одеваются.
    assert score("TOPS", frost, WardrobeWarmth.WARM) > score("TOPS", frost, WardrobeWarmth.LIGHT)
    assert score("TOPS", frost, WardrobeWarmth.LIGHT) >= 30.0


def test_the_windbreaker_peaks_in_the_shoulder_season_instead_of_the_frost() -> None:
    """Лёгкая верхняя одежда — единственное место, где старый инвариант «верхняя одежда монотонно
    падает с теплом» пришлось отпустить. У ветровки есть пик: в −15 она хуже, чем в +7."""
    peak = score("OUTERWEAR", _c(7.0), WardrobeWarmth.LIGHT)
    assert peak > score("OUTERWEAR", _c(-15.0), WardrobeWarmth.LIGHT)
    assert peak > score("OUTERWEAR", _c(25.0), WardrobeWarmth.LIGHT)
    # А пуховик монотонен и в +15 уже отсеян — верхнюю границу держит he же огибающая.
    assert score("OUTERWEAR", _c(15.0), WardrobeWarmth.WARM) < 30.0


def test_the_frost_bonus_skips_the_sunglasses() -> None:
    """Холодовая прибавка написана про шапку, шарф и перчатки. До D-118 её получали и солнечные
    очки — различить их было нечем.

    Меряется не «шапка выше очков» (это верно и без прибавки, за счёт самой оси), а НАЛИЧИЕ
    прибавки: сравниваем каждое утепление с самим собой на −10, где рампа прибавки ещё выключена,
    и на −20, где она в полную силу. Сравнивать шапку с обычным аксессуаром в −20 бессмысленно —
    там обе упёрлись в потолок 82, и разница видна быть не может.
    """
    mild, frost = _c(-10.0), _c(-20.0)
    for w in (None, WardrobeWarmth.MID, WardrobeWarmth.WARM):
        gain = score("ACCESSORIES", frost, w) - score("ACCESSORIES", mild, w)
        assert gain >= 9.0, f"{w} не получила холодовую прибавку ({gain:.1f})"
    light_gain = score("ACCESSORIES", frost, WardrobeWarmth.LIGHT) - score(
        "ACCESSORIES", mild, WardrobeWarmth.LIGHT
    )
    assert light_gain <= 0.0, f"панама получила холодовую прибавку ({light_gain:.1f})"
    # И по абсолютной величине в мороз лёгкий аксессуар глубоко внизу — это уже сама ось.
    assert score("ACCESSORIES", frost, WardrobeWarmth.LIGHT) < score(
        "ACCESSORIES", frost, WardrobeWarmth.MID
    )


def test_the_puffer_gets_no_layer_premium() -> None:
    """Премия платит за то, что снимают в обед и надевают к вечеру. Пуховик так не носят — и это
    не только про смысл: премия у верхней одежды стоит ровно в той полосе, где липшицев бюджет уже
    выбран огибающей, и тёплой вещи там просто нет места."""
    swingy = _c(10.0, 9.0)
    flat = _c(10.0, 0.0)
    assert score("OUTERWEAR", swingy, WardrobeWarmth.WARM) == score(
        "OUTERWEAR", flat, WardrobeWarmth.WARM
    )
    # У лёгкой и средней премия работает как работала.
    assert score("OUTERWEAR", swingy, WardrobeWarmth.LIGHT) > score(
        "OUTERWEAR", flat, WardrobeWarmth.LIGHT
    )


def test_sandals_are_worse_than_boots_in_the_rain_but_only_while_it_is_cold() -> None:
    """Поправка, которой раньше не было вовсе: на уровне группы она наказывала бы ботинки вместе
    с босоножками. Оговорка про холод обязательна — в тёплый ливень босоножки не хуже, а бонус
    ботинкам при +30 вытаскивал их обратно за порог отсева (поймано прогоном по сетке)."""
    wet = _c(8.0, rain_mm_h=3.0)
    dry = _c(8.0)
    assert score("FOOTWEAR", wet, WardrobeWarmth.LIGHT) < score(
        "FOOTWEAR", dry, WardrobeWarmth.LIGHT
    )
    assert score("FOOTWEAR", wet, WardrobeWarmth.WARM) > score("FOOTWEAR", wet, WardrobeWarmth.MID)
    # Тёплый ливень: поправки нет ни в одну сторону.
    hot_wet, hot_dry = _c(30.0, rain_mm_h=3.0), _c(30.0)
    assert score("FOOTWEAR", hot_wet, WardrobeWarmth.LIGHT) == score(
        "FOOTWEAR", hot_dry, WardrobeWarmth.LIGHT
    )


def test_groups_without_a_warmth_axis_ignore_it_entirely() -> None:
    """У сумки утепления нет, у белья и купальника оно ничего не решает, детское автоподбор не
    предлагает в принципе. Молча принять `warmth` и молча его учесть — худший из вариантов."""
    for group in ("BAGS", "UNDERWEAR_HOME", "SWIMWEAR", "KIDS", "OTHER"):
        base = score(group, _c(5.0))
        for w in WardrobeWarmth:
            assert score(group, _c(5.0), w) == base, group
