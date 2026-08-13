"""Скриншоты карточки Google Play из кадров, снятых для App Store (owner 2026-08-13).

    cd marketing && ../backend/.venv/bin/python play_screens.py

Зачем пересобирать, а не залить как есть: Play принимает только 16:9 или 9:16, а кадры
айфона — 1320×2868 (0.46), заметно уже. Плюс на них видна iOS-строка состояния, которой в
листинге Android-приложения быть не должно.

Что делает: срезает строку состояния и доводит кадр до 1440×2560 (ровно 9:16). Ни рамки, ни
тени, ни подписей — владелец хочет чистый экран приложения (2026-08-13). Этот размер проходит
ВСЕ три слота консоли сразу: телефон и планшеты 7"/10" (у десятидюймового нижняя граница
стороны 1080, у нас 1440).

Недостающую ширину добираем растяжением КРАЕВЫХ пикселей, а не заливкой фоном: у экранов
приложения фон и без того бумажный, но нижний таб-бар светлее, и ровная заливка оставила бы
у него видимый шов. Края кадров — чистый фон (карточки и панели идут с отступами), поэтому
растягивать нечего, кроме самого фона.

Исходники — `~/Desktop/swap-appstore-shots` (6.9", самые крупные).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
SRC = Path.home() / "Desktop" / "swap-appstore-shots"
OUT = HERE / "play" / "screens"

W, H = 1440, 2560  # 9:16
STATUS_BAR = 205  # px исходника: часы, индикаторы И нижний край выреза; заголовок ниже (~294)

# Порядок = порядок показа в сторе.
SHOTS: tuple[str, ...] = (
    "01-feed.png",
    "02-upload.png",
    "04-wardrobe.png",
    "05-composer.png",
    "03-profile.png",
    "00-onboarding.png",
)


def render(src_name: str, index: int) -> None:
    shot = Image.open(SRC / src_name).convert("RGB")
    shot = shot.crop((0, STATUS_BAR, shot.width, shot.height))  # долой iOS-статусбар
    shot = shot.resize((round(shot.width * H / shot.height), H), Image.LANCZOS)

    assert shot.width <= W, f"{src_name}: кадр шире холста, нужна обрезка по ширине"
    base = Image.new("RGB", (W, H))
    x = (W - shot.width) // 2
    if x > 0:  # добор ширины растяжением крайних столбцов
        base.paste(shot.crop((0, 0, 1, H)).resize((x, H)), (0, 0))
        base.paste(shot.crop((shot.width - 1, 0, shot.width, H)).resize((W - x - shot.width, H)),
                   (x + shot.width, 0))
    base.paste(shot, (x, 0))

    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{index}-{src_name}"
    base.save(out, "PNG", optimize=True)
    print(f"{out.name}: {W}×{H} · {out.stat().st_size // 1024} КБ · поля по {x}px")


if __name__ == "__main__":
    for i, name in enumerate(SHOTS, start=1):
        render(name, i)
