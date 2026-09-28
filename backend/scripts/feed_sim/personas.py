"""50 синтетических людей для проверки ленты Shop (владелец 28.09).

Не 50 случайных векторов: случайные вкусы выходят «слегка всё» и похожи друг на друга. Здесь
решётка архетипов, каждый бьёт в свой механизм ленты:

| код | архетип                       | сколько | что проверяет                              |
|-----|-------------------------------|---------|--------------------------------------------|
| N   | узкий вкус: категория + цвет  | 5       | базовую учёбу                              |
| C   | только цвет                   | 4       | цвет поперёк категорий                     |
| S   | стиль                         | 5       | стиль, принт, силуэт                       |
| P   | цена                          | 4       | коридор цены, люкс против масс-маркета     |
| B   | верна магазину                | 3       | вкус по магазину, бренд внутри магазина    |
| Z   | размер                        | 3       | размер с фильтром и без                    |
| H   | «всё, кроме X»                | 4       | минусы                                     |
| O   | всеядная                      | 2       | не схлопнуть разнообразие                  |
| F   | придирчивая                   | 3       | мало сигнала                               |
| R   | шум, вкуса нет                | 3       | не выдумать вкус                           |
| D   | дрейф с третьей сессии        | 4       | переучивание                               |
| K   | Kids: пол, рост, двое детей   | 10      | детская линия                              |

Словарь — наш: атомики `categories.key`, семьи цвета `shop_color_map`, оси Sonnet
(`moderation._ATTR_ENUMS`), магазины по `connector_key`. Оси `vendor` и `words` ленте не видны
(см. `model.HIDDEN_AXES`). Магазин, которого нет в каталоге, просто молчит.

Вкусы написаны вручную под реальный ассортимент (снятие 28.09: The Cultt — люкс-ресейл с
медианой 103 тыс. ₽, Спортмастер, Love Republic, SELA, Ostin, Finn Flare, Эконика), а не
сгенерированы: так их можно прочитать и поправить до прогона.
"""

from __future__ import annotations

from typing import Any

from .model import Persona, Taste

CULTT = "admitad_thecultt"
SPORT = "admitad_sportmaster"
LOVE = "admitad_love_republic"
SELA = "admitad_sela"
OSTIN = "admitad_ostin"
FINN = "admitad_finn_flare"
EKONIKA = "admitad_ekonika"

MSK, SPB, KZN = "Москва", "Санкт-Петербург", "Казань"


def T(
    *,
    lo: int | None = None,
    hi: int | None = None,
    top: int | None = None,
    cheap: float = 0.0,
    **axes: dict[str, float],
) -> Taste:
    return Taste(prefs=axes, price_lo=lo, price_hi=hi, price_max=top, cheap_penalty=cheap)


def P(pid: str, name: str, about: str, taste: Taste, **kw: Any) -> Persona:
    archetype = {
        "N": "узкий вкус",
        "C": "цвет",
        "S": "стиль",
        "P": "цена",
        "B": "магазин",
        "Z": "размер",
        "H": "всё, кроме X",
        "O": "всеядная",
        "F": "придирчивая",
        "R": "шум",
        "D": "дрейф",
        "K": "детская",
    }[pid[0]]
    kw.setdefault("position", "kids" if pid.startswith("K") else "main")
    kw.setdefault("city", MSK)
    return Persona(id=pid, name=name, about=about, archetype=archetype, taste=taste, **kw)


NOISE = T()

PERSONAS: tuple[Persona, ...] = (
    # ── N: узкий вкус ─────────────────────────────────────────────────────────────────────────
    P(
        "N01",
        "Лиза, 27",
        "Платья-миди, чёрные и бежевые, Love Republic.",
        T(
            lo=2500,
            hi=7000,
            top=12_000,
            atom={"DRESSES_DRESSES": 2.0, "DRESSES_JUMPSUITS": 0.5},
            group={"FOOTWEAR": -0.6, "BAGS": -0.6, "OUTERWEAR": -0.4},
            color={"BLACK": 1.0, "BEIGE": 0.8, "PINK": -0.8},
            length={"MIDI": 0.8, "MAXI": 0.3},
            store={LOVE: 0.5},
        ),
        sizes=("APPAREL_44",),
        like_rate=0.04,
    ),
    P(
        "N02",
        "Оля, 33",
        "Белые кеды и кроссовки.",
        T(
            lo=3000,
            hi=12_000,
            top=18_000,
            atom={"FOOTWEAR_SNEAKERS": 2.2},
            color={"WHITE": 1.3, "BEIGE": 0.4, "BLACK": -0.3},
            vendor={"Puma": 0.3, "Kappa": -0.3},
        ),
        city=SPB,
        sizes=("SHOE_38",),
        like_rate=0.04,
    ),
    P(
        "N03",
        "Дарина, 24",
        "Джинсы мом и широкие, никаких скинни.",
        T(
            lo=1500,
            hi=5000,
            top=8000,
            atom={"BOTTOMS_JEANS": 2.0, "BOTTOMS_PANTS": 0.4},
            silhouette={"MOM": 1.0, "WIDE": 0.8, "STRAIGHT": 0.3, "SKINNY": -1.2},
            color={"DENIM": 0.5, "BLUE": 0.5, "LIGHT_BLUE": 0.5},
            words={"джинс": 0.4},
        ),
        city=KZN,
        sizes=("APPAREL_42",),
        like_rate=0.05,
    ),
    P(
        "N04",
        "Вера, 38",
        "Пальто и тренчи, беж и коричневый, шерсть.",
        T(
            lo=5000,
            hi=20_000,
            top=35_000,
            atom={"OUTERWEAR_COATS": 2.0, "OUTERWEAR_RAINCOATS": 1.2, "OUTERWEAR_BLAZERS": 0.6},
            color={"BEIGE": 1.0, "BROWN": 0.6, "BLACK": 0.4},
            style={"CLASSIC": 0.8},
            words={"шерст": 0.6},
        ),
        sizes=("APPAREL_46",),
        like_rate=0.04,
    ),
    P(
        "N05",
        "Настя, 29",
        "Сумки, но не люкс: до 7 тысяч.",
        T(
            lo=1500,
            hi=7000,
            top=10_000,
            atom={"BAGS_BAGS": 2.0, "BAGS_CLUTCHES": 0.6, "BAGS_BACKPACKS": 0.3},
            color={"BLACK": 0.5, "BROWN": 0.6},
        ),
        city=SPB,
        like_rate=0.03,
    ),
    # ── C: цвет ───────────────────────────────────────────────────────────────────────────────
    P(
        "C01",
        "Соня, 22",
        "Пастель: розовый, голубой, сиреневый.",
        T(
            lo=1000,
            hi=5000,
            top=8000,
            color={
                "PINK": 1.2,
                "LIGHT_BLUE": 1.0,
                "PURPLE": 0.6,
                "YELLOW": 0.4,
                "BLACK": -0.8,
                "BROWN": -0.6,
            },
            style={"ROMANTIC": 0.4},
        ),
        sizes=("APPAREL_42", "SHOE_37"),
    ),
    P(
        "C02",
        "Ира, 31",
        "Всё чёрное.",
        T(
            lo=2000,
            hi=9000,
            top=14_000,
            color={
                "BLACK": 1.8,
                "GREY": 0.3,
                "PINK": -1.0,
                "YELLOW": -1.0,
                "ORANGE": -1.0,
                "MULTI": -0.8,
            },
            style={"MINIMAL": 0.4},
        ),
        city=KZN,
        sizes=("APPAREL_44", "SHOE_38"),
    ),
    P(
        "C03",
        "Марина, 45",
        "Земляные: беж, коричневый, хаки; шерсть и трикотаж.",
        T(
            lo=3000,
            hi=15_000,
            top=25_000,
            color={
                "BEIGE": 1.2,
                "BROWN": 1.2,
                "GREEN": 0.5,
                "WHITE": 0.3,
                "PINK": -0.8,
                "PURPLE": -0.6,
            },
            material={"KNIT": 0.4},
            words={"шерст": 0.5, "кашемир": 0.5},
        ),
        city=SPB,
        sizes=("APPAREL_48", "SHOE_39"),
    ),
    P(
        "C04",
        "Катя, 26",
        "Яркое: красный, оранжевый, жёлтый.",
        T(
            lo=1500,
            hi=6000,
            top=10_000,
            color={
                "RED": 1.0,
                "ORANGE": 1.0,
                "YELLOW": 0.8,
                "GREEN": 0.6,
                "MULTI": 0.5,
                "GREY": -0.8,
                "BEIGE": -0.6,
                "BLACK": -0.6,
            },
            style={"BOLD": 0.6},
        ),
        sizes=("APPAREL_44", "SHOE_38"),
    ),
    # ── S: стиль ──────────────────────────────────────────────────────────────────────────────
    P(
        "S01",
        "Полина, 30",
        "Романтика: цветы, кружево, платья и юбки.",
        T(
            lo=2000,
            hi=7000,
            top=11_000,
            style={"ROMANTIC": 1.5, "SPORTY": -1.0},
            print={"FLORAL": 1.0, "POLKA_DOT": 0.6},
            material={"LACE": 0.8, "SATIN": 0.5},
            atom={"DRESSES_DRESSES": 0.8, "BOTTOMS_SKIRTS": 0.6},
            store={LOVE: 0.4},
            words={"кружев": 0.8, "цветоч": 0.6},
        ),
        sizes=("APPAREL_44",),
    ),
    P(
        "S02",
        "Маша, 25",
        "Спорт-кэжуал: худи, кроссовки, легинсы; Adidas и Puma, не Demix.",
        T(
            lo=1500,
            hi=8000,
            top=12_000,
            style={"SPORTY": 1.4, "CASUAL": 0.6},
            atom={
                "TOPS_HOODIES": 1.0,
                "FOOTWEAR_SNEAKERS": 0.8,
                "BOTTOMS_LEGGINGS": 0.6,
                "TOPS_TSHIRTS": 0.4,
            },
            store={SPORT: 0.5},
            vendor={"Adidas": 0.6, "Puma": 0.5, "Demix": -0.5},
            words={"флис": 0.3},
        ),
        city=KZN,
        sizes=("APPAREL_44", "SHOE_39"),
    ),
    P(
        "S03",
        "Елена, 41",
        "Классика для офиса: жакеты, рубашки, брюки, лодочки.",
        T(
            lo=3000,
            hi=15_000,
            top=25_000,
            style={"CLASSIC": 1.4, "MINIMAL": 0.5, "SPORTY": -0.8},
            atom={
                "OUTERWEAR_BLAZERS": 1.0,
                "TOPS_SHIRTS": 0.8,
                "BOTTOMS_PANTS": 0.8,
                "FOOTWEAR_SHOES": 0.6,
                "BOTTOMS_SKIRTS": 0.4,
            },
            silhouette={"PENCIL": 0.6, "STRAIGHT": 0.6},
            print={"SOLID": 0.3, "ANIMAL": -1.0, "GRAPHIC": -1.0},
        ),
        sizes=("APPAREL_46", "SHOE_38"),
    ),
    P(
        "S04",
        "Женя, 28",
        "Минимализм: однотон, белый-серый-чёрный, оверсайз.",
        T(
            lo=2500,
            hi=12_000,
            top=20_000,
            style={"MINIMAL": 1.4, "CLASSIC": 0.3, "BOLD": -0.6},
            print={"SOLID": 0.8, "FLORAL": -0.8, "GRAPHIC": -0.8, "ANIMAL": -1.0},
            color={"WHITE": 0.5, "GREY": 0.5, "BLACK": 0.4, "BEIGE": 0.4, "MULTI": -1.0},
            fit={"OVERSIZE": 0.4},
            words={"оверсайз": 0.4},
        ),
        city=SPB,
        sizes=("APPAREL_44", "SHOE_39"),
    ),
    P(
        "S05",
        "Аля, 23",
        "Дерзко: леопард, кожа, металлик.",
        T(
            lo=1500,
            hi=8000,
            top=14_000,
            style={"BOLD": 1.4, "ROMANTIC": -0.4},
            print={"ANIMAL": 1.0, "GRAPHIC": 0.6},
            material={"LEATHER": 0.8},
            color={"METALLIC": 0.8, "RED": 0.4},
            words={"леопард": 0.8, "кожан": 0.6},
        ),
        sizes=("APPAREL_42", "SHOE_37"),
    ),
    # ── P: цена ───────────────────────────────────────────────────────────────────────────────
    P(
        "P01",
        "Юля, 20",
        "Студентка: до 1 500, ставит потолок 2 000 в фильтре.",
        T(
            hi=1500,
            top=2500,
            atom={"TOPS_TSHIRTS": 0.4, "BOTTOMS_JEANS": 0.3, "TOPS_HOODIES": 0.3},
            store={OSTIN: 0.4, SELA: 0.3},
        ),
        city=KZN,
        sizes=("APPAREL_42", "SHOE_37"),
        filter_price_max=2000,
    ),
    P(
        "P02",
        "Света, 35",
        "Средний бюджет, до 4 000, фильтром не пользуется.",
        T(
            hi=4000,
            top=6000,
            atom={"DRESSES_DRESSES": 0.3, "TOPS_SWEATERS": 0.4},
        ),
        sizes=("APPAREL_46", "SHOE_38"),
    ),
    P(
        "P03",
        "Карина, 34",
        "Люкс-ресейл: Chanel, Bottega, The Row; логомания — нет.",
        T(
            lo=40_000,
            hi=250_000,
            cheap=1.2,
            store={CULTT: 1.2},
            vendor={
                "Chanel": 0.8,
                "Bottega Veneta": 0.7,
                "The Row": 0.8,
                "Loewe": 0.6,
                "Louis Vuitton": -0.3,
                "Gucci": -0.4,
            },
            atom={"BAGS_BAGS": 1.0, "FOOTWEAR_SHOES": 0.4},
            style={"MINIMAL": 0.6, "CLASSIC": 0.6, "BOLD": -0.5},
        ),
        like_rate=0.05,
    ),
    P(
        "P04",
        "Анна, 39",
        "Премиум без люкса, 8–25 тысяч: сапоги, пальто, кожа и замша.",
        T(
            lo=8000,
            hi=25_000,
            top=40_000,
            cheap=0.6,
            store={EKONIKA: 0.8, FINN: 0.3},
            atom={"FOOTWEAR_BOOTS": 0.8, "OUTERWEAR_COATS": 0.8},
            material={"LEATHER": 0.6, "SUEDE": 0.5},
            words={"замш": 0.5},
        ),
        city=SPB,
        sizes=("APPAREL_46", "SHOE_38"),
        like_rate=0.05,
    ),
    # ── B: магазин ────────────────────────────────────────────────────────────────────────────
    P(
        "B01",
        "Кристина, 26",
        "Только Love Republic.",
        T(
            lo=2000,
            hi=8000,
            top=12_000,
            store={LOVE: 2.0, SPORT: -0.5, CULTT: -0.5, OSTIN: -0.5, SELA: -0.5},
            atom={"DRESSES_DRESSES": 0.3},
        ),
        sizes=("APPAREL_42", "SHOE_37"),
    ),
    P(
        "B02",
        "Тоня, 36",
        "Finn Flare и Эконика.",
        T(
            lo=2000,
            hi=20_000,
            top=30_000,
            store={FINN: 1.5, EKONIKA: 1.2},
            color={"BEIGE": 0.3, "GREY": 0.3},
            style={"CLASSIC": 0.4},
        ),
        city=KZN,
        sizes=("APPAREL_48", "SHOE_39"),
    ),
    P(
        "B03",
        "Даша, 30",
        "Спортмастер, аутдор: Columbia, Outventure, Northland.",
        T(
            lo=3000,
            hi=20_000,
            top=30_000,
            store={SPORT: 1.2},
            vendor={"Columbia": 0.8, "Outventure": 0.6, "Northland": 0.6, "Demix": -0.3},
            atom={"OUTERWEAR_PUFFERS": 0.8, "OUTERWEAR_JACKETS": 0.8, "FOOTWEAR_BOOTS": 0.5},
            words={"треккинг": 0.6, "пухов": 0.4, "мембран": 0.4},
        ),
        city=SPB,
        sizes=("APPAREL_46", "SHOE_39"),
    ),
    # ── Z: размер ─────────────────────────────────────────────────────────────────────────────
    P(
        "Z01",
        "Людмила, 52",
        "Размер 54–56, ставит его в фильтре.",
        T(
            lo=2000,
            hi=8000,
            top=12_000,
            atom={"DRESSES_DRESSES": 0.4, "TOPS_SWEATERS": 0.5, "BOTTOMS_PANTS": 0.4},
            style={"CLASSIC": 0.4},
        ),
        sizes=("APPAREL_54", "APPAREL_56", "SHOE_39"),
        filter_sizes=True,
    ),
    P(
        "Z02",
        "Ника, 28",
        "Обувь 41, фильтром не пользуется.",
        T(
            lo=2000,
            hi=9000,
            top=14_000,
            atom={"FOOTWEAR_SHOES": 1.2, "FOOTWEAR_BOOTS": 1.0, "FOOTWEAR_SNEAKERS": 0.8},
        ),
        city=KZN,
        sizes=("SHOE_41", "APPAREL_46"),
    ),
    P(
        "Z03",
        "Лера, 19",
        "Размер 40, короткое; ставит размеры в фильтре.",
        T(
            lo=1000,
            hi=4000,
            top=6000,
            atom={"TOPS_TOPS": 0.6, "BOTTOMS_SKIRTS": 0.6},
            length={"CROPPED": 0.6, "SHORT": 0.4},
        ),
        city=SPB,
        sizes=("APPAREL_40", "SHOE_36"),
        filter_sizes=True,
    ),
    # ── H: всё, кроме X ───────────────────────────────────────────────────────────────────────
    P(
        "H01",
        "Рита, 32",
        "Берёт многое, но розовое никогда.",
        T(top=20_000, color={"PINK": -2.0, "PURPLE": -0.6}),
        sizes=("APPAREL_44", "SHOE_38"),
        like_rate=0.18,
    ),
    P(
        "H02",
        "Инна, 44",
        "Ненавидит спорт.",
        T(
            top=20_000,
            style={"SPORTY": -2.0},
            store={SPORT: -1.5},
            atom={"TOPS_HOODIES": -1.0, "BOTTOMS_LEGGINGS": -1.0, "FOOTWEAR_SNEAKERS": -0.8},
        ),
        city=SPB,
        sizes=("APPAREL_48", "SHOE_39"),
        like_rate=0.15,
    ),
    P(
        "H03",
        "Зоя, 37",
        "Не выносит принты, особенно леопард.",
        T(
            top=20_000,
            print={"ANIMAL": -2.5, "GRAPHIC": -1.5, "FLORAL": -0.6},
            words={"леопард": -2.0, "принт": -0.8},
        ),
        city=KZN,
        sizes=("APPAREL_46", "SHOE_38"),
        like_rate=0.15,
    ),
    P(
        "H04",
        "Галя, 48",
        "Ничего короткого и облегающего.",
        T(
            lo=2000,
            hi=12_000,
            top=20_000,
            length={"CROPPED": -1.5, "SHORT": -1.2},
            fit={"SLIM": -0.8},
            silhouette={"SKINNY": -1.5},
            atom={"BOTTOMS_SHORTS": -1.5, "BOTTOMS_LEGGINGS": -1.0, "TOPS_TOPS": -0.6},
        ),
        sizes=("APPAREL_50", "SHOE_39"),
        like_rate=0.15,
    ),
    # ── O: всеядная ───────────────────────────────────────────────────────────────────────────
    P(
        "O01",
        "Таня, 29",
        "Сохраняет треть ленты, чуть больше платья и сумки.",
        T(top=15_000, atom={"DRESSES_DRESSES": 0.3}, group={"BAGS": 0.3}),
        sizes=("APPAREL_44", "SHOE_38"),
        like_rate=0.35,
        decisiveness=1.2,
    ),
    P(
        "O02",
        "Люба, 34",
        "Сохраняет 40 %, чуть больше обувь.",
        T(top=10_000, group={"FOOTWEAR": 0.3}),
        city=KZN,
        sizes=("APPAREL_46", "SHOE_39"),
        like_rate=0.40,
        decisiveness=1.2,
    ),
    # ── F: придирчивая ────────────────────────────────────────────────────────────────────────
    P(
        "F01",
        "Алиса, 31",
        "Одно из пятидесяти: пальто, серое или чёрное, шерсть или кашемир.",
        T(
            lo=8000,
            hi=30_000,
            top=45_000,
            atom={"OUTERWEAR_COATS": 1.2},
            color={"BLACK": 0.6, "GREY": 0.5},
            words={"шерст": 0.8, "кашемир": 1.0},
        ),
        sizes=("APPAREL_44", "SHOE_38"),
        like_rate=0.02,
    ),
    P(
        "F02",
        "Мила, 27",
        "Одно из сорока: вязаные свитеры оверсайз.",
        T(
            lo=1500,
            hi=8000,
            top=12_000,
            atom={"TOPS_SWEATERS": 1.2},
            color={"BEIGE": 0.5, "WHITE": 0.4, "GREY": 0.4},
            words={"вязан": 0.8, "оверсайз": 0.6},
        ),
        city=SPB,
        sizes=("APPAREL_44",),
        like_rate=0.025,
    ),
    P(
        "F03",
        "Эля, 35",
        "Одно из пятидесяти: сапоги, замша или кожа.",
        T(
            lo=5000,
            hi=25_000,
            top=35_000,
            atom={"FOOTWEAR_BOOTS": 1.5},
            material={"SUEDE": 0.8, "LEATHER": 0.6},
            words={"замш": 0.8},
        ),
        city=KZN,
        sizes=("SHOE_38",),
        like_rate=0.02,
    ),
    # ── R: шум ────────────────────────────────────────────────────────────────────────────────
    P("R01", "Ксюша, 24", "Свайпает наугад, 15 % сердец.", NOISE, like_rate=0.15, quirk=0.0),
    P(
        "R02",
        "Вика, 29",
        "Свайпает наугад, 30 % сердец.",
        NOISE,
        city=SPB,
        like_rate=0.30,
        quirk=0.0,
    ),
    P(
        "R03",
        "Зарина, 33",
        "Свайпает наугад, 8 % сердец.",
        NOISE,
        city=KZN,
        like_rate=0.08,
        quirk=0.0,
    ),
    # ── D: дрейф с третьей сессии ─────────────────────────────────────────────────────────────
    P(
        "D01",
        "Надя, 30",
        "Сначала пуховики и свитеры, с третьего дня собирается в отпуск: платья, шорты, сандалии.",
        T(
            lo=1500,
            hi=12_000,
            top=18_000,
            atom={"OUTERWEAR_PUFFERS": 1.5, "TOPS_SWEATERS": 0.8},
            words={"пухов": 0.5, "флис": 0.3},
        ),
        drift=T(
            lo=1500,
            hi=8000,
            top=12_000,
            atom={
                "DRESSES_DRESSES": 1.5,
                "DRESSES_SUNDRESSES": 1.2,
                "BOTTOMS_SHORTS": 0.8,
                "FOOTWEAR_SANDALS": 0.8,
                "OUTERWEAR_PUFFERS": -0.8,
            },
        ),
        drift_from=3,
        sizes=("APPAREL_44", "SHOE_38"),
    ),
    P(
        "D02",
        "Алёна, 27",
        "Платья → брюки и джинсы.",
        T(
            lo=2000,
            hi=7000,
            top=10_000,
            atom={"DRESSES_DRESSES": 1.8, "BOTTOMS_SKIRTS": 0.6},
        ),
        drift=T(
            lo=2000,
            hi=7000,
            top=10_000,
            atom={"BOTTOMS_PANTS": 1.8, "BOTTOMS_JEANS": 0.8, "DRESSES_DRESSES": -0.5},
        ),
        drift_from=3,
        city=SPB,
        sizes=("APPAREL_42", "SHOE_37"),
    ),
    P(
        "D03",
        "Оксана, 36",
        "Чёрное → цветное.",
        T(lo=2000, hi=9000, top=14_000, color={"BLACK": 1.5, "GREY": 0.3}),
        drift=T(
            lo=2000,
            hi=9000,
            top=14_000,
            color={"RED": 1.0, "GREEN": 1.0, "YELLOW": 0.8, "BLACK": -0.5},
        ),
        drift_from=3,
        city=KZN,
        sizes=("APPAREL_46", "SHOE_38"),
    ),
    P(
        "D04",
        "Дина, 25",
        "Love Republic → Спортмастер (начала бегать).",
        T(lo=2000, hi=8000, top=12_000, store={LOVE: 1.5}),
        drift=T(
            lo=2000,
            hi=10_000,
            top=14_000,
            store={SPORT: 1.5, LOVE: -0.3},
            words={"бег": 0.6},
        ),
        drift_from=3,
        sizes=("APPAREL_42", "SHOE_38"),
    ),
    # ── K: детская ────────────────────────────────────────────────────────────────────────────
    P(
        "K01",
        "Мама Миши, 3 года",
        "Мальчик, рост 98–104, обувь 25–26; динозавры и машинки.",
        T(
            lo=500,
            hi=2500,
            top=4000,
            kid_gender={"BOY": 1.5, "UNISEX": 0.3, "GIRL": -2.0},
            atom={"KIDS_TOPS": 0.4, "KIDS_BOTTOMS": 0.4, "KIDS_FOOTWEAR": 0.3},
            words={"динозавр": 0.8, "машин": 0.6},
        ),
        sizes=("KIDS_H_98", "KIDS_H_104", "KIDS_S_25", "KIDS_S_26"),
    ),
    P(
        "K02",
        "Мама Сони, 7 лет",
        "Девочка, рост 122–128, платья, розовый и сиреневый; ставит размеры в фильтре.",
        T(
            lo=700,
            hi=3000,
            top=5000,
            kid_gender={"GIRL": 1.5, "UNISEX": 0.2, "BOY": -2.0},
            atom={"KIDS_DRESSES": 1.0},
            color={"PINK": 0.6, "PURPLE": 0.5},
            words={"единорог": 0.8, "принцесс": 0.4},
        ),
        city=SPB,
        sizes=("KIDS_H_122", "KIDS_H_128", "KIDS_S_31"),
        filter_sizes=True,
    ),
    P(
        "K03",
        "Мама Лёвы (2) и Евы (9)",
        "Двое детей разного роста и пола: верхняя одежда и обувь.",
        T(
            lo=1000,
            hi=6000,
            top=9000,
            kid_gender={"BOY": 0.8, "GIRL": 0.8, "UNISEX": 0.5},
            atom={"KIDS_OUTERWEAR": 1.0, "KIDS_FOOTWEAR": 0.8},
        ),
        city=KZN,
        sizes=("KIDS_H_92", "KIDS_H_134", "KIDS_S_23", "KIDS_S_33"),
    ),
    P(
        "K04",
        "Мама Тимура, 11 лет",
        "Мальчик-спортсмен, рост 146–152, обувь 36; Спортмастер.",
        T(
            lo=1500,
            hi=7000,
            top=10_000,
            kid_gender={"BOY": 1.2, "GIRL": -1.5},
            store={SPORT: 0.8},
            style={"SPORTY": 0.8},
            atom={"KIDS_FOOTWEAR": 0.6, "KIDS_TOPS": 0.4},
        ),
        sizes=("KIDS_H_146", "KIDS_H_152", "KIDS_S_36"),
    ),
    P(
        "K05",
        "Бабушка Ани, 5 лет",
        "Подарки внучке: нарядные платья и верхняя одежда.",
        T(
            lo=1500,
            hi=5000,
            top=8000,
            kid_gender={"GIRL": 1.2, "BOY": -1.5},
            atom={"KIDS_DRESSES": 1.2, "KIDS_OUTERWEAR": 0.6},
        ),
        city=SPB,
        sizes=("KIDS_H_110", "KIDS_H_116"),
        like_rate=0.05,
    ),
    P(
        "K06",
        "Мама Вани, 1 год",
        "Малыш, рост 74–86: комбинезоны и боди из хлопка, Ostin и SELA.",
        T(
            lo=300,
            hi=2000,
            top=3500,
            kid_gender={"BOY": 0.8, "UNISEX": 0.8, "GIRL": -1.0},
            atom={"KIDS_CLOTHING": 1.0, "KIDS_TOPS": 0.5},
            store={OSTIN: 0.4, SELA: 0.4},
            words={"хлоп": 0.6},
        ),
        sizes=("KIDS_H_74", "KIDS_H_80", "KIDS_H_86"),
    ),
    P(
        "K07",
        "Мама Алисы, 14 лет",
        "Подросток, рост 158–164, обувь 37: оверсайз, джинсы, худи.",
        T(
            lo=1000,
            hi=5000,
            top=8000,
            kid_gender={"GIRL": 1.0, "BOY": -1.0},
            style={"CASUAL": 0.6, "BOLD": 0.4},
            atom={"KIDS_TOPS": 0.6, "KIDS_BOTTOMS": 0.6},
            words={"оверсайз": 0.6},
        ),
        city=KZN,
        sizes=("KIDS_H_158", "KIDS_H_164", "KIDS_S_37"),
    ),
    P(
        "K08",
        "Мама Полины, 4 года",
        "Экономно: до 1 200, ставит потолок 1 500 в фильтре; Ostin и SELA.",
        T(
            hi=1200,
            top=2000,
            kid_gender={"GIRL": 1.0, "BOY": -1.0},
            store={OSTIN: 0.5, SELA: 0.4},
        ),
        sizes=("KIDS_H_104", "KIDS_H_110", "KIDS_S_27"),
        filter_price_max=1500,
        like_rate=0.08,
    ),
    P(
        "K09",
        "Мама Саши и Маши, 6 лет",
        "Близнецы, мальчик и девочка, рост 116–122: мембрана, флис, обувь.",
        T(
            lo=1000,
            hi=6000,
            top=9000,
            kid_gender={"BOY": 0.9, "GIRL": 0.9, "UNISEX": 0.5},
            atom={"KIDS_OUTERWEAR": 0.8, "KIDS_FOOTWEAR": 0.8},
            words={"флис": 0.4, "мембран": 0.6},
        ),
        city=SPB,
        sizes=("KIDS_H_116", "KIDS_H_122"),
    ),
    P(
        "K10",
        "Мама Димы (шум)",
        "Детская лента наугад, 12 % сердец.",
        NOISE,
        like_rate=0.12,
        quirk=0.0,
    ),
)


def by_id(ids: str | None) -> tuple[Persona, ...]:
    """`None` — все; иначе через запятую: `N01,K02` или архетипы одной буквой: `N,K`."""
    if not ids:
        return PERSONAS
    want = [x.strip() for x in ids.split(",") if x.strip()]
    return tuple(p for p in PERSONAS if p.id in want or p.id[0] in want)
