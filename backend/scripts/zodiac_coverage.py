"""Сухой прогон рубрики знаков (D-184, спека tg-autopost §18.8, гейт этапа 0): по N образов на знак
подборщиком по правилам, без LLM и без записи в базу.

Что делает: для каждого знака берёт тот же пул, что генератор (`_look_pool` + добор под знак,
исключения знака, скор), и собирает N образов подряд с карантином: вещи уже собранных образов
выпадают из пула, как вещи постов последних 14 дней. Печатает состав, hero и итог: отличаются ли
образы не меньше чем на 3 вещи и не повторяется ли hero. Плюс покрытие как на вкладке «Звёзды».

    cd backend && DATABASE_URL=postgresql+asyncpg://bob@localhost:5432/swap \\
        uv run python scripts/zodiac_coverage.py [--signs scorpio,leo] [--looks 5] [--json]

Креды — те же переменные окружения, что у бэкенда. Погода — из кэша/провайдера по настройкам
(стаб без ключа), Valkey нужен только ей.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings  # noqa: E402
from app.core.db import SessionFactory  # noqa: E402
from app.core.redis import redis  # noqa: E402
from app.models.shop import ShopProduct  # noqa: E402
from app.services.autopost import service, stylist, wording, zodiac  # noqa: E402
from app.services.storage import make_storage  # noqa: E402
from app.services.weather import make_weather_provider  # noqa: E402
from app.services.weather_score import conditions_from  # noqa: E402
from app.shop.registry import parse_disabled  # noqa: E402

#: Образы считаются разными, если отличаются хотя бы столькими вещами (§18.8).
MIN_DIFF = 3


class _Scene:
    """Подставной шаблон креатива: холст без раскладок, число вещей 4 → 3 → 2 (`SCENE_COUNTS`)."""

    layouts: list[int] = []


def _label(prod: ShopProduct, score: float) -> str:
    return f"{wording.product_word(prod.title, prod.category_key)}#{prod.id}({score:.2f})"


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    s = get_settings()
    deps = service.Deps(redis=redis, storage=make_storage(s), weather=make_weather_provider(s))
    wanted = [x.strip() for x in (args.signs or "").split(",") if x.strip()]
    signs = [p for p in zodiac.profiles() if not wanted or p.key in wanted]
    report: dict[str, Any] = {}
    async with SessionFactory() as session:
        now = service._now()
        temps, snaps, _conds = await service._weather3(deps, s)
        cond = conditions_from(service._avg_snapshot(snaps)) if snaps else None
        excluded = parse_disabled(s.autopost_excluded_connectors)
        coverage = await service.zodiac_coverage(session, deps, s, now=now)
        base_pool, base_boxed = await service._look_pool(session, now, excluded_connectors=excluded)
        for prof in signs:
            pool: service.Pool = dict(base_pool)
            boxed = set(base_boxed)
            await service._zodiac_pool_extra(
                session, now, pool, boxed, prof, cond, excluded_connectors=excluded
            )
            features, _names = await stylist.load_context(session, pool)
            dropped = zodiac.apply_exclusions(
                {pid: g for pid, (_p, g) in pool.items()}, features, prof
            )
            for pid in dropped:
                pool.pop(pid, None)
                boxed.discard(pid)
            scores = {pid: zodiac.score(features.get(pid), prof) for pid in pool}

            def has_hero(
                members: service.LookMembersList, *, sc: dict[int, float] = scores
            ) -> bool:
                return any(zodiac.is_strong(sc.get(int(p.id), 0.0)) for _s, p in members)

            looks: list[dict[str, Any]] = []
            used: set[int] = set()
            for i in range(args.looks):
                left = {pid: v for pid, v in pool.items() if pid not in used}
                rules = (
                    service.compose_by_rules(
                        service.zodiac_top_half(left, scores),
                        boxed,
                        [_Scene()],  # type: ignore[list-item]
                        cond,
                        seed=now.date().toordinal() * 13 + prof.index + i,
                        accept=has_hero,
                    )
                    if cond is not None
                    else None
                )
                if rules is None:
                    looks.append({"ok": False})
                    break
                ids = [int(p.id) for _s, p in rules.members]
                hero = service._best_member(rules.members, scores)
                used.update(ids)
                looks.append(
                    {
                        "ok": True,
                        "ids": ids,
                        "hero": hero,
                        "items": [
                            f"{slot.value}:{_label(p, scores.get(int(p.id), 0.0))}"
                            for slot, p in rules.members
                        ],
                    }
                )
            good = [lk for lk in looks if lk.get("ok")]
            distinct = all(
                len(set(a["ids"]) - set(b["ids"])) >= MIN_DIFF
                for i, a in enumerate(good)
                for b in good[i + 1 :]
            )
            heroes = [lk["hero"] for lk in good]
            report[prof.key] = {
                "name": prof.name,
                "pool": len(pool),
                "dropped": len(dropped),
                "strong": sum(1 for v in scores.values() if zodiac.is_strong(v)),
                "coverage": coverage.get(prof.key),
                "looks": looks,
                "looks_ok": len(good),
                "distinct": distinct,
                "hero_unique": len(heroes) == len(set(heroes)),
            }
    report["_weather"] = {"temps": temps, "has_weather": bool(snaps)}
    return report


def _print(report: dict[str, Any]) -> None:
    weather = report.pop("_weather", {})
    print(f"погода: {weather}")
    for key, r in report.items():
        cov = r["coverage"] or {}
        print(
            f"\n{r['name']} ({key}): пул {r['pool']}, снято по avoid {r['dropped']}, сильных "
            f"{r['strong']}, покрытие {cov.get('verdict')} {cov.get('notes')}"
        )
        for i, lk in enumerate(r["looks"], 1):
            if not lk.get("ok"):
                print(f"  {i}. не собрался")
                continue
            print(f"  {i}. hero #{lk['hero']}: " + ", ".join(lk["items"]))
        verdict = "ok" if r["looks_ok"] and r["distinct"] and r["hero_unique"] else "ПРОБЛЕМА"
        print(
            f"  итог: образов {r['looks_ok']}, разные ≥{MIN_DIFF} вещами: {r['distinct']}, "
            f"hero не повторяется: {r['hero_unique']} → {verdict}"
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Сухой прогон образов по знакам (без LLM).")
    ap.add_argument("--signs", help="ключи знаков через запятую; пусто — все 12")
    ap.add_argument("--looks", type=int, default=5, help="образов на знак (по умолчанию 5)")
    ap.add_argument("--json", action="store_true", help="печатать JSON вместо таблицы")
    args = ap.parse_args(argv)
    report = asyncio.run(_run(args))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        _print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
