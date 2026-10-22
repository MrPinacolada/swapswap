"""Единая проверка перед любым зарубежным вызовом (SWAP 2.0, волна 0, §3.7).

До волны 0 это были разрозненные `if not user.trans_border_consent` в ручках примерки, детекта и
в воркере цепочки. С 2.0 зарубежных путей становится больше (стилист Нить, генерация плиток
мудборда), и правило обязано быть одним — иначе новый путь однажды забудет проверку.

Fail-closed: нет человека, удалённый аккаунт, незнакомая цель — «нельзя».
"""

from __future__ import annotations

from typing import Literal

from app.core.config import get_settings
from app.core.flags import new_accent_open
from app.models.user import User
from app.services import model_presets

#: Цели зарубежной передачи. Все покрыты трансграничным согласием (Цель 4, D-131); отдельной
#: галки ни у одной нет — но цель называется, чтобы место проверки было видно по коду.
#:
#: `body_check` (волна 1, §2.3) — проверка фото тела перед примеркой входа (Sonnet). Отдельно от
#: `vision`: та — про фото вещей, а здесь человек в полный рост (license 19.10).
Purpose = Literal["tryon_body", "vision", "stylist", "mood_generation", "mood_face", "body_check"]
_PURPOSES: frozenset[str] = frozenset(
    {"tryon_body", "vision", "stylist", "mood_generation", "mood_face", "body_check"}
)


def foreign_allowed(user: User | None, purpose: str, *, body_key: str | None = None) -> bool:
    """Можно ли отдать данные человека зарубежному провайдеру ради `purpose`.

    Исключение одно: примерка на ГОТОВОЙ фигуре (`models/…`) — это наш сток, а не изображение
    человека, и согласия не требует (D-122).
    """
    if user is None or user.deleted_at is not None or purpose not in _PURPOSES:
        return False
    if purpose == "tryon_body" and body_key and model_presets.is_preset_key(body_key):
        return True
    if purpose in ("tryon_body", "body_check", "mood_face") and _is_demo_2_0(user):
        # Условие 19.10 (security L-7): демо-логин сторов в 2.0 — только на готовой фигуре.
        # Код у него фиксированный и выдан ревьюерам: своё фото тела под общим аккаунтом —
        # чужие снимки в одном кэше кадров и платные вызовы на всех. Сборки 0.1.x не трогаем:
        # там демо-аккаунт живёт по старым правилам.
        return False
    if purpose == "mood_face":
        # Волна 5 (2.5, гейт legal 22.10): её фото с лицом → Higgsfield — отдельная цель со своей
        # отметкой; без трансграничного согласия не бывает тоже (ответы анкеты уходят в Claude).
        return bool(user.trans_border_consent) and user.mood_face_consent is True
    return bool(user.trans_border_consent)


def is_demo_2_0(user: User) -> bool:
    """Демо-логин сторов в 2.0: своё фото тела ему закрыто (условие 19.10, security L-7)."""
    return _is_demo_2_0(user)


def _is_demo_2_0(user: User) -> bool:
    s = get_settings()
    return (
        bool(s.demo_login_phone)
        and user.phone == s.demo_login_phone
        and new_accent_open(s, user_id=user.id, phone=user.phone)
    )
