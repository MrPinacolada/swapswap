"""Генератор превью ссылки (public/og-cover-*.png, 1200×630).

Зачем скриптом, а не картинкой: превью — это первое, что видит человек, которому подруга
скинула ссылку, и оно обязано говорить ровно то же, что лендинг. Раньше PNG лежал статикой без
исходника, лендинг ушёл вперёд, и превью обещало другой продукт (owner заметил 2026-08-01).
Теперь текст правится здесь и картинка пересобирается одной командой.

    python3 frontend-landing/scripts/make_og_image.py

Шрифты берём из мобильного пакета (@expo-google-fonts) — те же начертания, что в приложении и
на лендинге, отдельная копия ttf в репозитории не нужна.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
FONTS = ROOT / "mobile/node_modules/@expo-google-fonts"
UNBOUNDED = FONTS / "unbounded/800ExtraBold/Unbounded_800ExtraBold.ttf"
GOLOS_BOLD = FONTS / "golos-text/700Bold/GolosText_700Bold.ttf"
GOLOS_MED = FONTS / "golos-text/500Medium/GolosText_500Medium.ttf"
# Имя файла с датой — НЕ прихоть: Telegram, WhatsApp и VK кэшируют превью по URL и держат его
# неделями, `?v=2` пробивает не всегда. Меняешь картинку — меняешь имя файла и ссылку в
# index.html, иначе по чатам ещё месяц ходит старая (SEO-гейт 2026-08-01).
OUT = ROOT / "frontend-landing/public/og-cover-2026-08.png"

W, H = 1200, 630

# Палитра — зеркало frontend-landing/src/styles/tokens.css. Розовая бумага, а не крем.
BG = (244, 235, 239)  # --bg
SURFACE = (253, 247, 249)  # --surface
INK = (39, 33, 40)  # --ink
ACCENT_DEEP = (168, 66, 95)  # --accent-deep, вторая строка вордмарка
PRIMARY_DEEP = (155, 58, 87)  # --primary-deep, чип
PRIMARY_SOFT = (210, 155, 171)  # --primary-soft, декоративные круги

PAD = 88

# ── тексты ──────────────────────────────────────────────────────────────────────────────────
# Держать синхронно с <title>/og:* в index.html и с H1 лендинга. Две строки максимум: третья
# роняет кегль до нечитаемого в ленте мессенджера.
HEADLINE = ("Отдай, что не носишь", "Забери, что понравится")
# Первый чип делает две работы: снимает ожидание «сдам туда диван» (продукт только про одежду)
# и не врёт про гео. Три города обещать нельзя — в Москве лента пустая; «пока в Казани» тоже
# неправда, приложение открывается в 30 городах. Правда посередине.
CHIPS = ("Одежда · Казань", "Бесплатно")


def fit(path: Path, text: str, max_w: int, start: int) -> ImageFont.FreeTypeFont:
    """Подобрать кегль под ширину. Переносов не делаем: строки заданы вручную выше — в превью
    важно, где именно ломается фраза."""
    size = start
    while size > 14:
        f = ImageFont.truetype(str(path), size)
        if f.getbbox(text)[2] <= max_w:
            return f
        size -= 2
    return ImageFont.truetype(str(path), 14)


def chip(d: ImageDraw.ImageDraw, x: int, y: int, text: str, *, fill, fg) -> int:
    f = ImageFont.truetype(str(GOLOS_MED), 28)
    tb = f.getbbox(text)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    pad_x, h = 26, 60
    d.rounded_rectangle([x, y, x + tw + pad_x * 2, y + h], radius=h // 2, fill=fill)
    d.text((x + pad_x - tb[0], y + (h - th) // 2 - tb[1]), text, font=f, fill=fg)
    return x + tw + pad_x * 2


def main() -> None:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img, "RGBA")

    # Мягкие круги справа — тот же приём, что в hero лендинга (radial-gradient). Уводим за край,
    # чтобы это читалось как продолжение страницы, а не как наклейка.
    d.ellipse([W - 300, -190, W + 190, 300], fill=(*PRIMARY_SOFT, 70))
    d.ellipse([W - 150, 120, W + 260, 530], fill=(*PRIMARY_SOFT, 45))

    # Вордмарк — двухэтажный SWAP / SWAP, как в hero лендинга: ink сверху, глубокая роза снизу.
    # Повторяем и метрики: line-height 0.84 (строки почти касаются) и сдвиг нижнего слова на
    # 0.16em вправо. Одиночное слово читалось бы как другой логотип.
    mark = ImageFont.truetype(str(UNBOUNDED), 96)
    mb = mark.getbbox("SWAP")
    step = round(mark.size * 0.84)
    d.text((PAD, 66 - mb[1]), "SWAP", font=mark, fill=INK)
    d.text((PAD + round(mark.size * 0.16), 66 + step - mb[1]), "SWAP", font=mark, fill=ACCENT_DEEP)

    max_w = W - PAD * 2
    head = fit(GOLOS_BOLD, max(HEADLINE, key=len), max_w, 58)
    y = 330
    for line in HEADLINE:
        lb = head.getbbox(line)
        d.text((PAD, y - lb[1]), line, font=head, fill=INK)
        y += head.size + 14

    cy = H - PAD - 60
    x = chip(d, PAD, cy, CHIPS[0], fill=SURFACE, fg=INK)
    chip(d, x + 18, cy, CHIPS[1], fill=PRIMARY_DEEP, fg=SURFACE)

    img.save(OUT, "PNG", optimize=True)
    print(f"{OUT.relative_to(ROOT)} · {OUT.stat().st_size // 1024} КБ · {head.size}pt заголовок")


if __name__ == "__main__":
    main()
