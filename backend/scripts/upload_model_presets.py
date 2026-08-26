#!/usr/bin/env python3
"""Заливка стока экрана «на ком примерять» в ПУБЛИЧНЫЙ бакет (§3.3).

Две партии, обе — сток одного и того же экрана, поэтому один скрипт и один запуск:

- **пять готовых фигур** размерного ряда → `models/<size>.jpg`;
- **пара «так / не так»** для инструкции «Как сфотографироваться» → `guide/model-photo-*.jpg`
  (owner 2026-08-25: не вшивать в бандл — картинки инструкции должны меняться без пересборки).

Зачем скрипт, а не «загрузи руками». Эти картинки — часть продукта: их видит каждый, кто
выбирает модель перед первым образом дня. Значит они должны попадать в любое окружение
одинаково и воспроизводимо, а не жить в чьей-то папке «Загрузки». Чистка ватермарки и сжатие
делаются ЗДЕСЬ же, от оригиналов, — иначе прод зависел бы от промежуточных файлов, которых у
следующего человека не будет.

**Кредов не спрашивает и не хранит.** Читает те же переменные окружения, что и бэкенд, через
`make_storage(get_settings())` — то есть маршрутизацию по бакетам, endpoint и ключи берёт из
одного источника с приложением. Запускать с тем же набором env, с каким поднимается backend.

Исходники лежат в репозитории (`backend/assets/model-presets/`), поэтому путь указывать не нужно:

    # dev (MinIO)
    cd backend && STORAGE_BACKEND=s3 .venv/bin/python scripts/upload_model_presets.py

    # prod — те же переменные, что у бэкенда в Coolify
    STORAGE_BACKEND=s3 S3_ENDPOINT=... S3_ACCESS_KEY=... S3_SECRET_KEY=... \
        S3_PUBLIC_BUCKET=... S3_PUBLIC_URL_BASE=... python scripts/upload_model_presets.py

Путь аргументом принимается — на случай новой партии фигур прямо из папки генератора.

Идемпотентен: повторный запуск перезаписывает те же ключи. Ключи фиксированные
(`models/<size>.jpg`), а не UUID — на них ссылается пикер, и они обязаны переживать перезаливку.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings  # noqa: E402
from app.services.storage import make_storage  # noqa: E402

#: Размерный ряд. Порядок — порядок показа в пикере: человек выбирает, что ближе к себе.
SIZES: tuple[str, ...] = ("xs", "s", "m", "l", "xl")

#: Куда кладём. Префикс `models/` маршрутизируется в ПУБЛИЧНЫЙ бакет (см. `storage.py`): это наш
#: сток, одинаковый для всех, персональных данных в нём нет. Своё фото пользователя пойдёт в
#: приватный — там ПД, и туда этот скрипт не ходит вовсе.
KEY = "models/{size}.jpg"

#: Предел длинной стороны — тот же, до которого режет фото наш конвейер (`image_max_dimension`).
MAX_PX = 1200

#: Где лежат исходники по умолчанию. В репозитории, а не в чьих-то «Загрузках»: эти пять картинок
#: — часть продукта, их видит каждый, кто выбирает модель, и они обязаны быть у любого, кто
#: разворачивает окружение. Хранятся уже почищенными и сжатыми (~100 КБ вместо 5 МБ).
DEFAULT_SRC = Path(__file__).resolve().parent.parent / "assets" / "model-presets"

#: Пара из инструкции. Лежит уже почищенной: ватермарку с этих двух кадров сняли отдельно —
#: `_strip_watermark` рассчитан на ровный студийный фон фигур и на комнатных кадрах (плитка,
#: косяк двери) оставлял видимую полосу вместо знака.
GUIDE_SRC = Path(__file__).resolve().parent.parent / "assets" / "photo-guide"
GUIDE: tuple[tuple[str, str], ...] = (
    ("good.jpg", "guide/model-photo-good.jpg"),
    ("bad.jpg", "guide/model-photo-bad.jpg"),
)

#: Ватермарка генератора в правом нижнем углу оригиналов 1536×2720. Координаты с запасом вокруг
#: логотипа; фигура туда не достаёт (ступни по центру кадра). На уже почищенных файлах из
#: репозитория шаг не срабатывает — размер другой, см. `_strip_watermark`.
WATERMARK_BOX = (1195, 2595, 1536, 2705)
WATERMARK_SOURCE_SIZE = (1536, 2720)


def _strip_watermark(im: Image.Image) -> Image.Image:
    """Убрать ватермарку генератора, если кадр того самого размера.

    Способ: растянуть вправо столбец фона, взятый СЛЕВА от заплатки. В этом углу фон почти не
    меняется по горизонтали, зато меняется по вертикали — растяжка держит вертикальный градиент.
    Зеркальная заплатка с другого края давала видимый шов: студийный свет несимметричен.

    Кадр другого размера не трогаем: гадать, где там ватермарка, опаснее, чем оставить её —
    в первом случае мы молча портим картинку, во втором это видно глазами.
    """
    if im.size != WATERMARK_SOURCE_SIZE:
        return im
    x0, y0, x1, y1 = WATERMARK_BOX
    strip = im.crop((x0 - 6, y0, x0, y1)).resize((x1 - x0, y1 - y0), Image.Resampling.BILINEAR)
    im.paste(strip, (x0, y0))
    pad = 14
    around = (x0 - pad, y0 - pad, min(x1 + pad, im.width), min(y1 + pad, im.height))
    im.paste(im.crop(around).filter(ImageFilter.GaussianBlur(7)), around[:2])
    return im


def prepare(path: Path) -> tuple[bytes, tuple[int, int]]:
    from io import BytesIO

    im = Image.open(path).convert("RGB")
    im = _strip_watermark(im)
    im.thumbnail((MAX_PX, MAX_PX), Image.Resampling.LANCZOS)
    buf = BytesIO()
    im.save(buf, "JPEG", quality=92, optimize=True)
    return buf.getvalue(), im.size


def _locate(src_dir: Path) -> dict[str, Path]:
    """Исходники по размерам. Расширение не фиксируем: в репозитории лежат почищенные `.jpg`, из
    генератора приходят `.png`. Отдельная синхронная функция — линт справедливо не любит обход
    файловой системы внутри async (блокирует петлю событий)."""
    found: dict[str, Path] = {}
    for size in SIZES:
        hits = sorted(src_dir.glob(f"{size}_model.*"))
        if hits:
            found[size] = hits[0]
    return found


async def _put(storage: object, key: str, data: bytes) -> int:
    """Одна заливка с внятным отчётом. Печатает, ЧТО кладёт, ДО попытки: если связи нет, по выводу
    сразу видно, на каком ключе встали, а не «просто тишина».

    Недоступный эндпоинт ловим отдельно от прочих ошибок: это не редкая экзотика, а самый частый
    способ ошибиться — API-хост и адрес чтения у нас разные, и перепутать их легко.
    """
    from botocore.exceptions import ClientError, EndpointConnectionError

    print(f"  → {key} …", end="", flush=True)
    try:
        await storage.put(key, data, "image/jpeg")  # type: ignore[attr-defined]
    except EndpointConnectionError as exc:
        print(" НЕТ СВЯЗИ")
        print(f"\n{exc}\n")
        print("Эндпоинт из шапки не отвечает. Проверь S3_ENDPOINT: это API-хост для ЗАПИСИ,")
        print("а не адрес, с которого читают картинки (S3_PUBLIC_URL_BASE) — они разные.")
        return 1
    except ClientError as exc:
        print(f" ОШИБКА: {exc.response.get('Error', {}).get('Code', '?')}")
        print(f"\n{exc}\n")
        return 1
    print(" ok")
    return 0


async def main(src_dir: Path) -> int:
    settings = get_settings()
    storage = make_storage(settings)

    found = _locate(src_dir)
    missing = [s for s in SIZES if s not in found]
    # Две партии независимы намеренно. Исходников фигур в репозитории сейчас нет — их залили из
    # папки генератора и не положили сюда, хотя шапка это обещает. Раньше их отсутствие роняло
    # запуск целиком: чинить пару картинок инструкции было нельзя, не найдя пять чужих файлов.
    if missing:
        print(f"⚠️  фигуры пропускаю — нет исходников в {src_dir}:")
        print(f"    {', '.join(f'{m}_model.*' for m in missing)}")
        print("    (в бакете они лежат; положи оригиналы сюда, чтобы заливка воспроизводилась)\n")

    print(f"источник: {src_dir}")
    # Эндпоинт печатаем ПЕРВЫМ и всегда. Раньше в шапке были бакет и публичный адрес чтения, но
    # не API-хост — то есть ровно то, что и ломается: 2026-08-25 заливка встала намертво, потому
    # что до `s3.twcstorage.ru` с машины владельца нет маршрута, а по выводу это было не видно.
    print(f"эндпоинт: {settings.s3_endpoint}   ← сюда пишем")
    print(f"бакет:    {settings.s3_public_bucket}  (публичный, префиксы models/ и guide/)")
    print(f"адрес:    {settings.s3_public_url_base}   ← отсюда читают\n")

    uploaded_sizes = [s for s in SIZES if s in found]
    for size in uploaded_sizes:
        data, dims = prepare(found[size])
        key = KEY.format(size=size)
        if await _put(storage, key, data) != 0:
            return 3
        print(f"{size:3} {dims[0]}×{dims[1]}  {len(data) // 1024:4} КБ  {storage.url(key)}")

    guide_keys: list[str] = []
    for name, key in GUIDE:
        src = GUIDE_SRC / name
        if not src.exists():
            print(f"нет исходника инструкции: {src}")
            return 1
        data, dims = prepare(src)
        if await _put(storage, key, data) != 0:
            return 3
        guide_keys.append(key)
        print(f"{name:9} {dims[0]}×{dims[1]}  {len(data) // 1024:4} КБ  {storage.url(key)}")

    # Проверяем ЧТЕНИЕМ, а не фактом записи: публичный бакет без anonymous-read политики принимает
    # PUT и отдаёт AccessDenied на GET — картинки «залиты», а в приложении их нет.
    import httpx

    async with httpx.AsyncClient(timeout=15) as client:
        for label in [*(KEY.format(size=s) for s in uploaded_sizes), *guide_keys]:
            r = await client.get(storage.url(label))
            state = "ok" if r.status_code == 200 else f"НЕ ЧИТАЕТСЯ: HTTP {r.status_code}"
            print(f"чтение {label:34} {state}")
            if r.status_code != 200:
                return 2
    return 0


if __name__ == "__main__":
    folder = Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else DEFAULT_SRC
    raise SystemExit(asyncio.run(main(folder)))
