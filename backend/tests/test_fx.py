"""Курс доллара для отчёта о себестоимости (D-136).

Почему под тестом отдельно от отчёта. Источник бесплатный, без ключа и без обязательств: он
вправе лечь, отдать `null` или единицу. Любое из этих значений, попав в отчёт молча, умножит все
рублёвые суммы на мусор — и цифра останется правдоподобной. Здесь заперты ровно два свойства:
ручной курс сильнее любой сети, а мусор из сети не проходит вовсе.
"""

from __future__ import annotations

import pytest

from app.services import fx


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str):  # noqa: ANN201
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:  # noqa: ARG002
        self.store[key] = value


class TestParse:
    def test_нормальный_ответ(self) -> None:
        got = fx._parse({"result": "success", "rates": {"RUB": 86.08}, "time_last_update_unix": 0})
        assert got is not None
        assert got[0] == pytest.approx(86.08)

    @pytest.mark.parametrize(
        "payload",
        [
            {"result": "error", "rates": {"RUB": 86.0}},
            {"rates": {"RUB": None}},
            {"rates": {"RUB": 1.0}},  # курс к самому себе — типичный мусор
            {"rates": {"RUB": 100_000}},  # порядок величины уехал
            {"rates": "нет"},
            {},
        ],
    )
    def test_мусор_не_проходит(self, payload: dict) -> None:
        # Отчёт о деньгах, умноженный на 1.0 вместо 86, выглядит нормально и врёт в 86 раз.
        assert fx._parse(payload) is None


@pytest.mark.asyncio
class TestUsdRub:
    async def test_ручной_курс_сильнее_всего(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.core.config import get_settings

        s = get_settings()
        monkeypatch.setattr(s, "fx_usd_rub_override", 95.0)
        monkeypatch.setattr(s, "fx_usd_rub_markup_pct", 50.0)

        async def _boom(*_a, **_k):  # источник не должен быть вызван вовсе
            raise AssertionError("сеть не должна трогаться при ручном курсе")

        monkeypatch.setattr(fx, "_fetch", _boom)
        got = await fx.usd_rub(_FakeRedis(), s)
        # Надбавка к ручному курсу НЕ применяется: человек вписал ровно то, что имел в виду.
        assert got.rate == 95.0
        assert got.source == "override"

    async def test_надбавка_применяется_к_рыночному(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.core.config import get_settings

        s = get_settings()
        monkeypatch.setattr(s, "fx_usd_rub_override", 0.0)
        monkeypatch.setattr(s, "fx_usd_rub_markup_pct", 10.0)

        async def _ok(_s):  # noqa: ANN202
            return 80.0, None

        monkeypatch.setattr(fx, "_fetch", _ok)
        got = await fx.usd_rub(_FakeRedis(), s)
        assert got.rate == pytest.approx(88.0)
        assert got.source == "market"
        assert got.markup_pct == 10.0

    async def test_источник_лёг_кэш_пуст_берём_константу(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.core.config import get_settings

        s = get_settings()
        monkeypatch.setattr(s, "fx_usd_rub_override", 0.0)

        async def _none(_s):  # noqa: ANN202
            return None

        monkeypatch.setattr(fx, "_fetch", _none)
        got = await fx.usd_rub(_FakeRedis(), s)
        assert got.rate == s.fx_usd_rub_fallback
        assert got.source == "fallback"

    async def test_валкей_лёг_курс_всё_равно_отдаётся(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Отчёт о деньгах не имеет права падать из-за недоступного кэша.
        from app.core.config import get_settings

        s = get_settings()
        monkeypatch.setattr(s, "fx_usd_rub_override", 0.0)
        monkeypatch.setattr(s, "fx_usd_rub_markup_pct", 0.0)

        class _Dead:
            async def get(self, *_a, **_k):  # noqa: ANN201
                raise RuntimeError("valkey down")

            async def set(self, *_a, **_k):  # noqa: ANN201
                raise RuntimeError("valkey down")

        async def _ok(_s):  # noqa: ANN202
            return 90.0, None

        monkeypatch.setattr(fx, "_fetch", _ok)
        got = await fx.usd_rub(_Dead(), s)
        assert got.rate == pytest.approx(90.0)
