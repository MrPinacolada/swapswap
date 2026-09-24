"""Item contract (source of truth for the mobile TS mirror)."""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import ItemCondition, ItemSize, ItemStatus, ItemType
from app.services.moderation import RejectionReason


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int
    type: ItemType
    category_id: int
    condition: ItemCondition | None  # B-05: effective (priced) condition
    price_points: int | None
    # D-150: цена по шкале D-02 — потолок, выше которого отдающий цену не поднимет. Итоговая
    # (с учётом снижения) — `price_points`. None, пока вещь на модерации.
    system_price_points: int | None = None
    photos: list[str]  # presigned URLs in API responses (keys in the DB)
    # D-64 perf: blurhash-плейсхолдеры, выровнены по индексу с photos (None-элементы допустимы).
    photo_blurhashes: list[str | None] | None = None
    title: str
    description: str | None
    # B-05: neuro defect tags + optional user note (shown to the receiver, descriptive only).
    defect_flags: list[str] | None = None
    condition_note: str | None = None
    size: ItemSize | None = None  # D-52: user-declared size (null = one-size/skipped)
    status: ItemStatus
    rejected_reason: str | None
    # B-53: machine-readable reject reason (RejectionReason value) — the card branches on it.
    rejected_reason_code: str | None = None
    # B-53: sanitized tap-chip labels for AMBIGUOUS_MULTIPLE («какую вещь отдаёшь?»), else [].
    clarify_options: list[str] = []
    # D-44: for CATEGORY_MISMATCH — the type-group the moderator detected (e.g. "OUTERWEAR"), so
    # the card can say «похоже, это X» + pre-scroll the picker. None otherwise.
    suggested_group: str | None = None
    # PR-3 (spec §4.6): ready-made atomic for one-tap accept («похоже, это шорты») — the picker
    # pre-scopes to its group AND pre-selects it. May come with suggested_group=None (atomic-kind).
    suggested_category_key: str | None = None
    # PR-2: mismatch flavour (zero_match / zero_match_text_backs_declared / atomic) — the card
    # branches its copy (re-pick category vs re-shoot photo).
    mismatch_kind: str | None = None
    # PR-4 (§4.7): objective shot problems for the PHOTO_UNCLEAR card's per-tag hints
    # («темновато — попробуй ближе к окну»). Whitelisted server-side; [] unless REJECTED.
    photo_issues: list[str] = []
    # B-53: attempts the owner still has (item_max_resubmits − resubmit_count).
    resubmits_left: int | None = None
    # B-55: Airbnb-style location. The true lat/lon is NEVER serialized — only the obfuscated
    # circle (approx_* filled iff has_precise_location). Stable per item (not per request).
    has_precise_location: bool = False
    approx_lat: float | None = None
    approx_lon: float | None = None
    approx_radius_m: int | None = None
    district: str | None
    created_at: datetime
    # §6 off-ramp (D-51): a live, unanswered charity/keep/remove offer on this item → the MyItems
    # card renders the prompt. Surfaced on the item itself so the card works even if the WS push was


class ItemGeoIn(BaseModel):
    """B-55: точка передачи, задаваемая ПОСЛЕ публикации (`PATCH /items/{id}/geo`).

    Обе координаты или обе `null`. `null` = снять точку и вернуться к грубым координатам владельца.
    Значения не валидируются здесь намеренно: правила (диапазоны, согласие на гео, «только свой
    город») живут в одном месте — `_validate_pin` в роутере, общем с публикацией.
    """

    lat: float | None = None
    lon: float | None = None


class FeedItemRead(BaseModel):
    """Feed card — NO raw lat/lon (privacy, D-03 / 152-ФЗ); only distance_bucket."""

    id: int
    title: str
    photos: list[str]  # all presigned URLs (B-14: card does tap-nav across them)
    # D-64 perf: мгновенный размытый плейсхолдер карточки, пока фото качается (индекс = фото).
    photo_blurhashes: list[str | None] | None = None
    price_points: int
    condition: ItemCondition | None
    size: ItemSize | None = None  # D-52: shown as a badge on the swipe card (usually the #1 factor)
    # B-05: defect tags + note help the receiver decide before a personal pickup (UX-4).
    defect_flags: list[str] = []
    condition_note: str | None = None
    distance_bucket: str  # "own" | "neighbor"
    category_name: str
    # D-44 type-group of the item — the card uses it to gate the try-on icon to fit-relevant
    # groups (TOPS/BOTTOMS/DRESSES/OUTERWEAR/SWIMWEAR), hidden for FOOTWEAR/BAGS/ACCESSORIES (D-46).
    group_key: str | None = None
    # PM-gate 2026-07-15: дескриптивный флаг «есть кадр, пригодный для примерки» (не оценка вещи,
    # на модерацию не влияет). false → мягкий дисклеймер в шите try-on; None (легаси) → молчим.
    tryon_photo_ok: bool | None = None
    # Play-P0 (UGC): владелица на карточке → тап в публичный профиль (там жалоба/блок). Все поля
    # None, если профиль скрыт opt-out'ом #41 (public_hidden) — карточка тогда без пилюли.
    # Состав = уже публичный D-40-набор (имя+аватар), ничего нового не раскрываем.
    owner_id: int | None = None
    owner_name: str | None = None
    owner_avatar_url: str | None = None
    # D-86: пилюля владелицы получает пометку «сервисный профиль» — первое место, где человек
    # видит, кто отдаёт вещь.
    owner_is_seed: bool = False
    # B-83 (D-66): вещь УЖЕ снята в гардероб смотрящего. Три состояния, а не два: `None` = «не
    # считали», и это НЕ «нет». Так и живёт ЛЕНТА (`GET /items/feed`) — она ядро продукта, там
    # счёт на миллисекунды, и лишний поход в `wardrobe_items` на каждое её открытие недопустим,
    # а строки «В гардероб» на свайп-карточке нет. Заполняет поле ровно та ручка, где строка
    # есть: `GET /users/{id}/items` (шторка вещи из чужого профиля), одним запросом на страницу.
    # Клиент читает `None` как «не знаем» и ведёт себя как до появления поля.
    # B-80 записал «поля НЕТ и не будет» — это решение отменено владельцем 2026-08-29 вместе с
    # появлением самой кнопки; неизменной осталась только его причина: лента не платит.
    in_wardrobe: bool | None = None


class MissedItemRead(FeedItemRead):
    """A recently left-swiped item shown in «Пропущенные» (D-31) + when it was skipped."""

    swiped_left_at: datetime


# ───────────── manual moderation queue (D-27, moderator-only) ─────────────


class ModerationQueueItem(BaseModel):
    """A NEEDS_REVIEW item shown to a moderator. `condition` is intentionally absent —
    it is the moderator's call (D-02 price driver)."""

    id: int
    title: str
    category_id: int
    photos: list[str]  # presigned URLs
    declared_condition: ItemCondition | None  # B-05: what the user claimed (moderator context)
    confidence_category: float | None
    confidence_condition: float | None
    moderation_meta: dict[str, Any] | None
    resubmit_count: int
    created_at: datetime


class NeuroAuditItem(BaseModel):
    """Один вердикт нейромодерации для разглядывания человеком (D-85, админка).

    Золотой набор (D-83 фаза 3) закрыл безопасность и воронку, но НЕ цену: у тестовых кадров не
    было эталонного состояния. Ось решено закрывать наблюдением на проде — для этого нужно
    видеть рядом три вещи: САМО ФОТО, назначенные БАЛЛЫ и то, ЧТО МОДЕЛЬ УВИДЕЛА.

    Поля разложены плоско, а не отдан сырой `moderation_meta`: ключи там появлялись по мере
    роста лестницы, и заставлять глаз выкапывать `visible_summary` из тридцати JSON-полей —
    ровно тот способ, которым такие панели перестают открывать. Сырая мета всё же приложена
    последним полем, для случаев «а что там ещё было»."""

    id: int
    title: str
    status: ItemStatus
    photos: list[str]  # presigned/public URLs
    created_at: datetime

    # ── цена и ОТКУДА она взялась ────────────────────────────────────────────────────────────
    category_name: str
    group_key: str
    base_price_points: int
    condition: ItemCondition | None  # то, что решила модель (или модератор вручную)
    declared_condition: ItemCondition | None  # то, что заявил человек при загрузке
    price_points: int | None
    # D-02: множитель состояния. Отдаётся отдельно, чтобы в интерфейсе читалось «6 × 1.15 = 7»,
    # а не просто «7»: неверная цена видна только вместе с арифметикой.
    condition_factor: float | None

    # ── что сказала модель ───────────────────────────────────────────────────────────────────
    branch: str | None  # "adult" | "kids" | None у вердиктов до D-83
    visible_summary: str | None  # describe-first: собственными словами модели, ДО подсказки
    detected_group: str | None
    declared_group_match: str | None
    reason_code: str | None
    mismatch_kind: str | None
    rejected_reason: str | None  # текст, который увидел человек
    confidence_category: float | None
    confidence_condition: float | None
    confidence_declared_match: float | None
    defect_flags: list[str]
    photo_issues: list[str]
    item_labels: list[str]
    visible_item_count: int | None

    # ── как дорого дался вердикт ─────────────────────────────────────────────────────────────
    vision_calls: int | None
    fallback: str | None  # почему ушло к человеку (model_flagged / provider_flagged / …)
    resubmit_count: int
    meta: dict[str, Any]  # сырьё целиком — на случай «а что там ещё»


class ManualApproveIn(BaseModel):
    condition: ItemCondition  # moderator sets it explicitly (drives the price, D-02)
    category_id: int  # confirm or correct the submitted category


class ManualRejectIn(BaseModel):
    reason: RejectionReason  # one of the 4 enumerated reasons (B-53 added AMBIGUOUS_MULTIPLE)


class ItemModerationActionResult(BaseModel):
    id: int
    status: ItemStatus
    price_points: int | None = None
    rejected_reason: str | None = None


# ───────────── снятие опубликованной вещи модератором (D-103) ─────────────


class TakedownReason(enum.StrEnum):
    """Категория снятия — обязательный СТРУКТУРНЫЙ спутник свободного текста (legal-гейт
    2026-08-18). Свободный текст один нельзя: он не даёт ни разбираемой статистики, ни
    заранее провалидированного основания, если решение придётся защищать.

    Каждый член ссылается на конкретный пункт Правил сообщества, а не на настроение модератора,
    поэтому список и закрытый: значение, которому нечего процитировать, здесь не нужно.

    PHOTO_THIRD_PARTY существует отдельной строкой сознательно: это тот случай, когда модератору
    НЕЛЬЗЯ описывать проблему словами (иначе он перепишет в поле причины персональные данные
    постороннего человека), и код должен уметь сказать это за него.
    """

    PROHIBITED_ITEM = "prohibited_item"  # Правила §2 — запрещённые категории
    NOT_APPAREL = "not_apparel"  # §3 — не одежда, обувь или аксессуар
    MISLEADING = "misleading"  # §4.1 — описание не соответствует вещи
    PHOTO_THIRD_PARTY = "photo_third_party"  # §4.2 — посторонний человек на фото
    POINTS_FRAUD = "points_fraud"  # §4.4 — накрутка баллов
    SPAM_OR_OFFPLATFORM = "spam_or_offplatform"  # §4.5 / §4.8 — реклама, продажа вне площадки
    OTHER = "other"  # прочее — только с внятным текстом


class TakedownIn(BaseModel):
    """Оба поля обязательны, и это не перестраховка.

    Без кода у решения нет провалидированного основания. Без текста хозяйка получает голую
    категорию и не понимает, ЧТО именно не так с её вещью, — а это единственный канал, где мы
    ей это объясняем.

    Нижняя граница текста в 10 символов отсекает «нет», «нельзя» и случайный enter. Верхняя в
    200 — не про утечку данных (её длиной не лечат), а про жанр: в двести символов не помещается
    обвинительное заключение, зато помещается объяснение.
    """

    reason: TakedownReason
    reason_text: str = Field(min_length=10, max_length=200)
    # Вход в CRM общий (D-50), поэтому в базе все модераторы — один пользователь. Ярлык не
    # аутентификация, а подпись под решением: без неё «кто это написал» неизвестно вообще.
    moderator_label: str | None = Field(default=None, max_length=40)

    @field_validator("reason_text", "moderator_label")
    @classmethod
    def _tidy(cls, v: str | None) -> str | None:
        """Схлопываем пробелы и переводы строк. Причина уезжает в `Item.rejected_reason` и
        рендерится в мобильном `<Text>` одним абзацем — многострочный ввод там всё равно
        склеится, но в базе останется разнобой, по которому потом не сматчить одинаковые тексты.
        """
        if v is None:
            return None
        return " ".join(v.split())


class LiveItemRow(BaseModel):
    """Вещь, которую пользователи видят прямо сейчас, — строка списка в CRM.

    `live_deals` / `favorites` не украшение: снятие вещи с живой сделкой оборвёт договорённость
    живых людей и вернёт холд, и модератор обязан видеть эту цену ДО нажатия, а не узнать о ней
    из жалобы."""

    id: int
    title: str
    status: ItemStatus
    photos: list[str]  # presigned URLs
    price_points: int | None
    category_name: str
    owner_id: int
    created_at: datetime
    activated_at: datetime | None
    live_deals: int
    disputed: bool
    giver_confirmed: bool  # хозяйка уже нажала «Я отдала» — CREDIT при снятии не будет (G-4)
    favorites: int


class TakedownResultOut(BaseModel):
    id: int
    status: ItemStatus
    rejected_reason: str | None
    cancelled_deals: int
    released_points: int


class ItemPriceIn(BaseModel):
    """D-150: новая цена своей вещи в баллах. Границы (1 … системная цена) проверяет ручка —
    потолок зависит от вещи, в схеме его не выразить."""

    price_points: int = Field(ge=1, le=100_000)
