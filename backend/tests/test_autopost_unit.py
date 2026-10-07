"""Автопостинг (D-175/D-176): чистые части без базы — реестр и проверки шаблонов, подстановка,
слова, белый список данных сделки, геометрия и детерминированный рендер, ссылки кнопок, окно и
интервал публикации, классификация ответов Telegram."""

from __future__ import annotations

import importlib.util
import io
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from app.core.config import get_settings
from app.models.enums import AutopostKind
from app.services.autopost import (
    geometry,
    links,
    placeholders,
    render,
    scheduling,
    telegram,
    wording,
)
from app.services.autopost.service import deal_values, look_values
from app.services.geo import CITY_CENTERS

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "autopost"


def _migration() -> Any:
    path = next((ROOT / "alembic" / "versions").glob("*_autopost_tg_d175_d176.py"))
    spec = importlib.util.spec_from_file_location("autopost_migration", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── реестр и проверки шаблонов ────────────────────────────────────────────────────────────────


def test_seed_templates_pass_every_check() -> None:
    """Сид §8 проходит ту же проверку, что и правка из CRM."""
    seeds = _migration().SEED_TEMPLATES
    assert len(seeds) == 10
    for kind, _name, body in seeds:
        assert placeholders.check_template(AutopostKind(kind), body) == [], body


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
    assert wording.city_in("Тверь") is None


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


# ── геометрия и рендер ────────────────────────────────────────────────────────────────────────


def _jpeg(color: tuple[int, int, int], size: tuple[int, int] = (300, 400)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def test_shipped_creatives_are_valid() -> None:
    """Шаблоны из `scripts/autopost_make_templates.py`: раскладка по числу вещей в ключе."""
    for key, kind, n in (
        ("look-2", AutopostKind.DAILY_LOOK, 2),
        ("look-3", AutopostKind.DAILY_LOOK, 3),
        ("look-4", AutopostKind.DAILY_LOOK, 4),
        ("deal-1", AutopostKind.DEAL_DONE, 1),
    ):
        geo = json.loads((ASSETS / f"{key}.json").read_text())
        assert geometry.validate(geo) == kind
        assert geometry.layout_counts(geo) == [n]
        assert (ASSETS / f"{key}.png").exists() and (ASSETS / f"{key}.mask.png").exists()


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
    geo = json.loads((ASSETS / "look-3.json").read_text())
    mutate(geo)
    with pytest.raises(geometry.GeometryError, match=fragment):
        geometry.validate(geo)


def test_render_is_deterministic_and_jpeg() -> None:
    geo = json.loads((ASSETS / "look-3.json").read_text())
    png = (ASSETS / "look-3.png").read_bytes()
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
        r, g, bl = im.convert("RGB").getpixel((60 + 235, 260 + 350))  # type: ignore[misc]
        assert r > 150 and g < 80 and bl < 80
    with pytest.raises(render.RenderError):
        render.render(png, geo, photos[:2], texts)  # раскладки под 2 нет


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
