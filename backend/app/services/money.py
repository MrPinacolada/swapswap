"""Себестоимость: во что нам обходится пользователь (D-136, аналитика денег в CRM).

ВОПРОС, НА КОТОРЫЙ ОТВЕЧАЕТ МОДУЛЬ (владелец 2026-09-07): сколько мы тратим на человека
обязательно, сколько — в зависимости от его поведения, и сколько уже потратили на каждого и на
всех вместе. Всё в рублях.

ТРИ СЛОЯ, И ИХ НЕЛЬЗЯ СКЛАДЫВАТЬ В ОДНУ КОЛОНКУ:

1. **Постоянные** — сервер и VDS. Не зависят ни от числа людей, ни от их поведения: и при нуле
   пользователей платятся те же 2800 ₽/мес. Делить их на человека можно только как справочную
   «доля на активного за месяц», и именно так они и показаны — отдельной строкой, а не колонкой
   в таблице людей. Колонка создавала бы ложную линейность: пришёл ещё один человек — «расходы
   выросли», хотя не выросло ничего.
2. **Обязательные на человека** — вход по номеру. Единственная трата, которая случается у
   КАЖДОГО и ровно потому, что он появился.
3. **Переменные** — нейромодерация его вещей и вызовы fashn (примерки, шаги образов, пэкшоты).
   Здесь и живёт разброс: человек без вещей стоит 1.89 ₽, человек с гардеробом и образами — на
   два порядка больше.

ТОЧНО И ОЦЕНОЧНО. Вызовы fashn считаются по строкам в базе — это точные числа. Нейромодерация до
2026-09-07 фактического расхода токенов не писала, поэтому за прошлое идёт оценка по числу
проходов и кадров; с этой даты в `moderation_meta.usage` копится факт, и он всегда в приоритете.
Отчёт возвращает `neuro_exact_share` — какую долю нейро-расхода мы знаем точно. Смешивать оценку
с фактом молча нельзя: решения принимаются по цифре, а доверие к ней разное.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import FASHN_VIDEO_CREDITS, Settings
from app.models.deal import Deal
from app.models.enums import DealStatus, PaymentStatus
from app.models.feature_usage import FeatureUsage
from app.models.item import Item
from app.models.look import Look
from app.models.payment import Payment
from app.models.tryon_result import TryOnResult
from app.models.user import ADMIN_PHONE_PREFIX, User
from app.models.wardrobe_item import WardrobeItem
from app.services import activity, fashn_credits
from app.services.fx import FxRate
from app.services.mood import consts as mood_consts

#: Оценка выходных токенов одного vision-прохода: модель возвращает форс-тул с десятком коротких
#: полей. Порядок величины проверяем фактическим usage, как только он накопится.
_OUT_TOKENS_EST = 300

#: Потолок разбора. Таблицы вещей и гардероба на альфе — сотни строк, и полный проход честнее
#: любой хитрой агрегации в SQL. Если когда-нибудь упрёмся, здесь и будет видно, что пора
#: считать инкрементально, а не что отчёт молча начал врать.
_MAX_ROWS = 200_000

#: Потолок числа префиксов в фильтре. Не безопасность (ручка модераторская), а защита от
#: случайно вставленного в поле списка на тысячу строк, который превратится в OR на тысячу LIKE.
_MAX_PHONE_FILTERS = 20


def phone_prefixes(raw: str | None) -> list[str]:
    """Строка из формы → список префиксов номера для исключения «наших» аккаунтов.

    В базе номер лежит нормализованным (`+7XXXXXXXXXX`), а руками набирают как придётся. Фильтр,
    который молча не совпал, — это неверный итог, выглядящий нормально, поэтому приводка тут
    заведомо щедрая: разделяем по запятой, точке с запятой, переносу строки и по знаку `+`;
    внутри записи выкидываем скобки, дефисы и пробелы; `8` в начале превращаем в `+7`.

    Разбор устроен в таком порядке НЕ случайно. Наивное «разбить по пробелам» рвало
    `+7 (999) 000-11-22` на три куска, и фильтр вырезал бы всю страну по префиксу `+7`
    (поймано тестом). Пробел внутри номера — разделитель групп цифр, а не записей.

    Это ПРЕФИКСЫ, а не номера целиком: `+7999` вырезает весь тестовый диапазон одной строкой.
    """
    if not raw:
        return []
    out: list[str] = []
    for chunk in raw.replace(";", ",").replace("\n", ",").split(","):
        # Запись отделяет либо запятая, либо собственный `+`. Пробел разделяет записи только
        # там, где плюсов нет вовсе — иначе он часть форматирования номера.
        pieces = chunk.split("+") if "+" in chunk else chunk.split()
        for piece in pieces:
            digits = "".join(ch for ch in piece if ch.isdigit())
            if not digits:
                continue
            if digits.startswith("8") and len(digits) > 1:
                digits = "7" + digits[1:]
            out.append("+" + digits)
            if len(out) >= _MAX_PHONE_FILTERS:
                return out
    return out


@dataclass(frozen=True)
class Rates:
    """Ставки в рублях — то, из чего собраны все суммы отчёта."""

    usd_rub: float
    usd_rub_source: str
    usd_rub_at: str | None
    usd_rub_markup_pct: float
    sms_rub: float
    #: Цена ОДНОГО кредита fashn (имя историческое: до волны 0 вызов считался за кредит).
    fashn_call_rub: float
    #: Кредитов за вызов примерки в текущем `tryon_generation_mode` (balanced = 2) и его цена.
    tryon_credits: int
    tryon_call_rub: float
    #: Пэкшот — НЕ один вызов fashn: кредитов за него столько, сколько задаёт режим
    #: (`Settings.packshot_credits`: fast 1, balanced 2, quality 3). Отдельной ставкой, чтобы
    #: строки людей, прайс-лист и помесячная сетка брали одно и то же число.
    packshot_credits: int
    packshot_rub: float
    #: Справочно: сколько стоит ОДИН оценочный проход модерации (3 кадра) — чтобы порядок
    #: величины читался без калькулятора.
    neuro_pass_rub_est: float
    infra_monthly_rub: float


@dataclass(frozen=True)
class FeatureCost:
    """Одна платная ДЛЯ НАС фича: во что обходится разовое использование и где у неё потолок."""

    key: str
    title: str
    #: Что именно тратится за одно использование — словами, чтобы цена не выглядела магией.
    what: str
    unit_rub: float
    #: Бесплатных раз, которые мы даём. Текстом: у одних квота пожизненная, у других её нет.
    free: str
    #: Замок, ограничивающий ущерб: пожизненная квота либо суточный лимит.
    cap: str
    ceiling_rub: float
    #: "lifetime" — больше человек не съест никогда; "day" — столько в СУТКИ, и так каждый день.
    ceiling_kind: str
    #: Человек может доплатить и пользоваться сверх квоты. Тогда его платежи гасят наш расход —
    #: см. колонку «доход» в таблице людей.
    paid_by_user: bool = False
    note: str = ""


@dataclass(frozen=True)
class UserSpend:
    user_id: int
    name: str | None
    city: str | None
    created_at: Any
    is_seed: bool
    deleted: bool
    # Единицы
    sms_count: int
    items: int
    neuro_passes: int
    tryons: int
    look_calls: int
    packshots: int
    #: Завершённых сделок за выбранный период — как отдающая ИЛИ как получающая сторона.
    deals_period: int
    # Деньги, ₽
    mandatory_rub: float
    neuro_rub: float
    fashn_rub: float
    total_rub: float
    #: Сколько человек нам заплатил (успешные платежи минус возвраты).
    revenue_rub: float
    #: Расход минус доход. Плюс — мы в минусе на эту сумму, минус — человек окупил себя.
    net_rub: float
    #: Расход на нейро посчитан по фактическому usage, а не по оценке.
    neuro_exact: bool


@dataclass(frozen=True)
class MoneyReport:
    rates: Rates
    users_total: int
    users_counted: int
    spend_total_rub: float
    mandatory_total_rub: float
    neuro_total_rub: float
    fashn_total_rub: float
    revenue_total_rub: float
    net_total_rub: float
    neuro_exact_share: float
    #: Сделки: за период и за всё время. Обе — DISTINCT: у сделки две стороны, и сумма по людям
    #: посчитала бы каждую дважды.
    deals_period: int
    deals_total: int
    days: int
    #: Себестоимость одной состоявшейся передачи (`DealStatus.COMPLETED`). Считается на ВСЁ
    #: время с обеих сторон дроби: делить накопленный расход на сделки одного месяца значило бы
    #: получить красивую чепуху.
    cost_per_deal_rub: float
    #: Сколько строк убрал фильтр по номерам (наши аккаунты).
    excluded_by_phone: int
    features: list[FeatureCost]
    #: Потолок на одного человека. Два числа, а не одно: пожизненные квоты человек выбирает
    #: один раз навсегда, а суточные лимиты набегают заново КАЖДЫЕ сутки.
    max_per_user_lifetime_rub: float
    max_per_user_daily_rub: float
    #: Постоянные — отдельно от всего остального (см. докстринг модуля).
    infra_monthly_rub: float
    infra_per_active_user_rub: float
    active_users_30d: int
    avg_per_user_rub: float
    median_per_user_rub: float
    rows: list[UserSpend]


def rates(s: Settings, fx: FxRate, *, infra_monthly_rub: float | None = None) -> Rates:
    """`infra_monthly_rub` — Σ таблицы `fixed_costs` (D-138 (draft)); `None` = таблица пуста →
    фолбэк на `cost_infra_monthly_rub` из env, чтобы прежний отчёт не терял цифру."""
    fashn = s.cost_fashn_credit_usd * fx.rate
    est_in = 3 * s.cost_photo_tokens_est + s.cost_prompt_tokens_est
    pass_rub = (
        (est_in * s.cost_neuro_in_usd_mtok + _OUT_TOKENS_EST * s.cost_neuro_out_usd_mtok)
        / 1_000_000
        * fx.rate
    )
    return Rates(
        usd_rub=round(fx.rate, 4),
        usd_rub_source=fx.source,
        usd_rub_at=fx.at.isoformat() if fx.at else None,
        usd_rub_markup_pct=fx.markup_pct,
        sms_rub=s.cost_sms_unit_rub,
        fashn_call_rub=round(fashn, 4),
        tryon_credits=fashn_credits.credits_for(None, s),
        tryon_call_rub=round(fashn * fashn_credits.credits_for(None, s), 4),
        packshot_credits=s.packshot_credits,
        packshot_rub=round(fashn * s.packshot_credits, 4),
        neuro_pass_rub_est=round(pass_rub, 4),
        infra_monthly_rub=(
            s.cost_infra_monthly_rub if infra_monthly_rub is None else infra_monthly_rub
        ),
    )


def _neuro_pass_rub(photos: int, s: Settings, fx: FxRate) -> float:
    """Во что обходится ОДИН проход модерации с заданным числом кадров."""
    tok_in = photos * s.cost_photo_tokens_est + s.cost_prompt_tokens_est
    usd = (tok_in * s.cost_neuro_in_usd_mtok + _OUT_TOKENS_EST * s.cost_neuro_out_usd_mtok) / 1e6
    return usd * fx.rate


#: §13.5 спеки tg-autopost: оценка ОДНОГО вызова стилиста (Opus, ~3 тыс. токенов входа на пул
#: до 60 вещей и погоду, ~500 выхода с размышлением) — подпись единицы в сетке «Фичи». Рубли
#: самой строки считаются по ФАКТУ токенов журнала (`feature_usage.input/output_tokens`).
_STYLIST_IN_TOKENS_EST = 3000
_STYLIST_OUT_TOKENS_EST = 500


def opus_tokens_rub(s: Settings, fx: FxRate, *, in_tokens: int, out_tokens: int) -> float:
    """Рубли за токены Opus по ставкам `cost_opus_*` — единственная формула для строки стилиста."""
    usd = (in_tokens * s.cost_opus_in_usd_mtok + out_tokens * s.cost_opus_out_usd_mtok) / 1e6
    return usd * fx.rate


#: Волна 4 (Нить): оценка одного ответа — два вызова быстрой модели (разбор и ответ) по ~4 тыс.
#: токенов входа и ~1 тыс. выхода. Строка сетки считает рубли по факту токенов журнала.
_NIT_IN_TOKENS_EST = 8_000
_NIT_OUT_TOKENS_EST = 2_000


def nit_tokens_rub(
    s: Settings, fx: FxRate, *, in_tokens: int, out_tokens: int, deep: bool = False
) -> float:
    """Рубли за токены Нити по её ставкам (`stylist_*_usd_mtok`): быстрая — разбор, ответ,
    память; глубокая — фото в вопросе."""
    if deep:
        rate_in, rate_out = s.stylist_deep_in_usd_mtok, s.stylist_deep_out_usd_mtok
    else:
        rate_in, rate_out = s.stylist_fast_in_usd_mtok, s.stylist_fast_out_usd_mtok
    return (in_tokens * rate_in + out_tokens * rate_out) / 1e6 * fx.rate


def nit_answer_rub_est(s: Settings, fx: FxRate) -> float:
    return nit_tokens_rub(s, fx, in_tokens=_NIT_IN_TOKENS_EST, out_tokens=_NIT_OUT_TOKENS_EST)


#: Волна 5: оценка одной сборки коллажа — генерация у провайдера (≈ 0,05 $ на моделях с
#: референсами) и два вызова быстрой модели (текст и проверка). Факт — в `cost_usd_micro` журнала.
_MOOD_GEN_USD_EST = 0.05


def mood_build_rub_est(s: Settings, fx: FxRate) -> float:
    claude = nit_tokens_rub(s, fx, in_tokens=2 * 1500, out_tokens=2 * 300)
    return _MOOD_GEN_USD_EST * fx.rate + claude


def stylist_call_rub_est(s: Settings, fx: FxRate) -> float:
    return opus_tokens_rub(
        s, fx, in_tokens=_STYLIST_IN_TOKENS_EST, out_tokens=_STYLIST_OUT_TOKENS_EST
    )


#: §16.2 спеки tg-autopost: оценка ОДНОЙ картинки `gpt-image-1` 1024×1536 без факта `usage`
#: (подпись единицы в сетке «Фичи» и строки журнала, где провайдер токенов не дал). Выход по
#: прайсу OpenAI на 08.10 для портрета: `high` ≈ 6240 токенов, `medium` ≈ 1568, `low` ≈ 272;
#: прочие качества (`xhigh`, `max`, `auto`) считаем как `high`. Вход ≈ 3000: референс пака,
#: 3–4 фото вещей и текст пака; весь вход — по ставке картинок (см. `cost_gpt_image_*`).
_GPT_IMAGE_IN_TOKENS_EST = 3000
_GPT_IMAGE_OUT_TOKENS_EST: dict[str, int] = {"low": 272, "medium": 1568, "high": 6240}


def gpt_image_tokens_rub(s: Settings, fx: FxRate, *, in_tokens: int, out_tokens: int) -> float:
    """Рубли за токены `gpt-image-1` по ставкам `cost_gpt_image_in/out` — единственная формула
    строки «Картинки GPT автопостинга». Вход целиком по ставке картинок: журнал разбивки входа
    не хранит, а текст в нём — единицы процентов."""
    usd = (
        in_tokens * s.cost_gpt_image_in_usd_mtok + out_tokens * s.cost_gpt_image_out_usd_mtok
    ) / 1e6
    return usd * fx.rate


def gpt_image_call_rub_est(s: Settings, fx: FxRate) -> float:
    out = _GPT_IMAGE_OUT_TOKENS_EST.get(
        s.autopost_gpt_image_quality, _GPT_IMAGE_OUT_TOKENS_EST["high"]
    )
    return gpt_image_tokens_rub(s, fx, in_tokens=_GPT_IMAGE_IN_TOKENS_EST, out_tokens=out)


def _detect_call_rub(s: Settings, fx: FxRate) -> float:
    """Один вызов «Определить вещь по фото» (Haiku, один кадр). Вынесено из `features()`, чтобы
    помесячная сетка (`money_monthly`) считала по той же формуле, а не по своей копии."""
    det_in = s.cost_photo_tokens_est + s.cost_prompt_tokens_est
    det_usd = (
        det_in * s.cost_neuro_text_in_usd_mtok + _OUT_TOKENS_EST * s.cost_neuro_text_out_usd_mtok
    ) / 1e6
    return det_usd * fx.rate


def features(s: Settings, fx: FxRate) -> list[FeatureCost]:
    """Прайс-лист НАШИХ расходов: что стоит одно использование каждой фичи, сколько раз мы даём
    бесплатно и каким замком ограничен ущерб от одного человека.

    БЕСПЛАТНАЯ КВОТА И СУТОЧНЫЙ ЛИМИТ — РАЗНЫЕ ЗАМКИ, И СКЛАДЫВАТЬ ИХ НЕЛЬЗЯ. Пожизненная квота
    (примерки) ограничивает человека навсегда: три раза и всё. Суточный лимит (гардероб, образ
    дня) не ограничивает в сумме НИЧЕГО — он ограничивает скорость, и потолок по нему набегает
    каждые сутки заново. Поэтому итог — два числа: сложить их значило бы соврать про обе половины.

    Цены за раз берутся из тех же ставок, что и весь отчёт: цифры в этой таблице и в строках
    людей обязаны сходиться, иначе одна из них врёт.
    """
    credit = s.cost_fashn_credit_usd * fx.rate
    # Вызов примерки — столько кредитов, сколько стоит режим (balanced = 2): таблица максимумов,
    # поэтому и образ дня здесь по режиму своего фото, а не дешёвой готовой фигуры.
    call = credit * fashn_credits.credits_for(None, s)
    packshot = credit * s.packshot_credits
    # Модерация: по ПОТОЛКУ кадров, а не по типичному — это таблица максимумов.
    mod = _neuro_pass_rub(s.max_photos, s, fx)
    det = _detect_call_rub(s, fx)
    chain = s.wardrobe_tryon_chain_max_garments
    # SWAP 2.0, волна 1 (§2.4): образ входа — две вещи на ней в `quality`, проверка фото — один
    # кадр Sonnet (оценка: треть прохода модерации на три кадра).
    onb_call = credit * fashn_credits.credits_for(s.tryon_generation_mode_onboarding, s)
    onb_chain = s.onboarding_chain_max_garments
    body_check = _neuro_pass_rub(1, s, fx)

    return [
        FeatureCost(
            key="item_upload",
            title="Вещь в ленту",
            what="проход нейромодерации",
            unit_rub=round(mod, 2),
            free="всегда бесплатно",
            cap=f"{s.items_max_uploads_per_day} загрузок в сутки",
            ceiling_rub=round(s.items_max_uploads_per_day * mod, 2),
            ceiling_kind="day",
            note=f"цена при потолке в {s.max_photos} кадров; переотправка — ещё один проход",
        ),
        FeatureCost(
            key="wardrobe_add",
            title="Вещь в гардероб",
            what=(
                f"пэкшот fashn перед вырезкой фона "
                f"({s.bg_removal_packshot_generation_mode}: {s.packshot_credits} кр.)"
            ),
            unit_rub=round(packshot, 2),
            free="всегда бесплатно",
            # 22.09 товары магазинов стали платить пэкшот на кадре с моделью. С 24.09 (security
            # M-2) такой импорт списывает ОБЩИЙ с лентой бакет, поэтому отдельного слагаемого у
            # них нет: потолок остаётся согласованным «своих + из ленты», товарный бакет
            # `wardrobe_shop_adds_max_per_day` считает только бесплатный путь (готовый пэкшот).
            cap=(
                f"{s.wardrobe_own_uploads_max_per_day} своих + "
                f"{s.wardrobe_feed_adds_max_per_day} из ленты и товаров магазинов в сутки"
            ),
            ceiling_rub=round(
                (s.wardrobe_own_uploads_max_per_day + s.wardrobe_feed_adds_max_per_day) * packshot,
                2,
            ),
            ceiling_kind="day",
            note=(
                "при выключенном пэкшоте вырезка своя и бесплатная; у товара магазина пэкшот "
                "платится только на кадре с моделью — на готовом пэкшоте магазина его нет"
            ),
        ),
        FeatureCost(
            key="detect",
            title="Определить вещь по фото",
            what="вызов дешёвой модели",
            unit_rub=round(det, 2),
            free="всегда бесплатно",
            cap=f"{s.vision_detect_max_per_day} в сутки",
            ceiling_rub=round(s.vision_detect_max_per_day * det, 2),
            ceiling_kind="day",
        ),
        FeatureCost(
            key="tryon_feed",
            title="Примерка вещи из ленты",
            what=(
                f"вызов fashn ({s.tryon_generation_mode}: {fashn_credits.credits_for(None, s)} кр.)"
            ),
            unit_rub=round(call, 2),
            free=f"{s.tryon_welcome_credits} на человека, пожизненно",
            cap="дальше — платный пакет",
            ceiling_rub=round(s.tryon_welcome_credits * call, 2),
            ceiling_kind="lifetime",
            paid_by_user=True,
            note="сверх квоты платит человек (D-55) — его платежи вычитаются в колонке «чисто»",
        ),
        FeatureCost(
            key="tryon_look",
            title="Примерка образа",
            what=f"до {chain} вызовов fashn (по вещи в образе)",
            unit_rub=round(chain * call, 2),
            free=f"{s.wardrobe_tryon_free_looks} на человека, пожизненно",
            cap="дальше — кошелёк образов",
            ceiling_rub=round(s.wardrobe_tryon_free_looks * chain * call, 2),
            ceiling_kind="lifetime",
            paid_by_user=True,
        ),
        FeatureCost(
            key="daily_look",
            title="Образ дня",
            what=f"до {chain} вызовов fashn",
            unit_rub=round(chain * call, 2),
            free="бесплатно всегда (промо)",
            cap=f"{s.daily_look_renders_max_per_day} рендера в сутки",
            ceiling_rub=round(s.daily_look_renders_max_per_day * chain * call, 2),
            ceiling_kind="day",
            note="единственная фича, которая тратит деньги без действия человека",
        ),
        FeatureCost(
            key="onboarding_look",
            title="Образ входа на ней",
            what=(
                f"до {onb_chain} вызовов fashn ({s.tryon_generation_mode_onboarding}: "
                f"{fashn_credits.credits_for(s.tryon_generation_mode_onboarding, s)} кр.)"
            ),
            unit_rub=round(onb_chain * onb_call, 2),
            free="один раз на номер, за всю жизнь",
            cap=f"{s.onboarding_tryon_daily_cap} в сутки на всех",
            ceiling_rub=round(onb_chain * onb_call, 2),
            ceiling_kind="lifetime",
            note="SWAP 2.0: повтор после сбоя провайдера оплачиваем мы, человеку не считается",
        ),
        FeatureCost(
            key="onboarding_video",
            title="Видео образа входа",
            what="вызов fashn image-to-video (5 с, 720p)",
            unit_rub=round(credit * FASHN_VIDEO_CREDITS, 2),
            free="один раз на номер, вместе с образом входа",
            cap="выключатель ONBOARDING_VIDEO_ENABLED",
            ceiling_rub=round(credit * FASHN_VIDEO_CREDITS, 2),
            ceiling_kind="lifetime",
        ),
        FeatureCost(
            key="body_check",
            title="Проверка фото на входе",
            what="вызов Sonnet по одному кадру (оценка)",
            unit_rub=round(body_check, 2),
            free="каждая загрузка фото на входе",
            cap=f"{s.tryon_model_photo_max_per_day} в сутки",
            ceiling_rub=round(s.tryon_model_photo_max_per_day * body_check, 2),
            ceiling_kind="day",
        ),
        FeatureCost(
            key="stylist",
            title="Нить, ИИ-стилист",
            what="разбор вопроса и ответ на быстрой модели (оценка); фото — глубокая модель",
            unit_rub=round(nit_answer_rub_est(s, fx), 2),
            free="free — 5 живых ответов за 30 дней, basic — 60; быстрые вопросы без лимита",
            cap=f"{s.stylist_tech_per_day} живых ответов в сутки на человека",
            ceiling_rub=round(s.stylist_tech_per_day * nit_answer_rub_est(s, fx), 2),
            ceiling_kind="day",
            note="SWAP 2.0, волна 4: рубли сетки — по факту токенов журнала, не по оценке",
        ),
        FeatureCost(
            key="mood",
            title="Мудборд: коллаж",
            what="текст и проверка на быстрой модели, картинка у провайдера генерации (оценка)",
            unit_rub=round(mood_build_rub_est(s, fx), 2),
            free="free — 3 сборки за 90 дней от регистрации, basic — 5 за период, pro — 5 в неделю",
            cap=f"сервис — {mood_consts.USD_PER_DAY:g} $ в сутки на всех; демо — "
            f"{mood_consts.DEMO_PER_DAY} в сутки",
            # Весь запас окна (до 5) можно потратить за одни сутки — это и есть потолок в сутки.
            ceiling_rub=round(5 * mood_build_rub_est(s, fx), 2),
            ceiling_kind="day",
            note="SWAP 2.0, волна 5: рубли сетки — по цене каждого вызова в журнале",
        ),
        FeatureCost(
            key="login_code",
            title="Код входа",
            what="флэш-звонок или SMS",
            unit_rub=round(s.cost_sms_unit_rub, 2),
            free="каждый вход",
            cap=f"{s.sms_max_requests_per_day} в сутки на номер",
            ceiling_rub=round(s.sms_max_requests_per_day * s.cost_sms_unit_rub, 2),
            ceiling_kind="day",
        ),
    ]


def _neuro_cost(
    metas: list[tuple[dict[str, Any] | None, int]], s: Settings, fx: FxRate
) -> tuple[float, int, bool]:
    """(₽, число проходов, всё ли посчитано по факту) для вещей одного человека.

    `metas` — пары (moderation_meta, число кадров). Факт берём из `usage`, накопленного воркером;
    там, где его нет (всё до 2026-09-07), считаем по числу проходов и кадров.
    """
    in_tok = out_tok = 0
    passes = 0
    exact = True
    for meta, photos in metas:
        meta = meta or {}
        usage = meta.get("usage")
        attempts = meta.get("attempts") or []
        # Быстрый текстовый проход картинок не видит и стоит копейки — в vision-проходы не идёт.
        vision_passes = sum(
            1 for a in attempts if isinstance(a, dict) and a.get("pass") != "text_only"
        )
        passes += vision_passes
        if isinstance(usage, dict) and usage.get("calls"):
            in_tok += int(usage.get("in") or 0)
            out_tok += int(usage.get("out") or 0)
            continue
        exact = False
        if not vision_passes:
            continue
        in_tok += vision_passes * (photos * s.cost_photo_tokens_est + s.cost_prompt_tokens_est)
        out_tok += vision_passes * _OUT_TOKENS_EST
    rub = (
        (in_tok * s.cost_neuro_in_usd_mtok + out_tok * s.cost_neuro_out_usd_mtok)
        / 1_000_000
        * fx.rate
    )
    return rub, passes, exact


async def report(
    session: AsyncSession,
    s: Settings,
    fx: FxRate,
    *,
    include_seed: bool = False,
    days: int = 30,
    exclude_phones: list[str] | None = None,
    infra_monthly_rub: float | None = None,
) -> MoneyReport:
    """Полный разбор по всем пользователям. Пагинация — на уровне роутера: суммы и медиана
    считаются по ВСЕЙ базе, иначе «overall» на второй странице означал бы другое, чем на первой.

    `exclude_phones` — префиксы номеров наших собственных аккаунтов. Исключение происходит ДО
    любых сумм: смысл фильтра именно в том, чтобы итог был «без нашего учёта», а не в том, чтобы
    спрятать строки из таблицы, оставив их в общей цифре.

    Учётки CRM (`admin:{login}`) исключены ВСЕГДА, независимо от `include_seed` (D-138,
    security R-58): приглашённый админ живёт в `users` как `admin:{login}`, кода входа не
    получал и пользователем не является — а «минимум один код» подставил бы ему 1.89 ₽ расхода.
    Критерий — ПРЕФИКС телефона, не `is_moderator`: флаг стоит и на личном аккаунте владельца,
    у которого реальные коды, загрузки и примерки — их расход в отчёте обязан быть.

    `infra_monthly_rub` — Σ `fixed_costs`; `None` → фолбэк на env (см. `rates()`).
    """
    r = rates(s, fx, infra_monthly_rub=infra_monthly_rub)
    feats = features(s, fx)
    since = datetime.now(UTC) - timedelta(days=days)

    users_q = select(
        User.id,
        User.phone,
        User.name,
        User.city,
        User.created_at,
        User.is_seed,
        User.deleted_at,
        User.sms_sent,
    ).where(User.phone.not_like(f"{ADMIN_PHONE_PREFIX}%"))
    if not include_seed:
        users_q = users_q.where(User.is_seed.is_(False))
    all_rows = (await session.execute(users_q.limit(_MAX_ROWS))).all()
    prefixes = exclude_phones or []
    if prefixes:
        users = [u for u in all_rows if not any((u.phone or "").startswith(p) for p in prefixes)]
    else:
        users = list(all_rows)
    excluded_by_phone = len(all_rows) - len(users)
    known = {u.id for u in users}

    # Модерация: полные меты только тех вещей, чей владелец попал в выборку.
    metas: dict[int, list[tuple[dict[str, Any] | None, int]]] = {}
    item_rows = (
        await session.execute(
            select(Item.owner_id, Item.moderation_meta, Item.photos).limit(_MAX_ROWS)
        )
    ).all()
    items_by_user: dict[int, int] = {}
    for owner_id, meta, photos in item_rows:
        if owner_id not in known:
            continue
        metas.setdefault(owner_id, []).append((meta, len(photos or [])))
        items_by_user[owner_id] = items_by_user.get(owner_id, 0) + 1

    # Фоновая примерка вещи (волна 3) пишет и строку `TryOnResult` (признак «примеряла»), и
    # расход `tryon_look` с кредитами — она уже в шагах образа ниже, здесь её не считаем дважды
    # (гейт tester 21.10, M-10). Её кадр — тот же ключ, что у образа `kind='tryon'`.
    background = exists().where(
        Look.kind == "tryon", Look.tryon_result_key == TryOnResult.result_key
    )
    tryons: dict[int, int] = {
        int(uid): int(n)
        for uid, n in (
            await session.execute(
                select(TryOnResult.user_id, func.count())
                .where(~background)
                .group_by(TryOnResult.user_id)
            )
        ).all()
    }

    # Шаги образа — по журналу расхода (волна 0 SWAP 2.0, §2.1), а не по составу образов: прежний
    # счёт брал КАЖДУЮ вещь образа (и сумки, и аксессуары, которые в fashn не ходят) по одному
    # кредиту. Новые строки несут кредиты сами; у старых (`credits = 0`) — вызовы × кредиты режима:
    # образ дня на готовой фигуре — дешёвый режим фигуры, всё остальное — режим примерки.
    # Ручные примерки образа до журнала (D-138) здесь не видны — их единицы, лето 2026.
    legacy_per_call = case(
        (
            (FeatureUsage.feature == "daily_look") & Look.rendered_on_preset.is_(True),
            fashn_credits.credits_for(s.tryon_generation_mode_preset, s),
        ),
        else_=r.tryon_credits,
    )
    look_credit_sum = func.sum(
        case(
            (FeatureUsage.credits > 0, FeatureUsage.credits),
            else_=FeatureUsage.calls * legacy_per_call,
        )
    )
    look_calls_by_user: dict[int, int] = {}
    look_credits_by_user: dict[int, int] = {}
    for uid, n_calls, n_credits in (
        await session.execute(
            select(FeatureUsage.user_id, func.sum(FeatureUsage.calls), look_credit_sum)
            .outerjoin(Look, Look.id == FeatureUsage.ref_id)
            .where(
                FeatureUsage.feature.in_(("tryon_look", "daily_look")),
                FeatureUsage.user_id.is_not(None),
            )
            .group_by(FeatureUsage.user_id)
        )
    ).all():
        look_calls_by_user[int(uid)] = int(n_calls or 0)
        look_credits_by_user[int(uid)] = int(n_credits or 0)

    packshots: dict[int, int] = {
        int(uid): int(n)
        for uid, n in (
            await session.execute(
                select(WardrobeItem.user_id, func.count())
                .where(WardrobeItem.bg_packshot.is_(True))
                .group_by(WardrobeItem.user_id)
            )
        ).all()
    }

    # Сделки. Считаем ТОЛЬКО те, где ОБЕ стороны попали в отчёт, и вот почему.
    #
    # Первая версия засчитывала сделку, если в отчёте хоть одна сторона. Владелец сразу поймал:
    # убираешь фильтром два своих аккаунта с восемью и четырьмя передачами — а общее число падает
    # с 15 до 14. Потому что передача «наш аккаунт → живой человек» продолжала считаться по живой
    # стороне. Но фильтр называется «убрать наши номера и считать БЕЗ нашего учёта»: сделка, одной
    # стороной которой были мы сами, — это наша активность, а не рынок. То же и с посевными:
    # они исключены из отчёта, значит и передачи с ними в знаменатель себестоимости не идут.
    #
    # Одним запросом и подсчётом на месте, а не тремя агрегатами: таблица сделок маленькая, зато
    # колонка человека и общий итог считаются ОДНИМ правилом. Пока они считались разными
    # запросами, они и разъехались.
    done_at = func.coalesce(
        Deal.settled_at,
        Deal.receiver_confirmed_at,
        Deal.giver_confirmed_at,
        Deal.accepted_at,
        Deal.created_at,
    )
    deal_rows = (
        await session.execute(
            select(Deal.giver_id, Deal.receiver_id, done_at.label("done_at"))
            .where(Deal.status == DealStatus.COMPLETED)
            .limit(_MAX_ROWS)
        )
    ).all()
    deals_by_user: dict[int, int] = {}
    deals_period = 0
    deals_total = 0
    for giver_id, receiver_id, when in deal_rows:
        if giver_id not in known or receiver_id not in known:
            continue
        deals_total += 1
        if when is not None and when >= since:
            deals_period += 1
            for uid in (int(giver_id), int(receiver_id)):
                deals_by_user[uid] = deals_by_user.get(uid, 0) + 1

    # Доход. Без него отчёт врёт в одну сторону: примерки сверх бесплатной квоты человек
    # оплачивает сам (D-55), и их вызовы fashn — не наш чистый расход. Показываем обе половины,
    # а не вычитаем молча: «где минуса» видно только когда видно и то, и другое.
    # Частичный возврат оставляет платёж SUCCEEDED и копится в `refunded_kop` — вычитаем его,
    # иначе возвращённые деньги считались бы доходом.
    revenue: dict[int, float] = {
        int(uid): float(total or 0)
        for uid, total in (
            await session.execute(
                select(
                    Payment.user_id,
                    func.sum(Payment.amount_rub - Payment.refunded_kop / 100.0),
                )
                .where(Payment.status.in_((PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED)))
                .group_by(Payment.user_id)
            )
        ).all()
    }

    rows: list[UserSpend] = []
    exact_rub = 0.0
    for u in users:
        neuro_rub, passes, exact = _neuro_cost(metas.get(u.id, []), s, fx)
        # Всё в кредитах (волна 0): примерка из ленты — по режиму примерки, шаги образов — по
        # журналу, пэкшот — по своему режиму. Раньше вызов считался за кредит, и на balanced
        # отчёт занижал fashn вдвое.
        fashn_rub = (
            int(tryons.get(u.id, 0)) * r.tryon_call_rub
            + look_credits_by_user.get(u.id, 0) * r.fashn_call_rub
            + int(packshots.get(u.id, 0)) * r.packshot_rub
        )
        # Кодов не может быть ноль: аккаунт существует, потому что человек ввёл код. Счётчик
        # заведён 2026-09-07, у всех, кто зарегистрировался раньше, он нулевой — берём минимум.
        sms_count = max(int(u.sms_sent or 0), 1)
        mandatory = sms_count * r.sms_rub
        total = mandatory + neuro_rub + fashn_rub
        earned = revenue.get(u.id, 0.0)
        if exact:
            exact_rub += neuro_rub
        rows.append(
            UserSpend(
                user_id=u.id,
                name=u.name,
                city=u.city,
                created_at=u.created_at,
                is_seed=bool(u.is_seed),
                deleted=u.deleted_at is not None,
                sms_count=sms_count,
                items=items_by_user.get(u.id, 0),
                neuro_passes=passes,
                tryons=int(tryons.get(u.id, 0)),
                look_calls=look_calls_by_user.get(u.id, 0),
                packshots=int(packshots.get(u.id, 0)),
                deals_period=deals_by_user.get(u.id, 0),
                mandatory_rub=round(mandatory, 2),
                neuro_rub=round(neuro_rub, 2),
                fashn_rub=round(fashn_rub, 2),
                total_rub=round(total, 2),
                revenue_rub=round(earned, 2),
                net_rub=round(total - earned, 2),
                neuro_exact=exact,
            )
        )

    # Сортируем по ЧИСТОМУ расходу: вопрос владельца — «где минуса», а не «кто много потребил».
    # Человек, оплативший свои примерки, стоит нас меньше того, кто съел столько же бесплатно.
    rows.sort(key=lambda x: (-x.net_rub, x.user_id))
    neuro_total = sum(x.neuro_rub for x in rows)
    fashn_total = sum(x.fashn_rub for x in rows)
    mandatory_total = sum(x.mandatory_rub for x in rows)
    revenue_total = sum(x.revenue_rub for x in rows)
    spend_total = mandatory_total + neuro_total + fashn_total

    # «Доля постоянных расходов на активного» — делить постоянные на всех когда-либо
    # зарегистрированных бессмысленно. D-183, шаг 3а: активные — по общему правилу
    # (`services/activity.py`, 30 скользящих московских дней). Прежний свой счёт (`_active_30d`:
    # без Shop, с автоподбором образов дня, 30×24 часа, с командой) удалён без пересчёта старым
    # способом: две формулы рядом снова разъехались бы.
    active = await activity.active_users(session, days=activity.MAU_DAYS, with_seed=include_seed)
    totals = sorted(x.net_rub for x in rows)
    median = totals[len(totals) // 2] if totals else 0.0

    return MoneyReport(
        rates=r,
        users_total=len(rows),
        users_counted=len(rows),
        spend_total_rub=round(spend_total, 2),
        mandatory_total_rub=round(mandatory_total, 2),
        neuro_total_rub=round(neuro_total, 2),
        fashn_total_rub=round(fashn_total, 2),
        revenue_total_rub=round(revenue_total, 2),
        net_total_rub=round(spend_total - revenue_total, 2),
        neuro_exact_share=round(exact_rub / neuro_total, 3) if neuro_total > 0 else 1.0,
        deals_period=deals_period,
        deals_total=deals_total,
        days=days,
        cost_per_deal_rub=round((spend_total - revenue_total) / deals_total, 2)
        if deals_total
        else 0.0,
        excluded_by_phone=excluded_by_phone,
        features=feats,
        max_per_user_lifetime_rub=round(
            sum(f.ceiling_rub for f in feats if f.ceiling_kind == "lifetime"), 2
        ),
        max_per_user_daily_rub=round(
            sum(f.ceiling_rub for f in feats if f.ceiling_kind == "day"), 2
        ),
        infra_monthly_rub=r.infra_monthly_rub,
        infra_per_active_user_rub=round(r.infra_monthly_rub / active, 2) if active else 0.0,
        active_users_30d=active,
        avg_per_user_rub=round((spend_total - revenue_total) / len(rows), 2) if rows else 0.0,
        median_per_user_rub=round(median, 2),
        rows=rows,
    )
