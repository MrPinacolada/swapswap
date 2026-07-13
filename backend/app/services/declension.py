"""Russian first-name declension (падежи) via pytrovich — the official petrovich port (MIT, D-48).

Computed once at name-save time and stored on the user (`name_cases`), so the client can render
warm, grammatical copy in the signature moments and deal surfaces («Написать Ане», «теперь у Лены»,
«Договоритесь с Аней»). Gender is auto-detected from the first name; **ambiguous / foreign names
(ANDROGYNOUS or unchanged output) are left in the nominative** — a safe degrade that never produces
a wrong case (owner decision D-48). Pure local ruleset — no network, no trans-border. The stored
forms are derived PD → they are cleared on account deletion alongside the name.
"""
from __future__ import annotations

from pytrovich.detector import PetrovichGenderDetector
from pytrovich.enums import Case, Gender, NamePart
from pytrovich.maker import PetrovichDeclinationMaker

_maker = PetrovichDeclinationMaker()
_detector = PetrovichGenderDetector()

# The cases the UI needs: dative («Написать Ане»), genitive («у Лены»), instrumental («с Аней»).
_CASES: dict[str, Case] = {
    "dative": Case.DATIVE,
    "genitive": Case.GENITIVE,
    "instrumental": Case.INSTRUMENTAL,
}


def decline_name(name: str | None) -> dict[str, str] | None:
    """{dative, genitive, instrumental} of the FIRST name, or None when we can't decline it with
    confidence (empty / ambiguous gender / foreign / unchanged) → the client falls back to the
    nominative first name."""
    first = (name or "").strip().split()
    if not first:
        return None
    fn = first[0]
    try:
        gender = _detector.detect(firstname=fn)
    except Exception:
        return None
    if gender not in (Gender.MALE, Gender.FEMALE):  # ANDROGYNOUS / undetectable → keep nominative
        return None
    try:
        out = {
            key: _maker.make(NamePart.FIRSTNAME, gender, case, fn)
            for key, case in _CASES.items()
        }
    except Exception:
        return None
    # petrovich left the name untouched in every case (indeclinable) → nothing to store.
    if all(v == fn for v in out.values()):
        return None
    return out
