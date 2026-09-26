"""Иллюстрации главной (концепт 2026-09-26): PNG из Claude Design → AVIF + WebP + JPEG.

Исходники по 3 МБ (8 штук, ~25 МБ) в репо не кладём: скрипт читает их из папки концепта и
пишет в src/assets/art/ только то, что уезжает в бандл, плюс манифест art.json с размерами,
плейсхолдерами и цветом подложки. Компонент ArtImage.vue и прелоад героя в vite.config.ts
читают тот же манифест, поэтому ширины здесь — единственный источник.

Зачем столько форматов. Задача владельца: картинку должно быть видно на холодной загрузке
«с вероятностью 99 %». AVIF самый лёгкий (в 2–2,5 раза легче WebP на этой зернистой
фактуре), но его не читают iOS до 16 и старые Android-браузеры — им WebP; кто и WebP не
умеет (iOS 13), получает JPEG. Плейсхолдер — крошечная копия картинки фоном, пока грузится
настоящая, так что пустой дыры не видно даже на медленной сети.

Качество подобрано по кропу 1:1 с зерном и растром (лицо героини): AVIF ниже ~40 заметно
замыливает растровые точки, выше ~48 растёт вес без видимой разницы.

Мобильные кропы (`mobile`) — не другой кадр, а та же рамка: на узком экране object-fit:cover
всё равно показывает только правую часть героя и середину Казани, и телефону незачем качать
то, что он обрежет. Кроп выбран так, чтобы с тем же object-position кадр совпал с десктопным.

Запуск (Pillow ≥ 11.3 с AVIF — есть в venv бэкенда):
    backend/.venv/bin/python frontend-landing/tools/make_art.py [папка-с-png]
"""

from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "assets" / "art"
DEFAULT_SRC = Path.home() / "Downloads" / "new-landing-concept" / "assets" / "art"

AVIF_Q = 42
AVIF_Q_SMALL = 48  # мелкие ширины чувствительнее к замыливанию растра
WEBP_Q = 62
JPEG_Q = 70

# widths — кандидаты srcset; jpg — одна ширина фолбэка; sizes — как картинка стоит в вёрстке
# (для object-fit:cover это ширина ОТРИСОВКИ, а не контейнера: узкий высокий бокс растягивает
# широкую картинку далеко за край экрана).
SPEC: dict[str, dict] = {
    "hero-swap": {
        "widths": [1000, 1300, 1672],
        "jpg": 1000,
        # ≤1020 колонки встают друг под друга, бокс картинки = ширина экрана × 520;
        # шире — правая колонка до края окна × до 820, cover растягивает кадр до ~1460.
        "sizes": "(max-width: 1020px) 1000px, 1460px",
        # ≤520: бокс vw×520, cover по высоте (0.55) → видна правая часть кадра шириной ≤ 940.
        "mobile": {"crop": (732, 0, 1672, 941), "media": "(max-width: 520px)"},
    },
    "manifesto-room": {
        "widths": [480, 720, 1000],
        "jpg": 720,
        "sizes": "(max-width: 1000px) calc(100vw - 104px), 470px",
    },
    "panel-phone": {
        "widths": [400, 640, 900],
        "jpg": 640,
        "sizes": "(max-width: 760px) calc(100vw - 46px), (max-width: 1100px) calc(50vw - 40px), 390px",
    },
    "panel-mirror": {
        "widths": [400, 640, 900],
        "jpg": 640,
        "sizes": "(max-width: 760px) calc(100vw - 46px), (max-width: 1100px) calc(50vw - 40px), 390px",
    },
    "panel-hands": {
        "widths": [400, 640, 900],
        "jpg": 640,
        "sizes": "(max-width: 760px) calc(100vw - 46px), (max-width: 1100px) calc(50vw - 40px), 390px",
    },
    "kids": {
        "widths": [360, 640, 900],
        "jpg": 640,
        "sizes": "(max-width: 700px) calc(100vw - 80px), 340px",
    },
    "city-kazan": {
        "widths": [1000, 1500, 2172],
        "jpg": 1000,
        # Высота полосы clamp(300px, 33vw, 600px) при кадре 3:1 → ширина отрисовки ≥ 900.
        "sizes": "(max-width: 900px) 900px, 100vw",
        # ≤600: видна середина шириной ≤ 2/3 кадра — центр 1448 из 2172.
        "mobile": {"crop": (362, 0, 1810, 724), "media": "(max-width: 600px)"},
    },
    "cta-night": {
        "widths": [1000, 1672],
        "jpg": 1000,
        # На телефоне секция ~390×650, cover по высоте растягивает кадр до ~1150.
        "sizes": "(max-width: 1100px) 1150px, 100vw",
    },
}


def resized(im: Image.Image, w: int) -> Image.Image:
    if w >= im.width:
        return im
    return im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)


def save(im: Image.Image, path: Path, fmt: str, q: int) -> int:
    kw: dict = {"quality": q}
    if fmt == "AVIF":
        kw["speed"] = 4
    elif fmt == "WEBP":
        kw["method"] = 6
    else:
        kw.update(optimize=True, progressive=True)
    im.save(path, fmt, **kw)
    return path.stat().st_size


def lqip(im: Image.Image) -> tuple[str, str]:
    """Плейсхолдер 24 px WebP (≈200 байт в base64) + средний цвет — подложка, пока его нет
    (или браузер не читает WebP в data-URI)."""
    tiny = im.resize((24, max(1, round(im.height * 24 / im.width))), Image.LANCZOS)
    buf = io.BytesIO()
    tiny.save(buf, "WEBP", quality=40, method=6)
    r, g, b = im.resize((1, 1), Image.BOX).getpixel((0, 0))
    return f"data:image/webp;base64,{base64.b64encode(buf.getvalue()).decode()}", f"#{r:02x}{g:02x}{b:02x}"


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SRC
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*"):
        if old.suffix in {".avif", ".webp", ".jpg"}:
            old.unlink()
    manifest: dict[str, dict] = {}
    total = 0
    for name, spec in SPEC.items():
        im = Image.open(src / f"{name}.png").convert("RGB")
        placeholder, color = lqip(im)
        entry: dict = {
            "w": im.width,
            "h": im.height,
            "widths": spec["widths"],
            "jpg": spec["jpg"],
            "sizes": spec["sizes"],
            "lqip": placeholder,
            "color": color,
        }
        for w in spec["widths"]:
            r = resized(im, w)
            q = AVIF_Q if w >= 1000 else AVIF_Q_SMALL
            total += save(r, OUT / f"{name}-{w}.avif", "AVIF", q)
            total += save(r, OUT / f"{name}-{w}.webp", "WEBP", WEBP_Q)
        save(resized(im, spec["jpg"]), OUT / f"{name}-{spec['jpg']}.jpg", "JPEG", JPEG_Q)
        if "mobile" in spec:
            m = spec["mobile"]
            crop = im.crop(m["crop"])
            save(crop, OUT / f"{name}-m.avif", "AVIF", AVIF_Q)
            save(crop, OUT / f"{name}-m.webp", "WEBP", WEBP_Q)
            entry["mobile"] = {"media": m["media"], "w": crop.width, "h": crop.height}
        manifest[name] = entry
        print(name, {p.name: p.stat().st_size // 1024 for p in sorted(OUT.glob(f"{name}-*"))})
    (OUT / "art.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(f"avif+webp total {total // 1024} KB")


if __name__ == "__main__":
    main()
