"""Графика карточки Google Play (owner 2026-08-13).

    cd marketing && ../backend/.venv/bin/python play_assets.py

Что делает: feature graphic 1024×500 (обязателен для публикации) и иконку 512×512 (Play
берёт её отдельным файлом, из APK не вытаскивает).

Скриншоты СЮДА НЕ ВХОДЯТ: Play требует кадры реального приложения, а не отрисованные макеты
(Store listing policy). Их снимают с устройства и подписывают отдельно.

Баннер — шапка бренда, а не креатив: ни продающей строки, ни ценников, ни маркизы. Под ним в
листинге сразу идут название, описание и кнопка установки, и повтор смысла там лишний.
"""

from __future__ import annotations

from pathlib import Path

from brand import BG, draw_wordmark, fit_mark, mark_metrics
from PIL import Image, ImageDraw

HERE = Path(__file__).parent
ICON_SRC = HERE.parent / "mobile" / "assets" / "icon.png"
OUT = HERE / "play"

def render_feature(name: str) -> None:
    """1024×500 — баннер приложения, НЕ рекламный креатив (owner 2026-08-13).

    В сторе эта картинка стоит над карточкой и работает как шапка бренда: под ней сразу идут
    иконка, название и кнопка установки. Поэтому здесь нет ни продающей строки, ни ценников,
    ни маркизы — они уместны в Директе, где надо отбить внимание, и лишние там, где человек
    уже пришёл смотреть именно на нас. Остаётся знак, короткое пояснение и воздух.
    """
    w, h = 1024, 500
    base = Image.new("RGBA", (w, h), (*BG, 255))
    d = ImageDraw.Draw(base)

    # Только знак, без пояснительной строки (owner 2026-08-13). Что это за приложение, человек
    # читает прямо под баннером — там название и описание; дублировать смысл незачем.
    col = round(w * 0.66)  # смысловое держим по центру: край режется на части раскладок
    mark = fit_mark(col, round(h * 0.52), round(h * 0.30))
    _, _, mark_w, mark_h, _ = mark_metrics(mark)

    y = (h - mark_h) // 2
    draw_wordmark(d, mark, (w - mark_w) // 2, y)

    assert y >= round(h * 0.08), f"{name}: знак вылез вверх"
    assert mark_w <= col, f"{name}: знак шире безопасной зоны"
    _save(base, name)


def render_icon(name: str) -> None:
    """512×512 32-bit PNG — требование Play (иконка загружается отдельно от сборки)."""
    icon = Image.open(ICON_SRC).convert("RGBA").resize((512, 512), Image.LANCZOS)
    _save(icon, name)


def _save(img: Image.Image, name: str) -> None:
    OUT.mkdir(exist_ok=True)
    out = OUT / name
    # Feature graphic Play принимает без альфы; иконку — с альфой (32-bit).
    (img if name.startswith("icon") else img.convert("RGB")).save(out, "PNG", optimize=True)
    print(f"{name}: {img.width}×{img.height} · {out.stat().st_size // 1024} КБ")


if __name__ == "__main__":
    render_feature("feature-graphic.png")
    render_icon("icon-512.png")
