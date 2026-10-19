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

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import BgStatus, DealStatus, ItemStatus, PaymentStatus, WardrobeSourceType
from app.models.item import Item
from app.models.payment import Payment
from app.models.tryon_result import TryOnResult
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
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


async def _item(sm: async_sessionmaker, owner_id: int, meta: dict | None, photos: int = 3) -> int:
    async with sm() as s, s.begin():
        cat = Category(key=f"C{owner_id}", name="Платья", base_price_points=9)
        s.add(cat)
        await s.flush()
        it = Item(
            owner_id=owner_id,
            category_id=cat.id,
            title="Вещь",
            photos=[f"items/{i}.jpg" for i in range(photos)],
            status=ItemStatus.ACTIVE,
            moderation_meta=meta,
        )
        s.add(it)
        await s.flush()
        return it.id


class TestNeuroCost:
    def test_факт_вытесняет_оценку(self) -> None:
        s = _settings()
        exact = [({"usage": {"in": 10_000, "out": 500, "calls": 2}, "attempts": [{}, {}]}, 5)]
        rub, passes, is_exact = money._neuro_cost(exact, s, RATE)
        assert is_exact
        assert passes == 2
        # 10k входа по $2/1M + 500 выхода по $10/1M, курс 100 → (0.02 + 0.005) × 100
        assert rub == pytest.approx(2.5, rel=1e-6)

    def test_без_usage_считаем_по_кадрам(self) -> None:
        s = _settings()
        est = [({"attempts": [{"n": 0}]}, 2)]
        rub, passes, is_exact = money._neuro_cost(est, s, RATE)
        assert not is_exact
        assert passes == 1
        tok_in = 2 * s.cost_photo_tokens_est + s.cost_prompt_tokens_est
        expected = (tok_in * 2.0 + 300 * 10.0) / 1_000_000 * 100.0
        assert rub == pytest.approx(expected, rel=1e-6)

    def test_быстрый_текстовый_проход_не_проход(self) -> None:
        # Он не видит картинок и стоит копейки на Haiku. Засчитать его как vision-проход значило
        # бы приписать вещи расход, которого не было.
        s = _settings()
        rub, passes, _ = money._neuro_cost([({"attempts": [{"pass": "text_only"}]}, 3)], s, RATE)
        assert passes == 0
        assert rub == 0.0

    def test_вещь_без_меты_ничего_не_стоит(self) -> None:
        rub, passes, _ = money._neuro_cost([(None, 3)], _settings(), RATE)
        assert (rub, passes) == (0.0, 0)


@pytest.mark.asyncio
class TestReport:
    async def test_обязательная_часть_минимум_один_код(self, sm: async_sessionmaker) -> None:
        # Счётчик заведён позже людей: у старых аккаунтов ноль. Но аккаунт существует только
        # после введённого кода — значит один код оплачен заведомо.
        uid = await _user(sm, "+79990000001")
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        row = next(r for r in rep.rows if r.user_id == uid)
        assert row.sms_count == 1
        assert row.mandatory_rub == pytest.approx(_settings().cost_sms_unit_rub)
        assert row.total_rub == row.mandatory_rub

    async def test_счётчик_кодов_уважается_когда_он_есть(self, sm: async_sessionmaker) -> None:
        uid = await _user(sm, "+79990000002", sms_sent=3)
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        row = next(r for r in rep.rows if r.user_id == uid)
        assert row.sms_count == 3
        assert row.mandatory_rub == pytest.approx(3 * _settings().cost_sms_unit_rub)

    async def test_вызовы_fashn_по_ставке_кредита(self, sm: async_sessionmaker) -> None:
        uid = await _user(sm, "+79990000003")
        async with sm() as s, s.begin():
            s.add(TryOnResult(user_id=uid, item_id=None, result_key="tryon/a.png"))
            s.add(TryOnResult(user_id=uid, item_id=None, result_key="tryon/b.png"))
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        row = next(r for r in rep.rows if r.user_id == uid)
        assert row.tryons == 2
        # Волна 0 SWAP 2.0: вызов примерки — кредиты режима (balanced = 2), не один кредит.
        assert rep.rates.tryon_credits == 2
        assert row.fashn_rub == pytest.approx(2 * rep.rates.tryon_call_rub, abs=0.01)

    async def test_пэкшот_в_строке_человека_идёт_по_ставке_режима(
        self, sm: async_sessionmaker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Цифра в строке человека обязана сходиться с прайс-листом: примерка и пэкшот — столько
        # кредитов, сколько задаёт их режим (волна 0 SWAP 2.0). Иначе одна из таблиц врёт.
        monkeypatch.setattr(_settings(), "bg_removal_packshot_generation_mode", "balanced")
        uid = await _user(sm, "+79990000033")
        async with sm() as s, s.begin():
            s.add(TryOnResult(user_id=uid, item_id=None, result_key="tryon/c.png"))
            s.add(
                WardrobeItem(
                    user_id=uid,
                    source_type=WardrobeSourceType.OWN,
                    original_photo_key="w.jpg",
                    bg_status=BgStatus.DONE,
                    bg_packshot=True,
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        row = next(r for r in rep.rows if r.user_id == uid)
        assert (row.tryons, row.packshots) == (1, 1)
        assert rep.rates.packshot_credits == 2
        assert row.fashn_rub == pytest.approx(
            rep.rates.tryon_call_rub + rep.rates.packshot_rub, abs=0.01
        )
        assert row.fashn_rub == pytest.approx(4 * rep.rates.fashn_call_rub, abs=0.01)

    async def test_сортировка_по_убыванию_трат(self, sm: async_sessionmaker) -> None:
        # Вопрос «на кого уходят деньги» должен читаться с первой строки, а не со скролла.
        quiet = await _user(sm, "+79990000004")
        loud = await _user(sm, "+79990000005")
        async with sm() as s, s.begin():
            for i in range(5):
                s.add(TryOnResult(user_id=loud, item_id=None, result_key=f"tryon/{i}.png"))
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        ids = [r.user_id for r in rep.rows]
        assert ids.index(loud) < ids.index(quiet)

    async def test_посевные_аккаунты_вне_отчёта_по_умолчанию(self, sm: async_sessionmaker) -> None:
        seed = await _user(sm, "+79990000006", is_seed=True)
        async with sm() as s:
            plain = await money.report(s, _settings(), RATE)
            withseed = await money.report(s, _settings(), RATE, include_seed=True)
        assert seed not in [r.user_id for r in plain.rows]
        assert seed in [r.user_id for r in withseed.rows]

    async def test_доля_точного_расхода_считается(self, sm: async_sessionmaker) -> None:
        # Смешивать факт и оценку молча нельзя: страница обязана сказать, какой части верить.
        u1 = await _user(sm, "+79990000007")
        u2 = await _user(sm, "+79990000008")
        await _item(sm, u1, {"usage": {"in": 10_000, "out": 0, "calls": 1}, "attempts": [{}]})
        await _item(sm, u2, {"attempts": [{}]})
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        assert 0.0 < rep.neuro_exact_share < 1.0

    async def test_итог_сходится_с_суммой_строк(self, sm: async_sessionmaker) -> None:
        await _user(sm, "+79990000009")
        uid = await _user(sm, "+79990000010")
        async with sm() as s, s.begin():
            s.add(TryOnResult(user_id=uid, item_id=None, result_key="tryon/x.png"))
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        assert rep.spend_total_rub == pytest.approx(sum(r.total_rub for r in rep.rows), abs=0.05)
        assert rep.spend_total_rub == pytest.approx(
            rep.mandatory_total_rub + rep.neuro_total_rub + rep.fashn_total_rub, abs=0.05
        )

    async def test_постоянные_расходы_не_размазаны_по_людям(self, sm: async_sessionmaker) -> None:
        # 2800 ₽/мес платятся и при нуле пользователей. В строке человека их быть не должно —
        # иначе приход ещё одного читался бы как рост расходов.
        uid = await _user(sm, "+79990000011")
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE)
        row = next(r for r in rep.rows if r.user_id == uid)
        assert row.total_rub < rep.infra_monthly_rub
        assert rep.infra_monthly_rub == _settings().cost_infra_monthly_rub

    async def test_постоянные_можно_передать_снаружи(self, sm: async_sessionmaker) -> None:
        # D-138 (draft): роутер передаёт Σ `fixed_costs`; без аргумента — прежний env-скаляр.
        await _user(sm, "+79990000017")
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE, infra_monthly_rub=2500)
            plain = await money.report(s, _settings(), RATE)
        assert rep.infra_monthly_rub == 2500
        assert rep.rates.infra_monthly_rub == 2500
        assert plain.infra_monthly_rub == _settings().cost_infra_monthly_rub

    async def test_учётка_crm_вне_отчёта_даже_с_посевом(self, sm: async_sessionmaker) -> None:
        # Security R-58 / BA AC-25: приглашённый админ живёт в users как `admin:{login}` с
        # is_moderator=True. Это не seed (семантика D-86 другая), и ни `include_seed`, ни фильтр
        # по номерам его не касаются — исключение отдельное и безусловное.
        mod = await _user(sm, "admin:anya", is_moderator=True)
        async with sm() as s:
            plain = await money.report(s, _settings(), RATE)
            withseed = await money.report(s, _settings(), RATE, include_seed=True)
        assert mod not in [r.user_id for r in plain.rows]
        assert mod not in [r.user_id for r in withseed.rows]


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


@pytest.mark.asyncio
class TestExcludeAndDeals:
    async def test_свои_номера_выкидываются_до_сумм(self, sm: async_sessionmaker) -> None:
        # Главное свойство фильтра: итог обязан стать «без нашего учёта», а не просто спрятать
        # строки. Спрятанная строка, оставшаяся в сумме, — худший из возможных исходов.
        ours = await _user(sm, "+79995550001")
        theirs = await _user(sm, "+79161234567")
        async with sm() as s, s.begin():
            s.add(TryOnResult(user_id=ours, item_id=None, result_key="tryon/o.png"))
        async with sm() as s:
            full = await money.report(s, _settings(), RATE)
            filtered = await money.report(s, _settings(), RATE, exclude_phones=["+7999"])
        assert ours in [r.user_id for r in full.rows]
        assert ours not in [r.user_id for r in filtered.rows]
        assert theirs in [r.user_id for r in filtered.rows]
        assert filtered.excluded_by_phone == 1
        assert filtered.spend_total_rub < full.spend_total_rub

    async def test_префикс_режет_диапазон(self, sm: async_sessionmaker) -> None:
        for n in range(3):
            await _user(sm, f"+7999777000{n}")
        keep = await _user(sm, "+79161112233")
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE, exclude_phones=["+7999777"])
        assert [r.user_id for r in rep.rows] == [keep]

    async def test_сделка_считается_обеим_сторонам_а_в_итоге_одна(
        self, sm: async_sessionmaker
    ) -> None:
        # У передачи две стороны, и она стоила нам одинаково с обеих. Но в знаменателе
        # себестоимости она обязана быть ОДНА, иначе цифра вдвое ниже правды.
        giver = await _user(sm, "+79990000021")
        receiver = await _user(sm, "+79990000022")
        item_id = await _item(sm, giver, None)
        async with sm() as s, s.begin():
            s.add(
                Deal(
                    item_id=item_id,
                    giver_id=giver,
                    receiver_id=receiver,
                    status=DealStatus.COMPLETED,
                    settled_at=datetime.now(UTC),
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE, days=30)
        assert rep.deals_period == 1
        assert rep.deals_total == 1
        by_id = {r.user_id: r for r in rep.rows}
        assert by_id[giver].deals_period == 1
        assert by_id[receiver].deals_period == 1
        assert rep.cost_per_deal_rub == pytest.approx(rep.spend_total_rub, abs=0.05)

    async def test_старая_сделка_вне_окна(self, sm: async_sessionmaker) -> None:
        giver = await _user(sm, "+79990000023")
        receiver = await _user(sm, "+79990000024")
        item_id = await _item(sm, giver, None)
        async with sm() as s, s.begin():
            s.add(
                Deal(
                    item_id=item_id,
                    giver_id=giver,
                    receiver_id=receiver,
                    status=DealStatus.COMPLETED,
                    settled_at=datetime.now(UTC) - timedelta(days=90),
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE, days=30)
        # За период её нет, за всё время — есть: себестоимость передачи считается на всю историю.
        assert rep.deals_period == 0
        assert rep.deals_total == 1

    async def test_незавершённая_сделка_не_сделка(self, sm: async_sessionmaker) -> None:
        giver = await _user(sm, "+79990000025")
        receiver = await _user(sm, "+79990000026")
        item_id = await _item(sm, giver, None)
        async with sm() as s, s.begin():
            s.add(
                Deal(
                    item_id=item_id,
                    giver_id=giver,
                    receiver_id=receiver,
                    status=DealStatus.AGREED,
                    accepted_at=datetime.now(UTC),
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE, days=30)
        assert rep.deals_period == 0
        assert rep.deals_total == 0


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
            s.add(TryOnResult(user_id=uid, item_id=None, result_key="tryon/p.png"))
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
                    s.add(TryOnResult(user_id=who, item_id=None, result_key=f"t{who}{i}.png"))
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


@pytest.mark.asyncio
class TestDealScope:
    """Замок на находку владельца 2026-09-07: он убрал фильтром два своих аккаунта с восемью и
    четырьмя передачами, а общее число сделок упало с 15 всего до 14. Причина — сделка считалась,
    если в отчёте ХОТЬ ОДНА сторона. Но фильтр называется «считать без нашего учёта»: передача, где
    одной стороной были мы сами, — наша активность, а не рынок."""

    async def test_сделка_с_исключённым_аккаунтом_не_считается(
        self, sm: async_sessionmaker
    ) -> None:
        ours = await _user(sm, "+79995550001")
        theirs = await _user(sm, "+79161110001")
        item_id = await _item(sm, ours, None)
        async with sm() as s, s.begin():
            s.add(
                Deal(
                    item_id=item_id,
                    giver_id=ours,
                    receiver_id=theirs,
                    status=DealStatus.COMPLETED,
                    settled_at=datetime.now(UTC),
                )
            )
        async with sm() as s:
            full = await money.report(s, _settings(), RATE)
            filtered = await money.report(s, _settings(), RATE, exclude_phones=["+7999555"])
        assert full.deals_total == 1
        assert full.deals_period == 1
        # Наш аккаунт убран → передача с ним из счёта уходит целиком, а не наполовину.
        assert filtered.deals_total == 0
        assert filtered.deals_period == 0
        # И у оставшегося человека она тоже не висит: колонка и итог считаются одним правилом.
        assert next(r for r in filtered.rows if r.user_id == theirs).deals_period == 0

    async def test_сделка_между_двумя_живыми_остаётся(self, sm: async_sessionmaker) -> None:
        a = await _user(sm, "+79161110002")
        b = await _user(sm, "+79161110003")
        item_id = await _item(sm, a, None)
        async with sm() as s, s.begin():
            s.add(
                Deal(
                    item_id=item_id,
                    giver_id=a,
                    receiver_id=b,
                    status=DealStatus.COMPLETED,
                    settled_at=datetime.now(UTC),
                )
            )
        async with sm() as s:
            rep = await money.report(s, _settings(), RATE, exclude_phones=["+7999555"])
        assert rep.deals_total == 1
        by_id = {r.user_id: r for r in rep.rows}
        assert by_id[a].deals_period == 1 and by_id[b].deals_period == 1

    async def test_передача_с_посевным_в_знаменатель_не_идёт(self, sm: async_sessionmaker) -> None:
        # Посевные исключены из отчёта по умолчанию — значит и передачи с ними не рынок.
        seed = await _user(sm, "+79995550002", is_seed=True)
        human = await _user(sm, "+79161110004")
        item_id = await _item(sm, seed, None)
        async with sm() as s, s.begin():
            s.add(
                Deal(
                    item_id=item_id,
                    giver_id=seed,
                    receiver_id=human,
                    status=DealStatus.COMPLETED,
                    settled_at=datetime.now(UTC),
                )
            )
        async with sm() as s:
            plain = await money.report(s, _settings(), RATE)
            withseed = await money.report(s, _settings(), RATE, include_seed=True)
        assert plain.deals_total == 0
        assert withseed.deals_total == 1
