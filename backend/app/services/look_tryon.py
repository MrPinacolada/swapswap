"""Look try-on (D-66 §4.1, variant A — chained fashn calls). PURE planning/quota logic.

Решения эконом-гейта (2026-07-20) + owner 2026-07-24, зафиксированы в wardrobe.md §4.1:
- Единица списания — ЛУК (не вызов). 1 бесплатная примерка образа (env WARDROBE_TRYON_FREE_LOOKS).
- Кап цепочки — 4 надеваемые вещи (env WARDROBE_TRYON_CHAIN_MAX_GARMENTS, дефолт в config.py):
  верх+низ+верхняя одежда+обувь. Пятая вещь слоистого образа (D-98) режется.
- Порядок проходов — от тела наружу: BOTTOM → TOP/DRESS → OUTERWEAR → FOOTWEAR.
- Обувь В ЦЕПОЧКЕ (owner 2026-07-24, Try-On Max умеет shoes); сумки/аксессуары в fashn
  по-прежнему не уходят.
- COGS: шаг цепочки = отдельный платный вызов fashn, ~12 ₽ на balanced/1k → самый длинный лук
  при капе 4 стоит ~48 ₽. История капа: 2 → 3 (2026-07-24, ради обуви, тогда ~36 ₽) → 4
  (owner 2026-08-26, ради верхней одежды, D-122). Карточки образа дня рисуются на готовой
  фигуре в режиме fast (`tryon_generation_mode_preset`) — там шаг вдвое дешевле.
- Промо: бесплатно N дней ТОЛЬКО юзерам, зарегистрированным после порога; промо-примерки
  счётчик wardrobe_tryon_used НЕ инкрементят.
- Списание: ТОЛЬКО за полностью успешную цепочку; частичный результат — бесплатно (шаг упал →
  не списывается, показываем частичный кадр + ретрай).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.config import Settings
from app.models.enums import LookSlot
from app.models.wardrobe_item import WardrobeItem
from app.services import wardrobe_service

# Слоты, которые надеваются на тело (порядок = порядок проходов цепочки, от тела наружу; обувь —
# последним шагом поверх готового аутфита). BAG/ACCESSORY не примеряются.
# D-98: DRESS стоит ПОСЛЕ TOP/BOTTOM — с отменой взаимоисключения платье может ехать поверх
# водолазки и юбки, а `model_image` шага N — это output шага N-1: примерь платье раньше верха,
# и верх лёг бы поверх платья. Раньше их порядок был безразличен (слоты исключали друг друга).
_CHAIN_ORDER: tuple[LookSlot, ...] = (
    LookSlot.BOTTOM,
    LookSlot.TOP,
    LookSlot.DRESS,
    LookSlot.OUTERWEAR,
    LookSlot.FOOTWEAR,
)

# Слот → категория fashn (Max игнорирует — product_image + автодетект; для v1.6 обязателен).
# FOOTWEAR = "auto": у v1.6 нет enum-значения для обуви — на откате в v1.6 обувь сядет как повезёт.
_SLOT_FASHN_CATEGORY: dict[LookSlot, str] = {
    LookSlot.BOTTOM: "bottoms",
    LookSlot.TOP: "tops",
    LookSlot.DRESS: "one-pieces",
    LookSlot.OUTERWEAR: "tops",
    LookSlot.FOOTWEAR: "auto",
}


@dataclass(frozen=True)
class PlanStep:
    wardrobe_item_id: int
    slot: LookSlot
    fashn_category: str
    garment_key: str  # cutout-если-DONE, иначе оригинал (лучше посадка, §4.1)


def build_plan(members: list[tuple[LookSlot, WardrobeItem]]) -> list[PlanStep]:
    """Wearable-шаги цепочки в порядке «от тела наружу» (_CHAIN_ORDER). D-98: платье больше не
    исключает верх/низ — слоистый образ даёт до 5 надеваемых шагов при капе в 4, пятый режет
    вызывающий (`api/wardrobe`: обрезка на образе дня, 422 на ручной примерке)."""
    steps: list[PlanStep] = []
    for slot in _CHAIN_ORDER:
        for member_slot, wi in members:
            if member_slot == slot:
                steps.append(
                    PlanStep(
                        wardrobe_item_id=wi.id,
                        slot=slot,
                        fashn_category=_SLOT_FASHN_CATEGORY[slot],
                        garment_key=wardrobe_service.display_key(wi),
                    )
                )
    # Обувь без одежды — не «образ»: UI прячет пилюлю, но авторитетен бэк (tester LOW-2) —
    # прямой POST на footwear-only лук получает 422 nothing_wearable, а не платную цепочку.
    if steps and all(s.slot is LookSlot.FOOTWEAR for s in steps):
        return []
    return steps


def inflight_key(user_id: int) -> str:
    """Valkey-ключ «у юзера уже идёт цепочка» — одна живая примерка на юзера (security HIGH:
    закрывает конкурентный обход квоты и безлимит промо-запусков). Ставит эндпоинт (SET NX EX),
    снимает воркер в finally; TTL — страховка на жёсткую смерть воркера."""
    return f"look_tryon:inflight:{user_id}"


def promo_active(settings: Settings, *, user_created_at: datetime, now: datetime) -> bool:
    """Промо-окно: включено, юзер зарегистрирован ПОСЛЕ порога, и с регистрации прошло меньше
    promo_days. Кривая дата порога в env → промо тихо выключено (не роняем запрос)."""
    if not settings.wardrobe_tryon_promo_enabled or not settings.wardrobe_tryon_promo_new_after:
        return False
    try:
        threshold = datetime.fromisoformat(settings.wardrobe_tryon_promo_new_after)
    except ValueError:
        return False
    if threshold.tzinfo is None:
        threshold = threshold.replace(tzinfo=UTC)
    if user_created_at < threshold:
        return False
    return now < user_created_at + timedelta(days=settings.wardrobe_tryon_promo_days)


def quota_exceeded(settings: Settings, *, used: int, promo: bool) -> bool:
    """Pre-flight ДО первого foreign-вызова (429 → ноль потраченных кредитов)."""
    if promo:
        return False
    return used >= settings.wardrobe_tryon_free_looks
