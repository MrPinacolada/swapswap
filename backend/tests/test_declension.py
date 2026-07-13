"""D-48: Russian first-name declension (pytrovich). Confident M/F names decline; ambiguous
(androgynous), foreign/indeclinable, and empty inputs return None → the client falls back to the
nominative first name (owner rule: «неоднозначные → именительный»)."""
from __future__ import annotations

from app.services.declension import decline_name


def test_female_first_name() -> None:
    assert decline_name("Аня") == {"dative": "Ане", "genitive": "Ани", "instrumental": "Аней"}
    assert decline_name("Лена") == {"dative": "Лене", "genitive": "Лены", "instrumental": "Леной"}


def test_male_first_name() -> None:
    assert decline_name("Иван") == {
        "dative": "Ивану",
        "genitive": "Ивана",
        "instrumental": "Иваном",
    }


def test_full_name_declines_only_the_first_token() -> None:
    out = decline_name("Лена Иванова")
    assert out is not None and out["dative"] == "Лене"


def test_ambiguous_gender_falls_back_to_nominative() -> None:
    # petrovich returns ANDROGYNOUS → we do NOT guess a case (would be wrong for «Саша»/«Женя»).
    assert decline_name("Саша") is None
    assert decline_name("Женя") is None


def test_foreign_or_indeclinable_returns_none() -> None:
    assert decline_name("Vladimir") is None  # latin → androgynous / unchanged


def test_empty_and_blank_return_none() -> None:
    assert decline_name(None) is None
    assert decline_name("") is None
    assert decline_name("   ") is None
