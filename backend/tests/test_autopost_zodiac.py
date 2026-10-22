"""Рубрика «образ для знака зодиака» (D-184, спека tg-autopost §18): профили и календарь, скор и
исключения, линт гороскопных слов, сид, схема и индексы, генерация (hero от стилиста / сервера /
правил), расписание и `tick`, крон, API «Звёзды», шапка постера, ссылки, `/post-looks`.

Сеть — только подделки (стилист через `httpx.MockTransport`, погода — стаб); платных вызовов нет.
"""

from __future__ import annotations

import copy
import importlib.util
import io
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings, parse_iso_weekdays
from app.models.admin_audit_log import AdminAuditLog
from app.models.autopost import (
    ZODIAC_SIGN_KEYS,
    AutopostCreativeTemplate,
    AutopostPost,
    AutopostTextTemplate,
    PostLook,
)
from app.models.enums import AdminAuditAction, AutopostKind, is_look_kind
from app.models.shop import ShopProduct
from app.models.shop_product_features import ShopProductFeatures
from app.services.autopost import (
    geometry,
    gpt_image,
    header,
    links,
    placeholders,
    render,
    scheduling,
    service,
    stylist,
    zodiac,
)
from app.services.storage import MemoryStorageProvider
from tests.test_autopost import (  # noqa: F401 — фикстуры подхватываются по имени модуля
    _auth,
    _deps,
    _fake_stylist,
    _jpeg,
    _pick_by_slot,
    _shop,
    _stylist_payload,
    _templates,
    _tool_reply,
    _user,
    autopost_on,
    crm,
    redis_client,
    stylist_on,
)

SM = async_sessionmaker[AsyncSession]
#: Фикстуры соседнего модуля подхватываются pytest по именам в пространстве модуля; ссылка здесь,
#: чтобы линт не считал импорт неиспользованным (параметры тестов их «переопределяют»).
_FIXTURES = (autopost_on, crm, redis_client, stylist_on)
ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "autopost"
#: Пятница и первый день Скорпиона (§18.5: совпадение сезона и будня).
SCORPIO_START = date(2026, 10, 23)


def _load_migration(pattern: str, name: str) -> Any:
    path = next((ROOT / "alembic" / "versions").glob(pattern))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _zodiac_migration() -> Any:
    return _load_migration("*_autopost_zodiac_d184.py", "autopost_zodiac_migration")


def _feat(pid: int, **kw: Any) -> ShopProductFeatures:
    kw.setdefault("store_id", 1)
    return ShopProductFeatures(product_id=pid, **kw)


# ── профили и календарь (§18.3) ───────────────────────────────────────────────────────────────


def test_profiles_twelve_signs_calendar_and_texts() -> None:
    signs = zodiac.profiles()
    assert [p.key for p in signs] == list(ZODIAC_SIGN_KEYS) and len(signs) == 12
    # Каждый день високосного года — ровно в одном знаке (загрузчик это держит, здесь на выборке).
    assert zodiac.sign_for(date(2026, 10, 22)).key == "libra"
    assert zodiac.sign_for(date(2026, 10, 23)).key == "scorpio"
    assert zodiac.sign_for(date(2026, 11, 21)).key == "scorpio"
    assert zodiac.sign_for(date(2026, 11, 22)).key == "sagittarius"
    assert zodiac.sign_for(date(2024, 2, 29)).key == "pisces"
    assert zodiac.sign_for(date(2026, 12, 31)).key == "capricorn"
    assert zodiac.sign_for(date(2027, 1, 19)).key == "capricorn"
    assert zodiac.sign_for(date(2027, 1, 20)).key == "aquarius"
    # Козерог через Новый год: границы сезона — в разные годы.
    assert zodiac.season_bounds(date(2027, 1, 5)) == (date(2026, 12, 22), date(2027, 1, 19))
    assert zodiac.season_bounds(date(2026, 12, 25)) == (date(2026, 12, 22), date(2027, 1, 19))
    assert zodiac.season_bounds(SCORPIO_START) == (SCORPIO_START, date(2026, 11, 21))
    nxt, start = zodiac.next_change(SCORPIO_START)
    assert nxt.key == "sagittarius" and start == date(2026, 11, 22)
    nxt, start = zodiac.next_change(date(2027, 1, 10))
    assert nxt.key == "aquarius" and start == date(2027, 1, 20)
    # Даты словами, без тире (владелец 16.10); тире и в архетипах нет.
    scorpio = zodiac.require("scorpio")
    assert zodiac.dates_text(scorpio) == "с 23 октября по 21 ноября"
    assert zodiac.dates_text(zodiac.require("capricorn")) == "с 22 декабря по 19 января"
    assert scorpio.rubric == "Образ для Скорпиона" and scorpio.glyph == "♏"
    for p in signs:
        assert placeholders.check_post_text(p.archetype, AutopostKind.ZODIAC_LOOK) == []
        assert placeholders.check_post_text(p.hero_rule, AutopostKind.ZODIAC_LOOK) == []
        assert placeholders.EM_DASH not in p.archetype
        assert p.colors and p.materials and p.styles and len(p.palette) == 5
    # Расстояние по кругу: от Скорпиона вперёд, без ничьих.
    assert zodiac.ring_distance(scorpio, zodiac.require("sagittarius")) == 1
    assert zodiac.ring_distance(scorpio, zodiac.require("libra")) == 11
    assert zodiac.ring_distance(scorpio, scorpio) == 0
    assert zodiac.by_key("ophiuchus") is None and zodiac.by_key(None) is None


def _raw_profiles() -> dict[str, Any]:
    return json.loads(zodiac.PROFILES_PATH.read_text("utf-8"))


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (lambda d: d["signs"].pop(), "ключи знаков"),
        (lambda d: d["signs"][7].update(ends="11-20"), "календарь"),
        (lambda d: d["signs"][7].update(starts="10-22"), "календарь"),
        (lambda d: d["signs"][0]["colors"].append("NEON"), "не из словаря"),
        (lambda d: d["signs"][0]["avoid"]["prints"].append("PAISLEY"), "не из словаря"),
        (lambda d: d["signs"][0].update(archetype="Тебе к лицу красный."), "«ты»"),
        (lambda d: d["signs"][0].update(archetype="Звёзды говорят: красный."), "Запрещённые"),
        (lambda d: d["signs"][0].update(hero_rule="Удачная куртка."), "Запрещённые"),
        (lambda d: d["signs"][0]["words"].update(style="прямые линии — и всё"), "Запрещённые"),
        (lambda d: d["weights"].update(color=0.5), "weights"),
        (lambda d: d["signs"][0]["colors"].append("PINK"), "и в профиле, и в avoid"),
        # Волна 4, шаг 8: «ближе всего» строго ниже «под знак».
        (lambda d: d["thresholds"].update(near=0.5), "near"),
        (lambda d: d["thresholds"].update(near=0.6), "near"),
    ],
)
def test_profiles_loader_rejects_bad_file(mutate: Any, fragment: str) -> None:
    """PM 11, BA Z-9: кривой профиль роняет загрузку с понятной причиной, а не живёт до поста."""
    raw = _raw_profiles()
    mutate(raw)
    with pytest.raises(zodiac.ProfileError, match=fragment):
        zodiac.parse_profiles(raw)
    assert zodiac.parse_profiles(_raw_profiles()).version == 1  # сам файл годится


# ── скор и исключения (§18.3, §18.1) ──────────────────────────────────────────────────────────


def test_score_weights_and_neutral_values() -> None:
    sc = zodiac.require("scorpio")  # BLACK/BLUE/RED/GREEN/PURPLE; LEATHER/SATIN/SUEDE; BOLD/MINIMAL
    assert zodiac.score(None, sc) == 0.0
    assert zodiac.score(_feat(1), sc) == 0.0  # строка признаков без значений
    # Полное совпадение: стиль 1.0 · 0.5 + материал 1.0 · 0.3 + цвет 1.0 · 0.2.
    full = _feat(1, color_primary="BLACK", material_look="LEATHER", style_tags=["BOLD"])
    assert zodiac.score(full, sc) == 1.0
    # Стиль: архетип > принт знака (не SOLID) > форма.
    assert zodiac.score(_feat(1, style_tags=["MINIMAL"]), sc) == 0.5
    assert zodiac.score(_feat(1, print="SOLID"), sc) == 0.0  # SOLID нейтрален
    sag = zodiac.require("sagittarius")  # prints GRAPHIC/ABSTRACT/STRIPES/CHECK
    assert zodiac.score(_feat(1, text_print="STRIPES"), sag) == pytest.approx(0.35)
    assert zodiac.score(_feat(1, fit="SLIM"), sc) == pytest.approx(0.25)
    assert zodiac.score(_feat(1, text_length="LONG"), sc) == pytest.approx(0.25)
    # Материал: совпал 0.3, PLAIN нейтрален 0.09, чужой 0.
    assert zodiac.score(_feat(1, material_look="SATIN"), sc) == pytest.approx(0.3)
    assert zodiac.score(_feat(1, material_look="PLAIN"), sc) == pytest.approx(0.09)
    assert zodiac.score(_feat(1, material_look="KNIT"), sc) == 0.0
    # Цвет: основной 0.2, второй 0.1; цвет фида, когда Sonnet молчит.
    assert zodiac.score(_feat(1, color_primary="BLUE"), sc) == pytest.approx(0.2)
    assert zodiac.score(_feat(1, color_secondary="RED"), sc) == pytest.approx(0.1)
    assert zodiac.score(_feat(1, feed_color="black"), sc) == pytest.approx(0.2)
    # Пороги из профиля.
    assert zodiac.is_strong(0.5) and not zodiac.is_strong(0.49)
    assert zodiac.is_hero(0.7) and not zodiac.is_hero(0.69)
    assert zodiac.THRESHOLDS.min_group_after_exclusions == 4


def test_exclusions_hard_filter_with_group_floor() -> None:
    sc = zodiac.require(
        "scorpio"
    )  # avoid: PINK, LIGHT_BLUE, YELLOW; FLORAL, POLKA_DOT; LACE; ROMANTIC
    assert zodiac.excluded(None, sc) is False
    assert zodiac.excluded(_feat(1, color_primary="PINK"), sc)
    assert zodiac.excluded(_feat(1, text_print="FLORAL"), sc)
    assert zodiac.excluded(_feat(1, material_look="LACE"), sc)
    assert zodiac.excluded(_feat(1, style_tags=["ROMANTIC"]), sc)
    assert not zodiac.excluded(_feat(1, color_primary="BLACK", style_tags=["BOLD"]), sc)
    feats = {
        1: _feat(1, color_primary="PINK"),
        2: _feat(2, text_print="FLORAL", style_tags=["BOLD"]),
        3: _feat(3, color_primary="BLACK"),
        4: _feat(4),
        5: _feat(5),
        6: _feat(6),
        7: _feat(7, color_primary="PINK"),
    }
    groups = {1: "TOPS", 2: "TOPS", 3: "TOPS", 4: "TOPS", 5: "TOPS", 6: "TOPS", 7: "BOTTOMS"}
    # В верхе 6 вещей, две исключённые: обе снимаются (остаётся 4 ≥ порога); в низу одна вещь —
    # исключённая остаётся (иначе группа опустела бы).
    assert zodiac.apply_exclusions(groups, feats, sc) == {1, 2}
    # Порог не даёт снять вторую: из пяти остаётся четыре, снимается одна с худшим скором (#1).
    groups5 = {1: "TOPS", 2: "TOPS", 3: "TOPS", 4: "TOPS", 5: "TOPS"}
    assert zodiac.apply_exclusions(groups5, feats, sc) == {1}
    assert zodiac.apply_exclusions(groups5, feats, sc, min_group=5) == set()


def test_zodiac_top_half_and_hero_pick() -> None:
    prods = {
        i: (ShopProduct(id=i, store_id=i, category_key="TOPS_SWEATERS"), "TOPS")
        for i in range(1, 6)
    }
    prods[9] = (ShopProduct(id=9, store_id=9, category_key="FOOTWEAR_BOOTS"), "FOOTWEAR")
    scores = {1: 0.1, 2: 0.9, 3: 0.5, 4: 0.7, 5: 0.0, 9: 0.0}
    top = service.zodiac_top_half(prods, scores)
    assert set(top) == {2, 4, 3, 9}  # верхняя половина (3 из 5) верха + единственная обувь
    members = [(s, p) for p, s in ((prods[2][0], "TOP"), (prods[9][0], "FOOTWEAR"))]
    assert stylist.pick_hero(2, members, scores, 0.5) == (2, stylist.HERO_STYLIST)
    assert stylist.pick_hero(9, members, scores, 0.5) == (2, stylist.HERO_SERVER)  # слабая → сервер
    assert stylist.pick_hero(777, members, scores, 0.5) == (2, stylist.HERO_SERVER)  # не из образа
    assert stylist.pick_hero(True, members, scores, 0.5) == (2, stylist.HERO_SERVER)
    assert stylist.pick_hero(2, members, {2: 0.4, 9: 0.1}, 0.5) is None
    # Владелец 16.10: hero только среди вещей в цвете знака (`palette`), даже если стилист
    # назвал другую; нет такой с годным скором — ответ отклоняется.
    assert stylist.pick_hero(2, members, {2: 0.9, 9: 0.6}, 0.5, palette={9}) == (
        9,
        stylist.HERO_SERVER,
    )
    assert stylist.pick_hero(9, members, {2: 0.9, 9: 0.6}, 0.5, palette={9}) == (
        9,
        stylist.HERO_STYLIST,
    )
    assert stylist.pick_hero(2, members, scores, 0.5, palette={9}) is None
    assert stylist.pick_hero(2, members, scores, 0.5, palette=set()) is None


# ── линт гороскопа, реестр, значения, сид (§18.4 п.3, п.5) ───────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "Звёзды говорят: носи чёрное",
        "звезды сулят удачу",
        "твой гороскоп на неделю",
        "по прогнозу дождь",
        "Асцендент в Деве",
        "Меркурий ретроградный, но пальто спасает",
        "Это платье ждёт тебя",
        "Судьба в твоих руках",
        "вещь обещает многое",
    ],
)
def test_zodiac_banned_stems_only_for_zodiac_kind(text: str) -> None:
    zod = placeholders.check_post_text(text, AutopostKind.ZODIAC_LOOK)
    assert zod and zod[0].code == "autopost_banned_word", text
    # У образа дня и сделки те же слова допустимы: «По прогнозу {{weather}}» — сид §8.
    plain = placeholders.check_post_text(text)
    assert all(p.code != "autopost_banned_word" for p in plain), text
    body = "{{sign_gen}}: " + text
    codes = [p.code for p in placeholders.check_template(AutopostKind.ZODIAC_LOOK, body)]
    assert "autopost_banned_word" in codes
    assert zodiac.zodiac_problem(text) == "mood_banned_word"
    assert zodiac.zodiac_problem("Бордовый тебе к лицу") is None


def test_zodiac_registry_sign_required_items_optional() -> None:
    names = placeholders.names(AutopostKind.ZODIAC_LOOK)
    assert names == placeholders.names(AutopostKind.DAILY_LOOK) | {
        "sign",
        "sign_gen",
        "sign_dat",
        "sign_dates",
        "archetype",
    }
    required = {p.name for p in placeholders.registry(AutopostKind.ZODIAC_LOOK) if p.required}
    assert required == {"sign"}
    assert placeholders.REQUIRED_ALIASES["sign"] == {"sign_gen", "sign_dat"}
    assert placeholders.check_template(AutopostKind.ZODIAC_LOOK, "Образ для {{sign_gen}}") == []
    assert placeholders.check_template(AutopostKind.ZODIAC_LOOK, "{{sign_dat}} к лицу") == []
    missing = placeholders.check_template(AutopostKind.ZODIAC_LOOK, "{{items}} и {{temps}}")
    assert [p.code for p in missing] == ["autopost_placeholder_missing"]
    # У образа дня `items` по-прежнему обязателен, знака нет.
    assert "sign" not in placeholders.names(AutopostKind.DAILY_LOOK)
    daily_required = {p.name for p in placeholders.registry(AutopostKind.DAILY_LOOK) if p.required}
    assert daily_required == {"items"}


def test_look_values_with_sign_and_rubric() -> None:
    sc = zodiac.require("scorpio")
    vals = service.look_values(
        {"msk": 9, "kzn": 7, "spb": 8}, ["clouds"], ["жакет", "брюки"], SCORPIO_START, sign=sc
    )
    assert set(vals) == placeholders.names(AutopostKind.ZODIAC_LOOK) | {"rubric"}
    assert vals["sign"] == "Скорпион" and vals["sign_gen"] == "Скорпиона"
    assert vals["sign_dat"] == "Скорпиону" and vals["rubric"] == "Образ для Скорпиона"
    assert vals["sign_dates"] == "с 23 октября по 21 ноября"
    assert vals["archetype"] == sc.archetype and vals["date"] == "23 октября"
    # `rubric` — ключ креатива, не плейсхолдер подписи.
    assert "rubric" in geometry.TEXT_KEYS[AutopostKind.ZODIAC_LOOK]
    assert "rubric" not in placeholders.names(AutopostKind.ZODIAC_LOOK)
    plain = service.look_values(
        {"msk": 9, "kzn": 7, "spb": 8}, ["clouds"], ["жакет"], SCORPIO_START
    )
    assert set(plain) == placeholders.names(AutopostKind.DAILY_LOOK)


def test_seed_zodiac_templates_pass_checks_and_occasion() -> None:
    """Сид §18.2 (тексты владельца 16.10): три шаблона, один сезонный, один с `{{mood}}` первой
    строкой; каждый проходит ту же проверку, что правка из CRM (длина, слова, разметка)."""
    seeds = _zodiac_migration().SEED_TEMPLATES
    assert len(seeds) == 3
    assert [occ for _n, occ, _b in seeds].count("season") == 1
    assert sum(body.startswith("{{mood}}\n") for _n, _o, body in seeds) == 1
    sc = zodiac.require("scorpio")
    vals = service.look_values(
        {"msk": 9, "kzn": 7, "spb": 8},
        {"msk": "clouds", "kzn": "clouds", "spb": "clouds"},
        ["жакет", "брюки", "ботильоны"],
        SCORPIO_START,
        mood="бордовый тебе к лицу",
        sign=sc,
    )
    for name, _occ, body in seeds:
        assert placeholders.check_template(AutopostKind.ZODIAC_LOOK, body) == [], name
        assert placeholders.EM_DASH not in body
        text = placeholders.substitute(body, vals)
        assert placeholders.check_post_text(text, AutopostKind.ZODIAC_LOOK) == [], name
        assert "Скорпиона" in text
    season_text = placeholders.substitute(seeds[0][2], vals)
    assert season_text.startswith("<b>Сезон Скорпиона</b>\nС 23 октября по 21 ноября.\n")
    assert placeholders.substitute(seeds[2][2], vals).startswith("Бордовый тебе к лицу\n")


def test_zodiac_templates_for_occasion() -> None:
    season = AutopostTextTemplate(id=1, kind="zodiac_look", name="s", body="x", occasion="season")
    plain = AutopostTextTemplate(id=2, kind="zodiac_look", name="p", body="y")
    assert service.zodiac_templates_for([plain, season], "season") == [season, plain]
    assert service.zodiac_templates_for([plain, season], "weekly") == [plain]
    assert service.zodiac_templates_for([season], "manual") == []


# ── шаблон креатива, ссылки, шапка постера (§18.6, §18.8) ─────────────────────────────────────


def test_zodiac_scene_creative_valid_and_renders_rubric() -> None:
    geo = json.loads((ASSETS / "zodiac-scene.json").read_text())
    assert geometry.validate(geo) == AutopostKind.ZODIAC_LOOK
    assert geometry.is_scene(geo) and geometry.layout_counts(geo) == []
    assert geometry.scene_rect(geo) == geometry.scene_rect(
        json.loads((ASSETS / "look-scene.json").read_text())
    )
    keys = {t["key"] for t in geo["texts"]}
    assert keys == {"rubric", "meta", "items"}
    assert (ASSETS / "zodiac-scene.png").exists() and (ASSETS / "zodiac-scene.mask.png").exists()
    # Скрипт заливки принимает новый вид без правок логики.
    from scripts.upload_autopost_creatives import load

    creative = load(ASSETS, "zodiac-scene")
    assert creative.kind == AutopostKind.ZODIAC_LOOK
    buf = io.BytesIO()
    Image.new("RGB", (600, 900), (255, 255, 255)).save(buf, "PNG")
    values = {"rubric": "Образ для Скорпиона", "meta": "в пятницу · Москва +9°", "items": "жакет"}
    out = render.render(
        (ASSETS / "zodiac-scene.png").read_bytes(), geo, [], values, scene=buf.getvalue()
    )
    assert out[:2] == b"\xff\xd8"
    assert out == render.render(
        (ASSETS / "zodiac-scene.png").read_bytes(), geo, [], values, scene=buf.getvalue()
    )
    # Холст у рубрики разрешён, а у сделки по-прежнему нет.
    bad = dict(geo, kind="deal_done")
    with pytest.raises(geometry.GeometryError, match="холст"):
        geometry.validate(bad)


def test_links_zodiac_utm(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "autopost_open_url", "https://swapswap.ru/open")
    text, url = links.button(s, AutopostKind.ZODIAC_LOOK, "Ab3dE5gH9k", sign="scorpio")
    assert text == links.LOOK_BUTTON
    assert url == (
        "https://swapswap.ru/open?look=Ab3dE5gH9k&utm_source=telegram&utm_medium=channel"
        "&utm_campaign=zodiac_look&utm_content=scorpio"
    )
    # Образ дня — как раньше, даже если знак передали по ошибке.
    assert links.button(s, AutopostKind.DAILY_LOOK, "Ab3dE5gH9k", sign="scorpio")[1].endswith(
        "utm_campaign=daily_look"
    )
    with pytest.raises(ValueError):
        links.button(s, AutopostKind.ZODIAC_LOOK, None)
    assert is_look_kind("zodiac_look") and is_look_kind(AutopostKind.DAILY_LOOK)
    assert not is_look_kind("deal_done") and not is_look_kind(None)


def _blank_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1536), (0xF4, 0xEB, 0xEF)).save(buf, "PNG")
    return buf.getvalue()


def _count(im: Image.Image, box: tuple[int, int, int, int], color: tuple[int, int, int]) -> int:
    rgb = im.convert("RGB")
    x0, y0, x1, y1 = box
    return sum(
        1
        for x in range(x0, x1)
        for y in range(y0, y1)
        if all(abs(rgb.getpixel((x, y))[i] - color[i]) < 24 for i in range(3))  # type: ignore[index]
    )


def test_header_overlay_glyph_and_daily_look_unchanged() -> None:
    """Шапка рубрики: имя знака прописными вместо «ОБРАЗ ДНЯ», глиф слева от надписи чернилами,
    розовая линия как была. Образ дня без новых аргументов — те же байты."""
    png = _blank_png()
    line = "В четверг · Москва +12° · Казань +12° · Питер +11° · облачно"
    daily = header.overlay(png, day_line=line, title="Жакет и брюки", subtitle="Мягко и тепло")
    assert daily == header.overlay(
        png,
        day_line=line,
        title="Жакет и брюки",
        subtitle="Мягко и тепло",
        eyebrow=header.EYEBROW,
        glyph=None,
    )
    zline = "Образ для Скорпиона · с 23 октября по 21 ноября"
    zod = header.overlay(
        png, day_line=zline, title="Жакет и брюки", subtitle=None, eyebrow="СКОРПИОН", glyph="♏"
    )
    assert zod != daily
    assert zod == header.overlay(
        png, day_line=zline, title="Жакет и брюки", subtitle=None, eyebrow="СКОРПИОН", glyph="♏"
    )
    no_glyph = header.overlay(
        png, day_line=zline, title="Жакет и брюки", subtitle=None, eyebrow="СКОРПИОН", glyph=None
    )
    glyph_box = (700, 86, 760, 118)  # слева от «СКОРПИОН» (надпись начинается около x=767)
    with Image.open(io.BytesIO(zod)) as im, Image.open(io.BytesIO(no_glyph)) as im_plain:
        assert im.size == (1024, 1280)
        # Глиф чернилами стоит левее надписи с зазором; без `glyph` там чистая бумага; линия
        # справа от надписи розовая, как у образа дня.
        assert _count(im, glyph_box, header.INK) > 20
        assert _count(im_plain, glyph_box, header.INK) == 0
        assert _count(im, (header.EYEBROW_RIGHT + 16, 98, header.RULE_RIGHT, 106), header.ROSE) > 10
        assert _count(im, (760, 86, 767, 118), header.INK) == 0  # зазор между глифом и надписью


def test_gpt_image_payload_and_day_line_for_zodiac() -> None:
    sc = zodiac.require("scorpio")
    pl = PostLook(
        public_id="x",
        for_date=SCORPIO_START,
        temps={"msk": 9, "kzn": 7, "spb": 8},
        members=[],
        title="t",
        sign="scorpio",
    )
    values = service.look_values(
        {"msk": 9, "kzn": 7, "spb": 8}, ["clouds"], ["жакет", "брюки"], SCORPIO_START, sign=sc
    )
    p = AutopostPost(
        kind="zodiac_look",
        status="draft",
        for_date=SCORPIO_START,
        sign="scorpio",
        data={"values": values},
    )
    prod = ShopProduct(id=1, store_id=1, category_key="OUTERWEAR_BLAZERS", title="Жакет", attrs={})
    payload = gpt_image.build_payload(p, pl, [prod], values)
    assert payload["day_label"] == "Образ для Скорпиона"
    assert payload["weather_line"] == "Москва +9° · Казань +7° · Питер +8° · облачно"
    # 18.14: payload рубрики несёт ещё `sign`, `glyph`, `palette_words` для ночного постера.
    assert set(payload) <= gpt_image.ZODIAC_PAYLOAD_KEYS
    assert {"sign", "glyph", "palette_words"} <= set(payload)
    assert gpt_image.day_line(p, pl, values) == "Образ для Скорпиона · с 23 октября по 21 ноября"
    assert gpt_image.header_style(p) == ("СКОРПИОН", "♏")
    daily = AutopostPost(
        kind="daily_look", status="draft", for_date=SCORPIO_START, data={"values": values}
    )
    assert gpt_image.day_line(daily, pl, values).startswith("В пятницу · ")
    assert gpt_image.header_style(daily) == (header.EYEBROW, None)
    assert gpt_image.build_payload(daily, pl, [prod], values)["day_label"] == "В пятницу"


# ── стилист рубрики (§18.4 п.3) ───────────────────────────────────────────────────────────────


def test_stylist_zodiac_tool_prompt_and_payload() -> None:
    assert stylist.tool(False) == stylist.TOOL
    zt = stylist.tool(True)
    assert "hero_id" in zt["input_schema"]["required"]
    assert zt["input_schema"]["properties"]["hero_id"]["type"] == "integer"
    assert "hero_id" not in stylist.TOOL["input_schema"]["properties"]
    body = stylist.build_request("claude-opus-5-5", {"items": []}, max_tokens=3000, zodiac=True)
    assert body["tools"] == [zt]
    assert placeholders.EM_DASH not in body["system"] and placeholders.EM_DASH not in json.dumps(
        zt, ensure_ascii=False
    )
    assert (
        "hero_id" in body["system"]
        and "sign_score" in body["system"]
        and "zodiac" in body["system"]
    )
    assert "zodiac" not in stylist.system_prompt() and "hero_id" not in stylist.system_prompt()
    block = stylist.zodiac_block(zodiac.require("scorpio"))
    assert set(block) == stylist.ZODIAC_KEYS
    pool = {
        1: (
            ShopProduct(id=1, store_id=10, category_key="TOPS_SWEATERS", title="Свитер", attrs={}),
            "TOPS",
        )
    }
    cands = stylist.candidates(pool, None, features={}, store_names={}, scores={1: 0.456})
    assert cands[0].payload()["sign_score"] == 0.46
    assert (
        "sign_score" not in stylist.candidates(pool, None, features={}, store_names={})[0].payload()
    )
    weather = stylist.Weather(
        day=SCORPIO_START, feels_like={"msk": 9}, word="облачно", rain=False, snow=False
    )
    payload = stylist.build_payload(cands, weather, n=3, zodiac=block)
    assert set(payload) == {"date", "weather", "rules", "avoid_moods", "items", "zodiac"}
    assert payload["zodiac"]["sign"] == "scorpio" and payload["zodiac"]["hero_rule"]
    assert set(stylist.build_payload(cands, weather, n=3)) == {
        "date",
        "weather",
        "rules",
        "avoid_moods",
        "items",
    }


def _zodiac_pool() -> dict[int, tuple[ShopProduct, str]]:
    return {
        1: (
            ShopProduct(id=1, store_id=10, category_key="TOPS_SWEATERS", title="Свитер", attrs={}),
            "TOPS",
        ),
        2: (
            ShopProduct(id=2, store_id=20, category_key="BOTTOMS_SKIRTS", title="Юбка", attrs={}),
            "BOTTOMS",
        ),
        3: (
            ShopProduct(
                id=3, store_id=30, category_key="FOOTWEAR_BOOTS", title="Ботинки", attrs={}
            ),
            "FOOTWEAR",
        ),
    }


def _zodiac_answer(hero: Any, mood: str = "Бордовый тебе к лицу") -> dict[str, Any]:
    return {
        "items": [
            {"id": 1, "slot": "TOP"},
            {"id": 2, "slot": "BOTTOM"},
            {"id": 3, "slot": "FOOTWEAR"},
        ],
        "mood": mood,
        "why": "чёрный и кожа",
        "accents": [],
        "hero_id": hero,
    }


def test_stylist_validate_hero_and_soft_horoscope_mood() -> None:
    pool = _zodiac_pool()
    scores = {1: 0.9, 2: 0.6, 3: 0.1}
    cold = stylist.validate(
        _zodiac_answer(1), pool=pool, c=None, n=3, zodiac_scores=scores, hero_min=0.5
    )
    assert not isinstance(cold, str)
    assert (cold.hero_id, cold.hero_source) == (
        1,
        stylist.HERO_STYLIST,
    ) and cold.mood == "Бордовый тебе к лицу"
    srv = stylist.validate(
        _zodiac_answer(3), pool=pool, c=None, n=3, zodiac_scores=scores, hero_min=0.5
    )
    assert not isinstance(srv, str) and (srv.hero_id, srv.hero_source) == (1, stylist.HERO_SERVER)
    none = stylist.validate(
        _zodiac_answer(1),
        pool=pool,
        c=None,
        n=3,
        zodiac_scores={1: 0.2, 2: 0.1, 3: 0.0},
        hero_min=0.5,
    )
    assert none == "no_hero"
    soft = stylist.validate(
        _zodiac_answer(1, "Звёзды сулят удачу в чёрном"),
        pool=pool,
        c=None,
        n=3,
        zodiac_scores=scores,
        hero_min=0.5,
    )
    assert not isinstance(soft, str) and soft.mood is None and soft.hero_id == 1
    # У образа дня (без скоров) гороскопная фраза проходит: линт рубрики его не касается.
    daily = stylist.validate(
        _zodiac_answer(1, "Звёзды сулят удачу в чёрном"), pool=pool, c=None, n=3
    )
    assert not isinstance(daily, str) and daily.mood == "Звёзды сулят удачу в чёрном"
    assert daily.hero_id is None
    # `hero_id` и `hero_source` в `data.stylist` не дублируются.
    out = stylist.StylistOutcome("m", True, hero_id=1, hero_source="stylist").as_data()
    assert "hero_id" not in out and "hero_source" not in out


# ── настройки, расписание, чистые помощники (§18.5, §18.8) ────────────────────────────────────


def test_parse_iso_weekdays_and_settings_guard() -> None:
    assert parse_iso_weekdays("5") == [5]
    assert parse_iso_weekdays("") == [] and parse_iso_weekdays(" , ") == []
    assert parse_iso_weekdays("5, 2,5,7") == [2, 5, 7]
    for bad in ("8", "0", "пн", "1;2", "1.5"):
        with pytest.raises(ValueError, match="AUTOPOST_ZODIAC_WEEKDAYS"):
            parse_iso_weekdays(bad)
    assert Settings.model_fields["autopost_zodiac_weekdays"].default == "5"
    # Владелец 16.10: крон рубрики включён по умолчанию (делает только черновики).
    assert Settings.model_fields["autopost_zodiac_enabled"].default is True
    with pytest.raises(ValueError, match="AUTOPOST_ZODIAC_WEEKDAYS"):
        Settings(_env_file=None, autopost_zodiac_weekdays="9")  # type: ignore[call-arg]
    assert Settings(_env_file=None, autopost_zodiac_weekdays="").autopost_zodiac_weekday_list == []  # type: ignore[call-arg]


def test_pick_weekly_sign_rotation() -> None:
    scorpio = zodiac.require("scorpio")
    # Никто не постился: расстояние 0 — сам сезонный знак; с живым постом у него — Стрелец,
    # дальше по кругу Козерог.
    assert service.pick_weekly_sign(scorpio, set(), {}).key == "scorpio"
    assert service.pick_weekly_sign(scorpio, {"scorpio"}, {}).key == "sagittarius"
    assert service.pick_weekly_sign(scorpio, {"scorpio", "sagittarius"}, {}).key == "capricorn"
    # Все, кроме Весов, уже выходили: минимум по дате последнего поста — Весы («никогда»).
    last = {k: date(2026, 10, 1) for k in ZODIAC_SIGN_KEYS if k != "libra"}
    assert service.pick_weekly_sign(scorpio, set(), last).key == "libra"
    # Все выходили: самый давний первым, при равенстве — ближе по кругу.
    last = {k: date(2026, 10, 1) for k in ZODIAC_SIGN_KEYS}
    last["aries"] = date(2026, 9, 1)
    assert service.pick_weekly_sign(scorpio, set(), last).key == "aries"
    assert service.pick_weekly_sign(scorpio, set(ZODIAC_SIGN_KEYS), {}) is None


def test_next_zodiac_auto_date_and_last_day() -> None:
    # 21.10.2026 — среда: ближайшее по пятницам — 23.10 (это и смена знака).
    assert (
        service.next_zodiac_auto_date(date(2026, 10, 21), [5], today_taken=False) == SCORPIO_START
    )
    assert service.next_zodiac_auto_date(SCORPIO_START, [5], today_taken=False) == SCORPIO_START
    assert service.next_zodiac_auto_date(SCORPIO_START, [5], today_taken=True) == date(2026, 10, 30)
    assert service.next_zodiac_auto_date(date(2026, 10, 24), [], today_taken=False) == date(
        2026, 11, 22
    )
    season = AutopostPost(
        kind="zodiac_look", status="draft", for_date=SCORPIO_START, occasion="season"
    )
    weekly = AutopostPost(
        kind="zodiac_look", status="draft", for_date=SCORPIO_START, occasion="weekly"
    )
    daily = AutopostPost(kind="daily_look", status="draft", for_date=SCORPIO_START)
    assert service.look_last_day(season) == SCORPIO_START == service.look_last_day(daily)
    assert service.look_last_day(weekly) == SCORPIO_START + timedelta(days=2)
    assert service.look_last_day(AutopostPost(kind="deal_done", status="draft")) is None


def test_zodiac_verdict_thresholds_and_notes() -> None:
    full = {g: {"strong": 8, "total": 10} for g in service.LOOK_GROUPS}
    assert service.zodiac_verdict(full, 0.9, 3, 4, cold=True) == ("ok", [])
    thin = {**full, "FOOTWEAR": {"strong": 4, "total": 10}}
    verdict, notes = service.zodiac_verdict(thin, 0.9, 3, 4, cold=True)
    assert verdict == "thin" and notes == ["мало обуви"]
    verdict, notes = service.zodiac_verdict(full, 0.5, 1, 2, cold=False)
    assert verdict == "thin" and notes == ["не размечено 50%", "мало магазинов", "одна hero-вещь"]
    none = {**full, "OUTERWEAR": {"strong": 0, "total": 3}}
    assert service.zodiac_verdict(none, 0.9, 3, 4, cold=True)[0] == "none"
    assert (
        service.zodiac_verdict(none, 0.9, 3, 4, cold=False)[0] == "ok"
    )  # в тепло без верхней одежды
    no_dress = {**full, "DRESSES": {"strong": 0, "total": 0}}
    assert service.zodiac_verdict(no_dress, 0.9, 3, 4, cold=True) == (
        "ok",
        [],
    )  # верх + низ заменяют
    empty = {g: {"strong": 0, "total": 0} for g in service.LOOK_GROUPS}
    verdict, notes = service.zodiac_verdict(empty, 0.0, 0, 0, cold=True)
    assert verdict == "none" and "нет обуви" in notes and "нет hero-вещи" in notes


# ── схема и индексы (§18.2) ───────────────────────────────────────────────────────────────────


async def test_zodiac_indexes_live_sign_and_auto_day(sm: SM) -> None:
    d = SCORPIO_START
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="zodiac_look", status="draft", for_date=d, sign="scorpio", occasion="season"
            )
        )
    with pytest.raises(IntegrityError):  # второй живой на знак
        async with sm() as s, s.begin():
            s.add(
                AutopostPost(
                    kind="zodiac_look",
                    status="approved",
                    for_date=d + timedelta(days=3),
                    sign="scorpio",
                    occasion="manual",
                )
            )
    with pytest.raises(IntegrityError):  # второй автоматический в день
        async with sm() as s, s.begin():
            s.add(
                AutopostPost(
                    kind="zodiac_look", status="draft", for_date=d, sign="libra", occasion="weekly"
                )
            )
    async with sm() as s, s.begin():  # ручной в тот же день проходит; `failed` знак не держит
        s.add(
            AutopostPost(
                kind="zodiac_look", status="draft", for_date=d, sign="libra", occasion="manual"
            )
        )
        s.add(
            AutopostPost(
                kind="zodiac_look",
                status="failed",
                for_date=d + timedelta(days=1),
                sign="virgo",
                occasion="weekly",
            )
        )
        s.add(
            AutopostPost(
                kind="zodiac_look",
                status="draft",
                for_date=d + timedelta(days=1),
                sign="virgo",
                occasion="manual",
            )
        )
    with pytest.raises(IntegrityError):  # `failed` держит день для автоматики, как у образа дня
        async with sm() as s, s.begin():
            s.add(
                AutopostPost(
                    kind="zodiac_look",
                    status="draft",
                    for_date=d + timedelta(days=1),
                    sign="leo",
                    occasion="weekly",
                )
            )
    async with sm() as s, s.begin():  # отклонённый освобождает знак
        first = await s.scalar(select(AutopostPost).where(AutopostPost.sign == "scorpio"))
        assert first is not None
        first.status = "rejected"
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="zodiac_look",
                status="draft",
                for_date=d + timedelta(days=5),
                sign="scorpio",
                occasion="manual",
            )
        )
    for bad in (
        AutopostPost(kind="zodiac_look", status="draft", for_date=d, sign="ophiuchus"),
        AutopostPost(kind="zodiac_look", status="draft", for_date=d, sign="leo", occasion="daily"),
        AutopostPost(kind="moon_look", status="draft", for_date=d),
    ):
        with pytest.raises(IntegrityError):
            async with sm() as s, s.begin():
                s.add(bad)
    with pytest.raises(IntegrityError):  # повод только у шаблонов рубрики
        async with sm() as s, s.begin():
            s.add(
                AutopostTextTemplate(
                    kind="daily_look", name="x", body="{{items}}", occasion="season"
                )
            )
    with pytest.raises(IntegrityError):
        async with sm() as s, s.begin():
            s.add(
                PostLook(public_id="Zz1", for_date=d, temps={}, members=[], title="x", sign="moon")
            )


def test_migration_constants_match_models() -> None:
    mig = _zodiac_migration()
    assert mig.revision == "a9f2c4e7d1b3" and mig.down_revision == "d8a1f3c6e2b7"
    from app.models import autopost as models

    assert mig.KIND_CHECK == models.KIND_CHECK and "zodiac_look" in models.KIND_CHECK
    assert mig.ZODIAC_LIVE_SIGN_WHERE == models.ZODIAC_LIVE_SIGN_WHERE
    assert mig.ZODIAC_DAY_WHERE == models.ZODIAC_DAY_WHERE
    assert all(k in models.SIGN_CHECK for k in ZODIAC_SIGN_KEYS)


# ── генерация (§18.4) ─────────────────────────────────────────────────────────────────────────


async def _zodiac_templates(sm: SM, storage: MemoryStorageProvider) -> None:
    """Сид образа дня и сделок (`_templates`) плюс креатив `zodiac-scene` и три шаблона рубрики."""
    await _templates(sm, storage)
    geo = json.loads((ASSETS / "zodiac-scene.json").read_text())
    png_key = "tgpost/templates/zodiac-scene.png"
    await storage.put(png_key, (ASSETS / "zodiac-scene.png").read_bytes(), "image/png")
    async with sm() as s, s.begin():
        s.add(
            AutopostCreativeTemplate(
                kind="zodiac_look",
                key="zodiac-scene",
                png_key=png_key,
                geometry=geo,
                layouts=geometry.layout_counts(geo),
                sha256="z" * 64,
            )
        )
        for name, occasion, body in _zodiac_migration().SEED_TEMPLATES:
            s.add(AutopostTextTemplate(kind="zodiac_look", name=name, body=body, occasion=occasion))


async def _scorpio_shop(sm: SM, storage: MemoryStorageProvider) -> list[int]:
    """Три товара `_shop` с признаками: джемпер — hero Скорпиона (1.0), юбка слабая (0.2),
    ботильоны без признаков."""
    ids = await _shop(sm, storage)
    async with sm() as s, s.begin():
        prods = {
            p.id: p for p in await s.scalars(select(ShopProduct).where(ShopProduct.id.in_(ids)))
        }
        s.add(
            ShopProductFeatures(
                product_id=ids[0],
                store_id=prods[ids[0]].store_id,
                source="sonnet",
                attrs_confidence=0.9,
                color_primary="BLACK",
                material_look="LEATHER",
                style_tags=["BOLD"],
            )
        )
        s.add(
            ShopProductFeatures(
                product_id=ids[1],
                store_id=prods[ids[1]].store_id,
                source="sonnet",
                attrs_confidence=0.9,
                color_primary="BLUE",
            )
        )
    return ids


def _at(d: date = date(2026, 10, 9)) -> datetime:
    return scheduling.msk_at(d, 7, 29)


async def _gen(
    sm: SM, storage: MemoryStorageProvider, redis: Redis, **kw: Any
) -> AutopostPost | None:
    kw.setdefault("now", _at())
    kw.setdefault("sign", "scorpio")
    kw.setdefault("occasion", "manual")
    return await service.generate_zodiac_look(
        sm, _deps(redis, storage), get_settings(), notify=False, **kw
    )


async def test_generate_zodiac_by_rules_with_hero(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    await _zodiac_templates(sm, mem_storage)
    ids = await _scorpio_shop(sm, mem_storage)
    post = await _gen(sm, mem_storage, redis_client, actor_id=None)
    assert post is not None and post.status == "draft", post and post.fail_reason
    assert post.kind == "zodiac_look" and post.sign == "scorpio" and post.occasion == "manual"
    assert post.for_date == date(2026, 10, 9) and not post.out_of_turn
    assert post.image_key and mem_storage.store[post.image_key][:2] == b"\xff\xd8"
    zod = post.data["zodiac"]
    assert zod == {
        "sign": "scorpio",
        "occasion": "manual",
        "hero_id": ids[0],
        "hero_source": "rules",
        "scores": {str(ids[0]): 1.0, str(ids[1]): 0.2, str(ids[2]): 0.0},
    }
    assert post.data["stylist"]["ok"] is False  # стилист выключен: образ по правилам
    values = post.data["values"]
    assert values["sign_gen"] == "Скорпиона" and values["rubric"] == "Образ для Скорпиона"
    assert values["sign_dates"] == "с 23 октября по 21 ноября" and values["mood"] is None
    # Шаблон без повода (ручная сборка), без `{{mood}}`: «Знак 1».
    assert post.text.startswith("<b>Образ для Скорпиона</b> · с 23 октября по 21 ноября\n")
    assert "Москва +14°" in post.text and "Магазин" not in post.text
    assert placeholders.check_post_text(post.text, AutopostKind.ZODIAC_LOOK) == []
    async with sm() as s:
        pl = await s.get(PostLook, post.post_look_id)
        assert pl is not None and pl.sign == "scorpio"
        assert pl.title == "Образ для Скорпиона, 9 октября"
        assert sorted(m["product_id"] for m in pl.members) == sorted(ids)
        tpl = await s.get(AutopostTextTemplate, post.text_template_id)
        assert tpl is not None and tpl.kind == "zodiac_look" and tpl.occasion is None
        audit = list(
            await s.scalars(
                select(AdminAuditLog).where(
                    AdminAuditLog.action == AdminAuditAction.AUTOPOST_POST_GENERATE
                )
            )
        )
        assert [a.reason for a in audit] == ["zodiac:scorpio:manual"] and audit[
            0
        ].moderator_id is None
        out = await service.post_out(s, mem_storage, get_settings(), post)
    assert out.sign is not None and out.sign.model_dump() == {
        "key": "scorpio",
        "name": "Скорпион",
        "glyph": "♏",
    }
    assert out.occasion == "manual" and out.look is not None
    assert out.look.hero_product_id == ids[0]
    assert {m.product_id: m.sign_score for m in out.look.members} == {
        ids[0]: 1.0,
        ids[1]: 0.2,
        ids[2]: 0.0,
    }
    assert out.gpt_image_reason != "Картинка GPT: только у образа дня."  # путь образа открыт
    assert out.image_subtitle is None and out.packshot_ready is False
    # Живой пост знака — второй запуск ничего не делает (кнопка CRM → 409).
    assert await _gen(sm, mem_storage, redis_client) is None
    # Другой знак и тот же день руками — можно (ручной не держит день).
    other = await _gen(sm, mem_storage, redis_client, sign="libra")
    assert other is not None and other.sign == "libra"
    # Отклонили — знак свободен (новый состав: карантин прячет вещи первого образа, значит failed).
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, post.id)
        assert row is not None
        row.status = "rejected"
    again = await _gen(sm, mem_storage, redis_client)
    assert again is not None and again.sign == "scorpio" and again.id != post.id


async def test_generate_zodiac_without_hero_fails_and_season_template(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    await _zodiac_templates(sm, mem_storage)
    await _shop(sm, mem_storage)  # без признаков: скор 0 у всех
    post = await _gen(sm, mem_storage, redis_client)
    assert post is not None and post.status == "failed"
    # Без признаков нет и вещей в цветах знака: причина про цвета точнее (владелец 16.10).
    assert post.fail_reason == "нет вещей в цветах знака"
    assert post.sign == "scorpio" and post.image_key is None and post.post_look_id is None
    assert post.data["zodiac"]["hero_id"] is None and post.data["zodiac"]["scores"] == {}
    # `failed` не живой: после разметки hero знак собирается, сезонный повод берёт сезонный шаблон.
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, post.id)
        assert row is not None
        prod = await s.scalar(
            select(ShopProduct).where(ShopProduct.category_key == "TOPS_SWEATERS")
        )
        assert prod is not None
        s.add(
            ShopProductFeatures(
                product_id=prod.id,
                store_id=prod.store_id,
                source="sonnet",
                attrs_confidence=0.9,
                color_primary="BLACK",  # hero обязана быть в цвете знака (владелец 16.10)
                material_look="LEATHER",
                style_tags=["MINIMAL"],
            )
        )
    season = await _gen(sm, mem_storage, redis_client, occasion="season", now=_at(SCORPIO_START))
    assert season is not None and season.status == "draft", season and season.fail_reason
    assert season.occasion == "season" and season.text.startswith("<b>Сезон Скорпиона</b>\n")
    async with sm() as s:
        tpl = await s.get(AutopostTextTemplate, season.text_template_id)
        assert tpl is not None and tpl.occasion == "season"
        pl = await s.get(PostLook, season.post_look_id)
        assert pl is not None and pl.title == "Образ для Скорпиона, 23 октября"


async def test_generate_zodiac_no_creative_or_weather(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    await _templates(sm, mem_storage)  # шаблоны образа дня есть, рубрики нет
    await _scorpio_shop(sm, mem_storage)
    post = await _gen(sm, mem_storage, redis_client)
    assert post is not None and post.status == "failed"
    assert post.fail_reason == "нет активного шаблона креатива рубрики"

    with pytest.raises(ValueError):
        await service.generate_zodiac_look(
            sm,
            _deps(redis_client, mem_storage),
            get_settings(),
            sign="ophiuchus",
            occasion="manual",
            notify=False,
        )


async def test_generate_zodiac_without_weather_fails_visibly(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    """Отдельным тестом: погода кэшируется в Valkey по городу, и после первого удачного запроса
    «упавший» провайдер в том же тесте не виден."""
    from app.services.weather import StubWeatherProvider

    class _Down(StubWeatherProvider):
        async def fetch(self, *, lat: float, lon: float) -> Any:
            raise RuntimeError("down")

    await _zodiac_templates(sm, mem_storage)
    deps = service.Deps(redis=redis_client, storage=mem_storage, weather=_Down())
    post = await service.generate_zodiac_look(
        sm, deps, get_settings(), sign="scorpio", occasion="manual", now=_at(), notify=False
    )
    assert post is not None and post.status == "failed" and "погоды" in (post.fail_reason or "")
    assert post.data["zodiac"]["hero_id"] is None


@pytest.mark.parametrize("case", ["stylist", "server", "no_hero", "mood_horoscope"])
async def test_generate_zodiac_with_stylist(
    case: str,
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    stylist_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Стилист рубрики: блок `zodiac` и `sign_score` в payload, инструмент с `hero_id`; hero из
    ответа (`stylist`), слабая hero подменяется сервером (`server`), без годной hero ответ
    отклонён и остаётся образ по правилам с hero (`rules`); гороскопная фраза снимается мягко."""
    await _zodiac_templates(sm, mem_storage)
    ids = await _scorpio_shop(sm, mem_storage)
    box: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        box["body"] = body
        payload = _stylist_payload(req)
        box["payload"] = payload
        items = _pick_by_slot(payload, ["TOP", "BOTTOM", "FOOTWEAR"])
        hero = {"stylist": ids[0], "server": ids[2], "no_hero": ids[0], "mood_horoscope": ids[0]}[
            case
        ]
        mood = (
            "Звёзды говорят носить чёрное" if case == "mood_horoscope" else "Бордовый тебе к лицу"
        )
        reply = _tool_reply(items, mood, "чёрный и кожа").json()
        reply["content"][1]["input"]["hero_id"] = hero
        reply["content"][1]["input"]["accents"] = []
        return httpx.Response(200, json=reply)

    if case == "no_hero":
        # Порог hero выше любого скора: ответ отклонён, но образ по правилам всё равно с hero
        # (правила ставят свой порог `strong`, здесь он тот же — поднимаем оба через профиль).
        monkeypatch.setattr(
            zodiac,
            "THRESHOLDS",
            zodiac.Thresholds(strong=0.5, hero=0.7, min_group_after_exclusions=4, near=0.25),
        )
        monkeypatch.setattr(service.stylist, "pick_hero", lambda *a, **k: None)
    seen = _fake_stylist(monkeypatch, handler)
    post = await _gen(sm, mem_storage, redis_client)
    assert post is not None and post.status == "draft", post and post.fail_reason
    assert len(seen) == 1
    body = box["body"]
    tool = body["tools"][0]
    assert "hero_id" in tool["input_schema"]["required"] and "hero_id" in body["system"]
    payload = box["payload"]
    assert payload["zodiac"]["sign"] == "scorpio" and payload["zodiac"]["name"] == "Скорпион"
    assert "Магазин" not in json.dumps(payload, ensure_ascii=False)
    scores = {it["id"]: it["sign_score"] for it in payload["items"]}
    assert scores == {ids[0]: 1.0, ids[1]: 0.2, ids[2]: 0.0}
    assert "trends" not in payload
    zod = post.data["zodiac"]
    if case == "stylist":
        assert (zod["hero_id"], zod["hero_source"]) == (ids[0], "stylist")
        assert (
            post.data["stylist"]["ok"] is True
            and post.data["values"]["mood"] == "Бордовый тебе к лицу"
        )
        assert post.text.startswith("Бордовый тебе к лицу\n")  # «Знак 2» с `{{mood}}`
    elif case == "server":
        assert (zod["hero_id"], zod["hero_source"]) == (ids[0], "server")
        assert post.data["stylist"]["ok"] is True
    elif case == "no_hero":
        assert post.data["stylist"] == {
            "model": "claude-opus-5-5",
            "ok": False,
            "reason": "no_hero",
            "why": None,
        }
        assert (zod["hero_id"], zod["hero_source"]) == (ids[0], "rules")
        assert post.data["values"]["mood"] is None
    else:
        assert post.data["stylist"]["ok"] is True and post.data["values"]["mood"] is None
        assert (zod["hero_id"], zod["hero_source"]) == (ids[0], "stylist")
        assert not post.text.startswith("Звёзды")
    assert "hero_id" not in post.data["stylist"]
    assert placeholders.check_post_text(post.text, AutopostKind.ZODIAC_LOOK) == []


async def test_zodiac_pool_extra_and_exclusions_in_generation(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    """Добор под знак: вещь с кодом профиля без сохранений попадает в пул через SQL-предфильтр;
    вещь с кодом из `avoid` не добирается и не становится hero."""
    await _zodiac_templates(sm, mem_storage)
    ids = await _shop(sm, mem_storage)
    async with sm() as s, s.begin():
        top = await s.get(ShopProduct, ids[0])
        assert top is not None
        extra: dict[str, int] = {}
        for key, (cat, feat) in {
            "leather": (
                "TOPS_SHIRTS",
                {"color_primary": "BLACK", "material_look": "LEATHER", "style_tags": ["BOLD"]},
            ),
            "pink": (
                "TOPS_TOPS",
                {"color_primary": "PINK", "style_tags": ["BOLD"], "material_look": "LEATHER"},
            ),
        }.items():
            preview = f"shop/{top.store_id}/{key}/p.jpg"
            await mem_storage.put(preview, _jpeg(), "image/jpeg")
            p = ShopProduct(
                store_id=top.store_id,
                external_key=key,
                title=f"Вещь {key}",
                price=1990,
                pictures=[{"src": f"https://cdn.example/{key}.jpg", "preview_key": preview}],
                out_url="https://ad.example/g/?subid={subid}",
                status="ACTIVE",
                category_key=cat,
            )
            s.add(p)
            await s.flush()
            s.add(
                ShopProductFeatures(
                    product_id=p.id,
                    store_id=top.store_id,
                    source="sonnet",
                    attrs_confidence=0.9,
                    **feat,
                )
            )
            extra[key] = p.id
    async with sm() as s:
        pool, boxed = await service._look_pool(s, _at())
        assert set(pool) == set(ids) | set(extra.values())  # популярные берут всех (окно 12)
        pool = {pid: v for pid, v in pool.items() if pid in ids}
        added = await service._zodiac_pool_extra(
            s, _at(), pool, boxed, zodiac.require("scorpio"), None
        )
    assert added == 1 and extra["leather"] in pool and extra["pink"] not in pool
    post = await _gen(sm, mem_storage, redis_client)
    assert post is not None and post.status == "draft", post and post.fail_reason
    zod = post.data["zodiac"]
    assert zod["hero_id"] == extra["leather"] and zod["hero_source"] == "rules"
    assert str(extra["pink"]) not in zod["scores"]


# ── расписание, `tick`, крон (§18.5) ──────────────────────────────────────────────────────────


async def test_zodiac_schedule_after_daily_look_and_counts_as_busy(
    sm: SM, autopost_on: None
) -> None:
    today = scheduling.msk_date(datetime.now(UTC))
    s = get_settings()
    async with sm() as session, session.begin():
        daily = AutopostPost(kind="daily_look", status="draft", for_date=today)
        zod = AutopostPost(
            kind="zodiac_look", status="draft", for_date=today, sign="scorpio", occasion="weekly"
        )
        deal = AutopostPost(kind="deal_done", status="draft")
        manual = AutopostPost(
            kind="zodiac_look", status="draft", for_date=today, sign="leo", occasion="manual"
        )
        session.add_all([daily, zod, deal, manual])
    morning = scheduling.msk_at(today, 7)
    async with sm() as session:
        # Владелец 16.10: собранный кнопкой пост рубрики уходит сразу после одобрения, как
        # внеочередной образ, и слоты остальных не двигает (его нет в `_busy_times`).
        manual = await session.get(AutopostPost, 4)
        assert manual is not None and manual.occasion == "manual"
        assert await service._schedule(session, s, manual, now=morning) == morning
        manual.status, manual.scheduled_for = "approved", morning
        await session.commit()
        assert morning not in await service._busy_times(session, s, exclude_id=0)
        zod = await session.get(AutopostPost, 2)
        assert zod is not None and zod.kind == "zodiac_look"
        # Образ дня в черновике держит 09:00 — рубрика встаёт после него с паузой.
        assert await service._schedule(session, s, zod, now=morning) == scheduling.msk_at(today, 11)
        daily = await session.get(AutopostPost, 1)
        assert daily is not None
        daily.status = "rejected"
        await session.commit()
        # Без образа дня — начало окна, без правила «не раньше 11:00» (оно у сделок).
        assert await service._schedule(session, s, zod, now=morning) == scheduling.msk_at(today, 9)
        zod.status, zod.scheduled_for = "approved", scheduling.msk_at(today, 9)
        await session.commit()
        deal = await session.get(AutopostPost, 3)
        assert deal is not None
        # Сделка видит пост рубрики в `taken`: 11:00 занято паузой от 09:00 — ровно 11:00.
        assert await service._schedule(session, s, deal, now=morning) == scheduling.msk_at(
            today, 11
        )
        zod.scheduled_for = scheduling.msk_at(today, 11)
        await session.commit()
        assert await service._schedule(session, s, deal, now=morning) == scheduling.msk_at(
            today, 13
        )
        # Внеочередной режим рубрике недоступен: флаг у неё всегда false, слот считается.
        assert zod.out_of_turn is False


async def test_tick_expires_zodiac_season_and_two_day_posts(
    sm: SM, mem_storage: MemoryStorageProvider, redis_client: Redis, autopost_on: None
) -> None:
    d = SCORPIO_START
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="zodiac_look", status="draft", for_date=d, sign="scorpio", occasion="season"
            )
        )
        s.add(
            AutopostPost(
                kind="zodiac_look", status="draft", for_date=d, sign="libra", occasion="manual"
            )
        )
        s.add(
            AutopostPost(
                kind="zodiac_look",
                status="approved",
                for_date=d + timedelta(days=1),
                sign="virgo",
                occasion="weekly",
            )
        )
    args = (sm, redis_client, mem_storage, get_settings())
    stats = await service.tick(*args, now=scheduling.msk_at(d, 23, 29))
    assert stats["zodiac_expired"] == 0 and stats["expired"] == 0
    stats = await service.tick(*args, now=scheduling.msk_at(d, 23, 59))
    assert stats["zodiac_expired"] == 1
    async with sm() as s:
        rows = {p.sign: p for p in await s.scalars(select(AutopostPost))}
    assert (
        rows["scorpio"].status == "expired"
        and rows["scorpio"].fail_reason == "не одобрен до конца дня смены знака"
    )
    assert rows["libra"].status == "draft" and rows["virgo"].status == "approved"
    stats = await service.tick(*args, now=scheduling.msk_at(d + timedelta(days=2), 23, 29))
    assert stats["zodiac_expired"] == 0
    stats = await service.tick(*args, now=scheduling.msk_at(d + timedelta(days=2), 23, 59))
    assert stats["zodiac_expired"] == 1  # ручной от 23.10
    stats = await service.tick(*args, now=scheduling.msk_at(d + timedelta(days=3), 23, 59))
    assert stats["zodiac_expired"] == 1  # «знак дня» от 24.10
    async with sm() as s:
        rows = {p.sign: p for p in await s.scalars(select(AutopostPost))}
    assert rows["libra"].fail_reason == "не одобрен за два дня: погода устарела"
    assert rows["virgo"].status == "expired" and rows["virgo"].scheduled_for is None


async def test_zodiac_retry_day_passed(
    sm: SM, mem_storage: MemoryStorageProvider, autopost_on: None
) -> None:
    await mem_storage.put("tgpost/posts/z.jpg", _jpeg(), "image/jpeg")
    today = scheduling.msk_date(datetime.now(UTC))
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="zodiac_look",
                status="failed",
                for_date=today - timedelta(days=2),
                sign="leo",
                occasion="manual",
                image_key="tgpost/posts/z.jpg",
            )
        )
        s.add(
            AutopostPost(
                kind="zodiac_look",
                status="failed",
                for_date=today - timedelta(days=3),
                sign="virgo",
                occasion="weekly",
                image_key="tgpost/posts/z.jpg",
            )
        )
    from app.core.errors import AppError

    async with sm() as s:
        p = await service.retry(
            s, get_settings(), post_id=1, actor_id=None, actor_ip=None, enqueue=None
        )
        assert p.status == "approved"  # `for_date + 2` ещё сегодня
    async with sm() as s:
        with pytest.raises(AppError) as exc:
            await service.retry(
                s, get_settings(), post_id=2, actor_id=None, actor_ip=None, enqueue=None
            )
        assert exc.value.error == "autopost_day_passed"


async def test_zodiac_auto_decisions(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Таблица решений §18.5: флаг, сезон (побеждает будний день), повтор дня, «знак дня» по
    ротации, ручной пост закрывает день, пустые WEEKDAYS."""
    from app.workers import autopost as worker

    s = get_settings()
    await _zodiac_templates(sm, mem_storage)
    await _scorpio_shop(sm, mem_storage)
    deps = _deps(redis_client, mem_storage)
    monkeypatch.setattr(s, "autopost_zodiac_enabled", False)
    monkeypatch.setattr(s, "autopost_zodiac_weekdays", "5")
    assert await service.generate_zodiac_auto(sm, deps, s, now=_at(SCORPIO_START)) == "disabled"
    assert await worker.autopost_generate_zodiac({}) == "disabled"
    monkeypatch.setattr(s, "autopost_zodiac_enabled", True)
    monkeypatch.setattr(s, "autopost_enabled", False)
    assert await worker.autopost_generate_zodiac({}) == "disabled"  # общий флаг автопостинга
    monkeypatch.setattr(s, "autopost_enabled", True)
    # 23.10 — пятница и первый день Скорпиона: побеждает сезон.
    drafts: list[int] = []

    async def _hook(post: AutopostPost) -> None:
        drafts.append(post.id)

    assert (
        await service.generate_zodiac_auto(sm, deps, s, now=_at(SCORPIO_START), on_draft=_hook)
        == "season"
    )
    async with sm() as session:
        post = await session.scalar(select(AutopostPost).where(AutopostPost.kind == "zodiac_look"))
        assert post is not None and post.sign == "scorpio" and post.occasion == "season"
        assert post.status == "draft" and drafts == [post.id]
    # Повтор того же дня — день занят.
    assert await service.generate_zodiac_auto(sm, deps, s, now=_at(SCORPIO_START)) == "covered"
    # Суббота — не день рубрики.
    assert await service.generate_zodiac_auto(sm, deps, s, now=_at(date(2026, 10, 24))) == "skip"
    # Следующая пятница: «знак дня» — Стрелец (ближайший вперёд от сезонного; у Скорпиона живой).
    assert await service.generate_zodiac_auto(sm, deps, s, now=_at(date(2026, 10, 30))) == "weekly"
    async with sm() as session:
        weekly = await session.scalar(
            select(AutopostPost)
            .where(AutopostPost.occasion == "weekly")
            .order_by(AutopostPost.id.desc())
        )
        assert (
            weekly is not None
            and weekly.sign == "sagittarius"
            and weekly.for_date == date(2026, 10, 30)
        )
        # Без hero для Стрельца пост `failed`, но день он держит.
        assert weekly.status == "failed"
    assert await service.generate_zodiac_auto(sm, deps, s, now=_at(date(2026, 10, 30))) == "covered"
    # Ручной пост сегодняшнего дня закрывает автоматику («включая ручной»).
    async with sm() as session, session.begin():
        session.add(
            AutopostPost(
                kind="zodiac_look",
                status="draft",
                for_date=date(2026, 11, 6),
                sign="leo",
                occasion="manual",
            )
        )
    assert await service.generate_zodiac_auto(sm, deps, s, now=_at(date(2026, 11, 6))) == "covered"
    # Пустые WEEKDAYS — только сезонные посты.
    monkeypatch.setattr(s, "autopost_zodiac_weekdays", "")
    assert await service.generate_zodiac_auto(sm, deps, s, now=_at(date(2026, 11, 13))) == "skip"
    assert await service.generate_zodiac_auto(sm, deps, s, now=_at(date(2026, 11, 22))) in (
        "season",
        "covered",
    )
    # Гонка двух кронов: второй упирается в индекс дня и выходит «covered», файл не висит.
    async with sm() as session, session.begin():
        for p in await session.scalars(select(AutopostPost)):
            p.status = "rejected"
    monkeypatch.setattr(s, "autopost_zodiac_weekdays", "5")
    keys_before = set(mem_storage.store)

    async def _taken(session: AsyncSession, d: date) -> bool:
        return False

    monkeypatch.setattr(service, "_zodiac_day_taken", _taken)
    first = await service.generate_zodiac_auto(sm, deps, s, now=_at(date(2026, 12, 4)))
    second = await service.generate_zodiac_auto(sm, deps, s, now=_at(date(2026, 12, 4)))
    assert first == "weekly" and second == "covered"
    async with sm() as session:
        n = await session.scalar(
            select(AutopostPost.id).where(
                AutopostPost.for_date == date(2026, 12, 4), AutopostPost.status != "rejected"
            )
        )
        assert n is not None
    # Файлы второго (если он дошёл до рендера) удалены: новых ключей не больше одного креатива.
    assert len(set(mem_storage.store) - keys_before) <= 1


# ── API (§18.8) и приложение ──────────────────────────────────────────────────────────────────


async def test_zodiac_page_shape_and_coverage_cache(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, mod, _ = crm
    s = get_settings()
    await redis_client.delete(service.ZODIAC_COVERAGE_KEY)
    monkeypatch.setattr(s, "autopost_zodiac_enabled", False)
    monkeypatch.setattr(s, "autopost_zodiac_weekdays", "5")
    await _zodiac_templates(sm, mem_storage)
    await _scorpio_shop(sm, mem_storage)
    calls: list[int] = []
    real = service.zodiac_coverage

    async def _counted(*a: Any, **k: Any) -> dict[str, dict[str, Any]]:
        calls.append(1)
        return await real(*a, **k)

    monkeypatch.setattr(service, "zodiac_coverage", _counted)
    viewer = await _user(sm, "+79990009101")
    assert (await api.get("/admin/autopost/zodiac", headers=_auth(viewer))).status_code == 403
    r = await api.get("/admin/autopost/zodiac", headers=_auth(mod))
    assert r.status_code == 200, r.text
    body = r.json()
    today = scheduling.msk_date(datetime.now(UTC))
    assert body["today"] == today.isoformat()
    assert body["season"]["key"] == zodiac.sign_for(today).key
    assert body["next"]["key"] == zodiac.next_change(today)[0].key
    assert body["schedule"] == {
        "enabled": False,
        "autopost_enabled": True,
        "weekdays": [5],
        "next_auto": None,
    }
    assert [x["key"] for x in body["signs"]] == list(ZODIAC_SIGN_KEYS)
    assert sum(x["is_season"] for x in body["signs"]) == 1
    sc = next(x for x in body["signs"] if x["key"] == "scorpio")
    assert sc["dates_text"] == "с 23 октября по 21 ноября" and sc["glyph"] == "♏"
    assert set(sc["coverage"]) == {
        "groups",
        "tagged_share",
        "hero_candidates",
        "connectors",
        "verdict",
        "notes",
    }
    assert set(sc["coverage"]["groups"]) == set(service.LOOK_GROUPS)
    assert sc["coverage"]["groups"]["TOPS"] == {"strong": 1, "total": 1}
    assert sc["coverage"]["hero_candidates"] == 1 and sc["coverage"]["verdict"] == "none"
    assert sc["coverage"]["tagged_share"] == pytest.approx(0.67)
    assert "мало обуви" in sc["coverage"]["notes"] or "нет обуви" in sc["coverage"]["notes"]
    assert sc["live_post"] is None and sc["last_post"] is None and sc["posts_total"] == 0
    assert len(calls) == 1
    # Второй запрос — из кэша Valkey (5 минут), покрытие не пересчитывается.
    r2 = await api.get("/admin/autopost/zodiac", headers=_auth(mod))
    assert r2.status_code == 200 and len(calls) == 1
    assert await redis_client.ttl(service.ZODIAC_COVERAGE_KEY) > 0
    # Автоматика включена — ближайший автопост есть (пятница или смена знака).
    monkeypatch.setattr(s, "autopost_zodiac_enabled", True)
    r3 = await api.get("/admin/autopost/zodiac", headers=_auth(mod))
    nxt = date.fromisoformat(r3.json()["schedule"]["next_auto"])
    assert nxt >= today and (nxt.isoweekday() == 5 or zodiac.season_bounds(nxt)[0] == nxt)
    await redis_client.delete(service.ZODIAC_COVERAGE_KEY)


async def test_generate_endpoint_zodiac_and_lints(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
) -> None:
    api, mod, _ = crm
    h = _auth(mod)
    await _zodiac_templates(sm, mem_storage)
    ids = await _scorpio_shop(sm, mem_storage)
    viewer = await _user(sm, "+79990009102")
    r = await api.post(
        "/admin/autopost/generate",
        json={"kind": "zodiac_look", "sign": "scorpio"},
        headers=_auth(viewer),
    )
    assert r.status_code == 403
    r = await api.post(
        "/admin/autopost/generate", json={"kind": "zodiac_look", "sign": "ophiuchus"}, headers=h
    )
    assert r.status_code == 422
    r = await api.post("/admin/autopost/generate", json={"kind": "zodiac_look"}, headers=h)
    assert r.status_code == 422
    r = await api.post(
        "/admin/autopost/generate",
        json={"kind": "zodiac_look", "sign": "scorpio", "out_of_turn": True},
        headers=h,
    )
    assert r.status_code == 422
    r = await api.post(
        "/admin/autopost/generate", json={"kind": "zodiac_look", "sign": "scorpio"}, headers=h
    )
    assert r.status_code == 200, r.text
    post = r.json()
    assert post["kind"] == "zodiac_look" and post["status"] == "draft", post["fail_reason"]
    assert (
        post["sign"] == {"key": "scorpio", "name": "Скорпион", "glyph": "♏"}
        and post["occasion"] == "manual"
    )
    assert post["look"]["hero_product_id"] == ids[0]
    assert post["look"]["members"][0]["sign_score"] is not None
    assert post["out_of_turn"] is False and post["post_look_public_id"]
    # Повтор — у знака живой пост.
    r = await api.post(
        "/admin/autopost/generate", json={"kind": "zodiac_look", "sign": "scorpio"}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_sign_busy"
    # Очередь по виду и страница знаков видят пост.
    r = await api.get("/admin/autopost/posts?kind=zodiac_look", headers=h)
    assert (
        r.status_code == 200
        and r.json()["total"] == 1
        and r.json()["items"][0]["sign"]["key"] == "scorpio"
    )
    assert (await api.get("/admin/autopost/posts?kind=daily_look", headers=h)).json()["total"] == 0
    await redis_client.delete(service.ZODIAC_COVERAGE_KEY)
    r = await api.get("/admin/autopost/zodiac", headers=h)
    sc = next(x for x in r.json()["signs"] if x["key"] == "scorpio")
    assert sc["live_post"]["id"] == post["id"] and sc["live_post"]["occasion"] == "manual"
    assert sc["last_post"]["status"] == "draft" and sc["posts_total"] == 1
    await redis_client.delete(service.ZODIAC_COVERAGE_KEY)
    # Аудит с причиной.
    async with sm() as s:
        audit = await s.scalar(
            select(AdminAuditLog).where(
                AdminAuditLog.action == AdminAuditAction.AUTOPOST_POST_GENERATE
            )
        )
        assert (
            audit is not None
            and audit.reason == "zodiac:scorpio:manual"
            and audit.moderator_id == mod
        )
    # Линт текста поста рубрики: гороскоп → 422; у образа дня то же слово проходит.
    r = await api.patch(
        f"/admin/autopost/posts/{post['id']}",
        json={"text": "Скорпион, звёзды говорят носить чёрное", "version": post["version"]},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["error"] == "autopost_banned_word"
    r = await api.patch(
        f"/admin/autopost/posts/{post['id']}",
        json={"text": "Скорпион: чёрный и кожа.", "version": post["version"]},
        headers=h,
    )
    assert r.status_code == 200
    # Подпись на картинке у рубрики редактируется (путь образа), с тем же линтом.
    r = await api.put(
        f"/admin/autopost/posts/{post['id']}/image-subtitle",
        json={"subtitle": "Удачный образ", "version": r.json()["version"]},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["error"] == "autopost_banned_word"
    # Плейсхолдеры и шаблоны: реестр знака, повод, линт.
    r = await api.get("/admin/autopost/placeholders?kind=zodiac_look", headers=h)
    assert {p["name"] for p in r.json()} == placeholders.names(AutopostKind.ZODIAC_LOOK)
    assert next(p for p in r.json() if p["name"] == "sign")["required"] is True
    r = await api.post(
        "/admin/autopost/text-templates",
        json={
            "kind": "zodiac_look",
            "name": "z",
            "body": "Гороскоп для {{sign_gen}}",
            "is_active": True,
        },
        headers=h,
    )
    assert r.status_code == 422 and r.json()["error"] == "autopost_banned_word"
    r = await api.post(
        "/admin/autopost/text-templates",
        json={
            "kind": "daily_look",
            "name": "d",
            "body": "{{items}}",
            "is_active": True,
            "occasion": "season",
        },
        headers=h,
    )
    assert r.status_code == 422 and r.json()["error"] == "autopost_occasion_unsupported"
    r = await api.post(
        "/admin/autopost/text-templates",
        json={
            "kind": "zodiac_look",
            "name": "z2",
            "body": "Сезон {{sign_gen}}: {{items}}",
            "is_active": True,
            "occasion": "season",
        },
        headers=h,
    )
    assert (
        r.status_code == 201
        and r.json()["occasion"] == "season"
        and r.json()["kind"] == "zodiac_look"
    )
    tid = r.json()["id"]
    r = await api.patch(f"/admin/autopost/text-templates/{tid}", json={"occasion": None}, headers=h)
    assert r.status_code == 200 and r.json()["occasion"] is None
    r = await api.patch(f"/admin/autopost/text-templates/{tid}", json={"name": "z3"}, headers=h)
    assert r.json()["occasion"] is None and r.json()["name"] == "z3"
    r = await api.get("/admin/autopost/text-templates?kind=zodiac_look", headers=h)
    assert [t["occasion"] for t in r.json()] == ["season", None, None, None]
    # Образ дня по-прежнему только супер-админ без `out_of_turn`; у рубрики — модератор.
    r = await api.post(
        "/admin/autopost/text-templates/preview",
        json={"kind": "zodiac_look", "body": "{{sign_dat}} к лицу {{items}}"},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["warnings"] == [] and "Скорпиону" in r.json()["text"]


async def test_post_looks_latest_excludes_zodiac_and_exposes_sign(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    ids = await _shop(sm, mem_storage)
    viewer = await _user(sm, "+79990009103")
    now = datetime.now(UTC)
    async with sm() as s, s.begin():
        zl = PostLook(
            public_id="ZodiacLook1",
            for_date=SCORPIO_START,
            temps={"msk": 9, "kzn": 7, "spb": 8},
            members=[{"product_id": ids[0], "slot": "TOP"}],
            title="Образ для Скорпиона, 23 октября",
            sign="scorpio",
        )
        s.add(zl)
        await s.flush()
        s.add(
            AutopostPost(
                kind="zodiac_look",
                status="published",
                post_look_id=zl.id,
                for_date=SCORPIO_START,
                sign="scorpio",
                occasion="season",
                published_at=now - timedelta(hours=1),
            )
        )
    r = await api.get("/post-looks/latest", headers=_auth(viewer))
    assert r.status_code == 200 and r.json() is None  # PM 18: запасной показ без рубрики
    r = await api.get("/post-looks/ZodiacLook1", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sign"] == {"key": "scorpio", "name": "Скорпион", "glyph": "♏"}
    assert body["occasion"] == "season" and body["archetype"] == zodiac.require("scorpio").archetype
    assert body["title"] == "Образ для Скорпиона, 23 октября"
    async with sm() as s, s.begin():
        dl = PostLook(
            public_id="DailyLook01", for_date=SCORPIO_START, temps={}, members=[], title="Образ дня"
        )
        s.add(dl)
        await s.flush()
        s.add(
            AutopostPost(
                kind="daily_look",
                status="published",
                post_look_id=dl.id,
                for_date=SCORPIO_START,
                published_at=now - timedelta(hours=3),
            )
        )
    r = await api.get("/post-looks/latest", headers=_auth(viewer))
    assert r.json()["public_id"] == "DailyLook01" and r.json()["sign"] is None
    assert r.json()["occasion"] is None and r.json()["archetype"] is None


async def test_recent_moods_include_zodiac(sm: SM) -> None:
    async with sm() as s, s.begin():
        s.add(
            AutopostPost(
                kind="daily_look",
                status="published",
                for_date=date(2026, 10, 8),
                data={"values": {"mood": "уютно"}},
            )
        )
        s.add(
            AutopostPost(
                kind="zodiac_look",
                status="draft",
                for_date=date(2026, 10, 9),
                sign="leo",
                occasion="manual",
                data={"values": {"mood": "ярко"}},
            )
        )
        s.add(AutopostPost(kind="deal_done", status="draft", data={"values": {"mood": "сделка"}}))
    async with sm() as s:
        assert await service._recent_moods(s) == ["ярко", "уютно"]


def test_profiles_json_untouched_by_loader() -> None:
    """Загрузчик не правит файл и держит копию: `by_key` отдаёт тот же объект, что `profiles()`."""
    raw = _raw_profiles()
    assert copy.deepcopy(raw) == _raw_profiles()
    assert zodiac.by_key("scorpio") is zodiac.profiles()[7]
