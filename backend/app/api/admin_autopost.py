"""CRM «Автопостинг» (D-175/D-176, спека tg-autopost §7, контракт §11).

Модераторы (`ModeratorUser`) ведут очередь постов, запускают пэкшоты и собирают образ вне
очереди (§12); шаблоны текста правит и собирает образ дня заново только супер-админ
(`SuperAdminUser`). Роутер тонкий: вся логика — в
`services/autopost/service.py`.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile

from app.api.deps import (
    AutopostGptImageEnqueueDep,
    AutopostPackshotEnqueueDep,
    AutopostSendEnqueueDep,
    ModeratorUser,
    RedisDep,
    SessionDep,
    SessionmakerDep,
    StorageDep,
    SuperAdminUser,
    WeatherDep,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import client_ip, enforce_autopost_out_of_turn
from app.models.enums import AutopostKind, AutopostStatus
from app.schemas.autopost import (
    CreativeTemplateOut,
    GenerateIn,
    KindLit,
    PlaceholderOut,
    PostEditIn,
    PostImageSubtitleIn,
    PostLayoutIn,
    PostListOut,
    PostMarkPublishedIn,
    PostOut,
    PostPackshotIn,
    PostRegenerateIn,
    PostRejectIn,
    PostVersionIn,
    TestSendOut,
    TextPreviewIn,
    TextPreviewOut,
    TextTemplateCreateIn,
    TextTemplateOut,
    TextTemplatePatchIn,
    ZodiacPageOut,
)
from app.services import admin_account_service
from app.services.autopost import gpt_image, packshots, placeholders, zodiac
from app.services.autopost import service as svc

router = APIRouter(prefix="/admin/autopost", tags=["admin"])


def _ip(request: Request) -> str | None:
    return client_ip(request, get_settings())


def _kind(kind: KindLit | None) -> AutopostKind | None:
    return AutopostKind(kind) if kind else None


def _statuses(raw: str | None) -> list[AutopostStatus] | None:
    """`?status=approved,publishing` — список через запятую; неизвестный статус → 422."""
    if not raw:
        return None
    out: list[AutopostStatus] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(AutopostStatus(part))
        except ValueError as e:
            raise AppError(
                "validation_error", f"status: неизвестный статус «{part[:20]}».", 422
            ) from e
    return out or None


# ── плейсхолдеры и шаблоны ────────────────────────────────────────────────────────────────────


@router.get("/placeholders", response_model=list[PlaceholderOut])
async def list_placeholders(_: ModeratorUser, kind: KindLit) -> list[PlaceholderOut]:
    return [
        PlaceholderOut(
            name=p.name,
            label=p.label,
            description=p.description,
            required=p.required,
            example=p.example,
        )
        for p in placeholders.registry(AutopostKind(kind))
    ]


@router.get("/text-templates", response_model=list[TextTemplateOut])
async def list_text_templates(
    _: ModeratorUser,
    session: SessionDep,
    kind: KindLit | None = None,
    archived: bool = False,
) -> list[TextTemplateOut]:
    rows = await svc.list_text_templates(session, kind=_kind(kind), archived=archived)
    names = await svc.user_names(session, {t.updated_by for t in rows})
    return [svc.text_template_out(t, names) for t in rows]


@router.post("/text-templates", response_model=TextTemplateOut, status_code=201)
async def create_text_template(
    body: TextTemplateCreateIn, mod: SuperAdminUser, session: SessionDep, request: Request
) -> TextTemplateOut:
    t = await svc.create_text_template(
        session,
        kind=AutopostKind(body.kind),
        name=body.name,
        body=body.body,
        is_active=body.is_active,
        actor_id=mod.id,
        actor_ip=_ip(request),
        occasion=body.occasion,
    )
    return svc.text_template_out(t, await svc.user_names(session, {t.updated_by}))


@router.patch("/text-templates/{template_id}", response_model=TextTemplateOut)
async def update_text_template(
    template_id: int,
    body: TextTemplatePatchIn,
    mod: SuperAdminUser,
    session: SessionDep,
    request: Request,
) -> TextTemplateOut:
    t = await svc.update_text_template(
        session,
        template_id=template_id,
        name=body.name,
        body=body.body,
        is_active=body.is_active,
        archived=body.archived,
        actor_id=mod.id,
        actor_ip=_ip(request),
        occasion=body.occasion,
        set_occasion="occasion" in body.model_fields_set,
    )
    return svc.text_template_out(t, await svc.user_names(session, {t.updated_by}))


@router.post("/text-templates/preview", response_model=TextPreviewOut)
async def preview_text_template(body: TextPreviewIn, _: ModeratorUser) -> TextPreviewOut:
    return svc.preview(AutopostKind(body.kind), body.body)


@router.get("/creative-templates", response_model=list[CreativeTemplateOut])
async def list_creative_templates(
    _: ModeratorUser, session: SessionDep, storage: StorageDep, kind: KindLit | None = None
) -> list[CreativeTemplateOut]:
    return await svc.list_creative_templates(session, storage, kind=_kind(kind))


# ── посты ─────────────────────────────────────────────────────────────────────────────────────


@router.get("/posts", response_model=PostListOut)
async def list_posts(
    _: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    status: str | None = None,
    kind: KindLit | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PostListOut:
    rows, total = await svc.list_posts(
        session, statuses=_statuses(status), kind=_kind(kind), page=page, limit=limit
    )
    items = await svc.posts_out(session, storage, get_settings(), rows)
    return PostListOut(items=items, total=total)


@router.get("/posts/{post_id}", response_model=PostOut)
async def get_post(
    post_id: int, _: ModeratorUser, session: SessionDep, storage: StorageDep
) -> PostOut:
    p = await svc.get_post(session, post_id)
    return await svc.post_out(session, storage, get_settings(), p)


@router.patch("/posts/{post_id}", response_model=PostOut)
async def edit_post(
    post_id: int,
    body: PostEditIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> PostOut:
    p = await svc.edit_text(
        session,
        post_id=post_id,
        text=body.text,
        version=body.version,
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, get_settings(), p)


@router.put("/posts/{post_id}/image-subtitle", response_model=PostOut)
async def edit_post_image_subtitle(
    post_id: int,
    body: PostImageSubtitleIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> PostOut:
    """Подпись под вещами для картинки GPT (владелец 12.10): уходит в следующую генерацию."""
    p = await svc.edit_image_subtitle(
        session,
        post_id=post_id,
        subtitle=body.subtitle,
        reset=body.reset,
        version=body.version,
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, get_settings(), p)


@router.post("/posts/{post_id}/regenerate", response_model=PostOut)
async def regenerate_post(
    post_id: int,
    body: PostRegenerateIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    weather: WeatherDep,
    request: Request,
) -> PostOut:
    p = await svc.regenerate(
        session,
        svc.Deps(redis=redis, storage=storage, weather=weather),
        post_id=post_id,
        text_template_id=body.text_template_id,
        creative_template_id=body.creative_template_id,
        version=body.version,
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, get_settings(), p)


@router.post("/posts/{post_id}/approve", response_model=PostOut)
async def approve_post(
    post_id: int,
    body: PostVersionIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue: AutopostSendEnqueueDep,
    request: Request,
) -> PostOut:
    s = get_settings()
    p = await svc.approve(
        session,
        s,
        post_id=post_id,
        version=body.version,
        actor_id=mod.id,
        actor_ip=_ip(request),
        enqueue=enqueue,
    )
    return await svc.post_out(session, storage, s, p)


@router.post("/posts/{post_id}/unapprove", response_model=PostOut)
async def unapprove_post(
    post_id: int,
    body: PostVersionIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> PostOut:
    p = await svc.unapprove(
        session, post_id=post_id, version=body.version, actor_id=mod.id, actor_ip=_ip(request)
    )
    return await svc.post_out(session, storage, get_settings(), p)


@router.post("/posts/{post_id}/reject", response_model=PostOut)
async def reject_post(
    post_id: int,
    body: PostRejectIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> PostOut:
    p = await svc.reject(
        session,
        storage,
        post_id=post_id,
        reason=body.reason,
        version=body.version,
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, get_settings(), p)


@router.post("/posts/{post_id}/packshot", response_model=PostOut)
async def packshot_post(
    post_id: int,
    body: PostPackshotIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue: AutopostPackshotEnqueueDep,
    redis: RedisDep,
    sm: SessionmakerDep,
    request: Request,
) -> PostOut:
    """§12.1: «Пэкшотить» (все вещи без пэкшота) или «Пэкшотить заново» одну вещь (платно).
    §12.4: платные вещи — из суточного бюджета CRM (429 `autopost_quota`); все пэкшоты есть, а
    креатив не из них — «Пэкшотить» бесплатно перерисовывает креатив."""
    s = get_settings()
    p = await packshots.start(
        session,
        s,
        post_id=post_id,
        version=body.version,
        product_id=body.product_id,
        actor_id=mod.id,
        actor_ip=_ip(request),
        enqueue=enqueue,
        redis=redis,
        sm=sm,
        storage=storage,
    )
    return await svc.post_out(session, storage, s, p)


@router.patch("/posts/{post_id}/layout", response_model=PostOut)
async def set_post_layout(
    post_id: int,
    body: PostLayoutIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> PostOut:
    """§14.3: «Сохранить и перерисовать» — дельты модератора поверх автораскладки; креатив и
    сцена перерисовываются синхронно. 422 `autopost_layout_invalid` — вещь не из образа или
    дельты вне границ; 409 `autopost_packshot_required` — пэкшоты ещё не готовы."""
    s = get_settings()
    p = await svc.set_layout(
        session,
        storage,
        post_id=post_id,
        version=body.version,
        items=[it.model_dump() for it in body.items],
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, s, p)


@router.post("/posts/{post_id}/layout/reset", response_model=PostOut)
async def reset_post_layout(
    post_id: int,
    body: PostVersionIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> PostOut:
    """§14.3: «Сбросить» — к автораскладке, с перерисовкой."""
    s = get_settings()
    p = await svc.set_layout(
        session,
        storage,
        post_id=post_id,
        version=body.version,
        items=None,
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, s, p)


@router.post("/posts/{post_id}/image", response_model=PostOut)
async def set_post_image(
    post_id: int,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
    file: Annotated[UploadFile, File()],
    version: Annotated[int, Form()],
) -> PostOut:
    """§15.1: «Своя картинка» — JPEG или PNG модератора вместо собранного креатива
    (draft|approved). 422 `autopost_image_invalid` с причиной; больше `max_photo_bytes` — 422
    `photo_too_large`, как у обложки анонса (`events._store_cover`)."""
    s = get_settings()
    # На байт больше потолка: перебор виден без чтения всего файла в память.
    raw = await file.read(s.max_photo_bytes + 1)
    if len(raw) > s.max_photo_bytes:
        raise AppError(
            "photo_too_large",
            f"Картинка больше {s.max_photo_bytes // (1024 * 1024)} МБ: сожми её.",
            422,
        )
    p = await svc.set_custom_image(
        session,
        storage,
        post_id=post_id,
        version=version,
        raw=raw,
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, s, p)


@router.post("/posts/{post_id}/image/clear", response_model=PostOut)
async def clear_post_image(
    post_id: int,
    body: PostVersionIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> PostOut:
    """§15.1: «Вернуть собранный» — снять свою картинку; собранный креатив под ней как был."""
    p = await svc.clear_custom_image(
        session,
        storage,
        post_id=post_id,
        version=body.version,
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, get_settings(), p)


@router.post("/posts/{post_id}/gpt-image", response_model=PostOut)
async def gpt_image_post(
    post_id: int,
    body: PostVersionIn,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue: AutopostGptImageEnqueueDep,
    redis: RedisDep,
    request: Request,
) -> PostOut:
    """§16: «Нарисовать GPT» — картинка образа дня через OpenAI, платно; повтор заменяет прежнюю
    (draft|approved). 409 `autopost_gpt_image_unavailable` — выключено или нет ключа (причина в
    message); 409 `autopost_gpt_image_busy` — уже рисует; 429 `autopost_quota` — потолок дня."""
    s = get_settings()
    p = await gpt_image.start(
        session,
        s,
        redis,
        post_id=post_id,
        version=body.version,
        actor_id=mod.id,
        actor_ip=_ip(request),
        enqueue=enqueue,
    )
    return await svc.post_out(session, storage, s, p)


@router.get("/posts/{post_id}/photos.zip")
async def post_photos_zip(
    post_id: int,
    _: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    weather: WeatherDep,
) -> Response:
    """§15.6: «Скачать фото» — ZIP с фото вещей образа (как они идут в рендер) и готовыми
    пэкшотами; у сделки — копия фото вещи. Любой статус поста; нечего класть — 404."""
    data = await svc.photos_zip(
        session, svc.Deps(redis=redis, storage=storage, weather=weather), post_id=post_id
    )
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="post-{post_id}.zip"'},
    )


@router.post("/posts/{post_id}/test-send", response_model=TestSendOut)
async def test_send_post(
    post_id: int, _: ModeratorUser, session: SessionDep, storage: StorageDep
) -> TestSendOut:
    return await svc.test_send(session, storage, get_settings(), post_id=post_id)


@router.post("/posts/{post_id}/retry", response_model=PostOut)
async def retry_post(
    post_id: int,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    enqueue: AutopostSendEnqueueDep,
    request: Request,
) -> PostOut:
    s = get_settings()
    p = await svc.retry(
        session, s, post_id=post_id, actor_id=mod.id, actor_ip=_ip(request), enqueue=enqueue
    )
    return await svc.post_out(session, storage, s, p)


@router.post("/posts/{post_id}/mark-published", response_model=PostOut)
async def mark_post_published(
    post_id: int,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
    body: PostMarkPublishedIn | None = None,
) -> PostOut:
    s = get_settings()
    p = await svc.mark_published(
        session,
        s,
        post_id=post_id,
        tg_message_url=body.tg_message_url if body else None,
        actor_id=mod.id,
        actor_ip=_ip(request),
    )
    return await svc.post_out(session, storage, s, p)


@router.post("/posts/{post_id}/remove", response_model=PostOut)
async def remove_post(
    post_id: int,
    mod: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    request: Request,
) -> PostOut:
    s = get_settings()
    p = await svc.remove(
        session, storage, s, post_id=post_id, actor_id=mod.id, actor_ip=_ip(request)
    )
    return await svc.post_out(session, storage, s, p)


@router.get("/zodiac", response_model=ZodiacPageOut)
async def zodiac_page(
    _: ModeratorUser,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    weather: WeatherDep,
) -> ZodiacPageOut:
    """D-184 (§18.8): страница «Звёзды» CRM: сезон, расписание, 12 знаков с покрытием каталога
    (кэш 5 минут в Valkey) и постами рубрики."""
    return await svc.zodiac_page(
        session, svc.Deps(redis=redis, storage=storage, weather=weather), get_settings()
    )


@router.post("/generate", response_model=PostOut)
async def generate(
    body: GenerateIn,
    mod: ModeratorUser,
    sm: SessionmakerDep,
    session: SessionDep,
    storage: StorageDep,
    redis: RedisDep,
    weather: WeatherDep,
    request: Request,
) -> PostOut:
    """«Собрать образ заново» (супер-админ): только если день свободен (отклонён, сгорел или не
    собрался). С `out_of_turn` — «Собрать образ вне очереди» (модератор, §12.2): всегда новый
    образ, сверх образа дня. `kind='zodiac_look'` + `sign` (D-184) — «Собрать образ» в карточке
    знака (модератор, повод `manual`): 409 `autopost_sign_busy`, если у знака живой пост."""
    s = get_settings()
    if body.kind == AutopostKind.ZODIAC_LOOK.value:
        if body.out_of_turn:
            raise AppError("validation_error", "У рубрики знака нет внеочередного режима.", 422)
        profile = zodiac.by_key(body.sign)
        if profile is None:
            raise AppError(
                "validation_error",
                "sign: неизвестный знак, нужен ключ из aries…pisces.",
                422,
                {"allowed": [p.key for p in zodiac.profiles()]},
            )
        # Потолка на ручную сборку нет (владелец 16.10: «лимитов на генерацию никаких не надо»;
        # security M-1 отклонён, риск владельца).
        zp = await svc.generate_zodiac_look(
            sm,
            svc.Deps(redis=redis, storage=storage, weather=weather),
            s,
            sign=profile.key,
            occasion=svc.OCCASION_MANUAL,
            actor_id=mod.id,
            actor_ip=_ip(request),
        )
        if zp is None:
            raise AppError(
                "autopost_sign_busy", f"У знака {profile.name} уже есть живой пост рубрики.", 409
            )
        return await svc.post_out(session, storage, s, await svc.get_post(session, zp.id))
    if not body.out_of_turn and not admin_account_service.is_superadmin(mod, s):
        raise AppError("forbidden", "Только для владельца.", 403)
    # `AUTOPOST_ENABLED` здесь не проверяется: флаг гасит только автоматику по расписанию, ручная
    # сборка из CRM работает всегда (владелец 07.10: сначала проверить руками, потом включать).
    if body.out_of_turn:
        # §12.4: глобальный суточный потолок на всю CRM (429 `autopost_quota`).
        await enforce_autopost_out_of_turn(redis, s)
    p = await svc.generate_daily_look(
        sm,
        svc.Deps(redis=redis, storage=storage, weather=weather),
        s,
        actor_id=mod.id,
        actor_ip=_ip(request),
        out_of_turn=body.out_of_turn,
    )
    if p is None:
        raise AppError("autopost_day_taken", "У сегодняшнего дня уже есть живой пост образа.", 409)
    fresh = await svc.get_post(session, p.id)
    return await svc.post_out(session, storage, s, fresh)
