"""Профили знаков зодиака для рубрики канала (D-184, спека tg-autopost §18.3).

Профили лежат в репозитории (`assets/autopost/zodiac-profiles.json`) и правятся только через PR:
загрузчик читает файл при импорте и роняет процесс, если профиль кривой. Что проверяется:
ровно 12 знаков с ключами из `models.autopost.ZODIAC_SIGN_KEYS`; даты покрывают год без дыр и
пересечений (29 февраля у Рыб, Козерог через Новый год); коды цветов, материалов, стилей, форм и
принтов (и исключений) только из словарей разметки (`fashion/vocab.VALUES`); веса в сумме 1;
тексты (архетип, правило hero, слова для CRM) проходят линт подписи плюс основы гороскопа
(`placeholders.ZODIAC_BANNED_STEMS`), архетип без обращения на «ты» и без длинного тире.

Знак считается от календарной даты поста по Москве, не от даты рождения человека: ПД здесь нет.

Скор вещи под знак (§18.3): `score = 0.5·style + 0.3·material + 0.2·color` по признакам Sonnet
(`shop_product_features`), без признаков 0, `PLAIN` нейтрален. Исключения знака (`avoid`) —
жёсткий фильтр пула с порогом на группу (`apply_exclusions`), скор — бонус и выбор hero.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from app.models.autopost import ZODIAC_SIGN_KEYS
from app.models.enums import AutopostKind
from app.models.shop_product_features import ShopProductFeatures
from app.services.autopost import placeholders, wording
from app.services.autopost.geometry import CREATIVES_DIR
from app.services.fashion import vocab

PROFILES_PATH: Final = CREATIVES_DIR / "zodiac-profiles.json"
#: Значение принта «однотонное»: нейтрально для `style_part` (принт не даёт бонуса).
SOLID: Final = "SOLID"
#: Вид материала «обычная матовая ткань»: нейтрален (0.3 вместо 0 или 1).
PLAIN: Final = "PLAIN"
PLAIN_MATERIAL_PART: Final = 0.3
#: Части `style_part` по убыванию: стиль-архетип, принт знака, форма знака.
STYLE_TAG_PART: Final = 1.0
PRINT_PART: Final = 0.7
SHAPE_PART: Final = 0.5
SECONDARY_COLOR_PART: Final = 0.5
#: Основной цвет из базы знака (`neutrals`): допустимо, но знаком не читается.
NEUTRAL_COLOR_PART: Final = 0.4

#: Обращение на «ты» в архетипе запрещено (§18.3): архетип описывает знак, а не читательницу.
_SECOND_PERSON_RE = re.compile(r"\b(?:ты|тебе|тебя|тобой|тво[йяеёи][а-яё]*)\b", re.IGNORECASE)
_SHAPE_VALUES: Final[frozenset[str]] = frozenset(
    vocab.VALUES[vocab.AXIS_FIT]
    + vocab.VALUES[vocab.AXIS_SILHOUETTE]
    + vocab.VALUES[vocab.AXIS_LENGTH]
)


class ProfileError(ValueError):
    """Профили не прошли проверку при загрузке; текст — что именно."""


# ── форма файла (pydantic) ────────────────────────────────────────────────────────────────────


class _Avoid(BaseModel):
    model_config = ConfigDict(extra="forbid")

    colors: list[str] = Field(default_factory=list)
    prints: list[str] = Field(default_factory=list)
    materials: list[str] = Field(default_factory=list)
    styles: list[str] = Field(default_factory=list)


class _Words(BaseModel):
    model_config = ConfigDict(extra="forbid")

    colors: str
    materials: str
    style: str
    avoid: str
    #: База знака словами («белый, серый»); в подпись не идёт, стилисту как разрешённый фон.
    neutrals: str = ""


class _Sign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    name_gen: str
    name_dat: str
    glyph: str = Field(min_length=1, max_length=1)
    starts: str = Field(pattern=r"^\d{2}-\d{2}$")
    ends: str = Field(pattern=r"^\d{2}-\d{2}$")
    palette: list[str] = Field(min_length=5, max_length=5)
    #: Фирменные цвета знака: их называет подпись, и главная вещь обязана быть в одном из них
    #: (владелец 16.10: «перечисляет цвета, но не включает их в образ»).
    colors: list[str] = Field(min_length=1)
    #: Допустимая база (белый, серый…): в скоре слабее, в подпись не идёт, hero ею быть не может.
    neutrals: list[str] = Field(default_factory=list)
    materials: list[str] = Field(min_length=1)
    styles: list[str] = Field(min_length=1)
    shapes: list[str] = Field(min_length=1)
    prints: list[str] = Field(min_length=1)
    avoid: _Avoid
    words: _Words
    hero_rule: str = Field(min_length=1, max_length=200)
    archetype: str = Field(min_length=1, max_length=240)


class _Weights(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style: float = Field(ge=0, le=1)
    material: float = Field(ge=0, le=1)
    color: float = Field(ge=0, le=1)


class _Thresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: «Ближе всего, но не совсем» на карте знака Z2б (волна 4, шаг 8): ниже `strong`.
    near: float = Field(gt=0, le=1)
    strong: float = Field(gt=0, le=1)
    hero: float = Field(gt=0, le=1)
    min_group_after_exclusions: int = Field(ge=1, le=20)


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, alias="_note")
    version: int
    weights: _Weights
    thresholds: _Thresholds
    signs: list[_Sign]


# ── профиль в коде ────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Avoid:
    colors: frozenset[str]
    prints: frozenset[str]
    materials: frozenset[str]
    styles: frozenset[str]


@dataclass(frozen=True)
class Words:
    colors: str
    materials: str
    style: str
    avoid: str
    neutrals: str = ""


@dataclass(frozen=True)
class Profile:
    key: str
    #: Порядок в круге зодиака (0 — Овен).
    index: int
    name: str
    name_gen: str
    name_dat: str
    glyph: str
    starts: tuple[int, int]  # (месяц, день)
    ends: tuple[int, int]
    palette: tuple[str, ...]
    colors: frozenset[str]
    materials: frozenset[str]
    styles: frozenset[str]
    shapes: frozenset[str]
    prints: frozenset[str]
    avoid: Avoid
    words: Words
    hero_rule: str
    archetype: str
    #: База знака (коды цветов): допустима в образе, но не делает вещь «в цвете знака».
    neutrals: frozenset[str] = frozenset()

    @property
    def starts_text(self) -> str:
        return f"{self.starts[0]:02d}-{self.starts[1]:02d}"

    @property
    def ends_text(self) -> str:
        return f"{self.ends[0]:02d}-{self.ends[1]:02d}"

    @property
    def rubric(self) -> str:
        """«Образ для Скорпиона»: заголовок креатива и шапки постера."""
        return f"Образ для {self.name_gen}"

    @property
    def wraps_year(self) -> bool:
        return self.starts > self.ends


@dataclass(frozen=True)
class Weights:
    style: float
    material: float
    color: float


@dataclass(frozen=True)
class Thresholds:
    strong: float
    hero: float
    min_group_after_exclusions: int
    near: float


@dataclass(frozen=True)
class Profiles:
    version: int
    weights: Weights
    thresholds: Thresholds
    signs: tuple[Profile, ...]


def _md(raw: str) -> tuple[int, int]:
    m, d = (int(x) for x in raw.split("-"))
    # Проверка по високосному году: 29 февраля допустимо.
    date(2024, m, d)
    return m, d


def _check_codes(where: str, codes: Iterable[str], allowed: Iterable[str]) -> None:
    bad = sorted(set(codes) - set(allowed))
    if bad:
        raise ProfileError(f"{where}: коды не из словаря разметки: {', '.join(bad)}")


def _check_text(where: str, text: str, *, archetype: bool = False) -> None:
    problems = placeholders.check_post_text(text, AutopostKind.ZODIAC_LOOK)
    if problems:
        raise ProfileError(f"{where}: {problems[0].message}")
    if archetype and _SECOND_PERSON_RE.search(text):
        raise ProfileError(f"{where}: архетип без обращения на «ты»")


def _profile(index: int, s: _Sign) -> Profile:
    where = f"знак {s.key}"
    _check_codes(f"{where}.colors", s.colors, vocab.VALUES[vocab.AXIS_COLOR])
    _check_codes(f"{where}.neutrals", s.neutrals, vocab.VALUES[vocab.AXIS_COLOR])
    if both := sorted(set(s.neutrals) & set(s.colors)):
        raise ProfileError(f"{where}.neutrals: код и в colors, и в neutrals: {', '.join(both)}")
    _check_codes(f"{where}.materials", s.materials, vocab.VALUES[vocab.AXIS_MATERIAL])
    _check_codes(f"{where}.styles", s.styles, vocab.VALUES[vocab.AXIS_STYLE])
    _check_codes(f"{where}.shapes", s.shapes, _SHAPE_VALUES)
    _check_codes(f"{where}.prints", s.prints, vocab.VALUES[vocab.AXIS_PRINT])
    _check_codes(f"{where}.avoid.colors", s.avoid.colors, vocab.VALUES[vocab.AXIS_COLOR])
    _check_codes(f"{where}.avoid.prints", s.avoid.prints, vocab.VALUES[vocab.AXIS_PRINT])
    _check_codes(f"{where}.avoid.materials", s.avoid.materials, vocab.VALUES[vocab.AXIS_MATERIAL])
    _check_codes(f"{where}.avoid.styles", s.avoid.styles, vocab.VALUES[vocab.AXIS_STYLE])
    for name, allowed, avoided in (
        ("colors", s.colors, s.avoid.colors),
        ("neutrals", s.neutrals, s.avoid.colors),
        ("prints", s.prints, s.avoid.prints),
        ("materials", s.materials, s.avoid.materials),
        ("styles", s.styles, s.avoid.styles),
    ):
        both = sorted(set(allowed) & set(avoided))
        if both:
            raise ProfileError(f"{where}.{name}: код и в профиле, и в avoid: {', '.join(both)}")
    for hex_ in s.palette:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", hex_):
            raise ProfileError(f"{where}.palette: цвет {hex_!r} не #RRGGBB")
    _check_text(f"{where}.archetype", s.archetype, archetype=True)
    _check_text(f"{where}.hero_rule", s.hero_rule)
    for field in ("colors", "materials", "style", "avoid", "neutrals"):
        if text := getattr(s.words, field):
            _check_text(f"{where}.words.{field}", text)
    for field in ("name", "name_gen", "name_dat"):
        _check_text(f"{where}.{field}", getattr(s, field))
    return Profile(
        key=s.key,
        index=index,
        name=s.name,
        name_gen=s.name_gen,
        name_dat=s.name_dat,
        glyph=s.glyph,
        starts=_md(s.starts),
        ends=_md(s.ends),
        palette=tuple(s.palette),
        colors=frozenset(s.colors),
        materials=frozenset(s.materials),
        styles=frozenset(s.styles),
        shapes=frozenset(s.shapes),
        prints=frozenset(s.prints),
        avoid=Avoid(
            colors=frozenset(s.avoid.colors),
            prints=frozenset(s.avoid.prints),
            materials=frozenset(s.avoid.materials),
            styles=frozenset(s.avoid.styles),
        ),
        words=Words(
            colors=s.words.colors,
            materials=s.words.materials,
            style=s.words.style,
            avoid=s.words.avoid,
            neutrals=s.words.neutrals,
        ),
        hero_rule=s.hero_rule,
        archetype=s.archetype,
        neutrals=frozenset(s.neutrals),
    )


def _in_sign(p: Profile, month: int, day: int) -> bool:
    md = (month, day)
    if p.wraps_year:
        return md >= p.starts or md <= p.ends
    return p.starts <= md <= p.ends


def _check_calendar(signs: tuple[Profile, ...]) -> None:
    """Каждый день високосного года ровно в одном знаке: ни дыр, ни пересечений."""
    d = date(2024, 1, 1)
    while d.year == 2024:
        hits = [p.key for p in signs if _in_sign(p, d.month, d.day)]
        if len(hits) != 1:
            raise ProfileError(f"календарь: {d.month:02d}-{d.day:02d} в знаках {hits}")
        d += timedelta(days=1)


def parse_profiles(raw: Mapping[str, object]) -> Profiles:
    """JSON файла → профили с полной проверкой. Бросает `ProfileError` (или `ValidationError`
    pydantic на форме) с понятной причиной."""
    f = _File.model_validate(raw)
    keys = [s.key for s in f.signs]
    if keys != list(ZODIAC_SIGN_KEYS):
        raise ProfileError(
            f"ключи знаков должны быть ровно {list(ZODIAC_SIGN_KEYS)}, в файле {keys}"
        )
    total = f.weights.style + f.weights.material + f.weights.color
    if abs(total - 1.0) > 1e-6:
        raise ProfileError(f"weights: сумма {total}, нужна 1")
    if not f.thresholds.strong <= f.thresholds.hero:
        raise ProfileError("thresholds: strong должен быть не больше hero")
    if not 0 < f.thresholds.near < f.thresholds.strong:
        raise ProfileError("thresholds: near должен быть больше 0 и меньше strong")
    signs = tuple(_profile(i, s) for i, s in enumerate(f.signs))
    _check_calendar(signs)
    glyphs = {s.glyph for s in signs}
    if len(glyphs) != len(signs):
        raise ProfileError("глифы знаков должны быть разными")
    return Profiles(
        version=f.version,
        weights=Weights(f.weights.style, f.weights.material, f.weights.color),
        thresholds=Thresholds(
            f.thresholds.strong,
            f.thresholds.hero,
            f.thresholds.min_group_after_exclusions,
            f.thresholds.near,
        ),
        signs=signs,
    )


@lru_cache(maxsize=1)
def load() -> Profiles:
    return parse_profiles(json.loads(PROFILES_PATH.read_text("utf-8")))


# Профили читаются при импорте (§18.1): кривой файл роняет процесс на старте, а не первый пост.
PROFILES: Final[Profiles] = load()
WEIGHTS: Final[Weights] = PROFILES.weights
THRESHOLDS: Final[Thresholds] = PROFILES.thresholds
_BY_KEY: Final[dict[str, Profile]] = {p.key: p for p in PROFILES.signs}


def profiles() -> tuple[Profile, ...]:
    """Все 12 в порядке круга (от Овна)."""
    return PROFILES.signs


def by_key(key: str | None) -> Profile | None:
    return _BY_KEY.get(key or "")


def require(key: str | None) -> Profile:
    p = by_key(key)
    if p is None:
        raise ValueError(f"неизвестный знак {key!r}")
    return p


# ── календарь ─────────────────────────────────────────────────────────────────────────────────


def sign_for(d: date) -> Profile:
    """Знак по календарной дате (МСК-дата поста, не дата рождения)."""
    for p in PROFILES.signs:
        if _in_sign(p, d.month, d.day):
            return p
    raise AssertionError("календарь без дыр проверен при загрузке")  # pragma: no cover


def _safe(year: int, month: int, day: int) -> date:
    return date(year, month, day)


def season_bounds(d: date) -> tuple[date, date]:
    """Первый и последний день знака, в котором стоит `d` (Козерог через Новый год: у 5 января
    начало 22 декабря прошлого года)."""
    p = sign_for(d)
    start = _safe(d.year, *p.starts)
    end = _safe(d.year, *p.ends)
    if p.wraps_year:
        if (d.month, d.day) >= p.starts:
            end = _safe(d.year + 1, *p.ends)
        else:
            start = _safe(d.year - 1, *p.starts)
    return start, end


def next_change(d: date) -> tuple[Profile, date]:
    """Следующий знак и день, с которого он начинается (строго после `d`)."""
    _start, end = season_bounds(d)
    nxt = end + timedelta(days=1)
    return sign_for(nxt), nxt


def dates_text(p: Profile) -> str:
    """«с 23 октября по 21 ноября»: словами, без тире (владелец 16.10)."""
    sm, sd = p.starts
    em, ed = p.ends
    return f"с {sd} {wording._MONTH_GEN[sm - 1]} по {ed} {wording._MONTH_GEN[em - 1]}"


def ring_distance(from_sign: Profile, to_sign: Profile) -> int:
    """Шагов вперёд по кругу от сезонного знака до `to_sign` (0..11): ближайшие по ходу года
    первыми, без ничьих."""
    return (to_sign.index - from_sign.index) % len(ZODIAC_SIGN_KEYS)


# ── скор вещи и исключения ────────────────────────────────────────────────────────────────────


def _up(value: str | None) -> str | None:
    return value.upper() if isinstance(value, str) and value else None


def _primary_color(feat: ShopProductFeatures) -> str | None:
    """Цвет вещи: признак Sonnet, иначе семья цвета фида (как `vocab.item_values`)."""
    return _up(feat.color_primary) or _up(feat.feed_color)


def _shapes(feat: ShopProductFeatures) -> set[str]:
    out: set[str] = set()
    for raw in (
        feat.fit,
        feat.text_fit,
        feat.silhouette,
        feat.text_silhouette,
        feat.length,
        feat.text_length,
    ):
        v = _up(raw)
        if v:
            out.add(v)
    return out


def _print(feat: ShopProductFeatures) -> str | None:
    return _up(feat.print) or _up(feat.text_print)


def _tags(feat: ShopProductFeatures) -> set[str]:
    return {t.upper() for t in (feat.style_tags or []) if isinstance(t, str) and t}


def score(feat: ShopProductFeatures | None, p: Profile) -> float:
    """0..1 по §18.3: стиль 0.5 (архетип 1.0 → принт знака кроме SOLID 0.7 → форма 0.5), материал
    0.3 (совпал 1.0, PLAIN 0.3), цвет 0.2 (основной 1.0, второй 0.5). Без признаков — 0."""
    if feat is None:
        return 0.0
    style_part = 0.0
    if _tags(feat) & p.styles:
        style_part = STYLE_TAG_PART
    elif (pr := _print(feat)) is not None and pr != SOLID and pr in p.prints:
        style_part = PRINT_PART
    elif _shapes(feat) & p.shapes:
        style_part = SHAPE_PART
    material_part = 0.0
    material = _up(feat.material_look)
    if material is not None and material in p.materials:
        material_part = 1.0
    elif material == PLAIN:
        material_part = PLAIN_MATERIAL_PART
    color_part = 0.0
    primary = _primary_color(feat)
    secondary = _up(feat.color_secondary)
    if primary is not None and primary in p.colors:
        color_part = 1.0
    elif secondary is not None and secondary in p.colors:
        color_part = SECONDARY_COLOR_PART
    elif primary is not None and primary in p.neutrals:
        color_part = NEUTRAL_COLOR_PART
    total = (
        WEIGHTS.style * style_part + WEIGHTS.material * material_part + WEIGHTS.color * color_part
    )
    return round(total, 3)


def in_palette(feat: ShopProductFeatures | None, p: Profile) -> bool:
    """Вещь в фирменном цвете знака (основной или второй цвет из `colors`, база не считается):
    подпись называет эти цвета, поэтому главная вещь образа обязана быть такой (владелец 16.10)."""
    if feat is None:
        return False
    primary = _primary_color(feat)
    secondary = _up(feat.color_secondary)
    return (primary is not None and primary in p.colors) or (
        secondary is not None and secondary in p.colors
    )


def excluded(feat: ShopProductFeatures | None, p: Profile) -> bool:
    """Любой код из `avoid` у вещи (цвет, принт, вид материала, стиль) — вещь вне духа знака."""
    if feat is None:
        return False
    primary = _primary_color(feat)
    if primary is not None and primary in p.avoid.colors:
        return True
    pr = _print(feat)
    if pr is not None and pr in p.avoid.prints:
        return True
    material = _up(feat.material_look)
    if material is not None and material in p.avoid.materials:
        return True
    return bool(_tags(feat) & p.avoid.styles)


def is_strong(value: float) -> bool:
    return value >= THRESHOLDS.strong


def is_near(value: float) -> bool:
    return value >= THRESHOLDS.near


def is_hero(value: float) -> bool:
    return value >= THRESHOLDS.hero


def apply_exclusions(
    groups: Mapping[int, str],
    features: Mapping[int, ShopProductFeatures],
    p: Profile,
    *,
    min_group: int | None = None,
) -> set[int]:
    """Какие вещи пула выпадают по `avoid` (§18.1): в каждой группе исключённые снимаются по одной
    (сначала с худшим скором), пока в группе остаётся не меньше `min_group` вещей. Возвращает id
    снятых. `groups` — id вещи → группа."""
    floor = THRESHOLDS.min_group_after_exclusions if min_group is None else min_group
    dropped: set[int] = set()
    by_group: dict[str, list[int]] = {}
    for pid, group in groups.items():
        by_group.setdefault(group, []).append(pid)
    for members in by_group.values():
        bad = [pid for pid in members if excluded(features.get(pid), p)]
        bad.sort(key=lambda pid: (score(features.get(pid), p), pid))
        left = len(members)
        for pid in bad:
            if left - 1 < floor:
                break
            dropped.add(pid)
            left -= 1
    return dropped


def zodiac_problem(text: str) -> str | None:
    """Код причины, почему фраза не годится для рубрики (основы гороскопа), или `None`. Полный
    линт подписи делает `stylist.mood_problem`; здесь только то, что добавляет рубрика."""
    return "mood_banned_word" if placeholders.zodiac_banned(text) else None


ZODIAC_BANNED_STEMS = placeholders.ZODIAC_BANNED_STEMS
