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
import importlib.util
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
from app.services import moodboard_bridge as port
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
    "directions": [
        {"n": n, "mark": "love" if n == 1 else "no", "chips": ["серый"] if n == 1 else []}
        for n in range(1, 15)
    ],
    "draping": {"q1": "silver", "q2": "fresh", "q3": "unknown", "q4": "kills"},
    "questions": {
        "1": ["а", "в"],
        "2": ["д"],
        "3": ["а"],
        "4": ["г"],
        "5": ["б"],
        "6": ["г"],
        "7": [],
    },
    "plants": [{"slug": slug, "mark": "no"} for slug in vocab.PLANTS],
    "env": {"spaces": [{"space": "forest", "variety": "coniferous"}], "atmosphere": "cool_foggy"},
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
        json={"answers": FULL_ANSWERS, "height_cm": 168, "step": 8},
    )
    assert r.status_code == 200, r.text
    for kind in vocab.REQUIRED_PHOTO_KINDS:
        assert (await _upload(api, token, kind, _jpeg())).status_code == 200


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
            "answers": {"draping": {"q1": "gold"}},
            "step": 4,
            "events": [{"kind": "enter", "screen": "drape-1", "at": at}],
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
                "directions": [{"n": 3, "mark": "meh", "chips": [" молочный ", "", "молочный"]}],
                "animals": {"features": ["gaze"], "feature_other": "уши"},
            },
            "step": 2,  # «Назад» шаг не уменьшает
            "height_cm": 170,
            "events": [{"kind": "done", "screen": "drape-1", "at": at}],
        },
    )
    assert r.status_code == 200, r.text
    draft = r.json()
    assert draft["step"] == 4 and draft["height_cm"] == 170
    a = draft["answers"]
    assert a["draping"]["q1"] == "gold" and a["draping"]["q2"] is None
    assert a["directions"] == [{"n": 3, "mark": "meh", "chips": ["молочный"], "text": ""}]
    # «другое» не выбрано → свой текст признака не хранится.
    assert a["animals"]["feature_other"] is None and a["animals"]["me"] == []
    row = await _row(sm)
    assert [e["kind"] for e in row.events] == ["enter", "done"]
    assert row.events[0]["screen"] == "drape-1"


_DIR_OK = {"n": 1, "mark": "love", "chips": ["серый"]}


@pytest.mark.parametrize(
    "body",
    [
        {"answers": {"bible": {}}},  # нет такого раздела
        {"answers": {"directions": [{"n": 1, "mark": "love"}]}},  # ❤️ без чипа и текста
        {"answers": {"directions": [{"n": 1, "mark": "meh", "text": "да"}]}},  # 2 символа
        {"answers": {"directions": [_DIR_OK, _DIR_OK]}},  # повтор номера
        {"answers": {"directions": [{**_DIR_OK, "n": 15}]}},
        {"answers": {"directions": [{**_DIR_OK, "mark": "like"}]}},
        {"answers": {"directions": [{**_DIR_OK, "chips": ["я" * 61]}]}},
        {"answers": {"directions": [{**_DIR_OK, "chips": [str(i) for i in range(21)]}]}},
        {"answers": {"directions": [{**_DIR_OK, "text": "я" * 301}]}},
        {"answers": {"directions": [{**_DIR_OK, "extra": 1}]}},
        {"answers": {"draping": {"q1": "bronze"}}},
        {"answers": {"draping": {"q5": "gold"}}},
        {"answers": {"questions": {"4": ["а", "б"]}}},  # 4–6 — ровно одна буква
        {"answers": {"questions": {"5": []}}},
        {"answers": {"questions": {"1": []}}},  # 1–3 — хотя бы одна
        {"answers": {"questions": {"2": ["e"]}}},  # латиница
        {"answers": {"questions": {"7": ["а", "а"]}}},
        {"answers": {"questions": {"8": ["а"]}}},
        {"answers": {"animals": {"me": [{"slug": s} for s in ("lisa", "lev", "rys")]}}},
        {"answers": {"animals": {"wish": [{"slug": s} for s in ("lisa", "lev", "rys")]}}},
        {"answers": {"animals": {"me": [{"slug": "lisa"}, {"slug": "lisa"}]}}},
        # Tester M3: одно животное и «это я», и «хочу такой образ».
        {"answers": {"animals": {"me": [{"slug": "lisa"}], "wish": [{"slug": "lisa"}]}}},
        {"answers": {"animals": {"me": [{"slug": "tigr"}]}}},
        {"answers": {"animals": {"features": ["lines", "gaze", "pose", "motion"]}}},
        {"answers": {"animals": {"features": ["ears"]}}},
        {"answers": {"animals": {"own": "я" * 61}}},
        {"answers": {"animals": {"text": "я" * 301}}},
        {
            "answers": {
                "plants": [{"slug": "anemone", "mark": "meh", "chips": ["x"], "aspiration": "me"}]
            }
        },
        {"answers": {"plants": [{"slug": "rose", "mark": "no"}]}},
        {"answers": {"plants": [{"slug": "iris", "mark": "love"}]}},
        {"answers": {"plants": [{"slug": "iris", "mark": "no"}, {"slug": "iris", "mark": "no"}]}},
        {"answers": {"env": {"spaces": [{"space": "forest", "variety": "lake"}]}}},
        {"answers": {"env": {"spaces": [{"space": "forest", "variety": "own"}]}}},
        {"answers": {"env": {"spaces": [{"space": "space", "variety": "own", "own": "луна"}]}}},
        {"answers": {"env": {"spaces": []}}},
        {
            "answers": {
                "env": {
                    "spaces": [
                        {"space": "forest", "variety": "mixed"},
                        {"space": "water", "variety": "sea"},
                        {"space": "city", "variety": "modern"},
                    ]
                }
            }
        },
        {"answers": {"env": {"spaces": [{"space": "home"}], "atmosphere": "gloomy"}}},
        {"height_cm": 139},
        {"height_cm": 201},
        {"step": 9},
        {"events": [{"kind": "enter", "screen": "dir-1", "at": "2026-10-10T10:00:00Z"}] * 201},
        {"events": [{"kind": "enter", "screen": "d" * 41, "at": "2026-10-10T10:00:00Z"}]},
        {"events": [{"kind": "view", "screen": "dir-1", "at": "2026-10-10T10:00:00Z"}]},
        # Tester L1: перевод в UTC выходит за границы datetime — раньше 500.
        {"events": [{"kind": "enter", "screen": "dir-1", "at": "0001-01-01T00:00:00+14:00"}]},
        {"events": [{"kind": "enter", "screen": "dir-1", "at": "9999-12-31T23:59:59-14:00"}]},
        # Tester L1: NUL в любом тексте ответов — 422, а не 500 на коммите.
        {"answers": {"directions": [{**_DIR_OK, "text": "серый\x00"}]}},
        {"answers": {"directions": [{**_DIR_OK, "chips": ["се\x00рый"]}]}},
        {"answers": {"animals": {"me": [{"slug": "koshka", "type": "мой\x00тип"}]}}},
        {"answers": {"animals": {"own": "ёж\x00"}}},
        {"answers": {"animals": {"features": ["other"], "feature_other": "у\x00ши"}}},
        {"answers": {"animals": {"text": "\x00"}}},
        {"answers": {"plants": [{"slug": "iris", "mark": "meh", "text": "си\x00ний"}]}},
        {"answers": {"env": {"spaces": [{"space": "home", "variety": "own", "own": "\x00дача"}]}}},
    ],
)
async def test_patch_rules_422_and_nothing_saved(
    api: httpx.AsyncClient, sm: SM, body: dict[str, Any]
) -> None:
    _r, token = await _create(api)
    r = await _req(api, "PATCH", "/moodboard/application", token, json=body)
    assert r.status_code == 422 and r.json()["error"] == "validation_error", r.text
    row = await _row(sm)
    assert row.answers == {} and row.events == [] and row.height_cm is None and row.step == 1


async def test_patch_positive_edges(api: httpx.AsyncClient) -> None:
    _r, token = await _create(api)
    body = {
        "answers": {
            "directions": [{"n": 2, "mark": "love", "text": "  кружево  "}],
            "animals": {
                "me": [{"slug": "koshka", "type": "somali"}, {"slug": "lisa", "type": "песец"}],
                "wish": [{"slug": "lev", "type": None}],  # tester M3: не из «это я»
                "features": ["other", "gaze"],
                "feature_other": "уши",
            },
            "plants": [{"slug": "iris", "mark": "love", "chips": ["синий"], "aspiration": "wish"}],
            "env": {
                "spaces": [
                    {"space": "city", "variety": "gothic", "own": "лишнее"},
                    {"space": "home", "variety": "own", "own": "мастерская"},
                ],
                "atmosphere": "dark_mysterious",
            },
        }
    }
    r = await _req(api, "PATCH", "/moodboard/application", token, json=body)
    assert r.status_code == 200, r.text
    a = r.json()["answers"]
    assert a["directions"][0]["text"] == "кружево"
    assert a["animals"]["feature_other"] == "уши"
    assert a["env"]["spaces"][0]["own"] is None  # не «своё» — текст не нужен
    assert a["env"]["spaces"][1]["own"] == "мастерская"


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
        "answers": {"draping": {"q1": "gold"}},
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
    assert row.answers["draping"]["q1"] == "gold"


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
    r = await _upload(api, token, "fav1", _png(), name="a.png")
    assert [p["kind"] for p in r.json()["photos"]] == ["front", "fav1"]
    fav = (await _row(sm)).photos[1]["key"]
    assert fav.endswith(".jpg")
    assert Image.open(io.BytesIO(mem_storage.store[fav])).format == "JPEG"
    r = await _req(api, "DELETE", "/moodboard/application/photos/front", token)
    assert r.status_code == 200 and [p["kind"] for p in r.json()["photos"]] == ["fav1"]
    assert second not in mem_storage.store
    r = await _req(api, "DELETE", "/moodboard/application/photos/front", token)
    assert r.status_code == 200  # пустой слот — не ошибка


async def test_photo_exif_rotation_and_strip(
    api: httpx.AsyncClient, sm: SM, mem_storage: MemoryStorageProvider
) -> None:
    _r, token = await _create(api)
    r = await _upload(api, token, "profile", _jpeg(300, 200, orientation=6))
    assert r.json()["photos"] == [{"kind": "profile", "w": 200, "h": 300}]  # повёрнуто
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
    second = await _upload(api, token, "profile", _jpeg())
    # Свой код (tester N3): лендинг тихо повторяет только его, а не часовой лимит фото.
    assert second.status_code == 429 and second.json()["error"] == "moodboard_upload_busy"
    release.set()
    assert (await first).status_code == 200
    r = await _upload(api, token, "profile", _jpeg())  # лок снят
    assert r.status_code == 200
    assert [p["kind"] for p in (await _row(sm)).photos] == ["front", "profile"]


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


async def test_submit_incomplete_lists_missing(api: httpx.AsyncClient) -> None:
    _r, token = await _create(api)
    await _upload(api, token, "front", _jpeg())
    r = await _req(api, "POST", "/moodboard/application/submit", token, json={})
    assert r.status_code == 422 and r.json()["error"] == "moodboard_incomplete"
    assert r.json()["details"]["missing"] == [
        "photos.profile",
        "photos.full",
        "height_cm",
        "directions",
        "draping",
        "questions",
        "plants",
        "env",
    ]
    partial = {
        "answers": {
            **FULL_ANSWERS,
            "directions": FULL_ANSWERS["directions"][:13],
            "env": {"spaces": [{"space": "forest"}], "atmosphere": "cool_foggy"},
        },
        "height_cm": 160,
    }
    await _req(api, "PATCH", "/moodboard/application", token, json=partial)
    r = await _req(api, "POST", "/moodboard/application/submit", token, json={})
    assert r.json()["details"]["missing"] == ["photos.profile", "photos.full", "directions", "env"]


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


async def test_incomplete_submit_does_not_burn_captcha(
    api: httpx.AsyncClient, captcha_on: list[str]
) -> None:
    _r, token = await _create(api, captcha_token="ok-create")
    r = await _req(
        api, "POST", "/moodboard/application/submit", token, json={"captcha_token": "ok-x"}
    )
    assert r.status_code == 422 and r.json()["error"] == "moodboard_incomplete"
    assert captcha_on == ["ok-create"]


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
    assert card["height_cm"] == 168 and card["consent_version"] == svc.CONSENT_VERSION
    assert [p["kind"] for p in card["photos"]] == ["front", "profile", "full"]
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
    assert logs[0].reason == "front,profile,full"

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
    assert card["photos"] == [{"kind": "front", "w": 5, "h": 6, "url": None}]
    async with sm() as s:
        assert (await s.scalars(select(AdminAuditLog))).first() is None


async def test_admin_export_bridge_names(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _owner, mod, _plain = await _staff(sm, monkeypatch)
    _r, token = await _create(api)
    answers = {
        "env": {
            "spaces": [
                {"space": "forest", "variety": "coniferous"},
                {"space": "home", "variety": "own", "own": "мастерская"},
            ],
            "atmosphere": "cool_foggy",
        }
    }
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
    assert (
        data["id"] == 1 and data["minutes"] == 31 and data["answers"]["env"] == row.answers["env"]
    )
    names = data["bridge_names"]
    assert list(names["animals"]) == row.metaphor_order["animals"]
    assert set(names["animals"].values()) == set(vocab.ANIMALS.values())
    assert names["plants"]["hellebore"] == "тёмный морозник" and len(names["plants"]) == 10
    assert names["env"] == ["лес/хвойный"]  # «своё» в голоса не идёт
    assert names["atmosphere"] == "прохладная и туманная"  # tester L2: имя из ENV_ATMOSPHERES
    assert "telegram" not in data and "email" not in data and "photos" not in data
    card = (await api.get("/admin/moodboard/applications/1", headers=_auth(mod))).json()
    assert card["funnel"] == [
        {"screen": "dir-1", "seconds": 600},
        {"screen": "dir-2", "seconds": 60},
    ]
    assert card["minutes"] == 31 and card["active_minutes"] == 11
    page = (await api.get("/admin/moodboard/applications", headers=_auth(mod))).json()
    assert (page["items"][0]["minutes"], page["items"][0]["active_minutes"]) == (31, 11)


async def test_admin_export_without_atmosphere(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    _owner, mod, _plain = await _staff(sm, monkeypatch)
    await _create(api)
    data = (await api.get("/admin/moodboard/applications/1/export", headers=_auth(mod))).json()
    assert data["bridge_names"]["atmosphere"] is None and data["bridge_names"]["env"] == []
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


def test_vocab_matches_bridge() -> None:
    """Имена справочника = имена `bridge.py`: экспорт кормит мост без перевода."""
    path = Path(__file__).resolve().parents[2] / "docs/research/mood-2026-10-10/bridge.py"
    if not path.exists():
        pytest.skip("bridge.py лежит только рядом со спекой")
    spec = importlib.util.spec_from_file_location("mood_bridge", path)
    assert spec is not None and spec.loader is not None
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    assert set(bridge.VOTES["directions"]) == set(vocab.DIRECTIONS)  # номера паспортов, 14.10
    assert list(vocab.ANIMALS.values()) == bridge.ANKETA_ANIMALS
    assert list(vocab.PLANTS.values()) == bridge.ANKETA_PLANTS
    assert list(vocab.ATMOSPHERES.values()) == bridge.ENV_ATMOSPHERES
    assert [name for name, _v in vocab.SPACES.values()] == bridge.ENV_SPACES
    keys = {
        vocab.env_bridge_key(space, variety)
        for space, (_name, varieties) in vocab.SPACES.items()
        for variety in varieties
    }
    assert keys == set(bridge.VOTES["env"])
    assert vocab.metaphor_order(7)["animals"] == [
        next(s for s, n in vocab.ANIMALS.items() if n == name)
        for name in bridge.shuffled(bridge.ANKETA_ANIMALS, 7)
    ]
    assert set(vocab.QUESTION_LETTERS) == set(bridge.POLE_OF[1])


# ---- конфиг и хранилище -----------------------------------------------------------------------


def _prod(**over: object) -> dict[str, object]:
    """Минимальный набор, с которым прод-гарды пропускают старт (как в test_promo_codes)."""
    base: dict[str, object] = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "sms_dev_mode": False,
        "phone_hash_salt": "prod-salt",
        "item_geo_secret": "y" * 40,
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


# ---- пакет для генерации в ChatGPT (спека §10) ------------------------------------------------

_ROOT = Path(__file__).resolve().parents[2]


def _load_bridge() -> Any:
    path = _ROOT / "docs/research/mood-2026-10-10/bridge.py"
    if not path.exists():
        pytest.skip("bridge.py лежит только рядом со спекой")
    spec = importlib.util.spec_from_file_location("mood_bridge", path)
    assert spec is not None and spec.loader is not None
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    return bridge


def test_bridge_port_matches_bridge() -> None:
    """Порт на бэке = `bridge.py`: те же таблицы и те же ответы функций."""
    bridge = _load_bridge()
    assert port.WORLDS == tuple(bridge.WORLDS) and set(port.WORLD_DESCRIPTIONS) == set(port.WORLDS)
    assert port.VOTES == bridge.VOTES and port.POLE_OF == bridge.POLE_OF
    assert port.SUBTYPES == bridge.SUBTYPES and port.CAP_FLOOR == bridge.CAP_FLOOR
    assert port.vote_capacity() == bridge.vote_capacity()
    cases = [
        ([2, 8, 9], ["спокойная"], ["камелия"], ["город/современный"], [3], None),
        (
            [11, 3],
            ["нежная", "дикая"],
            ["тёмный морозник"],
            ["город/готический"],
            [],
            "тёмная и загадочная",
        ),
        (
            [6, 4, 12, 5],
            ["живая"],
            ["мак", "клематис"],
            ["вода/море", "простор/луг"],
            [1, 13],
            "мягкая и солнечная",
        ),
        ([], [], [], [], [], None),
    ]
    for hearts, poles, plants, env, crosses, atmo in cases:
        ours = port.world_by_answers(hearts, poles, plants, env, crosses)
        assert ours == bridge.world_by_answers(hearts, poles, plants, env, crosses)
        for world, _share, _votes in ours[:3]:
            assert port.subtype(world, hearts, poles, plants, env, atmo) == bridge.subtype(
                world, hearts, poles, plants, env, atmo
            )
    answers_42 = {1: ["а", "в"], 2: ["д"], 4: ["г"], 5: ["б"], 6: ["г"]}
    assert port.poles_core(answers_42) == bridge.poles_core(answers_42)


@pytest.mark.parametrize(
    ("draping", "temperature", "metal"),
    [
        ({"q1": "silver", "q2": "fresh", "q3": "tired"}, "холодная", "серебро"),
        ({"q1": "gold", "q2": "dull", "q3": "fits"}, "тёплая", "золото"),
        ({"q1": "silver", "q2": "fresh", "q3": "unknown"}, "холодная", "серебро"),
        ({"q1": "unknown", "q2": "dull", "q3": "fits"}, "тёплая", "золото"),
        ({"q1": "silver", "q2": "dull", "q3": "unknown"}, "нейтральная", "серебро и золото"),
        ({"q1": "silver", "q2": "unknown", "q3": "unknown"}, "нейтральная", "серебро и золото"),
        ({}, "нейтральная", "серебро и золото"),
    ],
)
def test_palette_base_rules(draping: dict[str, str], temperature: str, metal: str) -> None:
    """Ранбук §3: три в одну сторону или две плюс «не знаю» — эта сторона, иначе нейтральная."""
    base = port.palette_base(draping)
    assert (base["temperature"], base["metal"]) == (temperature, metal)


def test_palette_base_accents_and_face() -> None:
    lively = port.palette_base({"q4": "lively"})
    assert "до 30 %" in lively["accents"] and lively["not_near_face"] == []
    muted = port.palette_base({"q2": "dull", "q3": "tired", "q4": "kills"})
    assert muted["accents"] == "только приглушённые акценты"
    assert muted["not_near_face"] == [
        "чёрный",
        "пыльная роза и шалфей",
        "яркие чистые цвета (фуксия, электрик)",
    ]
    assert "приглушённые" in port.palette_base({"q4": "unknown"})["accents"]


def test_package_texts_match_landing() -> None:
    """Тексты пакета — копия `content.ts`: формулировки на лендинге и в пакете не разъехались."""
    path = _ROOT / "frontend-landing/src/lib/moodboard/content.ts"
    if not path.exists():
        pytest.skip("лендинг лежит рядом только в монорепе")
    src = path.read_text(encoding="utf-8")

    def quoted(s: str) -> bool:
        return f"'{s}'" in src

    for text, opts in pkg.QUESTIONS.values():
        assert quoted(text) and all(quoted(o) for o in opts), text
    for text, opts in pkg.DRAPING.values():
        assert quoted(text) and all(quoted(o) for o in opts.values()), text
    for name, desc in pkg.PLANTS.values():
        assert quoted(name) and quoted(desc), name
    for label in pkg.CAT_TYPES.values():
        head, sub = label.rstrip(")").split(" (")
        assert quoted(head) and quoted(sub), label
    labels = [
        *pkg.FEATURES.values(),
        *pkg.SPACES.values(),
        *pkg.MARK.values(),
        *pkg.ASPIRATION.values(),
    ]
    assert all(quoted(x) for x in labels)
    assert pkg._UNKNOWN in src and pkg.ENV_QUESTION in src


PACKAGE_ANSWERS: dict[str, Any] = {
    **FULL_ANSWERS,
    "directions": [
        {"n": 2, "mark": "love", "text": "только на работу"},
        {"n": 5, "mark": "love", "text": "цвета мои"},
        {"n": 10, "mark": "no", "text": "а вот серебро да"},
        *({"n": n, "mark": "no"} for n in range(1, 15) if n not in (2, 5, 10)),
    ],
    "animals": {
        "me": [{"slug": "koshka", "type": "oriental"}, {"slug": "lisa", "type": "песец"}],
        "wish": [{"slug": "lev", "type": None}],
        "features": ["gaze", "surface"],
        "text": "спокойный взгляд",
    },
    "plants": [
        {"slug": "hellebore", "mark": "love", "text": "моё", "aspiration": "me"},
        {"slug": "iris", "mark": "love", "text": "красиво"},
        {"slug": "protea", "mark": "love", "text": "сила", "aspiration": "wish"},
        *(
            {"slug": s, "mark": "no"}
            for s in vocab.PLANTS
            if s not in ("hellebore", "iris", "protea")
        ),
    ],
}


async def test_admin_package_zip(
    api: httpx.AsyncClient, sm: SM, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, mod, _plain = await _staff(sm, monkeypatch)
    _r, token = await _create(api)
    await _fill(api, token)
    r = await _req(api, "PATCH", "/moodboard/application", token, json={"answers": PACKAGE_ANSWERS})
    assert r.status_code == 200, r.text
    assert (
        await _req(api, "POST", "/moodboard/application/submit", token, json={})
    ).status_code == 200

    url = "/admin/moodboard/applications/1/package"
    assert (await api.get(url, headers=_auth(mod))).status_code == 403  # фото — только супер-админу
    r = await api.get(url, headers=_auth(owner))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert 'filename="mood-1.zip"' in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    attach = [
        "1-front.jpg",
        "2-animal-me-koshka.jpg",
        "3-cat-type-oriental.jpg",
        "4-animal-me-lisa.jpg",
        "5-plant-me-hellebore.jpg",
        "6-plant-love-iris.jpg",
        "7-animal-wish-lev.jpg",
        "8-plant-wish-protea.jpg",
    ]
    assert sorted(z.namelist()) == sorted(
        ["mood-1/README.txt", "mood-1/message.md", "mood-1/data.json"]
        + [f"mood-1/attach/{a}" for a in attach]
    )
    assert z.read("mood-1/attach/1-front.jpg")[:2] == b"\xff\xd8"
    assert (
        z.read("mood-1/attach/2-animal-me-koshka.jpg")
        == (pkg.ASSETS_DIR / "cards/animal-koshka.jpg").read_bytes()
    )

    data = json.loads(z.read("mood-1/data.json"))
    assert [a["file"] for a in data["attachments"]] == [f"attach/{a}" for a in attach]
    computed = data["computed"]
    assert len(computed["world_candidates"]) == 3 and computed["poles"]["core"]
    shares = [c["share"] for c in computed["world_candidates"]]
    assert shares == sorted(shares, reverse=True)
    assert computed["palette_base"]["temperature"] == "холодная"  # серебро, освежает, «не знаю»
    assert computed["palette_base"]["accents"] == "только приглушённые акценты"
    assert [(d["passport"], d["kind"]) for d in data["directions"]] == [
        (2, "B"),
        (5, "B"),
        (10, "D"),
    ]
    assert len(data["directions_no_comment"]["Не моё"]) == 11
    me = data["animals"]["me"]
    assert me[0] == {"animal": "Кошка", "type": "Вытянутая и графичная (ориентальный)", "image": 2}
    assert me[1] == {"animal": "Лиса", "type": "песец", "image": 4}
    assert data["animals"]["wish"] == [{"animal": "Лев", "type": None, "image": 7}]
    assert data["animals"]["features"] == ["Взгляд", "Шерсть, перья, поверхность"]
    plants = {p["plant"]: p for p in data["plants"]}
    assert (plants["Тёмный морозник"]["kind"], plants["Тёмный морозник"]["image"]) == ("A", 5)
    assert (plants["Ирис"]["kind"], plants["Протея"]["kind"]) == ("B", "C")
    q1 = data["questions"][0]
    assert q1["chosen"] == ["Живая, открытая, лёгкая", "Спокойная и собранная"]
    assert data["questions"][6] == {**data["questions"][6], "kind": "D", "chosen": []}
    assert data["environment"]["places"] == [{"space": "Лес", "variety": "Хвойный", "own": None}]
    assert data["environment"]["atmosphere"] == "Прохладная и туманная"

    message = z.read("mood-1/message.md").decode()
    assert "[PASTE BELOW" not in message and "## data.json" in message
    assert "#### 2. Структурная классика (Structural Classic)" in message
    assert "#### 10. Rock Feminine" in message and "«а вот серебро да»" in message
    assert "#### 1. Холодный минимализм" not in message  # чужие паспорта не даём
    assert "8. 8-plant-wish-protea.jpg" in message
    for name in ("mood-1/README.txt", "mood-1/message.md", "mood-1/data.json"):
        text = z.read(name).decode()
        assert "masha_style" not in text and "masha@example.ru" not in text and "Маша" not in text

    async with sm() as s:
        logs = (await s.scalars(select(AdminAuditLog))).all()
    assert [(log.action, log.moderator_id, log.reason) for log in logs] == [
        (AdminAuditAction.MOODBOARD_PHOTO_VIEW, owner, "package:front")
    ]

    await _create(api)  # черновик
    r = await api.get("/admin/moodboard/applications/2/package", headers=_auth(owner))
    assert r.status_code == 409 and r.json()["error"] == "moodboard_package_unavailable"
    async with sm() as s, s.begin():
        await s.execute(
            update(MoodboardApplication)
            .where(MoodboardApplication.id == 1)
            .values(anonymized_at=datetime.now(UTC))
        )
    assert (await api.get(url, headers=_auth(owner))).status_code == 409
    assert (
        await api.get("/admin/moodboard/applications/99/package", headers=_auth(owner))
    ).status_code == 404
