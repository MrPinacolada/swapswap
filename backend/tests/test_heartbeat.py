"""Тик живости API-процесса — строка, по которой читают провалы в логе.

Зачем он заведён (аудит прод-логов 2026-09-01): за 12 суток в логе API нашлось восемь окон полной
тишины, и установить причину было нечем. «Процесс встал» и «строки не доехали до Loki» выглядят
в логе одинаково, потому что ВСЕ регулярные строки API рождаются от входящих запросов. Тик даёт
строку без запроса, а аптайм в ней отличает перезапуск (сброс в ноль) от провала доставки
(цифра продолжает расти).

Проверяем и то, ради чего он заводился, и то, чем он может навредить:
  * задача поднимается вместе с приложением и снимается на shutdown, не оставаясь висеть;
  * строка ровно та, что обещана: INFO, грепаемая по слову `heartbeat`, с растущим аптаймом;
  * упавший тик не убивает цикл — даже когда сломан сам путь логирования;
  * отмена завершает задачу штатно и быстро (проглоченная отмена подвесила бы shutdown).

Интервал везде передаётся аргументом: ждать настоящую минуту тесты не должны.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Callable

import pytest

from app import main

# Тик в тестах — единицы миллисекунд: несколько итераций укладываются в доли секунды.
_TICK = 0.002
_LINE = re.compile(r"heartbeat uptime=(\d+)s")


def _named_tasks(name: str) -> list[asyncio.Task[object]]:
    return [t for t in asyncio.all_tasks() if t.get_name() == name]


def _heartbeat_lines(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "swap.heartbeat"]


async def _wait_until(predicate: Callable[[], bool], *, deadline_sec: float = 3.0) -> None:
    """Ждём наступления условия, а не фиксированной паузы: под нагруженным CI фиксированный
    `sleep` даёт либо флак, либо лишние секунды на каждый тест."""
    deadline = time.monotonic() + deadline_sec
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("условие не наступило за отведённое время")


async def _cancel(task: asyncio.Task[None]) -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def test_lifespan_starts_and_stops_the_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    """Задача живёт ровно столько, сколько приложение: поднимается в lifespan и снимается на
    shutdown. Второе не менее важно первого — пережившая shutdown задача даёт в логе
    «Task was destroyed but it is pending», то есть шум ровно там, где мы наводим порядок."""
    # Глушим соседей по lifespan: фанаут полез бы в Valkey, а `set_publisher` оставил бы
    # publisher на глобальном `manager` и после теста — тогда остальные WS-тесты вместо
    # доставки в процессе начали бы публиковать в Valkey.
    monkeypatch.setattr(main.manager, "set_publisher", lambda _redis: None)

    async def _fanout_stub(_redis: object) -> None:
        await asyncio.Event().wait()  # висит до отмены, как настоящий подписчик

    monkeypatch.setattr(main.manager, "run_fanout", _fanout_stub)

    class _EngineStub:
        async def dispose(self) -> None:
            return None

    async def _aclose_stub() -> None:
        return None

    monkeypatch.setattr(main, "engine", _EngineStub())
    monkeypatch.setattr(main.push_service, "aclose_providers", _aclose_stub)

    before = _named_tasks("heartbeat")
    async with main.lifespan(main.app):
        started = [t for t in _named_tasks("heartbeat") if t not in before]
        assert len(started) == 1, "lifespan не поднял задачу хартбита"
        task = started[0]
        assert not task.done()

    assert task.done(), "задача пережила shutdown"
    assert task.cancelled(), "задача завершилась не отменой — значит, цикл сломался сам"
    assert [t for t in _named_tasks("heartbeat") if t not in before] == []


async def test_line_is_info_and_greppable(caplog: pytest.LogCaptureFixture) -> None:
    """Форма строки — это контракт с грепом по прод-логу, а не косметика."""
    caplog.set_level(logging.INFO, logger="swap.heartbeat")
    task = asyncio.create_task(main._heartbeat(interval_sec=_TICK))
    try:
        await _wait_until(lambda: len(_heartbeat_lines(caplog)) >= 3)
    finally:
        await _cancel(task)

    records = _heartbeat_lines(caplog)
    assert all(r.levelno == logging.INFO for r in records)
    uptimes = []
    for record in records:
        match = _LINE.fullmatch(record.getMessage())
        assert match is not None, f"строка вне формата: {record.getMessage()!r}"
        uptimes.append(int(match.group(1)))
    # Аптайм не имеет права идти назад: именно по его сбросу отличают перезапуск от провала
    # доставки, и «дёрганая» цифра сделала бы этот признак бесполезным.
    assert uptimes == sorted(uptimes)


async def test_uptime_is_process_uptime(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Цифра в строке — аптайм ПРОЦЕССА, а не возраст задачи. Ради этого фича и делалась: по
    одной строке видно, был ли между двумя тиками перезапуск."""
    caplog.set_level(logging.INFO, logger="swap.heartbeat")
    monkeypatch.setattr(main, "_PROCESS_STARTED_AT", time.monotonic() - 3600)

    task = asyncio.create_task(main._heartbeat(interval_sec=_TICK))
    try:
        await _wait_until(lambda: bool(_heartbeat_lines(caplog)))
    finally:
        await _cancel(task)

    match = _LINE.fullmatch(_heartbeat_lines(caplog)[0].getMessage())
    assert match is not None
    assert 3600 <= int(match.group(1)) < 3660


async def test_failing_tick_does_not_kill_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Диагностический тик не имеет права уронить приложение или замолчать навсегда после
    одной осечки: замолчавший хартбит читается как «процесс встал» — то есть врёт ровно в том
    разборе, ради которого он и появился."""
    ticks: list[object] = []
    complaints: list[object] = []

    class _FlakyLog:
        def info(self, *args: object, **kwargs: object) -> None:
            ticks.append(args)
            if len(ticks) == 1:
                raise RuntimeError("хендлер отвалился на первом тике")

        def warning(self, *args: object, **kwargs: object) -> None:
            complaints.append(args)

    monkeypatch.setattr(main, "_heartbeat_log", _FlakyLog())
    task = asyncio.create_task(main._heartbeat(interval_sec=_TICK))
    try:
        await _wait_until(lambda: len(ticks) >= 3)
        assert not task.done(), "цикл умер на первой же осечке"
    finally:
        await _cancel(task)

    assert complaints, "падение тика проглочено молча — в логе не останется следа"


async def test_loop_survives_a_broken_logging_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Крайний случай: сломан сам путь логирования, и жалоба на упавший тик падает тоже. Цикл
    обязан пережить и это — иначе поломка логов утащила бы с собой приложение."""
    ticks: list[object] = []

    class _BrokenLog:
        def info(self, *args: object, **kwargs: object) -> None:
            ticks.append(args)
            raise RuntimeError("логирование сломано")

        def warning(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("и пожаловаться тоже некуда")

    monkeypatch.setattr(main, "_heartbeat_log", _BrokenLog())
    task = asyncio.create_task(main._heartbeat(interval_sec=_TICK))
    try:
        await _wait_until(lambda: len(ticks) >= 3)
        assert not task.done()
    finally:
        await _cancel(task)


async def test_cancel_finishes_the_task() -> None:
    """Отмена должна проходить насквозь. Проглоти цикл `CancelledError` — и `await heartbeat`
    в lifespan повис бы навсегда, превратив штатный shutdown в зависший контейнер."""
    task = asyncio.create_task(main._heartbeat(interval_sec=_TICK))
    await asyncio.sleep(_TICK * 5)  # даём циклу реально дойти до сна, а не отменять несозданное
    task.cancel()

    _done, pending = await asyncio.wait({task}, timeout=1.0)
    assert not pending, "отмена проглочена — на shutdown это подвесило бы контейнер"
    assert task.cancelled()
