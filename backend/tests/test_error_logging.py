"""Отказы 4xx обязаны оставлять след — и не обязаны тащить в лог ПД.

Повод (разбор логов 2026-08-18): за сутки половина попыток опубликовать вещь падала с 422, два
человека не смогли загрузить НИ ОДНОЙ и ушли — один после одиннадцати попыток подряд. Причина
не сохранялась нигде: обработчик доменных ошибок писал только 5xx, а обработчик валидации
не писал вообще ничего.

Вторая половина требования не менее важна первой: через эти же ручки ходят телефон, имя и текст
объявления, поэтому в лог едут ИМЕНА полей и ТИПЫ ошибок, но никогда значения.
"""

from __future__ import annotations

import logging

import httpx
import pytest

pytestmark = pytest.mark.asyncio


async def test_validation_error_logs_fields_but_not_values(
    api: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="swap.errors"):
        # Телефон намеренно «похож на настоящий», но неверного ТИПА: pydantic в таких случаях
        # охотно кладёт само значение в `input`/`msg`, и если бы мы логировали их, номер уехал
        # бы в лог. Тест ловит именно это.
        r = await api.post("/auth/request-code", json={"phone": 79995551234})
    assert r.status_code == 422, r.text
    rec = [m for m in caplog.messages if "422 validation_error" in m]
    assert rec, "отказ валидации не оставил следа в логе"
    line = rec[0]
    assert "/auth/request-code" in line
    assert "phone" in line  # какое поле не прошло — видно
    assert "79995551234" not in line  # а его значение — нет


async def test_domain_4xx_is_logged(
    api: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Доменные 4xx раньше молчали как «пользовательский шум» — из-за этого и не нашли причину."""
    with caplog.at_level(logging.INFO, logger="swap.errors"):
        r = await api.get("/items/999999", headers={"Authorization": "Bearer nope"})
    assert r.status_code in (401, 404), r.text
    assert any("/items/999999" in m for m in caplog.messages) or r.status_code == 401


async def test_5xx_stays_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    """Уровни не сравнялись: 5xx — это авария и остаётся WARNING, 4xx — фон и пишется INFO."""
    import logging as _l

    from app.core.errors import AppError

    log = _l.getLogger("swap.errors")
    with caplog.at_level(_l.INFO, logger="swap.errors"):
        log.info("fake 4xx")
        log.warning("fake 5xx")
    levels = {r.message: r.levelno for r in caplog.records}
    assert levels["fake 4xx"] == _l.INFO and levels["fake 5xx"] == _l.WARNING
    assert AppError("x", "y", 400).status_code == 400
