"""Себестоимость пользователя (D-136).

Почему под тестом. Ошибка здесь не роняет ничего и не видна на экране — она просто даёт неверное
число, по которому принимают решение о продукте. Три свойства, за которые тут держимся:

1. **Факт побеждает оценку.** Как только у вещи появился реальный `usage`, оценка по кадрам не
   должна подмешиваться — иначе одна и та же вещь считалась бы дважды, и «точно» смешалось бы с
   «примерно» без следа.
2. **Оплаченное считается оплаченным.** Кредит fashn списывается в момент, когда провайдер вернул
   кадр, а не когда кадр пригодился. Пэкшот, чей выход не взяла маска, — это потраченные деньги.
3. **Обязательная часть не может быть нулём.** Аккаунт существует только после введённого кода,
   значит хотя бы один код мы оплатили — даже если счётчик завели позже человека.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.models.enums import PaymentStatus
from app.models.payment import Payment
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.services import money
from app.services.fx import FxRate

RATE = FxRate(rate=100.0, source="override", at=None, markup_pct=0.0)


def _settings():
    s = get_settings()
    return s


async def _user(sm: async_sessionmaker, phone: str, **kw) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, **kw)
        s.add(u)
        await s.flush()
        return u.id


@pytest.mark.asyncio
class TestEndpoint:
    async def test_ручка_модераторская(self, api, sm: async_sessionmaker) -> None:
        uid = await _user(sm, "+79990000012")
        from app.core.security import create_access_token

        token = create_access_token(str(uid))
        resp = await api.get("/admin/analytics/money", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 403

    async def test_отдаёт_ставки_вместе_с_числами(self, api, sm: async_sessionmaker) -> None:
        # Отчёт о деньгах без ставок непроверяем: спорить с ним нечем, а верить нельзя.
        mod = await _user(sm, "+79990000013", is_moderator=True)
        plain = await _user(sm, "+79990000015")
        crm = await _user(sm, "admin:anya", is_moderator=True)
        from app.core.security import create_access_token

        token = create_access_token(str(mod))
        resp = await api.get("/admin/analytics/money", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["rates"]["sms_rub"] == pytest.approx(_settings().cost_sms_unit_rub)
        assert body["rates"]["usd_rub"] > 0
        assert body["rates"]["usd_rub_source"]
        assert body["rates"]["packshot_rub"] > 0 and body["rates"]["packshot_credits"] >= 1
        assert any(r["user_id"] == plain for r in body["rows"])
        # D-138, security R-58, ревью 14 W-1: критерий «учётка CRM» — префикс `admin:`, не флаг.
        # Владелец-модератор с реальным телефоном получает коды и грузит вещи — его расход в
        # отчёте обязан быть; строка `admin:{login}` — нет.
        assert any(r["user_id"] == mod for r in body["rows"])
        assert all(r["user_id"] != crm for r in body["rows"])

    async def test_постоянные_из_таблицы_fixed_costs(self, api, sm: async_sessionmaker) -> None:
        # D-138 (draft): «Постоянные» — Σ `fixed_costs`; пустая таблица → прежний env-скаляр.
        from app.core.security import create_access_token
        from app.models.fixed_cost import FixedCost

        mod = await _user(sm, "+79990000016", is_moderator=True)
        headers = {"Authorization": f"Bearer {create_access_token(str(mod))}"}
        empty = (await api.get("/admin/analytics/money", headers=headers)).json()
        assert empty["infra_monthly_rub"] == _settings().cost_infra_monthly_rub
        async with sm() as s, s.begin():
            s.add(FixedCost(title="Сервер", period="monthly", amount_rub=1300))
            s.add(FixedCost(title="Домен", period="yearly", amount_rub=1200))
        filled = (await api.get("/admin/analytics/money", headers=headers)).json()
        assert filled["infra_monthly_rub"] == 1400.0
        assert filled["rates"]["infra_monthly_rub"] == 1400.0


@pytest.mark.asyncio
async def test_дата_регистрации_доезжает(sm: async_sessionmaker) -> None:
    uid = await _user(sm, "+79990000014")
    async with sm() as s:
        rep = await money.report(s, _settings(), RATE)
    row = next(r for r in rep.rows if r.user_id == uid)
    assert isinstance(row.created_at, datetime)
    assert row.created_at <= datetime.now(UTC)


class TestPhonePrefixes:
    """Приводка ввода. Фильтр, который молча не сработал, — это неверный итог, выглядящий
    нормально: в базе номер лежит как `+7XXXXXXXXXX`, а руками набирают как придётся."""

    def test_разделители_любые(self) -> None:
        assert money.phone_prefixes("+7999, +7495 +7812") == ["+7999", "+7495", "+7812"]

    def test_восьмёрка_превращается_в_семёрку(self) -> None:
        # Иначе «8999…» не совпал бы ни с одной строкой и фильтр тихо не сделал бы ничего.
        assert money.phone_prefixes("89990001122") == ["+79990001122"]

    def test_скобки_и_дефисы_выкидываются(self) -> None:
        assert money.phone_prefixes("+7 (999) 000-11-22") == ["+79990001122"]

    def test_пусто_это_пусто(self) -> None:
        assert money.phone_prefixes("") == []
        assert money.phone_prefixes(None) == []
        assert money.phone_prefixes("  ,  ") == []

    def test_список_ограничен(self) -> None:
        many = " ".join(f"+7999000{i:04d}" for i in range(50))
        assert len(money.phone_prefixes(many)) == 20


def test_пробел_внутри_номера_не_разделитель() -> None:
    """Регресс. Наивная разбивка по пробелам рвала `+7 (999) 000-11-22` на три записи, и первой
    из них оказывался префикс `+7` — то есть фильтр вырезал бы из отчёта всю страну, а итог
    выглядел бы правдоподобно."""
    assert money.phone_prefixes("+7 (999) 000-11-22") == ["+79990001122"]
    assert "+7" not in money.phone_prefixes("+7 (999) 000-11-22")


def test_несколько_номеров_в_строку_через_плюс() -> None:
    assert money.phone_prefixes("+7999 +7495") == ["+7999", "+7495"]


def test_без_плюсов_разделяет_пробел() -> None:
    assert money.phone_prefixes("8999 8495") == ["+7999", "+7495"]


@pytest.mark.asyncio
class TestRevenue:
    """Доход. Без него отчёт врёт в одну сторону: примерки сверх бесплатной квоты человек
    оплачивает сам, и их вызовы fashn — не наш чистый расход. Владелец 2026-09-07: «показывать
    расход/доход, чтобы мы понимали, где минуса»."""

    async def test_платёж_гасит_расход(self, sm: async_sessionmaker) -> None:
        uid = await _user(sm, "+79990000031")
        async with sm() as s, s.begin():
            s.add(TryOnResult(user_id=uid, result_key="tryon/p.png"))
            s.add(
                Payment(
                    id="pay-1",
                    user_id=uid,
                    product_key="tryon_10",
                    amount_rub=249,
                    credits=10,
                    status=PaymentStatus.SUCCEEDED,
                    channel="yookassa",
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        row = next(r for r in rep.rows if r.user_id == uid)
        assert row.revenue_rub == 249
        # Человек окупил себя с запасом: чистый расход отрицательный.
        assert row.net_rub == pytest.approx(row.total_rub - 249, abs=0.05)
        assert row.net_rub < 0

    async def test_возврат_не_считается_доходом(self, sm: async_sessionmaker) -> None:
        # Частичный возврат оставляет платёж SUCCEEDED и копится в refunded_kop. Не вычесть его —
        # значит записать себе в доход деньги, которые мы уже вернули.
        uid = await _user(sm, "+79990000032")
        async with sm() as s, s.begin():
            s.add(
                Payment(
                    id="pay-2",
                    user_id=uid,
                    product_key="tryon_10",
                    amount_rub=249,
                    credits=10,
                    status=PaymentStatus.SUCCEEDED,
                    channel="yookassa",
                    refunded_kop=10_000,
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        row = next(r for r in rep.rows if r.user_id == uid)
        assert row.revenue_rub == pytest.approx(149.0)

    async def test_незавершённый_платёж_не_доход(self, sm: async_sessionmaker) -> None:
        uid = await _user(sm, "+79990000033")
        async with sm() as s, s.begin():
            s.add(
                Payment(
                    id="pay-3",
                    user_id=uid,
                    product_key="tryon_1",
                    amount_rub=49,
                    credits=1,
                    status=PaymentStatus.PENDING,
                    channel="yookassa",
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        row = next(r for r in rep.rows if r.user_id == uid)
        assert row.revenue_rub == 0

    async def test_сортировка_по_чистому_расходу(self, sm: async_sessionmaker) -> None:
        # Вопрос «где минуса» — про чистый расход. Тот, кто потребил столько же, но заплатил,
        # обязан стоять ниже того, кто съел бесплатно.
        payer = await _user(sm, "+79990000034")
        freeloader = await _user(sm, "+79990000035")
        async with sm() as s, s.begin():
            for who in (payer, freeloader):
                for i in range(3):
                    s.add(TryOnResult(user_id=who, result_key=f"t{who}{i}.png"))
            s.add(
                Payment(
                    id="pay-4",
                    user_id=payer,
                    product_key="tryon_10",
                    amount_rub=249,
                    credits=10,
                    status=PaymentStatus.SUCCEEDED,
                    channel="yookassa",
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        ids = [r.user_id for r in rep.rows]
        assert ids.index(freeloader) < ids.index(payer)


class TestFeatures:
    def test_пожизненные_и_суточные_потолки_не_смешиваются(self) -> None:
        # Сложить их значило бы соврать про обе половины: пожизненная квота выбирается один раз
        # навсегда, суточный лимит набегает заново каждые сутки.
        feats = money.features(_settings(), RATE)
        kinds = {f.ceiling_kind for f in feats}
        assert kinds == {"lifetime", "day"}

    def test_цена_вызова_fashn_совпадает_со_ставкой(self) -> None:
        # Цифры в прайс-листе и в строках людей обязаны сходиться, иначе одна из них врёт.
        s = _settings()
        r = money.rates(s, RATE)
        feats = {f.key: f for f in money.features(s, RATE)}
        assert feats["wardrobe_add"].unit_rub == pytest.approx(r.packshot_rub, abs=0.01)
        assert feats["login_code"].unit_rub == pytest.approx(r.sms_rub)

    def test_пэкшот_стоит_столько_кредитов_сколько_задаёт_режим(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Owner 2026-09-12: fast 1 кредит, дальше по +1. Раньше пэкшот везде считался одним
        # кредитом, и на balanced/quality отчёт молча занижал расход. Ставка одна на прайс-лист,
        # строки людей и помесячную сетку — здесь держим, что прайс-лист и ставка сходятся.
        s = _settings()
        for mode, credits in (("fast", 1), ("balanced", 2), ("quality", 3), ("Quality ", 3)):
            monkeypatch.setattr(s, "bg_removal_packshot_generation_mode", mode)
            r = money.rates(s, RATE)
            assert r.packshot_credits == credits, mode
            assert r.packshot_rub == pytest.approx(credits * r.fashn_call_rub, abs=0.001)
            feats = {f.key: f for f in money.features(s, RATE)}
            assert feats["wardrobe_add"].unit_rub == pytest.approx(r.packshot_rub, abs=0.01)
        # Опечатка в Coolify — не повод считать деньги с потолка: по минимуму, как у fast.
        monkeypatch.setattr(s, "bg_removal_packshot_generation_mode", "ultra")
        assert money.rates(s, RATE).packshot_credits == 1

    def test_платные_фичи_помечены(self) -> None:
        feats = {f.key: f for f in money.features(_settings(), RATE)}
        assert feats["tryon_feed"].paid_by_user
        assert feats["tryon_look"].paid_by_user
        assert not feats["daily_look"].paid_by_user


