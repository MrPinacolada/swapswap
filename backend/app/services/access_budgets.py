"""«Деньги» → вкладка «Бюджеты» (SWAP 2.0, волна 7, `27-wave7-spec.md` 4.3).

Сколько тарифы реально тратят против того, что в них заложено (`entitlements.LIMITS`): окупается
ли Basic за 399 ₽ и Pro за 699 ₽. Агрегат без ПД — разбивки по людям нет.

Источник — `feature_usage` (тариф, период, часть бюджета, кредиты, расход). «Упёрлась» — за период
потратила всю часть в кредитах (у платных тарифов для частей с потолком: образ, новые вещи,
примерки) или получила отказ по лимиту в этом месяце (`feature_quota_hits`, любой тариф). Доля —
от людей с тратами на эту часть.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Final

from sqlalchemy import BigInteger, cast, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.feature_quota_hit import FeatureQuotaHit
from app.models.feature_usage import FeatureUsage
from app.services import access, entitlements, money_monthly

PLANS: Final = ("free", "basic", "pro")
PARTS: Final = ("look", "new_item", "tryon", "tryon_sign", "video", "stylist", "mood")
#: Части с потолком в кредитах на период у платных тарифов.
CAPPED_PARTS: Final = ("look", "new_item", "tryon")
#: Часть бюджета ← отказы по лимиту в `feature_quota_hits` (дневной кап или пустой кошелёк).
QUOTA_PARTS: Final[dict[str, tuple[str, ...]]] = {
    "look": ("daily_look",),
    "new_item": ("wardrobe_add", "wardrobe_add_feed", "wardrobe_add_shop"),
    "tryon": ("tryon_feed", "tryon_look_day", "tryon_look_credits"),
}


@dataclass(frozen=True)
class PartBudget:
    part: str
    people: int
    credits: int
    avg_used_pct: float | None  # средняя доля потраченного от потолка, если потолок есть
    capped_pct: float | None  # доля людей, потративших всю часть или упёршихся в отказ
    cost_rub: float


@dataclass(frozen=True)
class PlanBudget:
    plan: str
    people: int
    price_rub: int | None
    cost_per_person_rub: float
    margin_rub: float | None  # цена минус расход на человека, до налога и комиссии
    parts: list[PartBudget]


def _cap(plan: str, part: str) -> int | None:
    if plan == "free" or part not in CAPPED_PARTS:
        return None
    limits = entitlements.LIMITS[plan]
    return {
        "look": limits.look_credits,
        "new_item": limits.new_item_credits,
        "tryon": limits.tryon_credits,
    }[part]


async def report(
    session: AsyncSession, s: Settings, month: str, usd_rub: float
) -> list[PlanBudget]:
    start, end = money_monthly.month_bounds_utc(month)
    micro = func.coalesce(
        FeatureUsage.cost_usd_micro,
        # Вызовы fashn без `cost_usd_micro` — кредиты по тарифу, как в «Фичах» и в расчёте возврата.
        cast(FeatureUsage.credits, BigInteger)
        * literal(int(s.cost_fashn_credit_usd * 1_000_000), BigInteger),
    )
    rows = (
        await session.execute(
            select(
                FeatureUsage.plan,
                FeatureUsage.part,
                FeatureUsage.user_id,
                FeatureUsage.period_key,
                func.coalesce(func.sum(FeatureUsage.credits), 0),
                func.coalesce(func.sum(micro), 0),
            )
            .where(
                FeatureUsage.created_at >= start,
                FeatureUsage.created_at < end,
                FeatureUsage.user_id.is_not(None),
                FeatureUsage.plan.in_(PLANS),
                FeatureUsage.part.in_(PARTS),
            )
            .group_by(
                FeatureUsage.plan, FeatureUsage.part, FeatureUsage.user_id, FeatureUsage.period_key
            )
        )
    ).all()
    hits = (
        await session.execute(
            select(FeatureQuotaHit.user_id, FeatureQuotaHit.feature)
            .where(func.to_char(FeatureQuotaHit.hit_on, "YYYY-MM") == month)
            .distinct()
        )
    ).all()
    hit_users: dict[str, set[int]] = defaultdict(set)
    for uid, feature in hits:
        for part, features in QUOTA_PARTS.items():
            if feature in features:
                hit_users[part].add(int(uid))
    # (тариф, часть) → по людям-периодам: кредиты и расход.
    per: dict[tuple[str, str], list[tuple[int, int, int]]] = defaultdict(list)
    plan_people: dict[str, set[int]] = defaultdict(set)
    plan_micro: dict[str, int] = defaultdict(int)
    for plan, part, uid, _period, credits, cost in rows:
        per[(str(plan), str(part))].append((int(uid), int(credits), int(cost)))
        plan_people[str(plan)].add(int(uid))
        plan_micro[str(plan)] += int(cost)

    def rub(m: int) -> float:
        return round(m / 1_000_000 * usd_rub, 2)

    out: list[PlanBudget] = []
    for plan in PLANS:
        parts: list[PartBudget] = []
        for part in PARTS:
            lines = per.get((plan, part), [])
            if not lines:
                continue
            cap = _cap(plan, part)
            used = [c for _, c, _ in lines]
            who = {u for u, _, _ in lines}
            capped = {u for u, c, _ in lines if cap and c >= cap} | (who & hit_users[part])
            parts.append(
                PartBudget(
                    part=part,
                    people=len(who),
                    credits=sum(used),
                    avg_used_pct=(
                        round(100 * sum(min(c, cap) for c in used) / (cap * len(used)), 1)
                        if cap
                        else None
                    ),
                    capped_pct=(
                        round(100 * len(capped) / len(who), 1)
                        if cap or part in QUOTA_PARTS
                        else None
                    ),
                    cost_rub=rub(sum(m for _, _, m in lines)),
                )
            )
        people = len(plan_people.get(plan, set()))
        per_person = rub(plan_micro.get(plan, 0)) / people if people else 0.0
        price = access.PLAN_PRICE_RUB.get(plan) if plan != "free" else None
        out.append(
            PlanBudget(
                plan=plan,
                people=people,
                price_rub=price,
                cost_per_person_rub=round(per_person, 2),
                margin_rub=round(price - per_person, 2) if price is not None and people else None,
                parts=parts,
            )
        )
    return out
