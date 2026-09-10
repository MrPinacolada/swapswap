"""Типографические изображения объявлений: Яндекс.Директ и VK Реклама.

    cd marketing && ../backend/.venv/bin/python direct_creatives.py

Один макет, два набора. Композиция общая, различаются только КОНСТАНТЫ В ШАПКЕ (`SETS`) —
строки, шрифт заголовка, набор форматов и выходная папка. Тело `render_stacked` / `render_wide`
не трогается при добавлении набора: это ровно то правило, за которое уже платили при выносе
вордмарка и колоды в `brand.py` (README, «Правила, которые стоили ошибок»).

НАБОР `zaberem` — посадочная /zaberem (услуга вывоза, ДРУГОЙ ПРОДУКТ). Не трогать: кампания живая.
НАБОР `givers` — линия ОТДАЮЩИХ на приложение (пакет 2026-09-09). Сюжет G1 «Шкаф разобран»
   (`marketing/ads/2026-09-07-plan/creative-briefs.md` §2). Композиция заимствована у zaberem,
   ТЕКСТ — нет: копировать текст /zaberem в кампанию на приложение запрещено
   (`creative-specs.md` §6).

СТОРОНА РЫНКА (обязательная пометка, `creative-specs.md` §6): оба набора — GIVE.
   `zaberem` приводит отдающего в услугу вывоза, `givers` — отдающего в приложение
   (целевое действие `item_uploaded`). Ни одного TAKE-макета этот файл не производит.

────────────────────────────────────────────────────────────────────────────────────────────
ПОЧЕМУ ТИПОГРАФИКА, А НЕ ФОТО

1. Лицензия. Фото со стоков в ПЛАТНОЙ рекламе — отдельный разговор с правами, а если в кадре
   узнаваемый человек, то ещё и с его согласием. Своя типографика этого вопроса не создаёт.
2. Это единственная наша линия, которая проходит в ГРАФИЧЕСКОЕ ОБЪЯВЛЕНИЕ (лимит 512 КБ) и в
   БАННЕР НА ПОИСКЕ (120 КБ) без пережатия в JPG: у `zaberem-*` веса 48-83 КБ против 412-950 КБ
   у фотолиний (`creative-specs.md` §2, §3).
3. Узнаваемость. Человек кликает объявление и попадает на страницу с той же бумагой, тем же
   вордмарком и той же розой. Совпадение картинки с посадочной снижает отказы.

ВОРДМАРК И ПАЛИТРА — из `brand.py`, они общие с обложкой ВК и с лендингом. Не подбирать заново:
метрики скопированы с `HeroSection.vue`, и логотип без пары «чёрный + роза» со сдвигом
перестаёт быть логотипом (owner 2026-08-03).

ТЕКСТ. Обещаний срока нет намеренно: объявленный срок становится договорным (ст. 27-28 ЗоЗПП),
а мощность выездов плавающая. «Бесплатно» — правда без оговорок, иначе слово пришлось бы снять.
Строки не сочиняются здесь: они приходят из `ads-copy` уже прошедшими гейты (см. `SETS`).

ВОЗРАСТНАЯ МЕТКА (ч. 10.1 ст. 5 ФЗ-38). Категорию (0+/6+/12+/16+/18+) выбирает ВЛАДЕЛЕЦ, и она
обязана совпадать с рейтингом приложения в сторах. Файл её не выдумывает: пока `AGE_LABEL is None`
слот РЕЗЕРВИРУЕТСЯ пустым (ассерт `_assert_age_slot_clean` гарантирует, что туда ничего не заехало),
и каждый прогон печатает «метка НЕ ВЫБРАНА — заливать нельзя». Когда владелец назовёт категорию,
он правит ОДНУ строку `AGE_LABEL` ниже и перезапускает файл: метка печатается в тот же угол, а
ассерт чистоты выполняется ДО отрисовки, то есть метку по-прежнему нельзя посадить поверх макета.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from brand import (
    ACCENT_DEEP,
    BG,
    GOLOS_BOLD,
    GOLOS_MED,
    INK,
    MUTED,
    UNBOUNDED,
    draw_wordmark,
    fit,
    fit_lines,
    fit_mark,
    mark_metrics,
)

HERE = Path(__file__).parent

# Доля кадра, внутри которой держим всё смысловое. Директ подрезает картинку под пропорции
# конкретного блока, и прижатый к краю текст в этой обрезке теряется первым.
SAFE = 0.86

# ── Слот возрастной метки ───────────────────────────────────────────────────────────────────
# Метку ставит ВЛАДЕЛЕЦ (категория — его решение, §9 strategy.md). Наша часть — оставить под неё
# читаемое незанятое место В КОМПОЗИЦИИ, а не дать дописать её поверх макета перед заливкой.
# Правый нижний угол: у обеих композиций там гарантированно пусто (заголовок выключен влево,
# подпись короткая), и это вне слепой зоны VK «10% от верхней границы».
# Требование «не менее 5% площади» для digital-креативов НЕ ПОДТВЕРЖДЕНО (норма сформулирована
# для ТВ, афиш и билетов) — поэтому слот считается от кегля, а не от площади.
AGE_SLOT_H = 0.06  # доля min(w, h) под высоту метки
AGE_SLOT_ASPECT = 2.4  # ширина/высота: «18+» дисплейным шрифтом с полями
AGE_SLOT_MIN_H = 16  # px, ниже метка нечитаема ни при каком кегле

# ЕДИНСТВЕННАЯ строка, которую правит владелец после выбора категории: "0+" / "6+" / "12+" /
# "16+" / "18+". None = категория НЕ ВЫБРАНА, макеты собираются с пустым слотом и заливать их
# нельзя (ч. 10.1 ст. 5 ФЗ-38: реклама информационной продукции без указания категории не
# допускается; автомаркировка кабинета `erid` метку НЕ ставит — это отдельное требование).
# Значение обязано совпадать с рейтингом `ru.swap.app` в Google Play (IARC) и с меткой живых
# VK-групп, где сейчас стоит 18+ (`ads/2026-09-07-postmortem/data.md` B2), и с микрокопией
# лендинга `CtaSection.vue:84`. Расхождение — это уже недостоверные сведения (ч. 3 ст. 5).
AGE_LABEL: str | None = "18+"  # owner 2026-09-09: совпадает с ToS (18 лет), лендингом и VK-группами

# Ниже этого кегля заголовок нечитаем даже в мелком блоке. Падение — результат, а не поломка.
MIN_HEAD_PT = 12


@dataclass(frozen=True)
class Set:
    """Набор: строки + шрифт заголовка + форматы + выходная папка.

    `head_font` — путь к .ttf ЗАГОЛОВКА. Golos Bold для предложений в естественном регистре,
    Unbounded для ALL-CAPS мега-слов: капс в body-шрифте запрещён дизайн-системой
    (`DESIGN.md` Typography/Don'ts, `brand-voice.md` §7 — «ALL-CAPS только мега-слова
    дисплейным шрифтом»). Регистр строк задаёт `ads-copy`, не этот файл.

    `formats` — (ширина, высота, имя файла). Композиция выбирается по w>h, как раньше.
    `age_slot` — резервировать ли угол под возрастную метку и проверять его чистоту.
    """

    slug: str
    out_dir: str
    head_narrow: tuple[str, ...]
    head_wide: tuple[str, ...]
    sub: str
    head_font: Path
    formats: tuple[tuple[int, int, str], ...]
    age_slot: bool


# ── Набор 1: /zaberem (услуга вывоза). ЖИВАЯ КАМПАНИЯ, строки и форматы не менять ────────────
# Переносы заданы РУКАМИ, а не автопереносом: строки должны рваться по смыслу («Заберём вещи,» /
# «которые жалко выбросить»), иначе в узком кадре получается «Заберём вещи, которые / жалко».
ZABEREM = Set(
    slug="zaberem",
    out_dir="direct",
    head_narrow=("Заберём вещи,", "которые жалко", "выбросить"),
    head_wide=("Заберём вещи, которые", "жалко выбросить"),
    sub="Бесплатно · Казань · приедем сами",
    head_font=GOLOS_BOLD,
    formats=(
        # 1:1 — базовый, показывается чаще всего.
        (1080, 1080, "zaberem-1x1.png"),
        # 3:4 — вертикаль под мобильные блоки.
        (1080, 1440, "zaberem-3x4.png"),
        # 4:3 — «почти квадрат», отдельная пропорция в требованиях Директа.
        (1440, 1080, "zaberem-4x3.png"),
        # 16:9 — широкоформатное, минимум у Директа 1080×607.
        (1920, 1080, "zaberem-16x9.png"),
        # Второй широкий: та же пропорция, но крупнее — под большие блоки без потери резкости.
        (2400, 1350, "zaberem-16x9-big.png"),
    ),
    age_slot=False,  # набор существует с 2026-08, метку в него закладывает отдельная задача
)

# ── Набор 2: линия ОТДАЮЩИХ на приложение (пакет 2026-09-09), сюжет G1 «Шкаф разобран» ───────
# Заголовок — C-1 из `ads-copy` (`marketing/ads/2026-09-07-plan/copy-givers.md` §5), дословно и с
# АВТОРСКОЙ разбивкой на строки: разбивку решает текст, а не автоперенос (`brand-voice.md` §7).
# Тот же C-1 идёт и в узкий, и в широкий формат — одно сообщение на весь набор, чтобы отчёт
# Мастера отчётов группировался по одному сюжету, а не по четырём.
# Подпись — микрокопия `copy-givers.md` §6, она же принятая копия `brand-voice.md` §5.
# Слова «даром» в наборе нет ни разу: владелец 2026-09-01 убрал его из парадигмы VK-креатива
# целиком, а один файл этого набора едет и в Директ, и в VK.
GIVERS = Set(
    slug="givers",
    out_dir="direct",
    head_narrow=("ОТДАЙ ТО,", "ЧТО НЕ НОСИШЬ"),
    head_wide=("ОТДАЙ ТО,", "ЧТО НЕ НОСИШЬ"),
    # Подпись: «Установка бесплатно», а не голое «Бесплатно». Виза `ads-compliance` C-2 от
    # 2026-09-09: безобъектное «Бесплатно» на объявлении, ведущем на посадочную с живым
    # прайс-листом (`/pricing`, ссылка в футере каждой страницы), — это конструкция ч. 7 ст. 5
    # ФЗ-38 (умолчание об условиях + возможность прочитать «всё бесплатно»), и оно же читается
    # берущим как «забирай бесплатно», хотя без баллов забрать нельзя (гард D-97). Объект слова
    # обязан стоять в том же кадре. Строка правдива, ПОКА `billing_enabled = False`: в день
    # включения кассы все креативы со словом «бесплатно» пересобираются (`compliance.md` 2.2).
    sub="Установка бесплатно · Казань",
    head_font=UNBOUNDED,
    formats=(
        # Комбинаторное объявление ЕПК принимает до 5 изображений. Пятый слот отдан под 9:16,
        # а не под второй 16:9: дубликат пропорции — зафиксированная дыра (`creative-specs.md` §2).
        (1080, 1080, "givers-otday-1x1.png"),
        (1080, 1440, "givers-otday-3x4.png"),
        (1440, 1080, "givers-otday-4x3.png"),
        (1920, 1080, "givers-otday-16x9.png"),
        # 9:16 — рекомендован справкой ТОЛЬКО для app-кампаний (1000×1778). Для ЕПК на сайт
        # стандартные пропорции описаны как «от 1:1 до 3:4 / 4:3» плюс 16:9, и 9:16 туда не
        # попадает. Файл собран, приёмка проверяется одной попыткой загрузки в кабинете.
        (1080, 1920, "givers-otday-9x16.png"),
    ),
    age_slot=True,
)

# Графические объявления Директа: ФИКСИРОВАННЫЕ размеры блоков, вес ≤ 512 КБ, один креатив на
# объявление. Начинать справка рекомендует с 240×400, 300×250, 728×90; ретина — 2× или 3× блока.
# 240×400 в 1× держим отдельно: это ещё и единственный размер БАННЕРА НА ПОИСКЕ, а у него свой
# лимит 120 КБ, вдвое строже графического.
GIVERS_BANNERS = Set(
    slug="givers-banners",
    out_dir="direct",
    head_narrow=GIVERS.head_narrow,
    head_wide=GIVERS.head_wide,
    sub=GIVERS.sub,
    head_font=GIVERS.head_font,
    formats=(
        (240, 400, "givers-otday-240x400.png"),  # блок 240×400 1× + баннер на поиске (120 КБ)
        (480, 800, "givers-otday-240x400-2x.png"),  # тот же блок в ретине
        (600, 500, "givers-otday-300x250-2x.png"),  # блок 300×250 в ретине
        (1456, 180, "givers-otday-728x90-2x.png"),  # блок 728×90 в ретине
    ),
    age_slot=True,
)

# Подпись VK-набора ОТДЕЛЬНАЯ, и это не косметика (V-30, 2026-09-09).
#
# П. 2.3 правил модерации VK: рекламировать приложения можно только из Google Play, App Store,
# RuStore и Windows Phone Store. Виза `ads-compliance` от 07.09 держала VK-набор в безопасном
# положении дословно: «VK-набор остаётся без строк, зовущих скачать приложение», и по
# `vk-adsets.csv` это выполнено - у кнопки стоят «Отдать вещь» / «Выложить вещь из шкафа» /
# «Отдать детские вещи», ни одной строки про установку. Но проверка смотрела CSV и не смотрела
# то, что ОТПЕЧАТАНО в PNG, а там на всех четырёх VK-файлах стояла общая подпись
# `Установка бесплатно · Казань` (`compliance-review.md` §10 п. 2).
#
# Из двух ходов артефакта выбран тот, который он сам называет безопасным положением: VK-набор не
# несёт упоминания установки вовсе, и тогда виза по п. 2.3 не зависит ни от расширения на
# картинки, ни от ответа владельца по `VITE_GOOGLE_PLAY_URL`. Ход «подтвердить отдельной строкой,
# что упоминание установки под п. 2.3 не подпадает» отклонён: п. 2.3 - правило площадки, а не
# норма ФЗ-38, трактовать его за модератора мы не можем, и цена ошибки - отклонение с обнулением
# статистики объявления.
#
# Строка взята готовой: «Из рук в руки · Казань» - принятая копия пакета (`copy.md` §8, строка
# «Дескриптор про передачу»). Она про способ передачи вещи, а не про приложение: нет призыва к
# установке, нет слова «даром» (второй запрет владельца от 2026-09-01 по парадигме VK-креатива
# открыт, и строка его не задевает), нет территориальной близости. Побочно она на 6 знаков короче
# прежней, то есть доля площади под текстом у VK-набора идёт ВНИЗ, а не вверх (C-17 / V-18).
#
# Директ этой правкой не затронут: `GIVERS.sub` и `GIVERS_BANNERS.sub` остаются
# «Установка бесплатно · Казань» - виза C-2 действует, п. 2.3 модерации VK к Директу не относится.
GIVERS_VK_SUB = "Из рук в руки · Казань"

# VK Реклама: рекомендованные разрешения 1:1 600×600, 4:5 1080×1350, 16:9 1080×607. Больше
# рекомендованного разрешено. 1080×1920 — вертикаль под Истории: живой `ads-zero-607x1080`
# это повёрнутый 16:9-макет шириной 607 px, а не сделанный под вертикаль креатив (`vk.md` §3.7).
GIVERS_VK = Set(
    slug="givers-vk",
    out_dir="vk",
    head_narrow=GIVERS.head_narrow,
    head_wide=GIVERS.head_wide,
    sub=GIVERS_VK_SUB,
    head_font=GIVERS.head_font,
    formats=(
        (600, 600, "givers-otday-600x600.png"),
        (1080, 1350, "givers-otday-1080x1350.png"),
        (1080, 607, "givers-otday-1080x607.png"),
        (1080, 1920, "givers-otday-1080x1920.png"),
    ),
    age_slot=True,
)

# Owner 2026-09-09: типографические наборы `givers-otday-*` удалены («нравится [телефон],
# остальные удаляй»), собирается только живой `zaberem`. Определения GIVERS* оставлены: из них
# `direct_givers_v2.py` берёт форматы, подписи и слот метки.
SETS = (ZABEREM,)


def _age_slot(w: int, h: int, pad: int) -> tuple[int, int, int, int]:
    """Прямоугольник под возрастную метку: правый нижний угол внутри безопасной зоны."""
    sh = max(AGE_SLOT_MIN_H, round(min(w, h) * AGE_SLOT_H))
    sw = round(sh * AGE_SLOT_ASPECT)
    return w - pad - sw, h - pad - sh, w - pad, h - pad


def _assert_age_slot_clean(img: Image.Image, box: tuple[int, int, int, int]) -> None:
    """Слот обязан быть чистым фоном. Метка, наложенная поверх текста, — недостоверные сведения
    ровно так же, как её отсутствие: ч. 10.1 ст. 5 ФЗ-38 требует, чтобы она была ВИДНА."""
    crop = img.crop(box)
    diff = ImageChops.difference(crop, Image.new("RGB", crop.size, BG)).convert("L")
    assert diff.getbbox() is None, (
        f"в слот возрастной метки {box} заехал макет — метке негде встать"
    )


def _draw_age_label(img: Image.Image, box: tuple[int, int, int, int]) -> int:
    """Печатает `AGE_LABEL` в зарезервированный угол. Возвращает кегль.

    Вызывается ТОЛЬКО после `_assert_age_slot_clean`: метка садится на чистый фон, а не поверх
    макета. Цвет — `INK`, не `MUTED`: ч. 10.1 ст. 5 ФЗ-38 требует, чтобы знак был хорошо виден,
    и приглушённый серый на бумаге этого не даёт. Прижата вправо-вниз по слоту.
    """
    assert AGE_LABEL is not None
    x0, y0, x1, y1 = box
    font = fit(UNBOUNDED, AGE_LABEL, x1 - x0, y1 - y0)
    d = ImageDraw.Draw(img)
    b = font.getbbox(AGE_LABEL)
    d.text((x1 - (b[2] - b[0]) - b[0], y1 - (b[3] - b[1]) - b[1]), AGE_LABEL, font=font, fill=INK)
    return font.size


def _text_share(img: Image.Image) -> tuple[float, float]:
    """(доля закрашенных пикселей, доля занятых ячеек сетки 25×25) в процентах.

    Первое — точное покрытие краской: у типографики на плоском фоне ВСЁ, что не фон, это текст
    и вордмарк. Второе — грубая сетка, ближе к тому, как площадки считают «площадь под текстом»
    блоками, а не по контуру глифов. Ни то, ни другое НЕ является замером robbi.ai, на который
    ссылается VK: инструмент внешний, его алгоритм нам неизвестен, и порог 20% у VK — запрет.
    """
    diff = ImageChops.difference(img, Image.new("RGB", img.size, BG)).convert("L")
    mask = diff.point(lambda p: 255 if p > 8 else 0)
    ink = mask.histogram()[255]
    total = img.width * img.height

    cells, busy = 25, 0
    for gy in range(cells):
        for gx in range(cells):
            box = (
                gx * img.width // cells,
                gy * img.height // cells,
                (gx + 1) * img.width // cells,
                (gy + 1) * img.height // cells,
            )
            if mask.crop(box).getbbox() is not None:
                busy += 1
    return 100 * ink / total, 100 * busy / (cells * cells)


def _draw_head(
    d: ImageDraw.ImageDraw,
    lines: tuple[str, ...],
    font: ImageFont.FreeTypeFont,
    x: int,
    y: int,
    step: int,
) -> int:
    """Рисует заголовок сверху вниз, последняя строка — розой. Возвращает нижнюю границу."""
    for i, line in enumerate(lines):
        b = font.getbbox(line)
        color = ACCENT_DEEP if i == len(lines) - 1 else INK
        d.text((x - b[0], y - b[1]), line, font=font, fill=color)
        y += step
    return y - step + font.size


def render_stacked(s: Set, w: int, h: int, name: str) -> None:
    """Квадрат и вертикаль: вордмарк сверху, заголовок под ним, подпись внизу.

    Колонкой, а не двумя блоками в ряд: при ширине, близкой к высоте, две колонки дают по
    12-14 знаков в строке, и заголовок рассыпается в лесенку из огрызков.
    """
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)

    pad = round(w * (1 - SAFE) / 2)
    col = w - 2 * pad

    mark_font = fit_mark(round(col * 0.42), round(h * 0.2), round(h * 0.14))
    _, _, mark_w, mark_h, _ = mark_metrics(mark_font)

    head_font = fit_lines(s.head_font, s.head_narrow, col, round(h * 0.11))
    head_step = round(head_font.size * 1.2)
    head_h = head_step * (len(s.head_narrow) - 1) + head_font.size

    sub_font = fit(GOLOS_MED, s.sub, col, max(12, round(head_font.size * 0.42)))

    gap_mark = round(h * 0.055)
    gap_sub = round(h * 0.045)
    block_h = mark_h + gap_mark + head_h + gap_sub + sub_font.size
    y = (h - block_h) // 2

    draw_wordmark(d, mark_font, pad, y)
    y += mark_h + gap_mark

    head_bottom = _draw_head(d, s.head_narrow, head_font, pad, y, head_step)
    y = head_bottom + gap_sub

    sb = sub_font.getbbox(s.sub)
    d.text((pad - sb[0], y - sb[1]), s.sub, font=sub_font, fill=MUTED)

    head_w = max(head_font.getbbox(x)[2] - head_font.getbbox(x)[0] for x in s.head_narrow)
    assert pad + max(head_w, mark_w) <= w - pad, "текст вылез за безопасную зону"
    assert y + sub_font.size <= h - pad, "подпись вылезла вниз"
    assert head_font.size >= MIN_HEAD_PT, (
        f"{name}: заголовок ужался до {head_font.size}pt — нечитаемо, нужен другой формат"
    )
    _save(img, s, name, w, h, pad, mark_font.size, head_font.size)


def render_wide(s: Set, w: int, h: int, name: str) -> None:
    """Горизонталь: заголовок слева, вордмарк справа — та же композиция, что у обложки ВК.

    В широком кадре колонка даёт заголовку длинную строку, а марка занимает правую треть,
    которая иначе осталась бы пустой.
    """
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)

    pad = round(h * (1 - SAFE) / 2)
    gutter = round(w * 0.05)

    mark_font = fit_mark(round(w * 0.3), round(h * 0.6), round(h * 0.42))
    _, _, mark_w, mark_h, _ = mark_metrics(mark_font)

    col = w - 2 * pad - mark_w - gutter
    head_font = fit_lines(s.head_font, s.head_wide, col, round(h * 0.17))
    head_step = round(head_font.size * 1.22)
    head_w = max(head_font.getbbox(x)[2] - head_font.getbbox(x)[0] for x in s.head_wide)

    sub_font = fit(GOLOS_MED, s.sub, col, max(12, round(head_font.size * 0.4)))
    gap_sub = round(h * 0.07)

    head_h = head_step * (len(s.head_wide) - 1) + head_font.size
    block_h = head_h + gap_sub + sub_font.size

    # Колонки центрируем вместе: при выключке по краям справа зияла дыра (урок обложки ВК).
    total = head_w + gutter + mark_w
    x0 = (w - total) // 2
    y = (h - block_h) // 2

    head_top = y
    head_bottom = _draw_head(d, s.head_wide, head_font, x0, y, head_step)
    sy = head_bottom + gap_sub
    sb = sub_font.getbbox(s.sub)
    d.text((x0 - sb[0], sy - sb[1]), s.sub, font=sub_font, fill=MUTED)

    # Марку центрируем по СТРОКАМ ЗАГОЛОВКА, не по холсту: подпись тянет центр блока вниз, и
    # по холсту логотип читается провисшим (owner 2026-08-03, тот же дефект на обложке ВК).
    mark_y = (head_top + head_bottom) // 2 - mark_h // 2
    draw_wordmark(d, mark_font, x0 + head_w + gutter, mark_y)

    assert x0 >= pad, "заголовок вылез влево"
    assert x0 + total <= w - pad, "вордмарк вылез вправо"
    assert mark_y >= 0 and mark_y + mark_h <= h, "вордмарк не помещается по высоте"
    assert sy + sub_font.size <= h - pad, "подпись вылезла вниз"
    assert head_font.size >= MIN_HEAD_PT, (
        f"{name}: заголовок ужался до {head_font.size}pt — нечитаемо, нужен другой формат"
    )
    _save(img, s, name, w, h, pad, mark_font.size, head_font.size)


def _save(
    img: Image.Image, s: Set, name: str, w: int, h: int, pad: int, mark_pt: int, head_pt: int
) -> None:
    slot = ""
    if s.age_slot:
        box = _age_slot(w, h, pad)
        _assert_age_slot_clean(img, box)
        size = f"{box[2] - box[0]}×{box[3] - box[1]} @ ({box[0]},{box[1]})"
        if AGE_LABEL:
            pt = _draw_age_label(img, box)
            slot = f" · метка «{AGE_LABEL}» {size}, {pt}pt"
        else:
            slot = f" · слот ПУСТ {size} — метка НЕ ВЫБРАНА, заливать нельзя"

    out = HERE / s.out_dir / name
    out.parent.mkdir(exist_ok=True)
    img.save(out, "PNG", optimize=True)
    ink, grid = _text_share(img)
    print(
        f"{s.out_dir}/{name}: {w}×{h} · {out.stat().st_size / 1024:.1f} КБ · "
        f"марка {mark_pt}pt, текст {head_pt}pt · краска {ink:.1f}%, сетка {grid:.1f}%{slot}"
    )


if __name__ == "__main__":
    for _s in SETS:
        print(f"── {_s.slug} → {_s.out_dir}/")
        for _w, _h, _name in _s.formats:
            (render_wide if _w > _h else render_stacked)(_s, _w, _h, _name)
