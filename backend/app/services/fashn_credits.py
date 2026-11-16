"""Сколько кредитов fashn стоит один вызов (SWAP 2.0, волна 0, спека §2.1).

Одна таблица на весь проект — `config.FASHN_CREDITS_1K`: fast 1, balanced 2, quality 3 (владелец
2026-09-12, подтверждено 19.10). До волны 0 отчёт «Деньги» считал примерку одним кредитом, хотя
`tryon_generation_mode="balanced"` стоит два, — fashn занижался вдвое.
"""

from __future__ import annotations

import logging

from app.core.config import FASHN_AGENT_CREDITS_1K, FASHN_CREDITS_1K, Settings

_log = logging.getLogger(__name__)
_warned: set[str] = set()


def credits_for(mode: str | None, settings: Settings) -> int:
    """Кредиты одного вызова примерки в режиме `mode` (`None` — `tryon_generation_mode`).

    Незнакомый режим считаем по максимуму: учёт денег не имеет права занижать расход. Разрешение
    выше 1k двигает цену, а её таблица не снята со страницы fashn — до этого 1k-цена и
    предупреждение в лог (сейчас `tryon_resolution="1k"`, выше не трогаем).
    """
    key = (mode or settings.tryon_generation_mode).strip().lower()
    if settings.tryon_resolution != "1k" and settings.tryon_resolution not in _warned:
        _warned.add(settings.tryon_resolution)
        _log.warning(
            "fashn_credits: resolution=%s has no price table — counting 1k credits",
            settings.tryon_resolution,
        )
    return FASHN_CREDITS_1K.get(key, max(FASHN_CREDITS_1K.values()))


def agent_credits(mode: str | None, settings: Settings) -> int | None:
    """Кредиты образа одним запросом (`/v1/agent/images`) в режиме `mode`; `None` — этим путём в
    таком режиме не ходим: цена не снята, а учёт денег не имеет права гадать. Так же при
    разрешении выше 1k."""
    if settings.tryon_resolution != "1k":
        return None
    return FASHN_AGENT_CREDITS_1K.get((mode or settings.tryon_generation_mode).strip().lower())


def look_credits(calls: int, mode: str | None, settings: Settings) -> int:
    """Сколько кредитов нужно на образ из `calls` новых вещей — для проверки бюджета ДО постановки
    (`today_service._look_budget`). Новый путь берёт образ целиком за одну цену; одна вещь и
    режимы без снятой цены идут цепочкой."""
    one = agent_credits(mode, settings)
    if settings.tryon_look_mode == "agent" and calls >= 2 and one is not None:
        return one
    return credits_for(mode, settings) * max(1, calls)


def cost_usd_micro(credits: int, settings: Settings) -> int:
    """Стоимость вызова в микродолларах — целым числом, как и всё денежное в журнале."""
    return round(credits * settings.cost_fashn_credit_usd * 1_000_000)
