"""Заливка шаблонов креативов автопостинга (D-175/D-176, спека tg-autopost §3.2).

Берёт пары `assets/autopost/<key>.png` + `<key>.json`, проверяет JSON (известные ключи текстов и
шрифтов, слоты внутри холста, `credit` у образа), кладёт PNG в публичный бакет
`tgpost/templates/<key>.png` и вставляет строку `autopost_creative_templates`.

Шаблоны НЕИЗМЕНЯЕМЫ:
- тот же файл повторно — ничего не делает;
- тот же `key` с другим содержимым (PNG или JSON) — ошибка: новый дизайн = новый `key`;
- выключить шаблон — флагом `is_active` (миграцией или `--deactivate <key>`), не из CRM.

Временные шаблоны (`tmp-*`) по умолчанию пропускаются — они для дева, пока нет дизайнов
владельца. Залить их: `--include-temporary`.

Кредов не спрашивает: те же переменные окружения, что у бэкенда (`DATABASE_URL`, `S3_*`).

    cd backend && STORAGE_BACKEND=s3 .venv/bin/python scripts/upload_autopost_creatives.py
    cd backend && .venv/bin/python scripts/upload_autopost_creatives.py look-scene zodiac-scene
    cd backend && .venv/bin/python scripts/upload_autopost_creatives.py --check   # без заливки
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from app.models.autopost import AutopostCreativeTemplate  # noqa: E402
from app.models.enums import AutopostKind  # noqa: E402
from app.services.autopost.geometry import (  # noqa: E402
    CANVAS,
    CREATIVES_DIR,
    GeometryError,
    layout_counts,
    valid_key,
    validate,
)
from app.services.storage import StorageProvider  # noqa: E402

TEMP_PREFIX = "tmp-"


@dataclass(frozen=True)
class Creative:
    key: str
    kind: AutopostKind
    png: bytes
    geometry: dict[str, Any]
    sha256: str

    @property
    def png_key(self) -> str:
        return f"tgpost/templates/{self.key}.png"


class UploadError(RuntimeError):
    pass


def digest(png: bytes, geometry: dict[str, Any]) -> str:
    """sha256 подложки и канонического JSON вместе: поменяли любое — это другой шаблон."""
    h = hashlib.sha256()
    h.update(png)
    h.update(json.dumps(geometry, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()


def load(directory: Path, key: str) -> Creative:
    if not valid_key(key):
        raise UploadError(f"{key}: ключ — строчные латиница, цифры и дефис")
    png_path, json_path = directory / f"{key}.png", directory / f"{key}.json"
    if not png_path.is_file() or not json_path.is_file():
        raise UploadError(f"{key}: нужны оба файла, {png_path.name} и {json_path.name}")
    png = png_path.read_bytes()
    try:
        with Image.open(png_path) as im:
            if im.size != CANVAS:
                raise UploadError(f"{key}: подложка {im.size}, нужна {CANVAS}")
    except UploadError:
        raise
    except Exception as e:  # noqa: BLE001
        raise UploadError(f"{key}: PNG не читается ({type(e).__name__})") from e
    try:
        geometry = json.loads(json_path.read_text(encoding="utf-8"))
        kind = validate(geometry)
    except (ValueError, GeometryError) as e:
        raise UploadError(f"{key}: {e}") from e
    return Creative(key=key, kind=kind, png=png, geometry=geometry, sha256=digest(png, geometry))


def discover(directory: Path, *, include_temporary: bool) -> list[str]:
    keys = sorted(p.stem for p in directory.glob("*.png") if not p.name.endswith(".mask.png"))
    return [k for k in keys if include_temporary or not k.startswith(TEMP_PREFIX)]


async def upload(
    sm: async_sessionmaker[AsyncSession], storage: StorageProvider, c: Creative
) -> str:
    """`created` / `unchanged`; другое содержимое под тем же ключом — `UploadError`."""
    async with sm() as session, session.begin():
        row = await session.scalar(
            select(AutopostCreativeTemplate)
            .where(AutopostCreativeTemplate.key == c.key)
            .with_for_update()
        )
        if row is not None:
            if row.sha256 != c.sha256:
                raise UploadError(
                    f"{c.key}: шаблон уже залит с другим содержимым. Шаблоны неизменяемы — "
                    "сохрани новый дизайн под новым ключом (например, look-scene-v2)."
                )
            return "unchanged"
        await storage.put(c.png_key, c.png, "image/png")
        session.add(
            AutopostCreativeTemplate(
                kind=c.kind.value,
                key=c.key,
                png_key=c.png_key,
                geometry=c.geometry,
                layouts=layout_counts(c.geometry),
                sha256=c.sha256,
                is_active=True,
            )
        )
    return "created"


async def deactivate(sm: async_sessionmaker[AsyncSession], key: str) -> bool:
    async with sm() as session, session.begin():
        row = await session.scalar(
            select(AutopostCreativeTemplate).where(AutopostCreativeTemplate.key == key)
        )
        if row is None:
            return False
        row.is_active = False
    return True


async def _main(args: argparse.Namespace) -> int:
    directory: Path = args.dir
    if args.deactivate:
        from app.core.db import SessionFactory

        ok = await deactivate(SessionFactory, args.deactivate)
        print(f"{args.deactivate}: {'выключен' if ok else 'не найден'}")
        return 0 if ok else 1
    keys = args.keys or discover(directory, include_temporary=args.include_temporary)
    if not keys:
        print("Нечего заливать: в папке нет пар <key>.png + <key>.json.")
        return 1
    creatives: list[Creative] = []
    failed = False
    for key in keys:
        try:
            creatives.append(load(directory, key))
            print(f"  ✓ {key}: проверка пройдена")
        except UploadError as e:
            print(f"  ✗ {e}")
            failed = True
    if failed or args.check:
        return 1 if failed else 0

    from app.core.config import get_settings
    from app.core.db import SessionFactory
    from app.services.storage import make_storage

    storage = make_storage(get_settings())
    for c in creatives:
        try:
            print(f"  → {c.key}: {await upload(SessionFactory, storage, c)}")
        except UploadError as e:
            print(f"  ✗ {e}")
            failed = True
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Заливка шаблонов креативов автопостинга.")
    ap.add_argument("keys", nargs="*", help="ключи шаблонов; пусто — все пары в папке")
    ap.add_argument("--dir", type=Path, default=CREATIVES_DIR)
    ap.add_argument("--check", action="store_true", help="только проверить JSON и PNG")
    ap.add_argument("--include-temporary", action="store_true", help="залить и tmp-* шаблоны")
    ap.add_argument("--deactivate", metavar="KEY", help="выключить шаблон (is_active = false)")
    return asyncio.run(_main(ap.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
