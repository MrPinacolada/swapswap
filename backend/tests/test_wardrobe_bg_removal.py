"""D-66: background-removal worker — stub no-op, real cutout, failure fallback, idempotency."""

from __future__ import annotations

import asyncio
import io

import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.enums import BgStatus, WardrobeSourceType
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services.bg_removal import StubBgRemovalProvider
from app.services.storage import MemoryStorageProvider
from app.workers import wardrobe


async def _user(
    sm: async_sessionmaker[AsyncSession], phone: str, *, trans_border: bool = True
) -> int:
    """`trans_border` по умолчанию True: пэкшот-тесты ниже проверяют сам конвейер, а гейт согласия
    заперт отдельным тестом с False."""
    async with sm() as s, s.begin():
        u = User(phone=phone, name="Аня", city="moscow", trans_border_consent=trans_border)
        s.add(u)
        await s.flush()
        return u.id


async def _pending_item(
    sm: async_sessionmaker[AsyncSession], storage: MemoryStorageProvider, user_id: int
) -> int:
    key = "wardrobe/original.jpg"
    await storage.put(key, b"jpeg-bytes", "image/jpeg")
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=user_id,
            source_type=WardrobeSourceType.OWN,
            original_photo_key=key,
            bg_status=BgStatus.PENDING,
        )
        s.add(wi)
        await s.flush()
        return wi.id


class _FakeCutoutProvider:
    async def remove_background(self, *, image: bytes) -> bytes:
        return b"cutout-png"


class _BoomProvider:
    async def remove_background(self, *, image: bytes) -> bytes:
        raise RuntimeError("model exploded")


async def test_stub_reuses_original_and_marks_done(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993331000")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, StubBgRemovalProvider(), mem_storage, wid)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    # stub → no cutout produced → reuse the original as the cutout.
    assert item.cutout_photo_key == item.original_photo_key


async def test_real_provider_stores_cutout(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993331001")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, _FakeCutoutProvider(), mem_storage, wid)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    assert item.cutout_photo_key is not None
    assert item.cutout_photo_key != item.original_photo_key
    assert item.cutout_photo_key.startswith("wardrobe/")
    assert await mem_storage.get(item.cutout_photo_key) == b"cutout-png"


async def test_failure_marks_failed_without_consuming_retry(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993331002")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, _BoomProvider(), mem_storage, wid)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.FAILED
    assert item.cutout_photo_key is None
    assert item.bg_retry_count == 0  # an auto-failure never eats a manual retry


async def test_idempotent_skips_non_pending(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    uid = await _user(sm, "+79993331003")
    wid = await _pending_item(sm, mem_storage, uid)

    # First run → DONE with the stub (cutout == original).
    await wardrobe.process_bg_removal(sm, StubBgRemovalProvider(), mem_storage, wid)
    # A re-run with a real provider must NOT re-process (already DONE).
    await wardrobe.process_bg_removal(sm, _FakeCutoutProvider(), mem_storage, wid)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.cutout_photo_key == item.original_photo_key  # unchanged by the second run


async def test_onnx_provider_produces_rgba_cutout() -> None:
    """The real self-host path: onnxruntime + the vendored u2netp model → a valid RGBA PNG of the
    (downscaled) original size. Guards the preprocessing/compositing, not mask quality."""
    from app.services.bg_removal import _MODELS_DIR, OnnxU2NetBgRemovalProvider

    model = _MODELS_DIR / "u2netp.onnx"
    if not model.exists():  # vendored blob absent (e.g. shallow checkout) → nothing to verify
        pytest.skip("u2netp.onnx not vendored in this checkout")

    src = io.BytesIO()
    Image.new("RGB", (240, 180), (200, 120, 90)).save(src, format="JPEG")
    provider = OnnxU2NetBgRemovalProvider(str(model), 512)

    out = await provider.remove_background(image=src.getvalue())

    assert out is not None
    with Image.open(io.BytesIO(out)) as res:
        assert res.mode == "RGBA"
        # Кадр подрезается по альфа-боксу с полями (плитки одного визуального размера), поэтому
        # точный размер здесь не инвариант: на одноцветной картинке маска — произвольное пятно.
        # Инварианты — что кадр НЕ ужат сверх исходника (потолок `input_px` больше 240) и не пуст.
        assert 0 < res.width <= 240 and 0 < res.height <= 180


class _HangingProvider:
    """Вырезка, которая «зависла» — прод-инцидент 2026-08-16 (134с вместо 1-2с)."""

    async def remove_background(self, *, image: bytes) -> bytes:
        await asyncio.sleep(30)
        return b"never"


async def test_timeout_marks_failed_and_frees_the_queue(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Настройка bg_removal_timeout_sec была объявлена и НИГДЕ не применялась: патологически
    медленная вырезка держала семафор и оставляла юзера с вечным шимером. Теперь она падает
    в FAILED — интерфейс честно показывает оригинал и даёт «повторить»."""
    uid = await _user(sm, "+79993331010")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, _HangingProvider(), mem_storage, wid, timeout_sec=1)

    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.FAILED
    assert item.cutout_photo_key is None  # оригинал остаётся тем, что видит юзер


# ---------------------------------------------------------------------------------------------
# Пэкшот перед вырезкой (owner 2026-09-04). Модель fashn недокументирована и может исчезнуть —
# поэтому главное свойство здесь не «работает», а «отказ пэкшота никогда не ломает вещь».
# ---------------------------------------------------------------------------------------------


class _RecordingCutout:
    """Вырезка, запоминающая, ЧТО ей дали на вход — единственный способ проверить, что после
    пэкшота маска режет его выход, а не оригинал."""

    def __init__(self) -> None:
        self.received: list[bytes] = []

    async def remove_background(self, *, image: bytes) -> bytes:
        self.received.append(image)
        return b"cutout-of-" + image


class _OkPackshot:
    async def run(
        self, *, image: bytes, mime: str = "image/jpeg", garment: object = None
    ) -> bytes:
        return b"packshot-png"


class _BoomPackshot:
    async def run(
        self, *, image: bytes, mime: str = "image/jpeg", garment: object = None
    ) -> bytes:
        raise RuntimeError("model renamed / credits over / proxy down")


class _HangingPackshot:
    async def run(
        self, *, image: bytes, mime: str = "image/jpeg", garment: object = None
    ) -> bytes:
        await asyncio.sleep(30)
        return b"never"


async def _events(sm: async_sessionmaker[AsyncSession]) -> list[str]:
    from sqlalchemy import select

    from app.models.analytics_event import AnalyticsEvent

    async with sm() as s:
        return [e.lower() for e in (await s.scalars(select(AnalyticsEvent.event_type))).all()]


async def _usage(sm: async_sessionmaker[AsyncSession]) -> list[tuple[str, int | None, int, int]]:
    from sqlalchemy import select

    from app.models.feature_usage import FeatureUsage

    async with sm() as s:
        rows = (await s.scalars(select(FeatureUsage).order_by(FeatureUsage.id))).all()
        return [(r.feature, r.user_id, r.calls, r.ref_id or 0) for r in rows]


async def test_packshot_output_feeds_the_cutout(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Маска режет ВЫХОД пэкшота, а не оригинал: в этом весь смысл связки — на белом фоне вырез
    чистый, вешалки нет."""
    uid = await _user(sm, "+79993331020")
    wid = await _pending_item(sm, mem_storage, uid)
    cut = _RecordingCutout()

    await wardrobe.process_bg_removal(sm, cut, mem_storage, wid, packshot=_OkPackshot())

    assert cut.received == [b"packshot-png"]
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    assert item.cutout_photo_key is not None
    assert await mem_storage.get(item.cutout_photo_key) == b"cutout-of-packshot-png"
    assert "wardrobe_bg_packshot" in await _events(sm)
    # D-138 (ревью 14 W-4): оплаченный кадр — строка журнала расхода в момент оплаты, не по
    # `bg_packshot` задним числом (вещь удалят — расход за месяц худел бы).
    assert await _usage(sm) == [("wardrobe_add", uid, 1, wid)]


async def test_the_third_attempt_stops_paying_for_the_packshot(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """D-142 (владелец 2026-09-09): «две попытки платно, с третьей бесплатно».

    Пэкшот — платный внешний вызов. Если он не помог дважды, третий раз платить за него незачем:
    вырезка идёт локальным ONNX, который и так стоит фолбэком. Проверяем именно РАСХОД, а не
    результат: вещь остаётся рабочей в обоих случаях, и тест, смотрящий только на `bg_status`,
    прошёл бы и на неограниченных тратах."""
    uid = await _user(sm, "+79993331030")
    wid = await _pending_item(sm, mem_storage, uid)
    cut = _RecordingCutout()

    async with sm() as s, s.begin():
        item = await s.get(WardrobeItem, wid)
        assert item is not None
        item.bg_retry_count = 2  # два платных захода уже были

    await wardrobe.process_bg_removal(sm, cut, mem_storage, wid, packshot=_OkPackshot())

    assert cut.received == [b"jpeg-bytes"], "резали не оригинал — значит пэкшот вызвали"
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE  # вещь рабочая, просто без платного шага
    # None, а не False: False значит «пробовали и не вышло», а тут не пробовали вовсе — та же
    # семантика, что при отсутствии провайдера или согласия.
    assert item.bg_packshot is None
    assert "wardrobe_bg_packshot" not in await _events(sm)
    assert await _usage(sm) == [], "за третью попытку списали деньги"


async def test_packshot_failure_falls_back_to_the_original(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Отказ пэкшота — не отказ вещи. Маска режет оригинал, статус DONE, а в аналитике остаётся
    след отката: по его доле видно, что модель переименовали или кончились кредиты."""
    uid = await _user(sm, "+79993331021")
    wid = await _pending_item(sm, mem_storage, uid)
    cut = _RecordingCutout()

    await wardrobe.process_bg_removal(sm, cut, mem_storage, wid, packshot=_BoomPackshot())

    assert cut.received == [b"jpeg-bytes"]  # оригинал из _pending_item
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    events = await _events(sm)
    assert "wardrobe_bg_packshot_fallback" in events
    assert "wardrobe_bg_packshot" not in events
    assert await _usage(sm) == []  # провайдер кадр не вернул — платить не за что


async def test_packshot_timeout_falls_back_without_failing_the_item(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Зависший пэкшот отсекается СВОИМ бюджетом и не трогает бюджет вырезки: вещь не уходит в
    FAILED из-за чужого сервера."""
    uid = await _user(sm, "+79993331022")
    wid = await _pending_item(sm, mem_storage, uid)
    cut = _RecordingCutout()

    await wardrobe.process_bg_removal(
        sm,
        cut,
        mem_storage,
        wid,
        timeout_sec=5,
        packshot=_HangingPackshot(),
        packshot_timeout_sec=1,
    )

    assert cut.received == [b"jpeg-bytes"]
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    assert "wardrobe_bg_packshot_fallback" in await _events(sm)


async def test_without_packshot_nothing_is_emitted(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Выключенный пэкшот = поведение до правки, в том числе в аналитике: ни одной новой строки."""
    uid = await _user(sm, "+79993331023")
    wid = await _pending_item(sm, mem_storage, uid)

    await wardrobe.process_bg_removal(sm, _FakeCutoutProvider(), mem_storage, wid)

    events = await _events(sm)
    assert not any(e.startswith("wardrobe_bg_packshot") for e in events)


def test_finish_mask_tightens_the_edge_and_keeps_full_size() -> None:
    """Пост-обработка маски: полупрозрачной каймы становится меньше, размер — полный кадр.

    Синтетика: мягкий круг с широким градиентом по краю (то, что отдаёт сеть). До обработки
    градиент занимает заметную долю пикселей, после — узкое кольцо. Это и есть «тени по контуру».
    """
    from PIL import ImageDraw, ImageFilter

    from app.services.bg_removal import finish_mask

    soft = Image.new("L", (320, 320), 0)
    ImageDraw.Draw(soft).ellipse((60, 60, 260, 260), fill=255)
    soft = soft.filter(ImageFilter.GaussianBlur(12))  # широкая мягкая кайма, как у u2netp

    size = (960, 1280)
    hard = finish_mask(soft, size)
    assert hard.size == size

    def semi_share(m: Image.Image) -> float:
        hist = m.histogram()
        semi = sum(hist[17:240])
        return semi / max(sum(hist[240:]), 1)

    before = semi_share(soft.resize(size, Image.Resampling.BICUBIC))
    after = semi_share(hard)
    assert after < before / 2, (before, after)
    assert after > 0, "край не должен стать ступенькой без сглаживания"


async def test_packshot_needs_trans_border_consent(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Без трансграничного согласия оригинал кадра за границу НЕ уезжает (152-ФЗ, единое
    трансграничное согласие pd-consent.md, Цели 4/7): пэкшот
    не вызывается вовсе, маска режет оригинал, и в аналитике НЕТ ни «пэкшот», ни «откат» — это
    не отказ провайдера, а осознанный пропуск шага. Тот же гейт, что у детекта в `api/vision.py`
    (security review 2026-09-04, HIGH-1)."""
    uid = await _user(sm, "+79993331024", trans_border=False)
    wid = await _pending_item(sm, mem_storage, uid)
    cut = _RecordingCutout()

    class _MustNotRun:
        async def run(
        self, *, image: bytes, mime: str = "image/jpeg", garment: object = None
    ) -> bytes:
            raise AssertionError("пэкшот вызван без трансграничного согласия")

    await wardrobe.process_bg_removal(sm, cut, mem_storage, wid, packshot=_MustNotRun())

    assert cut.received == [b"jpeg-bytes"]
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    assert not any(e.startswith("wardrobe_bg_packshot") for e in await _events(sm))


class _PickyCutout:
    """Вырезка, которой чужой кадр «не по зубам»: на выходе пэкшота падает, оригинал режет."""

    def __init__(self) -> None:
        self.received: list[bytes] = []

    async def remove_background(self, *, image: bytes) -> bytes:
        self.received.append(image)
        if image == b"garbage-from-provider":
            raise OSError("cannot identify image file")
        return b"cutout-of-" + image


class _GarbagePackshot:
    async def run(
        self, *, image: bytes, mime: str = "image/jpeg", garment: object = None
    ) -> bytes:
        return b"garbage-from-provider"


async def test_unusable_packshot_output_retries_on_the_original(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Выход пэкшота, который маска не смогла разобрать, — отказ ПЭКШОТА, а не вещи: вторая
    попытка идёт по оригиналу, вещь DONE, в аналитике — откат. Без этого любая странность в
    ответе провайдера роняла бы вещь в FAILED мимо обещанного фолбэка (ревью 2026-09-04, F1)."""
    uid = await _user(sm, "+79993331025")
    wid = await _pending_item(sm, mem_storage, uid)
    cut = _PickyCutout()

    await wardrobe.process_bg_removal(sm, cut, mem_storage, wid, packshot=_GarbagePackshot())

    assert cut.received == [b"garbage-from-provider", b"jpeg-bytes"]
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    assert await mem_storage.get(item.cutout_photo_key or "") == b"cutout-of-jpeg-bytes"
    events = await _events(sm)
    assert "wardrobe_bg_packshot_fallback" in events
    assert "wardrobe_bg_packshot" not in events


class _MimeRecordingPackshot:
    def __init__(self) -> None:
        self.mimes: list[str] = []

    async def run(
        self, *, image: bytes, mime: str = "image/jpeg", garment: object = None
    ) -> bytes:
        self.mimes.append(mime)
        return b"packshot-png"


async def test_packshot_gets_the_mime_of_the_original(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Оригинал бывает PNG (скриншот из галереи хранится как PNG) — data-URL обязан говорить
    правду, иначе провайдер вправе отклонить job (ревью 2026-09-04, F2)."""
    uid = await _user(sm, "+79993331026")
    key = "wardrobe/original.png"
    await mem_storage.put(key, b"png-bytes", "image/png")
    async with sm() as s, s.begin():
        wi = WardrobeItem(
            user_id=uid,
            source_type=WardrobeSourceType.OWN,
            original_photo_key=key,
            bg_status=BgStatus.PENDING,
        )
        s.add(wi)
        await s.flush()
        wid = wi.id
    ps = _MimeRecordingPackshot()

    await wardrobe.process_bg_removal(sm, _RecordingCutout(), mem_storage, wid, packshot=ps)

    assert ps.mimes == ["image/png"]


class _NoneOnPackshotCutout:
    """Маска, честно отвечающая «выреза нет» на выходе пэкшота (вырожденная маска → None), а на
    оригинале режущая как обычно."""

    def __init__(self) -> None:
        self.received: list[bytes] = []

    async def remove_background(self, *, image: bytes) -> bytes | None:
        self.received.append(image)
        return None if image == b"packshot-png" else b"cutout-of-" + image


async def test_empty_mask_on_packshot_output_retries_on_the_original(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """«Выреза нет» на выходе пэкшота — такой же провал, как исключение: повтор по оригиналу и
    линия ОТКАТА, а не DONE с вешалкой в кадре и записью об успехе (ревью 2026-09-04, N1)."""
    uid = await _user(sm, "+79993331027")
    wid = await _pending_item(sm, mem_storage, uid)
    cut = _NoneOnPackshotCutout()

    await wardrobe.process_bg_removal(sm, cut, mem_storage, wid, packshot=_OkPackshot())

    assert cut.received == [b"packshot-png", b"jpeg-bytes"]
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.DONE
    assert await mem_storage.get(item.cutout_photo_key or "") == b"cutout-of-jpeg-bytes"
    events = await _events(sm)
    assert "wardrobe_bg_packshot_fallback" in events
    assert "wardrobe_bg_packshot" not in events


class _CountingHangingCutout:
    def __init__(self) -> None:
        self.calls = 0

    async def remove_background(self, *, image: bytes) -> bytes:
        self.calls += 1
        await asyncio.sleep(30)
        return b"never"


async def test_cutout_timeout_on_packshot_output_is_not_retried(
    sm: async_sessionmaker[AsyncSession], mem_storage: MemoryStorageProvider
) -> None:
    """Таймаут вырезки НЕ повторяется по оригиналу: вторая попытка удвоила бы удержание семафора
    до 2 × timeout_sec — гарантию инцидента 2026-08-16 (ревью 2026-09-04, N2)."""
    uid = await _user(sm, "+79993331028")
    wid = await _pending_item(sm, mem_storage, uid)
    cut = _CountingHangingCutout()

    await wardrobe.process_bg_removal(
        sm, cut, mem_storage, wid, timeout_sec=1, packshot=_OkPackshot()
    )

    assert cut.calls == 1
    async with sm() as s:
        item = await s.get(WardrobeItem, wid)
    assert item is not None
    assert item.bg_status is BgStatus.FAILED
