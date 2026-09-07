"""Зеркало клиентских строк подписи (`app/services/look_caption`).

Модуль существует затем, чтобы CRM показывала ТУ ЖЕ фразу, что была на экране. Значит его
единственный настоящий тест — совпадение с клиентом, а не внутренняя связность. Примеры взяты
дословно из `mobile/src/lib/__tests__/weather.test.ts`: разъедется мобилка — разъедется и этот
файл, и тогда падение здесь будет не капризом, а сигналом.
"""

from __future__ import annotations

from app.services import look_caption


def test_weather_line_matches_the_client_examples() -> None:
    # Те же три случая, что заперты на клиенте.
    assert look_caption.weather_line(18.4, "clear") == "+18° · ясно"
    assert look_caption.weather_line(-7.6, "snow") == "-8° · снег"
    assert look_caption.weather_line(0.2, "clouds") == "0° · облачно"


def test_unknown_condition_falls_back_to_bare_degrees() -> None:
    """Незнакомый код — только температура. Английское слово посреди русской фразы недопустимо,
    а провайдер вправе завести новую группу в любой день."""
    assert look_caption.weather_line(12, "нечто") == "+12°"
    assert look_caption.weather_line(12, None) == "+12°"


def test_half_a_degree_rounds_up_like_javascript() -> None:
    """Половина округляется ВВЕРХ, как `Math.round`, а не к чётному, как встроенный `round`.

    Это не теоретический случай: первый же прогон на живых данных дал ощущаемую 16.5, где питон
    сказал бы 16, а человек на экране видел 17. Тест стоит здесь как ловушка на регресс — соблазн
    заменить формулу на `round()` возникает при каждом чтении файла.
    """
    assert look_caption.weather_line(16.5, "clouds") == "+17° · облачно"
    assert look_caption.weather_line(-8.5, "snow") == "-8° · снег"


def test_caption_puts_now_in_front() -> None:
    """«Сейчас» впереди: без него строка начинается с голого числа и читается как характеристика
    образа, а не как погода за окном в эту минуту."""
    assert (
        look_caption.caption(16.5, "clouds", "будет прохладно")
        == "Сейчас +17° · облачно · будет прохладно"
    )


def test_band_label_sign_comes_from_the_raw_value_like_the_client() -> None:
    """`bandLabel` на клиенте берёт знак от сырого числа, `weatherLine` — от округлённого.
    На 0 < v < 0.5 это «+0°» против «0°»; зеркало обязано повторять каждую функцию по-своему."""
    assert look_caption.band_label(0.3, None) == "от +0°"
    assert look_caption.weather_line(0.3, None) == "0°"


def test_band_label_shapes() -> None:
    assert look_caption.band_label(4.0, 20.0) == "+4°…+20°"
    assert look_caption.band_label(4.0, None) == "от +4°"
    assert look_caption.band_label(None, 20.0) == "до +20°"
    assert look_caption.band_label(None, None) == ""


def test_off_weather_line_keeps_the_preposition_rule() -> None:
    """Закрытая полоса читается с предлогом, открытая уже несёт свой: «для от +4°» не по-русски."""
    assert (
        look_caption.off_weather_line(18.0, 25.0) == "Собран без учёта погоды — хорош для +18°…+25°"
    )
    assert look_caption.off_weather_line(4.0, None) == "Собран без учёта погоды — хорош от +4°"
    assert look_caption.off_weather_line(None, None) == "Собран без учёта погоды"
