"""Apply a moderation result to an Item, and the manual-review queue (D-27).

Auto path (`process_item_moderation`) — B-53 «лестница эскалации», minimizing the human:
PENDING → ACTIVE / NEEDS_REVIEW / REJECTED. Tier 0 = main photo-only vision reading; Tier 1 =
transient retries (typed provider errors); Tier 2 = ONE focused re-reading (same model) when the
neuro is unsure (low confidence, unpriceable, disputed item count); Tier 3 = human, ONLY when the
ladder is exhausted (owner: «лучше больше тратить на модератора, чем отдавать человеку»).
Multi-item (B-53): confident ≥2 distinct items + text doesn't name one → REJECTED
(AMBIGUOUS_MULTIPLE) with tap-chip labels — recoverable in one tap, no human involved.
Safety axes are MONOTONIC: prohibited / provider-flagged needs_review are never laundered by a
later tier. Idempotent — acts only on a PENDING item; LLM calls run OUTSIDE any DB transaction.

Manual path (`list_review_queue` / `manual_approve` / `manual_reject`): moderator-only
(D-24), idempotent by status under SELECT FOR UPDATE; manual-approve prices via the SAME
`compute_price_points` as the auto path (no drift).
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import (
    CONDITION_RANK,
    LIVE_DEAL_STATUSES,
    LIVE_ITEM_STATUSES,
    DealStatus,
    ItemCondition,
    ItemStatus,
)
from app.models.favorite import Favorite
from app.models.item import Item
from app.models.user import User
from app.services import analytics, consent_gate, feed_ranking, push_service
from app.services.category_service import (
    ATOMIC_LABEL_LEXICON,
    ATOMIC_TO_GROUP,
    DISTINCT_ATOMIC_PAIRS,
)
from app.services.item_features import SOURCE_MODERATION, write_item_features
from app.services.moderation import (
    PHOTO_ISSUES,
    REASON_TEXT,
    ModerationProvider,
    ModerationResult,
    PermanentModerationError,
    RejectionReason,
    TransientModerationError,
    UnreadablePhotosError,
    call_with_retries,
    detect_group_in_text,
    match_item_in_text,
    moderate_item_text,
)
from app.services.pricing import apply_prices, compute_price_points
from app.ws.manager import manager

_log = logging.getLogger("swap.moderation")

# ── B-53 ladder budget (cost/latency gate) ───────────────────────────────────────────────────
# Hard per-pass caps: the ladder must terminate WELL inside the ARQ job_timeout, and the spend
# per pass must be bounded (worst case ≈ main 1+2 retries + focus 1+1 retry = 5 calls ≤ cap 6).
_MAIN_RETRIES = 2
_FOCUS_RETRIES = 1
MAX_VISION_CALLS_PER_PASS = 6
# PR-2: tail-side Haiku calls (group corroboration / label match) — cheap but still capped, and
# every external tail call checks the deadline first (cap/deadline hit → skip, not hang/human).
_MAX_TEXT_CALLS_PER_PASS = 2
_LADDER_DEADLINE_SEC = 150.0  # wall-clock guard; hitting it → human, never a stuck job


class _BudgetExceeded(Exception):
    """Per-pass vision-call cap hit — fail-to-human (never fail-open)."""


# B-05: a user-declared condition more than one rank above the neuro assessment is a material
# overstatement → price at the neuro level (tolerant policy, owner-locked). ≤1 rank → honor the
# declaration (photo lighting reads a level worse; we don't punish plausible estimation error).
_MATERIAL_GAP = 2


def _resolve_effective_condition(
    declared: ItemCondition | None, neuro: ItemCondition
) -> tuple[ItemCondition, str | None]:
    """(effective_condition, conflict). `effective` prices the item (D-02). conflict is None /
    "minor" (1-rank over, declared kept) / "downgraded" (≥2-rank over → neuro priced)."""
    if declared is None:  # legacy / no declaration → neuro is authoritative
        return neuro, None
    gap = CONDITION_RANK[declared] - CONDITION_RANK[neuro]
    if gap >= _MATERIAL_GAP:
        return neuro, "downgraded"
    return declared, ("minor" if gap == 1 else None)


def _conservative_condition(
    declared: ItemCondition | None, neuro: ItemCondition
) -> tuple[ItemCondition, str | None]:
    """D-44: when the neuro condition is UNCERTAIN (below threshold), price at the WORSE of
    {declared, neuro} so the doubt can never inflate the price (anti-farm) — instead of routing to a
    human. declared None → the neuro guess is all we have. A worn-selfie where wear can't be read is
    the motivating case: honest owners aren't sent to a queue; a blurry «declare NEW» can't win the
    NEW price because the lower guess caps it."""
    if declared is None:
        return neuro, "neuro_uncertain"
    if CONDITION_RANK[neuro] < CONDITION_RANK[declared]:
        return neuro, "downgraded_uncertain"  # model leans worse → use it (conservative)
    return declared, None  # declared is the same or already worse → honor it


def _needs_review(result: ModerationResult, threshold: float) -> bool:
    """Route to a human when the provider asked, or either axis is below the confidence
    threshold. A None confidence = no signal on that axis (stub-like) → not a trigger."""
    if result.needs_manual_review:
        return True
    cat = result.confidence_category
    cond = result.confidence_condition
    return (cat is not None and cat < threshold) or (cond is not None and cond < threshold)


# ── B-53: multi-item resolution (pure, D-29 «не голый LLM-вывод») ────────────────────────────


def _resolve_multiple_items(
    result: ModerationResult, *, threshold: float, has_selected: bool
) -> str:
    """'single' — no multi-item problem; 'ambiguous' — CONFIDENT ≥2 distinct items, the text must
    name one; 'uncertain' — the count itself can't be trusted (needs a second reading, then a
    human — NEVER a silent pass: that's how junk would auto-price)."""
    if has_selected:
        return "single"  # the owner already told us which item (clarify pass)
    if result.same_type_lot or result.multi_piece_set:
        return "single"  # one lot by convention: kids-clothes bundle, swimsuit set, shoe pair
    count = result.visible_item_count
    if count is None or count <= 1:
        return "single"  # stub / legacy shape / genuinely one item
    if result.items_matching_declared == 1:
        # Exactly one visible item fits the declared category — the category names the item
        # (dress + shoes in frame, declared DRESSES → it's the dress). No reject needed.
        return "single"
    conf = result.confidence_item_count
    if conf is not None and conf >= threshold:
        return "ambiguous"
    return "uncertain"


def _category_mismatch(
    result: ModerationResult, declared_group: str, threshold: float
) -> str | None:
    """D-44: the CONFIDENTLY-detected type-group differs from the declared one → return the
    suggested group (a recoverable CATEGORY_MISMATCH reject: «похоже, это X, смени категорию»).
    None = consistent, or too unsure to suggest (falls through to the normal low-confidence → human
    path — we never send a suggestion we're not confident in). Judged at GROUP granularity, so an
    atomic re-label within the same group (Брюки↔Джинсы) is never a mismatch."""
    if not declared_group or not result.approved:
        return None
    # PR-2 (spec §4.2): направленные сигналы глушат group-мисматч. Ровно одна видимая вещь
    # подходит под заявленную группу (m==1 — «категория называет вещь»: сумка на плече при
    # главной-по-заметности куртке) ЛИБО модель явно сказала, что вещь заявленной группы в кадре
    # ЕСТЬ (main_match/other_match) → мисматча нет, судим ту вещь. Проверено: эскейп m==1 в
    # _resolve_multiple_items закрывает ТОЛЬКО мульти-ось и до этой ветки не доставал.
    if result.items_matching_declared == 1 or result.declared_match in (
        "main_match",
        "other_match",
    ):
        return None
    detected = result.detected_group
    if detected is None or detected == declared_group:
        return None
    conf = result.confidence_category
    if conf is None or conf < threshold:
        return None
    return detected


# ── PR-3 (spec §4.6): кодовая атомарная сверка — кейс А (Юбки↔Шорты внутри группы) ───────────


def _atomics_of_label(label: str) -> set[str]:
    """Токен-матч model-emitted лейбла на курируемый лексикон: «Джинсовые шорты» → {BOTTOMS_SHORTS}
    (токен «джинсовые» ≠ слову «джинсы» — прилагательное не матчится, red-team кейс)."""
    tokens = re.split(r"[ \-]+", label.casefold())
    return {key for key, words in ATOMIC_LABEL_LEXICON.items() if any(t in words for t in tokens)}


def _atomic_mismatch(
    result: ModerationResult,
    declared_atomic_key: str,
    *,
    label_hint: str | None,
    suggest_threshold: float,
    enabled: bool,
) -> str | None:
    """Detected-атомик, СУЩЕСТВЕННО отличный от заявленного (∈ DISTINCT_ATOMIC_PAIRS), либо None.
    Три предохранителя (red-team): судим ТОЛЬКО первый (самый заметный) лейбл; no-op, если ЛЮБОЙ
    лейбл маппится в заявленный атомик (юбка+джинсы в кадре, отдаётся юбка); skip на clarify/named-
    пассе (вещь уже названа — не судим соседей). Модель групп не покидает — сверка чисто кодовая."""
    if not result.approved:  # L-4 (security-gate): паритет с _category_mismatch, от регрессий
        return None
    if label_hint is not None or not enabled:
        return None
    if not result.item_labels:
        return None
    per_label = [_atomics_of_label(lb) for lb in result.item_labels]
    if any(declared_atomic_key in s for s in per_label):
        return None  # какой-то лейбл = заявленный атомик → no-op
    first = per_label[0]
    if len(first) != 1:  # 0 (не маппится) или ≥2 («юбка-шорты» → оба токена) → no-op
        return None
    det = next(iter(first))
    if frozenset({det, declared_atomic_key}) not in DISTINCT_ATOMIC_PAIRS:
        return None
    if (result.confidence_category or 0.0) < suggest_threshold:
        return None
    return det


def _atomic_within_group(labels: list[str], group: str | None) -> str | None:
    """Двойная подсказка M0 (spec §4.6): лексикон-атомик ПЕРВОГО лейбла, лежащий внутри detected-
    группы (кейс Б: suggested_group=BOTTOMS + лейбл «Шорты» → BOTTOMS_SHORTS — один тап чинит и
    группу, и атомик). None = чипа-атомика нет (только групповой)."""
    if not labels or group is None:
        return None
    cands = {a for a in _atomics_of_label(labels[0]) if ATOMIC_TO_GROUP.get(a) == group}
    return next(iter(cands)) if len(cands) == 1 else None


@dataclass(frozen=True)
class _Combined:
    result: ModerationResult
    to_human: str | None  # non-None → NEEDS_REVIEW with this audit tag


def _combine_tier_verdicts(
    main: ModerationResult, focus: ModerationResult, threshold: float
) -> _Combined:
    """Q1 combination rule (adversarial gate): the focus pass is authoritative ONLY on axes the
    main pass failed (that's why it ran); a MATERIAL disagreement (≥2 condition ranks) between two
    confident readings of the same lot = «нейро не уверено» → human; safety axes are monotonic —
    a reject/flag from either reading survives, a later tier never launders it. The focus pass
    never re-rolls an axis that already passed (blocks the price re-roll abuse)."""
    if not focus.approved:
        return _Combined(focus, None)  # stricter verdict wins (monotonic)
    if main.needs_manual_review or focus.needs_manual_review:
        return _Combined(focus, "provider_flagged")

    main_cond = main.condition
    focus_cond = focus.condition
    main_ok = main_cond is not None and (main.confidence_condition or 0.0) >= threshold
    focus_ok = focus_cond is not None and (focus.confidence_condition or 0.0) >= threshold
    if main_ok:
        chosen = main  # condition axis already passed — focus ran for another axis
    elif focus_ok and focus_cond is not None:
        if (
            main_cond is not None
            and abs(CONDITION_RANK[main_cond] - CONDITION_RANK[focus_cond]) >= 2
        ):
            return _Combined(focus, "tier_disagreement")
        chosen = focus
    else:
        # D-44: neither reading is condition-confident → NO longer a human hand-off. The focus
        # reading flows on and _apply_verdict prices it CONSERVATIVELY (the doubt can't inflate the
        # price). Only tier_disagreement / a provider flag / an unreadable condition still → human.
        chosen = focus

    # D-44: low CATEGORY confidence is not a human trigger either — the category is the user's own
    # choice (price base); a CONFIDENT mismatch was already caught upstream (CATEGORY_MISMATCH).
    cats = [c for c in (main.confidence_category, focus.confidence_category) if c is not None]
    best_cat = max(cats) if cats else chosen.confidence_category
    return _Combined(replace(chosen, confidence_category=best_cat), None)


def _merge_labels(*results: ModerationResult) -> list[str]:
    """Union of sanitized labels across readings (dedup, keep order, ≤4) — the tap-chip set."""
    out: list[str] = []
    seen: set[str] = set()
    for r in results:
        for label in r.item_labels:
            if label.casefold() not in seen:
                seen.add(label.casefold())
                out.append(label)
    return out[:4]


def _review_result(provider_meta: dict[str, Any], fallback: str, **extra: Any) -> ModerationResult:
    """A synthetic «needs a human» verdict for ladder-exhaustion paths — flows through the same
    final application block as a real provider verdict (one write path)."""
    meta = {**provider_meta, "fallback": fallback, **extra}
    return ModerationResult(approved=True, condition=None, needs_manual_review=True, meta=meta)


def _audit_meta(result: ModerationResult) -> dict[str, Any]:
    """Provider verdict + confidences for the audit trail (D-29). `trans_border` is carried
    by the provider's own meta so an audit can prove which photos left РФ."""
    meta = dict(result.meta)
    meta.setdefault("confidence_category", result.confidence_category)
    meta.setdefault("confidence_condition", result.confidence_condition)
    # D-44: record the group axis so an audit / debug can see that the declared group matched.
    meta.setdefault("detected_group", result.detected_group)
    meta.setdefault("category_consistent", result.category_consistent)
    # PR-1 (spec §12 prod-check): directed-match + shot-quality signals — telemetry/audit only
    # until the M0 axis (PR-2) and the PHOTO_UNCLEAR gate (PR-4) start reading them.
    meta.setdefault("declared_group_match", result.declared_match)
    meta.setdefault("declared_match_confidence", result.confidence_declared_match)
    meta.setdefault("photo_issues", result.photo_issues)
    # D-104: пол вещи пишем ВСЕГДА, даже когда реджект не сработал. Иначе долю мужских загрузок
    # можно посчитать только по отбитым — то есть по тем, кого и так не пустили, — и цена
    # правила остаётся неизвестной ровно там, где она интересна.
    meta.setdefault("target_gender", result.target_gender)
    meta.setdefault("gender_confidence", result.confidence_gender)
    # D-105: пишем ВСЕГДА, включая `by_design` — по одним отбитым нельзя понять, часто ли модель
    # путает фасон с порчей, а это и есть главный риск правила.
    meta.setdefault("tear_kind", result.tear_kind)
    meta.setdefault("tear_confidence", result.confidence_tear)
    # §12.2 (feed-signals): визуальные оси вещи едут ТОЙ ЖЕ дорогой, что пол и повреждение — в
    # `moderation_meta`, который `_apply_verdict` мёржит поверх прошлого прохода. Это осознанный
    # дизайн, а не времянка: отдельной колонки `items.visual_attrs` НЕТ — её половину миграции
    # b7e1c4d2f905 вырезало ревью 2026-08-28 (колонка была мёртвой: без маппинга в модели, без
    # писателя и читателя). Реальный читатель появился в плане ленты 25.09 (Ф3): таблица
    # `item_features`, которую `_apply_verdict` пересчитывает из итоговой меты
    # (`services/item_features.write_item_features`).
    # Пустой блок НЕ пишем: `{}` и «оси не заполнились» — разные события, а
    # проход без осей (стаб, детская ветка) прошлый блок тем самым не стирает. Это осознанно:
    # разбор по прошлым фото честнее пустоты, а у детской вещи оси всё равно никто не читает.
    if result.visual_attrs:
        meta.setdefault("visual_attrs", result.visual_attrs)
    return meta


def _photo_unreadable(result: ModerationResult, settings: Settings) -> bool:
    """Кадр не даёт РАССМОТРЕТЬ вещь: барьер PHOTO_UNCLEAR (PR-4, ужесточён owner'ом 2026-07-24).

    Вынесено в функцию с D-105. Барьер стоит в лестнице ПОЗЖЕ оси повреждения, а вердикт
    «дырка или фасон» держится на мелкой детали — крае прорехи. На тёмном или смазанном кадре
    модель вполне выдаёт уверенное «порвано», и без этой проверки человек получал бы «у тебя
    дырка» вместо честного «пересними»: первое звучит обвинением по кадру, на котором ничего
    не разглядеть, второе поправимо в один тап.

    Селфи-инвариант жив: одиночный мягкий флаг (glare/cluttered) при читаемом кадре — не триггер.
    """
    return (
        "item_not_visible" in result.photo_issues
        or (
            result.presentation_quality is not None
            and result.presentation_quality <= settings.moderation_min_presentation_quality
        )
        or (len(result.photo_issues) >= 2 and (result.presentation_quality or 1.0) <= 0.3)
    )


async def _still_pending(sm: async_sessionmaker[AsyncSession], item_id: int) -> bool:
    """Cheap PENDING re-check BETWEEN ladder tiers — aborts a raced/duplicate job before it
    spends more vision calls (the authoritative check stays FOR UPDATE in the final txn)."""
    async with sm() as session:
        status = await session.scalar(select(Item.status).where(Item.id == item_id))
    return status == ItemStatus.PENDING


async def process_item_moderation(
    sm: async_sessionmaker[AsyncSession],
    item_id: int,
    provider: ModerationProvider,
    *,
    threshold: float | None = None,
) -> None:
    settings = get_settings()
    if threshold is None:
        threshold = settings.moderation_confidence_threshold

    async with sm() as session:
        item = await session.get(Item, item_id)
        if item is None or item.status != ItemStatus.PENDING:
            return
        # Волна 7 (security M-6): фото вещи уходит зарубежной модели — только с согласием владельца
        # на момент вызова, а не постановки задачи. Нет согласия — вещь ждёт человека в CRM.
        if not consent_gate.foreign_allowed(await session.get(User, item.owner_id), "vision"):
            _log.info("moderation item=%s: нет согласия владельца, модель не зовём", item_id)
            # Вещь ждёт человека сразу, а не до ночного свипа (tester №2 волны 7).
            async with sm() as tx, tx.begin():
                locked = await tx.get(Item, item_id, with_for_update=True)
                if locked is not None and locked.status == ItemStatus.PENDING:
                    locked.status = ItemStatus.NEEDS_REVIEW
                    locked.moderation_meta = {
                        **(locked.moderation_meta or {}),
                        "fallback": "no_consent",
                    }
                    analytics.emit(tx, "item_moderated:needs_review", item_id=item_id)
            return
        category_id = item.category_id
        # D-44: the moderation hint is the item's type-GROUP (e.g. BOTTOMS), not the atomic category
        # (Джинсы) — the model classifies to a group and mismatch is judged at group granularity.
        # Provider stays DB-free; we resolve here.
        category = await session.get(Category, category_id)
        declared_group = category.group_key if category else ""
        category_key = declared_group or str(category_id)
        declared_atomic = category.key if category else ""  # PR-3: атомарная сверка (spec §4.6)
        category_name = category.name if category else None  # #150: подсказка текстовому скрину
        photo_keys = list(item.photos)
        owner_id = item.owner_id
        declared = item.declared_condition
        title = item.title
        description = item.description
        # Заметка о состоянии тоже уезжает на скрин: до 2026-08-03 она не проверялась ничем,
        # кроме длины, а рендерится прямо на карточке в ленте (owner: «я думал, она проходит
        # модерацию как фотка с названием» — не проходила).
        condition_note = item.condition_note
        # Снимок номера прохода: с ним вернёмся к строке после долгого вызова провайдера.
        epoch = item.moderation_epoch
        prev_meta = dict(item.moderation_meta or {})
        # B-53 clarify pass: the owner already picked which item (validated at resubmit) —
        # the main reading runs FOCUSED on it and the multi-item axis is closed by code.
        selected = (prev_meta.get("multiple_items") or {}).get("user_selected_item")
        hint: str | None = selected if isinstance(selected, str) else None
        # D-114: вид прохода проставлен на входе в PENDING (`item_service._stamp_pending`) и
        # относится ровно к этой эпохе. "text" — фото и категория те же, что у действующего
        # одобрения; читать снимки заново нечем.
        text_only_pass = prev_meta.get("pass_kind") == "text"

    # B-40: cheap Haiku text screen FIRST — prohibited text (banned goods, contacts-to-bypass,
    # selling-for-money, toxic) → REJECT before the pricier vision call. Fail-open in the helper.
    text_result = await moderate_item_text(
        settings,
        title=title,
        description=description,
        condition_note=condition_note,
        category_name=category_name,
    )
    if not text_result.approved:
        reject = ModerationResult(
            approved=False, reason=RejectionReason.PROHIBITED, meta={"text": text_result.meta}
        )
        await _apply_verdict(sm, item_id, owner_id, reject, threshold, text_result.meta, 0, epoch)
        return

    # D-114: правка живой вещи, где снимки и категория не тронуты. Текст только что проверен —
    # это ЕДИНСТВЕННОЕ, что изменилось, — и вещь возвращается в ленту без единого vision-вызова.
    # Состояние и цену не пересчитываем: они выведены из этих же снимков и остались на строке.
    if text_only_pass:
        await _apply_text_only_approval(sm, item_id, owner_id, text_result.meta, epoch)
        return

    # ── the ladder (B-53): Tier 0 main → Tier 1 retries → Tier 2 one focused re-reading ──
    started = time.monotonic()
    calls = 0
    # D-136: фактический расход токенов ЗА ВЕСЬ проход. Копим здесь, а не в вердикте: лестница
    # делает до MAX_VISION_CALLS_PER_PASS вызовов, наверх уходит только последний результат, и
    # его usage — это цена одного вызова из шести. Ретраи внутри `call_with_retries` попадают
    # сюда же: мы за них заплатили, значит они обязаны быть в отчёте о деньгах.
    usage_acc: dict[str, int] = {"in": 0, "out": 0, "calls": 0}
    text_calls = 0  # PR-2: tail Haiku side-calls (group/label match), ≤ _MAX_TEXT_CALLS_PER_PASS
    base_meta = {"item_id": item_id}

    def _deadline_ok() -> bool:
        """PR-2: checked before EVERY external tail call (M0-haiku, text-match, 2nd reading) —
        a deadline hit skips the extra не-обязательный вызов, it never hangs the job."""
        return time.monotonic() - started <= _LADDER_DEADLINE_SEC

    async def _reading(label_hint: str | None, retries: int) -> ModerationResult:
        async def one() -> ModerationResult:
            nonlocal calls
            if calls >= MAX_VISION_CALLS_PER_PASS:
                raise _BudgetExceeded()
            calls += 1
            res = await provider.moderate(
                item_id=item_id,
                category_id=category_id,
                category_key=category_key,
                declared_condition=declared,
                photo_keys=photo_keys,
                hint_label=label_hint,
                # D-83 §3.2: атомик выбирает ВЕТКУ промпта внутри провайдера. `category_key` для
                # этого не годится — там группа (KIDS), одна на игрушки и на детскую одежду.
                declared_atomic=declared_atomic,
            )
            spent = res.meta.get("usage")
            if isinstance(spent, dict):
                for k in ("in", "out", "calls"):
                    usage_acc[k] += int(spent.get(k) or 0)
            return res

        return await call_with_retries(one, retries=retries)

    result: ModerationResult | None = None
    main: ModerationResult | None = None
    try:
        main = await _reading(hint, _MAIN_RETRIES)
    except UnreadablePhotosError:
        # Storage reads were already retried (free). A human can't see the photos either —
        # but auto-reject would mass-burn resubmit_count on a storage outage → human backstop.
        result = _review_result(base_meta, "unreadable_photos")
    except PermanentModerationError as exc:
        result = _review_result(base_meta, "provider_error", error=str(exc)[:200])
    except TransientModerationError as exc:
        result = _review_result(base_meta, "transient_exhausted", error=str(exc)[:200])

    async def _ladder_tail(main_r: ModerationResult) -> ModerationResult | None:
        """Tiers after the main reading. Returns the effective verdict, or None when the item
        stopped being PENDING mid-ladder (raced/duplicate job — stop spending)."""
        nonlocal text_calls
        label_hint = hint
        if not main_r.approved:
            return main_r  # prohibited / not-clothing — photo-only verdict, short-circuit
        if main_r.needs_manual_review:
            # SAFETY: the model demanded a human at high confidence (borderline-prohibited) —
            # Tier-3-direct, no tier may launder it (adversarial gate). PR-4 (§4.8): тегируем
            # для диагностируемости (телеметрия fallback-распределения) — кодом НЕ ослабляем.
            return replace(main_r, meta={**main_r.meta, "fallback": "model_flagged"})
        if not await _still_pending(sm, item_id):
            return None

        # ── M0 (PR-2, spec §4.1): «вещи заявленной группы в кадре НЕТ» — recoverable мисматч ДО
        # мульти-оси (кейс Б: селфи в футболке+шортах под заявкой BAGS уезжал к человеку через
        # count_uncertain, спалив 2 vision-вызова). ГЕЙТ, не вето — нужны ОБА сигнала: счёт m==0
        # И направленный no_match с conf ≥ порога; unclear / None (parse-fail, gemini-дрейф,
        # инъекция) / main_match / other_match → M0 молчит и решает обычная лестница. На
        # clarify-пассе (label_hint) вещь уже названа — не судим.
        if (
            settings.moderation_zero_match_enabled
            and label_hint is None
            and declared_group
            and main_r.items_matching_declared == 0
            and (main_r.visible_item_count or 0) >= 1
            and main_r.detected_group is not None
            and main_r.detected_group != declared_group
            and main_r.declared_match == "no_match"
            and (main_r.confidence_declared_match or 0.0)
            >= settings.moderation_no_match_confidence_threshold
        ):
            # Анти-петля (fail-to-human ЭТОЙ мини-лестницы): повторный проход с ТОЙ ЖЕ категорией
            # после zero_match-реджекта детерминирован (forced tool, те же фото) — re-pick не
            # случился, значит vision-промах / пограничная вещь → человек, а не выжигание капа.
            if prev_meta.get("zero_match_category_id") == category_id:
                return _review_result(_audit_meta(main_r), "zero_match_repeat")
            conf = main_r.confidence_category or 0.0
            suggested: str | None = (
                main_r.detected_group
                if conf >= settings.moderation_mismatch_suggest_threshold
                else None
            )
            extra: dict[str, Any] = {
                "mismatch_kind": "zero_match",
                "zero_match_category_id": category_id,
            }
            if suggested is None and _deadline_ok() and text_calls < _MAX_TEXT_CALLS_PER_PASS:
                # Фото-уверенности не хватает на чип → дешёвая корроборация ТЕКСТОМ объявления
                # (nonce-fenced Haiku; worst-case инъекции — чип на УЖЕ решённом реджекте).
                text_calls += 1
                text_group = await detect_group_in_text(
                    settings, title=title, description=description
                )
                if text_group == main_r.detected_group:
                    suggested = main_r.detected_group
                    extra["text_corroborated"] = True
                elif text_group == declared_group:
                    # Текст ПОДТВЕРЖДАЕТ выбор юзерши («отдаю сумку») — проблема в фото, не в
                    # категории; карточка ветвится на фото-first копию («пересними крупнее»).
                    extra["mismatch_kind"] = "zero_match_text_backs_declared"
            # KIDS-гард (анти-инфляция ЧЕРЕЗ подсказку): рассогласование с участием KIDS никогда
            # не подсказывает группу автоматически — масштаб «детское vs взрослое» по фото
            # ненадёжен, а чип двигает цену (детский пуховик → OUTERWEAR = дороже). Generic-реджект
            # без чипа — юзерша решает сама.
            if suggested is not None and "KIDS" in (declared_group, suggested):
                suggested = None
            # PR-3 (spec §4.6): двойная подсказка — атомик первого лейбла внутри detected-группы
            # («Шорты» ∈ BOTTOMS → BOTTOMS_SHORTS): один тап чинит оба уровня, не 2 из 3 попыток.
            atomic = (
                _atomic_within_group(main_r.item_labels, suggested)
                if settings.moderation_atomic_check_enabled
                else None
            )
            if atomic is not None:
                extra["suggested_category_key"] = atomic
            return replace(
                main_r,
                approved=False,
                reason=RejectionReason.CATEGORY_MISMATCH,
                meta={**main_r.meta, "suggested_group": suggested, **extra},
            )

        # ── multi-item axis (photo-only signals resolved by code) ──
        # PR-4 (spec §4.4): у СЧЁТА свой порог (0.70) — модель хронически 0.7–0.8 на пёстрых фото,
        # общий 0.80 гнал в uncertain→человека то, что честно ambiguous (recoverable чипы).
        count_threshold = settings.moderation_count_confidence_threshold
        matched: str | None = None
        focus: ModerationResult | None = None
        multi = _resolve_multiple_items(
            main_r, threshold=count_threshold, has_selected=label_hint is not None
        )
        if multi == "uncertain":
            # One focused re-reading of the count (same model). Still murky after it → §4.5 ниже.
            if not _deadline_ok():  # PR-2: перед каждым внешним вызовом хвоста
                return _review_result(_audit_meta(main_r), "deadline")
            try:
                focus = await _reading(label_hint, _FOCUS_RETRIES)
            except _BudgetExceeded:
                return _review_result(base_meta, "budget_exhausted")
            except UnreadablePhotosError:
                return _review_result(base_meta, "unreadable_photos")
            except (PermanentModerationError, TransientModerationError) as exc:
                return _review_result(base_meta, "provider_error", error=str(exc)[:200])
            if not focus.approved:
                return focus
            if focus.needs_manual_review:
                return _review_result(_audit_meta(focus), "provider_flagged")
            multi = _resolve_multiple_items(
                focus, threshold=count_threshold, has_selected=label_hint is not None
            )
            if multi == "uncertain":
                # PR-4 (spec §4.5): остаток count_uncertain — раньше сразу человек. Теперь: текст
                # называет ровно одну вещь → focused re-assess (named-пасс с анти-inflation осями);
                # не называет → recoverable AMBIGUOUS_MULTIPLE с чипами; человек — только когда
                # показать нечего (пустые лейблы).
                labels = _merge_labels(main_r, focus)
                if labels and _deadline_ok() and text_calls < _MAX_TEXT_CALLS_PER_PASS:
                    text_calls += 1
                    # КРИТИЧНО (silent-pass, red-team): присваиваем `matched` — need_reassess ниже
                    # читает ИМЕННО `matched`; присвоить только label_hint = мульти-лот аппрувится
                    # без пере-оценки названной вещи (инвариант «NEVER a silent pass», MS §multi).
                    matched = await match_item_in_text(
                        settings, labels=labels, title=title, description=description
                    )
                    if matched is not None:
                        label_hint = matched  # → focused re-assess below
                    else:
                        return replace(
                            focus,
                            approved=False,
                            reason=RejectionReason.AMBIGUOUS_MULTIPLE,
                            item_labels=labels,
                        )
                elif labels:
                    return replace(
                        focus,
                        approved=False,
                        reason=RejectionReason.AMBIGUOUS_MULTIPLE,
                        item_labels=labels,
                    )
                else:
                    return _review_result(_audit_meta(focus), "count_uncertain")
        if multi == "ambiguous":
            best = focus if focus is not None else main_r
            labels = _merge_labels(main_r, *([focus] if focus else []))
            # Does the listing text already name exactly one visible item? (Haiku, fenced —
            # worst case an injection only suppresses the user's own multi-item reject.)
            # PR-4: под общим капом/дедлайном текст-вызовов — исчерпаны → чипы (recoverable).
            if _deadline_ok() and text_calls < _MAX_TEXT_CALLS_PER_PASS:
                text_calls += 1
                matched = await match_item_in_text(
                    settings, labels=labels, title=title, description=description
                )
            if matched is None:
                return replace(
                    best,
                    approved=False,
                    reason=RejectionReason.AMBIGUOUS_MULTIPLE,
                    item_labels=labels,
                )
            label_hint = matched  # named item → focused re-assess below

        # ── category axis (D-44): a confident GROUP mismatch is recoverable — reject with the
        # detected group so the card offers a one-tap re-pick (no human). Runs AFTER the multi-item
        # axis (FR-2 order) and only when we're confident enough to name the right group; an unsure
        # mismatch falls through to the assessment axis (→ low-confidence → human). ──
        base = main_r if focus is None else focus

        # ── D-104: мужская вещь. Директива владельца 2026-08-18, принятая ВОПРЕКИ PM-гейту
        # (тот предлагал сначала померить долю и понижать вещь в ранжировании вместо реджекта);
        # расхождение записано в DECISIONS, здесь оно исполняется.
        #
        # Судим по `base`, то есть ПОСЛЕ разрешения мульти-оси, и это не стилистика. Раньше
        # проверка стояла на первом чтении — и отбивала бы платье за мужскую рубашку, попавшую
        # в тот же кадр фоном. К `base` доходят только вещи, про которые уже понятно, ЧТО именно
        # отдают.
        #
        # И ДО оси категории: сменить категорию мужскому пиджаку нельзя, а карточка «выбери
        # категорию заново» пообещала бы человеку выход, которого нет, и сожгла бы ему попытку.
        #
        # Порог свой и выше общего 0.80. Унисекс — 22 атомика каталога из ~35 (джинсы, кроссовки,
        # худи, футболки, рюкзаки), и ошибаться надо в сторону «пропустили мужской свитер», а не
        # «отбили женский оверсайз»: второе стоит того самого supply, на котором стоит метрика №1.
        #
        # ДЕТСКОЕ ЗАЩИЩЕНО ДВАЖДЫ. В промпте («детское — всегда KIDS и никогда MEN») и здесь, по
        # группе — И заявленной, И увиденной. Одного промпта мало: детская одежда и обувь судятся
        # ВЗРОСЛОЙ веткой (детская покрывает только игрушки и книги, `moderation._KIDS_ATOMICS`),
        # так что «исключить детскую ветку» мальчиковую футболку не защитило бы вовсе. А мама,
        # разбирающая шкаф сына, — ядро сценария продукта.
        if (
            settings.moderation_menswear_enabled
            and base.target_gender == "MEN"
            and (base.confidence_gender or 0.0) >= settings.moderation_menswear_threshold
            and "KIDS" not in (declared_group, base.detected_group)
        ):
            # Анти-петля, по образцу `zero_match_repeat`. Пересдача здесь структурно бесполезна
            # при верном вердикте — пол вещи между попытками не меняется (в отличие от D-105,
            # где вещь можно зашить, а прореху переснять крупнее), а
            # карточка отказа на мобиле всё равно предложит «Исправить и отправить снова». Без
            # этого человек молча сжёг бы все попытки и упёрся в «попытки закончились».
            if prev_meta.get("reason_code") == RejectionReason.MENSWEAR.value:
                return _review_result(_audit_meta(base), "menswear_repeat")
            return replace(base, approved=False, reason=RejectionReason.MENSWEAR)

        # ── D-105: вещь порвана, и это не фасон. Директива владельца 2026-08-18 после того, как
        # джинсы с дырой у шва прошли модерацию с состоянием FAIR и их пришлось снимать руками.
        #
        # ПОЧЕМУ ОТДЕЛЬНАЯ ОСЬ, А НЕ ДЕФЕКТ-ТЕГ `tear`. Тег описательный: он честно предупреждает
        # получательницу и одинаково верен и на рваных джинсах, и на дыре у шва. Реджект по нему
        # вырезал бы distressed-джинсы — массовую женскую вещь. Различать замысел и порчу тег не
        # умеет и не должен, поэтому у решения своя ось с тремя значениями.
        #
        # ПОЧЕМУ НЕ ЧЕРЕЗ UNUSABLE. UNUSABLE — «негодна к передаче», он ведёт к ЧЕЛОВЕКУ и по
        # смыслу шире (грязная, сломанная). Дыра у шва вещь негодной не делает — модель и
        # поставила честный FAIR. Ужесточать UNUSABLE значило бы сдвинуть всю шкалу состояния,
        # от которой считается цена (D-02), ради одного правила публикации.
        #
        # Порог 0.85 и «сомневаешься — by_design» в промпте: рваные джинсы носят намеренно, и
        # отбить фасон ошибкой дороже, чем пропустить одну дырку.
        if (
            settings.moderation_damaged_enabled
            and base.tear_kind == "damage"
            and (base.confidence_tear or 0.0) >= settings.moderation_damaged_threshold
            # Барьер качества кадра стоит НИЖЕ по лестнице, но спросить его надо здесь: иначе на
            # тёмном или смазанном фото человек получит «у тебя дырка» вместо «пересними».
            and not _photo_unreadable(base, settings)
        ):
            # Анти-петля как у пола, но повод у неё ДРУГОЙ и более частый: тут пересдача бывает
            # осмысленной — если это фасон или дырки нет, крупный кадр реально переубеждает
            # модель. А вот второй одинаковый вердикт по тем же кадрам значит, что спор идёт не
            # про резкость, и разнимать его должен человек, а не третья попытка.
            if prev_meta.get("reason_code") == RejectionReason.DAMAGED.value:
                return _review_result(_audit_meta(base), "damaged_repeat")
            return replace(base, approved=False, reason=RejectionReason.DAMAGED)

        suggested_group = _category_mismatch(base, declared_group, threshold)
        if suggested_group is not None:
            # M-1 (security-gate): KIDS-гард и на этой оси — РЕДЖЕКТ остаётся, ЧИП гасится
            # (платформа не подталкивает к взрослой цене; unclear-вердикт обходит M0 с его гардом).
            cross_layer = "KIDS" in (declared_group, suggested_group)
            chip = None if cross_layer else suggested_group
            return replace(
                base,
                approved=False,
                reason=RejectionReason.CATEGORY_MISMATCH,
                # D-83 §3.8: бесплатная телеметрия — отличить «перепутала юбку с шортами» от
                # «принесла взрослое пальто в детский слой». Новый RejectionReason ради этого не
                # заводим: `rejected_reason_code` на мобилке — закрытый union, а `mismatch_kind` —
                # свободная строка, лишний ключ старым клиентам безвреден.
                meta={
                    **base.meta,
                    "suggested_group": chip,
                    **({"mismatch_kind": "wrong_layer"} if cross_layer else {}),
                },
            )

        # ── атомарная ось (PR-3, spec §4.6): кейс А — заявлено «Юбки», на фото шорты (та же
        # группа BOTTOMS, group-ось молчит). Судится ТОЛЬКО первый лейбл по курируемому лексикону;
        # существенность пары — по фактическому прайсу (DISTINCT_ATOMIC_PAIRS). Recoverable-реджект
        # с готовым атомиком — «Похоже, это шорты», one-tap accept.
        suggested_atomic = _atomic_mismatch(
            base,
            declared_atomic,
            label_hint=label_hint,
            suggest_threshold=settings.moderation_mismatch_suggest_threshold,
            enabled=settings.moderation_atomic_check_enabled,
        )
        if suggested_atomic is not None:
            return replace(
                base,
                approved=False,
                reason=RejectionReason.CATEGORY_MISMATCH,
                meta={
                    **base.meta,
                    "suggested_category_key": suggested_atomic,
                    "mismatch_kind": "atomic",
                },
            )

        # ── PHOTO_UNCLEAR (PR-4 §4.7, ужесточён owner'ом 2026-07-24 до ХАРД-БАРА): плохое
        # качество/освещение → recoverable реджект с пер-тегными подсказками («темновато — к
        # окну») на КАЖДОЙ попытке, без прежних гейтов «только если состояние не оценить» и
        # «один раз за жизнь item'а» — цикл ограничивает resubmit-кап. Селфи-инвариант жив:
        # одиночный мягкий флаг (glare/cluttered) при читаемом кадре (pq выше порога) НЕ триггер.
        if settings.moderation_photo_unclear_enabled and _photo_unreadable(base, settings):
            return replace(
                base,
                approved=False,
                reason=RejectionReason.PHOTO_UNCLEAR,
                meta={**base.meta, "photo_issues": base.photo_issues},
            )

        # ── assessment axis: do we trust condition/category? ──
        need_reassess = matched is not None  # prior readings assessed an ambiguous lot
        low_axes = base.condition is None or base.unpriceable or _needs_review(base, threshold)
        if not (need_reassess or low_axes):
            return base
        if not _deadline_ok():
            return _review_result(_audit_meta(base), "deadline")
        if not await _still_pending(sm, item_id):
            return None
        try:
            second = await _reading(label_hint, _FOCUS_RETRIES)
        except _BudgetExceeded:
            return _review_result(_audit_meta(base), "budget_exhausted")
        except UnreadablePhotosError:
            return _review_result(base_meta, "unreadable_photos")
        except (PermanentModerationError, TransientModerationError) as exc:
            return _review_result(base_meta, "provider_error", error=str(exc)[:200])
        if need_reassess and not _needs_review(second, threshold) and second.condition is not None:
            # Fresh focused reading of the NAMED item — authoritative when confident
            # (a reject from it also stands: safety axes only ever tighten).
            # PR-4 (страховка named-пасса, security-important): юзер-текст может ВЫБРАТЬ вещь, но
            # выбранная вещь проходит те же анти-inflation оси перед аппрувом — мисматч →
            # recoverable-реджект, не аппрув (снятые human-backstop'ы count-путей компенсированы).
            named_group = _category_mismatch(second, declared_group, threshold)
            if named_group is not None:
                # M-1 (security-gate): KIDS-гард симметрично named-пассу.
                chip = None if "KIDS" in (declared_group, named_group) else named_group
                return replace(
                    second,
                    approved=False,
                    reason=RejectionReason.CATEGORY_MISMATCH,
                    meta={**second.meta, "suggested_group": chip},
                )
            named_atomic = _atomic_mismatch(
                second,
                declared_atomic,
                label_hint=None,  # судим и на named-пассе: выбор текста ≠ индульгенция по цене
                suggest_threshold=settings.moderation_mismatch_suggest_threshold,
                enabled=settings.moderation_atomic_check_enabled,
            )
            if named_atomic is not None:
                return replace(
                    second,
                    approved=False,
                    reason=RejectionReason.CATEGORY_MISMATCH,
                    meta={
                        **second.meta,
                        "suggested_category_key": named_atomic,
                        "mismatch_kind": "atomic",
                    },
                )
            return second
        combined = _combine_tier_verdicts(base, second, threshold)
        if combined.to_human is not None:
            return _review_result(_audit_meta(combined.result), combined.to_human)
        return combined.result

    if result is None:
        if main is None:  # pragma: no cover — every failure path above set `result`
            result = _review_result(base_meta, "provider_error", error="no reading")
        else:
            tail = await _ladder_tail(main)
            if tail is None:
                return  # raced / duplicate job — another writer owns this item now
            result = tail

    await _apply_verdict(
        sm, item_id, owner_id, result, threshold, text_result.meta, calls, epoch, usage_acc
    )


# ── Пуш о вердикте (D-129 C1; D-30 обещал его таблицей, а вызова не было ни одного) ──────────
# ТРИ отдельных event_type вместо одного с суб-ключом: payload остаётся `{event_type,
# entity_id}`, и клиенту неоткуда взять «исход» — раньше `pushCopy.ts` ждал параметр `outcome`,
# которого в конверте не существует. Здесь исход закодирован в самом типе события.
_PUSHABLE_VERDICTS = frozenset({"active", "rejected", "needs_review"})


async def _push_verdict(
    sm: async_sessionmaker[AsyncSession],
    owner_id: int,
    item_id: int,
    payload: dict[str, Any] | None,
) -> None:
    """Пуш владелице о результате модерации. Момент выбран не нами: вердикт приходит из воркера
    через десятки секунд после загрузки, к этому моменту приложение обычно уже закрыто, и WS
    (который живёт только внутри вкладок) до неё не достаёт."""
    if payload is None:
        return
    outcome = str(payload.get("status", "")).lower()
    if outcome not in _PUSHABLE_VERDICTS:
        return
    await push_service.notify(
        sm, user_ids=[owner_id], event_type=f"item:moderated:{outcome}", entity_id=item_id
    )


async def _apply_text_only_approval(
    sm: async_sessionmaker[AsyncSession],
    item_id: int,
    owner_id: int,
    text_meta: dict[str, Any],
    epoch: int,
) -> None:
    """D-114 «умный пасс»: вещь вернулась в ленту после правки одного текста.

    Сознательно НЕ трогает ничего, что выведено из снимков — `condition`, `price_points`,
    `defect_flags`, `presentation_quality`. Снимки те же, значит и выводы по ним те же;
    пересчитывать их здесь было бы не экономией, а вторым источником правды о цене.

    Дисциплина записи — та же, что у `_apply_verdict`: лок на строке, вещь обязана быть в
    PENDING, эпоха обязана совпасть. Без сверки эпохи одобрение прилетело бы поверх правки,
    которую владелица успела отправить, пока шёл текстовый скрин.
    """
    payload: dict[str, Any] | None = None
    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None or item.status != ItemStatus.PENDING:
            return  # raced / already processed
        if item.moderation_epoch != epoch:
            return  # вердикт от прошлого прохода
        prev = dict(item.moderation_meta or {})
        meta: dict[str, Any] = {**prev}
        meta["text"] = text_meta
        meta["vision_calls"] = 0
        meta["reason_code"] = None
        meta.pop("fallback", None)
        # Подсказки прошлого ОТКАЗА на живой вещи висеть не должны — тот же довод, что в
        # `_apply_verdict`: иначе карточка покажет «скорее всего это Шорты» у вещи, которая
        # уже в ленте под своей категорией.
        for stale_key in ("suggested_group", "suggested_category_key", "mismatch_kind"):
            meta.pop(stale_key, None)
        item.status = ItemStatus.ACTIVE
        item.rejected_reason = None
        attempts = list(prev.get("attempts") or [])
        attempts.append(
            {
                "n": item.resubmit_count,
                "status": item.status.value,
                "reason_code": None,
                "at": datetime.now(UTC).isoformat(timespec="seconds"),
                "pass": "text_only",
            }
        )
        meta["attempts"] = attempts
        item.moderation_meta = meta
        # Ф3: снимки те же, но размер мог поменяться правкой — строку признаков пересчитываем.
        await write_item_features(session, item, source=SOURCE_MODERATION)
        # Пол и вид повреждения — атрибуты ВЕЩИ, выведенные прошлым vision-проходом. Тащим их
        # из меты, иначе быстрые проходы копились бы в воронке как строки с пустым полом и
        # доля мужских загрузок поехала бы вниз на ровном месте (D-104/D-105).
        analytics.emit(
            session,
            "item_moderated:active",
            item_id=item.id,
            props={
                "reason_code": None,
                "target_gender": prev.get("target_gender"),
                "tear_kind": prev.get("tear_kind"),
                "fallback": None,
                "pass_kind": "text",
            },
        )
        payload = _moderated_payload(item)

    if payload is not None:
        await manager.send_to_user(owner_id, payload)
    await _push_verdict(sm, owner_id, item_id, payload)


async def _apply_verdict(
    sm: async_sessionmaker[AsyncSession],
    item_id: int,
    owner_id: int,
    result: ModerationResult,
    threshold: float,
    text_meta: dict[str, Any],
    vision_calls: int,
    epoch: int,
    usage: dict[str, int] | None = None,
) -> None:
    """The single write path for every ladder outcome. MERGES moderation_meta (never overwrite —
    the append-only `attempts` history and the clarify block must survive re-passes, B-53 gate)
    and stamps `reason_code` so the mobile card can branch (tap-chips on AMBIGUOUS_MULTIPLE)."""
    payload: dict[str, Any] | None = None
    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None or item.status != ItemStatus.PENDING:
            return  # raced / already processed
        if item.moderation_epoch != epoch:
            # Вердикт от ПРОШЛОГО прохода: пока он считался, владелец успел переотправить вещь
            # с другими фото. Статуса для этой проверки не хватает — PENDING не токен, второй
            # заход в него неотличим от первого, и без эпохи сюда прилетала бы цена, состояние и
            # качество кадра, посчитанные по снимкам, которых на вещи уже нет.
            return
        prev = dict(item.moderation_meta or {})
        meta: dict[str, Any] = {**prev, **_audit_meta(result)}
        meta["text"] = text_meta
        meta["vision_calls"] = vision_calls
        # B-53: the multi-item audit block. `user_selected_item` (clarify) is carried over.
        multi_block = dict(prev.get("multiple_items") or {})
        if result.item_labels:
            multi_block["labels"] = result.item_labels
        if result.visible_item_count is not None:
            multi_block["visible_item_count"] = result.visible_item_count
        if result.confidence_item_count is not None:
            multi_block["confidence_item_count"] = result.confidence_item_count
        if multi_block:
            meta["multiple_items"] = multi_block

        item.defect_flags = result.flags or None  # B-05: descriptive defect tags for the card
        # Feed ranking Layer 2 (§3 C): stash the photo-presentation score from this vision pass so
        # the lifecycle seed + rescore can use it. Only overwrite when the pass produced one (a
        # text-only/stub pass leaves it None → keep any prior value).
        if result.presentation_quality is not None:
            item.presentation_quality = result.presentation_quality
        # BUG-1 (D-44): reason_code + suggested_group must reflect THIS verdict, not the merged
        # prior pass. `meta` inherits `prev`; after a CATEGORY_MISMATCH reject (which stamps those
        # fields), a later resubmit→approve would otherwise leak them into ItemRead AND stamp a
        # false reason on
        # the approve attempt in the append-only audit trail.
        reason_code = result.reason.value if (not result.approved and result.reason) else None
        meta["reason_code"] = reason_code
        # PR-2 (BUG-1 симметрия, spec §4.6): подсказки/вид мисматча — атрибуты ТЕКУЩЕГО вердикта;
        # всё, что текущий result не ставил САМ, вычищается из унаследованного prev (stale-чип из
        # прошлого прохода — «скорее всего это undefined» — не доедет до карточки/ItemRead).
        # zero_match_category_id намеренно ПЕРЕЖИВАЕТ проходы (анти-петля M0 сравнивает его со
        # свежей категорией; смена категории на resubmit сама делает сравнение ложным).
        for stale_key in ("suggested_group", "suggested_category_key", "mismatch_kind"):
            if stale_key not in result.meta:
                meta.pop(stale_key, None)
        if not result.approved:
            item.status = ItemStatus.REJECTED
            reason = REASON_TEXT.get(result.reason) if result.reason else None
            item.rejected_reason = reason or "Не прошла проверку."
        elif meta.get("manual_takedown"):
            # D-103: вещь снял модератор, хозяйка переснялась. В ленту она вернуться не может
            # мимо человека: автомодерация её УЖЕ одобряла — она же висела в ленте, — поэтому
            # её «одобряю» здесь ничего не значит и просто отменило бы ручное решение. Проверка
            # стоит ВЫШЕ ветки уверенности намеренно: сколь угодно уверенный вердикт машины не
            # должен перебивать человека.
            meta.setdefault("fallback", "after_takedown")
            item.status = ItemStatus.NEEDS_REVIEW
        elif result.needs_manual_review or result.condition is None:
            # D-44: human backstop ONLY for a provider safety flag (borderline-prohibited) or an
            # unreadable/unpriceable condition (UNUSABLE) — or a ladder-exhaustion _review_result
            # (both set one of these). Low CATEGORY/CONDITION confidence NO longer sits in a human
            # queue: the category is the user's own choice (a confident mismatch is a CATEGORY_
            # MISMATCH reject above), an uncertain condition prices conservatively below. Owner
            # directive: less manual review («убирать ручную проверку там, где возможно»).
            # PR-4 (§4.8): каждый путь к человеку несёт fallback-тег (телеметрия: КУДА уходит
            # ручная очередь). _review_result уже ставит свой; здесь — два безымянных прежде.
            meta.setdefault(
                "fallback", "model_flagged" if result.needs_manual_review else "unpriceable"
            )
            item.status = ItemStatus.NEEDS_REVIEW
        else:
            category = await session.get(Category, result.category_id or item.category_id)
            if category is None:
                item.status = ItemStatus.REJECTED
                item.rejected_reason = "Не прошла проверку."
            else:
                # Condition → price. CONFIDENT: tolerant policy (honor declared unless a material
                # ≥2-rank overstatement → neuro). UNCERTAIN (< threshold): CONSERVATIVE — the worse
                # of {declared, neuro}, so the doubt can't inflate the price AND an honest owner
                # isn't sent to a human queue (D-44, e.g. a worn mirror-selfie: wear can't be read).
                cond_conf = result.confidence_condition
                if cond_conf is not None and cond_conf < threshold:
                    effective, conflict = _conservative_condition(
                        item.declared_condition, result.condition
                    )
                else:
                    effective, conflict = _resolve_effective_condition(
                        item.declared_condition, result.condition
                    )
                item.category_id = category.id
                item.condition = effective
                apply_prices(
                    item, compute_price_points(category.base_price_points, effective)
                )  # D-150
                meta.update(
                    {
                        "declared_condition": (
                            item.declared_condition.value if item.declared_condition else None
                        ),
                        "neuro_condition": result.condition.value,
                        "effective_condition": effective.value,
                        "condition_conflict": conflict,
                    }
                )
                item.status = ItemStatus.ACTIVE
        # Append-only pass history (audit: which text/verdict each attempt had, B-53 gate).
        attempts = list(prev.get("attempts") or [])
        attempts.append(
            {
                "n": item.resubmit_count,
                "status": item.status.value,
                "reason_code": reason_code,
                "at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
        )
        meta["attempts"] = attempts
        # D-136: расход токенов НАКАПЛИВАЕТСЯ по вещи, как и `attempts`. Переотправка — это ещё
        # один оплаченный проход; перезапись оставила бы в отчёте цену последнего, а платили мы за
        # все. Вердикт от прошлой эпохи сюда не доходит (проверка выше), так что двойного учёта
        # одного и того же прохода не будет.
        if usage and usage.get("calls"):
            prev_usage = prev.get("usage") if isinstance(prev.get("usage"), dict) else {}
            meta["usage"] = {
                k: int((prev_usage or {}).get(k) or 0) + int(usage.get(k) or 0)
                for k in ("in", "out", "calls")
            }
        item.moderation_meta = meta
        # План ленты 25.09 (Ф3): признаки вещи — тот «реальный читатель» visual_attrs, которого
        # ждал комментарий в `_audit_meta`. Пересчёт из ИТОГОВОЙ меты (прошлый блок переживает
        # проход без осей) в этой же транзакции: признаки не разъезжаются с вердиктом.
        await write_item_features(session, item, source=SOURCE_MODERATION)
        # D-60: lower() — единая конвенция составных event_type (раньше NEEDS_REVIEW верхним
        # регистром коллидировал с lower-вариантом из workers/moderation.py; читать — с lower()).
        #
        # props появились с D-104. До них авто-путь эмитил голое событие, и по потоку аналитики
        # нельзя было отличить «отклонено как запрещёнка» от «отклонено за плохое фото» — только
        # прямым SQL по `items.moderation_meta`. Это слепое пятно воронки старше гендерной оси,
        # просто на ней оно стало мешать: без reason_code и пола долю мужских загрузок не
        # посчитать. `reason_code` и `target_gender` — атрибуты ВЕЩИ, не человека, ПД в них нет.
        analytics.emit(
            session,
            f"item_moderated:{item.status.value.lower()}",
            item_id=item.id,
            props={
                "reason_code": reason_code,
                "target_gender": result.target_gender,
                "tear_kind": result.tear_kind,
                "fallback": meta.get("fallback"),
            },
        )
        payload = _moderated_payload(item)

    # Best-effort WS to the owner (worker is a separate process — single-process dev reaches
    # the socket; multi-process is a no-op until Valkey pub/sub, S8 — mobile reconciles on
    # MyItems focus-refetch). Outside the txn, after commit.
    if payload is not None:
        await manager.send_to_user(owner_id, payload)
    await _push_verdict(sm, owner_id, item_id, payload)


def _moderated_payload(item: Item) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "item:moderated",
        "item_id": item.id,
        "status": item.status.value,
    }
    if item.status == ItemStatus.ACTIVE:
        payload["price_points"] = item.price_points
        payload["condition"] = item.condition.value if item.condition else None
    elif item.status == ItemStatus.REJECTED:
        payload["rejected_reason"] = item.rejected_reason
        # B-53: machine-readable reason + tap-chip labels so the client can branch without refetch.
        meta = item.moderation_meta or {}
        payload["reason_code"] = meta.get("reason_code")
        payload["clarify_options"] = (meta.get("multiple_items") or {}).get("labels") or []
        # D-44: the detected type-group for the CATEGORY_MISMATCH recovery card («похоже, это X»).
        payload["suggested_group"] = meta.get("suggested_group")
        # PR-2: разновидность мисматча (zero_match / zero_match_text_backs_declared / atomic) —
        # мобилка ветвит копию карточки (сменить категорию vs переснять фото). Лишний ключ старым
        # клиентам безвреден (неизвестные поля игнорируются).
        payload["mismatch_kind"] = meta.get("mismatch_kind")
        # PR-3: готовый атомик для one-tap accept («Похоже, это шорты») — пикер пре-скоупится и
        # пре-селектится им; suggested_group при этом может быть null (карточка null-safe).
        payload["suggested_category_key"] = meta.get("suggested_category_key")
        # PR-4 (§4.7): пер-тегные подсказки съёмки для PHOTO_UNCLEAR-карточки (copy-map на мобиле).
        # L-3 (security-gate, defense-in-depth): ре-фильтр против PHOTO_ISSUES, не только str —
        # meta merged-словарь, в будущем в него может писать CRM/модератор.
        raw_issues = meta.get("photo_issues")
        payload["photo_issues"] = (
            [i for i in raw_issues if isinstance(i, str) and i in PHOTO_ISSUES]
            if isinstance(raw_issues, list)
            else []
        )
    return payload


# ───────────────────────────── manual review queue (D-27) ─────────────────────────────


@dataclass(frozen=True)
class QueueItemView:
    id: int
    title: str
    category_id: int
    photos: list[str]  # S3 keys; the router maps to presigned URLs
    declared_condition: ItemCondition | None  # B-05: what the user claimed (moderator context)
    confidence_category: float | None
    confidence_condition: float | None
    moderation_meta: dict[str, Any] | None
    resubmit_count: int
    created_at: datetime


@dataclass(frozen=True)
class NeuroAuditView:
    """Разобранная нейромодерацией вещь — всё, что нужно, чтобы вердикт можно было ОСПОРИТЬ
    глазами (D-85). Читается только на чтение, ничего не меняет."""

    id: int
    title: str
    status: ItemStatus
    photos: list[str]
    created_at: datetime
    # цена и как она получилась
    category_name: str
    group_key: str
    base_price_points: int
    condition: ItemCondition | None
    declared_condition: ItemCondition | None
    price_points: int | None
    # что сказала модель
    meta: dict[str, Any]
    defect_flags: list[str]
    rejected_reason: str | None
    resubmit_count: int


async def list_neuro_audit(
    sm: async_sessionmaker[AsyncSession],
    *,
    limit: int,
    offset: int,
    branch: str | None = None,
    status: ItemStatus | None = None,
    group_key: str | None = None,
) -> list[NeuroAuditView]:
    """Свежие вердикты нейромодерации, новыми вперёд.

    ЗАЧЕМ. Золотой набор (D-83 фаза 3) проверил безопасность и воронку, но НЕ цену: у кадров не
    было эталонного состояния, сверять было не с чем. Владелец решил закрывать эту ось
    наблюдением на проде — значит нужна поверхность, где видно фото, назначенные баллы и
    рассуждение модели рядом. Отсюда и выборка: все РАЗОБРАННЫЕ вещи, а не очередь к человеку.

    Берём только те, у кого есть `moderation_meta` — вещь в PENDING ещё ничего не сказала."""
    async with sm() as session:
        stmt = (
            select(Item, Category.name, Category.group_key, Category.base_price_points)
            .join(Category, Category.id == Item.category_id)
            .where(Item.moderation_meta.is_not(None))
        )
        if branch:
            # JSONB ->> по ключу; у старых вердиктов (до D-83) ветки нет — они не детские.
            stmt = stmt.where(Item.moderation_meta["branch"].astext == branch)
        if status is not None:
            stmt = stmt.where(Item.status == status)
        if group_key:
            stmt = stmt.where(Category.group_key == group_key)
        stmt = stmt.order_by(Item.id.desc()).offset(offset).limit(limit)
        rows = (await session.execute(stmt)).all()

    return [
        NeuroAuditView(
            id=it.id,
            title=it.title,
            status=it.status,
            photos=list(it.photos or []),
            created_at=it.created_at,
            category_name=cat_name,
            group_key=grp,
            base_price_points=base,
            condition=it.condition,
            declared_condition=it.declared_condition,
            price_points=it.price_points,
            meta=dict(it.moderation_meta or {}),
            defect_flags=list(it.defect_flags or []),
            rejected_reason=it.rejected_reason,
            resubmit_count=it.resubmit_count,
        )
        for it, cat_name, grp, base in rows
    ]


async def list_review_queue(
    sm: async_sessionmaker[AsyncSession], *, limit: int, offset: int
) -> list[QueueItemView]:
    """FIFO (oldest first) page of NEEDS_REVIEW items for a moderator."""
    async with sm() as session:
        rows = await session.scalars(
            select(Item)
            .where(Item.status == ItemStatus.NEEDS_REVIEW)
            .order_by(Item.created_at.asc(), Item.id.asc())
            .offset(offset)
            .limit(limit)
        )
        items = list(rows)
    out: list[QueueItemView] = []
    for it in items:
        meta = it.moderation_meta or {}
        out.append(
            QueueItemView(
                id=it.id,
                title=it.title,
                category_id=it.category_id,
                photos=list(it.photos),
                declared_condition=it.declared_condition,
                confidence_category=_meta_float(meta, "confidence_category"),
                confidence_condition=_meta_float(meta, "confidence_condition"),
                moderation_meta=it.moderation_meta,
                resubmit_count=it.resubmit_count,
                created_at=it.created_at,
            )
        )
    return out


def _meta_float(meta: dict[str, Any], key: str) -> float | None:
    value = meta.get(key)
    return float(value) if isinstance(value, (int, float)) else None


# ───────────────────────── вещи, УЖЕ опубликованные в ленте (D-103) ─────────────────────────


@dataclass(frozen=True)
class LiveItemView:
    """Строка списка «вещи в ленте». Кроме самой вещи несёт ЦЕНУ ПОСЛЕДСТВИЙ — сколько живых
    сделок оборвётся и сколько баллов вернётся, — потому что решение о снятии принимается по
    этим числам, а не по фото."""

    id: int
    title: str
    status: ItemStatus
    photos: list[str]
    price_points: int | None
    category_name: str
    owner_id: int
    created_at: datetime
    activated_at: datetime | None
    live_deals: int
    disputed: bool
    # D-103 / G-4 (PM-гейт): хозяйка УЖЕ нажала «Я отдала». Снять такую вещь можно, но CREDIT ей
    # не запишется — то есть она могла отдать реальную вещь и не получить за неё ничего. Флаг
    # существует ровно затем, чтобы модератор узнал об этом ДО нажатия, а не из жалобы после.
    giver_confirmed: bool
    favorites: int


async def list_live_items(
    sm: async_sessionmaker[AsyncSession],
    *,
    limit: int,
    offset: int,
    q: str | None = None,
    taken_down: bool = False,
) -> list[LiveItemView]:
    """Вещи, которые прямо сейчас видны пользователям, новыми вперёд.

    `taken_down` переворачивает выборку на УЖЕ СНЯТЫЕ. Это не удобство, а условие работы
    обжалования: на разбор у человека 14 дней (Правила §5.4), а снятая вещь тем же вечером
    уходит из списка живых — без этого режима вернуть её через день было бы физически нечем.

    Поиск по номеру и по названию: партиями работает один человек, и он ищет либо «вот эту, из
    жалобы» (номер), либо «что-то про пуховики» (текст). ILIKE достаточно — на альфе счёт вещей
    идёт на сотни, а полнотекстовый индекс тут был бы преждевременным.

    Счётчики сделок и избранного берём подзапросами, а не отдельными раундтрипами: список
    открывается пачкой, и N+1 на каждую строку превратил бы страницу в секунды ожидания.
    """
    live_deals = (
        select(func.count())
        .select_from(Deal)
        .where(Deal.item_id == Item.id, Deal.status.in_(LIVE_DEAL_STATUSES))
        .scalar_subquery()
    )
    disputed = (
        select(func.count())
        .select_from(Deal)
        .where(Deal.item_id == Item.id, Deal.status == DealStatus.DISPUTED)
        .scalar_subquery()
    )
    giver_confirmed = (
        select(func.count())
        .select_from(Deal)
        .where(Deal.item_id == Item.id, Deal.status == DealStatus.GIVER_CONFIRMED)
        .scalar_subquery()
    )
    favorites = (
        select(func.count())
        .select_from(Favorite)
        .where(Favorite.item_id == Item.id)
        .scalar_subquery()
    )
    stmt = select(Item, Category.name, live_deals, disputed, giver_confirmed, favorites).join(
        Category, Category.id == Item.category_id
    )
    if taken_down:
        # Именно по МЕТКЕ, а не по одному статусу: REJECTED — это ещё и обычные отказы
        # автомодерации, у которых может не быть ни цены, ни состояния. Восстанавливать их
        # нельзя, и показывать в очереди обжалований тоже незачем.
        stmt = stmt.where(
            Item.status == ItemStatus.REJECTED,
            Item.moderation_meta["manual_takedown"].astext == "true",
        )
    else:
        stmt = stmt.where(Item.status.in_(LIVE_ITEM_STATUSES))
    if q:
        term = q.strip()
        if term.isdigit():
            stmt = stmt.where(Item.id == int(term))
        elif term:
            # `escape` обязателен: без него символы `%` и `_` из пользовательского ввода
            # становятся шаблоном, и поиск по «100%_хлопок» молча вернул бы половину ленты.
            pattern = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            stmt = stmt.where(Item.title.ilike(f"%{pattern}%", escape="\\"))
    stmt = stmt.order_by(Item.id.desc()).offset(offset).limit(limit)
    async with sm() as session:
        rows = (await session.execute(stmt)).all()
    return [
        LiveItemView(
            id=it.id,
            title=it.title,
            status=it.status,
            photos=list(it.photos or []),
            price_points=it.price_points,
            category_name=cat_name,
            owner_id=it.owner_id,
            created_at=it.created_at,
            activated_at=it.activated_at,
            live_deals=int(deals or 0),
            disputed=bool(disp),
            giver_confirmed=bool(gconf),
            favorites=int(favs or 0),
        )
        for it, cat_name, deals, disp, gconf, favs in rows
    ]


async def manual_approve(
    sm: async_sessionmaker[AsyncSession],
    *,
    item_id: int,
    moderator_id: int,
    condition: ItemCondition,
    category_id: int,
) -> tuple[int, dict[str, Any]]:
    """Moderator approves a NEEDS_REVIEW item: set condition + (possibly corrected) category,
    snapshot the price (D-02, same `compute_price_points`), → ACTIVE. Idempotent by status
    (FOR UPDATE re-check): a second call on an already-resolved item → 422. Returns the WS
    payload (owner notify) for the router to fan out."""
    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if item.status != ItemStatus.NEEDS_REVIEW:
            raise AppError("not_in_review", "Вещь уже обработана.", 422)
        category = await session.get(Category, category_id)
        if category is None:
            raise AppError("category_not_found", "Категория не найдена.", 422)
        item.category_id = category.id
        item.condition = condition
        apply_prices(item, compute_price_points(category.base_price_points, condition))  # D-150
        item.status = ItemStatus.ACTIVE
        item.rejected_reason = None
        # M5 (аудит ленты 2026-09-25): человек посмотрел вещь и вернул её — толпа с нуля.
        feed_ranking.reset_crowd(item, datetime.now(UTC))
        item.moderation_meta = {
            **(item.moderation_meta or {}),
            "manual_approve": True,
            "moderator_id": moderator_id,
            # Метку снятия гасим: человек вещь посмотрел и вернул в ленту сам. Оставь мы её —
            # каждая следующая пересдача этой вещи вечно падала бы в ручную очередь.
            "manual_takedown": False,
        }
        await write_item_features(session, item, source=SOURCE_MODERATION)  # Ф3, см. _apply_verdict
        # D-60: терминальный вердикт ручной очереди — вещь больше не «зависает» в review для
        # аналитики. Без actor-id в props (legal-gate): аудит модератора живёт в moderation_meta.
        analytics.emit(session, "item_moderated:active", item_id=item.id, props={"manual": True})
        payload = _moderated_payload(item)
        owner_id = item.owner_id
    return owner_id, payload


async def manual_reject(
    sm: async_sessionmaker[AsyncSession],
    *,
    item_id: int,
    moderator_id: int,
    reason: RejectionReason,
) -> tuple[int, dict[str, Any]]:
    """Moderator rejects a NEEDS_REVIEW item → REJECTED with an enumerated reason. No ledger
    write (the item never priced, never held). Idempotent by status. Returns the WS payload."""
    async with sm() as session, session.begin():
        item = await session.get(Item, item_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Вещь не найдена.", 404)
        if item.status != ItemStatus.NEEDS_REVIEW:
            raise AppError("not_in_review", "Вещь уже обработана.", 422)
        item.status = ItemStatus.REJECTED
        item.rejected_reason = REASON_TEXT[reason]
        item.moderation_meta = {
            **(item.moderation_meta or {}),
            "manual_reject": True,
            "moderator_id": moderator_id,
            # Ключ именно `reason_code`. Раньше здесь стояло `reason`, и это молча ломало
            # ВЕСЬ разбор ручного реджекта на мобиле: и `_moderated_payload`, и `_to_read`
            # читают `reason_code`, поэтому у вещи, отклонённой человеком, карточка теряла
            # свою ветку (подсказки по съёмке, чипы «какую вещь отдаёшь», смена категории) и
            # сваливалась в дефолтное «Исправить и отправить снова». Ошибка невидима с обеих
            # сторон: в базе поле есть, на клиенте просто пусто.
            "reason_code": reason.value,
        }
        # D-60: терминальный вердикт ручной очереди (см. manual_approve). reason_code не ПД.
        analytics.emit(
            session,
            "item_moderated:rejected",
            item_id=item.id,
            props={"manual": True, "reason_code": reason.value},
        )
        payload = _moderated_payload(item)
        owner_id = item.owner_id
    return owner_id, payload
