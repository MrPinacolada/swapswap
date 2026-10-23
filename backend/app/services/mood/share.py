"""Картинка для «Поделиться» (`21-wave5-spec.md` шаг 8): формат сторис 1080×1920.

Мудборд — её коллаж целиком на фоне её палитры, три слова, полоса палитры, вордмарк, «Создано
нейросетью» и короткая ссылка. Карта знака — ночная бумага: глиф, знак, Венера, вкус, палитра.
Никогда: её вещи и вещи магазинов, имя, город, дата и год рождения, id (решение 22.10, гейт legal).
Ссылка напечатана на картинке: системный лист отдаёт только файл (8.2).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import uuid
from collections.abc import Sequence
from typing import Final

from PIL import Image, ImageDraw, ImageFont
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.new_accent import StyleProfile
from app.models.user import User
from app.services.autopost.geometry import FONTS, FONTS_DIR
from app.services.mood import ai_xmp
from app.services.storage import StorageProvider

W: Final = 1080
H: Final = 1920
MOOD_LINK: Final = "swapswap.ru/m"
STARS_LINK: Final = "swapswap.ru/z"
AI_LABEL: Final = "Создано нейросетью"
INK: Final = (39, 33, 40)
PAPER: Final = (244, 235, 239)
#: Ночная бумага карты знака — как на холсте (Z2, Z4): `#1C1B36`, текст `#F4EAEB`.
NIGHT: Final = (28, 27, 54)
NIGHT_INK: Final = (244, 234, 235)


def _font(key: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS_DIR / FONTS[key]), size)


def _rgb(hex_: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    h = hex_.lstrip("#")
    if len(h) != 6:
        return fallback
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return fallback


def _light(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b > 150


def _paper(palette: Sequence[str]) -> tuple[int, int, int]:
    """Самый светлый тон её палитры, иначе своя бумага."""
    tones = [_rgb(h, PAPER) for h in palette]
    light = [t for t in tones if _light(t)]
    if not light:
        return PAPER
    return max(light, key=lambda t: sum(t))


def _centered(
    draw: ImageDraw.ImageDraw,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
) -> int:
    """Строка по центру, верх рамки — ровно на `y`; возвращает низ рамки. Сдвиг на `box[1]`:
    у глифов знака и заглавных рамка начинается ниже точки рисования."""
    box = draw.textbbox((0, 0), text, font=font)
    w = int(box[2] - box[0])
    draw.text(((W - w) // 2 - int(box[0]), y - int(box[1])), text, font=font, fill=fill)
    return y + int(box[3] - box[1])


def _fit_line(
    draw: ImageDraw.ImageDraw, text: str, key: str, size: int, max_w: int
) -> ImageFont.FreeTypeFont:
    font = _font(key, size)
    while size > 28 and draw.textlength(text, font=font) > max_w:
        size -= 2
        font = _font(key, size)
    return font


#: Безопасная зона сторис ВК и Telegram: сверху аватар и полоски, снизу строка ответа. Блок
#: картинки центрируется между ними, подпись со ссылкой стоит над строкой ответа.
SAFE_TOP: Final = 250
FOOT_SWAP: Final = H - 380
FOOT_LINK: Final = H - 306
SWATCH: Final = 64


def _swatches(
    draw: ImageDraw.ImageDraw, y: int, palette: Sequence[str], bg: tuple[int, int, int]
) -> None:
    tones = [_rgb(h, bg) for h in palette][:6]
    if not tones:
        return
    gap = 18
    total = len(tones) * SWATCH + (len(tones) - 1) * gap
    x = (W - total) // 2
    # Контур кружка — тон фона, сдвинутый к контрасту: светлый тон на светлой бумаге не тонет.
    ring = tuple(max(0, c - 40) for c in bg) if _light(bg) else (255, 255, 255)
    for t in tones:
        draw.ellipse((x, y, x + SWATCH, y + SWATCH), fill=t, outline=ring, width=3)
        x += SWATCH + gap


def _box(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> int:
    b = draw.textbbox((0, 0), text, font=font)
    return int(b[3] - b[1])


def _wrap(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int
) -> list[str]:
    lines: list[str] = []
    cur = ""
    for w in text.split():
        nxt = f"{cur} {w}".strip()
        if cur and draw.textlength(nxt, font=font) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = nxt
    if cur:
        lines.append(cur)
    return lines


def _start(block: int) -> int:
    """Верх блока: по центру между безопасным верхом и подписью внизу."""
    return SAFE_TOP + max(0, (FOOT_SWAP - 64 - SAFE_TOP - block) // 2)


def _footer(draw: ImageDraw.ImageDraw, link: str, ink: tuple[int, int, int]) -> None:
    _centered(draw, FOOT_SWAP, "SWAP", _font("unbounded-800", 54), ink)
    _centered(draw, FOOT_LINK, link, _font("golos-500", 30), ink)


def _jpeg(im: Image.Image, xmp: bytes | None = None) -> bytes:
    out = io.BytesIO()
    # Без EXIF: новая картинка. У мудборда — метка ИИ в XMP (`ai_xmp`), у карты знака её нет.
    if xmp:
        im.save(out, format="JPEG", quality=90, optimize=True, xmp=xmp)
    else:
        im.save(out, format="JPEG", quality=90, optimize=True)
    return out.getvalue()


def render_mood(collage: bytes, words: Sequence[str], palette: Sequence[str]) -> bytes:
    bg = _paper(palette)
    ink = INK if _light(bg) else NIGHT_INK
    im = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(im)
    with Image.open(io.BytesIO(collage)) as src:
        tile = src.convert("RGB")
        tile.thumbnail((W - 2 * 110, 1000))
    line = " · ".join(w for w in words if w)[:80]
    font = _fit_line(draw, line, "unbounded-700", 50, W - 2 * 80) if line else None
    line_h = _box(draw, line, font) if font else 0
    block = tile.height + (56 + line_h if font else 0) + (40 + SWATCH if palette else 0)
    y = _start(block)
    im.paste(tile, ((W - tile.width) // 2, y))
    y += tile.height
    if font:
        y = _centered(draw, y + 56, line, font, ink)
    if palette:
        _swatches(draw, y + 40, palette, bg)
    _footer(draw, f"{MOOD_LINK} · {AI_LABEL}", ink)
    return _jpeg(im, ai_xmp(composite=True))


def render_stars(
    *,
    glyph: str,
    name: str,
    venus: str | None,
    taste: str,
    palette: Sequence[str],
) -> bytes:
    im = Image.new("RGB", (W, H), NIGHT)
    draw = ImageDraw.Draw(im)
    kicker = "ЗВЁЗДЫ · О ВКУСЕ, НЕ ПРОГНОЗ"
    k_font = _font("golos-600", 30)
    try:
        g_font: ImageFont.FreeTypeFont | None = ImageFont.truetype(
            str(FONTS_DIR / "NotoSansSymbols-Zodiac.ttf"), 320
        )
    except OSError:
        g_font = None
    n_font = _fit_line(draw, name, "unbounded-800", 96, W - 160)
    v_font = _font("golos-500", 44)
    t_font = _font("golos-400", 42)
    lines = _wrap(draw, taste, t_font, W - 200)[:4]
    t_line = _box(draw, "Ая", t_font) + 18
    rows: list[tuple[int, int]] = [(_box(draw, kicker, k_font), 100)]
    if g_font is not None:
        rows.append((_box(draw, glyph, g_font), 80))
    rows.append((_box(draw, name, n_font), 32))
    if venus:
        rows.append((_box(draw, venus, v_font), 56))
    rows.append((len(lines) * t_line, 44))
    block = sum(h + gap for h, gap in rows) + (SWATCH if palette else 0)
    y = _start(block)
    y = _centered(draw, y, kicker, k_font, NIGHT_INK) + 100
    if g_font is not None:
        y = _centered(draw, y, glyph, g_font, NIGHT_INK) + 80
    y = _centered(draw, y, name, n_font, NIGHT_INK) + 32
    if venus:
        y = _centered(draw, y, venus, v_font, NIGHT_INK) + 56
    for ln in lines:
        y = _centered(draw, y, ln, t_font, NIGHT_INK) + 18
    if palette:
        _swatches(draw, y + 26, palette, NIGHT)
    _footer(draw, STARS_LINK, NIGHT_INK)
    return _jpeg(im)


# ── подготовка файла (8.3) ────────────────────────────────────────────────────────────────────

SHARE_TTL_SEC: Final = 24 * 3600
SHARE_URL_TTL_SEC: Final = 600


async def prepare(
    session: AsyncSession,
    redis: Redis,
    storage: StorageProvider,
    user: User,
    kind: str,
) -> tuple[str, bool]:
    """→ (ключ картинки в `mood-share/`, на ней её лицо). Повтор за сутки по той же сборке или
    карте — та же картинка."""
    from app.services import stars_card
    from app.services.mood import builds as mood_builds

    if kind == "mood":
        done = await mood_builds.done_builds(session, user.id, 1)
        if not done or not done[0].collage_key:
            raise AppError("mood_nothing_to_share", "Коллаж ещё не готов.", 409)
        build = done[0]
        cache = f"mood:share:mood:{user.id}:{build.id}"
        face = build.face_used
    else:
        if not user.sun_sign:
            # Как у `GET /stars/card`: без знака карты нет (tester 22.10, L-1 — было 500).
            raise AppError("no_sign", "Знак ещё не указан.", 409)
        card = await stars_card.card(session, redis, storage, user)
        fp = hashlib.sha256(
            json.dumps(
                [card.sign, card.venus, card.palette, card.venus_line, card.palette_words],
                ensure_ascii=False,
            ).encode()
        ).hexdigest()[:16]
        cache = f"mood:share:stars:{user.id}:{fp}"
        face = False
    try:
        hit = await redis.get(cache)
        if hit:
            return (hit.decode() if isinstance(hit, bytes) else str(hit)), face
    except RedisError:
        pass
    if kind == "mood":
        profile = await session.get(StyleProfile, user.id)
        collage = await storage.get(str(build.collage_key))
        words = [str(w) for w in (profile.words if profile else None) or ()][:3]
        palette = [
            str(c.get("hex"))
            for c in (profile.palette if profile else None) or ()
            if isinstance(c, dict)
        ]
        image = await asyncio.to_thread(render_mood, collage, words, palette)
    else:
        image = await asyncio.to_thread(
            lambda: render_stars(
                glyph=card.glyph,
                name=card.name,
                venus=card.venus,
                taste=card.venus_line or card.palette_words,
                palette=card.palette,
            )
        )
    key = f"mood-share/{uuid.uuid4().hex}.jpg"
    await storage.put(key, image, "image/jpeg")
    try:
        await redis.set(cache, key, ex=SHARE_TTL_SEC - 600)
    except RedisError:
        pass
    return key, face


async def purge_user(redis: Redis, user_id: int, kinds: Sequence[str]) -> list[str]:
    """Картинки шеринга человека — для «Сбросить» (`mood`) и удаления аккаунта (оба вида), не
    ждать суточного свипа: на картинке мудборда может быть её лицо (гейты 22.10, tester L-4,
    security L-2). → ключи объектов для удаления после коммита; кэш повторов стирается.
    Valkey лежит — остаётся суточный свип."""
    keys: list[str] = []
    try:
        for kind in kinds:
            async for raw in redis.scan_iter(match=f"mood:share:{kind}:{user_id}:*", count=500):
                ck = raw.decode() if isinstance(raw, bytes) else str(raw)
                val = await redis.get(ck)
                if val:
                    keys.append(val.decode() if isinstance(val, bytes) else str(val))
                await redis.delete(ck)
    except Exception:  # noqa: BLE001 — зовётся внутри удаления аккаунта: его не роняем
        logging.getLogger("swap.mood").warning("mood share purge skipped: n=%d", len(keys))
    return [k for k in keys if k.startswith("mood-share/")]
