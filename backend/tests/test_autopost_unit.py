"""Автопостинг (D-175/D-176): чистые части без базы — реестр и проверки шаблонов, подстановка,
слова, белый список данных сделки, геометрия и детерминированный рендер, ссылки кнопок, окно и
интервал публикации, классификация ответов Telegram."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import math
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from PIL import Image, ImageDraw
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models.autopost import AutopostPost, AutopostTextTemplate, PostLook
from app.models.enums import AutopostKind
from app.models.shop import ShopProduct
from app.models.shop_product_features import ShopProductFeatures
from app.services.autopost import (
    geometry,
    gpt_image,
    gpt_image_state,
    links,
    placeholders,
    render,
    scene,
    scheduling,
    stylist,
    telegram,
    wording,
)
from app.services.autopost.service import _pick_text, deal_values, look_values
from app.services.geo import CITY_CENTERS
from app.services.wardrobe_service import GROUP_TO_SLOT
from app.services.weather_score import Conditions

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "autopost"


def _load_migration(pattern: str, name: str) -> Any:
    path = next((ROOT / "alembic" / "versions").glob(pattern))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _migration() -> Any:
    """Стартовая ревизия автопостинга `c5e1a9f3d7b2` (сид §8)."""
    return _load_migration("*_autopost_tg_d175_d176.py", "autopost_migration")


def _stylist_migration() -> Any:
    """Ревизия стилиста `e2b7d4c91a53`: токены у `feature_usage` и `{{mood}}` в шаблонах 2 и 5."""
    return _load_migration("*_autopost_stylist.py", "autopost_stylist_migration")


def _seeds() -> list[tuple[str, str, str]]:
    """Сид §8 в состоянии после обеих ревизий — то, что лежит в базе после `alembic upgrade`."""
    return list(_stylist_migration().with_mood(_migration().SEED_TEMPLATES))


# ── реестр и проверки шаблонов ────────────────────────────────────────────────────────────────


def test_seed_templates_pass_every_check() -> None:
    """Сид §8 проходит ту же проверку, что и правка из CRM — и до ревизии стилиста, и после."""
    base = _migration().SEED_TEMPLATES
    after = _seeds()
    assert len(base) == len(after) == 10
    for kind, _name, body in (*base, *after):
        assert placeholders.check_template(AutopostKind(kind), body) == [], body


def test_stylist_migration_matches_seed() -> None:
    """Ревизия `e2b7d4c91a53` правит тела 2 и 5 образа ТОЛЬКО там, где они равны сиду
    `c5e1a9f3d7b2` (правка модератора остаётся): старые тела в её карте — буква в букву сид,
    новые — тот же текст с `{{mood}}` первой строкой; подмена идемпотентна."""
    styl = _stylist_migration()
    assert styl.revision == "e2b7d4c91a53" and styl.down_revision == "c5e1a9f3d7b2"
    seed_by_name = {n: (k, b) for k, n, b in _migration().SEED_TEMPLATES}
    assert set(styl.MOOD_BODIES) == {"Образ дня 2", "Образ дня 5"}
    for name, (old, new) in styl.MOOD_BODIES.items():
        assert seed_by_name[name] == ("daily_look", old)
        assert new == "{{mood}}\n" + old
    once = styl.with_mood(_migration().SEED_TEMPLATES)
    assert styl.with_mood(once) == once  # второй прогон ничего не меняет
    changed = [(n, b) for (k, n, b) in once if "{{mood}}" in b]
    assert [n for n, _b in changed] == ["Образ дня 2", "Образ дня 5"]
    # Отредактированное модератором тело миграция не трогает.
    edited = [("daily_look", "Образ дня 2", "Своя правка: {{temps}}, {{items}}.")]
    assert styl.with_mood(edited) == edited


@pytest.mark.parametrize(
    ("kind", "body", "code", "detail_key"),
    [
        (
            AutopostKind.DAILY_LOOK,
            "{{temps}} {{items}} {{nope}}",
            "autopost_placeholder_unknown",
            "unknown",
        ),
        (AutopostKind.DAILY_LOOK, "{{temps}} без вещей", "autopost_placeholder_missing", "missing"),
        (AutopostKind.DEAL_DONE, "Вещь нашла хозяйку", "autopost_placeholder_missing", "missing"),
        (AutopostKind.DEAL_DONE, "{{city}}: " + "а" * 1100, "autopost_too_long", "length"),
        (AutopostKind.DEAL_DONE, "{{city}}: отдала соседке", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "{{city}}: рядом с домом", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "{{city}} в твоём районе", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "{{city}}: идеальный матч", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "{{city}}: обмен вещами", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "{{city}} — вещь", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "<a href='x'>{{city}}</a>", "autopost_bad_markup", "tags"),
        (AutopostKind.DEAL_DONE, "<b class='x'>{{city}}</b>", "autopost_bad_markup", "tags"),
        # Сырые `&` и `<` Telegram не разбирает (tester L-3, security L-4).
        (AutopostKind.DEAL_DONE, "{{city}}: куртка & шарф", "autopost_bad_markup", "chars"),
        (AutopostKind.DEAL_DONE, "{{city}}: &nbsp;шарф", "autopost_bad_markup", "chars"),
        (AutopostKind.DEAL_DONE, "{{city}}: 1 < 2", "autopost_bad_markup", "chars"),
        (AutopostKind.DEAL_DONE, "{{city}} <3", "autopost_bad_markup", "chars"),
        # Пробелы между словами нормализуются — неразрывный и несколько подряд не спасают.
        (AutopostKind.DEAL_DONE, "{{city}} в твоём\u00a0районе", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "{{city}} в  твоём\n районе", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "{{city}} в твоём&#160;районе", "autopost_banned_word", "words"),
        (AutopostKind.DEAL_DONE, "{{city}} со<b>сед</b>ка", "autopost_banned_word", "words"),
    ],
)
def test_template_checks(kind: AutopostKind, body: str, code: str, detail_key: str) -> None:
    problems = placeholders.check_template(kind, body)
    hit = [p for p in problems if p.code == code]
    assert hit, problems
    assert hit[0].details is not None and detail_key in hit[0].details
    err = hit[0].to_error()
    assert err.status_code == 422


def test_entities_are_allowed_markup() -> None:
    body = "<b>{{city}}</b>: куртка &amp; шарф &lt;3 &quot;да&quot; &#8470;1 &gt;"
    assert placeholders.check_template(AutopostKind.DEAL_DONE, body) == []
    out = placeholders.substitute(body, {"city": "Казань"})
    # Сущности шаблона не экранируются второй раз: шаблон пишется той же разметкой, что и пост.
    assert out == "<b>Казань</b>: куртка &amp; шарф &lt;3 &quot;да&quot; &#8470;1 &gt;"
    assert placeholders.check_post_text(out) == []


@pytest.mark.parametrize(
    "text",
    [
        "Казань &#0; ещё",
        "Казань &#1114112; ещё",  # 0x110000
        "Казань &#9999999; ещё",
        "Казань &#x0; ещё",
        "Казань &#x110000; ещё",
        "Казань &#xD800; ещё",  # суррогат
    ],
)
def test_numeric_entity_out_of_range_is_bad_markup(text: str) -> None:
    hit = [p for p in placeholders.check_post_text(text) if p.code == "autopost_bad_markup"]
    assert hit and hit[0].details is not None and hit[0].details["entities"]


def test_numeric_entities_in_range_are_fine() -> None:
    assert placeholders.check_post_text("Казань &#1; &#x1F600; &#1114111; &#X10FFFF; ок") == []


@pytest.mark.parametrize(
    "text",
    ["<b>Казань", "Казань</i>", "<b><i>Казань</b></i>", "<b>Казань</b></b>", "</b>Казань<b>"],
)
def test_unbalanced_tags_are_bad_markup(text: str) -> None:
    hit = [p for p in placeholders.check_post_text(text) if p.code == "autopost_bad_markup"]
    assert hit and hit[0].details is not None and hit[0].details["unbalanced"] is True
    assert hit[0].to_error().status_code == 422


def test_nested_tags_balanced_ok() -> None:
    assert placeholders.check_post_text("<b><i>Казань</i></b>: <u>вещь</u> <s>ушла</s>") == []
    body = "<b><i>{{city}}</i></b>: вещь нашла хозяйку"
    assert placeholders.check_template(AutopostKind.DEAL_DONE, body) == []


@pytest.mark.parametrize("text", ["Казань &#8212; вещь", "Казань &#x2014; вещь"])
def test_em_dash_entity_is_banned(text: str) -> None:
    hit = [p for p in placeholders.check_post_text(text) if p.code == "autopost_banned_word"]
    assert hit and hit[0].details == {"words": [placeholders.EM_DASH]}
    tpl = [
        p
        for p in placeholders.check_template(AutopostKind.DEAL_DONE, "{{city}} " + text)
        if p.code == "autopost_banned_word"
    ]
    assert tpl


@pytest.mark.parametrize("text", ["Казань & ещё", "Казань <3", "Казань &copy; ещё", "a<br>b"])
def test_post_text_rejects_raw_markup(text: str) -> None:
    hit = [p for p in placeholders.check_post_text(text) if p.code == "autopost_bad_markup"]
    assert hit and hit[0].to_error().status_code == 422


def test_post_text_banned_word_whitespace_normalized() -> None:
    for text in ("в твоём\u00a0районе", "в   твоём районе", "в\tтвоём\nрайоне", "В Твоём  Районе"):
        codes = {p.code for p in placeholders.check_post_text(text)}
        assert "autopost_banned_word" in codes, text


@pytest.mark.parametrize(
    "text",
    [
        "сос​ед",  # zero-width space
        "сос‍ед",  # zero-width joiner
        "со­сед",  # мягкий перенос
        "﻿сосед",  # BOM
        "в твоём‎ районе",  # маркер направления
        "сос&#8203;ед",  # та же невидимка числовой сущностью
        "об​мен",
    ],
)
def test_banned_word_survives_invisible_characters(text: str) -> None:
    """Security L-2: символы категории `Cf` снимаются до поиска запрещённых слов — «сос​ед»
    читается как «сосед» и ловится как «сосед». И в готовом тексте, и в шаблоне."""
    hit = [p for p in placeholders.check_post_text(text) if p.code == "autopost_banned_word"]
    assert hit, text
    tpl = [
        p
        for p in placeholders.check_template(AutopostKind.DEAL_DONE, "{{city}} " + text)
        if p.code == "autopost_banned_word"
    ]
    assert tpl, text
    # Невидимка сама по себе не повод: обычный текст с ней проходит.
    assert placeholders.check_post_text("Казань​, вещь ушла") == []


def test_allowed_markup_and_spaces_in_braces() -> None:
    body = "<b>{{ city }}</b>: <i>вещь</i> нашла новую хозяйку"
    assert placeholders.check_template(AutopostKind.DEAL_DONE, body) == []
    assert placeholders.used(body) == ["city"]


def test_post_text_check_rejects_leftover_placeholder() -> None:
    codes = {p.code for p in placeholders.check_post_text("Казань: {{city}}")}
    assert "autopost_placeholder_unknown" in codes
    assert placeholders.check_post_text("<b>Казань</b>: вещь нашла хозяйку") == []


def test_substitute_escapes_and_capitalizes() -> None:
    body = "Что надеть {{weekday}}? {{items}}.\n{{weather}} <b>{{temps}}</b> & ещё"
    out = placeholders.substitute(
        body,
        {
            "weekday": "в четверг",
            "items": "джемпер <x> & юбка",
            "weather": "облачно",
            "temps": "+9°",
        },
    )
    assert out.startswith("Что надеть в четверг? Джемпер &lt;x&gt; &amp; юбка.\nОблачно")
    assert "<b>+9°</b> &amp; ещё" in out
    assert placeholders.caption_length("<b>а&amp;б</b>") == 3


def test_missing_values_pick_another_template() -> None:
    body = "Ещё одна вещь {{city_in}} поменяла шкаф: {{category}}."
    assert placeholders.missing_values(body, {"city_in": None, "category": "куртка"}) == ["city_in"]


# ── слова и белый список сделки ───────────────────────────────────────────────────────────────


def test_city_forms_cover_all_cities() -> None:
    assert set(wording.CITY_FORMS) == set(CITY_CENTERS)
    assert wording.city_in("Казань") == "в Казани"
    assert wording.city_from("Нижний Новгород") == "из Нижнего Новгорода"
    assert wording.city_in("Владивосток") == "во Владивостоке"
    assert wording.city_in("Урюпинск") is None


@pytest.mark.parametrize(
    ("days", "text"),
    [
        (0, "в тот же день"),
        (1, "за 1 день"),
        (3, "за 3 дня"),
        (5, "за 5 дней"),
        (11, "за 11 дней"),
        (21, "за 21 день"),
    ],
)
def test_days_text(days: int, text: str) -> None:
    assert wording.days_text(days) == text


def test_temps_and_weather_words() -> None:
    assert (
        wording.temps_line({"msk": 9, "kzn": -3, "spb": 0}) == "Москва +9° · Казань −3° · Питер 0°"
    )
    assert wording.temps_line({"msk": None, "kzn": 7, "spb": None}) == "Казань +7°"
    assert wording.weather_word(["clouds", "rain", "clouds"]) == "облачно"
    assert wording.weather_word(["clear", "rain", "snow"]) == "снег"  # равенство → заметнее
    # Владелец 10.10: «пишет облачно, а в Казани ясно» — погода по городам, когда она разная.
    mixed = {"msk": "clouds", "kzn": "clear", "spb": "clouds"}
    assert wording.weather_phrase(mixed) == "в Москве и Питере облачно, в Казани ясно"
    assert wording.weather_phrase({"msk": "rain", "kzn": "clear", "spb": "clouds"}) == (
        "в Москве дождь, в Казани ясно, в Питере облачно"
    )
    assert wording.weather_phrase({"msk": "clouds", "spb": "clouds"}) == "облачно"
    assert wording.split_weather({"msk": "clouds", "kzn": "clouds"}) is None
    assert wording.temps_line({"msk": 5, "kzn": 15, "spb": 6}, wording.split_weather(mixed)) == (
        "Москва +5° облачно · Казань +15° ясно · Питер +6° облачно"
    )
    vals = look_values({"msk": 5, "kzn": 15, "spb": 6}, mixed, ["футболка"], date(2026, 10, 10))
    assert vals["weather"] == "в Москве и Питере облачно, в Казани ясно"
    assert vals["meta"] == "в субботу · Москва +5° облачно · Казань +15° ясно · Питер +6° облачно"
    same = look_values(
        {"msk": 5, "kzn": 6}, {"msk": "rain", "kzn": "rain"}, ["футболка"], date(2026, 10, 10)
    )
    assert (
        same["weather"] == "дождь" and same["meta"] == "в субботу · Москва +5° · Казань +6° · дождь"
    )
    assert wording.product_word("Джемпер флисовый", "TOPS_SWEATERS") == "джемпер"
    assert wording.product_word("ZARINA basic", "BOTTOMS_SKIRTS") == "юбка"  # бренд не попадает


def test_deal_values_are_whitelisted() -> None:
    """Данные поста о сделке — только ключи реестра `deal_done`. Ни имени, ни названия вещи, ни
    района: функция физически не принимает их на вход, а тест держит выход."""
    vals = deal_values(
        city="Казань",
        category_key="OUTERWEAR_JACKETS",
        activated_at=datetime(2026, 10, 3, 9, tzinfo=UTC),
        settled_at=datetime(2026, 10, 6, 15, tzinfo=UTC),
    )
    assert set(vals) <= placeholders.names(AutopostKind.DEAL_DONE)
    # Дня недели у сделки нет (security L-3): юр-тексты его не перечисляют.
    assert set(placeholders.names(AutopostKind.DEAL_DONE)) == {
        "city",
        "city_in",
        "city_from",
        "category",
        "days_text",
    }
    assert set(vals) == placeholders.names(AutopostKind.DEAL_DONE)
    assert vals["city"] == "Казань" and vals["category"] == "куртка"
    assert vals["days_text"] == "за 3 дня"
    assert "weekday" not in geometry.TEXT_KEYS[AutopostKind.DEAL_DONE]
    problems = placeholders.check_template(AutopostKind.DEAL_DONE, "{{city}} {{weekday}}")
    assert [p.code for p in problems] == ["autopost_placeholder_unknown"]


def test_look_values_cover_registry() -> None:
    vals = look_values(
        {"msk": 9, "kzn": 7, "spb": 8}, ["clouds"], ["джемпер", "юбка"], date(2026, 10, 9)
    )
    assert set(vals) == placeholders.names(AutopostKind.DAILY_LOOK)
    assert vals["items"] == "джемпер и юбка" and vals["date"] == "9 октября"
    assert vals["mood"] is None  # §13.4: без стилиста настроения нет


def _daily_templates() -> list[AutopostTextTemplate]:
    return [
        AutopostTextTemplate(id=i, kind=k, name=n, body=b)
        for i, (k, n, b) in enumerate(_seeds(), 1)
        if k == "daily_look"
    ]


def test_daily_look_templates_without_temps_pass_checks() -> None:
    """Владелец 10.10: температуры есть на постере, в подписи `{{temps}}` не обязателен; кнопка
    под постом «Примерить образ». Шаблоны по образцу его правленого поста он заводит в CRM сам."""
    bodies = (
        "Доброе утро 🤍\n{{mood}}.\n\nОбраз дня: {{items}}.",
        "Что надеть {{weekday}}: {{items}}.\n{{mood}}.",
        "{{mood}}.\n\nВ образе: {{items}}.",
        "Образ дня 🤍 {{items}}.\n\n{{mood}}.",
    )
    vals = {
        "mood": "прохладно с утра, поэтому бомбер",
        "items": "блузка и кеды",
        "weekday": "в субботу",
    }
    for body in bodies:
        assert placeholders.check_template(AutopostKind.DAILY_LOOK, body) == [], body
    assert placeholders.substitute(bodies[0], vals).startswith(
        "Доброе утро 🤍\nПрохладно с утра, поэтому бомбер.\n"
    )
    assert links.LOOK_BUTTON == "Примерить образ"


def test_pick_text_skips_mood_templates_without_mood() -> None:
    """§13.4: сид — шаблоны 2 и 5 начинаются с `{{mood}}`; без настроения (образ по правилам)
    они не берутся, даже если стоят первыми в очереди; с настроением — берутся и ставят фразу
    первой строкой с заглавной."""
    templates = _daily_templates()
    with_mood_bodies = [t.body for t in templates if "{{mood}}" in t.body]
    assert len(with_mood_bodies) == 2 and all(b.startswith("{{mood}}\n") for b in with_mood_bodies)
    temps = {"msk": 9, "kzn": 7, "spb": 8}
    plain = look_values(temps, ["clouds"], ["джемпер", "юбка"], date(2026, 10, 9))
    for t in templates:
        assert (_pick_text([t], plain) is None) == ("{{mood}}" in t.body), t.name
    styled = look_values(
        temps, ["clouds"], ["джемпер", "юбка"], date(2026, 10, 9), mood="сегодня хочется тепла"
    )
    t2 = next(t for t in templates if t.body.startswith("{{mood}}"))
    picked = _pick_text([t2], styled)
    assert picked is not None and picked[1].startswith("Сегодня хочется тепла\n")
    assert placeholders.check_post_text(picked[1]) == []


# ── стилист (§13): состав входа, запрос, проверка ответа ──────────────────────────────────────


def _sp(pid: int, store: int, cat: str, title: str, **kw: Any) -> ShopProduct:
    kw.setdefault("attrs", {})
    return ShopProduct(id=pid, store_id=store, category_key=cat, title=title, **kw)


def _stylist_pool() -> dict[int, tuple[ShopProduct, str]]:
    return {
        1: (
            _sp(
                1,
                10,
                "TOPS_SWEATERS",
                "Джемпер ZARINA basic",
                vendor="ZARINA",
                attrs={"color": "Бежевый", "materials": ["шерсть", "акрил"]},
            ),
            "TOPS",
        ),
        2: (
            _sp(2, 20, "BOTTOMS_SKIRTS", "Юбка миди Love Republic", vendor="Love Republic"),
            "BOTTOMS",
        ),
        3: (
            _sp(
                3,
                30,
                "FOOTWEAR_BOOTS",
                "Ботильоны кожаные Магазин Три",
                # Свободный текст фида с брендом внутри (security L-3): латиница вырезается так
                # же, как из названия; чисто латинский материал выпадает целиком.
                attrs={
                    "color": "Чёрный Love Republic",
                    "materials": ["кожа Premium", "polyester", "текстиль", "замша"],
                },
            ),
            "FOOTWEAR",
        ),
        4: (_sp(4, 30, "FOOTWEAR_SANDALS", "Босоножки"), "FOOTWEAR"),
        5: (_sp(5, 10, "BOTTOMS_SKIRTS", "Юбка карандаш"), "BOTTOMS"),
        6: (_sp(6, 40, "DRESSES_DRESSES", "Платье миди"), "DRESSES"),
        7: (_sp(7, 50, "OUTERWEAR_JACKETS", "Куртка стёганая"), "OUTERWEAR"),
    }


_STORE_NAMES = {
    10: ("Zarina", "ZARINA"),
    20: ("Love Republic", "LOVE REPUBLIC"),
    30: ("Магазин Три", "Магазин Три"),
    40: ("Four", "FOUR"),
    50: ("Five", "FIVE"),
}
_COLD = Conditions(t_ref=9.0)


def test_stylist_payload_is_product_only() -> None:
    """License 07.10: модели уходят ТОЛЬКО поля товара и погода. Закрытый список ключей — новое
    поле добавляется только вместе с этим тестом. Ни магазинов (именем), ни брендов, ни
    пользовательских полей; магазин — анонимный номер группы."""
    pool = _stylist_pool()
    feats = {
        1: ShopProductFeatures(
            product_id=1, store_id=10, color_primary="BEIGE", print="SOLID", material_look="KNIT"
        ),
        2: ShopProductFeatures(product_id=2, store_id=20, feed_color="RED", text_length="MIDI"),
    }
    cands = stylist.candidates(pool, _COLD, features=feats, store_names=_STORE_NAMES)
    assert [c.id for c in cands] == [1, 2, 3, 5, 6, 7]  # босоножки отсеял сезон (+9°)
    weather = stylist.Weather(
        day=date(2026, 10, 9),
        feels_like={"msk": 9, "kzn": 7, "spb": 8},
        word="облачно",
        rain=False,
        snow=False,
    )
    payload = stylist.build_payload(cands, weather, n=3)
    assert set(payload) == {"date", "weather", "rules", "avoid_moods", "items"}
    assert payload["avoid_moods"] == []
    # Прошлые фразы настроения уходят модели списком, не длиннее потолка (владелец 08.10:
    # «один и тот же mood»); порядок как дали (свежие первыми).
    recent = [f"Фраза номер {i}" for i in range(20)]
    assert (
        stylist.build_payload(cands, weather, n=3, recent_moods=recent)["avoid_moods"]
        == (recent[: stylist.RECENT_MOODS_MAX])
    )
    assert "avoid_moods" in stylist.SYSTEM_PROMPT
    # Владелец 12.10: mood — тёплый мини-комплимент про неё в образе, не про погоду; примеры
    # проходят серверный линт и сито неба.
    assert "мини-комплимент" in stylist.SYSTEM_PROMPT and "олицетворений" in stylist.SYSTEM_PROMPT
    assert "ни слова о погоде" in stylist.SYSTEM_PROMPT
    for good in (
        "В этом жакете ты выглядишь собранно и легко",
        "Бордовый тебе к лицу, носи его смело",
        "Выглядишь дорого и совсем без усилий",
    ):
        assert good in stylist.SYSTEM_PROMPT and stylist.mood_problem(good) is None
        assert not stylist.mood_mentions_sky(good)
    assert set(payload["weather"]) == {"feels_like_c", "word", "rain", "snow"}
    # Погода в городах разная — стилист видит слово у каждого города.
    split = stylist.Weather.build(
        day=weather.day,
        temps={"msk": 5, "kzn": 15, "spb": 6},
        conditions={"msk": "clouds", "kzn": "clear", "spb": "clouds"},
        c=_COLD,
    )
    assert split.payload()["word_by_city"] == {
        "Москва": "облачно",
        "Казань": "ясно",
        "Питер": "облачно",
    }
    assert payload["weather"]["feels_like_c"] == {"Москва": 9, "Казань": 7, "Питер": 8}
    assert payload["rules"]["n"] == 3 and payload["rules"]["one_item_per_store_group"] is True
    # §17.1: посадка, стили, вид материала и тепло — только непустые (у вещи 1 есть вид
    # материала, у остальных признаков нет — и ключей нет).
    assert {k for it in payload["items"] for k in it} == {
        "id",
        "slot",
        "store_group",
        "category",
        "title",
        "color",
        "materials",
        "print",
        "silhouette",
        "length",
        "material_look",
    }
    assert "trends" not in payload and "recent_accents" not in payload
    raw = json.dumps(payload, ensure_ascii=False).lower()
    for word in (
        "zarina",
        "love republic",
        "магазин",
        "user",
        "phone",
        "moder",
        "owner",
        "favorite",
        "subid",
        "store_id",
        "store_name",
        "vendor",
    ):
        assert word not in raw, word
    by_id = {it["id"]: it for it in payload["items"]}
    assert by_id[1]["title"] == "Джемпер" and by_id[1]["category"] == "джемпер"
    assert by_id[1]["color"] == "beige" and by_id[1]["print"] == "solid"
    assert by_id[1]["materials"] == ["шерсть", "акрил"]
    assert by_id[1]["material_look"] == "knit" and "material_look" not in by_id[2]
    assert by_id[2]["title"] == "Юбка миди" and by_id[2]["color"] == "red"
    assert by_id[2]["length"] == "midi" and by_id[2]["materials"] == []
    assert by_id[3]["title"] == "Ботильоны кожаные"
    # `attrs.color` / `attrs.materials` — через ту же чистку от латиницы, что название (L-3):
    # бренд из цвета вырезан, чисто латинский материал выпал, остальные — до трёх.
    assert by_id[3]["color"] == "чёрный"
    assert by_id[3]["materials"] == ["кожа", "текстиль", "замша"]
    assert by_id[1]["store_group"] == by_id[5]["store_group"] != by_id[2]["store_group"]
    assert by_id[7]["slot"] == "OUTERWEAR" and by_id[6]["slot"] == "DRESS"
    # Запрос воспроизводим: тот же вход — тот же текст сообщения (кэш и отладка).
    a = stylist.build_request("claude-opus-5-5", payload, max_tokens=3000)["messages"][0]
    b = stylist.build_request("claude-opus-5-5", payload, max_tokens=3000)["messages"][0]
    assert a["content"] == b["content"]


@pytest.mark.parametrize(
    ("title", "drop", "want"),
    [
        ("Джемпер ZARINA basic", ("ZARINA",), "Джемпер"),
        ("Ботильоны кожаные Магазин Три", ("Магазин Три",), "Ботильоны кожаные"),
        ("O'STIN куртка-парка", ("O'STIN",), "куртка-парка"),
        ("  ,Юбка миди - ", (), "Юбка миди"),
        ("ZARINA basic", ("ZARINA",), ""),
        (None, (), ""),
        # Обратные кавычки и переводы строк не доходят до JSON-блока промпта (security §16 L-4).
        ("Платье ```\nмакси", (), "Платье макси"),
    ],
)
def test_stylist_clean_title(title: str | None, drop: tuple[str, ...], want: str) -> None:
    assert stylist.clean_title(title, drop=drop) == want


def test_stylist_request_shape() -> None:
    """Инструмент со `strict`-схемой, `tool_choice: auto` (принудительный `tool`/`any` у
    claude-opus-5-5 отвечает 400), запрещённые слова промпта — из реестра линта, `max_tokens` —
    из настройки (tester L-2: потолок хвоста счёта, по умолчанию 3000 ≈ $0,06 в худшем случае)."""
    assert Settings.model_fields["autopost_stylist_max_tokens"].default == 3000
    body = stylist.build_request("claude-opus-5-5", {"items": []}, max_tokens=3000)
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 3000
    assert set(body) == {"model", "max_tokens", "system", "tools", "tool_choice", "messages"}
    # Промпт без длинного тире (tester L-1): линт фразы его не пропускает, а промпт с тире
    # подсказывал бы модели ровно этот знак.
    assert placeholders.EM_DASH not in stylist.SYSTEM_PROMPT
    assert placeholders.EM_DASH not in body["system"]
    assert placeholders.EM_DASH not in json.dumps(stylist.TOOL, ensure_ascii=False)
    (tool,) = body["tools"]
    assert tool["name"] == "compose_look" and tool["strict"] is True
    schema = tool["input_schema"]
    assert schema["additionalProperties"] is False and set(schema["required"]) == {
        "items",
        "mood",
        "why",
        "accents",
    }
    assert schema["properties"]["items"]["items"]["properties"]["slot"]["enum"] == list(
        stylist.SLOT_NAMES
    )
    assert body["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert "compose_look" in body["system"] and "8 слов" in body["system"]
    for w in placeholders.BANNED_WORDS:
        assert f"«{w}»" in body["system"]
    assert body["messages"] == [{"role": "user", "content": '{"items": []}'}]
    # Чужих навыков и ссылок в промпте нет: он написан под эту задачу.
    assert "skill" not in body["system"].lower() and "http" not in body["system"].lower()


def _answer(
    ids: list[int], mood: str = "Сегодня хочется тепла и уюта", why: str = "спокойные тона"
) -> dict[str, Any]:
    pool = _stylist_pool()
    return {
        "items": [
            {"id": i, "slot": GROUP_TO_SLOT[pool[i][1]].value if i in pool else "FOOTWEAR"}
            for i in ids
        ],
        "mood": mood,
        "why": why,
    }


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (_answer([1, 2, 3]), None),
        (_answer([6, 7, 3]), None),  # платье + верхняя одежда + обувь
        (_answer([1, 2, 99]), "unknown_id"),
        (_answer([1, 2]), "n_mismatch"),
        (_answer([1, 1, 3]), "duplicate_id"),
        (_answer([1, 5, 3]), "duplicate_store"),
        (_answer([1, 2, 4]), "season"),  # босоножки в +9°
        (_answer([6, 2, 3]), "dress_with_separates"),
        (_answer([1, 7, 3]), "no_base"),  # верх без низа
        (_answer([1, 2, 3], mood="Сегодня тепло где-то рядом"), "mood_banned_word"),
        (_answer([1, 2, 3], mood="Сегодня тепло и уютно — почти"), "mood_banned_word"),
        (
            _answer([1, 2, 3], mood="Раз два три четыре пять шесть семь восемь девять"),
            "mood_too_long",
        ),
        (_answer([1, 2, 3], mood="Сегодня тепло!"), "mood_exclamation"),
        (_answer([1, 2, 3], mood="   "), "mood_empty"),
        (_answer([1, 2, 3], mood="Сегодня <br> тепло"), "mood_bad_markup"),
        ({**_answer([1, 2, 3]), "mood": 7}, "mood_bad_shape"),
        ({**_answer([1, 2, 3]), "items": "нет"}, "bad_shape"),
        (
            {
                "items": [
                    {"id": 1, "slot": "BOTTOM"},
                    {"id": 2, "slot": "BOTTOM"},
                    {"id": 3, "slot": "FOOTWEAR"},
                ],
                "mood": "x",
                "why": "",
            },
            "slot_mismatch",
        ),
    ],
)
def test_stylist_validate(answer: dict[str, Any], reason: str | None) -> None:
    out = stylist.validate(answer, pool=_stylist_pool(), c=_COLD, n=3)
    if reason is None:
        assert isinstance(out, stylist.Validated)
        assert [p.id for _s, p in out.members] == [it["id"] for it in answer["items"]]
        assert out.mood == "Сегодня хочется тепла и уюта" and out.why == "спокойные тона"
    else:
        assert out == reason


@pytest.mark.parametrize(
    ("mood", "reason"),
    [
        ("Сегодня чувствуем себя раскрепощённо", None),
        ("Сегодня хочется тепла, пледа и какао", None),
        ("Тёплый день, без спешки", None),  # запятая — не повод
        ("Тёплый день 9 октября", "mood_bad_chars"),  # цифры: телефон в Telegram станет ссылкой
        ("Загляни на пример.рф", "mood_bad_chars"),  # кириллический домен тоже линкуется
        ("Загляни на t.me/xyz сегодня", "mood_bad_chars"),
        ("Сегодня настроение #уют", "mood_bad_chars"),
        ("Пиши нам @swap", "mood_bad_chars"),
        ("Сегодня_тепло_и_уютно", "mood_bad_chars"),
        ("Образ дня на сайт.рф/образ", "mood_bad_chars"),
        ("Смотри на www.сайт.рф", "mood_bad_chars"),
        ("Сегодня тепло, как в Zara", "mood_bad_chars"),
        ("{{items}} сегодня особенно к лицу", "mood_placeholder_unknown"),
        ("Сегодня тепло!", "mood_exclamation"),
        ("Сегодня тепло где-то рядом", "mood_banned_word"),
        ("", "mood_empty"),
    ],
)
def test_mood_problem(mood: str, reason: str | None) -> None:
    """Линт фразы настроения (security M-1): по спеке она русская — латиница, `@`, `#`, `/`,
    `_`, схема URL, `www.` и домен в ней не нужны; так модель не протащит в канал ссылку или
    ник. Плейсхолдер в фразе — свой код (из линта подписи)."""
    assert stylist.mood_problem(mood) == reason


def test_stylist_validate_normalizes_text() -> None:
    answer = _answer([1, 2, 3], mood="  сегодня\n хочется   тепла ", why=" x " * 200)
    out = stylist.validate(answer, pool=_stylist_pool(), c=_COLD, n=3)
    assert isinstance(out, stylist.Validated)
    assert out.mood == "сегодня хочется тепла"
    assert out.why is not None and len(out.why) <= stylist.WHY_MAX_CHARS
    no_why = stylist.validate({**_answer([1, 2, 3]), "why": ""}, pool=_stylist_pool(), c=_COLD, n=3)
    assert isinstance(no_why, stylist.Validated) and no_why.why is None


def test_stylist_mood_sky_words_dropped_when_weather_differs() -> None:
    """Владелец 10.10: «mood говорит про дождь в Москве, когда в Казани ясно». При разной погоде
    в городах фраза про небо и осадки отбрасывается мягко: вещи стилиста остаются, mood None;
    при одинаковой погоде та же фраза проходит; «прохладно» не ловится."""
    sky = _answer([1, 2, 3], mood="Дождь с утра, поэтому закрытые сапоги")
    out = stylist.validate(sky, pool=_stylist_pool(), c=_COLD, n=3, weather_split=True)
    assert isinstance(out, stylist.Validated) and out.mood is None and len(out.members) == 3
    same = stylist.validate(sky, pool=_stylist_pool(), c=_COLD, n=3)
    assert isinstance(same, stylist.Validated) and same.mood is not None
    cool = _answer([1, 2, 3], mood="Прохладно с утра, поэтому тёплый бомбер к юбке")
    kept = stylist.validate(cool, pool=_stylist_pool(), c=_COLD, n=3, weather_split=True)
    assert isinstance(kept, stylist.Validated) and kept.mood is not None
    assert stylist.mood_mentions_sky("Ясно и солнечно") and not stylist.mood_mentions_sky("Сырный")
    # Гайд — ориентир вкуса, не справка (владелец 10.10: «выходит не очень модно»).
    assert "главный ориентир вкуса" in stylist.system_prompt("Бордо и замша")
    assert "главный ориентир" not in stylist.system_prompt(None)


def test_stylist_parse_response_and_usage() -> None:
    ok = {
        "stop_reason": "tool_use",
        "content": [
            {"type": "text", "text": "Собираю."},
            {"type": "tool_use", "id": "t1", "name": "compose_look", "input": {"items": []}},
        ],
        "usage": {"input_tokens": 10, "output_tokens": 2},
    }
    assert stylist.parse_response(ok) == {"items": []}
    assert stylist.usage_of(ok) == stylist.Usage(10, 2)
    assert stylist.usage_of({}) is None
    # Кривой `usage` не роняет годный ответ: расхода не будет, образ — будет.
    assert stylist.usage_of({"usage": {"input_tokens": "много"}}) is None
    assert stylist.usage_of({"usage": {"input_tokens": -5, "output_tokens": None}}) == (
        stylist.Usage(0, 0)
    )
    with pytest.raises(stylist.StylistError) as e1:
        stylist.parse_response({"stop_reason": "refusal", "content": []})
    assert e1.value.reason == "refusal"
    with pytest.raises(stylist.StylistError) as e2:
        stylist.parse_response(
            {"stop_reason": "end_turn", "content": [{"type": "text", "text": "нет"}]}
        )
    assert e2.value.reason == "no_tool_use"
    outcome = stylist.StylistOutcome("m", False, "refusal")
    assert outcome.as_data() == {"model": "m", "ok": False, "reason": "refusal", "why": None}


# ── стилист: `pick_look` не бросает (tester M-1, security L-1) ────────────────────────────────


_WEATHER = stylist.Weather(
    day=date(2026, 10, 9),
    feels_like={"msk": 9, "kzn": 7, "spb": 8},
    word="облачно",
    rain=False,
    snow=False,
)


def _stylist_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    s = get_settings()
    monkeypatch.setattr(s, "autopost_stylist_enabled", True)
    monkeypatch.setattr(s, "neuro_api_key", "k")
    monkeypatch.setattr(s, "autopost_stylist_model", "claude-opus-5-5")
    monkeypatch.setattr(stylist, "sleep", _no_sleep)
    return s


async def _no_sleep(_s: float) -> None:
    return None


def _fake_llm(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def _h(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return handler(req)  # type: ignore[no-any-return]

    monkeypatch.setattr(
        stylist,
        "client_factory",
        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(_h), timeout=timeout),
    )
    return seen


async def _pick(s: Settings) -> stylist.StylistOutcome:
    # Клиент Valkey потолка подменён целиком (`take_autopost_stylist_call`), объект не трогается.
    return await stylist.pick_look(
        cast(Redis, object()),
        s,
        pool=_stylist_pool(),
        c=_COLD,
        n=3,
        weather=_WEATHER,
        features={},
        store_names=_STORE_NAMES,
    )


@pytest.mark.asyncio
async def test_pick_look_cap_unavailable_when_valkey_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """Valkey лёг → `cap_unavailable`, платного запроса нет: лучше образ по правилам, чем счёт
    без учёта."""
    s = _stylist_settings(monkeypatch)

    async def _down(_redis: Any, _s: Any) -> bool:
        raise RedisError("connection refused")

    monkeypatch.setattr(stylist, "take_autopost_stylist_call", _down)
    seen = _fake_llm(monkeypatch, lambda _r: httpx.Response(500))
    out = await _pick(s)
    assert out == stylist.StylistOutcome("claude-opus-5-5", False, "cap_unavailable")
    assert seen == []


@pytest.mark.asyncio
async def test_pick_look_decoding_error_is_bad_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ответ пришёл, но не читается (`httpx.DecodingError` — не `TransportError`): без повтора,
    `bad_response:<класс>`, потолок списан, расхода нет."""
    s = _stylist_settings(monkeypatch)
    taken = {"n": 0}

    async def _take(_redis: Any, _s: Any) -> bool:
        taken["n"] += 1
        return True

    monkeypatch.setattr(stylist, "take_autopost_stylist_call", _take)

    def _broken(req: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("bad gzip", request=req)

    seen = _fake_llm(monkeypatch, _broken)
    out = await _pick(s)
    assert out.ok is False and out.reason == "bad_response:DecodingError"
    assert out.usage is None and len(seen) == 1 and taken["n"] == 1


@pytest.mark.asyncio
async def test_pick_look_swallows_unexpected_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    """Исключение без своего кода (клиент не собрался: кривой адрес прокси) → `exception`,
    потолок уже списан (вызов не состоялся, но и запроса не было)."""
    s = _stylist_settings(monkeypatch)

    async def _take(_redis: Any, _s: Any) -> bool:
        return True

    monkeypatch.setattr(stylist, "take_autopost_stylist_call", _take)

    def _no_client(_timeout: float) -> httpx.AsyncClient:
        raise ValueError("bad proxy url")

    monkeypatch.setattr(stylist, "client_factory", _no_client)
    out = await _pick(s)
    assert out == stylist.StylistOutcome("claude-opus-5-5", False, stylist.REASON_EXCEPTION)
    assert out.reason == "exception"
    # И исключение из разбора ответа тоже не наружу: `content` не список.
    monkeypatch.setattr(stylist, "sleep", _no_sleep)
    _fake_llm(
        monkeypatch,
        lambda _r: httpx.Response(
            200, json={"stop_reason": "tool_use", "content": 5, "usage": {"input_tokens": 1}}
        ),
    )
    out2 = await _pick(s)
    assert out2.ok is False and out2.reason == "exception"


# ── геометрия и рендер ────────────────────────────────────────────────────────────────────────


def _jpeg(color: tuple[int, int, int], size: tuple[int, int] = (300, 400)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


#: Слоты снятого `look-3` (07.10) — шаблон со слотами для проверки прежнего пути рендера (§14:
#: `look-2/3/4` из `assets/` убраны, в базе их гасит `is_active`).
LEGACY_SLOTS = [(60, 282, 470, 740), (550, 282, 470, 360), (550, 662, 470, 360)]


def legacy_geometry(n: int = 3) -> dict[str, Any]:
    """Геометрия образа со слотами на `n` вещей поверх подложки `look-scene`."""
    geo = json.loads((ASSETS / "look-scene.json").read_text())
    geo.pop("scene")
    geo["layouts"] = {
        str(n): [
            {"x": x, "y": y, "w": w, "h": h, "radius": 28, "fit": "contain", "bg": "#FFFFFF"}
            for x, y, w, h in LEGACY_SLOTS[:n]
        ]
    }
    return geo


def test_shipped_creatives_are_valid() -> None:
    """Шаблоны из `scripts/autopost_make_templates.py`: холст у образа (число вещей к шаблону не
    привязано, §14), одна раскладка у сделки."""
    for key, kind, counts in (
        ("look-scene", AutopostKind.DAILY_LOOK, []),
        ("deal-1", AutopostKind.DEAL_DONE, [1]),
    ):
        geo = json.loads((ASSETS / f"{key}.json").read_text())
        assert geometry.validate(geo) == kind
        assert geometry.layout_counts(geo) == counts
        assert (ASSETS / f"{key}.png").exists() and (ASSETS / f"{key}.mask.png").exists()
    scene_geo = json.loads((ASSETS / "look-scene.json").read_text())
    assert geometry.is_scene(scene_geo)
    assert geometry.scene_rect(scene_geo) == (240, 262, 600, 900)  # вертикальный 2:3 по центру
    assert geometry.validate(legacy_geometry(3)) == AutopostKind.DAILY_LOOK
    assert geometry.layout_counts(legacy_geometry(3)) == [3]


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (lambda g: g["layouts"].clear(), "раскладка"),
        (lambda g: g["texts"][0].update(font="comic-sans"), "шрифт"),
        (lambda g: g["texts"][0].update(key="price"), "ключ"),
        (lambda g: g["layouts"]["3"][0].update(x=900), "вне холста"),
        (lambda g: g.update(canvas=[1080, 1080]), "canvas"),
    ],
)
def test_geometry_validation(mutate: Any, fragment: str) -> None:
    geo = legacy_geometry(3)
    mutate(geo)
    with pytest.raises(geometry.GeometryError, match=fragment):
        geometry.validate(geo)


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (lambda g: g["scene"].update(x=600), "вне холста"),
        (lambda g: g["scene"].update(radius=-1), "radius"),
        (lambda g: g["scene"].update(bg="white"), "bg"),
        (lambda g: g.update(layouts={"3": []}), "вместе"),
        (lambda g: g.update(kind="deal_done", texts=[]), "образа дня"),
        (lambda g: g.update(scene=[1, 2]), "объект"),
    ],
)
def test_scene_geometry_validation(mutate: Any, fragment: str) -> None:
    geo = json.loads((ASSETS / "look-scene.json").read_text())
    mutate(geo)
    with pytest.raises(geometry.GeometryError, match=fragment):
        geometry.validate(geo)


def test_render_is_deterministic_and_jpeg() -> None:
    """Прежний путь со слотами (`layouts`) рендерится как раньше."""
    geo = legacy_geometry(3)
    png = (ASSETS / "look-scene.png").read_bytes()
    photos = [_jpeg((200, 10, 10)), _jpeg((10, 200, 10), (800, 300)), _jpeg((10, 10, 200))]
    texts = {
        "temps": "Москва +9° · Казань +7° · Питер +8°",
        "items": "джемпер, юбка и ботильоны " * 5,
    }
    a = render.render(png, geo, photos, texts)
    b = render.render(png, geo, photos, texts)
    assert a == b
    assert len(a) <= render.MAX_BYTES
    with Image.open(io.BytesIO(a)) as im:
        assert im.format == "JPEG" and im.size == (1080, 1350)
        # Фото легло в первый слот: центр слота красный.
        r, g, bl = im.convert("RGB").getpixel((60 + 235, 282 + 370))  # type: ignore[misc]
        assert r > 150 and g < 80 and bl < 80
    with pytest.raises(render.RenderError):
        render.render(png, geo, photos[:2], texts)  # раскладки под 2 нет
    with pytest.raises(render.RenderError, match="сцена"):
        render.render(png, json.loads((ASSETS / "look-scene.json").read_text()), [], texts)


# ── сцена (§14.2) ─────────────────────────────────────────────────────────────────────────────

SCENE_W, SCENE_H = 600, 900


def _rgba(color: tuple[int, int, int], size: tuple[int, int] = (200, 300), pad: int = 40) -> bytes:
    """Вырезка: цветной прямоугольник с прозрачными полями `pad`."""
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    im.paste((*color, 255), (pad, pad, size[0] - pad, size[1] - pad))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _by_pid(placed: list[scene.Placement]) -> dict[int, scene.Placement]:
    return {p.product_id: p for p in placed}


def test_auto_layout_is_deterministic_and_follows_stage_rules() -> None:
    members: list[scene.Member] = [
        (1, "TOP", 800, 1000),
        (2, "BOTTOM", 700, 1000),
        (3, "OUTERWEAR", 800, 1100),
        (4, "FOOTWEAR", 1000, 600),
    ]
    a = scene.auto_layout(members, SCENE_W, SCENE_H)
    assert a == scene.auto_layout(members, SCENE_W, SCENE_H)
    assert [p.product_id for p in a] == [1, 2, 3, 4]
    by = _by_pid(a)
    top, bottom, outer, foot = by[1], by[2], by[3], by[4]
    # Колонна: верх над низом, оба у центра по горизонтали, с наклонами −4° / +2.5°.
    assert top.cy < bottom.cy and abs(top.cx - SCENE_W / 2) < 60 and abs(bottom.cx - 300) < 60
    assert (top.deg, bottom.deg) == (-4.0, 2.5)
    # Верх и низ перекрываются (низ заезжает под подол): высота колонны меньше суммы ростов.
    assert bottom.y < top.y + top.h
    # Верхняя одежда выглядывает справа (её правый край правее колонны), под всеми, −6°.
    assert outer.x + outer.w > max(top.x + top.w, bottom.x + bottom.w) and outer.deg == -6.0
    assert outer.z == scene.Z_OUTER < bottom.z == scene.Z_BOTTOM < top.z == scene.Z_TOP
    # Обувь — правый нижний угол, −9°, на «земле», мельче вещей колонны.
    assert foot.cx > SCENE_W * 0.6 and foot.cy > SCENE_H * 0.6 and foot.deg == -9.0
    assert foot.z == scene.Z_GROUND and foot.w < top.w
    # Ничего не вылезло за холст.
    for p in a:
        assert 0 <= p.x and p.x + p.w <= SCENE_W and 0 <= p.y and p.y + p.h <= SCENE_H
    # Кадр вписан целиком с сохранением пропорций: 800×1000 → бокс по высоте.
    assert top.w / top.h == pytest.approx(0.8, abs=0.01)

    # Платье: колонна TOP → DRESS → BOTTOM, платье крупнее и поверх всех, наклоны −6/−2/+5.
    with_dress = _by_pid(
        scene.auto_layout(
            [(1, "TOP", 800, 1000), (5, "DRESS", 600, 1000), (2, "BOTTOM", 700, 1000)],
            SCENE_W,
            SCENE_H,
        )
    )
    assert with_dress[5].z == scene.Z_DRESS > with_dress[1].z
    assert with_dress[5].h > with_dress[1].h
    assert (with_dress[1].deg, with_dress[5].deg, with_dress[2].deg) == (-6.0, -2.0, 5.0)
    assert with_dress[1].cy < with_dress[5].cy < with_dress[2].cy

    # Сумка и аксессуар — по углам, ±12°, мельче обуви.
    small = _by_pid(
        scene.auto_layout(
            [
                (1, "TOP", 1, 1),
                (2, "BOTTOM", 1, 1),
                (6, "BAG", 500, 500),
                (7, "ACCESSORY", 500, 500),
            ],
            SCENE_W,
            SCENE_H,
        )
    )
    assert small[6].deg == -12.0 and small[6].cx < 150 and small[6].cy < 150  # левый верх
    assert small[7].deg == 12.0 and small[7].cx > 450 and small[7].cy < 150  # правый верх
    assert small[6].w < foot.w
    # Одна верхняя одежда без колонны — сама колонна, по центру.
    alone = scene.auto_layout([(3, "OUTERWEAR", 1, 1)], SCENE_W, SCENE_H)[0]
    assert abs(alone.cx - 300) < 1 and alone.deg == -6.0
    # Вторая вещь того же слота не теряется — ложится мелочью.
    assert len(scene.auto_layout([(1, "TOP", 1, 1), (8, "TOP", 1, 1)], SCENE_W, SCENE_H)) == 2


def test_auto_layout_small_corners_repeat_occupancy_on_wrap() -> None:
    """Пятая и дальше мелочь идёт по кругу углов лесенкой; угол, занятый верхней одеждой (второй)
    или обувью (четвёртый), сдвинут на КАЖДОМ витке, а не только на первом."""
    k = min(SCENE_W / scene.BASE_W, SCENE_H / scene.BASE_H)
    members: list[scene.Member] = [
        (1, "TOP", 1, 1),
        (2, "BOTTOM", 1, 1),
        (3, "OUTERWEAR", 1, 1),
        (4, "FOOTWEAR", 1, 1),
    ] + [(10 + i, "ACCESSORY", 1, 1) for i in range(8)]
    by = _by_pid(scene.auto_layout(members, SCENE_W, SCENE_H))
    small = [by[10 + i] for i in range(8)]
    # Второй угол (правый верх) занят верхней одеждой: поза 9° и ниже обычной — на обоих витках.
    assert small[1].deg == 9.0 and small[5].deg == 9.0
    assert small[1].cy > small[0].cy and small[5].cy > small[4].cy
    # Четвёртый угол (правый низ) занят обувью: мелочь поднята над ней на обоих витках,
    # второй виток — лесенкой на 10 базовых от первого.
    assert small[3].cy < small[2].cy and small[7].cy < small[6].cy
    assert small[7].cy == pytest.approx(small[3].cy - 10 * k)
    assert small[7].cx == pytest.approx(small[3].cx - 10 * k)
    # Незанятые углы тоже лесенкой: сдвиг на 10 базовых от своего угла.
    assert small[4].cx == pytest.approx(small[0].cx + 10 * k)
    assert small[4].cy == pytest.approx(small[0].cy + 10 * k)


def test_apply_deltas_and_clamp() -> None:
    auto = scene.auto_layout([(1, "TOP", 800, 1000), (2, "BOTTOM", 700, 1000)], SCENE_W, SCENE_H)
    same = scene.apply_deltas(auto, None, SCENE_W, SCENE_H)
    assert [p.product_id for p in same] == [1, 2]
    # Без дельт поза та же (прижатие ничего не двигает, автораскладка внутри холста).
    for p0, p1 in zip(auto, same, strict=True):
        assert (p0.cx, p0.cy, p0.w, p0.deg, p0.z) == pytest.approx(
            (p1.cx, p1.cy, p1.w, p1.deg, p1.z)
        )
    layout = {
        "auto": False,
        "items": [{"product_id": 1, "dx": 0.1, "dy": -0.02, "scale": 1.05, "deg": 7, "z": 2}],
    }
    moved = _by_pid(scene.apply_deltas(auto, layout, SCENE_W, SCENE_H))
    base = _by_pid(auto)[1]
    assert moved[1].cx == pytest.approx(base.cx + 0.1 * SCENE_W)
    assert moved[1].cy == pytest.approx(base.cy - 0.02 * SCENE_H)
    assert moved[1].w == pytest.approx(base.w * 1.05) and moved[1].h == pytest.approx(base.h * 1.05)
    assert moved[1].deg == pytest.approx(base.deg + 7) and moved[1].z == scene.RAISED_Z + 2
    assert moved[2] == _by_pid(same)[2]  # вещь без дельты не тронута
    # Сдвиг на целый холст прижимает к краю по повёрнутому боксу, а не выкидывает за него.
    far = _by_pid(
        scene.apply_deltas(auto, {"items": [{"product_id": 1, "dx": 1, "dy": 1}]}, SCENE_W, SCENE_H)
    )[1]
    rad = math.radians(far.deg)
    bw = abs(far.w * math.cos(rad)) + abs(far.h * math.sin(rad))
    bh = abs(far.w * math.sin(rad)) + abs(far.h * math.cos(rad))
    assert far.cx + bw / 2 == pytest.approx(SCENE_W) and far.cy + bh / 2 == pytest.approx(SCENE_H)
    # Вещь шире холста (масштаб 2 на крупной вещи) — по центру оси.
    huge = _by_pid(
        scene.apply_deltas(auto, {"items": [{"product_id": 1, "scale": 2, "dx": -1}]}, 300, 300)
    )[1]
    assert huge.cx == pytest.approx(150)

    # Отпечаток: автораскладка, пустой набор и нулевые дельты — одно и то же; сдвиг — другое.
    zero = {"auto": False, "items": [{"product_id": 1, "dx": 0, "dy": 0, "scale": 1, "deg": 0}]}
    assert (
        scene.signature(None)
        == scene.signature({"auto": True, "items": []})
        == scene.signature(zero)
    )
    assert scene.signature(layout) != scene.signature(None)
    assert scene.normalize(zero) == {
        "auto": False,
        "items": [{"product_id": 1, "dx": 0.0, "dy": 0.0, "scale": 1.0, "deg": 0.0, "z": None}],
    }
    assert scene.normalize(None) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"product_id": 9, "dx": 0},  # не из образа
        {"product_id": 1, "dx": 1.5},
        {"product_id": 1, "dy": -2},
        {"product_id": 1, "scale": 0.4},
        {"product_id": 1, "scale": 2.5},
        {"product_id": 1, "deg": 181},
        {"product_id": 1, "z": 65},
        {"product_id": 1, "z": -1},
        {"product_id": 1, "dx": float("nan")},
        {"product_id": "x"},
        "не объект",
    ],
)
def test_parse_items_rejects_out_of_bounds(bad: Any) -> None:
    with pytest.raises(AppError) as ei:
        scene.parse_items([bad], [1, 2])
    assert ei.value.error == "autopost_layout_invalid" and ei.value.status_code == 422


def test_parse_items_rejects_duplicates_and_accepts_bounds() -> None:
    with pytest.raises(AppError, match="дважды"):
        scene.parse_items([{"product_id": 1}, {"product_id": 1}], [1])
    ok = scene.parse_items(
        [{"product_id": 1, "dx": -1, "dy": 1, "scale": 0.5, "deg": -180, "z": 64}], [1]
    )
    assert ok[0].as_json() == {
        "product_id": 1,
        "dx": -1.0,
        "dy": 1.0,
        "scale": 0.5,
        "deg": -180.0,
        "z": 64,
    }


def test_compose_is_deterministic_and_respects_alpha() -> None:
    red, blue = _rgba((220, 20, 20)), _rgba((20, 20, 220), size=(300, 200))
    members: list[scene.Member] = [(1, "TOP", 200, 300), (2, "BOTTOM", 300, 200)]
    placed = scene.placements(members, None, SCENE_W, SCENE_H)
    a = scene.compose(SCENE_W, SCENE_H, "#FFFFFF", {1: red, 2: blue}, placed)
    assert a == scene.compose(SCENE_W, SCENE_H, "#FFFFFF", {1: red, 2: blue}, placed)
    with Image.open(io.BytesIO(a)) as im:
        assert im.format == "PNG" and im.size == (SCENE_W, SCENE_H)
        rgb = im.convert("RGB")
        by = _by_pid(placed)
        # Центр верха — красный (верх выше низа по z, перекрытие — за ним).
        assert rgb.getpixel((round(by[1].cx), round(by[1].cy)))[0] > 180  # type: ignore[index]
        # Прозрачные поля вырезки не красят холст: угол бокса верха остаётся белым.
        corner = rgb.getpixel((round(by[1].x) + 2, round(by[1].y) + 2))
        assert corner == (255, 255, 255)
        # Далёкий угол холста пуст.
        assert rgb.getpixel((2, 2)) == (255, 255, 255)
    # Фото без альфы (белый пэкшот, сырой JPEG) ложится прямоугольником и не роняет сборку.
    jpeg_only = scene.compose(SCENE_W, SCENE_H, "#FFFFFF", {1: _jpeg((10, 200, 10))}, placed[:1])
    with Image.open(io.BytesIO(jpeg_only)) as im:
        p = placed[0]
        assert im.convert("RGB").getpixel((round(p.x) + 3, round(p.y) + 3))[1] > 150  # type: ignore[index]
    # Вещь без картинки пропускается, порядок слоёв — по z, при равенстве по составу.
    assert scene.compose(SCENE_W, SCENE_H, "#FFFFFF", {}, placed) == scene.compose(
        SCENE_W, SCENE_H, "#FFFFFF", {}, []
    )


def test_render_scene_template_places_scene_in_card() -> None:
    geo = json.loads((ASSETS / "look-scene.json").read_text())
    png = (ASSETS / "look-scene.png").read_bytes()
    x, y, w, h = geometry.scene_rect(geo)
    placed = scene.placements([(1, "TOP", 200, 300)], None, w, h)
    scene_png = scene.compose(w, h, "#FFFFFF", {1: _rgba((220, 20, 20))}, placed)
    texts = {"meta": "в четверг · Москва +9°", "items": "джемпер и юбка"}
    a = render.render(png, geo, [], texts, scene=scene_png)
    assert a == render.render(png, geo, [], texts, scene=scene_png)
    with Image.open(io.BytesIO(a)) as im:
        assert im.size == (1080, 1350)
        p = placed[0]
        r, g, _b = im.convert("RGB").getpixel((x + round(p.cx), y + round(p.cy)))  # type: ignore[misc]
        assert r > 180 and g < 80
    with pytest.raises(render.RenderError, match="холст"):
        render.render(png, geo, [], texts, scene=scene.compose(10, 10, "#FFFFFF", {}, []))
    with pytest.raises(render.RenderError, match="через сцену"):
        render.render(png, geo, [_jpeg((1, 1, 1))], texts, scene=scene_png)


# ── своя картинка (§15.2) ─────────────────────────────────────────────────────────────────────


def _exif_jpeg(size: tuple[int, int], orientation: int) -> bytes:
    """JPEG с EXIF-ориентацией: как снимает телефон, у которого кадр лежит на боку."""
    exif = Image.Exif()
    exif[0x0112] = orientation
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buf, "JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _gif() -> bytes:
    buf = io.BytesIO()
    Image.new("P", (400, 400)).save(buf, "GIF")
    return buf.getvalue()


def test_prepare_custom_image_exif_alpha_and_cap() -> None:
    # EXIF-поворот применён, тег снят: кадр 400×300 «на боку» (orientation 6) → 300×400.
    out = render.prepare_custom_image(_exif_jpeg((400, 300), 6))
    with Image.open(io.BytesIO(out)) as im:
        assert im.format == "JPEG" and im.size == (300, 400)
        assert im.getexif().get(0x0112) is None
    # Альфа на белом: прозрачное поле стало белым, центр остался красным.
    out = render.prepare_custom_image(_rgba((220, 20, 20), (400, 500), 100))
    with Image.open(io.BytesIO(out)) as im:
        rgb = im.convert("RGB")
        r, g, b = rgb.getpixel((10, 10))  # type: ignore[misc]
        assert min(r, g, b) > 240
        r, g, b = rgb.getpixel((200, 250))  # type: ignore[misc]
        assert r > 180 and g < 60 and b < 60
    # Длинная сторона ≤ 2560 с той же пропорцией; меньшее не растягивается.
    out = render.prepare_custom_image(_jpeg((1, 1, 1), (3000, 600)))
    with Image.open(io.BytesIO(out)) as im:
        assert im.size == (2560, 512)
    out = render.prepare_custom_image(_jpeg((1, 1, 1), (640, 480)))
    with Image.open(io.BytesIO(out)) as im:
        assert im.size == (640, 480)
    assert len(out) <= render.MAX_BYTES
    # COM-маркер JPEG не переживает обработку (security §15 L-1).
    buf = io.BytesIO()
    Image.new("RGB", (400, 400), (1, 1, 1)).save(buf, "JPEG", comment=b"SECRET-COMMENT")
    out = render.prepare_custom_image(buf.getvalue())
    assert b"SECRET-COMMENT" not in out
    with Image.open(io.BytesIO(out)) as im:
        assert "comment" not in im.info


def _bomb_png() -> bytes:
    """Одноцветный PNG 6000×6000 (36 Мп): сотни килобайт на диске, десятки мегабайт в памяти."""
    buf = io.BytesIO()
    Image.new("L", (6000, 6000), 255).save(buf, "PNG")
    return buf.getvalue()


def test_prepare_custom_image_is_deterministic() -> None:
    raw = _rgba((220, 20, 20), (400, 500), 100)
    assert render.prepare_custom_image(raw) == render.prepare_custom_image(raw)
    raw = _exif_jpeg((640, 480), 6)
    assert render.prepare_custom_image(raw) == render.prepare_custom_image(raw)


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        (b"definitely not a picture", "не картинка"),
        (_gif(), "JPEG или PNG"),
        (_jpeg((1, 1, 1), (200, 400)), "меньше 300"),
        (_jpeg((1, 1, 1), (300, 7000)), "1:20"),
        (_bomb_png(), "Мп"),
    ],
)
def test_prepare_custom_image_refusals(raw: bytes, fragment: str) -> None:
    with pytest.raises(render.RenderError, match=fragment):
        render.prepare_custom_image(raw)


# ── ссылки кнопок ─────────────────────────────────────────────────────────────────────────────


def test_button_links_carry_utm(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "autopost_open_url", "https://swapswap.ru/open")
    assert links.look_url(s, "Ab3dE5gH9k") == (
        "https://swapswap.ru/open?look=Ab3dE5gH9k&utm_source=telegram&utm_medium=channel"
        "&utm_campaign=daily_look"
    )
    assert links.deal_url(s) == (
        "https://swapswap.ru/open?to=darom&utm_source=telegram&utm_medium=channel"
        "&utm_campaign=deal_done"
    )
    assert links.button(s, AutopostKind.DEAL_DONE, None)[0] == "Отдать или забрать вещь"
    monkeypatch.setattr(s, "tg_channel_username", "")
    assert links.message_url(s, "-1001234567", 42) == "https://t.me/c/1234567/42"
    assert links.message_id_from_url("https://t.me/swap_daily/77?single") == 77


@pytest.mark.parametrize(
    "url",
    [
        "https://t.me/swap_daily/7²",  # Unicode-цифра: isdigit() да, int() — нет
        "https://t.me/swap_daily/١٢",  # арабские цифры
        "https://t.me/swap_daily/1234567890123",  # длиннее 12
        "https://t.me/swap_daily/-5",
        "https://t.me/swap_daily/",
    ],
)
def test_message_id_from_url_rejects_junk(url: str) -> None:
    assert links.message_id_from_url(url) is None


# ── окно и интервал публикации ────────────────────────────────────────────────────────────────

D = date(2026, 10, 9)
W = scheduling.Window()


def _msk(h: int, m: int = 0, d: date = D) -> datetime:
    return scheduling.msk_at(d, h, m)


def test_slot_before_window_goes_to_nine() -> None:
    assert scheduling.slot(now=_msk(6, 30), taken=[], w=W) == _msk(9)


def test_slot_after_window_goes_next_morning() -> None:
    assert scheduling.slot(now=_msk(22), taken=[], w=W) == _msk(9, d=D + timedelta(days=1))


def test_slot_keeps_two_hour_gap() -> None:
    assert scheduling.slot(now=_msk(9, 30), taken=[_msk(9)], w=W) == _msk(11)
    assert scheduling.slot(now=_msk(10), taken=[_msk(11)], w=W) == _msk(13)
    # Последний слот дня занят — на следующее утро.
    assert scheduling.slot(now=_msk(20), taken=[_msk(19, 30)], w=W) == _msk(
        9, d=D + timedelta(days=1)
    )


def test_deal_waits_for_daily_look() -> None:
    """Образ дня первым: пока он не ушёл, сделка дня не раньше его слота + 2 ч."""
    hold = {D: _msk(9)}
    assert scheduling.slot(now=_msk(8), taken=[], w=W, look_hold=hold) == _msk(11)


def test_deal_not_before_eleven_even_without_look() -> None:
    """09:00 дня D держится за образом, есть он или нет (tester M-2)."""
    assert scheduling.slot(now=_msk(8), taken=[], w=W, deal=True) == _msk(11)
    assert scheduling.slot(now=_msk(9, 30), taken=[], w=W, deal=True) == _msk(11)
    assert scheduling.slot(now=_msk(12), taken=[], w=W, deal=True) == _msk(12)
    # После окна — на 11:00 следующего дня, не на 09:00.
    assert scheduling.slot(now=_msk(22), taken=[], w=W, deal=True) == _msk(
        11, d=D + timedelta(days=1)
    )
    # Образ одобрен на 10:00 — сделка не раньше 12:00.
    assert scheduling.slot(
        now=_msk(8), taken=[_msk(10)], w=W, look_hold={D: _msk(10)}, deal=True
    ) == _msk(12)


def test_deal_yields_to_look_until_three() -> None:
    assert scheduling.deal_yields_to_look(_msk(11), look_pending=True)
    assert scheduling.deal_yields_to_look(_msk(14, 59), look_pending=True)
    assert not scheduling.deal_yields_to_look(_msk(15), look_pending=True)
    assert not scheduling.deal_yields_to_look(_msk(11), look_pending=False)
    assert scheduling.look_priority_cutoff(D) == _msk(15)


def test_daily_look_not_before_nine_of_its_day() -> None:
    assert scheduling.slot(now=_msk(7, 5), taken=[], w=W, earliest=_msk(9)) == _msk(9)


# ── Telegram: классификация ответов ───────────────────────────────────────────────────────────


def _fake(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def _h(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return handler(req)  # type: ignore[no-any-return]

    monkeypatch.setattr(
        telegram,
        "client_factory",
        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(_h), timeout=timeout),
    )
    return seen


@pytest.mark.asyncio
async def test_send_photo_outcomes(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "tg_bot_token", "123:test")
    seen = _fake(
        monkeypatch, lambda r: httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})
    )
    res = await telegram.send_photo(s, "-100", b"jpg", "<b>x</b>", ("Смотреть образ", "https://x"))
    assert res.outcome == "ok" and res.message_id == 5
    body = seen[0].content
    assert b'name="photo"' in body and b"parse_mode" in body and b"inline_keyboard" in body

    _fake(
        monkeypatch,
        lambda r: httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 7}}),
    )
    res = await telegram.send_photo(s, "-100", b"jpg", "x", None)
    assert res.outcome == "retry_after" and res.retry_after == 7

    _fake(
        monkeypatch,
        lambda r: httpx.Response(
            400, json={"ok": False, "description": "Bad Request: chat not found"}
        ),
    )
    assert (await telegram.send_photo(s, "-100", b"jpg", "x", None)).outcome == "rejected"

    _fake(monkeypatch, lambda r: httpx.Response(502))
    assert (await telegram.send_photo(s, "-100", b"jpg", "x", None)).outcome == "transient"

    def _connect(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=r)

    _fake(monkeypatch, _connect)
    assert (await telegram.send_photo(s, "-100", b"jpg", "x", None)).outcome == "transient"

    def _lost(r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=r)

    _fake(monkeypatch, _lost)
    res = await telegram.send_photo(s, "-100", b"jpg", "x", None)
    assert res.outcome == "unknown" and "неизвестно" in (res.error or "")


# ── §12.4: таймаут задачи пэкшота и срок постановки ────────────────────────────────────────────


def test_packshot_job_timeout_below_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.autopost import packshot_state as ps

    s = get_settings()
    stale = int(ps.STALE.total_seconds())
    monkeypatch.setattr(s, "bg_removal_packshot_timeout_sec", 60)
    assert ps.job_timeout_sec(s) == 180  # бюджет fashn + запас на кадр, S3 и рендер
    assert ps.job_timeout_sec(s) > s.bg_removal_packshot_timeout_sec
    assert ps.queue_expires_sec(s) + ps.job_timeout_sec(s) == stale
    monkeypatch.setattr(s, "bg_removal_packshot_timeout_sec", 3600)
    assert ps.job_timeout_sec(s) == stale - ps.QUEUE_WAIT_MIN_SEC < stale
    assert ps.queue_expires_sec(s) >= ps.QUEUE_WAIT_MIN_SEC


def test_packshot_job_registered_with_own_timeout() -> None:
    from app.services.autopost import packshot_state as ps
    from app.workers import run
    from app.workers.worker import WorkerSettings

    want = ps.job_timeout_sec(get_settings())
    assert want < ps.STALE.total_seconds()
    main = {getattr(f, "name", None): f for f in WorkerSettings.functions}
    assert main["autopost_packshot"].timeout_s == want  # type: ignore[union-attr]
    media = run._media_worker()
    assert media.functions["autopost_packshot"].timeout_s == want


# ── сезонное правило каталога (владелец 07.10: «в +9 в босоножках?») ─────────────────────────


@pytest.mark.parametrize(
    ("category", "t", "rain", "ok"),
    [
        ("FOOTWEAR_SANDALS", 9.0, 0.0, False),
        ("FOOTWEAR_SANDALS", 15.5, 0.0, False),
        ("FOOTWEAR_SANDALS", 16.0, 0.0, True),
        ("FOOTWEAR_SANDALS", 22.0, 1.0, False),  # дождь
        ("BOTTOMS_SHORTS", 17.0, 0.0, False),
        ("BOTTOMS_SHORTS", 18.0, 2.0, True),  # шортам дождь не помеха
        ("FOOTWEAR_BOOTS", 18.0, 0.0, True),
        ("FOOTWEAR_BOOTS", 19.0, 0.0, False),
        ("FOOTWEAR_SNEAKERS", -5.0, 0.0, True),
        (None, 9.0, 0.0, True),
    ],
)
def test_season_ok(category: str | None, t: float, rain: float, ok: bool) -> None:
    from app.services.weather_score import Conditions, season_ok

    assert season_ok(category, Conditions(t_ref=t, rain_mm_h=rain)) is ok
    assert season_ok(category, None) is True  # без погоды правило молчит


def test_season_ok_snow_closes_open_shoes() -> None:
    """Снег при любой температуре — не для босоножек; шортам и ботинкам снег не помеха."""
    from app.services.weather_score import Conditions, season_ok

    assert season_ok("FOOTWEAR_SANDALS", Conditions(t_ref=20.0, snow=True)) is False
    assert season_ok("BOTTOMS_SHORTS", Conditions(t_ref=20.0, snow=True)) is True
    assert season_ok("FOOTWEAR_BOOTS", Conditions(t_ref=0.0, snow=True)) is True


def _prod(pid: int, store: int, category: str) -> ShopProduct:
    return ShopProduct(id=pid, store_id=store, category_key=category, title=f"Вещь {pid}")


def test_assemble_look_never_puts_sandals_in_the_cold() -> None:
    from app.services.autopost.service import assemble_look
    from app.services.weather_score import Conditions

    pool = {
        1: (_prod(1, 1, "TOPS_TSHIRTS"), "TOPS"),
        2: (_prod(2, 2, "BOTTOMS_JEANS"), "BOTTOMS"),
        3: (_prod(3, 3, "FOOTWEAR_SANDALS"), "FOOTWEAR"),
        4: (_prod(4, 4, "FOOTWEAR_SNEAKERS"), "FOOTWEAR"),
    }
    cold = Conditions(t_ref=9.0)
    for seed in range(12):
        look = assemble_look(pool, cold, n=3, seed=seed)
        assert look is not None
        assert {p.category_key for _s, p in look} == {
            "TOPS_TSHIRTS",
            "BOTTOMS_JEANS",
            "FOOTWEAR_SNEAKERS",
        }
    # Единственная обувь — босоножки: при +9° образ на три вещи не собирается, на две — без обуви.
    only_sandals = {k: v for k, v in pool.items() if k != 4}
    assert assemble_look(only_sandals, cold, n=3, seed=1) is None
    two = assemble_look(only_sandals, cold, n=2, seed=1)
    assert two is not None and {p.category_key for _s, p in two} == {
        "TOPS_TSHIRTS",
        "BOTTOMS_JEANS",
    }
    # В тепло босоножки берутся как обычно.
    warm = assemble_look(only_sandals, Conditions(t_ref=24.0), n=3, seed=1)
    assert warm is not None and any(p.category_key == "FOOTWEAR_SANDALS" for _s, p in warm)


# ── §16: картинка образа дня через GPT — payload, промпт, запрос, состояние ───────────────────


def _gpt_post(
    mood: str | None,
) -> tuple[AutopostPost, PostLook, list[ShopProduct], dict[str, str | None]]:
    """Пост образа дня на четверг 8 октября: три вещи (бренд и магазин в названиях, цена) и
    значения плейсхолдеров — ровно то, из чего собирается payload."""
    d = date(2026, 10, 8)
    temps = {"msk": 12, "kzn": 12, "spb": 11}
    products = [
        _sp(1, 10, "TOPS_SWEATERS", "Джемпер ZARINA basic", vendor="ZARINA", price=2990),
        _sp(2, 20, "BOTTOMS_SKIRTS", "Юбка миди Love Republic", vendor="Love Republic"),
        _sp(3, 30, "FOOTWEAR_BOOTS", "Ботильоны кожаные Магазин Три"),
    ]
    words = [wording.product_word(p.title, p.category_key) for p in products]
    values = look_values(temps, ["clouds", "clouds", "clear"], words, d, mood=mood)
    pl = PostLook(
        public_id="abcdefghij",
        for_date=d,
        temps=temps,
        members=[{"product_id": p.id, "slot": "TOP"} for p in products],
        title="Образ дня",
    )
    post = AutopostPost(
        kind="daily_look", status="draft", data={"values": values, "temps": temps}, for_date=d
    )
    return post, pl, products, values


def test_gpt_image_payload_is_whitelisted_and_from_post_data() -> None:
    """§16.1: только данные поста по контракту пака — белый список ключей, день с заглавной,
    строка погоды без дня, `subtitle` только при фразе стилиста; ни магазина, ни бренда, ни
    цены, ни erid."""
    post, pl, products, values = _gpt_post("сегодня хочется тепла и уюта")
    payload = gpt_image.build_payload(
        post, pl, products, values, store_names={30: ("Магазин Три", "МАГАЗИН ТРИ")}
    )
    assert set(payload) == gpt_image.PAYLOAD_KEYS
    # Цвет и материал — только когда известны; у этих вещей их нет.
    assert all(set(it) == gpt_image.ITEM_KEYS - {"color", "materials"} for it in payload["items"])
    assert payload["format"] == "portrait_2_3"
    assert payload["day_label"] == "В четверг"
    assert payload["weather_line"] == "Москва +12° · Казань +12° · Питер +11° · облачно"
    # Та же строка идёт в нашу шапку поверх шапки модели (`header.overlay_header`).
    assert gpt_image.day_line(post, pl, values) == (
        "В четверг · Москва +12° · Казань +12° · Питер +11° · облачно"
    )
    assert payload["title"] == "Джемпер, юбка и ботильоны"
    assert payload["subtitle"] == "Сегодня хочется тепла и уюта"
    assert payload["annotations"] == "auto" and payload["footer_line"] is None
    assert [it["id"] for it in payload["items"]] == ["item_1", "item_2", "item_3"]
    assert [it["photo_ref"] for it in payload["items"]] == [
        "item_1_image",
        "item_2_image",
        "item_3_image",
    ]
    assert [it["category"] for it in payload["items"]] == ["джемпер", "юбка", "ботильоны"]
    assert payload["items"][0]["garment_description"] == "Джемпер"
    assert payload["items"][2]["garment_description"] == "Ботильоны кожаные"
    blob = json.dumps(payload, ensure_ascii=False)
    for leak in ("ZARINA", "Love Republic", "Магазин", "2990", "erid", "store", "price"):
        assert leak not in blob
    # Без фразы стилиста ключа `subtitle` нет вовсе (пак: ничего не выдумываем).
    post2, pl2, products2, values2 = _gpt_post(None)
    payload2 = gpt_image.build_payload(post2, pl2, products2, values2)
    assert "subtitle" not in payload2
    assert set(payload2) == gpt_image.PAYLOAD_KEYS - {"subtitle"}

    # Владелец 12.10: подпись под вещами — отдельное поле поста. Правка модератора уходит в
    # картинку вместо фразы стилиста; пустая правка — строки нет; без правки — фраза стилиста.
    post3, pl3, products3, values3 = _gpt_post("сегодня хочется тепла и уюта")
    post3.data = {**(post3.data or {}), "image_subtitle": "Тебе к лицу бордовый"}
    payload3 = gpt_image.build_payload(post3, pl3, products3, values3)
    assert payload3["subtitle"] == "Тебе к лицу бордовый"
    post3.data = {**post3.data, "image_subtitle": ""}
    assert "subtitle" not in gpt_image.build_payload(post3, pl3, products3, values3)

    # Цвет и материал словами (владелец 08.10: без `input_fidelity` оттенок уплывал): признак кадра
    # важнее атрибута фида, материалы — из атрибутов; в описание вещи они не подмешиваются.
    products2[0].attrs = {"color": "Хаки", "materials": ["хлопок", "полиэстер"]}
    products2[1].attrs = {"color": "Чёрный"}
    feats = {
        1: ShopProductFeatures(product_id=1, color_primary="Оливковый"),
        2: ShopProductFeatures(product_id=2),
    }
    payload3 = gpt_image.build_payload(post2, pl2, products2, values2, features=feats)
    assert payload3["items"][0]["color"] == "оливковый"
    assert payload3["items"][0]["materials"] == ["хлопок", "полиэстер"]
    assert payload3["items"][1]["color"] == "чёрный" and "materials" not in payload3["items"][1]
    assert "color" not in payload3["items"][2]
    assert payload3["items"][0]["garment_description"] == "Джемпер"
    assert all(set(it) <= gpt_image.ITEM_KEYS for it in payload3["items"])


def test_gpt_image_prompt_is_pack_plus_payload() -> None:
    post, pl, products, values = _gpt_post(None)
    prompt = gpt_image.build_prompt(gpt_image.build_payload(post, pl, products, values))
    assert "SYSTEM INSTRUCTIONS" in prompt and "Visual specification" in prompt
    assert '"title": "Джемпер, юбка и ботильоны"' in prompt and '"day_label": "В четверг"' in prompt
    assert gpt_image.PAYLOAD_SLOT not in prompt and "<!--" not in prompt
    assert (
        prompt.index("SYSTEM INSTRUCTIONS")
        < prompt.index("Per-run user prompt")
        < prompt.index('"title"')
    )
    # Файлы пака читаются один раз на процесс.
    assert gpt_image.pack_texts() is gpt_image.pack_texts()
    assert gpt_image.reference_png()[:8] == b"\x89PNG\r\n\x1a\n"


def _gpt_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    s = get_settings()
    monkeypatch.setattr(s, "autopost_gpt_image_enabled", True)
    monkeypatch.setattr(s, "openai_api_key", "k")
    monkeypatch.setattr(s, "openai_base_url", "https://api.openai.com")
    monkeypatch.setattr(s, "autopost_gpt_image_model", "gpt-image-1")
    monkeypatch.setattr(s, "autopost_gpt_image_quality", "high")
    monkeypatch.setattr(s, "autopost_gpt_image_timeout_sec", 120)
    monkeypatch.setattr(gpt_image, "sleep", _no_sleep)
    return s


def _fake_gpt(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def _h(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return handler(req)  # type: ignore[no-any-return]

    monkeypatch.setattr(
        gpt_image,
        "client_factory",
        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(_h), timeout=timeout),
    )
    return seen


_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
_GPT_IMAGES = [
    ("style_reference.png", _PNG_BYTES, "image/png"),
    ("item_1.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 16, "image/jpeg"),
    ("item_2.png", _PNG_BYTES, "image/png"),
]


def _image_reply(png: bytes, usage: dict[str, Any] | None) -> httpx.Response:
    body: dict[str, Any] = {
        "created": 1,
        "data": [{"b64_json": base64.b64encode(png).decode()}],
        "size": "1024x1536",
        "quality": "high",
        "output_format": "png",
    }
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(200, json=body)


@pytest.mark.asyncio
async def test_gpt_image_request_fields_and_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    """Поля multipart `images/edits` по типам SDK: `image[]` — референс первым, затем вещи;
    `model`, `prompt`, `size=1024x1536`, `quality`, `output_format=png`, `input_fidelity=high`,
    `n=1`; без `response_format`. Ответ: `data[0].b64_json` и `usage` с разбивкой входа."""
    s = _gpt_settings(monkeypatch)
    usage = {
        "input_tokens": 12000,
        "output_tokens": 6240,
        "total_tokens": 18240,
        "input_tokens_details": {"image_tokens": 11000, "text_tokens": 1000},
    }
    seen = _fake_gpt(monkeypatch, lambda _r: _image_reply(_PNG_BYTES, usage))
    gen = await gpt_image.generate(s, prompt="нарисуй", images=_GPT_IMAGES)
    assert gen.png == _PNG_BYTES
    assert gen.usage == gpt_image.Usage(12000, 6240, 11000, 1000)
    # Оценка по прайсу: картинки и текст входа по своим ставкам, выход — по своей.
    want = (11000 * 10.0 + 1000 * 5.0 + 6240 * 40.0) / 1e6
    assert gpt_image.estimate_usd(s, gen.usage) == pytest.approx(want)
    assert gpt_image.estimate_usd(s, gpt_image.Usage(12000, 6240)) == pytest.approx(
        (12000 * 10.0 + 6240 * 40.0) / 1e6
    )

    assert len(seen) == 1
    req = seen[0]
    assert str(req.url) == "https://api.openai.com/v1/images/edits"
    assert req.headers["authorization"] == "Bearer k"
    assert req.headers["content-type"].startswith("multipart/form-data")
    body = req.content
    for name, value in gpt_image.request_fields(s, "нарисуй").items():
        assert f'name="{name}"\r\n\r\n{value}\r\n'.encode() in body, name
    assert gpt_image.request_fields(s, "p") == {
        "model": "gpt-image-1",
        "prompt": "p",
        "size": "1024x1536",
        "quality": "high",
        "output_format": "png",
        "input_fidelity": "high",
        "n": "1",
    }
    # `input_fidelity` знают только gpt-image-1 и 1.5; у 2 и 2.5 лишнее поле дало бы 400.
    monkeypatch.setattr(s, "autopost_gpt_image_model", "gpt-image-1.5")
    assert gpt_image.request_fields(s, "p")["input_fidelity"] == "high"
    monkeypatch.setattr(s, "autopost_gpt_image_model", "gpt-image-2.5-flare")
    assert "input_fidelity" not in gpt_image.request_fields(s, "p")
    monkeypatch.setattr(s, "autopost_gpt_image_model", "gpt-image-1")
    assert b'name="response_format"' not in body
    names = re.findall(rb'name="image\[\]"; filename="([^"]+)"', body)
    assert names == [b"style_reference.png", b"item_1.jpg", b"item_2.png"]
    assert b"Content-Type: image/jpeg" in body and b"Content-Type: image/png" in body


@pytest.mark.asyncio
async def test_gpt_image_retries_5xx_and_network_but_not_4xx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = _gpt_settings(monkeypatch)
    replies = iter([httpx.Response(503), _image_reply(_PNG_BYTES, None)])
    seen = _fake_gpt(monkeypatch, lambda _r: next(replies))
    gen = await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
    assert gen.png == _PNG_BYTES and gen.usage is None and len(seen) == 2

    # 4xx — сразу, без повтора; счёт не выставлен.
    for status in (400, 429):
        seen = _fake_gpt(monkeypatch, lambda _r, st=status: httpx.Response(st, json={"error": {}}))
        with pytest.raises(gpt_image.GptImageError) as e1:
            await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
        assert e1.value.reason == f"http_{status}" and e1.value.charged is False
        assert len(seen) == 1

    def _down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=req)

    seen = _fake_gpt(monkeypatch, _down)
    with pytest.raises(gpt_image.GptImageError) as e2:
        await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
    assert e2.value.reason == "transport:ConnectError" and len(seen) == 2

    # Ответ пришёл, но негоден — без повтора, счёт выставлен.
    def _broken(req: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("bad gzip", request=req)

    seen = _fake_gpt(monkeypatch, _broken)
    with pytest.raises(gpt_image.GptImageError) as e3:
        await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
    assert e3.value.reason == "bad_response:DecodingError" and e3.value.charged is True
    assert len(seen) == 1

    seen = _fake_gpt(
        monkeypatch,
        lambda _r: httpx.Response(
            200, json={"data": [], "usage": {"input_tokens": 5, "output_tokens": 0}}
        ),
    )
    with pytest.raises(gpt_image.GptImageError) as e4:
        await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
    assert e4.value.reason == "no_image" and e4.value.charged is True
    assert e4.value.usage == gpt_image.Usage(5, 0) and len(seen) == 1

    seen = _fake_gpt(monkeypatch, lambda _r: httpx.Response(200, content=b"<html>"))
    with pytest.raises(gpt_image.GptImageError) as e5:
        await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
    assert e5.value.reason == "malformed_json" and e5.value.charged is True

    seen = _fake_gpt(
        monkeypatch, lambda _r: httpx.Response(200, json={"data": [{"b64_json": "@"}]})
    )
    with pytest.raises(gpt_image.GptImageError) as e6:
        await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
    assert e6.value.reason == "bad_base64" and e6.value.charged is True

    # Таймаут чтения: запрос ушёл, картинка могла быть оплачена — без повтора, счёт выставлен.
    def _slow(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    seen = _fake_gpt(monkeypatch, _slow)
    with pytest.raises(gpt_image.GptImageError) as e7:
        await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
    assert e7.value.reason == "timeout" and e7.value.charged is True and len(seen) == 1

    # Тело больше потолка в память и в разбор не идёт (security L-3).
    monkeypatch.setattr(gpt_image, "MAX_RESPONSE_BYTES", 64)
    seen = _fake_gpt(monkeypatch, lambda _r: httpx.Response(200, content=b"x" * 65))
    with pytest.raises(gpt_image.GptImageError) as e8:
        await gpt_image.generate(s, prompt="p", images=_GPT_IMAGES[:2])
    assert e8.value.reason == "too_large" and e8.value.charged is True


def test_gpt_image_usage_of_and_state() -> None:
    assert gpt_image.usage_of({}) is None
    assert gpt_image.usage_of({"usage": {"input_tokens": "много"}}) is None
    assert gpt_image.usage_of({"usage": {"input_tokens": 10, "output_tokens": 2}}) == (
        gpt_image.Usage(10, 2, None, None)
    )
    assert gpt_image.usage_of(
        {
            "usage": {
                "input_tokens": -1,
                "output_tokens": None,
                "input_tokens_details": {"image_tokens": 3},
            }
        }
    ) == gpt_image.Usage(0, 0, 3, None)

    now = datetime(2026, 10, 8, 10, 0, tzinfo=UTC)
    p = AutopostPost(kind="daily_look", status="draft", data={"values": {}})
    assert gpt_image_state.read_state(p, now) is None
    fresh = (now - timedelta(minutes=5)).isoformat()
    gpt_image_state.with_entry(
        p, {"status": "pending", "error": None, "started_at": fresh, "token": "t"}
    )
    assert p.data["values"] == {}  # соседние ключи `data` не тронуты
    assert gpt_image_state.read_state(p, now) == gpt_image_state.State(
        "pending", started_at=now - timedelta(minutes=5), token="t"
    )
    # Зависший `pending` — `failed` при чтении, в базе как был.
    entry = gpt_image_state.entry(p)
    assert entry is not None
    stale = (now - timedelta(minutes=16)).isoformat()
    gpt_image_state.with_entry(p, {**entry, "started_at": stale})
    st = gpt_image_state.read_state(p, now)
    assert st is not None and st.status == "failed" and st.error == gpt_image_state.STALE_ERROR
    assert p.data["gpt_image"]["status"] == "pending"
    gpt_image_state.with_entry(p, {"status": "failed", "error": "http_400", "token": "t"})
    st = gpt_image_state.read_state(p, now)
    assert st is not None and st.status == "failed" and st.error == "http_400"
    gpt_image_state.with_entry(p, {"status": "done", "token": "t", "started_at": fresh})
    st = gpt_image_state.read_state(p, now)
    assert st is not None and st.status == "done" and st.error is None
    gpt_image_state.with_entry(p, {"status": "weird"})
    assert gpt_image_state.read_state(p, now) is None
    gpt_image_state.with_entry(p, None)
    assert "gpt_image" not in p.data


def test_gpt_image_unavailable_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _gpt_settings(monkeypatch)
    assert gpt_image_state.unavailable_reason(s) is None
    monkeypatch.setattr(s, "autopost_gpt_image_quality", "ultra")
    reason = gpt_image_state.unavailable_reason(s)
    assert reason is not None and "качество" in reason and "high" in reason
    monkeypatch.setattr(s, "openai_base_url", "http://proxy.local")
    reason = gpt_image_state.unavailable_reason(s)
    assert reason is not None and "https://" in reason  # ключ в заголовке, только TLS
    monkeypatch.setattr(s, "openai_api_key", "")
    reason = gpt_image_state.unavailable_reason(s)
    assert reason is not None and "OPENAI_API_KEY" in reason
    monkeypatch.setattr(s, "autopost_gpt_image_enabled", False)
    reason = gpt_image_state.unavailable_reason(s)
    assert reason is not None and "AUTOPOST_GPT_IMAGE_ENABLED" in reason
    # Выключено по умолчанию, автозапуск тоже; потолок 5 (владелец 08.10).
    assert Settings.model_fields["autopost_gpt_image_enabled"].default is False
    assert Settings.model_fields["autopost_gpt_image_auto"].default is False
    # Потолки сняты (владелец 08.10): 0 — без потолка, у всех четырёх суточных квот автопостинга.
    assert Settings.model_fields["autopost_gpt_images_per_day"].default == 0
    assert Settings.model_fields["autopost_stylist_per_day"].default == 0
    assert Settings.model_fields["autopost_out_of_turn_per_day"].default == 0
    assert Settings.model_fields["autopost_packshot_credits_per_day"].default == 0
    assert Settings.model_fields["autopost_gpt_image_quality"].default == "high"


def test_gpt_image_job_timeout_below_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    stale = int(gpt_image_state.STALE.total_seconds())
    monkeypatch.setattr(s, "autopost_gpt_image_timeout_sec", 120)
    assert gpt_image_state.job_timeout_sec(s) == 300  # два запроса + запас
    assert gpt_image_state.queue_expires_sec(s) + gpt_image_state.job_timeout_sec(s) == stale
    monkeypatch.setattr(s, "autopost_gpt_image_timeout_sec", 600)
    assert gpt_image_state.job_timeout_sec(s) == stale - gpt_image_state.QUEUE_WAIT_MIN_SEC
    assert gpt_image_state.queue_expires_sec(s) >= gpt_image_state.QUEUE_WAIT_MIN_SEC


def test_gpt_image_job_registered_with_own_timeout() -> None:
    from app.workers import run
    from app.workers.worker import WorkerSettings

    want = gpt_image_state.job_timeout_sec(get_settings())
    assert want < gpt_image_state.STALE.total_seconds()
    main = {getattr(f, "name", None): f for f in WorkerSettings.functions}
    assert main["autopost_gpt_image"].timeout_s == want  # type: ignore[union-attr]
    media = run._media_worker()
    assert media.functions["autopost_gpt_image"].timeout_s == want


def test_stylist_notes_validation_and_request() -> None:
    """§16: подписи к вещам пишет стилист: 2–5 слов, тот же линт, что у фразы настроения; ответ
    принимается только целиком (по подписи на каждый id)."""
    assert stylist.note_problem("Фактура и уют") is None
    assert stylist.note_problem("Уют") == "note_too_short"
    assert stylist.note_problem("Очень длинная подпись из шести слов") == "note_too_long"
    assert stylist.note_problem("Фактура и уют!") == "note_exclamation"
    assert stylist.note_problem("Look и уют") == "note_bad_chars"
    ids = [1, 2]
    ok = stylist.validate_notes(
        {"notes": [{"id": 1, "text": " Фактура  и уют "}, {"id": 2, "text": "Широкий силуэт"}]},
        ids,
    )
    assert ok == {1: "Фактура и уют", 2: "Широкий силуэт"}
    one = {"notes": [{"id": 1, "text": "Фактура и уют"}]}
    assert stylist.validate_notes(one, ids) == "n_mismatch"
    assert (
        stylist.validate_notes({"notes": [{"id": 9, "text": "Фактура и уют"}]}, ids) == "unknown_id"
    )
    twice = {"notes": [{"id": 1, "text": "Фактура и уют"}, {"id": 1, "text": "Широкий силуэт"}]}
    assert stylist.validate_notes(twice, ids) == "duplicate_id"
    assert stylist.validate_notes({"notes": "x"}, ids) == "bad_shape"
    body = stylist.build_notes_request("claude-opus-5-5", {"items": []}, max_tokens=500)
    assert body["tools"][0]["name"] == stylist.NOTES_TOOL_NAME
    assert body["tools"][0]["strict"] is True and body["max_tokens"] == 500
    assert "—" not in stylist.NOTES_SYSTEM_PROMPT  # tester L-1: промпт не подсказывает тире
    # Владелец 10.10: подписи прошлых дней уходят модели, чтобы не повторяла «тепло с мехом».
    payload = stylist.build_notes_payload(
        [{"id": 1}],
        weather_word="облачно",
        feels_like={"msk": 5},
        mood=None,
        recent_notes=["Стёганое тепло с мехом"] * 2 + ["Широкий силуэт"],
    )
    assert payload["avoid_notes"] == [
        "Стёганое тепло с мехом",
        "Стёганое тепло с мехом",
        "Широкий силуэт",
    ]
    assert "avoid_notes" in stylist.NOTES_SYSTEM_PROMPT


def test_gpt_image_payload_annotations_from_notes() -> None:
    post, pl, products, values = _gpt_post(None)
    notes = {1: "Фактура и уют", 2: "Широкий силуэт", 3: "Светлая обувь освежает"}
    payload = gpt_image.build_payload(post, pl, products, values, notes=notes)
    assert payload["annotations"] == [
        {"item_id": "item_1", "text": "Фактура и уют"},
        {"item_id": "item_2", "text": "Широкий силуэт"},
        {"item_id": "item_3", "text": "Светлая обувь освежает"},
    ]
    # Нет подписи хотя бы к одной вещи — всё или ничего: сочиняет модель.
    partial = gpt_image.build_payload(post, pl, products, values, notes={1: "Фактура и уют"})
    assert partial["annotations"] == "auto"
    assert gpt_image.build_payload(post, pl, products, values)["annotations"] == "auto"
    # Вещь для стилиста: закрытые поля, без магазина, бренда и цены.
    item = stylist.describe_item(products[0], None, drop=("ZARINA",))
    assert set(item) == {
        "id",
        "category",
        "title",
        "color",
        "materials",
        "print",
        "silhouette",
        "length",
    }
    assert item["id"] == 1 and item["title"] == "Джемпер" and item["category"] == "джемпер"


def test_gpt_image_header_overlay() -> None:
    """§16: шапка поверх картинки GPT наша: вордмарк с `S`, разрезанной по горизонтали (верх
    чернила, низ розовый), «ОБРАЗ ДНЯ» с линией и строка дня. Детерминирована, холст 4:5 на всю
    ширину пузыря Telegram (владелец 09.10), масштабируется по ширине."""
    from app.services.autopost import header

    buf = io.BytesIO()
    src = Image.new("RGB", (1024, 1536), (0xF4, 0xEB, 0xEF))
    # Шапка модели (логотип и строка погоды) закрашивается её же бумагой: чёрное в зоне A исчезает.
    ImageDraw.Draw(src).rectangle((600, 20, 700, 40), fill=(0, 0, 0))
    src.save(buf, "PNG")
    blank = buf.getvalue()
    line = "В четверг · Москва +12° · Казань +12° · Питер +11° · облачно"
    out = header.overlay_header(blank, line)
    assert out == header.overlay_header(blank, line)
    with Image.open(io.BytesIO(out)) as cleared:
        assert cleared.convert("RGB").getpixel((650, 30)) == header.PAPER
    with Image.open(io.BytesIO(out)) as im:
        assert im.size == (1024, 1280)
        rgb = im.convert("RGB")

        def count(box: tuple[int, int, int, int], color: tuple[int, int, int]) -> int:
            x0, y0, x1, y1 = box
            return sum(
                1
                for x in range(x0, x1)
                for y in range(y0, y1)
                if all(abs(rgb.getpixel((x, y))[i] - color[i]) < 24 for i in range(3))  # type: ignore[index]
            )

        # `S` стоит у левого поля: верхняя половина чернилами, нижняя розовым, розового сверху нет.
        s_box_top = (header.MARGIN, header.MARK_TOP, header.MARGIN + 80, header.MARK_TOP + 34)
        s_box_bottom = (
            header.MARGIN,
            header.MARK_TOP + 40,
            header.MARGIN + 80,
            header.MARK_TOP + 76,
        )
        assert count(s_box_top, header.INK) > 100 and count(s_box_top, header.ROSE) == 0
        assert count(s_box_bottom, header.ROSE) > 100 and count(s_box_bottom, header.INK) == 0
        # Буквы `WAP` целиком чернилами; строка дня под вордмарком; линия у «ОБРАЗ ДНЯ» розовая.
        assert count((300, header.MARK_TOP + 40, 600, header.MARK_TOP + 76), header.ROSE) == 0
        assert count((header.MARGIN, header.DAY_TOP, 900, header.DAY_TOP + 36), header.INK) > 200
        assert count((header.EYEBROW_RIGHT + 16, 98, header.RULE_RIGHT, 106), header.ROSE) > 10
        # Ниже зоны A (17%) ничего не нарисовано.
        assert count((0, 262, 1024, 400), header.INK) == 0
    # Другая ширина — та же шапка в масштабе, без исключений.
    buf2 = io.BytesIO()
    Image.new("RGB", (512, 768), (0xF4, 0xEB, 0xEF)).save(buf2, "PNG")
    with Image.open(io.BytesIO(header.overlay_header(buf2.getvalue(), line))) as im2:
        assert im2.size == (512, 640)


def test_gpt_image_paper_warmed_to_reference() -> None:
    """§16: подложка модели холоднее референса (владелец 08.10): по пустой зоне A считается проба
    бумаги, и бумага с плоскостями за вещами сдвигаются к эталону, вещи остаются как есть."""
    from app.services.autopost import header

    cold = (0xEC, 0xEA, 0xEE)
    im = Image.new("RGB", (1024, 1536), cold)
    d = ImageDraw.Draw(im)
    d.rectangle((100, 400, 600, 900), fill=(0xF1, 0xF0, 0xF3))  # плоскость чуть светлее бумаги
    d.rectangle((200, 500, 400, 800), fill=(0x33, 0x55, 0x22))  # вещь
    d.rectangle((700, 1000, 900, 1200), fill=(0xF0, 0xF0, 0xF0))  # почти белая вещь
    buf = io.BytesIO()
    im.save(buf, "PNG")
    out = header.overlay_header(buf.getvalue(), "В четверг · облачно")
    with Image.open(io.BytesIO(out)) as res:
        rgb = res.convert("RGB")
        colors = {c for _n, c in rgb.getcolors(1 << 20) or []}
        assert rgb.getpixel((50, 1000)) == header.PAPER  # бумага холста — эталон
        # Плоскость у вещи сдвинута на ту же дельту и осталась светлее; вещь не тронута.
        assert (0xF9, 0xF0, 0xF0) in colors
        assert (0x33, 0x55, 0x22) in colors
    # Бумага уже эталонная — байты не меняются, кроме шапки.
    im2 = Image.new("RGB", (1024, 1536), header.PAPER)
    assert header.warm_paper(im2, header.paper_sample(im2)).getpixel((10, 1000)) == header.PAPER
    with pytest.raises(render.RenderError):
        header.overlay_header(b"definitely not a picture", "В четверг")


def test_gpt_image_footer_overlay() -> None:
    """§16 (владелец 08.10): подвал наш, антиква, те же поля, что у шапки: подвал модели
    закрашен, линия между полями, заголовок не длиннее двух строк и не у левого края, подпись
    курсивом, ниже нижнего поля пусто."""
    from app.services.autopost import header

    src = Image.new("RGB", (1024, 1536), header.PAPER)
    ImageDraw.Draw(src).rectangle((10, 1300, 60, 1520), fill=(0, 0, 0))  # «подвал» модели у края
    buf = io.BytesIO()
    src.save(buf, "PNG")
    out = header.overlay(
        buf.getvalue(),
        day_line="В четверг · облачно",
        title="Платье-жакет, куртка и ботильоны",
        subtitle="Облака серые, а мы в карамельных тонах",
    )
    assert out == header.overlay(
        buf.getvalue(),
        day_line="В четверг · облачно",
        title="Платье-жакет, куртка и ботильоны",
        subtitle="Облака серые, а мы в карамельных тонах",
    )
    with Image.open(io.BytesIO(out)) as im:
        rgb = im.convert("RGB")

        def count(box: tuple[int, int, int, int], color: tuple[int, int, int]) -> int:
            x0, y0, x1, y1 = box
            return sum(
                1
                for x in range(x0, x1)
                for y in range(y0, y1)
                if all(abs(rgb.getpixel((x, y))[i] - color[i]) < 24 for i in range(3))  # type: ignore[index]
            )

        assert im.size == (1024, 1280)
        dy = 1280 - 1536  # подвал референса прижат к низу холста 4:5
        # Чёрное модели у левого края не перенесено; в левом поле ниже линии ничего нет.
        y = header.FOOTER_RULE_Y + dy
        assert count((0, y, header.MARGIN, 1280), header.INK) == 0
        assert count((0, 0, 1024, 1280), (0, 0, 0)) == 0
        # Линия розовая между полями, за полями её нет.
        assert count((header.MARGIN, y - 2, 1024 - header.MARGIN, y + 3), header.ROSE) > 600
        assert count((0, y - 2, header.MARGIN - 2, y + 3), header.ROSE) == 0
        # Заголовок начинается ровно от поля и занимает две строки, подпись под ним приглушённая.
        top = header.TITLE_TOP + dy
        assert count((header.MARGIN, top, header.MARGIN + 120, top + 150), header.INK) > 200
        sub = (header.MARGIN, 1440 + dy, 1024 - header.MARGIN, 1500 + dy)
        assert count(sub, header.MUTED) > 100
        # Ниже нижнего поля пусто.
        assert count((0, header.FOOTER_BOTTOM + dy + 4, 1024, 1280), header.INK) == 0
    # Длинный заголовок ужимается до двух строк, а не ломает подвал.
    f, lines = header.title_lines(
        "Очень длинное платье-жакет с поясом, куртка с меховым воротником, брюки и ботильоны",
        1024 - 2 * header.MARGIN,
        1.0,
    )
    assert len(lines) == 2 and f.size >= header.TITLE_MIN_SIZE


def test_gpt_image_zones_adapt_to_model_layout() -> None:
    """§16 (владелец 08.10: «наш хедер немного перекрывает креатив»): граница закраски шапки —
    первая чистая полоса бумаги под строкой погоды модели, подвала — последняя чистая полоса над
    её линией; подпись, начатую выше 17%, и низ вещи ниже 81,5% не режем. Нет чистой полосы —
    прежние доли как запас."""
    import numpy as np

    from app.services.autopost import header

    paper = header.PAPER
    im = Image.new("RGB", (1024, 1536), paper)
    d = ImageDraw.Draw(im)
    d.rectangle((96, 60, 480, 130), fill=(0, 0, 0))  # логотип модели
    d.rectangle((96, 170, 900, 200), fill=(0, 0, 0))  # строка погоды модели: низ на 200
    d.rectangle((700, 232, 980, 300), fill=(0, 0, 120))  # подпись модели начинается выше 17% (261)
    d.rectangle((500, 900, 900, 1262), fill=(40, 40, 40))  # вещь заходит ниже 81,5% (1252)
    d.line((96, 1278, 928, 1278), fill=header.ROSE, width=2)  # линия подвала модели
    d.rectangle((96, 1300, 700, 1400), fill=(0, 0, 0))  # заголовок модели
    a_bottom, c_top = header.zone_bounds(im, paper)
    assert 200 < a_bottom <= 232
    assert 1262 < c_top <= 1278
    out = header.overlay(
        _png_bytes(im), day_line="В четверг", title="Платье и сапоги", subtitle=None
    )
    with Image.open(io.BytesIO(out)) as res:
        rgb = res.convert("RGB")
        assert res.size == (1024, 1280)
        colors = dict((c, n) for n, c in rgb.getcolors(1 << 20) or [])
        # Подпись (синяя) и вещь целиком в коллаже; шапка и подвал модели (чёрные) не перенесены.
        assert colors.get((0, 0, 120), 0) > 5000
        assert colors.get((40, 40, 40), 0) > 50000
        assert (0, 0, 0) not in colors
        # Коллаж в окне между нашей шапкой и подвалом, по центру.
        x0, y0, x1, y1 = header.body_box(rgb)
        dark = (np.asarray(rgb) == (40, 40, 40)).all(axis=2)
        ys, xs = np.nonzero(dark)
        assert y0 <= ys.min() and ys.max() < y1 and x0 <= xs.min() and xs.max() < x1
    # Чистой полосы нет (вещь до самой линии подвала и подпись сразу под погодой) — запасные доли.
    im2 = Image.new("RGB", (1024, 1536), paper)
    d2 = ImageDraw.Draw(im2)
    d2.rectangle((96, 170, 900, 300), fill=(0, 0, 0))
    d2.rectangle((500, 900, 900, 1290), fill=(40, 40, 40))
    a2, c2 = header.zone_bounds(im2, paper)
    assert a2 == int(1536 * header.ZONE_A_FALLBACK) and c2 == int(1536 * header.ZONE_C_TOP)
    # Владелец 10.10 («футер обрезал сапоги»): вещи модели до 86% высоты, её подвал (линия и
    # заголовок у левого поля) на 89% — режем над подвалом модели, вещь целиком; подпись к вещи
    # под ней (правее левого поля) подвалом не считается.
    im3 = Image.new("RGB", (1024, 1536), paper)
    d3 = ImageDraw.Draw(im3)
    d3.rectangle((560, 900, 900, 1320), fill=(40, 40, 40))  # сапоги до 86%
    d3.rectangle((620, 1328, 820, 1340), fill=(60, 60, 60))  # подпись под сапогами
    d3.line((96, 1367, 928, 1367), fill=header.ROSE, width=2)  # линия подвала модели
    d3.rectangle((96, 1390, 700, 1440), fill=(0, 0, 0))  # заголовок модели
    assert header.footer_top(im3, paper) == 1367
    _a3, c3 = header.zone_bounds(im3, paper)
    assert 1340 < c3 < 1367


def _png_bytes(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_clean_title_collapses_commas_and_numeric_feed_color_is_not_a_color() -> None:
    """16.10 (payload картинки рубрики): после вырезания латиницы оставались хвосты «женская , ,
    Черный», а код цвета фида «1261» уходил стилисту и картинке как цвет."""
    assert (
        stylist.clean_title("Рубашка с коротким рукавом женская Columbia , , Черный")
        == "Рубашка с коротким рукавом женская, Черный"
    )
    assert stylist.clean_title("Джинсы , ,  широкие") == "Джинсы, широкие"
    assert stylist.garment_color({"color": "1261"}, None) is None
    assert stylist.garment_color({"color": "Тёмно-синий 1261"}, None) == "тёмно-синий 1261"
    assert stylist.garment_materials({"materials": ["100", "хлопок"]}, None) == ("хлопок",)
