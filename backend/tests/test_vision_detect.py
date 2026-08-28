"""D-67 photo auto-detect: the stateless /vision/detect endpoint (consent gate, flow validation,
oversize/corrupt → fail-to-empty, day quota) + the Anthropic provider's parsing/validation."""

from __future__ import annotations

import io
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api import vision as vision_api
from app.api.deps import get_vision_detect_provider
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models.enums import WardrobeWarmth
from app.models.user import User
from app.services import vision_detect
from app.services.vision_detect import AnthropicVisionDetectProvider, VisionDetection


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), (90, 130, 150)).save(buf, "JPEG")
    return buf.getvalue()


async def _user(sm: async_sessionmaker, phone: str, *, consent: bool) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, district="Хамовники", trans_border_consent=consent)
        s.add(u)
        await s.flush()
        return u.id


class _RecordingProvider:
    """Records calls so a test can assert the endpoint DID / DID NOT hit the (paid) model."""

    def __init__(self, det: VisionDetection | None = None) -> None:
        self.calls = 0
        self.custom_categories: list[tuple[int, str]] = []
        self.category_hint: str | None = None
        self._det = det or VisionDetection()

    async def detect(
        self,
        *,
        image: bytes,
        mime: str,
        custom_categories: tuple[tuple[int, str], ...] = (),
        category_hint: str | None = None,
    ) -> VisionDetection:
        self.calls += 1
        self.custom_categories = list(custom_categories)
        self.category_hint = category_hint
        return self._det


def _use_provider(p: _RecordingProvider) -> None:
    # the api fixture clears dependency_overrides on teardown
    app.dependency_overrides[get_vision_detect_provider] = lambda: p


# ── endpoint ─────────────────────────────────────────────────────────────────────────────────


async def test_happy_path_returns_group_and_title(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79997770001", consent=True)
    prov = _RecordingProvider(
        VisionDetection(
            group_key="BOTTOMS",
            title="Синие джинсы",
            warmth=WardrobeWarmth.MID,
            visual_attrs={"color_primary": "BLUE", "style_tags": ["CASUAL"]},
        )
    )
    _use_provider(prov)
    r = await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"flow": "feed"},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "group_key": "BOTTOMS",
        "title": "Синие джинсы",
        "custom_category_id": None,
        # D-118: утепление едет тем же ответом того же вызова — отдельного запроса к провайдеру
        # под него не появилось, и это главное свойство всей затеи.
        "warmth": "MID",
        # B-77 этап 2: атомик — тем же ответом того же вызова, по той же причине.
        "category_key": None,
        # §12.2: визуальные оси — тем же ответом, наружу как отдал провайдер (валидация — его).
        "visual_attrs": {"color_primary": "BLUE", "style_tags": ["CASUAL"]},
    }
    assert prov.calls == 1


async def test_no_consent_is_empty_and_makes_no_call(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79997770002", consent=False)
    prov = _RecordingProvider(VisionDetection(group_key="TOPS", title="Футболка"))
    _use_provider(prov)
    r = await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"flow": "wardrobe"},
    )
    assert r.status_code == 200
    assert r.json() == {
        "group_key": None,
        "title": None,
        "custom_category_id": None,
        "warmth": None,
        "category_key": None,
        "visual_attrs": {},  # §12.2: fail-to-empty пуст и по новой оси
    }
    assert prov.calls == 0  # the photo never left РФ


async def test_invalid_flow_422(api: httpx.AsyncClient, sm: async_sessionmaker) -> None:
    uid = await _user(sm, "+79997770003", consent=True)
    _use_provider(_RecordingProvider())
    r = await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"flow": "spam"},
    )
    assert r.status_code == 422 and r.json()["error"] == "invalid_flow"


async def test_oversize_is_empty_no_call(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_photo_bytes", 100)
    uid = await _user(sm, "+79997770004", consent=True)
    prov = _RecordingProvider(VisionDetection(group_key="TOPS"))
    _use_provider(prov)
    r = await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", b"0" * 200, "image/jpeg")},
        data={"flow": "feed"},
    )
    assert r.status_code == 200 and r.json()["group_key"] is None
    assert prov.calls == 0


async def test_corrupt_photo_is_empty_no_call(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    uid = await _user(sm, "+79997770005", consent=True)
    prov = _RecordingProvider(VisionDetection(group_key="TOPS"))
    _use_provider(prov)
    r = await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", b"this is not an image", "image/jpeg")},
        data={"flow": "feed"},
    )
    assert r.status_code == 200 and r.json()["title"] is None
    assert prov.calls == 0  # unreadable → no wasted call/quota


async def test_daily_quota_429(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "vision_detect_max_per_day", 2)
    uid = await _user(sm, "+79997770006", consent=True)
    prov = _RecordingProvider(VisionDetection(group_key="TOPS", title="Топ"))
    _use_provider(prov)

    async def _call() -> httpx.Response:
        return await api.post(
            "/vision/detect",
            headers=_auth(uid),
            files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
            data={"flow": "feed"},
        )

    assert (await _call()).status_code == 200
    assert (await _call()).status_code == 200
    third = await _call()
    assert third.status_code == 429 and third.json()["error"] == "vision_detect_quota_exceeded"
    assert prov.calls == 2  # the rejected 3rd never reached the model


async def test_default_stub_provider_returns_empty(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    # No provider override → the module default (vision_detect_provider="stub") → empty suggestion.
    uid = await _user(sm, "+79997770007", consent=True)
    r = await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"flow": "feed"},
    )
    assert r.status_code == 200 and r.json() == {
        "group_key": None,
        "title": None,
        "custom_category_id": None,
        "warmth": None,
        "category_key": None,
        "visual_attrs": {},  # §12.2: стаб не выдумывает осей
    }


# ── AnthropicVisionDetectProvider (parsing / validation, HTTP faked) ───────────────────────────


class _FakeResp:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeClient:
    def __init__(self, payload: dict[str, Any], *, boom: bool = False) -> None:
        self._payload = payload
        self._boom = boom

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *_: object) -> bool:
        return False

    async def post(self, *_: object, **__: object) -> _FakeResp:
        if self._boom:
            raise RuntimeError("transport boom")
        return _FakeResp(self._payload)


def _tool_use(inp: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "tool_use", "input": inp}]}


def _provider() -> AnthropicVisionDetectProvider:
    return AnthropicVisionDetectProvider(
        api_key="k",
        endpoint="https://api.anthropic.com",
        model_id="claude-haiku-4-5",
        timeout_sec=6,
    )


async def test_provider_parses_valid_response(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _tool_use({"group_key": "BOTTOMS", "title": "  Синие «джинсы»  "})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(payload))
    det = await _provider().detect(image=b"img", mime="image/jpeg")
    assert det.group_key == "BOTTOMS"
    assert det.title == "Синие «джинсы"  # normalized: trimmed + wrapping quote stripped


async def test_provider_parses_warmth_and_drops_a_hallucinated_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D-118. Валидация кодом, а не доверием к форс-тулу: enum в схеме — просьба, а не гарантия,
    и «ОЧЕНЬ ТЁПЛАЯ» обязана схлопнуться в None, а не доехать до БД. Цена промаха здесь выше
    обычной опечатки: неверное утепление уводит погодный подбор, причём молча."""
    ok = _tool_use({"group_key": "TOPS", "title": "Свитер", "warmth": "WARM"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(ok))
    assert (await _provider().detect(image=b"i", mime="image/jpeg")).warmth is WardrobeWarmth.WARM

    junk = _tool_use({"group_key": "TOPS", "title": "Свитер", "warmth": "ОЧЕНЬ ТЁПЛАЯ"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(junk))
    assert (await _provider().detect(image=b"i", mime="image/jpeg")).warmth is None

    # Поле отсутствует целиком (старый ответ, обрезанный вывод) — тоже None, не падение.
    missing = _tool_use({"group_key": "TOPS", "title": "Свитер"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(missing))
    det = await _provider().detect(image=b"i", mime="image/jpeg")
    assert det.warmth is None and det.group_key == "TOPS"


async def test_provider_drops_offlist_group(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _tool_use({"group_key": "NOT_A_GROUP", "title": "Шапка"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(payload))
    det = await _provider().detect(image=b"img", mime="image/jpeg")
    assert det.group_key is None  # hallucinated code → dropped
    assert det.title == "Шапка"


async def test_provider_fails_to_empty_on_transport_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient({}, boom=True))
    det = await _provider().detect(image=b"img", mime="image/jpeg")
    assert det == VisionDetection()


async def test_provider_accepts_a_category_consistent_with_the_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B-77 этап 2: атомик проходит только вместе со своей группой."""
    ok = _tool_use({"group_key": "BOTTOMS", "title": "Шорты", "category_key": "BOTTOMS_SHORTS"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(ok))
    det = await _provider().detect(image=b"i", mime="image/jpeg")
    assert det.group_key == "BOTTOMS" and det.category_key == "BOTTOMS_SHORTS"


async def test_provider_drops_a_category_from_another_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FR-5.2: «group=BOTTOMS, category=TOPS_TOPS» не имеет права дойти до `_EXPOSED_ATOMICS` —
    рассогласование роняет атомик, группа остаётся (она провалидирована отдельно)."""
    bad = _tool_use({"group_key": "BOTTOMS", "title": "Топ", "category_key": "TOPS_TOPS"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(bad))
    det = await _provider().detect(image=b"i", mime="image/jpeg")
    assert det.group_key == "BOTTOMS" and det.category_key is None


async def test_provider_drops_junk_category(monkeypatch: pytest.MonkeyPatch) -> None:
    """Мусор вне каталога и атомик без группы (group_key=null) схлопываются в None: без группы
    сверять консистентность не с чем, а не-строка не должна уронить парсер."""
    junk = _tool_use({"group_key": "TOPS", "title": "Топ", "category_key": "NOT_AN_ATOMIC"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(junk))
    assert (await _provider().detect(image=b"i", mime="image/jpeg")).category_key is None

    orphan = _tool_use({"group_key": None, "title": "Топ", "category_key": "TOPS_TOPS"})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(orphan))
    assert (await _provider().detect(image=b"i", mime="image/jpeg")).category_key is None

    notstr = _tool_use({"group_key": "TOPS", "title": "Топ", "category_key": 7})
    monkeypatch.setattr(vision_detect, "foreign_client", lambda _t: _FakeClient(notstr))
    assert (await _provider().detect(image=b"i", mime="image/jpeg")).category_key is None


async def test_oversize_upload_is_read_capped_not_buffered(
    api: httpx.AsyncClient, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review 2026-08-19 (M-6): ручка читала тело голым `photo.read()` — ВСЁ в память
    ещё до проверки размера. `read_upload_capped` написана ровно против этого паттерна и
    используется на всех прочих путях загрузки; сюда её не подключили.

    Поведение (оверсайз → пусто) не изменилось и покрыто соседним тестом — здесь проверяется, что
    ремень ВООБЩЕ пристёгнут: без него регрессия не видна ни по одному ответу.
    """
    seen: list[int] = []
    real = vision_api.read_upload_capped

    async def spy(file: Any, max_bytes: int) -> bytes:
        seen.append(max_bytes)
        return await real(file, max_bytes)

    monkeypatch.setattr(vision_api, "read_upload_capped", spy)
    monkeypatch.setattr(get_settings(), "max_photo_bytes", 100)
    uid = await _user(sm, "+79997770021", consent=True)
    prov = _RecordingProvider(VisionDetection(group_key="TOPS"))
    _use_provider(prov)

    r = await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", b"0" * 5000, "image/jpeg")},
        data={"flow": "feed"},
    )
    assert r.status_code == 200 and r.json()["group_key"] is None
    assert seen == [100], "чтение загрузки не проходит через потолок"
    assert prov.calls == 0


async def test_banned_user_cannot_drive_paid_vision_call(
    api: httpx.AsyncClient, sm: async_sessionmaker
) -> None:
    """Security review 2026-08-19 (M-7): каждый вызов — платный Haiku. Ручка сидела на
    `CurrentUser`, и временно забаненный (D-22) продолжал жечь бюджет: 60 вызовов в сутки на
    аккаунт, которому вообще запрещено действовать."""
    from datetime import UTC, datetime, timedelta

    uid = await _user(sm, "+79997770022", consent=True)
    async with sm() as s, s.begin():
        u = await s.get(User, uid)
        assert u is not None
        u.banned_until = datetime.now(UTC) + timedelta(days=7)

    prov = _RecordingProvider(VisionDetection(group_key="TOPS"))
    _use_provider(prov)
    r = await api.post(
        "/vision/detect",
        headers=_auth(uid),
        files={"photo": ("x.jpg", _jpeg(), "image/jpeg")},
        data={"flow": "feed"},
    )
    assert r.status_code == 403 and r.json()["error"] == "account_banned"
    assert prov.calls == 0
