"""D-182, анкета «Твой мудборд» (спека docs/research/mood-2026-10-10, контракт `contract.md`).

Публичные ручки: кука черновика (атрибуты, чужая и протухшая кука = 404), заголовок
`X-Moodboard`, флаг, honeypot и тайминг, лимиты по IP, мерж разделов ответов и по одному
негативному на каждое правило схем, фото (тип, размер, замена, поворот по EXIF), отправка
(полнота, капча, кука гаснет). Ретеншн (обезличивание, удаление черновика, сироты в S3) на
`MemoryStorageProvider`. CRM: права модератора и супер-админа, журнал просмотров фото, дубль,
воронка, экспорт с именами для `bridge.py`. Сеть не нужна: капча подменяется.
"""

from __future__ import annotations

import asyncio
import io
import json
import warnings
import zipfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import moodboard as moodboard_api
from app.core import ratelimit
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models.admin_audit_log import AdminAuditLog
from app.models.enums import AdminAuditAction, MoodboardStatus
from app.models.moodboard import MoodboardApplication
from app.models.user import User
from app.services import moodboard_package as pkg
from app.services import moodboard_service as svc
from app.services import moodboard_vocab as vocab
from app.services.captcha_service import CaptchaService
from app.services.storage import MemoryStorageProvider, S3StorageProvider, cache_control_for
from app.workers.retention import purge_moodboard, purge_orphan_moodboard_photos

SM = async_sessionmaker[AsyncSession]
H = {"X-Moodboard": "1"}
BODY: dict[str, Any] = {
    "telegram": "@Masha_Style",
    "email": " Masha@Example.ru ",
    "name": "Маша",
    "consent": True,
    "captcha_token": None,
    "captcha_unavailable": False,
    "hp_website": "",
    "form_open_ms": 25_000,
    "utm_source": "tg",
}
FULL_ANSWERS: dict[str, Any] = {
    "styles": [
        {
            "n": 1,
            "reaction": "self_style",
            "occasions": ["everyday", "other"],
            "occasion_other": "на выставки",
            "wearing": "sometimes",
            "liked": "простые линии",
        },
        {"n": 3, "reaction": "aesthetic_like", "liked": "кружево"},
        {"n": 6, "reaction": "not_for_me", "liked": "вышивка", "disliked": "бахрома"},
    ],
    "details": {"form": "soft", "texture": "both", "decor": "laconic"},
    "self_answers": {
        "S1": {"options": ["calm", "free"]},
        "S2": {"options": ["unusual"], "where": ["evening"]},
        "S5": {"options": ["one_accent"]},
        "S7": {"options": ["doll"], "too_much": "банты везде"},
    },
    "places": [
        {
            "space": "forest",
            "variety": "mixed",
            "relevance": "self",
            "atmosphere": "cool_foggy",
            "main": ["air"],
        },
    ],
    "colors": {
        "favorite": [{"slug": "sage"}, {"own": "графитовый с синевой"}],
        "avoid": "болотный",
        "comparisons": [{"id": "QP-VALUE", "answer": "right", "confidence": "unsure"}],
        "observations": {"metal": "silver"},
    },
    "photo": {"portrait_use": True},
    "animals": {"me": [{"slug": "koshka", "type": "oriental"}], "features": ["gaze"]},
    "plants": {"items": [{"slug": "hellebore", "relevance": "self", "refine": ["shade"]}]},
    "final": {"main_association": "Туманный лес"},
}


@pytest.fixture(autouse=True)
def moodboard_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Флаг включён, капча выключена (личный `.env` не должен решать за тест), лимиты по IP
    просторные — тесты про 429 закручивают нужную константу сами."""
    s = get_settings()
    monkeypatch.setattr(s, "moodboard_enabled", True)
    monkeypatch.setattr(s, "moodboard_cookie_secure", True)
    monkeypatch.setattr(s, "captcha_enabled", False)
    monkeypatch.setattr(ratelimit, "MOODBOARD_IP_BURST", 100)
    monkeypatch.setattr(ratelimit, "MOODBOARD_IP_PER_DAY", 100)


@pytest.fixture
def captcha_on(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Капча включена, проверка токена подменена: «ok-…» проходит, остальное нет."""
    s = get_settings()
    monkeypatch.setattr(s, "captcha_enabled", True)
    monkeypatch.setattr(s, "smartcaptcha_server_key", "srv-key-123")
    seen: list[str] = []

    async def verify(self: CaptchaService, token: str | None, ip: str | None = None) -> bool:
        seen.append(token or "")
        return bool(token and token.startswith("ok-"))

    monkeypatch.setattr(CaptchaService, "verify", verify)
    return seen


def _at(seconds: float = 0) -> str:
    """Время события относительно «сейчас»: вне ±суток события отбрасываются (tester L1)."""
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()


def _cookie(r: httpx.Response) -> str:
    for line in r.headers.get_list("set-cookie"):
        if line.startswith(f"{svc.COOKIE_NAME}="):
            return line
    raise AssertionError("кука не поставлена")


def _token(r: httpx.Response) -> str:
    return _cookie(r).split(";", 1)[0].split("=", 1)[1]


def _h(token: str | None) -> dict[str, str]:
    return {**H, "Cookie": f"{svc.COOKIE_NAME}={token}"} if token else dict(H)


async def _req(
    api: httpx.AsyncClient, method: str, url: str, token: str | None = None, **kw: Any
) -> httpx.Response:
    """Кука уходит ЯВНО заголовком; банку клиента чистим, чтобы «без куки» значило без куки."""
    headers = {**_h(token), **kw.pop("headers", {})}
    r = await api.request(method, url, headers=headers, **kw)
    api.cookies.clear()
    return r


async def _create(api: httpx.AsyncClient, **over: Any) -> tuple[httpx.Response, str]:
    r = await _req(api, "POST", "/moodboard/application", json={**BODY, **over})
    assert r.status_code == 201, r.text
    return r, _token(r)


def _jpeg(w: int = 300, h: int = 200, orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (w, h), (180, 40, 40))
    buf = io.BytesIO()
    if orientation is None:
        img.save(buf, "JPEG")
    else:
        exif = Image.Exif()
        exif[0x0112] = orientation
        img.save(buf, "JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _png(w: int = 120, h: int = 80) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (w, h), (10, 200, 10, 128)).save(buf, "PNG")
    return buf.getvalue()


async def _upload(
    api: httpx.AsyncClient, token: str, kind: str, data: bytes, name: str = "a.jpg"
) -> httpx.Response:
    return await _req(
        api,
        "POST",
        "/moodboard/application/photos",
        token,
        data={"kind": kind},
        files={"file": (name, data, "image/jpeg")},
    )


async def _row(sm: SM, app_id: int | None = None) -> MoodboardApplication:
    async with sm() as s:
        stmt = select(MoodboardApplication).order_by(MoodboardApplication.id.desc())
        if app_id is not None:
            stmt = stmt.where(MoodboardApplication.id == app_id)
        row = (await s.scalars(stmt)).first()
        assert row is not None
        return row


async def _fill(api: httpx.AsyncClient, token: str) -> None:
    r = await _req(
        api,
        "PATCH",
        "/moodboard/application",
        token,
        json={"answers": FULL_ANSWERS, "step": 9},
    )
    assert r.status_code == 200, r.text
    assert (await _upload(api, token, "front", _jpeg())).status_code == 200


# ---- флаг, заголовок, кука -------------------------------------------------------------------


async def test_status_and_flag_off_404(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = await _req(api, "GET", "/moodboard/status")
    assert r.status_code == 200 and r.json() == {"enabled": True}
    _r, token = await _create(api)
    monkeypatch.setattr(get_settings(), "moodboard_enabled", False)
    assert (await _req(api, "GET", "/moodboard/status")).json() == {"enabled": False}
    for method, url in [
        ("POST", "/moodboard/application"),
        ("GET", "/moodboard/application"),
        ("PATCH", "/moodboard/application"),
        ("POST", "/moodboard/application/submit"),
        ("DELETE", "/moodboard/application/photos/front"),
    ]:
        r = await _req(api, method, url, token, json={})
        assert r.status_code == 404 and r.json()["error"] == "not_found", (method, url)


async def test_header_required(api: httpx.AsyncClient) -> None:
    r = await api.post("/moodboard/application", json=BODY)
    assert r.status_code == 403 and r.json()["error"] == "forbidden"
    assert (await api.get("/moodboard/status")).status_code == 403
    _r, token = await _create(api)
    api.cookies.clear()
    r = await api.get("/moodboard/application", headers={"Cookie": f"{svc.COOKIE_NAME}={token}"})
    assert r.status_code == 403


async def test_create_sets_cookie_and_draft_comes_back(api: httpx.AsyncClient, sm: SM) -> None:
    r, token = await _create(api)
    line = _cookie(r)
    attrs = {a.strip().lower() for a in line.split(";")[1:]}
    assert {"httponly", "secure", "samesite=strict", "path=/moodboard"} <= attrs
    assert f"max-age={3 * 86_400}" in attrs
    assert not any(a.startswith("domain") for a in attrs)
    draft = r.json()
    assert draft["status"] == "DRAFT" and draft["step"] == 1 and draft["photos"] == []
    row = await _row(sm)
    assert draft["metaphor_order"] == vocab.metaphor_order(row.id) == row.metaphor_order
    assert sorted(draft["metaphor_order"]["animals"]) == sorted(vocab.ANIMALS)
    assert len(draft["metaphor_order"]["plants"]) == 10
    # В БД только хэш; контакты нормализованы; согласие с версией, временем и IP.
    assert row.resume_token_hash == svc.token_hash(token) != token
    assert (row.telegram, row.email, row.name) == ("masha_style", "masha@example.ru", "Маша")
    assert row.consent_version == svc.CONSENT_VERSION and row.consent_ip
    assert row.utm_source == "tg" and row.captcha_unavailable is False
    got = await _req(api, "GET", "/moodboard/application", token)
    assert got.status_code == 200 and got.json() == draft


async def test_repeat_with_same_contacts_is_a_new_application(
    api: httpx.AsyncClient, sm: SM
) -> None:
    _r, first = await _create(api)
    _r, second = await _create(api)
    assert first != second
    async with sm() as s:
        assert len((await s.scalars(select(MoodboardApplication))).all()) == 2
    # Старая кука по-прежнему открывает свой черновик: он доживает свои 3 дня.
    assert (await _req(api, "GET", "/moodboard/application", first)).status_code == 200


async def test_no_foreign_or_stale_cookie_404(api: httpx.AsyncClient, sm: SM) -> None:
    _r, token = await _create(api)
    for t in (None, "x" * 43, "z" * 500):
        r = await _req(api, "GET", "/moodboard/application", t)
        assert r.status_code == 404 and r.json()["error"] == "moodboard_not_found"
    async with sm() as s, s.begin():
        await s.execute(
            update(MoodboardApplication).values(
                updated_at=datetime.now(UTC) - timedelta(days=svc.DRAFT_TTL_DAYS, minutes=1)
            )
        )
    r = await _req(api, "GET", "/moodboard/application", token)
    assert r.status_code == 404 and r.json()["error"] == "moodboard_not_found"


@pytest.mark.parametrize(
    "over",
    [
        {"telegram": "@abc"},  # короче 5
        {"telegram": "маша_стиль"},
        {"email": "masha.example.ru"},
        {"email": "a@b"},
        # Security L-4: символы, ломающие `mailto:` и разметку, пробелы и управляющие.
        {"email": "masha?cc=x@example.ru"},
        {"email": "masha@example.ru&body=x"},
        {"email": "masha#x@example.ru"},
        {"email": "<masha@example.ru>"},
        {"email": 'ma"sha@example.ru'},
        {"email": "ma sha@example.ru"},
        {"email": "masha@exa\tmple.ru"},
        {"email": "masha\x01@example.ru"},
        {"name": "М"},
        {"name": "М" * 41},
        {"consent": False},
        # Tester L1: NUL в любом публичном текстовом поле — 422, а не 500 на коммите.
        {"name": "Ма\x00ша"},
        {"email": "masha\x00@example.ru"},
        {"telegram": "masha\x00style"},
        {"utm_source": "tg\x00"},
        {"utm_campaign": "\x00"},
        {"utm_term": "платье\x00"},
        {"click_id": "abc\x00", "click_id_kind": "yclid"},
        {"click_id": "abc", "click_id_kind": "yclid\x00"},
        {"ym_client_id": "12\x0034"},
    ],
)
async def test_create_validation_422(api: httpx.AsyncClient, sm: SM, over: dict[str, Any]) -> None:
    r = await _req(api, "POST", "/moodboard/application", json={**BODY, **over})
    assert r.status_code == 422 and r.json()["error"] == "validation_error"
    async with sm() as s:
        assert (await s.scalars(select(MoodboardApplication))).first() is None


@pytest.mark.parametrize("over", [{"hp_website": "http://spam"}, {"form_open_ms": 1200}])
async def test_honeypot_and_timing_silent_201(
    api: httpx.AsyncClient, sm: SM, over: dict[str, Any]
) -> None:
    r = await _req(api, "POST", "/moodboard/application", json={**BODY, **over})
    assert r.status_code == 201 and r.json()["status"] == "DRAFT"
    token = _token(r)  # кука такая же на вид, только за ней ничего нет
    async with sm() as s:
        assert (await s.scalars(select(MoodboardApplication))).first() is None
    assert (await _req(api, "GET", "/moodboard/application", token)).status_code == 404


async def test_ip_quota_429(api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "MOODBOARD_IP_BURST", 1)
    await _create(api)
    r = await _req(api, "POST", "/moodboard/application", json=BODY)
    assert r.status_code == 429 and r.json()["error"] == "rate_limit_exceeded"


async def test_patch_quota_429(api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "MOODBOARD_PATCH_PER_MINUTE", 1)
    _r, token = await _create(api)
    assert (await _req(api, "PATCH", "/moodboard/application", token, json={})).status_code == 200
    r = await _req(api, "PATCH", "/moodboard/application", token, json={})
    assert r.status_code == 429


async def test_patch_hourly_quota_429(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HR5 2026-10-19 (surface M-1): часового окна сохранений не было — после одной капчи
    черновик переписывался 120 раз в минуту трое суток."""
    monkeypatch.setattr(ratelimit, "MOODBOARD_PATCH_PER_HOUR", 1)
    _r, token = await _create(api)
    assert (await _req(api, "PATCH", "/moodboard/application", token, json={})).status_code == 200
    r = await _req(api, "PATCH", "/moodboard/application", token, json={})
    assert r.status_code == 429


async def test_failed_captcha_does_not_spend_global_cap(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, captcha_on: list[str]
) -> None:
    """Security M-1 / tester M2: мусорный токен общий дневной потолок не тратит; выбранный
    потолок отбивает ДО капчи — токен к Яндексу не уходит."""
    monkeypatch.setattr(ratelimit, "MOODBOARD_GLOBAL_PER_DAY", 1)
    for bad in ("bad-1", "bad-2", "bad-3"):
        r = await _req(api, "POST", "/moodboard/application", json={**BODY, "captcha_token": bad})
        assert r.status_code == 422 and r.json()["error"] == "captcha_failed"
    await _create(api, captcha_token="ok-1")
    r = await _req(api, "POST", "/moodboard/application", json={**BODY, "captcha_token": "ok-2"})
    assert r.status_code == 429 and r.json()["error"] == "rate_limit_exceeded"
    assert captcha_on == ["bad-1", "bad-2", "bad-3", "ok-1"]


async def test_no_captcha_path_spends_global_cap(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, captcha_on: list[str]
) -> None:
    """Путь «капча недоступна» после своего потолка тоже тратит общий: иначе он шёл бы мимо."""
    monkeypatch.setattr(ratelimit, "MOODBOARD_GLOBAL_PER_DAY", 1)
    await _create(api, captcha_unavailable=True)
    r = await _req(api, "POST", "/moodboard/application", json={**BODY, "captcha_token": "ok-1"})
    assert r.status_code == 429 and captcha_on == []


async def test_ip_windows_by_address_and_subnet(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tester N1: узкие окна — по адресу (за мобильным CGNAT подписчицы одного оператора выходят
    из одной /24 и не должны делить бурст), сверху широкое суточное окно на подсеть (/24, /64),
    как у рефералки; в IPv6 «адрес» — это /64."""
    monkeypatch.setattr(get_settings(), "trust_proxy_headers", True)
    monkeypatch.setattr(ratelimit, "MOODBOARD_IP_BURST", 1)
    monkeypatch.setattr(ratelimit, "MOODBOARD_SUBNET_PER_DAY", 3)

    async def create_from(ip: str) -> int:
        r = await _req(
            api, "POST", "/moodboard/application", json=BODY, headers={"X-Forwarded-For": ip}
        )
        return r.status_code

    assert await create_from("203.0.113.5") == 201
    assert await create_from("203.0.113.5") == 429  # тот же адрес: бурст
    assert await create_from("203.0.113.77") == 201  # сосед по /24 (CGNAT) — свой бурст
    assert await create_from("203.0.113.78") == 201
    assert await create_from("203.0.113.79") == 429  # широкое окно /24 выбрано (3 в сутки)
    assert await create_from("198.51.100.5") == 201
    assert await create_from("2001:db8:1:2::1") == 201
    assert await create_from("2001:db8:1:2:ffff::9") == 429  # та же /64 — один «адрес»
    assert await create_from("2001:db8:1:3::1") == 201


# ---- ответы -----------------------------------------------------------------------------------


async def test_patch_merges_sections_events_step(api: httpx.AsyncClient, sm: SM) -> None:
    _r, token = await _create(api)
    at = _at()
    r = await _req(
        api,
        "PATCH",
        "/moodboard/application",
        token,
        json={
            "answers": {"colors": {"favorite": [{"slug": "sage"}]}},
            "step": 5,
            "events": [{"kind": "enter", "screen": "colors", "at": at}],
        },
    )
    assert r.status_code == 200, r.text
    assert _cookie(r)  # сохранение продлевает куку
    r = await _req(
        api,
        "PATCH",
        "/moodboard/application",
        token,
        json={
            "answers": {
                # «Не моё»: контексты и «ношу ли» к ней не относятся — обнуляются.
                "styles": [
                    {
                        "n": 6,
                        "reaction": "not_for_me",
                        "occasions": ["evening"],
                        "wearing": "already",
                        "liked": "  вышивка  ",
                    },
                ],
                "animals": {"features": ["gaze"], "feature_other": "уши"},
            },
            "step": 2,  # «Назад» шаг не уменьшает
            "events": [{"kind": "done", "screen": "colors", "at": at}],
        },
    )
    assert r.status_code == 200, r.text
    draft = r.json()
    assert draft["step"] == 5
    a = draft["answers"]
    assert a["colors"]["favorite"] == [{"slug": "sage", "own": None}]
    assert a["styles"] == [
        {
            "n": 6,
            "reaction": "not_for_me",
            "occasions": [],
            "occasion_other": None,
            "wearing": None,
            "liked": "вышивка",
            "disliked": "",
        }
    ]
    # «другое» не выбрано → свой текст признака не хранится.
    assert a["animals"]["feature_other"] is None and a["animals"]["me"] == []
    row = await _row(sm)
    assert row.version == vocab.VERSION
    assert [e["kind"] for e in row.events] == ["enter", "done"]


_STYLE_OK = {"n": 1, "reaction": "self_style"}
_PLACE_OK = {"space": "forest", "variety": "mixed"}


@pytest.mark.parametrize(
    "body",
    [
        {"answers": {"bible": {}}},  # нет такого раздела
        {"answers": {"styles": [{**_STYLE_OK, "n": 15}]}},
        {"answers": {"styles": [{**_STYLE_OK, "reaction": "like"}]}},
        {"answers": {"styles": [{**_STYLE_OK, "occasions": ["sometime"]}]}},
        {"answers": {"styles": [{**_STYLE_OK, "wearing": "never"}]}},
        {"answers": {"styles": [{**_STYLE_OK, "liked": "я" * 301}]}},
        {"answers": {"styles": [{**_STYLE_OK, "extra": 1}]}},
        {"answers": {"styles": [_STYLE_OK, _STYLE_OK]}},  # повтор номера
        {"answers": {"details": {"form": "round"}}},
        {"answers": {"details": {"shape": "soft"}}},
        {"answers": {"self_answers": {"S1": {"options": ["calm", "free", "bold", "tender"]}}}},
        {"answers": {"self_answers": {"S1": {"options": ["happy"]}}}},
        {"answers": {"self_answers": {"S1": {"options": ["unsure", "calm"]}}}},  # исключающий
        {"answers": {"self_answers": {"S5": {"options": ["restrained", "expressive"]}}}},
        {"answers": {"self_answers": {"S7": {"options": ["nothing", "doll"]}}}},
        {"answers": {"self_answers": {"S2": {"options": ["bright"], "where": ["office"]}}}},
        {"answers": {"self_answers": {"S8": {"options": []}}}},
        {"answers": {"places": [_PLACE_OK, {"space": "water"}, {"space": "city"}]}},  # больше двух
        {"answers": {"places": [_PLACE_OK, _PLACE_OK]}},
        {"answers": {"places": [{"space": "space"}]}},
        {"answers": {"places": [{"space": "forest", "variety": "lake"}]}},
        {"answers": {"places": [{**_PLACE_OK, "relevance": "maybe"}]}},
        {"answers": {"places": [{**_PLACE_OK, "atmosphere": "gloomy"}]}},
        {"answers": {"places": [{**_PLACE_OK, "main": ["smell"]}]}},
        {
            "answers": {
                "colors": {"favorite": [{"slug": s} for s in ("red", "blue", "sage", "gold")]}
            }
        },
        {"answers": {"colors": {"favorite": [{"slug": "teal"}]}}},
        {"answers": {"colors": {"favorite": [{"slug": "red", "own": "алый"}]}}},
        {"answers": {"colors": {"favorite": [{}]}}},
        {"answers": {"colors": {"favorite": [{"slug": "red"}, {"slug": "red"}]}}},
        {"answers": {"colors": {"comparisons": [{"id": "QP-X", "answer": "left"}]}}},
        {"answers": {"colors": {"comparisons": [{"id": "QP-VALUE", "answer": "maybe"}]}}},
        {"answers": {"colors": {"comparisons": [{"id": "QP-VALUE"}, {"id": "QP-VALUE"}]}}},
        {"answers": {"colors": {"observations": {"black": "maybe"}}}},
        {"answers": {"colors": {"observations": {"skin": "fresh"}}}},
        {"answers": {"photo": {"portrait_use": True, "analysis": True}}},
        {"answers": {"animals": {"me": [{"slug": s} for s in ("lisa", "lev", "rys")]}}},
        {"answers": {"animals": {"me": [{"slug": "lisa"}, {"slug": "lisa"}]}}},
        # Tester M3: одно животное и «это я», и «хочу такой образ».
        {"answers": {"animals": {"me": [{"slug": "lisa"}], "wish": [{"slug": "lisa"}]}}},
        {"answers": {"animals": {"me": [{"slug": "tigr"}]}}},
        {"answers": {"animals": {"features": ["lines", "gaze", "pose", "motion"]}}},
        {"answers": {"animals": {"features": ["ears"]}}},
        {"answers": {"animals": {"own": "я" * 61}}},
        {"answers": {"animals": {"none": True, "me": [{"slug": "lisa"}]}}},
        {"answers": {"plants": {"items": [{"slug": "rose"}]}}},
        {"answers": {"plants": {"items": [{"slug": "iris", "relevance": "love"}]}}},
        {"answers": {"plants": {"items": [{"slug": "iris", "refine": ["smell"]}]}}},
        {"answers": {"plants": {"items": [{"slug": "iris"}, {"slug": "iris"}]}}},
        {"answers": {"plants": {"none": True, "own": "кактус"}}},
        {"answers": {"final": {"main_association": "я" * 301}}},
        {"answers": {"final": {"missing": "я" * 501}}},
        {"step": 10},
        {"events": [{"kind": "enter", "screen": "dir-1", "at": "2026-10-10T10:00:00Z"}] * 201},
        {"events": [{"kind": "enter", "screen": "d" * 41, "at": "2026-10-10T10:00:00Z"}]},
        {"events": [{"kind": "view", "screen": "dir-1", "at": "2026-10-10T10:00:00Z"}]},
        # Tester L1: перевод в UTC выходит за границы datetime — раньше 500.
        {"events": [{"kind": "enter", "screen": "dir-1", "at": "0001-01-01T00:00:00+14:00"}]},
        {"events": [{"kind": "enter", "screen": "dir-1", "at": "9999-12-31T23:59:59-14:00"}]},
        # Tester L1: NUL в любом тексте ответов — 422, а не 500 на коммите.
        {"answers": {"styles": [{**_STYLE_OK, "liked": "серый\x00"}]}},
        {"answers": {"self_answers": {"S1": {"options": ["own"], "own": "\x00"}}}},
        {"answers": {"places": [{**_PLACE_OK, "variety": "own", "own": "\x00дача"}]}},
        {"answers": {"colors": {"avoid": "болотный\x00"}}},
        {"answers": {"animals": {"me": [{"slug": "koshka", "type": "мой\x00тип"}]}}},
        {"answers": {"plants": {"items": [{"slug": "iris", "text": "си\x00ний"}]}}},
        {"answers": {"final": {"main_association": "лес\x00"}}},
    ],
)
async def test_patch_rules_422_and_nothing_saved(
    api: httpx.AsyncClient, sm: SM, body: dict[str, Any]
) -> None:
    _r, token = await _create(api)
    r = await _req(api, "PATCH", "/moodboard/application", token, json=body)
    assert r.status_code == 422 and r.json()["error"] == "validation_error", r.text
    row = await _row(sm)
    assert row.answers == {} and row.events == [] and row.step == 1


async def test_patch_positive_edges(api: httpx.AsyncClient) -> None:
    _r, token = await _create(api)
    body = {
        "answers": {
            "styles": [
                {
                    "n": 2,
                    "reaction": "self_style",
                    "occasions": ["work", "other"],
                    "occasion_other": " на защиту диплома ",
                    "wearing": "rarely",
                },
                {
                    "n": 3,
                    "reaction": "aspirational_style",
                    "occasions": ["later"],
                    "wearing": "already",
                    "disliked": "банты",
                },
            ],
            "self_answers": {
                "S1": {"options": ["calm", "own"], "own": " ироничная ", "where": ["work"]},
                "S2": {"options": ["bright"], "where": ["evening", "event"]},
                "S3": {"options": ["movement"], "own": "лишнее"},
                "S7": {"options": ["doll", "own"], "own": "блёстки", "too_much": "банты везде"},
            },
            "places": [
                {
                    "space": "city",
                    "variety": "gothic",
                    "own": "лишнее",
                    "relevance": "like",
                    "atmosphere": "own",
                    "atmosphere_own": "сумерки",
                    "main": ["architecture"],
                },
                {
                    "space": "home",
                    "variety": "own",
                    "own": "мастерская",
                    "relevance": "self",
                    "atmosphere": "unknown",
                    "atmosphere_own": "лишнее",
                    "main_other": "лишнее",
                },
            ],
            "colors": {
                "favorite": [{"own": "  графит с синевой "}],
                "comparisons": [{"id": "QP-ORANGE", "answer": "both", "confidence": "sure"}],
            },
            "animals": {
                "me": [{"slug": "koshka", "type": "somali"}, {"slug": "lisa", "type": "песец"}],
                "wish": [{"slug": "lev", "type": None}],  # tester M3: не из «это я»
                "features": ["other", "gaze"],
                "feature_other": "уши",
            },
            "plants": {
                "items": [{"slug": "iris", "relevance": "wish", "refine": ["shade"]}],
                "own": " вереск ",
            },
            "final": {"main_association": "  туманный лес  "},
        }
    }
    r = await _req(api, "PATCH", "/moodboard/application", token, json=body)
    assert r.status_code == 200, r.text
    a = r.json()["answers"]
    assert a["styles"][0]["occasion_other"] == "на защиту диплома"
    assert a["styles"][0]["wearing"] == "rarely"
    assert a["styles"][1]["wearing"] is None  # «ношу ли» — только при «Это мой стиль»
    s = a["self_answers"]
    assert s["S1"]["own"] == "ироничная" and s["S1"]["where"] == []  # «где» — только у S2
    assert s["S2"]["where"] == ["evening", "event"]
    assert s["S3"]["own"] is None  # «своё» не выбрано
    assert s["S7"]["too_much"] == "банты везде" and s["S4"] is None
    assert a["places"][0]["own"] is None and a["places"][0]["atmosphere_own"] == "сумерки"
    assert a["places"][1]["own"] == "мастерская" and a["places"][1]["atmosphere_own"] is None
    assert a["places"][1]["main_other"] is None
    assert a["colors"]["favorite"] == [{"slug": None, "own": "графит с синевой"}]
    assert a["animals"]["feature_other"] == "уши"
    assert a["plants"]["own"] == "вереск" and a["plants"]["none"] is False
    assert a["final"]["main_association"] == "туманный лес"


async def test_events_cap(api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc, "MAX_EVENTS", 5)
    _r, token = await _create(api)
    ev = [{"kind": "enter", "screen": f"dir-{i}", "at": _at()} for i in range(4)]
    for _ in range(2):
        r = await _req(api, "PATCH", "/moodboard/application", token, json={"events": ev})
        assert r.status_code == 200
    assert len((await _row(sm)).events) == 5


async def test_skewed_events_dropped_answers_kept(api: httpx.AsyncClient, sm: SM) -> None:
    """Tester L1 / N2: событие вне окна (дальше срока черновика плюс сутки назад или дальше суток
    вперёд) не отказ — молча не пишется, ответы того же PATCH сохраняются. Очередь, досланная на
    второй день, принимается. Смещение зоны переводится в UTC."""
    _r, token = await _create(api)
    local = (datetime.now(UTC) + timedelta(minutes=1)).astimezone(timezone(timedelta(hours=5)))
    body = {
        "answers": {"details": {"form": "soft"}},
        "events": [
            {"kind": "enter", "screen": "dir-1", "at": "2001-01-01T00:00:00Z"},
            {"kind": "enter", "screen": "dir-2", "at": _at()},
            {"kind": "done", "screen": "dir-2", "at": local.isoformat()},
            {"kind": "done", "screen": "dir-1", "at": _at(3 * 86_400)},
            {"kind": "enter", "screen": "dir-3", "at": _at(-2 * 86_400)},
        ],
    }
    r = await _req(api, "PATCH", "/moodboard/application", token, json=body)
    assert r.status_code == 200, r.text
    row = await _row(sm)
    assert [(e["kind"], e["screen"]) for e in row.events] == [
        ("enter", "dir-2"),
        ("done", "dir-2"),
        ("enter", "dir-3"),
    ]
    assert all(e["at"].endswith("+00:00") for e in row.events)
    assert row.answers["details"]["form"] == "soft"


async def test_upload_lock_released_only_by_owner() -> None:
    """Security N-1: загрузка, пережившая срок своего лока, не снимает лок следующей загрузки.
    Свой клиент Valkey на тест: глобальный `app.core.redis.redis` в полном прогоне держит
    соединения от чужого event loop (префлайт 12.10)."""
    from redis.asyncio import Redis

    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    key = "rl:moodboard:upl:987654"
    try:
        await redis.delete(key)
        async with ratelimit.moodboard_upload_slot(redis, application_id=987654):
            # Наш лок истёк, его занял другой запрос.
            await redis.set(key, "чужой", ex=30)
        assert await redis.get(key) == "чужой"
        await redis.delete(key)
        async with ratelimit.moodboard_upload_slot(redis, application_id=987654):
            pass
        assert await redis.get(key) is None
    finally:
        await redis.delete(key)
        await redis.aclose()


async def test_lone_surrogate_422(api: httpx.AsyncClient, sm: SM) -> None:
    """Одиночный суррогат (`\\ud800` в JSON) asyncpg не закодирует в UTF-8 — тот же класс, что NUL:
    422 до обработчика, а не 500 на коммите."""
    _r, token = await _create(api)
    raw = json.dumps({"answers": {"animals": {"own": "ёж\ud800"}}})  # ensure_ascii: \ud800 как есть
    r = await _req(
        api,
        "PATCH",
        "/moodboard/application",
        token,
        content=raw,
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422 and r.json()["error"] == "validation_error"
    assert (await _row(sm)).answers == {}


# ---- фото -------------------------------------------------------------------------------------


async def test_photo_upload_replace_delete(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    _r, token = await _create(api)
    r = await _upload(api, token, "front", _jpeg(2000, 1000))  # ≤ 2048 исходника, ужмётся до 1600
    assert r.status_code == 200, r.text
    assert r.json()["photos"] == [{"kind": "front", "w": 1600, "h": 800}]
    row = await _row(sm)
    first = row.photos[0]["key"]
    assert first.startswith(f"moodboard/{row.id}/front-") and first.endswith(".jpg")
    assert first in mem_storage.store and "key" not in r.json()["photos"][0]
    # Замена слота: новый кадр лёг, старый файл удалён.
    r = await _upload(api, token, "front", _jpeg(400, 300))
    assert r.json()["photos"] == [{"kind": "front", "w": 400, "h": 300}]
    second = (await _row(sm)).photos[0]["key"]
    assert second != first and second in mem_storage.store and first not in mem_storage.store
    # PNG пересобирается в JPEG, слоты идут в порядке контракта.
    r = await _upload(api, token, "second", _png(), name="a.png")
    assert [p["kind"] for p in r.json()["photos"]] == ["front", "second"]
    fav = (await _row(sm)).photos[1]["key"]
    assert fav.endswith(".jpg")
    assert Image.open(io.BytesIO(mem_storage.store[fav])).format == "JPEG"
    r = await _req(api, "DELETE", "/moodboard/application/photos/front", token)
    assert r.status_code == 200 and [p["kind"] for p in r.json()["photos"]] == ["second"]
    assert second not in mem_storage.store
    r = await _req(api, "DELETE", "/moodboard/application/photos/front", token)
    assert r.status_code == 200  # пустой слот — не ошибка


async def test_photo_exif_rotation_and_strip(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    _r, token = await _create(api)
    r = await _upload(api, token, "second", _jpeg(300, 200, orientation=6))
    assert r.json()["photos"] == [{"kind": "second", "w": 200, "h": 300}]  # повёрнуто
    stored = Image.open(io.BytesIO(mem_storage.store[(await _row(sm)).photos[0]["key"]]))
    assert stored.size == (200, 300) and "exif" not in stored.info


async def test_photo_bad_type_size_kind(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _r, token = await _create(api)
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, "GIF")
    for data in (gif.getvalue(), b"not an image"):
        r = await _upload(api, token, "front", data)
        assert r.status_code == 422 and r.json()["error"] == "invalid_image"
    r = await _upload(api, token, "selfie", _jpeg())
    assert r.status_code == 422 and r.json()["error"] == "validation_error"
    monkeypatch.setattr(get_settings(), "max_photo_bytes", 1000)
    r = await _upload(api, token, "front", _jpeg(800, 800))
    assert r.status_code == 413 and r.json()["error"] == "file_too_large"
    assert (await _req(api, "DELETE", "/moodboard/application/photos/x", token)).status_code == 422


async def test_photo_without_cookie_404(api: httpx.AsyncClient) -> None:
    r = await _req(
        api,
        "POST",
        "/moodboard/application/photos",
        data={"kind": "front"},
        files={"file": ("a.jpg", _jpeg(), "image/jpeg")},
    )
    assert r.status_code == 404 and r.json()["error"] == "moodboard_not_found"


async def test_photo_huge_dimensions_rejected_before_decode(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security H-1 / tester M1: лёгкий файл с огромным холстом отбивается по заголовку —
    до `process_image`, то есть без раскодирования пикселей."""
    calls: list[int] = []

    def spy(*_a: Any, **_kw: Any) -> tuple[bytes, str, str]:
        calls.append(1)
        raise AssertionError("process_image не должен вызываться")

    monkeypatch.setattr(svc, "process_image", spy)
    _r, token = await _create(api)
    buf = io.BytesIO()
    Image.new("1", (5_000, 5_000)).save(buf, "PNG")  # 25 млн пикселей
    assert len(buf.getvalue()) < 100_000
    r = await _upload(api, token, "front", buf.getvalue(), name="a.png")
    assert r.status_code == 422 and r.json()["error"] == "invalid_image"
    assert r.json()["message"] == "Фото слишком большое."
    r = await _upload(api, token, "front", _jpeg(2_100, 100))  # длинная сторона > 2048
    assert r.status_code == 422 and r.json()["error"] == "invalid_image"
    monkeypatch.setattr(svc, "PHOTO_MAX_SOURCE_PIXELS", 30_000)  # потолок площади отдельно
    r = await _upload(api, token, "front", _jpeg(200, 200))
    assert r.status_code == 422 and r.json()["error"] == "invalid_image"
    assert calls == [] and (await _row(sm)).photos == []


async def test_photo_parallel_upload_429(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security H-1: одна загрузка на заявку за раз; лок снимается и после успеха."""
    started, release = asyncio.Event(), asyncio.Event()
    put_photo = svc.put_photo

    async def slow_put(*args: Any, **kwargs: Any) -> list[str]:
        started.set()
        await release.wait()
        return await put_photo(*args, **kwargs)

    monkeypatch.setattr(svc, "put_photo", slow_put)
    _r, token = await _create(api)
    first = asyncio.create_task(_upload(api, token, "front", _jpeg()))
    await asyncio.wait_for(started.wait(), timeout=10)
    second = await _upload(api, token, "second", _jpeg())
    # Свой код (tester N3): лендинг тихо повторяет только его, а не часовой лимит фото.
    assert second.status_code == 429 and second.json()["error"] == "moodboard_upload_busy"
    release.set()
    assert (await first).status_code == 200
    r = await _upload(api, token, "second", _jpeg())  # лок снят
    assert r.status_code == 200
    assert [p["kind"] for p in (await _row(sm)).photos] == ["front", "second"]


async def test_photo_lock_released_after_error(api: httpx.AsyncClient) -> None:
    _r, token = await _create(api)
    assert (await _upload(api, token, "front", b"not an image")).status_code == 422
    assert (await _upload(api, token, "front", _jpeg())).status_code == 200


async def test_photo_body_limit_content_length_413(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security M-2: тело с `Content-Length` больше потолка — 413 до разбора multipart, ручка
    не вызывается. Другие пути потолок не трогает."""
    monkeypatch.setattr(moodboard_api, "PHOTO_BODY_MAX_BYTES", 2_000)
    monkeypatch.setattr(ratelimit, "MOODBOARD_PHOTO_PER_HOUR", 1)
    _r, token = await _create(api)
    r = await _upload(api, token, "front", b"\xff" * 5_000)
    assert r.status_code == 413
    assert r.json() == {
        "error": "file_too_large",
        "message": "Фото больше 8 МБ. Выбери другое.",
        "status_code": 413,
    }
    # PATCH крупнее потолка проходит: middleware смотрит только на путь загрузки фото.
    events = [{"kind": "enter", "screen": f"dir-{i % 14 + 1}", "at": _at()} for i in range(60)]
    r = await _req(api, "PATCH", "/moodboard/application", token, json={"events": events})
    assert r.status_code == 200 and int(r.request.headers["content-length"]) > 2_000
    # Ручка не вызывалась: часовой бюджет фото (1) цел.
    monkeypatch.setattr(moodboard_api, "PHOTO_BODY_MAX_BYTES", 10 * 1024 * 1024)
    assert (await _upload(api, token, "front", _jpeg())).status_code == 200


async def test_photo_body_limit_chunked_cut(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security M-2: без `Content-Length` байты считаются по мере чтения — поток обрывается на
    потолке, не дочитывается до конца, ответ тот же 413."""
    monkeypatch.setattr(moodboard_api, "PHOTO_BODY_MAX_BYTES", 10_000)
    _r, token = await _create(api)
    boundary = "mbtestboundary"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\nfront\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n"
    ).encode()
    chunks_sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal chunks_sent
        yield head
        for _ in range(100):
            chunks_sent += 1
            yield b"\xff" * 1_000
        yield f"\r\n--{boundary}--\r\n".encode()

    r = await _req(
        api,
        "POST",
        "/moodboard/application/photos",
        token,
        content=body(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert "content-length" not in r.request.headers
    assert r.status_code == 413 and r.json()["error"] == "file_too_large"
    assert chunks_sent < 20  # оборвано около потолка, а не дочитано до сотни
    assert (await _row(sm)).photos == []


# ---- отправка ---------------------------------------------------------------------------------


async def test_submit_with_skipped_answers_ok(api: httpx.AsyncClient, sm: SM) -> None:
    """Анкета v2.4: любой вопрос можно пропустить, фото тоже (правило 1 и шаг 6)."""
    _r, token = await _create(api)
    r = await _req(api, "POST", "/moodboard/application/submit", token, json={})
    assert r.status_code == 200 and r.json() == {"status": "SUBMITTED"}
    row = await _row(sm)
    assert row.answers == {} and row.photos == [] and row.version == vocab.VERSION


async def test_old_version_draft_not_resumed(api: httpx.AsyncClient, sm: SM) -> None:
    """Черновик по прежней анкете (2.2) новая страница не поймёт: по куке он не находится, и
    человек начинает заново."""
    token = svc.new_token()
    async with sm() as s, s.begin():
        s.add(_app(resume_token_hash=svc.token_hash(token), answers={"draping": {"q1": "gold"}}))
    r = await _req(api, "GET", "/moodboard/application", token)
    assert r.status_code == 404 and r.json()["error"] == "moodboard_not_found"


async def test_submit_happy_path_cookie_dies(api: httpx.AsyncClient, sm: SM) -> None:
    _r, token = await _create(api)
    await _fill(api, token)  # животные необязательные
    r = await _req(api, "POST", "/moodboard/application/submit", token, json={})
    assert r.status_code == 200 and r.json() == {"status": "SUBMITTED"}
    line = _cookie(r).lower()
    assert "max-age=0" in line and "path=/moodboard" in line
    row = await _row(sm)
    assert row.status == MoodboardStatus.SUBMITTED.value and row.submitted_at is not None
    assert row.resume_token_hash is None and row.captcha_unavailable_submit is False
    for method, url in [
        ("GET", "/moodboard/application"),
        ("PATCH", "/moodboard/application"),
        ("POST", "/moodboard/application/submit"),
    ]:
        r = await _req(api, method, url, token, json={})
        assert r.status_code == 404 and r.json()["error"] == "moodboard_not_found"


async def test_captcha_on_create_and_submit(
    api: httpx.AsyncClient, sm: SM, captcha_on: list[str]
) -> None:
    r = await _req(api, "POST", "/moodboard/application", json=BODY)
    assert r.status_code == 422 and r.json()["error"] == "captcha_failed"
    r = await _req(api, "POST", "/moodboard/application", json={**BODY, "captcha_token": "bad"})
    assert r.status_code == 422
    _r, token = await _create(api, captcha_unavailable=True)
    assert (await _row(sm)).captcha_unavailable is True
    await _fill(api, token)
    # Полнота проверена, но без токена и без флага — отказ; токен не тот — отказ.
    r = await _req(api, "POST", "/moodboard/application/submit", token, json={})
    assert r.status_code == 422 and r.json()["error"] == "captcha_failed"
    r = await _req(
        api, "POST", "/moodboard/application/submit", token, json={"captcha_token": "bad-2"}
    )
    assert r.status_code == 422 and r.json()["error"] == "captcha_failed"
    r = await _req(
        api, "POST", "/moodboard/application/submit", token, json={"captcha_unavailable": True}
    )
    assert r.status_code == 200
    row = await _row(sm)
    assert row.status == "SUBMITTED" and row.captcha_unavailable_submit is True
    assert captcha_on == ["bad", "bad-2"]  # пустой токен до Яндекса не доходит


async def test_captcha_token_ok_passes(
    api: httpx.AsyncClient, sm: SM, captcha_on: list[str]
) -> None:
    _r, token = await _create(api, captcha_token="ok-create")
    await _fill(api, token)
    r = await _req(
        api, "POST", "/moodboard/application/submit", token, json={"captcha_token": "ok-submit"}
    )
    assert r.status_code == 200
    row = await _row(sm)
    assert row.captcha_unavailable is False and row.captcha_unavailable_submit is False
    assert captcha_on == ["ok-create", "ok-submit"]


# ---- ретеншн ----------------------------------------------------------------------------------


def _app(**over: Any) -> MoodboardApplication:
    now = datetime.now(UTC)
    fields: dict[str, Any] = {
        "resume_token_hash": None,
        "telegram": "masha_style",
        "email": "masha@example.ru",
        "name": "Маша",
        "consent_at": now,
        "consent_version": svc.CONSENT_VERSION,
        "consent_ip": "10.0.0.1",
        "status": "DRAFT",
        "step": 1,
        "answers": {},
        "events": [],
        "photos": [],
        "metaphor_order": {},
        "updated_at": now,
        "ym_client_id": "123",
        "click_id": "abc",
        "click_id_kind": "yclid",
    }
    fields.update(over)
    return MoodboardApplication(**fields)


def _photo(key: str, kind: str = "front") -> dict[str, Any]:
    return {"kind": kind, "key": key, "bytes": 10, "w": 10, "h": 10}


async def test_retention_anonymizes_submitted_and_drops_stale_drafts(
    sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    now = datetime.now(UTC)
    old = now - timedelta(days=svc.RETENTION_DAYS, hours=1)
    for key in ("moodboard/1/front-a.jpg", "moodboard/2/front-b.jpg", "moodboard/3/front-c.jpg"):
        await mem_storage.put(key, b"x", "image/jpeg")
    async with sm() as s, s.begin():
        s.add_all(
            [
                _app(
                    status="SUBMITTED",
                    submitted_at=old,
                    answers={"draping": {"q1": "gold"}},
                    photos=[_photo("moodboard/1/front-a.jpg")],
                ),
                _app(
                    status="SUBMITTED",
                    submitted_at=now - timedelta(days=1),
                    photos=[_photo("moodboard/2/front-b.jpg")],
                ),
                _app(
                    updated_at=now - timedelta(days=svc.DRAFT_TTL_DAYS, hours=1),
                    photos=[_photo("moodboard/3/front-c.jpg")],
                ),
                _app(resume_token_hash="h" * 64),  # свежий черновик
            ]
        )
    assert await purge_moodboard(sm, mem_storage) == 2
    assert await purge_moodboard(sm, mem_storage) == 0  # идемпотентно
    async with sm() as s:
        rows = {r.id: r for r in (await s.scalars(select(MoodboardApplication))).all()}
    assert set(rows) == {1, 2, 4}  # протухший черновик удалён целиком
    anon = rows[1]
    assert anon.anonymized_at is not None
    assert (anon.telegram, anon.email, anon.name, anon.consent_ip) == (None, None, None, None)
    assert (anon.ym_client_id, anon.click_id, anon.click_id_kind) == (None, None, None)
    assert anon.photos == [{"kind": "front", "key": None, "bytes": 10, "w": 10, "h": 10}]
    assert anon.answers == {"draping": {"q1": "gold"}}  # ответы остаются
    assert rows[2].telegram == "masha_style" and rows[2].anonymized_at is None
    assert set(mem_storage.store) == {"moodboard/2/front-b.jpg"}


async def test_retention_orphan_photos(sm: SM, mem_storage: MemoryStorageProvider) -> None:
    async with sm() as s, s.begin():
        s.add(_app(photos=[_photo("moodboard/1/front-live.jpg")]))
    for key in ("moodboard/1/front-live.jpg", "moodboard/1/front-old.jpg", "moodboard/9/x.jpg"):
        await mem_storage.put(key, b"x", "image/jpeg")
    await mem_storage.put("items/keep.jpg", b"x", "image/jpeg")
    long_ago = datetime.now(UTC) - timedelta(hours=svc.PHOTO_ORPHAN_HOURS + 1)
    for key in mem_storage.put_at:
        mem_storage.put_at[key] = long_ago
    await mem_storage.put("moodboard/1/front-fresh.jpg", b"x", "image/jpeg")  # ещё не закоммичен
    assert await purge_orphan_moodboard_photos(sm, mem_storage) == 2
    assert set(mem_storage.store) == {
        "moodboard/1/front-live.jpg",
        "moodboard/1/front-fresh.jpg",
        "items/keep.jpg",
    }


# ---- CRM --------------------------------------------------------------------------------------


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _staff(sm: SM, monkeypatch: pytest.MonkeyPatch) -> tuple[int, int, int]:
    async with sm() as s, s.begin():
        owner = User(phone="+79990008001", is_moderator=True, name="Владелец")
        mod = User(phone="+79990008002", is_moderator=True, name="Оля")
        plain = User(phone="+79990008003")
        s.add_all([owner, mod, plain])
        await s.flush()
        ids = (owner.id, mod.id, plain.id)
    monkeypatch.setattr(get_settings(), "admin_user_id", ids[0])
    return ids


async def test_admin_rights_contacts_photos_audit(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, mod, plain = await _staff(sm, monkeypatch)
    _r, token = await _create(api)
    await _fill(api, token)
    r = await _req(api, "POST", "/moodboard/application/submit", token, json={})
    assert r.status_code == 200
    await _create(api, telegram="other_nick", email="masha@example.ru")  # дубль по почте
    await _create(api, telegram="third_one", email="third@example.ru")
    monkeypatch.setattr(get_settings(), "moodboard_enabled", False)  # CRM работает всегда

    assert (await api.get("/admin/moodboard/applications", headers=_auth(plain))).status_code == 403
    r = await api.get("/admin/moodboard/applications", headers=_auth(mod))
    assert r.status_code == 200
    page = r.json()
    assert page["total"] == 3 and [i["id"] for i in page["items"]] == [3, 2, 1]
    by_id = {i["id"]: i for i in page["items"]}
    assert by_id[2]["duplicate_of"] == 1 and by_id[1]["duplicate_of"] is None
    assert by_id[3]["duplicate_of"] is None
    assert all(
        i["name"] is None and i["telegram"] is None and i["email"] is None for i in by_id.values()
    )

    r = await api.get("/admin/moodboard/applications/1", headers=_auth(mod))
    card = r.json()
    assert card["version"] == vocab.VERSION and card["consent_version"] == svc.CONSENT_VERSION
    # Анкета глазами ChatGPT: тот же data.json, что в пакете, и для черновика тоже.
    assert card["readable"]["package"] == pkg.PACKAGE_FORMAT
    assert card["readable"]["application_id"] == 1
    assert [p["kind"] for p in card["photos"]] == ["front"]
    assert all(p["url"] is None for p in card["photos"]) and card["telegram"] is None
    async with sm() as s:
        assert (await s.scalars(select(AdminAuditLog))).first() is None

    r = await api.get("/admin/moodboard/applications?status=DRAFT&limit=2", headers=_auth(owner))
    page = r.json()
    assert page["total"] == 2 and len(page["items"]) == 2
    assert page["items"][0]["telegram"] == "third_one"
    r = await api.get("/admin/moodboard/applications/1", headers=_auth(owner))
    card = r.json()
    assert card["telegram"] == "masha_style" and card["name"] == "Маша"
    assert all(p["url"].startswith("memory://moodboard/1/") for p in card["photos"])
    async with sm() as s:
        logs = (await s.scalars(select(AdminAuditLog))).all()
    assert len(logs) == 1 and logs[0].action == AdminAuditAction.MOODBOARD_PHOTO_VIEW
    assert (logs[0].moderator_id, logs[0].target_type, logs[0].target_id) == (owner, "moodboard", 1)
    assert logs[0].reason == "front"

    assert (
        await api.get("/admin/moodboard/applications/99", headers=_auth(mod))
    ).status_code == 404
    bad = await api.get("/admin/moodboard/applications?limit=101", headers=_auth(mod))
    assert bad.status_code == 422


async def test_admin_anonymized_card(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, _mod, _plain = await _staff(sm, monkeypatch)
    async with sm() as s, s.begin():
        s.add(
            _app(
                status="SUBMITTED",
                submitted_at=datetime.now(UTC),
                anonymized_at=datetime.now(UTC),
                telegram=None,
                email=None,
                name=None,
                photos=[{"kind": "front", "key": None, "bytes": 1, "w": 5, "h": 6}],
            )
        )
    card = (await api.get("/admin/moodboard/applications/1", headers=_auth(owner))).json()
    assert card["anonymized"] is True and card["telegram"] is None
    assert card["version"] == "2.2"  # строка до 15.10: дефолт колонки
    assert card["readable"] is None  # прошлую версию CRM печатает как есть
    assert card["photos"] == [{"kind": "front", "w": 5, "h": 6, "url": None}]
    async with sm() as s:
        assert (await s.scalars(select(AdminAuditLog))).first() is None


async def test_admin_export_and_funnel(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _owner, mod, _plain = await _staff(sm, monkeypatch)
    _r, token = await _create(api)
    answers = {"places": [{"space": "home", "variety": "own", "own": "мастерская"}]}
    # 10 минут на первом экране, перерыв 20 минут, минута на втором: от первого события до
    # последнего 31 минута, чистого времени на экранах — 11 (tester L5).
    t0 = -3_600.0
    events = [
        {"kind": "enter", "screen": "dir-1", "at": _at(t0)},
        {"kind": "done", "screen": "dir-1", "at": _at(t0 + 600)},
        {"kind": "enter", "screen": "dir-2", "at": _at(t0 + 1_800)},
        {"kind": "done", "screen": "dir-2", "at": _at(t0 + 1_860)},
    ]
    r = await _req(
        api, "PATCH", "/moodboard/application", token, json={"answers": answers, "events": events}
    )
    assert r.status_code == 200, r.text
    r = await api.get("/admin/moodboard/applications/1/export", headers=_auth(mod))
    assert r.status_code == 200
    assert 'filename="moodboard-1.json"' in r.headers["content-disposition"]
    data = r.json()
    row = await _row(sm)
    assert (data["id"], data["version"], data["minutes"]) == (1, vocab.VERSION, 31)
    assert data["answers"]["places"] == row.answers["places"]
    assert data["metaphor_order"] == row.metaphor_order
    assert "telegram" not in data and "email" not in data and "photos" not in data
    card = (await api.get("/admin/moodboard/applications/1", headers=_auth(mod))).json()
    assert card["funnel"] == [
        {"screen": "dir-1", "seconds": 600},
        {"screen": "dir-2", "seconds": 60},
    ]
    assert card["minutes"] == 31 and card["active_minutes"] == 11
    page = (await api.get("/admin/moodboard/applications", headers=_auth(mod))).json()
    assert (page["items"][0]["minutes"], page["items"][0]["active_minutes"]) == (31, 11)


async def test_admin_export_empty(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _owner, mod, _plain = await _staff(sm, monkeypatch)
    await _create(api)
    data = (await api.get("/admin/moodboard/applications/1/export", headers=_auth(mod))).json()
    assert data["answers"] == {}
    card = (await api.get("/admin/moodboard/applications/1", headers=_auth(mod))).json()
    assert card["minutes"] is None and card["active_minutes"] is None  # событий нет


def test_funnel_and_minutes() -> None:
    t0 = datetime(2026, 10, 10, 10, 0, tzinfo=UTC)

    def ev(kind: str, screen: str, sec: int) -> dict[str, Any]:
        return {"kind": kind, "screen": screen, "at": (t0 + timedelta(seconds=sec)).isoformat()}

    events = [
        ev("enter", "dir-1", 0),
        ev("done", "dir-1", 10),
        ev("enter", "dir-2", 10),
        ev("enter", "dir-1", 20),  # вернулась назад — второй заход складывается
        ev("done", "dir-1", 25),
        ev("done", "dir-2", 40),
        ev("done", "q-1", 41),  # done без enter не считается
        ev("enter", "photos", 50),  # enter без пары — строка есть, секунд нет
        ev("enter", "photos", 60),
        ev("done", "photos", 75),
        ev("enter", "q-2", 80),  # tester L8: enter без единого done — строка с 0 секунд
    ]
    events.insert(0, events.pop(5))  # пришло из очереди позже — порядок по времени
    steps = [(s.screen, s.seconds) for s in svc.funnel(events)]
    assert steps == [("dir-1", 15), ("dir-2", 30), ("photos", 15), ("q-2", 0)]
    assert svc.minutes(events) == 1
    assert svc.minutes([]) is None and svc.funnel([]) == []


# ---- конфиг и хранилище -----------------------------------------------------------------------


def _prod(**over: object) -> dict[str, object]:
    """Минимальный набор, с которым прод-гарды пропускают старт (как в test_promo_codes)."""
    base: dict[str, object] = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "sms_dev_mode": False,
        "phone_hash_salt": "prod-salt",
        "acquisition_ip_hmac_secret": "y" * 40,
        "storage_backend": "s3",
        "s3_access_key": "real-key",
        "s3_secret_key": "real-secret",
        "s3_public_bucket": "swap-public",
        "s3_private_bucket": "swap-private",
        "s3_public_url_base": "https://cdn.example/swap-public",
        "admin_password": "a-very-long-admin-password",
    }
    base.update(over)
    return base


def _prod_settings(**over: object) -> Settings:
    return Settings(_env_file=None, **_prod(**over))  # type: ignore[arg-type]


def _boot_warnings(**over: object) -> list[str]:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _prod_settings(**over)
    return [str(w.message) for w in caught]


def test_prod_open_form_requires_secure_cookie() -> None:
    """Security L-2: набор открыт и кука без Secure — прод не взлетает; набор закрыт — только
    предупреждение."""
    with pytest.raises(ValueError, match="MOODBOARD_COOKIE_SECURE must be true"):
        _prod_settings(moodboard_enabled=True, moodboard_cookie_secure=False)
    assert any(
        "MOODBOARD_COOKIE_SECURE=false" in m for m in _boot_warnings(moodboard_cookie_secure=False)
    )
    assert not any("MOODBOARD_COOKIE_SECURE" in m for m in _boot_warnings(moodboard_enabled=True))


def test_prod_open_form_without_captcha_warns() -> None:
    """Security L-5: набор открыт, а капча выключена или без ключа — предупреждение на старте."""
    marker = "MOODBOARD_ENABLED=true but the captcha is off"
    assert any(marker in m for m in _boot_warnings(moodboard_enabled=True))
    assert any(marker in m for m in _boot_warnings(moodboard_enabled=True, captcha_enabled=True))
    with_key = _boot_warnings(
        moodboard_enabled=True, captcha_enabled=True, smartcaptcha_server_key="srv-key"
    )
    assert not any(marker in m for m in with_key)
    assert not any(marker in m for m in _boot_warnings())  # набор закрыт — молчим


async def test_storage_no_store_for_moodboard_photos() -> None:
    """Security L-3: фото анкеты — `private, no-store`, а не годовой immutable."""
    assert cache_control_for("moodboard/1/front-abc.jpg") == "private, no-store"
    assert cache_control_for("items/a.jpg") == "public, max-age=31536000, immutable"
    assert cache_control_for("avatars/a.jpg") == "private, max-age=31536000, immutable"
    calls: list[dict[str, Any]] = []

    class FakeS3:
        def put_object(self, **kw: Any) -> None:
            calls.append(kw)

    s3 = S3StorageProvider.__new__(S3StorageProvider)
    s3._client = FakeS3()
    s3._public_bucket, s3._private_bucket = "swap-public", "swap-private"
    await s3.put("moodboard/1/front-abc.jpg", b"x", "image/jpeg")
    assert calls[0]["CacheControl"] == "private, no-store"
    assert calls[0]["Bucket"] == "swap-private"


# ---- пакет для генерации в ChatGPT (спека v2-4 §5) ---------------------------------------------

_ROOT = Path(__file__).resolve().parents[2]


def test_package_texts_match_landing() -> None:
    """Подписи справочника — копия `content.ts`: формулировки лендинга и пакета не разъехались."""
    path = _ROOT / "frontend-landing/src/lib/moodboard/content.ts"
    if not path.exists():
        pytest.skip("лендинг лежит рядом только в монорепе")
    src = path.read_text(encoding="utf-8")

    def quoted(s: str) -> bool:
        return f"'{s}'" in src

    labels: list[str] = [
        *vocab.DIRECTIONS.values(),
        *vocab.REACTIONS.values(),
        *vocab.OCCASIONS.values(),
        *vocab.WEARING.values(),
        *vocab.S2_WHERE.values(),
        *vocab.RELEVANCE_PLACE.values(),
        *vocab.ATMOSPHERES.values(),
        *vocab.PLACE_MAIN.values(),
        *(name for name, _hex in vocab.COLORS.values()),
        *(side for pair in vocab.COMPARISONS.values() for side in pair),
        *vocab.COMPARISON_ANSWERS.values(),
        *vocab.CONFIDENCE.values(),
        *vocab.ANIMALS.values(),
        *vocab.ANIMAL_FEATURES.values(),
        *vocab.RELEVANCE_PLANT.values(),
        *vocab.PLANT_REFINE.values(),
    ]
    for label, options in vocab.DETAILS.values():
        labels += [label, *options.values()]
    for q in vocab.SELF.values():
        labels += [q.text, *q.options.values()]
    for label, varieties in vocab.SPACES.values():
        labels += [label, *varieties.values()]
    for question, options in vocab.OBSERVATIONS.values():
        labels += [question, *options.values()]
    for name, desc in vocab.PLANTS.values():
        labels += [name, desc]
    for label in vocab.CAT_TYPES.values():
        head, sub = label.rstrip(")").split(" (")
        labels += [head, sub]
    missing = [x for x in labels if not quoted(x)]
    assert not missing, missing


PACKAGE_ANSWERS: dict[str, Any] = {
    **FULL_ANSWERS,
    "animals": {
        "me": [{"slug": "koshka", "type": "oriental"}, {"slug": "lisa", "type": "песец"}],
        "wish": [{"slug": "lev", "type": None}],
        "features": ["gaze", "surface"],
        "text": "спокойный взгляд",
    },
    "plants": {
        "items": [
            {"slug": "hellebore", "relevance": "self", "refine": ["shade"], "text": "тёмный"},
            {"slug": "iris", "relevance": "like"},
            {"slug": "protea", "relevance": "wish"},
            {"slug": "poppy", "relevance": "no", "text": "слишком ярко"},
        ]
    },
}


async def _submitted(api: httpx.AsyncClient, answers: dict[str, Any]) -> None:
    _r, token = await _create(api)
    await _fill(api, token)
    r = await _req(api, "PATCH", "/moodboard/application", token, json={"answers": answers})
    assert r.status_code == 200, r.text
    assert (
        await _req(api, "POST", "/moodboard/application/submit", token, json={})
    ).status_code == 200


async def test_admin_package_zip(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, mod, _plain = await _staff(sm, monkeypatch)
    await _submitted(api, PACKAGE_ANSWERS)
    url = "/admin/moodboard/applications/1/package"
    assert (await api.get(url, headers=_auth(mod))).status_code == 403  # фото — только супер-админу
    r = await api.get(url, headers=_auth(owner))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert 'filename="mood-1.zip"' in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    attach = [
        "1-animal-me-koshka.jpg",
        "2-cat-type-oriental.jpg",
        "3-animal-me-lisa.jpg",
        "4-plant-self-hellebore.jpg",
        "5-plant-like-iris.jpg",
        "6-animal-wish-lev.jpg",
        "7-plant-wish-protea.jpg",
    ]
    texts = ["00_START_HERE.md", "README.txt", "message.md", "data.json", "passports.md"]
    assert sorted(z.namelist()) == sorted(
        [f"mood-1/{t}" for t in texts]
        + [f"mood-1/attach/{a}" for a in attach]
        + ["mood-1/photo/portrait.jpg"]
    )
    assert z.read("mood-1/photo/portrait.jpg")[:2] == b"\xff\xd8"
    assert (
        z.read("mood-1/attach/1-animal-me-koshka.jpg")
        == (pkg.ASSETS_DIR / "cards/animal-koshka.jpg").read_bytes()
    )

    data = json.loads(z.read("mood-1/data.json"))
    assert data["questionnaire_version"] == vocab.VERSION
    assert data["photo"] == {"portrait_cell": True, "photo_sent_to_you": False}
    assert [a["file"] for a in data["attachments"]] == [f"attach/{a}" for a in attach]
    assert data["final"]["main_association"]["text"] == "Туманный лес"
    assert data["final"]["missing"] is None
    styles = {s["id"]: s for s in data["styles"]}
    assert set(styles) == {"style:01", "style:03", "style:06"}
    assert len(data["styles_not_answered"]) == 11
    # «Другое» с текстом идёт одной строкой, а не «Другое» и «Другое: …» подряд.
    assert (styles["style:01"]["status"], styles["style:01"]["when"]) == (
        "self",
        ["Каждый день", "Другое: на выставки"],
    )
    assert styles["style:01"]["wearing"] == "Иногда ношу"
    assert (styles["style:06"]["status"], styles["style:06"]["disliked"]) == (
        "not_for_me",
        "бахрома",
    )
    s1 = next(x for x in data["self_answers"] if x["id"] == "S1")
    assert (s1["chosen"], s1["status"]) == (["Спокойная", "Свободная"], "self")
    s7 = next(x for x in data["self_answers"] if x["id"] == "S7")
    assert (s7["status"], s7["too_much"]) == ("limit", "банты везде")
    assert data["places"] == [
        {
            "id": "place:1",
            "place": "Лес",
            "variety": "Смешанный",
            "relevance": "Это про меня",
            "status": "self",
            "atmosphere": "Прохладная туманная",
            "what_matters": ["Воздух"],
        }
    ]
    colors = data["colors"]
    assert [c["color"] for c in colors["favorite"]["items"]] == ["Шалфей", "графитовый с синевой"]
    assert colors["face_comparisons"][0]["answer"] == "Правый: Глубокий синий"
    assert colors["face_observations"] == [
        {
            "id": "obs:metal",
            "question": "Какой металл у лица смотрится лучше?",
            "answer": "Серебро",
            "status": "observation",
        }
    ]
    me = data["animals"]["me"]
    assert me[0]["type"] == "Вытянутая и графичная (ориентальный)" and me[0]["image"] == 1
    assert (me[1]["type"], me[1]["image"]) == ("песец", 3)
    assert data["animals"]["wish"][0] == {
        "id": "animal:wish:lev",
        "animal": "Лев",
        "type": None,
        "status": "aspirational",
        "image": 6,
    }
    plants = {p["id"]: p for p in data["plants"]["items"]}
    assert (plants["plant:hellebore"]["status"], plants["plant:hellebore"]["image"]) == ("self", 4)
    assert (plants["plant:protea"]["status"], plants["plant:protea"]["image"]) == (
        "aspirational",
        7,
    )
    assert (plants["plant:poppy"]["status"], plants["plant:poppy"]["image"]) == ("not_for_me", None)

    passports = z.read("mood-1/passports.md").decode()
    assert "## 1. Холодный минимализм (Cold Minimalism) — Это мой стиль [style:01]" in passports
    assert "## 6. Бохо 70s — Не моё [style:06]" in passports and "«вышивка»" in passports
    # «Красиво, но не для меня» — без одежды и палитры: это не её гардероб.
    idea = passports.split("## 3. Нежная романтика — Красиво, но не для меня [style:03]")[1]
    idea = idea.split("## ")[0]
    assert "«кружево»" in idea and "Палитра" not in idea and "комплекты" not in idea
    assert "## 2." not in passports  # чужие паспорта не даём
    message = z.read("mood-1/message.md").decode()
    assert "[PASTE BELOW" not in message and "## data.json" in message
    assert "7. 7-plant-wish-protea.jpg" in message and "## 1. Холодный минимализм" in message
    start = z.read("mood-1/00_START_HERE.md").decode()
    assert "This archive is the package" in start and "Туманный лес" not in start
    readme = z.read("mood-1/README.txt").decode()
    # С её фото внутри zip целиком в ChatGPT не грузят (ревью промпт-инженера 15.10).
    assert "photo/portrait.jpg" in readme and "Zip целиком в ChatGPT не загружай" in readme
    assert "Сделай по 00_START_HERE.md" not in readme
    # Последний блок сообщения: ячейка и «рисуй сразу», ячейка не называется портретом.
    assert message.rstrip().endswith("Do not quote her Russian words in it.")
    assert "Portrait cell: YES." in message and 'never "portrait"' in message
    assert "Portrait cell: YES." in start
    for name in texts:
        text = z.read(f"mood-1/{name}").decode()
        assert "masha_style" not in text and "masha@example.ru" not in text and "Маша" not in text

    async with sm() as s:
        logs = (await s.scalars(select(AdminAuditLog))).all()
    assert [(log.action, log.moderator_id, log.reason) for log in logs] == [
        (AdminAuditAction.MOODBOARD_PHOTO_VIEW, owner, "package:portrait")
    ]


async def test_admin_package_without_portrait_permission(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Фото загружено, но разрешения вставить его в мудборд нет: в пакет оно не идёт, ячейки нет."""
    owner, _mod, _plain = await _staff(sm, monkeypatch)
    await _submitted(api, {**FULL_ANSWERS, "photo": {"portrait_use": False}})
    r = await api.get("/admin/moodboard/applications/1/package", headers=_auth(owner))
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert not [n for n in z.namelist() if "/photo/" in n]
    data = json.loads(z.read("mood-1/data.json"))
    assert data["photo"]["portrait_cell"] is False
    readme = z.read("mood-1/README.txt").decode()
    assert "photo/portrait.jpg" not in readme and "Сделай по 00_START_HERE.md" in readme
    assert "Portrait cell: NO." in z.read("mood-1/message.md").decode()
    async with sm() as s:
        assert (await s.scalars(select(AdminAuditLog))).first() is None


async def test_admin_package_states(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, _mod, _plain = await _staff(sm, monkeypatch)
    await _create(api)  # черновик
    r = await api.get("/admin/moodboard/applications/1/package", headers=_auth(owner))
    assert r.status_code == 409 and r.json()["error"] == "moodboard_package_unavailable"
    async with sm() as s, s.begin():  # отправленная анкета прежней версии
        s.add(_app(status="SUBMITTED", submitted_at=datetime.now(UTC)))
    r = await api.get("/admin/moodboard/applications/2/package", headers=_auth(owner))
    assert r.status_code == 409
    await _submitted(api, FULL_ANSWERS)
    async with sm() as s, s.begin():  # обезличена: ответы остались, фото нет
        await s.execute(
            update(MoodboardApplication)
            .where(MoodboardApplication.id == 3)
            .values(anonymized_at=datetime.now(UTC))
        )
    r = await api.get("/admin/moodboard/applications/3/package", headers=_auth(owner))
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert not [n for n in z.namelist() if "/photo/" in n]
    r = await api.get("/admin/moodboard/applications/99/package", headers=_auth(owner))
    assert r.status_code == 404


def test_same_answers_do_not_rewrite_the_jsonb() -> None:
    """HR5 2026-10-19 (surface M-1): повтор того же ответа не переназначает `answers` — SQLAlchemy
    не пишет новую версию JSONB на каждое «сохранение без изменений»."""
    from app.schemas.moodboard import MoodboardPatchIn

    app = MoodboardApplication(answers={}, events=[], step=1)
    body = MoodboardPatchIn.model_validate({"answers": {"colors": {"avoid": "оранжевый"}}})
    svc.apply_patch(app, body)
    first = app.answers
    assert first["colors"]["avoid"] == "оранжевый"
    svc.apply_patch(app, body)
    assert app.answers is first
    svc.apply_patch(
        app, MoodboardPatchIn.model_validate({"answers": {"colors": {"avoid": "серый"}}})
    )
    assert app.answers is not first and app.answers["colors"]["avoid"] == "серый"
