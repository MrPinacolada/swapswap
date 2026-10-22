"""Скратч тестера (ревью D-184, 16.10): пути поста-образа на посте рубрики `zodiac_look`, которые
линия A отдельно не гоняла: «Другой текст» (случайный и явный), «Другой креатив», раскладка,
пэкшоты, картинка GPT, подпись на картинке, ZIP фото, своя картинка, одобрение и отправка с
кнопкой знака. Плюс две проверки очереди (tester 16.10 H-1/M-1, закрыты в тот же день): пост крона
ждёт неушедший образ дня, ручной пост уходит сразу и не упирается в паузу при отправке.

Сеть только подделки; платных вызовов нет (стилист выключен автоюзом conftest).
"""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.autopost import AutopostCreativeTemplate, AutopostPost, AutopostTextTemplate
from app.services.autopost import scheduling, service
from app.services.storage import MemoryStorageProvider
from tests.test_autopost import (  # noqa: F401 — фикстуры по имени
    _auth,
    _custom_png,
    _deps,
    _draft,
    _fake_tg,
    _ok,
    _upload,
    _user,
    autopost_on,
    crm,
    redis_client,
)
from tests.test_autopost_zodiac import _gen, _scorpio_shop, _zodiac_templates

SM = async_sessionmaker[AsyncSession]
_FIXTURES = (autopost_on, crm, redis_client)


async def test_zodiac_post_walks_every_look_path(
    crm: tuple[httpx.AsyncClient, int, list[Any]],
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api, mod, _ = crm
    h = _auth(mod)
    await _zodiac_templates(sm, mem_storage)
    ids = await _scorpio_shop(sm, mem_storage)
    # Второй креатив рубрики для «Другого креатива» и третий «плоский» шаблон для «Другого текста».
    async with sm() as s, s.begin():
        base = await s.scalar(
            select(AutopostCreativeTemplate).where(AutopostCreativeTemplate.key == "zodiac-scene")
        )
        assert base is not None
        s.add(
            AutopostCreativeTemplate(
                kind="zodiac_look",
                key="zodiac-scene-2",
                png_key=base.png_key,
                geometry=base.geometry,
                layouts=base.layouts,
                sha256="y" * 64,
            )
        )
        s.add(
            AutopostTextTemplate(
                kind="zodiac_look", name="Знак 3", body="<b>{{sign_gen}}</b>: {{items}}. {{temps}}."
            )
        )
        daily_creative = await s.scalar(
            select(AutopostCreativeTemplate.id).where(AutopostCreativeTemplate.kind == "daily_look")
        )
        season_tpl = await s.scalar(
            select(AutopostTextTemplate.id).where(AutopostTextTemplate.occasion == "season")
        )
    assert daily_creative is not None and season_tpl is not None

    r = await api.post(
        "/admin/autopost/generate", json={"kind": "zodiac_look", "sign": "scorpio"}, headers=h
    )
    assert r.status_code == 200, r.text
    post = r.json()
    assert post["status"] == "draft", post["fail_reason"]
    pid, v = post["id"], post["version"]
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None
        assert row.data["values"]["rubric"] == "Образ для Скорпиона"
        assert row.data["values"]["sign_dates"] == "с 23 октября по 21 ноября"
        first_text, first_creative = row.text_template_id, row.creative_template_id
        first_image = row.image_key

    # 1. «Другой текст» без явного выбора: только шаблон без повода, линт рубрики пройден.
    r = await api.post(f"/admin/autopost/posts/{pid}/regenerate", json={"version": v}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["text_template_id"] != first_text and "{{" not in r.json()["text"]
    v = r.json()["version"]
    async with sm() as s:
        t = await s.get(AutopostTextTemplate, r.json()["text_template_id"])
        assert t is not None and t.occasion is None and t.kind == "zodiac_look"
    # 2. Явный выбор сезонного шаблона у ручного поста разрешён (любой шаблон вида).
    r = await api.post(
        f"/admin/autopost/posts/{pid}/regenerate",
        json={"version": v, "text_template_id": season_tpl},
        headers=h,
    )
    assert r.status_code == 200, r.text
    text = r.json()["text"]
    assert text.startswith("<b>Сезон Скорпиона</b>") and "С 23 октября" in text
    v = r.json()["version"]
    # 3. «Другой креатив»: шаблон рубрики перерисовывает с `rubric`; шаблон образа дня — 404.
    r = await api.post(
        f"/admin/autopost/posts/{pid}/regenerate",
        json={"version": v, "creative_template_id": daily_creative},
        headers=h,
    )
    assert r.status_code == 404 and r.json()["error"] == "autopost_creative_not_found"
    async with sm() as s:
        # «Другой» — тот из двух шаблонов рубрики, что не выпал первым: выбор первого засеян датой
        # (`seed = d.toordinal() * 13 + …`), и в часть дней первым выпадает `zodiac-scene-2`.
        second = await s.scalar(
            select(AutopostCreativeTemplate.id).where(
                AutopostCreativeTemplate.kind == "zodiac_look",
                AutopostCreativeTemplate.id != first_creative,
            )
        )
    r = await api.post(
        f"/admin/autopost/posts/{pid}/regenerate",
        json={"version": v, "creative_template_id": second},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["creative_template_id"] == second != first_creative
    v = r.json()["version"]
    async with sm() as s:
        row = await s.get(AutopostPost, pid)
        assert row is not None and row.image_key and row.image_key != first_image
        assert mem_storage.store[row.image_key][:2] == b"\xff\xd8"
        assert first_image not in mem_storage.store  # старый креатив удалён

    # 4. Раскладка, пэкшоты, картинка GPT: ветка образа, а не «только у образа дня».
    r = await api.patch(
        f"/admin/autopost/posts/{pid}/layout", json={"version": v, "items": []}, headers=h
    )
    assert r.status_code == 409 and r.json()["error"] == "autopost_packshot_required", r.text
    r = await api.post(f"/admin/autopost/posts/{pid}/packshot", json={"version": v}, headers=h)
    assert r.json().get("error") != "autopost_packshot_unsupported", r.text
    r = await api.post(f"/admin/autopost/posts/{pid}/gpt-image", json={"version": v}, headers=h)
    assert r.json().get("error") != "autopost_gpt_image_unsupported", r.text

    # 5. Подпись на картинке: задать, увидеть, сбросить.
    r = await api.put(
        f"/admin/autopost/posts/{pid}/image-subtitle",
        json={"subtitle": "Чёрный тебе к лицу", "version": v},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["image_subtitle"] == "Чёрный тебе к лицу"
    assert r.json()["image_subtitle_edited"] is True
    v = r.json()["version"]
    r = await api.put(
        f"/admin/autopost/posts/{pid}/image-subtitle",
        json={"reset": True, "version": v},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["image_subtitle_edited"] is False
    v = r.json()["version"]

    # 6. ZIP фото вещей в порядке состава.
    r = await api.get(f"/admin/autopost/posts/{pid}/photos.zip", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = zf.namelist()
    assert len(names) == len(post["look"]["members"]) and names[0].startswith("1-")

    # 7. Своя картинка снимает гейты; одобрение планирует; отправка несёт UTM знака.
    r = await _upload(api, h, pid, v, _custom_png())
    assert r.status_code == 200, r.text
    assert r.json()["image_custom"] is True and r.json()["packshot_ready"] is True
    v = r.json()["version"]
    r = await api.post(f"/admin/autopost/posts/{pid}/approve", json={"version": v}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved" and r.json()["scheduled_for"]
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, pid)
        assert row is not None
        row.scheduled_for = datetime.now(UTC) - timedelta(minutes=1)
    seen = _fake_tg(monkeypatch, _ok(901))
    out = await service.send_post(sm, redis_client, mem_storage, get_settings(), post_id=pid)
    assert out == "ok", out
    assert len(seen) == 1
    body = seen[0].content
    assert b"utm_campaign%3Dzodiac_look" in body or b"utm_campaign=zodiac_look" in body, body[:400]
    assert b"utm_content%3Dscorpio" in body or b"utm_content=scorpio" in body
    assert b"daily_look" not in body

    # 8. После публикации знак свободен: обзор показывает last_post published и без live_post.
    await redis_client.delete(service.ZODIAC_COVERAGE_KEY)
    r = await api.get("/admin/autopost/zodiac", headers=h)
    sc = next(x for x in r.json()["signs"] if x["key"] == "scorpio")
    assert sc["live_post"] is None and sc["last_post"]["status"] == "published"
    await redis_client.delete(service.ZODIAC_COVERAGE_KEY)
    # Приложению: знак, повод, архетип у образа рубрики.
    viewer = await _user(sm, "+79990009177")
    r = await api.get(f"/post-looks/{post['post_look_public_id']}", headers=_auth(viewer))
    assert r.status_code == 200, r.text
    assert r.json()["sign"]["key"] == "scorpio" and r.json()["occasion"] == "manual"
    assert r.json()["archetype"]
    assert ids[0] in {m["product"]["id"] for m in r.json()["members"] if m["product"]}


async def test_cron_zodiac_post_waits_for_pending_daily_look(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Образ дня в черновике, «знак дня» одобрен в 08:00 → слот 11:00 (look_hold 09:00 + пауза).
    В 11:00 образ дня всё ещё черновик: по §18.1 рубрика идёт ПОСЛЕ образа дня своего дня."""
    await _zodiac_templates(sm, mem_storage)
    await _scorpio_shop(sm, mem_storage)
    today = scheduling.msk_date(datetime.now(UTC))
    daily = await _draft(sm, mem_storage, kind="daily_look")
    async with sm() as s, s.begin():
        d = await s.get(AutopostPost, daily)
        assert d is not None
        d.for_date = today
    zod = await _gen(
        sm, mem_storage, redis_client, now=scheduling.msk_at(today, 7, 40), occasion="weekly"
    )
    assert zod is not None and zod.status == "draft", zod and zod.fail_reason
    s_ = get_settings()
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, zod.id)
        assert row is not None
        row.custom_image_key = row.image_key  # своя картинка: гейты пэкшотов не мешают
        slot = await service._schedule(s, s_, row, now=scheduling.msk_at(today, 8))
        assert slot == scheduling.msk_at(today, 11)
        row.status, row.scheduled_for = "approved", slot
    seen = _fake_tg(monkeypatch, _ok(5))
    out = await service.send_post(
        sm, redis_client, mem_storage, s_, post_id=zod.id, now=scheduling.msk_at(today, 11)
    )
    async with sm() as s:
        d = await s.get(AutopostPost, daily)
        assert d is not None and d.status == "draft"  # образ дня так и не ушёл
    assert scheduling.deal_yields_to_look(scheduling.msk_at(today, 11), look_pending=True)
    assert out != "ok" and seen == [], out  # ожидание: рубрика ждёт образ дня, как сделка


async def test_manual_zodiac_post_goes_out_despite_recent_publication(
    sm: SM,
    mem_storage: MemoryStorageProvider,
    redis_client: Redis,
    autopost_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Образ дня ушёл 30 минут назад; ручной пост рубрики одобрен → `_schedule` даёт `now`
    (как out_of_turn). Владелец 16.10: такой пост уходит сразу, без окна и паузы."""
    await _zodiac_templates(sm, mem_storage)
    await _scorpio_shop(sm, mem_storage)
    now = datetime.now(UTC)
    daily = await _draft(sm, mem_storage, kind="daily_look")
    async with sm() as s, s.begin():
        d = await s.get(AutopostPost, daily)
        assert d is not None
        d.status, d.published_at = "published", now - timedelta(minutes=30)
        d.for_date = scheduling.msk_date(now)
    zod = await _gen(sm, mem_storage, redis_client, now=now, occasion="manual")
    assert zod is not None and zod.status == "draft", zod and zod.fail_reason
    s_ = get_settings()
    async with sm() as s, s.begin():
        row = await s.get(AutopostPost, zod.id)
        assert row is not None
        row.custom_image_key = row.image_key
        slot = await service._schedule(s, s_, row, now=now)
        assert slot == now  # «уходит сразу»
        row.status, row.scheduled_for = "approved", slot
    seen = _fake_tg(monkeypatch, _ok(6))
    out = await service.send_post(sm, redis_client, mem_storage, s_, post_id=zod.id, now=now)
    assert out == "ok" and len(seen) == 1, out
