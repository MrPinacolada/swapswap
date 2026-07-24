"""ARQ task: примерка ОБРАЗА цепочкой fashn-вызовов (D-66 §4.1, variant A).

Транспорт по BA-решению: цепочка = до ~120-180с → не держим HTTP, гоним через воркер + WS
(`look:tryon_step` перед каждым проходом, `look:tryon_done`/`look:tryon_partial`/`look:tryon_failed`
в финале). model_image шага N>1 = output шага N-1 — ТОЛЬКО в памяти, промежуточные кадры в S3 не
пишутся (§4.1 trans-border). Фото тела удаляется delete-after-fetch в finally — как в одиночном
try-on (ст.18 ч.5).

Списание: 1 лук — ТОЛЬКО за полностью успешную цепочку и ТОЛЬКО вне промо (charge=False у
промо-запуска). Частичный успех (упал шаг N>1) → результат последнего удачного прохода отдаётся
бесплатно. Полный провал первого шага → ничего не списано, только событие.
"""

from __future__ import annotations

import contextlib
import logging
import time
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.models.look import Look
from app.models.user import User
from app.services import analytics
from app.services.storage import StorageProvider, storage_key
from app.services.tryon import make_tryon_provider
from app.ws.manager import manager

_log = logging.getLogger("swap.look_tryon")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _result_meta(data: bytes) -> tuple[str, str]:
    if data[:8] == _PNG_MAGIC:
        return "png", "image/png"
    return "jpg", "image/jpeg"


def _mime_for_key(key: str) -> str:
    return "image/png" if key.lower().endswith(".png") else "image/jpeg"


async def process_look_tryon(
    sm: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    *,
    user_id: int,
    look_id: int,
    body_key: str,
    plan: list[dict[str, Any]],  # [{wardrobe_item_id, slot, fashn_category, garment_key}]
    charge: bool,
) -> None:
    settings = get_settings()
    provider = make_tryon_provider(settings)
    total = len(plan)
    started = time.monotonic()
    _log.info(
        "look_tryon start user=%s look=%s steps=%s charge=%s", user_id, look_id, total, charge
    )

    model_bytes: bytes | None = None
    model_mime = ""
    done_steps = 0
    failed_slot: str | None = None
    try:
        body = await storage.get(body_key)
        model_bytes, model_mime = body, _mime_for_key(body_key)
        for i, step in enumerate(plan):
            await manager.send_to_user(
                user_id,
                {
                    "type": "look:tryon_step",
                    "look_id": look_id,
                    "step": i + 1,
                    "total": total,
                    "slot": step["slot"],
                },
            )
            try:
                garment = await storage.get(str(step["garment_key"]))
            except Exception:  # noqa: BLE001 — вещь удалили между постановкой и прогоном
                failed_slot = str(step["slot"])
                break
            try:
                output = await provider.run(
                    garment=garment,
                    model=model_bytes,
                    category=str(step["fashn_category"]),
                    garment_mime=_mime_for_key(str(step["garment_key"])),
                    model_mime=model_mime,
                )
            except Exception:  # noqa: BLE001 — провайдер упал: цепочка стоп, частичный результат
                failed_slot = str(step["slot"])
                break
            model_bytes = output  # output шага N = model шага N+1 (в памяти, не в S3)
            model_mime = "image/jpeg"  # реальный формат пере-снифается на сохранении
            done_steps = i + 1
    finally:
        # delete-after-fetch: сырое фото тела не живёт дольше одной задачи (ст.18 ч.5 / D-37).
        with contextlib.suppress(Exception):
            await storage.delete(body_key)

    duration = round(time.monotonic() - started, 1)

    if done_steps == 0:
        _log.warning(
            "look_tryon failed user=%s look=%s at first step (%s)", user_id, look_id, failed_slot
        )
        async with sm() as session, session.begin():
            analytics.emit(
                session, "look_tryon_failed", props={"steps_done": 0, "duration_sec": duration}
            )
        await manager.send_to_user(
            user_id, {"type": "look:tryon_failed", "look_id": look_id, "slot": failed_slot}
        )
        return

    # ≥1 успешный проход → сохраняем последний удачный кадр (полный или частичный результат).
    if model_bytes is None:  # невозможно при done_steps>0; страховка вместо assert (S101)
        return
    ext, ct = _result_meta(model_bytes)
    result_key = storage_key(ext, "tryon")
    await storage.put(result_key, model_bytes, ct)
    full = done_steps == total

    remaining: int | None = None
    async with sm() as session, session.begin():
        # Персистентный указатель на результат (§4.1, owner 2026-07-24): LookRead пресайнит его
        # заново на каждом чтении — примерка переживает рестарт приложения и обрыв WS. Лук могли
        # удалить за время цепочки — UPDATE тогда просто не найдёт строку.
        await session.execute(
            update(Look)
            .where(Look.id == look_id)
            .values(tryon_result_key=result_key, tryon_failed_slot=failed_slot)
        )
        if full and charge:
            # Атомарный инкремент ПОСЛЕ успеха — фейл провайдера не тратит примерку (§4.1).
            await session.execute(
                update(User)
                .where(User.id == user_id)
                .values(wardrobe_tryon_used=User.wardrobe_tryon_used + 1)
            )
        user = await session.get(User, user_id)
        if user is not None:
            remaining = max(0, settings.wardrobe_tryon_free_looks - user.wardrobe_tryon_used)
        analytics.emit(
            session,
            "look_tryon_succeeded" if full else "look_tryon_partial",
            props={"steps_done": done_steps, "steps_total": total, "duration_sec": duration},
        )

    _log.info(
        "look_tryon %s user=%s look=%s %s/%s %.1fs",
        "ok" if full else "partial",
        user_id,
        look_id,
        done_steps,
        total,
        duration,
    )
    await manager.send_to_user(
        user_id,
        {
            "type": "look:tryon_done" if full else "look:tryon_partial",
            "look_id": look_id,
            "result_url": storage.url(result_key),
            "steps_done": done_steps,
            "total": total,
            "failed_slot": failed_slot,
            "remaining": remaining,
        },
    )


async def run_look_tryon(
    ctx: dict[str, Any],
    user_id: int,
    look_id: int,
    body_key: str,
    plan: list[dict[str, Any]],
    charge: bool,
) -> None:
    await process_look_tryon(
        SessionFactory,
        ctx["storage"],
        user_id=user_id,
        look_id=look_id,
        body_key=body_key,
        plan=plan,
        charge=charge,
    )
