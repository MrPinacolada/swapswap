"""Симуляция ленты Shop на 50 синтетических людях (владелец 28.09): командная строка.

    cd backend
    # 1. база симуляции из выгрузки прода (app/scripts/shop_catalog_export.py)
    uv run python -m scripts.feed_sim.run catalog ~/Downloads/shop-catalog-….tar.gz
    # 2. персоны на ревью (таблица)
    uv run python -m scripts.feed_sim.run personas
    # 3. прогон: по сиду на процесс, каждый на своей копии базы
    uv run python -m scripts.feed_sim.run run --seeds 3
    # 4. отчёт (HTML) по последнему прогону
    uv run python -m scripts.feed_sim.run report

Рабочая папка — `tmp-feed-sim/` в корне репо (в .gitignore): манифест и настройки выгрузки,
JSON прогонов, отчёт. Базы: `swap_sim` — чистый каталог (шаблон), `swap_sim_s{N}` — копия на
прогон сида, удаляется после него (`--keep` — оставить для разбора).

`--preset dev` — флаги дев-бэка вместо прод-настроек выгрузки (для прогона на дев-каталоге, где
выгрузка сделана без прод-окружения). `--arm v1` — вся взрослая лента на формуле волны A
(холдаут): сравнение «живой профиль против прежнего вкуса».
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path

import asyncpg

from . import catalog as cat
from .personas import by_id

BACKEND = Path(__file__).resolve().parents[2]
WORKDIR = BACKEND.parent / "tmp-feed-sim"
PG = "postgresql+asyncpg://bob@localhost:5432"
TEMPLATE = "swap_sim"


async def _clone(name: str, template: str = TEMPLATE) -> None:
    admin, _ = cat._admin_dsn(f"{PG}/{TEMPLATE}")
    conn = await asyncpg.connect(admin)
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
        # Копия шаблона падает, пока шаблон клонирует соседний слот («source database is being
        # accessed»): это секунда, повторяем.
        for attempt in range(30):
            try:
                await conn.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
                break
            except asyncpg.ObjectInUseError:
                if attempt == 29:
                    raise
                await asyncio.sleep(1.0)
    finally:
        await conn.close()


# Подмножества каталога (владелец 28.09): «прогнать замеры только на товарах с признаками
# Sonnet — так мы явно понимаем, что с алгоритмом сейчас, признаки доедут рано или поздно».
SUBSETS: dict[str, str] = {
    "sonnet": (
        "DELETE FROM shop_products p WHERE NOT EXISTS (SELECT 1 FROM shop_product_features f "
        "WHERE f.product_id = p.id AND f.source = 'sonnet')"
    ),
}


async def _subset(kind: str) -> dict[str, int]:
    name = f"{TEMPLATE}_{kind}"
    await _clone(name)
    conn = await asyncpg.connect(cat.raw_dsn(f"{PG}/{name}"))
    try:
        await conn.execute(SUBSETS[kind])
        rows = await conn.fetch(
            "SELECT s.name, count(p.id) AS n FROM shop_stores s LEFT JOIN shop_products p "
            "ON p.store_id = s.id AND p.status = 'ACTIVE' GROUP BY s.name ORDER BY n DESC"
        )
    finally:
        await conn.close()
    return {str(r["name"]): int(r["n"]) for r in rows}


def cmd_subset(args: argparse.Namespace) -> None:
    res = asyncio.run(_subset(args.kind))
    print(json.dumps({"template": f"{TEMPLATE}_{args.kind}", "active": res}, ensure_ascii=False))  # noqa: T201


async def _drop(name: str) -> None:
    admin, _ = cat._admin_dsn(f"{PG}/{TEMPLATE}")
    conn = await asyncpg.connect(admin)
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
    finally:
        await conn.close()


def cmd_catalog(args: argparse.Namespace) -> None:
    res = asyncio.run(cat.load_archive(args.archive, url=f"{PG}/{TEMPLATE}", workdir=WORKDIR))
    print(json.dumps(res, ensure_ascii=False, indent=2))  # noqa: T201


def cmd_personas(args: argparse.Namespace) -> None:
    for p in by_id(args.personas):
        t = p.taste
        prefs = "; ".join(
            f"{axis}: " + ", ".join(f"{v} {w:+g}" for v, w in vals.items())
            for axis, vals in t.prefs.items()
            if vals
        )
        budget = f"{t.price_lo or 0}–{t.price_hi or '∞'} (max {t.price_max or '∞'})"
        extra = []
        if p.drift is not None:
            extra.append(f"дрейф с {p.drift_from}-й сессии")
        if p.filter_sizes:
            extra.append("размеры в фильтре")
        if p.filter_price_max:
            extra.append(f"потолок {p.filter_price_max} в фильтре")
        print(  # noqa: T201
            f"{p.id} | {p.name} | {p.city} | {p.position} | {p.about} | {budget} | "
            f"{','.join(p.sizes) or '—'} | сердец {p.like_rate:.0%} | {prefs or 'вкуса нет'}"
            + (f" | {'; '.join(extra)}" if extra else "")
        )


def cmd_run(args: argparse.Namespace) -> None:
    # Один прогон на слот: у сидов слота общий номер базы Valkey, и каждый сид чистит её на старте —
    # второй прогон в том же слоте молча портит первому множества отданного и кэши (случилось
    # 28.09). Разные слоты (`--slot 0…3`) — свои базы и свой номер Valkey, их можно гнать рядом.
    WORKDIR.mkdir(parents=True, exist_ok=True)
    slot = args.slot
    lock_name = "run.lock" if slot == 0 else f"run-{slot}.lock"
    lock = (WORKDIR / lock_name).open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit(f"в слоте {slot} прогон уже идёт (tmp-feed-sim/{lock_name})") from None
    # Свободные номера Valkey на дев-машине (0–2, 4, 11 — дев-бэк и воркеры, 15 — тесты).
    redis_url = f"redis://localhost:6379/{(12, 13, 14, 10)[slot]}"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = WORKDIR / "runs" / f"{stamp}-{args.arm}{'-' + args.tag if args.tag else ''}"
    out_dir.mkdir(parents=True, exist_ok=True)
    settings = WORKDIR / "settings.json"
    for seed in range(args.seeds):
        db = f"swap_sim_s{seed}" if slot == 0 else f"swap_sim_k{slot}_s{seed}"
        asyncio.run(_clone(db, args.template))
        cmd = [
            sys.executable,
            "-m",
            "scripts.feed_sim.harness",
            "--db",
            f"{PG}/{db}",
            "--redis",
            redis_url,
            "--seed",
            str(seed),
            "--arm",
            args.arm,
            "--preset",
            args.preset,
            "--out",
            str(out_dir / f"seed{seed}.json"),
        ]
        if settings.exists():
            cmd += ["--settings", str(settings)]
        if args.personas:
            cmd += ["--personas", args.personas]
        for pair in args.set or []:
            cmd += ["--set", pair]
        cmd += ["--onboarding", args.onboarding, "--mood", args.mood, "--signs", args.signs]
        print(f"сид {seed}: {db}", file=sys.stderr)  # noqa: T201
        try:
            subprocess.run(cmd, cwd=BACKEND, check=True)  # noqa: S603 — фиксированная команда
        finally:
            if not args.keep:
                asyncio.run(_drop(db))
    (WORKDIR / "runs" / ("latest" if slot == 0 else f"latest-{slot}")).write_text(str(out_dir))
    print(out_dir)  # noqa: T201


def cmd_report(args: argparse.Namespace) -> None:
    from . import report

    run_dir = Path(args.run) if args.run else Path((WORKDIR / "runs" / "latest").read_text())
    findings = (
        [x.strip() for x in Path(args.findings).read_text().splitlines() if x.strip()]
        if args.findings
        else []
    )
    levers = [(label, Path(d)) for label, _, d in (x.partition("=") for x in (args.lever or []))]
    path = report.build(
        run_dir,
        compare=Path(args.compare) if args.compare else None,
        findings=findings,
        levers=levers,
        ceiling=args.ceiling,
    )
    print(path)  # noqa: T201


def cmd_compare(args: argparse.Namespace) -> None:
    from . import report

    print(report.compare_runs([Path(d) for d in args.runs]))  # noqa: T201


def main() -> None:
    ap = argparse.ArgumentParser(description="Симуляция ленты Shop")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("catalog", help="база swap_sim из выгрузки каталога")
    c.add_argument("archive", type=Path)
    c.set_defaults(fn=cmd_catalog)
    p = sub.add_parser("personas", help="таблица персон")
    p.add_argument("--personas")
    p.set_defaults(fn=cmd_personas)
    r = sub.add_parser("run", help="прогон")
    r.add_argument("--seeds", type=int, default=3)
    r.add_argument("--arm", choices=("v2", "v1"), default="v2")
    r.add_argument("--preset", choices=("prod", "dev"), default="prod")
    r.add_argument("--personas", help="N01,K02 или буквы архетипов: N,K")
    r.add_argument("--keep", action="store_true", help="не удалять базы сидов")
    r.add_argument(
        "--set", action="append", help="эксперимент: настройка=значение поверх прод-настроек"
    )
    r.add_argument("--tag", help="метка папки прогона (например, d163)")
    r.add_argument("--template", default=TEMPLATE, help="шаблон каталога (swap_sim_sonnet …)")
    r.add_argument(
        "--onboarding",
        choices=("none", "slider", "slider-random", "pairs"),
        default="none",
        help="старт по образам до первой сессии",
    )
    r.add_argument(
        "--mood", choices=("none", "all"), default="none", help="мудборд взрослых до первой сессии"
    )
    r.add_argument(
        "--signs", choices=("none", "random"), default="none", help="знак взрослых персон (шум)"
    )
    r.add_argument(
        "--slot",
        type=int,
        default=0,
        choices=range(4),
        help="параллельный слот: своя база и свой номер Valkey",
    )
    r.set_defaults(fn=cmd_run)
    rep = sub.add_parser("report", help="HTML-отчёт")
    rep.add_argument("--run", help="папка прогона (по умолчанию последний)")
    rep.add_argument("--compare", help="папка второго прогона (например, плечо v1)")
    rep.add_argument("--findings", help="файл с находками, по строке на пункт (HTML можно)")
    rep.add_argument("--lever", action="append", help="строка таблицы рычагов: подпись=папка")
    rep.add_argument("--ceiling", type=float, help="потолок «идеальный ученик», из 10")
    rep.set_defaults(fn=cmd_report)
    sb = sub.add_parser("subset", help="шаблон-подмножество каталога (sonnet)")
    sb.add_argument("kind", choices=sorted(SUBSETS))
    sb.set_defaults(fn=cmd_subset)
    cmp_ = sub.add_parser("compare", help="три числа по нескольким прогонам")
    cmp_.add_argument("runs", nargs="+")
    cmp_.set_defaults(fn=cmd_compare)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
