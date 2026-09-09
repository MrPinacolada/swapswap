"""Приёмка скриншотов прода для ПЛАТНЫХ креативов. Падает ассертом на кривом кадре.

    cd marketing && ../backend/.venv/bin/python shot_check.py

ЗАЧЕМ ОТДЕЛЬНЫЙ ФАЙЛ, А НЕ ПРОВЕРКИ ВНУТРИ ГЕНЕРАТОРА. Кадры приходят от владельца пачкой и
задолго до вёрстки: G2 «Одна вещь, из дома» и T2 «Экран в руке» стоят именно на них
(`marketing/ads/2026-09-07-plan/creative-briefs.md` §5). Проверять их в момент рендера поздно -
там уже поздно и переснимать. Этот файл - ПЕРЕДНЯЯ ПОЛОВИНА генератора: он принимает кадр и
отдаёт готовый к вставке экран. ЗАДНЮЮ половину (телефон в ink-рамке, наклон, тень, мега-стек)
не дублирует - она живёт в `vk_ads_zero.py` (`_phone`, `PHONE_TILT`, `SHOT_STATUS_BAR`,
`_flat_shadow`), и вторая её копия однажды разъедется, как разъехались бы вордмарк и колода
(README, «Правила, которые стоили ошибок»). Карточку ленты из кадра режет `brand.card_from_shot`,
здесь она вызывается, а не переписывается.

ЧТО ПРОВЕРЯЕТСЯ МАШИНОЙ (ассерт = отказ, а не предупреждение):
  1. кадр вообще есть;
  2. разрешение ровно из списка допустимых (геометрия в `brand.py` держится долями, но
     соотношение карточки проверяется ассертом, и кадр другого аппарата надо признать явно);
  3. фон непрозрачный (альфа либо отсутствует, либо целиком 255);
  4. светлая тема: поля страницы совпадают с `brand.BG` #f4ebef - по нему `find_card` ищет
     границы карточки сканом, на тёмной теме скан находит не то;
  5. статусбар срезается и его высота меньше 8 % кадра - иначе срезано не то;
  6. для кадров ленты - `brand.card_from_shot`, то есть настоящий ассерт на соотношение карточки;
  7. ЗАПРЕТНАЯ ЗОНА: `keep_above` - доля высоты, ниже которой в кадре есть то, что нельзя
     показывать в платном объявлении. Проверка `assert_crop_hides_forbidden` падает, если
     композиция показывает больше.

ЧТО МАШИНА НЕ ПРОВЕРИТ И ЧТО СМОТРИТ ЧЕЛОВЕК (печатается списком по каждому кадру):
люди в кадре (в т.ч. на фото вещи и в аватарках), чужие товарные знаки, dev-баннеры и не-прод
URL, апскейл. Эти четыре - причина отказа так же, как ассерт, просто их видит только глаз.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from brand import BG, card_from_shot

HERE = Path(__file__).parent

# Допуск на попадание в фон: webp-кадры дают дрейф в 1-2 единицы на канал, скан `find_card`
# в `brand.py` работает с тем же допуском 12.
BG_TOL = 12

# Эталон, под который считаны доли карточки в `brand.py` (карточка 1097×1791, радиус 72 px).
IPHONE_16E_3X = (1170, 2532)
# 6.9" @3x - размер кадров листинга App Store, тот же аппарат класса «большой айфон».
IPHONE_69_3X = (1320, 2868)


@dataclass(frozen=True)
class Shot:
    """Кадр прода: что снять, в каком состоянии и что с ним нельзя показывать.

    `keep_above` - доля высоты кадра. Всё, что НИЖЕ, в платный креатив не попадает. `None` -
    ограничения нет. Это не косметика: у уже лежащего кадра «Отдать» в поле «Название» стоит
    плейсхолдер с чужим товарным знаком, и показать его значит нарушить п. 2.6 правил VK
    («названий, логотипов ... компаний-конкурентов») и правило бренда о чужих знаках в кадре.
    """

    slug: str
    screen: str
    state: str
    sujet: str
    sizes: tuple[tuple[int, int], ...]
    status_bar: int
    path: Path | None = None
    keep_above: float | None = None
    forbidden: str = ""
    manual: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    is_feed_card: bool = False
    required: bool = True


MANUAL_ALWAYS = (
    "людей в кадре нет - ни на фото вещи, ни в аватарках, ни в отражении",
    "чужих товарных знаков и логотипов нет ни на вещи, ни в текстах интерфейса",
    "dev-баннера, dev-токена и не-прод URL в кадре нет",
    "кадр снят экраном, а не увеличен из мелкого (Директ запрещает апскейл прямо)",
)

SHOTS: tuple[Shot, ...] = (
    Shot(
        slug="otdat-filled",
        screen="«Отдать» (UploadItemScreen)",
        state="фото уже добавлено, название/категория/состояние заполнены, кнопка публикации "
        "ещё не нажата",
        sujet="G2 «Одна вещь, из дома» - основной кадр линии отдающих",
        sizes=(IPHONE_16E_3X, IPHONE_69_3X),
        status_bar=0,  # ставится по факту: доля статусбара у 16e и 6.9" разная
        path=None,
        keep_above=None,
        manual=MANUAL_ALWAYS
        + (
            "название вещи в заполненном поле НЕ содержит бренда (ни своего, ни чужого)",
            "фото вещи - без человека, без бирки с логотипом, вещь целиком",
        ),
        notes=(
            "единственный кадр, показывающий, ЧТО от человека требуется; сегодня его нет ни в "
            "одном ассете, и вся линия отдающих держится на словах",
        ),
    ),
    Shot(
        slug="otdat-empty",
        screen="«Отдать» (UploadItemScreen)",
        state="первый шаг, пустой слот «Добавить фото»",
        sujet="G2, альтернативный сюжет «начни с одного фото»",
        sizes=(IPHONE_69_3X,),
        status_bar=150,  # тёмный вырез + часы «09:41» до заголовка «Отдать вещь»
        path=HERE / "photos/store-shots/upload.png",
        keep_above=0.50,
        forbidden="поле «Название» с плейсхолдером, содержащим ЧУЖОЙ ТОВАРНЫЙ ЗНАК "
        "(y≈1494-1639 из 2868). Показывать нельзя: VK п. 2.6 и правило бренда о чужих знаках",
        manual=MANUAL_ALWAYS,
        notes=(
            "кадр УЖЕ ЛЕЖИТ в репозитории и годится ТОЛЬКО с обрезкой по keep_above",
            "видимая часть кадра содержит длинные тире в тексте продукта («вещи ... - то, что "
            "отдала бы подруге»); в копирайте они запрещены, в интерфейсе это факт продукта - "
            "решение о правке текста экрана не наше",
        ),
    ),
    Shot(
        slug="my-items",
        screen="«Мои вещи» (MyItemsScreen)",
        state="карточка вещи в статусе (на проверке / активна)",
        sujet="G3 и ретаргет: отвечает на «а что дальше»",
        sizes=(IPHONE_16E_3X, IPHONE_69_3X),
        status_bar=0,
        path=None,
        manual=MANUAL_ALWAYS,
        required=False,
    ),
    Shot(
        slug="feed-fresh",
        screen="Лента (FeedScreen)",
        state="свежая сборка, вещь на вешалке, карточка целиком",
        sujet="T2 «Экран в руке» - замена устаревшему dress-summer.webp",
        sizes=(IPHONE_16E_3X,),
        status_bar=0,
        path=None,
        is_feed_card=True,
        manual=MANUAL_ALWAYS,
        required=False,
        notes=(
            "живой dress-summer.webp - 725×1568, снят под старую сборку; это НЕ эталонное "
            "разрешение, и доли карточки под него не считаны",
        ),
    ),
)


def _bg_ok(px: tuple[int, ...]) -> bool:
    return all(abs(a - b) <= BG_TOL for a, b in zip(px[:3], BG))


def check(shot: Shot) -> Image.Image:
    """Принимает кадр или падает. Возвращает RGB-изображение целиком (без обрезок)."""
    assert shot.path is not None, (
        f"{shot.slug}: кадра нет. Нужен экран {shot.screen}, состояние: {shot.state}. "
        f"Разрешение - одно из {shot.sizes}, PNG, полный экран без ручной обрезки, светлая тема"
    )
    assert shot.path.exists(), f"{shot.slug}: файла нет по пути {shot.path}"

    im = Image.open(shot.path)
    assert im.size in shot.sizes, (
        f"{shot.slug}: кадр {im.size}, а доли геометрии считаны под {shot.sizes} - "
        "кадр другого аппарата надо признать явно, а не подгонять"
    )
    if "A" in im.getbands():
        lo, hi = im.getchannel("A").getextrema()
        assert (lo, hi) == (255, 255), (
            f"{shot.slug}: в кадре есть прозрачность ({lo}..{hi}) - Директ требует "
            "непрозрачный фон"
        )
    rgb = im.convert("RGB")

    # Светлая тема: поля страницы обязаны совпасть с BG - по нему сканируется карточка.
    y = int(rgb.height * 0.12)
    for x in (2, rgb.width - 3):
        px = rgb.getpixel((x, y))
        assert _bg_ok(px), (
            f"{shot.slug}: поле страницы в ({x},{y}) = {px}, а ожидается фон {BG}. "
            "Либо тёмная тема, либо кадр обрезан по краям"
        )

    assert 0 <= shot.status_bar < rgb.height * 0.08, (
        f"{shot.slug}: статусбар {shot.status_bar} px - это {shot.status_bar / rgb.height:.1%} "
        "кадра, срезано не то"
    )

    if shot.is_feed_card:
        # Настоящий ассерт на соотношение карточки живёт в brand.card_from_shot - зовём его,
        # а не переписываем: копия константы CARD_RATIO_SHOT однажды разъедется.
        card_from_shot(shot.path, 400)

    return rgb


def assert_crop_hides_forbidden(shot: Shot, visible_bottom_px: int, of_height: int) -> None:
    """Падает, если композиция показывает кадр ниже запретной черты `keep_above`."""
    if shot.keep_above is None:
        return
    limit = round(of_height * shot.keep_above)
    assert visible_bottom_px <= limit, (
        f"{shot.slug}: композиция показывает кадр до y={visible_bottom_px}, а ниже y={limit} "
        f"лежит запретное: {shot.forbidden}"
    )


def prepare(shot: Shot) -> Image.Image:
    """Готовый к вставке экран: статусбар срезан, запретная зона отрезана.

    Дальше этот экран уходит в композицию телефона `vk_ads_zero._phone()` - её здесь нет и не
    будет. Если экран получился короче кадра, композиция обязана это учесть: телефон уходит
    навылет за нижний край, и ассерт «телефон должен уходить под нож» в `vk_ads_zero` остаётся
    единственным сторожем того, что кадр не повис в воздухе.
    """
    rgb = check(shot)
    bottom = rgb.height if shot.keep_above is None else round(rgb.height * shot.keep_above)
    assert_crop_hides_forbidden(shot, bottom, rgb.height)
    assert bottom - shot.status_bar > rgb.height * 0.25, (
        f"{shot.slug}: после срезов остаётся {bottom - shot.status_bar} px из {rgb.height} - "
        "экрана почти не видно, кадр надо переснять, а не докручивать обрезку"
    )
    return rgb.crop((0, shot.status_bar, rgb.width, bottom))


if __name__ == "__main__":
    missing, bad, ok = [], [], []
    for s in SHOTS:
        head = f"[{s.slug}] {s.sujet}"
        if s.path is None:
            missing.append(s)
            print(f"✗ {head}\n    НЕТ КАДРА. Снять: {s.screen}, состояние: {s.state}")
            print(f"    разрешение: {' или '.join(f'{w}×{h}' for w, h in s.sizes)}, PNG, "
                  f"полный экран без ручной обрезки, светлая тема")
            continue
        try:
            screen = prepare(s)
        except AssertionError as e:
            bad.append(s)
            print(f"✗ {head}\n    ОТКАЗ: {e}")
            continue
        ok.append(s)
        note = f", видимая часть до {s.keep_above:.0%} высоты" if s.keep_above else ""
        print(f"✓ {head}\n    {s.path.relative_to(HERE)} → экран {screen.size}{note}")
        if s.forbidden:
            print(f"    запретная зона: {s.forbidden}")
        for n in s.notes:
            print(f"    · {n}")
        print("    глазами: " + "; ".join(s.manual))

    print(
        f"\nитого: принято {len(ok)}, отказано {len(bad)}, не снято {len(missing)} "
        f"(обязательных без кадра: {sum(1 for s in missing if s.required)})"
    )
