"""Расчёт стиль-профиля из ответов анкеты (SWAP 2.0, волна 3, `14-wave3-spec.md` 3.2). Чистая
функция от ответов и словарей (`style_dicts`), без БД: эталонные анкеты проверяются тестом.

Ответы (`style_profiles.answers`):
- `boards` {n: like|no|unsure} и `status` {n: me|want|pretty} — у `like` по умолчанию `pretty`;
- `words` (ключи слов «Какая ты», ≤ 3), `avoid` (ключи чипов «не хочу» или `none`), `colors`
  (ключи веера, ≤ 3), `animal`, `refine` {plant, place} — последние три в расчёт не входят;
- `meh` — причины «Не очень» (`colors`, `mood`, `common`, `items`, `other`), `words_override` —
  заменённые слова результата.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from app.services.style_dicts import AXES, DICTS, StyleDicts

STATUS_WEIGHT: Final[dict[str, float]] = {"me": 1.0, "want": 0.7, "pretty": 0.3}
WORD_WEIGHT: Final = 0.5
#: ✕ запрещает признак, только если он повторяется на двух и более нелюбимых досках.
NO_MIN_BOARDS: Final = 2
NO_PENALTY: Final = 0.5
#: Признак считается «на доске», если его вес на ней не меньше этого.
NO_FEATURE_MIN: Final = 0.5
TOP_K: Final[dict[str, int]] = {
    "styles": 3,
    "silhouette": 2,
    "fit": 2,
    "length": 2,
    "material": 3,
    "print": 2,
}
PALETTE_MAX: Final = 6
MEH_REASONS: Final = frozenset({"colors", "mood", "common", "items", "other"})


@dataclass(frozen=True, slots=True)
class Profile:
    #: [{family, hex, name}] — явные цвета первыми.
    palette: list[dict[str, str]]
    #: ось → [(код, вес 0..1)] по убыванию.
    axes: dict[str, list[tuple[str, float]]]
    avoid: list[str]
    words: list[str]
    top_board: int | None


def _board_weights(answers: Mapping[str, Any], d: StyleDicts) -> dict[int, float]:
    boards = answers.get("boards") or {}
    status = answers.get("status") or {}
    out: dict[int, float] = {}
    for key, verdict in boards.items():
        n = int(key)
        if verdict == "like" and n in d.boards:
            out[n] = STATUS_WEIGHT.get(str(status.get(str(n), "pretty")), STATUS_WEIGHT["pretty"])
    return out


def _ranked_boards(weights: Mapping[int, float], d: StyleDicts) -> list[int]:
    order = {n: i for i, n in enumerate(d.first + d.refine)}
    return sorted(weights, key=lambda n: (-weights[n], order.get(n, 99)))


def compute(answers: Mapping[str, Any], d: StyleDicts = DICTS) -> Profile:
    weights = _board_weights(answers, d)
    meh = {str(r) for r in answers.get("meh") or () if r in MEH_REASONS}
    ranked = _ranked_boards(weights, d)
    first_top = ranked[0] if ranked else None
    if ranked and meh & {"mood", "common"}:
        # «Не моё настроение» / «Как у всех» — победитель уступает: его вес вдвое меньше.
        weights = {**weights, ranked[0]: weights[ranked[0]] / 2}
        ranked = _ranked_boards(weights, d)

    scores: dict[str, dict[str, float]] = {axis: {} for axis in AXES}
    for n, bw in weights.items():
        for axis, codes in d.boards[n].axes.items():
            for code, w in codes.items():
                scores[axis][code] = scores[axis].get(code, 0.0) + bw * w
    for key in answers.get("words") or ():
        word = d.words.get(str(key))
        if word is not None:
            for tag, w in word.styles.items():
                scores["styles"][tag] = scores["styles"].get(tag, 0.0) + WORD_WEIGHT * w
    # Минус — только признакам, которые повторяются на нескольких нелюбимых досках и которых нет
    # ни на одной любимой: общее («однотон», «обычная посадка») ✕ чужих досок не штрафует.
    verdicts = answers.get("boards") or {}
    rejected = [int(k) for k, v in verdicts.items() if v == "no" and int(k) in d.boards]
    for axis in AXES:
        liked_codes = {
            code
            for n in weights
            for code, w in d.boards[n].axes[axis].items()
            if w >= NO_FEATURE_MIN
        }
        counts: dict[str, int] = {}
        for n in rejected:
            for code, w in d.boards[n].axes[axis].items():
                if w >= NO_FEATURE_MIN and code not in liked_codes:
                    counts[code] = counts.get(code, 0) + 1
        for code, c in counts.items():
            if c >= NO_MIN_BOARDS:
                scores[axis][code] = scores[axis].get(code, 0.0) - NO_PENALTY * c

    axes: dict[str, list[tuple[str, float]]] = {}
    for axis, sc in scores.items():
        positive = sorted(((c, s) for c, s in sc.items() if s > 0), key=lambda x: (-x[1], x[0]))
        top = positive[: TOP_K[axis]]
        peak = top[0][1] if top else 1.0
        axes[axis] = [(c, round(s / peak, 3)) for c, s in top]

    palette = _palette(answers, weights, ranked, meh, d)
    avoid = [str(k) for k in answers.get("avoid") or () if str(k) in d.avoid]
    words = _words(answers, ranked, first_top, axes, palette, meh, d)
    return Profile(palette, axes, avoid, words, ranked[0] if ranked else None)


def _palette(
    answers: Mapping[str, Any],
    weights: Mapping[int, float],
    ranked: list[int],
    meh: set[str],
    d: StyleDicts,
) -> list[dict[str, str]]:
    explicit = [d.colors[str(k)] for k in answers.get("colors") or () if str(k) in d.colors][:3]
    out = [{"family": s.family, "hex": s.hex, "name": s.name} for s in explicit]
    if "colors" in meh and out:
        return out  # «Не мои цвета» при явных цветах — только её цвета
    fam_score: dict[str, float] = {}
    sample: dict[str, tuple[float, str, str]] = {}
    for n in ranked:
        for c in d.boards[n].palette:
            fam_score[c.family] = fam_score.get(c.family, 0.0) + weights[n]
            if c.family not in sample or weights[n] > sample[c.family][0]:
                sample[c.family] = (weights[n], c.hex, c.name)
    families = sorted(fam_score, key=lambda f: (-fam_score[f], f))
    if "colors" in meh and families:
        families = families[1:]  # без явных цветов — уступает главная семья досок
    taken = {p["family"] for p in out}
    for f in families:
        if len(out) >= PALETTE_MAX:
            break
        if f in taken:
            continue
        _, hex_, name = sample[f]
        out.append({"family": f, "hex": hex_, "name": name})
        taken.add(f)
    return out


def _words(
    answers: Mapping[str, Any],
    ranked: list[int],
    first_top: int | None,
    axes: Mapping[str, list[tuple[str, float]]],
    palette: list[dict[str, str]],
    meh: set[str],
    d: StyleDicts,
) -> list[str]:
    top_style = axes["styles"][0][0] if axes["styles"] else None

    def word_for_style(tag: str | None, skip: set[str]) -> str | None:
        if tag is None:
            return None
        best = sorted(
            (w for w in d.words.values() if tag in w.styles and w.word not in skip),
            key=lambda w: (-w.styles[tag], w.key),
        )
        return best[0].word if best else None

    if ranked:
        # «Не моё настроение» — слово 1 с другой доски, чем было до «Не очень».
        others = [n for n in ranked if n != first_top] if "mood" in meh else ranked
        board = d.boards[(others or ranked)[0]]
        w1: str | None = board.names[0]
    else:
        w1 = word_for_style(top_style, set())
    chosen = [d.words[str(k)].word for k in answers.get("words") or () if str(k) in d.words]
    w2 = next((w for w in chosen if w != w1), None) or word_for_style(top_style, {w1 or ""})
    explicit = [d.colors[str(k)] for k in answers.get("colors") or () if str(k) in d.colors]
    if explicit and "colors" not in meh:
        w3: str | None = explicit[0].palette_name
    else:
        fam = palette[0]["family"] if palette else None
        w3 = next((s.palette_name for s in d.colors.values() if s.family == fam), None)
    words = [w for w in (w1, w2, w3) if w]
    overrides = answers.get("words_override") or {}
    for i in range(len(words)):
        own = overrides.get(str(i + 1))
        if isinstance(own, str) and own.strip():
            words[i] = own.strip()[:24]
    return words


def lens(p: Profile) -> dict[str, Any]:
    """Сжатая лупа для подбора и ленты (`style_lens:{uid}` в Valkey, ≤ 2 КБ): семьи палитры по
    порядку, веса осей, «не хочу»."""
    return {
        "families": [c["family"] for c in p.palette],
        "axes": {axis: dict(vals) for axis, vals in p.axes.items() if vals},
        "avoid": list(p.avoid),
    }
