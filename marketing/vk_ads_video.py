"""Видео-креатив кампании VK «Обнови гардероб за ноль рублей» из Kling-ролика (owner 2026-09-01).

    cd marketing && ../backend/.venv/bin/python vk_ads_video.py

Исходник — сгенерированный владельцем ролик Kling (иллюстрированная девушка, монтаж смен
образов, 7 с, 1080×1920). Лежит в ~/Downloads, в репо не копируется (17 МБ бинарь).

v1 — статичная строка сверху; v2 — повёрнутые слова по бокам со сменой (owner: не то).
v3 (owner 2026-09-01): ТРИ СЛОВА «МЕНЯЙ / ОБРАЗЫ / ПРОСТО» обычным горизонтальным набором,
СТЕКОМ по вертикали на весь экран (верх / центр / низ). Каждое появляется на своём бите
монтажа и НЕ ПРОПАДАЕТ — стек накапливается до полного к третьему биту. Перекрытие героини —
задумка owner'а («пусть перекрывают картинку»). Биты — настоящие каты ролика (ffprobe
scdet): 1.500 и 3.208; МЕНЯЙ с нуля, ОБРАЗЫ с первого ката, ПРОСТО со второго.

Типографика: КАЖДОЕ слово растянуто на всю ширину СВОИМ кеглем («МЕНЯЙ» короче — значит
крупнее), блок плотный (межстрочник 0.24 капса) по центру кадра, ink с плоской розой-тенью.

Моторика (третья итерация, 2026-09-01): жёсткое включение — «дёргано», линейный кроссфейд
0.3 с — «медленно, как будто бабка делала». Итог — ШТАМП с ease-out-expo: 8 кадров (0.33 с),
масштаб 118%→100%, альфа до единицы ко второму кадру — вся энергия в первых ~100 мс, хвост
только доседает. Изинги ffmpeg не умеет — анимация печётся покадрово PIL'ом и заезжает
PNG-секвенциями (tpad сдвигает старт на бит, потом клонит последний кадр до конца).

Пайплайн кадра: низ срезан до y=1824 (вотермарк «KlingAI 3.0 Omni» на y≈1845–1895), бока
докроены до 9:16 (1026×1824), апскейл ×1.053 к 1080×1920. Оверлеи — PIL с брендовыми
шрифтами, вклейка ffmpeg'ом с enable=between(t,…) — жёсткие каты, как в самом монтаже.

Девушка нарисованная (Kling), не живой человек — правило «в платной рекламе только кадры
без людей» (ст. 152.1 ГК, model release) на неё не распространяется.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from brand import ACCENT, INK, UNBOUNDED, font

HERE = Path(__file__).parent
SRC = Path.home() / "Downloads/kling_20260828_VIDEO_shot_1_1s__147_0.mp4"
OUT = HERE / "vk/ads-zero-video-1080x1920.mp4"

W, H = 1080, 1920
CROP_BOTTOM = 1824  # вотермарк начинается с ~1845
CUTS = (1.500, 3.208)  # каты монтажа (ffprobe select=gt(scene,0.25))
WORDS = ("МЕНЯЙ", "ОБРАЗЫ", "ПРОСТО")
PAD = 48  # боковые поля блока
GAP_R = 0.24  # межстрочник в долях высоты строки
FPS = 24
STAMP_FRAMES = 8  # 0.33 с; из-за expo видимая часть — первые ~3 кадра


def _line_font(d, text: str):
    """Кегль СВОЕГО слова: каждая строка заполняет всю ширину — блок ровный, как плакат."""
    size = 340
    while size > 40:
        f = font(UNBOUNDED, size)
        if d.textlength(text, font=f) <= W - 2 * PAD:
            return f
        size -= 3
    raise AssertionError(f"кегль не подобрался: {text}")


def _word_strips() -> list[tuple[Image.Image, int, int]]:
    """(полоса слова с тенью, центр-x, центр-y) для каждой строки плотного блока."""
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    lines = []
    for text in WORDS:
        f = _line_font(d0, text)
        b = d0.textbbox((0, 0), text, font=f)
        lines.append((text, f, b, b[3] - b[1]))
    gap = round(max(h_ for *_, h_ in lines) * GAP_R)
    block_h = sum(h_ for *_, h_ in lines) + gap * (len(lines) - 1)
    y = (H - block_h) // 2

    strips = []
    for text, f, b, h_ in lines:
        off = max(6, round(f.size * 0.045))
        sw, sh = b[2] - b[0] + off + 8, h_ + off + 8
        strip = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        d = ImageDraw.Draw(strip)
        d.text((-b[0] + off, -b[1] + off), text, font=f, fill=ACCENT)
        d.text((-b[0], -b[1]), text, font=f, fill=INK)
        strips.append((strip, W // 2, y + sh // 2))
        y += h_ + gap
    return strips


def _bake_stamp(strip: Image.Image, cx: int, cy: int, out_dir: Path, name: str) -> None:
    """Кадры штампа: ease-out-expo, 118%→100%, альфа до 1 ко второму кадру."""
    for k in range(STAMP_FRAMES):
        pr = k / (STAMP_FRAMES - 1)
        e = 1 - 2 ** (-10 * pr) if pr < 1 else 1.0
        sc = 1.18 - 0.18 * e
        alpha = min(1.0, e * 1.8)
        frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        layer = strip.resize((round(strip.width * sc), round(strip.height * sc)), Image.LANCZOS)
        if alpha < 1.0:
            a = layer.split()[3].point(lambda v: round(v * alpha))
            layer.putalpha(a)
        frame.alpha_composite(layer, (cx - layer.width // 2, cy - layer.height // 2))
        frame.save(out_dir / f"{name}_{k:02d}.png")


def render() -> Path:
    assert SRC.exists(), f"нет исходника: {SRC} — положи Kling-ролик в Downloads"
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        for i, (strip, cx, cy) in enumerate(_word_strips()):
            _bake_stamp(strip, cx, cy, tdp, f"w{i}")

        crop_w = round(CROP_BOTTOM * 9 / 16)  # 1026
        cx0 = (1080 - crop_w) // 2
        starts = (0.0, *CUTS)
        fc = f"[0:v]crop={crop_w}:{CROP_BOTTOM}:{cx0}:0,scale={W}:{H}[v0];"
        for i, st in enumerate(starts):
            fc += (
                f"[{i + 1}:v]format=rgba,"
                f"tpad=start_duration={st}:start_mode=add:color=black@0.0,"
                f"tpad=stop_mode=clone:stop_duration=10[w{i}];"
            )
        for i in range(len(starts)):
            fc += f"[v{i}][w{i}]overlay=0:0:format=auto[v{i + 1}];"
        fc = fc.rstrip(";")

        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(SRC)]
        for i in range(len(WORDS)):
            cmd += ["-framerate", str(FPS), "-i", str(tdp / f"w{i}_%02d.png")]
        cmd += [
            "-filter_complex", fc, "-map", f"[v{len(WORDS)}]",
            "-c:v", "libx264", "-crf", "18", "-preset", "slow",
            "-pix_fmt", "yuv420p", "-an",
            str(OUT),
        ]
        subprocess.run(cmd, check=True)
    return OUT


if __name__ == "__main__":
    p = render()
    print(f"✓ {p.relative_to(HERE)}  ({p.stat().st_size // 1024} КБ)")
