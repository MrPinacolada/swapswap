"""Публичная анкета «Твой мудборд» (D-182, спека docs/research/mood-2026-10-10, контракт
`contract.md`). Без авторизации: черновик определяется HttpOnly-кукой `swap_mb` (§4а), `{id}` в
адресах нет. Роутер тонкий: логика в `moodboard_service`, лимиты в `core/ratelimit`.

Защиты:
  - все ручки, кроме `/moodboard/status`, — за `MOODBOARD_ENABLED` (выкл → 404 `not_found`);
  - на всех обязательный заголовок `X-Moodboard: 1` (нет → 403 `forbidden`): простая форма с
    чужого сайта его не пошлёт, а с ним браузер сначала спросит CORS. Вместе с `SameSite=Strict`
    это защита от подделки запроса с чужого сайта;
  - создание — как у вывоза (`api/pickup.py`): honeypot и тайминг → тихий 201 с пустышкой, квоты
    по IP до капчи, SmartCaptcha с путём `captcha_unavailable`;
  - отправка — снова капча (капча дважды, владелец 10.10), анти-DoS на заявку у сохранений, фото
    и отправки;
  - фото: тело запроса режется на входе (`PhotoBodyLimitMiddleware`, security M-2), размер
    исходника проверяется по заголовку до раскодирования, одна загрузка на заявку за раз
    (security H-1).

ПД (ник, почта, имя, IP) в логи не пишутся — только id заявки и флаги (D-60).
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Cookie, Depends, File, Form, Header, Response, UploadFile
from redis.asyncio import Redis
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.deps import RedisDep, SessionDep, StorageDep
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import (
    RateLimited,
    client_ip,
    enforce_moodboard_application_quota,
    enforce_moodboard_no_captcha_quota,
    enforce_moodboard_quota,
    moodboard_upload_slot,
    spend_moodboard_global_quota,
)
from app.schemas.moodboard import (
    MoodboardCreateIn,
    MoodboardDraftOut,
    MoodboardPatchIn,
    MoodboardStatusOut,
    MoodboardSubmitIn,
    MoodboardSubmitOut,
    PhotoKind,
)
from app.services import moodboard_service as svc
from app.services.captcha_service import CaptchaFailed, CaptchaService
from app.services.images import read_upload_capped

router = APIRouter(prefix="/moodboard", tags=["moodboard"])
_log = logging.getLogger("swap.moodboard")
_settings = get_settings()
_captcha = CaptchaService(_settings)

# Как у вывоза: три поля и галку за три секунды не заполнить.
_MIN_FORM_MS = 3_000

CookieToken = Annotated[str | None, Cookie(alias=svc.COOKIE_NAME)]

PHOTO_PATH = "/moodboard/application/photos"
# Security M-2: потолок ТЕЛА запроса загрузки фото. Кадр — до 8 МБ (`max_photo_bytes`), сверху
# запас на multipart-обвязку и поле `kind`.
PHOTO_BODY_MAX_BYTES = 10 * 1024 * 1024
_FILE_TOO_LARGE_MESSAGE = "Фото больше 8 МБ. Выбери другое."


class _BodyTooLarge(Exception):
    """Прочитано больше `PHOTO_BODY_MAX_BYTES` — поток обрывается."""


class PhotoBodyLimitMiddleware:
    """Security M-2: FastAPI разбирает multipart ЦЕЛИКОМ (файл — во временный файл на диске) до
    любых зависимостей ручки — до флага, заголовка и куки. Без потолка на входе неавторизованный
    клиент гнал бы в `POST /moodboard/application/photos` тело любого размера. Зависимостью это не
    закрыть: она выполняется уже после разбора тела, поэтому здесь чистое ASGI-middleware.

    Только этот путь, остальные запросы идут насквозь без единой проверки:
      - `Content-Length` больше потолка — сразу 413 `file_too_large`, тело не читается;
      - без `Content-Length` (chunked) или с ним — байты считаются по мере чтения; на превышении
        чтение обрывается, ответ внутреннего приложения (FastAPI превратит обрыв в 400) глотается
        и вместо него уходит тот же 413.

    Стоит ВНУТРИ CORS (`main.py`): лендинг с другого origin должен прочитать 413, а не получить
    немой сетевой отказ."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].rstrip("/") != PHOTO_PATH:
            await self.app(scope, receive, send)
            return
        limit = PHOTO_BODY_MAX_BYTES  # читается на каждом запросе: тесты подменяют атрибут модуля
        declared = Headers(scope=scope).get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await self._reject(scope, receive, send)
            return

        received = 0
        too_large = False
        started = False

        async def limited_receive() -> Message:
            nonlocal received, too_large
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    too_large = True
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if too_large and not started:
                return  # ответ на оборванное тело заменяется нашим 413 ниже
            started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            # Обрыв мог всплыть и как есть, и обёрнутым внутренним слоем — при `too_large` до
            # начала ответа любое исключение здесь его следствие. Чужие ошибки идут дальше.
            if not too_large or started:
                raise
        if too_large and not started:
            await self._reject(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        _log.info("moodboard_photo_body_too_large")
        content: dict[str, Any] = {
            "error": "file_too_large",
            "message": _FILE_TOO_LARGE_MESSAGE,
            "status_code": 413,
        }
        # `Connection: close`: остаток тела мы не дочитали, держать соединение незачем.
        response = JSONResponse(content, status_code=413, headers={"Connection": "close"})
        await response(scope, receive, send)


def _require_enabled() -> None:
    if not get_settings().moodboard_enabled:
        raise AppError("not_found", "Не найдено.", 404)


def _require_header(x_moodboard: Annotated[str | None, Header()] = None) -> None:
    if x_moodboard != "1":
        raise AppError("forbidden", "Нужен заголовок X-Moodboard: 1.", 403)


_GUARDS = [Depends(_require_enabled), Depends(_require_header)]


def _set_cookie(response: Response, token: str) -> None:
    """Кука черновика (§4а): HttpOnly, SameSite=Strict, Path=/moodboard, без Domain (только хост
    API), Max-Age = срок черновика; каждое сохранение ставит её заново и тем продлевает."""
    response.set_cookie(
        svc.COOKIE_NAME,
        token,
        max_age=svc.DRAFT_TTL_DAYS * 86_400,
        path=svc.COOKIE_PATH,
        secure=get_settings().moodboard_cookie_secure,
        httponly=True,
        samesite="strict",
    )


def _clear_cookie(response: Response) -> None:
    response.set_cookie(
        svc.COOKIE_NAME,
        "",
        max_age=0,
        path=svc.COOKIE_PATH,
        secure=get_settings().moodboard_cookie_secure,
        httponly=True,
        samesite="strict",
    )


async def _captcha_unavailable(
    redis: Redis, *, token: str | None, unavailable: bool, ip: str, stage: str
) -> bool:
    """Капча как у вывоза. True — проверка была включена, а виджет у человека не загрузился:
    заявка проходит по узкой квоте, CRM показывает метку."""
    if token:
        if not await _captcha.verify(token, ip):
            _log.warning("moodboard_captcha_failed stage=%s", stage)
            raise CaptchaFailed()
        return False
    if not _captcha.active:
        return False
    if not unavailable:
        _log.warning("moodboard_captcha_failed stage=%s", stage)
        raise CaptchaFailed()
    try:
        await enforce_moodboard_no_captcha_quota(redis, ip=ip, stage=stage)
    except RateLimited:
        _log.warning("moodboard_rate_limited stage=%s_nocaptcha", stage)
        raise
    return True


@router.get("/status", response_model=MoodboardStatusOut, dependencies=[Depends(_require_header)])
async def moodboard_status() -> MoodboardStatusOut:
    """Открыт ли набор: страница решает, показывать ли «Набор закрыт»."""
    return MoodboardStatusOut(enabled=get_settings().moodboard_enabled)


@router.post(
    "/application", status_code=201, response_model=MoodboardDraftOut, dependencies=_GUARDS
)
async def create_application(
    body: MoodboardCreateIn,
    request: Request,
    response: Response,
    session: SessionDep,
    redis: RedisDep,
) -> MoodboardDraftOut:
    """Новая заявка, всегда новая (старая кука перезаписывается, её черновик доживает сам)."""
    ip = client_ip(request, _settings)
    if body.hp_website or (body.form_open_ms is not None and body.form_open_ms < _MIN_FORM_MS):
        # Тихий дроп, как у вывоза: такой же 201 и такая же кука, только за ней ничего нет.
        _log.warning("moodboard_drop_%s", "honeypot" if body.hp_website else "timing")
        _set_cookie(response, svc.new_token())
        return svc.fake_draft()
    try:
        await enforce_moodboard_quota(redis, ip=ip)
    except RateLimited:
        _log.warning("moodboard_rate_limited stage=create")  # IP в лог не пишем (D-60)
        raise
    captcha_unavailable = await _captcha_unavailable(
        redis,
        token=body.captcha_token,
        unavailable=body.captcha_unavailable,
        ip=ip,
        stage="create",
    )
    # Security M-1 / tester M2: общий дневной потолок — только за прошедших капчу (или путь
    # «капча недоступна» с его отдельным потолком). Проверка «потолок выбран» — выше, до капчи.
    await spend_moodboard_global_quota(redis)
    app, token = await svc.create_application(
        session, body=body, ip=ip, captcha_unavailable=captcha_unavailable
    )
    await session.commit()
    _log.info("moodboard_created id=%s captcha_unavailable=%s", app.id, captcha_unavailable)
    _set_cookie(response, token)
    return svc.draft_out(app)


@router.get("/application", response_model=MoodboardDraftOut, dependencies=_GUARDS)
async def get_application(session: SessionDep, swap_mb: CookieToken = None) -> MoodboardDraftOut:
    app = await svc.find_draft(session, swap_mb)
    if app is None:
        raise svc.not_found()
    return svc.draft_out(app)


@router.patch("/application", response_model=MoodboardDraftOut, dependencies=_GUARDS)
async def patch_application(
    body: MoodboardPatchIn,
    response: Response,
    session: SessionDep,
    redis: RedisDep,
    swap_mb: CookieToken = None,
) -> MoodboardDraftOut:
    """Мерж ответов по разделам, append событий, рост, шаг. Продлевает черновик и куку."""
    app = await svc.find_draft(session, swap_mb, lock=True)
    if app is None or swap_mb is None:
        raise svc.not_found()
    await enforce_moodboard_application_quota(redis, application_id=app.id, action="patch")
    svc.apply_patch(app, body)
    await session.commit()
    _set_cookie(response, swap_mb)
    return svc.draft_out(app)


@router.post("/application/photos", response_model=MoodboardDraftOut, dependencies=_GUARDS)
async def upload_photo(
    kind: Annotated[PhotoKind, Form()],
    file: Annotated[UploadFile, File()],
    response: Response,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    swap_mb: CookieToken = None,
) -> MoodboardDraftOut:
    """Кадр в слот: JPEG/PNG, ≤ 8 МБ и ≤ 2048 по длинной стороне исходника, EXIF-strip с
    поворотом, 1600 по длинной стороне. Повторная загрузка в слот заменяет кадр, старый файл
    удаляется. Одна загрузка на заявку за раз: вторая параллельная — 429 (security H-1)."""
    app = await svc.find_draft(session, swap_mb)
    if app is None or swap_mb is None:
        raise svc.not_found()
    # Лок ДО квоты: отбитая параллельная загрузка не тратит часовой бюджет фото заявки.
    async with moodboard_upload_slot(redis, application_id=app.id):
        await enforce_moodboard_application_quota(redis, application_id=app.id, action="photo")
        raw = await read_upload_capped(file, _settings.max_photo_bytes)
        if len(raw) > _settings.max_photo_bytes:
            raise AppError("file_too_large", _FILE_TOO_LARGE_MESSAGE, 413)
        stale = await svc.put_photo(session, storage, app, token=swap_mb, kind=kind, raw=raw)
        await session.commit()
    await svc.delete_keys(storage, stale)
    _set_cookie(response, swap_mb)
    return svc.draft_out(app)


@router.delete("/application/photos/{kind}", response_model=MoodboardDraftOut, dependencies=_GUARDS)
async def delete_photo(
    kind: PhotoKind,
    response: Response,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    swap_mb: CookieToken = None,
) -> MoodboardDraftOut:
    app = await svc.find_draft(session, swap_mb, lock=True)
    if app is None or swap_mb is None:
        raise svc.not_found()
    await enforce_moodboard_application_quota(redis, application_id=app.id, action="patch")
    stale = svc.remove_photo(app, kind)
    await session.commit()
    await svc.delete_keys(storage, stale)
    _set_cookie(response, swap_mb)
    return svc.draft_out(app)


@router.post("/application/submit", response_model=MoodboardSubmitOut, dependencies=_GUARDS)
async def submit_application(
    body: MoodboardSubmitIn,
    request: Request,
    response: Response,
    session: SessionDep,
    redis: RedisDep,
    swap_mb: CookieToken = None,
) -> MoodboardSubmitOut:
    """Проверка полноты → капча → `SUBMITTED`, кука гаснет. Полнота проверяется ДО капчи: токен
    виджета не сжигается на анкете, которую всё равно вернут на шаг 3."""
    app = await svc.find_draft(session, swap_mb)
    if app is None or swap_mb is None:
        raise svc.not_found()
    await enforce_moodboard_application_quota(redis, application_id=app.id, action="submit")
    if missing := svc.missing_for_submit(app):
        raise AppError(
            "moodboard_incomplete",
            "Анкета заполнена не до конца.",
            422,
            details={"missing": missing},
        )
    captcha_unavailable = await _captcha_unavailable(
        redis,
        token=body.captcha_token,
        unavailable=body.captcha_unavailable,
        ip=client_ip(request, _settings),
        stage="submit",
    )
    # Капча — сетевой вызов до 5 секунд, лок строки на него не держим; перечитываем под локом.
    if not await svc.relock(session, app, swap_mb):
        raise svc.not_found()
    if missing := svc.missing_for_submit(app):
        raise AppError(
            "moodboard_incomplete",
            "Анкета заполнена не до конца.",
            422,
            details={"missing": missing},
        )
    svc.submit(app, captcha_unavailable=captcha_unavailable)
    await session.commit()
    _log.info(
        "moodboard_submitted id=%s captcha_unavailable_submit=%s", app.id, captcha_unavailable
    )
    _clear_cookie(response)
    return MoodboardSubmitOut()
