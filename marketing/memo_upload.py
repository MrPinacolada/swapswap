"""Памятка «Как выложить вещь, которую точно заберут» — карточка 4:5 для ВК/TG/чата бота.

    cd marketing && ../backend/.venv/bin/python memo_upload.py

Исходник владельца был собран руками (SWAP_как_выложить_6.pdf) и просился «причесать»
(owner 2026-08-19). Пересобрано кодом по общему правилу marketing/: ассеты генерируются, а не
рисуются, иначе следующая правка снова уедет мимо палитры.

ЧТО ИЗМЕНЕНО ПРОТИВ PDF (дизайн-пас impeccable):
  · Кружки с номерами → ГОЛЫЕ цифры Unbounded глубокой розой. Кружок-бейдж — чужой примитив;
    цифры без плашек — грамматика списков SWAP (плита юниверсал-баннера, owner «циферки»).
  · Иерархия: заголовок пункта и лид различались только жирностью — теперь цифра/заголовок/
    текст разведены кеглем, весом и цветом (ink / muted).
  · Финальная плашка: в PDF две строки двумя цветами (персик + белый) пестрили; теперь
    обычная строка ON_DEEP + удар ON_DEEP_ACCENT второй строкой — пара из QR-плиты баннера.
  · Тексты пунктов — после UX-гейта (voltagent-biz:ux-researcher, 2026-08-19), правки в
    комментариях у TEXT.

Формат 1080×1350 (4:5): максимум вертикали, который не режут ни ВК, ни TG.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import brand
from brand import (
    ACCENT_DEEP,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    GOLOS_REG,
    GOLOS_SEMI,
    INK,
    MUTED,
    ON_DEEP,
    ON_DEEP_ACCENT,
    PRIMARY_DEEP,
    UNBOUNDED,
    draw_wordmark,
    font,
    mark_metrics,
)

HERE = Path(__file__).parent
OUT = HERE / "vk"
# Сердце — глиф Ionicons, тот же, что в кнопке «беру» приложения и на ценнике
# (banner.py); никакой отсебятины в форме (правило «только настоящие примитивы»).
IONICONS = (
    HERE.parent
    / "mobile/node_modules/@expo/vector-icons/build/vendor/react-native-vector-icons/Fonts/Ionicons.ttf"
)
ION_HEART = "\uf36a"  # glyphmaps/Ionicons.json

W, H = 1080, 1350
PAD = 72

TITLE = ("Как выложить вещь,", "которую точно заберут")
# Тексты — после UX-гейта (voltagent-biz:ux-researcher, REVISE 2026-08-19). Две системные
# правки: (1) роль читательницы — в исходнике пп. 4–6 обращались к ЗАБИРАЮЩЕЙ («забрала»,
# «оставила заявку»), хотя памятка про выкладку: глаголы развёрнуты обратно к дарительнице
# (по D-18 заявку подаёт получатель); (2) длинные тире вычищены — запрет DESIGN.md
# «❌ Длинное тире в копирайте» (проверен grep'ом). Феминитивы оставлены сознательно:
# голос бренда «подруга с подругой». Снята и нотация «не хлам „на выброс“» — упрёк
# аудитории, которая и так расхламляется осознанно.
TEXT = (
    ("Отдай так, будто отдаёшь подруге",
     "Чистое, в хорошем состоянии: вещь, которой кто-то искренне обрадуется."),
    ("Сфоткай при дневном свете",
     "Хороший свет, простой фон, вещь целиком: чем лучше фото, тем быстрее заберут."),
    ("Пиши как есть",
     "Честно указывай состояние. Есть пятнышко или катышки, так и скажи."),
    # Owner override гейта (2026-08-19): вернул свою редакцию со «спасибо» — тёплая
    # бытовая сцена ему дороже ролевой чистоты «дарительница/забирающая». Разделитель —
    # запятая, не тире: запрет DESIGN.md на длинное тире остаётся в силе.
    ("По-доброму и с благодарностью",
     "Пиши так, как хотела бы, чтобы писали тебе. Забрала вещь, скажи спасибо."),
    ("Договорились, приходи",
     "Согласилась на встречу, не пропадай. Не можешь прийти, предупреди заранее."),
    ("Передай дальше",
     "Отдала вещь сегодня: выложи что-то своё на следующей неделе. Так лента и живёт."),
)
FOOT = ("То, что пылится у тебя в шкафу,", "для кого-то станет идеальной находкой")


def _wrap(d: ImageDraw.ImageDraw, text: str, f_: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """Перенос по словам под ширину колонки. Падать тут не на чем — просто верстаем."""
    words = text.split()
    lines, cur = [], ""
    for w_ in words:
        cand = f"{cur} {w_}".strip()
        if d.textlength(cand, font=f_) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


def render() -> Path:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)

    # Вордмарк — в ОДНОЙ полосе с заголовком (справа): в PDF владельца марка занимала
    # отдельный верхний этаж, и шести пунктам не хватало высоты — 4:5 живёт только так.
    mark = font(UNBOUNDED, 44)
    _, _, mark_w, _, _ = mark_metrics(mark)
    draw_wordmark(d, mark, W - PAD - mark_w, 108)

    # Заголовок: ink + accent-deep, грамматика героя лендинга.
    t1 = font(GOLOS_BOLD, 62)
    d.text((PAD, 118), TITLE[0], font=t1, fill=INK)
    d.text((PAD, 194), TITLE[1], font=t1, fill=ACCENT_DEEP)

    # Пункты: голая цифра Unbounded глубокой розой + заголовок + текст.
    nf = font(UNBOUNDED, 34)
    hf = font(GOLOS_SEMI, 36)
    bf = font(GOLOS_REG, 28)
    num_col = 56  # колонка цифры; текст начинается правее с фиксированного x
    text_x = PAD + num_col
    text_w = W - PAD - text_x
    y = 300
    for i, (head, body) in enumerate(TEXT):
        d.text((PAD, y), str(i + 1), font=nf, fill=ACCENT_DEEP)
        d.text((text_x, y - 2), head, font=hf, fill=INK)
        by = y + 48
        for line in _wrap(d, body, bf, text_w):
            d.text((text_x, by), line, font=bf, fill=MUTED)
            by += 36
        y = by + 20

    # Финальная плашка: обычная строка + персиковый удар (пара из QR-плиты баннера),
    # а не два конкурирующих цвета, как в PDF.
    ph = 120
    py0 = H - 56 - ph
    d.rounded_rectangle((PAD, py0, W - PAD, py0 + ph), radius=28, fill=PRIMARY_DEEP)
    ff1 = font(GOLOS_MED, 30)
    ff2 = font(GOLOS_SEMI, 30)
    d.text((PAD + 44, py0 + 24), FOOT[0], font=ff1, fill=ON_DEEP)
    d.text((PAD + 44, py0 + 64), FOOT[1], font=ff2, fill=ON_DEEP_ACCENT)

    # Сердечко (owner 2026-08-19) — не декор, а кнопка «беру» из свайпа: круг ACCENT +
    # белый глиф, как в приложении. Одно и по делу: плашка «станет находкой» = «её ♥нут»;
    # рассыпать сердечки по пунктам запрещает DESIGN.md (эмодзи-декор).
    from brand import ACCENT, WHITE
    hr = 36
    hcx, hcy = W - PAD - 44 - hr, py0 + ph // 2
    d.ellipse((hcx - hr, hcy - hr, hcx + hr, hcy + hr), fill=ACCENT)
    gf = font(IONICONS, 40)
    gb = gf.getbbox(ION_HEART)
    d.text(
        (hcx - (gb[2] - gb[0]) // 2 - gb[0], hcy - (gb[3] - gb[1]) // 2 - gb[1]),
        ION_HEART,
        font=gf,
        fill=WHITE,
    )

    # Перелив — ошибка вёрстки, а не повод мельчить молча: 4:5 держит шесть пунктов только
    # с короткими телами, длиннее — резать текст, а не кегль.
    assert y <= py0 - 24, f"пункты дошли до y={y}, плашка начинается на {py0} — не влезло"

    OUT.mkdir(exist_ok=True)
    path = OUT / "memo-upload-1080x1350.png"
    im.save(path)
    return path


if __name__ == "__main__":
    p = render()
    print(f"✓ {p.relative_to(HERE)}  ({p.stat().st_size // 1024} КБ)")
