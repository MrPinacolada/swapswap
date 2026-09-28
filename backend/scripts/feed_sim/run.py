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


async def _clone(name: str) -> None:
    admin, _ = cat._admin_dsn(f"{PG}/{TEMPLATE}")
    conn = await asyncpg.connect(admin)
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
        await conn.execute(f'CREATE DATABASE "{name}" TEMPLATE "{TEMPLATE}"')
    finally:
        await conn.close()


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
    # Один прогон за раз: у всех сидов общий номер базы Valkey, и каждый сид чистит её на старте —
    # второй прогон рядом молча портит первому множества отданного и кэши (случилось 28.09).
    WORKDIR.mkdir(parents=True, exist_ok=True)
    lock = (WORKDIR / "run.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("прогон уже идёт (tmp-feed-sim/run.lock)") from None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = WORKDIR / "runs" / f"{stamp}-{args.arm}"
    out_dir.mkdir(parents=True, exist_ok=True)
    settings = WORKDIR / "settings.json"
    for seed in range(args.seeds):
        db = f"swap_sim_s{seed}"
        asyncio.run(_clone(db))
        cmd = [
            sys.executable,
            "-m",
            "scripts.feed_sim.harness",
            "--db",
            f"{PG}/{db}",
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
        print(f"сид {seed}: {db}", file=sys.stderr)  # noqa: T201
        try:
            subprocess.run(cmd, cwd=BACKEND, check=True)  # noqa: S603 — фиксированная команда
        finally:
            if not args.keep:
                asyncio.run(_drop(db))
    (WORKDIR / "runs" / "latest").write_text(str(out_dir))
    print(out_dir)  # noqa: T201


def cmd_report(args: argparse.Namespace) -> None:
    from . import report

    run_dir = Path(args.run) if args.run else Path((WORKDIR / "runs" / "latest").read_text())
    findings = (
        [x.strip() for x in Path(args.findings).read_text().splitlines() if x.strip()]
        if args.findings
        else []
    )
    path = report.build(
        run_dir, compare=Path(args.compare) if args.compare else None, findings=findings
    )
    print(path)  # noqa: T201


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
    r.set_defaults(fn=cmd_run)
    rep = sub.add_parser("report", help="HTML-отчёт")
    rep.add_argument("--run", help="папка прогона (по умолчанию последний)")
    rep.add_argument("--compare", help="папка второго прогона (например, плечо v1)")
    rep.add_argument("--findings", help="файл с находками, по строке на пункт (HTML можно)")
    rep.set_defaults(fn=cmd_report)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
