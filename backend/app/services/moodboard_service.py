"""Анкета «Твой мудборд» (D-182): черновик по куке, ответы, фото, отправка, чтение для CRM.

Спека `docs/research/mood-2026-10-10/README.md`, контракт `contract.md` (с «Дополнением 10.10»).
Роутеры тонкие (`api/moodboard.py`, `api/admin_moodboard.py`), ретеншн — `workers/retention.py`.

Сроки, версия согласия и потолки — константы здесь, не env (владелец 10.10: разовый тест фичи,
тюнить окружением нечего). Лимиты запросов — в `core/ratelimit.py`.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from PIL import Image, UnidentifiedImageError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.errors import AppError
from app.models.enums import AdminAuditAction, MoodboardStatus
from app.models.moodboard import MoodboardApplication
from app.schemas.moodboard import (
    AdminMoodboardCard,
    AdminMoodboardExport,
    AdminMoodboardFunnelStep,
    AdminMoodboardItem,
    AdminMoodboardList,
    AdminMoodboardPhoto,
    MoodboardBridgeNames,
    MoodboardCreateIn,
    MoodboardDraftOut,
    MoodboardPatchIn,
    MoodboardPhotoOut,
)
from app.services import audit_service
from app.services import moodboard_vocab as vocab
from app.services.images import InvalidImage, probe_size, process_image
from app.services.storage import StorageProvider

_log = logging.getLogger("swap.moodboard")

# Фото и контакты живут 30 дней с отправки анкеты — решение владельца 10.10, обещано дословно в
# тексте галки согласия («удаляются через 30 дней после отправки анкеты»). Менять только вместе
# с текстом согласия на лендинге и его версией ниже.
RETENTION_DAYS = 30
# Черновик без сохранений удаляется через 3 дня (владелец 10.10); столько же живёт кука, и каждое
# сохранение продлевает оба срока разом.
DRAFT_TTL_DAYS = 3
# Версия текста галки согласия (§4 спеки). Текст живёт на лендинге рядом с формой заявки;
# поменялся текст — поменяй версию здесь в том же PR: она пишется в каждую новую заявку вместе
# со временем и IP согласия (юр-гейт 10.10).
CONSENT_VERSION = "2026-10-10"

COOKIE_NAME = "swap_mb"
COOKIE_PATH = "/moodboard"

# Потолок событий на заявку (спека §5). Честная анкета даёт ~150 экранов × enter/done плюс
# возвраты — 3000 с десятикратным запасом; дальше события молча не дописываются, а ответы
# сохраняются: отказ всего PATCH из-за аналитики терял бы ответы.
MAX_EVENTS = 3000
# Tester L1: событие со временем далеко от «сейчас» — сбитые часы устройства или подделка. Такое
# молча не дописывается (как и сверх `MAX_EVENTS`): иначе одна дата из 0001 или 9999 года
# превращала `minutes` и воронку в CRM в миллиарды. Назад — весь срок жизни черновика и сутки
# сверху (tester N2: очередь из `localStorage` досылается и на второй-третий день), вперёд —
# сутки на сбитые часы.
EVENT_MAX_PAST = timedelta(days=DRAFT_TTL_DAYS + 1)
EVENT_MAX_FUTURE = timedelta(days=1)
# Потолок размера `answers` в символах JSON. Схемы и так ограничивают каждый раздел (14
# направлений × 20 чипов × 60 + 300 текста ≈ 21 тыс., растения ≈ 15 тыс.), это страховка от
# ошибки в схеме, а не рабочее ограничение.
MAX_ANSWERS_CHARS = 100_000
# Длинная сторона фото: 1200, как у вещей, мало для чтения черт лица (ТЗ шаг 2).
PHOTO_MAX_DIM = 1600
# Security H-1 / tester M1: потолок ИСХОДНИКА по заголовку, до раскодирования. Ручка без
# авторизации, а 8 МБ PNG раскодируются в сотни мегабайт пикселей (общий потолок `images.py` —
# 50 млн пикселей, это ~200 МБ RGBA на запрос). Честный клиент шлёт ≤ 1600 по длинной стороне:
# лендинг ужимает кадр сам до отправки, так что 2048 — запас на его округления, а не рабочий
# размер. Потолок пикселей при квадрате 2048 почти совпадает с потолком стороны и страхует от
# правки одного числа без другого.
PHOTO_MAX_SOURCE_DIM = 2048
PHOTO_MAX_SOURCE_PIXELS = 4_200_000
# Presigned-ссылка на фото в CRM (спека §6): 10 минут на просмотр карточки, не час, как у вещей.
PHOTO_URL_TTL_SEC = 600
# Объект в `moodboard/` без ссылки из заявки старше суток — сирота (упал коммит после заливки или
# удаление старого кадра), её уносит ретеншн. Сутки — защита от гонки «залили, ещё не закоммитили».
PHOTO_ORPHAN_HOURS = 24
PHOTO_PREFIX = "moodboard/"


def not_found() -> AppError:
    """Один ответ на всё: нет куки, чужая, протухшая, уже отправленная анкета (§4а)."""
    return AppError("moodboard_not_found", "Анкета не найдена. Начнём сначала.", 404)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---- Публичная анкета ------------------------------------------------------------------------


async def create_application(
    session: AsyncSession, *, body: MoodboardCreateIn, ip: str, captcha_unavailable: bool
) -> tuple[MoodboardApplication, str]:
    """Новая заявка (всегда новая: дубли не склеиваем, владелец 10.10) и её токен для куки."""
    token = new_token()
    now = datetime.now(UTC)
    app = MoodboardApplication(
        resume_token_hash=token_hash(token),
        telegram=body.telegram,
        email=body.email,
        name=body.name,
        consent_at=now,
        consent_version=CONSENT_VERSION,
        consent_ip=ip[:45] or None,
        status=MoodboardStatus.DRAFT.value,
        step=1,
        answers={},
        events=[],
        photos=[],
        metaphor_order={},
        captcha_unavailable=captcha_unavailable,
        updated_at=now,
        ym_client_id=body.ym_client_id,
        utm_source=body.utm_source,
        utm_medium=body.utm_medium,
        utm_campaign=body.utm_campaign,
        utm_content=body.utm_content,
        utm_term=body.utm_term,
        click_id=body.click_id,
        click_id_kind=body.click_id_kind,
    )
    session.add(app)
    await session.flush()  # нужен id: он же seed порядка метафор
    app.metaphor_order = vocab.metaphor_order(app.id)
    return app, token


def fake_draft() -> MoodboardDraftOut:
    """Ответ тихого дропа (honeypot, тайминг): по форме неотличим от настоящего черновика."""
    return MoodboardDraftOut(
        step=1,
        height_cm=None,
        answers={},
        photos=[],
        metaphor_order=vocab.metaphor_order(secrets.randbelow(1_000_000) + 1),
    )


async def find_draft(
    session: AsyncSession, token: str | None, *, lock: bool = False
) -> MoodboardApplication | None:
    """Черновик по токену куки. Отправленная (хэш обнулён) и протухшая (кука тоже уже умерла,
    ретеншн просто не успел) — не находятся."""
    if not token or len(token) > 128:
        return None
    cutoff = datetime.now(UTC) - timedelta(days=DRAFT_TTL_DAYS)
    stmt = select(MoodboardApplication).where(
        MoodboardApplication.resume_token_hash == token_hash(token),
        MoodboardApplication.status == MoodboardStatus.DRAFT.value,
        MoodboardApplication.updated_at >= cutoff,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await session.scalars(stmt)).first()


async def relock(session: AsyncSession, app: MoodboardApplication, token: str) -> bool:
    """Перечитать заявку под `FOR UPDATE` после долгого шага без лока (заливка фото, капча) и
    проверить, что она всё ещё черновик той же куки."""
    await session.refresh(app, with_for_update=True)
    return app.status == MoodboardStatus.DRAFT.value and app.resume_token_hash == token_hash(token)


def draft_out(app: MoodboardApplication) -> MoodboardDraftOut:
    return MoodboardDraftOut(
        step=app.step,
        height_cm=app.height_cm,
        answers=app.answers,
        photos=[MoodboardPhotoOut(kind=p["kind"], w=p["w"], h=p["h"]) for p in app.photos],
        metaphor_order=app.metaphor_order,
    )


def apply_patch(app: MoodboardApplication, body: MoodboardPatchIn) -> None:
    """Мерж по разделам (присланный раздел заменяет сохранённый целиком), append событий с
    потолком, рост, `step` = максимум достигнутого. Новые объекты, не мутация на месте: так
    SQLAlchemy видит изменение JSONB."""
    if body.answers is not None:
        # Присланные разделы — по `model_fields_set` верхнего уровня; сам раздел дампится целиком
        # (со значениями по умолчанию), чтобы форма в БД не зависела от того, что прислал клиент.
        dumped = body.answers.model_dump(include=set(body.answers.model_fields_set))
        sections = {k: v for k, v in dumped.items() if v is not None}
        if sections:
            merged = {**app.answers, **sections}
            if len(json.dumps(merged, ensure_ascii=False)) > MAX_ANSWERS_CHARS:
                raise AppError("moodboard_too_large", "Ответы не помещаются. Сократи тексты.", 422)
            app.answers = merged
    if body.events:
        now = datetime.now(UTC)
        fresh = [e for e in body.events if now - EVENT_MAX_PAST <= e.at <= now + EVENT_MAX_FUTURE]
        if len(fresh) < len(body.events):
            _log.warning(
                "moodboard_events_skewed id=%s dropped=%s", app.id, len(body.events) - len(fresh)
            )
        room = MAX_EVENTS - len(app.events)
        if room < len(fresh):
            _log.warning("moodboard_events_capped id=%s", app.id)
        if room > 0 and fresh:
            new = [
                {"kind": e.kind, "screen": e.screen, "at": e.at.isoformat()} for e in fresh[:room]
            ]
            app.events = [*app.events, *new]
    if body.height_cm is not None:
        app.height_cm = body.height_cm
    if body.step is not None:
        app.step = max(app.step, body.step)
    app.updated_at = datetime.now(UTC)


def _check_source_size(raw: bytes) -> None:
    """Security H-1 / tester M1: размер исходника — из заголовка (`Image.open` читает только его,
    пиксели не трогает), до любого раскодирования. Поворот по EXIF меняет стороны местами, но не
    длинную сторону и не площадь, так что проверка по сырому заголовку честная."""
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            width, height = probe.size
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImage("Не получилось открыть фото. Нужен JPEG или PNG.") from exc
    if max(width, height) > PHOTO_MAX_SOURCE_DIM or width * height > PHOTO_MAX_SOURCE_PIXELS:
        raise InvalidImage("Фото слишком большое.")


def _prepare_photo(raw: bytes) -> tuple[bytes, int, int]:
    """Общий пайплайн фото (`images.process_image`: проверка формата декодом, EXIF/GPS-strip с
    поворотом по ориентации, ресайз) с длинной стороной 1600. PNG на выходе пересобирается в JPEG:
    ключ слота всегда `.jpg` (контракт), прозрачность кладётся на белое. Перед пайплайном —
    потолок исходника по заголовку (security H-1)."""
    _check_source_size(raw)
    data, content_type, _ext = process_image(raw, PHOTO_MAX_DIM)
    if content_type != "image/jpeg":
        with Image.open(io.BytesIO(data)) as img:
            rgba = img.convert("RGBA")
            flat = Image.new("RGB", rgba.size, (255, 255, 255))
            flat.paste(rgba, mask=rgba.split()[-1])
            out = io.BytesIO()
            flat.save(out, format="JPEG", quality=85, optimize=True)
            data = out.getvalue()
    width, height = probe_size(data)
    return data, width, height


def _ordered(photos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rank = {kind: i for i, kind in enumerate(vocab.PHOTO_KINDS)}
    return sorted(photos, key=lambda p: rank.get(p["kind"], len(rank)))


async def put_photo(
    session: AsyncSession,
    storage: StorageProvider,
    app: MoodboardApplication,
    *,
    token: str,
    kind: str,
    raw: bytes,
) -> list[str]:
    """Обработать и положить кадр в слот. Возвращает ключи, которые надо удалить ПОСЛЕ коммита
    (прошлый кадр слота). Заливка идёт до лока строки: S3 — секунды, держать лок на них незачем;
    упавший после заливки коммит оставит сироту, её подберёт ретеншн."""
    data, width, height = await asyncio.to_thread(_prepare_photo, raw)
    key = f"{PHOTO_PREFIX}{app.id}/{kind}-{hashlib.sha256(data).hexdigest()[:16]}.jpg"
    await storage.put(key, data, "image/jpeg")
    if not await relock(session, app, token):
        # Анкету успели отправить. Тот же кадр байт в байт уже может лежать в её слоте под этим
        # же ключом — такой не трогаем.
        if key not in {p.get("key") for p in app.photos}:
            await storage.delete(key)
        raise not_found()
    stale = [p["key"] for p in app.photos if p["kind"] == kind and p.get("key") not in (None, key)]
    kept = [p for p in app.photos if p["kind"] != kind]
    entry = {"kind": kind, "key": key, "bytes": len(data), "w": width, "h": height}
    app.photos = _ordered([*kept, entry])
    app.updated_at = datetime.now(UTC)
    return stale


def remove_photo(app: MoodboardApplication, kind: str) -> list[str]:
    """Убрать кадр из слота; ключ удаляется из хранилища после коммита."""
    stale = [p["key"] for p in app.photos if p["kind"] == kind and p.get("key")]
    if any(p["kind"] == kind for p in app.photos):
        app.photos = [p for p in app.photos if p["kind"] != kind]
    app.updated_at = datetime.now(UTC)
    return stale


async def delete_keys(storage: StorageProvider, keys: list[str]) -> None:
    """Best-effort: не удалилось — объект станет сиротой и уйдёт ретеншном."""
    for key in keys:
        try:
            await storage.delete(key)
        except Exception:  # noqa: BLE001 — см. докстринг
            _log.warning("moodboard: failed to delete photo %s", key)


def missing_for_submit(app: MoodboardApplication) -> list[str]:
    """Что не заполнено к отправке (контракт: `details.missing`). Животные необязательные."""
    missing: list[str] = []
    have = {p["kind"] for p in app.photos if p.get("key")}
    missing += [f"photos.{kind}" for kind in vocab.REQUIRED_PHOTO_KINDS if kind not in have]
    if app.height_cm is None:
        missing.append("height_cm")
    a = app.answers
    if {d.get("n") for d in a.get("directions") or []} != set(vocab.DIRECTIONS):
        missing.append("directions")
    draping = a.get("draping") or {}
    if any(draping.get(q) is None for q in vocab.DRAPING):
        missing.append("draping")
    questions = a.get("questions") or {}
    if any(key not in questions for key in vocab.QUESTION_KEYS):
        missing.append("questions")
    if {p.get("slug") for p in a.get("plants") or []} != set(vocab.PLANTS):
        missing.append("plants")
    env = a.get("env") or {}
    spaces = env.get("spaces") or []
    if not env.get("atmosphere") or not spaces or any(s.get("variety") is None for s in spaces):
        missing.append("env")
    return missing


def submit(app: MoodboardApplication, *, captcha_unavailable: bool) -> None:
    """`SUBMITTED`: хэш токена обнуляется — по куке анкету больше не открыть ничем."""
    now = datetime.now(UTC)
    app.status = MoodboardStatus.SUBMITTED.value
    app.submitted_at = now
    app.updated_at = now
    app.resume_token_hash = None
    app.captcha_unavailable_submit = captcha_unavailable


# ---- События: минуты и воронка ---------------------------------------------------------------


def _parsed_events(events: list[dict[str, Any]]) -> list[tuple[datetime, int, str, str]]:
    out: list[tuple[datetime, int, str, str]] = []
    for i, e in enumerate(events):
        try:
            at = datetime.fromisoformat(str(e["at"]))
        except (KeyError, ValueError):
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        out.append((at, i, str(e.get("kind")), str(e.get("screen"))))
    out.sort(key=lambda r: (r[0], r[1]))
    return out


def _minutes(parsed: list[tuple[datetime, int, str, str]]) -> int | None:
    if not parsed:
        return None
    return round((parsed[-1][0] - parsed[0][0]).total_seconds() / 60)


def minutes(events: list[dict[str, Any]]) -> int | None:
    """От первого до последнего события, целые минуты; без событий — None."""
    return _minutes(_parsed_events(events))


def funnel(events: list[dict[str, Any]]) -> list[AdminMoodboardFunnelStep]:
    """Дополнение 10.10: по экрану — сумма секунд от `enter` до следующего `done` того же экрана
    по всем заходам; `enter` без пары секунд не добавляет, но строку экрана с 0 даёт (повторный
    `enter` до `done` перекрывает прошлый: тот заход брошен). Строки — по первому `enter`."""
    return _funnel(_parsed_events(events))


def _active_minutes(
    steps: list[AdminMoodboardFunnelStep], parsed: list[tuple[datetime, int, str, str]]
) -> int | None:
    """Tester L5: чистое время на экранах — сумма воронки, целые минуты; без событий None."""
    if not parsed:
        return None
    return round(sum(s.seconds for s in steps) / 60)


def _funnel(parsed: list[tuple[datetime, int, str, str]]) -> list[AdminMoodboardFunnelStep]:
    order: list[str] = []
    total: dict[str, float] = {}
    opened: dict[str, datetime] = {}
    for at, _i, kind, screen in parsed:
        if kind == "enter":
            if screen not in total:
                order.append(screen)
                total[screen] = 0.0
            opened[screen] = at
        elif kind == "done" and screen in opened:
            total[screen] += max(0.0, (at - opened.pop(screen)).total_seconds())
    return [AdminMoodboardFunnelStep(screen=s, seconds=round(total[s])) for s in order]


# ---- CRM -------------------------------------------------------------------------------------


def _duplicate_of() -> Any:
    """Ранняя заявка с тем же ником или почтой («дубль №N»). Только более ранняя: у первой
    заявки метки нет. Обезличенные (контакты NULL) ни с кем не совпадают."""
    other = aliased(MoodboardApplication)
    return (
        select(func.min(other.id))
        .where(
            other.id < MoodboardApplication.id,
            or_(
                and_(
                    MoodboardApplication.telegram.is_not(None),
                    other.telegram == MoodboardApplication.telegram,
                ),
                and_(
                    MoodboardApplication.email.is_not(None),
                    other.email == MoodboardApplication.email,
                ),
            ),
        )
        .correlate(MoodboardApplication)
        .scalar_subquery()
    )


def _item_fields(
    app: MoodboardApplication, duplicate_of: int | None, *, full: bool
) -> dict[str, Any]:
    show = full and app.anonymized_at is None
    parsed = _parsed_events(app.events)  # один разбор событий на строку: минуты и воронка
    return {
        "id": app.id,
        "name": app.name if show else None,
        "telegram": app.telegram if show else None,
        "email": app.email if show else None,
        "status": app.status,
        "step": app.step,
        "minutes": _minutes(parsed),
        "active_minutes": _active_minutes(_funnel(parsed), parsed),
        "created_at": app.created_at,
        "submitted_at": app.submitted_at,
        "duplicate_of": duplicate_of,
        "captcha_unavailable": app.captcha_unavailable,
        "captcha_unavailable_submit": app.captcha_unavailable_submit,
        "anonymized": app.anonymized_at is not None,
    }


async def list_applications(
    session: AsyncSession, *, status: str | None, page: int, limit: int, full: bool
) -> AdminMoodboardList:
    where = [] if status is None else [MoodboardApplication.status == status]
    total = await session.scalar(
        select(func.count()).select_from(MoodboardApplication).where(*where)
    )
    rows = (
        await session.execute(
            select(MoodboardApplication, _duplicate_of().label("duplicate_of"))
            .where(*where)
            .order_by(MoodboardApplication.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
    ).all()
    return AdminMoodboardList(
        items=[AdminMoodboardItem(**_item_fields(app, dup, full=full)) for app, dup in rows],
        total=total or 0,
    )


async def _load(session: AsyncSession, app_id: int) -> tuple[MoodboardApplication, int | None]:
    row = (
        await session.execute(
            select(MoodboardApplication, _duplicate_of().label("duplicate_of")).where(
                MoodboardApplication.id == app_id
            )
        )
    ).first()
    if row is None:
        raise AppError("not_found", "Анкета не найдена.", 404)
    return row[0], row[1]


async def get_card(
    session: AsyncSession,
    storage: StorageProvider,
    app_id: int,
    *,
    full: bool,
    moderator_id: int,
    moderator_ip: str | None,
) -> AdminMoodboardCard:
    """Карточка. Фото с presigned-ссылкой — только супер-админу и до анонимизации; каждая такая
    выдача пишется в журнал CRM (`MOODBOARD_PHOTO_VIEW`, юр-гейт) в транзакцию вызывающего."""
    app, dup = await _load(session, app_id)
    show = full and app.anonymized_at is None
    photos: list[AdminMoodboardPhoto] = []
    for p in app.photos:
        key = p.get("key")
        url = storage.url(key, ttl_sec=PHOTO_URL_TTL_SEC) if show and key else None
        photos.append(AdminMoodboardPhoto(kind=p["kind"], w=p["w"], h=p["h"], url=url))
    viewed = [p.kind for p in photos if p.url]
    if viewed:
        audit_service.record(
            session,
            AdminAuditAction.MOODBOARD_PHOTO_VIEW,
            moderator_id=moderator_id,
            moderator_ip=moderator_ip,
            target_type="moodboard",
            target_id=app.id,
            reason=",".join(viewed),
        )
    return AdminMoodboardCard(
        **_item_fields(app, dup, full=full),
        height_cm=app.height_cm,
        answers=app.answers,
        metaphor_order=app.metaphor_order,
        photos=photos,
        funnel=funnel(app.events),
        consent_at=app.consent_at,
        consent_version=app.consent_version,
    )


def bridge_names(app: MoodboardApplication) -> MoodboardBridgeNames:
    """Русские имена для `bridge.py` без перевода руками: животные и растения в порядке показа
    этой заявки, среда — ключи голосов выбранных разновидностей, атмосфера — имя из
    `ENV_ATMOSPHERES` (tester L2: без него мост получал слаг и не находил атмосферу в правилах)."""
    order = app.metaphor_order or {}
    animals = [s for s in order.get("animals") or vocab.ANIMALS if s in vocab.ANIMALS]
    plants = [s for s in order.get("plants") or vocab.PLANTS if s in vocab.PLANTS]
    env_answers = app.answers.get("env") or {}
    env: list[str] = []
    for space in env_answers.get("spaces") or []:
        key = vocab.env_bridge_key(str(space.get("space")), space.get("variety"))
        if key is not None:
            env.append(key)
    return MoodboardBridgeNames(
        animals={s: vocab.ANIMALS[s] for s in animals},
        plants={s: vocab.PLANTS[s] for s in plants},
        env=env,
        atmosphere=vocab.ATMOSPHERES.get(str(env_answers.get("atmosphere"))),
    )


async def export(session: AsyncSession, app_id: int) -> AdminMoodboardExport:
    """JSON для `bridge.py` локально. Без контактов, имени и фото — модератору можно."""
    app, _dup = await _load(session, app_id)
    return AdminMoodboardExport(
        id=app.id,
        height_cm=app.height_cm,
        answers=app.answers,
        metaphor_order=app.metaphor_order,
        bridge_names=bridge_names(app),
        minutes=minutes(app.events),
    )
