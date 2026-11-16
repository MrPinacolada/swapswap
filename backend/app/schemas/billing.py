"""Billing contract (D-55). Source of truth для TS-зеркал (mobile lib/payments + landing).

Клиент НИКОГДА не хардкодит цены/продукты — только /billing/config (в iOS-бандле их нет
вообще, D-55 §9). Баланс никогда не приходит с клиента.
"""

from __future__ import annotations

from typing import Final, Literal, get_args

from pydantic import BaseModel, Field, field_validator


class BillingProductOut(BaseModel):
    key: str  # tryon_* | look_* (префикс = кошелёк)
    credits: int
    price_rub: int  # целые ₽ (инвариант: никаких float в деньгах)
    # Кошельки НЕЗАВИСИМЫ (owner 2026-07-29): tryon — одиночные примерки, look — образы.
    wallet: Literal["tryon", "look"]


class PeriodProductOut(BaseModel):
    """Доступ на 30 дней (волна 6, 2.3): каталог только с сервера, клиент цен не хардкодит.
    `includes` — что входит, реальными числами (3.1); те же строки в боте, на сайте и в оферте."""

    key: Literal["basic_30", "pro_30"]
    plan: Literal["basic", "pro"]
    days: int
    price_rub: int
    includes: list[str]


class BillingConfigOut(BaseModel):
    enabled: bool  # серверный kill-switch: false → клиент прячет кассу целиком
    products: list[BillingProductOut]
    balance: int  # кошелёк TRYON (wire-имя без префикса — совместимость)
    look_balance: int
    #: Волна 6: периоды Basic и Pro; пусто, пока `ACCESS_PERIODS_ENABLED` выключен.
    periods: list[PeriodProductOut] = []


class BillingCatalogOut(BaseModel):
    """ПУБЛИЧНЫЙ каталог (без баланса, без ПД) — витрина цен для страницы /pricing лендинга.
    ЮKassa при верификации магазина требует, чтобы цены были видны БЕЗ авторизации, а прайс
    обязан жить в одном месте (конфиг бэка), иначе лендинг разъедется с реальными ценами.
    `enabled` — включена ли касса прямо сейчас (цены показываем всегда, кнопку — нет)."""

    enabled: bool
    products: list[BillingProductOut]
    # Сколько даём бесплатно — чтобы страница не хардкодила и это (D-55: гранты в config).
    free_tryon_credits: int
    free_look_credits: int
    periods: list[PeriodProductOut] = []


#: Поводы экрана доступа и оплаты — ЕДИНСТВЕННЫЙ список (SPEC-0-1, 1.2): стена, кончились
#: примерки, видео недели, плашка конца срока, профиль; мудборд, Нить и Шкаф без остатка (D-189).
#: `access.OFFER_TRIGGERS` и схемы событий в `analytics` берут его отсюда, своих копий нет.
OfferTrigger = Literal[
    "wall", "tryon_out", "video", "ending", "profile", "mood", "stylist", "wardrobe"
]
OFFER_TRIGGERS: Final[tuple[str, ...]] = get_args(OfferTrigger)


class PaymentCreateIn(BaseModel):
    product_key: str
    channel: Literal["app", "landing", "bot"] = "app"  # аналитика воронки
    #: Повод экрана оплаты в приложении (волна 6, 2.4) — в `access_payment_created` (сверка 26.10,
    #: раздел E). Сайт и старые клиенты его не шлют.
    trigger: OfferTrigger | None = None

    @field_validator("trigger", mode="before")
    @classmethod
    def _known_trigger(cls, v: object) -> object:
        # Повод из будущей сборки — «не знаем», а не 422 на оплате (как `ShopOutIn.entry`).
        return v if v in OFFER_TRIGGERS else None


class PaymentCreateOut(BaseModel):
    payment_id: str
    confirmation_url: str  # hosted-страница ЮKassa; клиент делает redirect/openURL


class BalanceOut(BaseModel):
    balance: int  # TRYON
    look_balance: int


class BotOfferIn(BaseModel):
    """POST /billing/bot-offer (волна 6, 2.4): только повод. Тариф и цену выбирает сервер по поводу
    и текущему тарифу — клиент их не присылает (security T3)."""

    trigger: OfferTrigger


class BotOfferOut(BaseModel):
    """Без цен и ссылок на оплату: этот ответ читает iOS (CI-гейт кассы его пропускает)."""

    # `nothing_to_offer`: предложить нечего (Pro и следующий срок) — клиент показывает статус
    # «Pro до …. Потом до …», без слов про оплату (ответ читает и iOS).
    outcome: Literal[
        "sent",
        "link_required",
        "consent_required",
        "already_sent",
        "nothing_to_offer",
        "unavailable",
    ]
    #: `link_required` — ссылка привязки бота с непрозрачным токеном (повод на сервере); `sent` и
    #: `already_sent` — ссылка на чат бота. Ссылок на оплату здесь не бывает.
    deep_link: str | None = None


class NudgeIn(BaseModel):
    """POST /billing/nudge: какой кошелёк опустел. Никаких сумм и товаров — только метка."""

    wallet: Literal["tryon", "look"] = "tryon"


class AdminAdjustIn(BaseModel):
    """Ручная коррекция баланса примерок модератором (аудит 2.7).

    `ticket` — номер обращения, он же ключ идемпотентности: повтор с тем же номером ничего не
    меняет, поэтому «нажал дважды» и ретрай запроса безопасны. Без этой ручки оферта п. 5.2
    (вернуть единицу за дефектный результат) исполнялась бы INSERT'ом в боевую БД руками.
    """

    user_id: int
    amount: int = Field(ge=-1000, le=1000)  # знаковое: +N вернуть, −N снять
    ticket: str = Field(min_length=3, max_length=64)
    wallet: Literal["tryon", "look"] = "tryon"


class AdminAdjustOut(BaseModel):
    user_id: int
    wallet: Literal["tryon", "look"]
    balance: int
