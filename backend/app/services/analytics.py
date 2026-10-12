"""Liquidity-funnel analytics (D-34). ANONYMIZED first-party events: no raw user_id, no PD
in props (enforced here, fail-loud). City-level geo is allowed. The 72h-liquidity cohort is
computed by SQL over the production tables (see `liquidity_cohort_sql`), not from this stream.

`emit()` inserts one row into the CALLER's transaction — the event is committed iff the
business action commits (no phantom events from a rolled-back swipe/deal).
"""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics_event import AnalyticsEvent

# Keys that would make an event ПД — forbidden in props (152-ФЗ «обезличенном виде», Цель-6).
_FORBIDDEN_PROP_KEYS = frozenset(
    {"phone", "name", "lat", "lon", "avatar_url", "text", "email", "district", "user_id"}
)
# D-60 (legal-gate): exact blocklist хрупок к новым именам полей — второй эшелон по подстроке.
# Особенно страхует tryon_*-события от случайной ссылки на приватное фото (photo/image/url).
# «ip» сознательно НЕ в списке (ложится на swipes_skip); IP и так никогда не кладём в props.
_FORBIDDEN_PROP_SUBSTRINGS = (
    "phone",
    "email",
    "lat",
    "lon",
    "geo",
    "district",
    "url",
    "photo",
    "image",
    "avatar",
    "token",
    "device",
    "address",
    "name",
)
# Легитимные ключи, случайно попадающие под подстроки: geo_pd — булев флаг согласия (не гео),
# platform — android/ios (ловится подстрокой «lat»: p-lat-form).
_PROP_KEY_EXCEPTIONS = frozenset({"geo_pd", "platform"})


def _prop_key_forbidden(key: str) -> bool:
    k = key.lower()
    if k in _PROP_KEY_EXCEPTIONS:
        return False
    return k in _FORBIDDEN_PROP_KEYS or any(s in k for s in _FORBIDDEN_PROP_SUBSTRINGS)


def session_hash(token: str | None) -> str | None:
    """Pseudonymous session id from a bearer token (sha256 prefix) — never the token itself,
    never user_id. ~30-min granularity (rotates with the access token) — NOT a stable device id,
    и это осознанно (D-60/legal): псевдоним короткоживущий."""
    return hashlib.sha256(token.encode()).hexdigest()[:16] if token else None


def launch_hash(launch_id: str) -> str:
    """P3: session_id для pre-auth-строк - sha256(launch_id)[:16].

    Не NULL и не сам launch_id: строки с `session_id` чистятся 365-дневной политикой, а
    агрегатные без него живут вечно - вечный анонимный поток был бы лишним вопросом к legal.
    Соль не нужна и была бы вредна: `launch_id` - uuid одного холодного старта, не идентификатор
    устройства, а склейка событий одного запуска между собой обязана работать без ключа.
    """
    return hashlib.sha256(launch_id.encode()).hexdigest()[:16]


def emit(
    session: AsyncSession,
    event_type: str,
    *,
    session_id: str | None = None,
    item_id: int | None = None,
    deal_id: int | None = None,
    props: dict[str, Any] | None = None,
) -> None:
    """Stage one analytics row in the caller's transaction. Raises if props carries a PD key."""
    if props:
        leaked = sorted(k for k in props if _prop_key_forbidden(k))
        if leaked:
            raise ValueError(f"analytics props must not contain PD keys: {leaked}")
    session.add(
        AnalyticsEvent(
            event_type=event_type,
            session_id=session_id,
            item_id=item_id,
            deal_id=deal_id,
            props=props,
        )
    )


# ── D-60: клиентский канал (POST /analytics/batch) ───────────────────────────────────────────
# Сервер-валидируемые allowlist'ы (BA/legal-gate): event_type только из этого набора, screen и
# tap.target — только из enum'ов ниже. Неизвестное значение = тихий дроп события (не 422 на
# батч): мобилка живёт отдельным релизным циклом, старый APK не должен ронять весь батч.
CLIENT_EVENT_ALLOWLIST = frozenset(
    {
        "client:session_end",
        "client:screen_view",
        "client:feed_opened",
        "client:deck_exhausted",
        "client:kids_mode_toggled",
        "client:tap",
        "client:tryon_viewed",
        "client:undo",
        # §3.3: показ ленты «Сегодня» с её СОСТОЯНИЕМ (`props.state`, плюс `props.count` для
        # ready). Без него не узнать даже базового распределения состояний — а не зная его, нельзя
        # судить ни о текстах, ни о пороге отсева. Отдельное событие, а не `screen_view`: экран
        # открывается и без ленты. Запрошено UX-гейтом 2026-08-25; ПД не несёт (состояние + число).
        #
        # Набор `state` на 2026-08-26: ready | deficit | variety | rotation_exhausted | hidden |
        # weather_exhausted | no_weather | unavailable.
        #
        # Старых рядов здесь три, и они означают ровно то, что означали: `ready`, `deficit` и
        # `no_weather` («флагов нет и погоды нет»). Новые с этой даты — `variety` (шкаф не даёт и
        # двух разных образов), `rotation_exhausted` (свежие составы кончились), `hidden` (человек
        # убрал карточку сам) и `unavailable` — последний вообще не состояние ленты, а состояние
        # связи: запрос слейта упал, и клиент честно говорит об этом вместо вечного скелетона.
        #
        # А вот `weather_exhausted` СМЫСЛ СМЕНИЛ, не сменив имени, и по нему ряд разрывается
        # 2026-08-26: до этой даты под ним лежали вперемешку четыре случая (человек убрал карточку
        # сам, кончились свежие составы, шкаф не добирает разнообразия, погода действительно всё
        # срезала), после — только последний. Числа до и после несравнимы, и склеивать их в один
        # график нельзя: падение `weather_exhausted` в этот день означает не улучшение подбора, а
        # то, что чужие случаи разъехались по своим рядам.
        "client:daily_seen",
        # ── Пуши, релиз 1 (D-129) ────────────────────────────────────────────────────────────
        # Вписаны ПЕРВЫМ коммитом, ДО того как мобилка начнёт их слать: незнакомое значение
        # дропается молча и без ошибки (`api/analytics.py`), и именно так уже потерялись
        # `wardrobe_add_open`, `daily_own_open` и вся ветка D-66.
        #
        # `client:push_primer_shown` — ЗНАМЕНАТЕЛЬ. Без него grant-rate не с чем сравнивать;
        # ровно эту ошибку допустил действующий праймер, ставящий флаг ДО показа.
        # `trigger` ∈ {"first_item", "first_request", "second_chance"} — свободная строка,
        # серверного enum'а под неё нет (валидируются только `screen` и `tap.target`).
        "client:push_primer_shown",  # props: {trigger}
        "client:push_permission",  # props: {granted: bool, trigger}
        # Карточка-просьба в колоде Shop (05.10, `mobile/src/lib/shopPushAsk.ts`). Показ и согласие
        # идут теми же двумя событиями выше с `trigger = shop_heart` (+ `kind`, `step`, `cycle`,
        # `via`); своих типов нет только у двух исходов, которых у праймера не было: «не сейчас»
        # на карточке и переход в системные настройки с карточки «уже отказано». ПД не несут.
        "client:push_ask_decline",  # props: {step, cycle, via}
        "client:push_settings_open",  # props: {trigger, step, cycle, via}
        # props.event_type — единственный способ увидеть, какие категории реально открывают, и
        # окупается ли категория до того, как её начнут глушить.
        "client:push_opened",  # props: {event_type}
        "client:push_registered",  # props: {platform}
        # ── «Корешок» — заявка «Хочу забрать» прямо из ленты после свайпа вправо (2026-09-03) ──
        # Одно событие с `props.event` вместо десятка типов: воронка корешка читается одним
        # GROUP BY. `event` ∈ shown | claimed | dismissed | replaced | taken | already_sent |
        # insufficient | name_required | error | cancelled; `first` (bool) — показ с развёрнутой
        # подсказкой первого раза (`request_hint_seen` был false); `shown_ms` (int) — сколько
        # корешок провисел; `reason` ∈ timeout | keep | swipe | close | nav | reset — ТОЛЬКО у
        # dismissed. Значения — свободные строки, серверного enum'а нет (как у push_primer).
        # ПД не несёт: ни id вещи, ни текста, ни чисел баланса.
        "client:claim_stub",  # props: {event, first, shown_ms, reason?}
        # D-172: плашка над лентой въехала (после ~10 с листания, owner 2026-10-01). ЗНАМЕНАТЕЛЬ
        # к тапам `push_banner` / `update_banner`: без него доля тапов не считается. `banner` ∈
        # push | update, `action` ∈ primer | settings (только у push). ПД не несёт.
        "client:banner_shown",  # props: {banner, action?}
        # ⚠️ Сверка 2026-09-07 (P6, code-fixes.md §6.2) - ШЕСТОЙ зафиксированный разъезд после
        # пяти прежних. `client:ota_reload_failed` мобилка шлёт из
        # `components/update/OtaReloadHost.tsx`, а список о нём не знал, то есть сервер молча
        # дропал его в warn. Ценность события для рекламы нулевая, но пока оно дропается, любой
        # отчёт «сколько событий доехало» врёт, и релизный рассинхрон неотличим от провала
        # кампании (разрыв №10).
        "client:ota_reload_failed",
        # Жёсткое OTA-обновление (владелец 12.10, docs/research/analytics-v2-2026-10-12 §8):
        # стадии экрана «Обновляем приложение…». `stage` ∈ shown | applied | timeout | failed |
        # cancelled, `cold` — холодный старт или возврат из фона, `ms` — сколько человек ждал.
        # Перечисления и число, текста ошибки нет (он уходит в лог клиента). ПД не несёт.
        "client:ota_update",  # props: {stage, cold, ms}
        # Первый экран запуска, ДО логина: единственное событие, по которому виден отвал между
        # «поставила» и «ввела номер». Приходит по публичному каналу
        # (`/analytics/public-batch`, P3), поэтому стоит и здесь, и в
        # CLIENT_PREAUTH_EVENT_ALLOWLIST ниже: авторизованный батч имеет право прислать его же.
        "client:app_open",
        # ── D-137: главный экран гардероба («Витрина», wardrobe-home-variants.md §7 FR-6) ──────
        # Показ экрана с его СОСТОЯНИЕМ и наполненностью шкафа. Без него нельзя ответить на
        # единственный доказанный вопрос ветки — доводит ли экран шкаф до рабочего размера:
        # `screen_view` знает только «зашли», а вся продуктовая рамка (D-108: медиана 2 вещи,
        # 39% шкафа — чужое) стоит на РАЗЛИЧИИ своих и всех.
        #
        # `state` ∈ empty | seed | filled. `items_bucket` и `own_bucket` ∈ "0" | "1-2" | "3-5" |
        # "6-11" | "12+" — БАКЕТЫ, а не числа: точное «сколько вещей у этого человека» вместе с
        # псевдонимом сессии сужает круг до одного аккаунта, а бакет отвечает на вопрос («растёт
        # ли наполненность») и не идентифицирует.
        #
        # `variant` ∈ a | b — какая раскладка главного экрана. A/B-инфраструктуры нет, окна
        # сравниваются последовательно, поэтому метка обязана приехать ВМЕСТЕ с механикой: без неё
        # два окна нечем развести задним числом.
        #
        # Все четыре ключа проходят денилист (проверено тестом, а не глазами; ловушка — подстрока
        # `name`, которая уронила бы `group_name` / `item_name`).
        # props: state, items_bucket, own_bucket, shop_bucket, variant;
        # с D-170 (variant `b`) ещё segment и looks_bucket.
        "client:wardrobe_home",
        # D-142: воронка разбора одним типом события — образец `client:claim_stub`, вся воронка
        # читается одним GROUP BY по `props.event`. Серверного enum'а под props нет (валидируются
        # только `screen` и `tap.target`), поэтому словарь значений фиксируется здесь, иначе
        # опечатка клиента будет невидима и потеряется молча.
        #
        #   event = opened  — вход на экран; props: {deck_size, own_total}
        #   event = give    — решение «отдаю даром»; props: {position} (номер карточки в сессии)
        #   event = ended   — итог; props: {seen, kept, given, undos, exhausted, reason, pile,
        #                     duration_sec}, reason ∈ finished | closed | filled
        #
        # Три вещи знает ТОЛЬКО клиент, и на сервере их нет физически: сколько карточек показали,
        # что человек решил «отдаю» (стопка локальная и до публикации на сервер не уходит) и чем
        # сессия кончилась. Остальное сервер добирает сам — см. `wardrobe_reviewed` ниже.
        "client:wardrobe_sort",
        # D-130: исход СЪЁМКИ при заведении вещи в шкаф (`AddWardrobeSheet.tsx`). Мобилка шлёт с
        # 11.09, а список не знал — три дропа `unknown_event_type` в логах 03–17.09 (разбор
        # 2026-09-17), то есть метрика «камера не открывается» не писалась вовсе.
        #   props: {own: bool — своя камера (expo-camera) или системная;
        #           outcome ∈ shot | failed | denied_<что> | to_gallery | canceled | too_big |
        #                     unreadable}
        # ПД не несёт; ключи проходят денилист (`own`, `outcome`).
        "client:wardrobe_add_camera",
        # ── D-0.36: SWAP Shop (08-ui-final §1.5) ─────────────────────────────────────────────
        # Вписаны ПЕРВЫМ коммитом, до того как мобилка начнёт их слать (тот же урок, что у
        # `wardrobe_add_open` и `push_banner`). Серверная половина воронки — `shop_feed_loaded`,
        # `shop_favorite_add/remove`, `shop_out` (см. SERVER_SHOP_EVENTS ниже).
        #   client:shop_card_tap       — открытие карточки товара из колоды/сетки; props: {source}
        #   client:shop_swipe_left     — скрытие товара; props: {} (гейт 25.09: `dwell_ms`
        #                                ingest вырезает — точное значение лежит и в
        #                                `shop_interactions` с `user_id`, совпадение связало бы
        #                                `session_id` с человеком, D-60)
        #   client:shop_filter_applied — применение шторки фильтров; props: {categories, sizes,
        #                                price_max, stores} — ЧИСЛА/булевы, не тексты (фильтр
        #                                «со скидкой» убран владельцем 25.09)
        #   client:shop_view           — показ ленты Shop/Kids; props: {position, source}
        # ПД не несут; ключи проходят денилист (`position`, `source`, `dwell_ms`).
        "client:shop_card_tap",
        "client:shop_swipe_left",
        "client:shop_filter_applied",
        "client:shop_view",
        # Карточка-дуэль в колоде Shop (05.10, холст «Shop: дуэль»). Без id товаров (D-60):
        #   client:shop_duel_shown — показ; props: {slot: 1|2}
        #   client:shop_duel_pick  — выбор; props: {side: left|right, cheaper: bool,
        #                            via: photo|label}
        #   client:shop_duel_both  — «Обе нравятся»
        #   client:shop_duel_skip  — свайп пары; props: {dir: left|right}
        #   client:shop_duel_next  — свайп с карточки итога; props: {dir}. Тут же проигравшая
        #                            уходит из сохранённых (обычный DELETE favorite).
        #   client:shop_duel_undo  — «Передумала» на итоге: назад к паре
        # Уход в магазин с итога — обычный `shop_out` с `entry = duel`.
        "client:shop_duel_shown",
        "client:shop_duel_pick",
        "client:shop_duel_both",
        "client:shop_duel_skip",
        "client:shop_duel_next",
        "client:shop_duel_undo",
        # Карточка образа в колоде Shop (05.10, холст кадры 12–13). Числа, без id (D-60):
        #   client:shop_look_card_shown — показ; props: {own_items, saved_items, shop_items}
        #   client:shop_look_card_tryon — «Примерить в гардеробе»; props: {saved_items_added}
        #   client:shop_look_card_skip  — свайп карточки
        "client:shop_look_card_shown",
        "client:shop_look_card_tryon",
        "client:shop_look_card_skip",
        # D-175: образ из Telegram-канала (экран `ShopLook` по `publicId`). Без id образа и
        # товаров (D-60):
        #   client:post_look_open  — открытие; props: {source: link | deferred | latest}
        #                            (диплинк / отложенный диплинк AppMetrica / запасной показ)
        #   client:post_look_tryon — «Примерить в гардеробе»; props: {}
        "client:post_look_open",
        "client:post_look_tryon",
        # ── D-160: касса глазами приложения (owner 2026-09-26, амендмент D-60) ───────────────
        # D-60 исключил платёжные CTA из `client:tap` («trust-рамка», решение до кассы D-55).
        # Владелец снял это исключение для кассы: без него раздел «Платные функции» не видит
        # ничего, что знает только клиент. Отдельный тип, а не таргеты `client:tap`: список
        # нажатий остаётся как был (жалобы, блокировки, чужие профили по-прежнему не шлются).
        #   event = shown          — показан экран «примерки закончились»; props: {wallet,
        #                            trigger}; на Android это касса с пакетами, на iOS — экран
        #                            без кассы (платформа приезжает в props из батча)
        #   event = pack_selected  — выбран пакет в кассе; props: {wallet, pack}
        #   event = closed         — шторку закрыли, не оплатив; props: {wallet}
        # `wallet` ∈ tryon | look; `trigger` ∈ open_zero (открыла, а баланс ноль) | after_last
        # (потратила последнюю) | api_402 (сервер сказал «нет»); `pack` — ключ пакета (tryon_10).
        # Нажатие «Оплатить» здесь не дублируется: его пишет сервер (`tryon_purchase_initiated`).
        # ПД не несёт: ни суммы баланса, ни id вещи; ключи проходят денилист (тест).
        "client:paywall",
    }
)
# ── D-0.36: серверные события Shop — справочник для отчётов (`admin_analytics`) и мобилки ─────
# Серверного allowlist'а как гейта нет (сервер эмитит только то, что сам написал); список — чтобы
# имена были в одном месте и не разъезжались между сервисом и отчётами.
#   shop_feed_loaded     — первая страница колоды; props {position, filtered, count}, session_id
#   shop_favorite_add    — реальная вставка в `shop_favorites`; props {product_id, store_id}
#   shop_favorite_remove — реальное удаление; props {product_id}
#   shop_out             — уход к магазину; props {product_id, store_id, sku}, session_id = subid.
#                          До 05.10 тут же жил `in_wardrobe` (без товара); с 05.10 признаки про
#                          человека переехали в `shop_out_context` (security 05.10, M-1).
#   shop_out_context     — ЧАСОВОЙ АГРЕГАТ контекста уходов, не строка на уход: props {hour,
#                          entry, in_wardrobe, after_tryon, count}, без сессии, товара и магазина.
#                          `entry`: откуда нажата кнопка (feed/favorites/store/wardrobe — экран
#                          товара, tryon — шторка примерки, "" — сборка без поля). Копится в
#                          Valkey (`shop_signal_service.bump_out_context`), пишет крон
#                          `flush_shop_out_context` раз в час (security 05.10, M-1: строка на
#                          уход склеивалась с кликом по соседнему id).
#   onboarding_completed — первый проход онбординга v2; props {version, existing}
#   shop_search          — первая страница с поисковым скоупом (02.10); props {position, categories,
#                          colors, print, fit, silhouette, length, sizes (числа), price_max,
#                          q_terms (число слов остатка), result_count}, session_id. Сами слова
#                          остатка в событие НЕ идут (legal 02.10): они копятся суточным HLL по
#                          сессиям в Valkey (`demand:{день}:{слово}`, 90 дней,
#                          `shop_signal_service.bump_demand_words`), и витрина спроса для
#                          магазинов (роадмап п. 18) читает их только от 10 разных сессий.
SERVER_SHOP_EVENTS = frozenset(
    {
        "shop_search",
        "shop_feed_loaded",
        "shop_favorite_add",
        "shop_favorite_remove",
        "shop_out",
        "shop_out_context",
        "onboarding_completed",
    }
)
# ── P3 (code-fixes.md §3.2): что принимает ПУБЛИЧНЫЙ канал ───────────────────────────────────
# Отдельный, заведомо более узкий набор, а не флаг поверх основного: ручка открыта без JWT,
# поэтому каждый лишний тип здесь - это тип, который может залить кто угодно.
#
# `client:session_end` тут нет и не будет НИКОГДА: это единственное событие, кормящее KPI
# (мобильный telemetry.ts), и открытая ручка для его записи означала бы открытую ручку для
# подделки KPI (BA-гейт A3-FR-04).
CLIENT_PREAUTH_EVENT_ALLOWLIST = frozenset({"client:app_open", "client:screen_view"})
# Подмножество CLIENT_SCREENS, доступное публичному каналу: ровно три экрана пути до логина.
# Всё остальное (Feed, Wardrobe, …) человек физически не видит без токена, значит присланное
# оттуда - либо старый клиент, либо заливка мусора.
CLIENT_PREAUTH_SCREENS = frozenset({"Splash", "Phone", "Code"})
# props публичного события - фиксированный словарь, а не «всё, кроме ПД». Любой лишний ключ
# роняет СОБЫТИЕ целиком (не вычищается): вычистка ключа означала бы, что мы приняли строку от
# клиента, которого не понимаем.
CLIENT_PREAUTH_PROP_KEYS = frozenset({"screen", "platform"})
# Реальные route-имена из mobile RootNavigator/TabNavigator (не свободный текст).
#
# ⚠️ Список ОБЯЗАН совпадать с mobile/src/navigation/types.ts: App.tsx шлёт `route.name` как есть,
# и всё, чего тут нет, молча выбрасывается. Сверен 2026-08-01 — до сверки список был устаревшим
# в обе стороны: экраны гардероба (D-66) не принимались вообще, а «MyInterests» и «Settings» в
# приложении не существуют и не могли прийти ни разу. То есть по самой развиваемой части продукта
# экранной аналитики не было.
# Сверка 09.08 по логам прода: за неделю дропнулось `unknown_screen (ConsentGate)`. Экран
# согласий стоит в самом начале воронки, и без него не видно, сколько людей отваливается ДО
# согласия — то есть ровно тот шаг, который дороже всего.
CLIENT_SCREENS = frozenset(
    {
        "Feed",
        "Give",
        "Favorites",
        # D-147: экран «Свопы» (сделки, вынесенные из «Избранного» в лоток). Заведён 16.09,
        # дропался как unknown_screen четыре раза за первые сутки (разбор логов 2026-09-17), и
        # тест `test_screen_allowlist_covers_the_whole_navigation` это поймал — ровно для этого
        # он и читает навигатор, а не копию списка.
        "Swaps",
        "Profile",
        "MyItems",
        "EditItem",  # D-114: правка вещи — отдельный роут поверх «Моих вещей»
        "PublicProfile",
        "DealChat",
        "EventDetail",
        "Onboarding",
        # D-66: гардероб, образы и композер.
        "Wardrobe",
        "Looks",
        "LookComposer",
        # D-137 «Витрина»: черновик публикации из шкафа и полноэкранная сессия разбора. Оба —
        # ОТДЕЛЬНЫЕ роуты поверх таба (по образцу `EditItem`), а не параметры таба `Give`: иначе
        # открытый черновик затирал бы недописанную вещь (капкан описан в шапке UploadItemScreen).
        # Отсюда и строки здесь: без них экраны моста молча дропались бы как `unknown_screen` — то
        # есть ровно у той поверхности, ради которой всё и делалось.
        "WardrobeGive",
        "WardrobeSort",
        "ConsentGate",
        # Сверка 18.08 по логам прода: дропались `BlockedUsers` и `Feedback`. Но чинить по одному
        # найденному имени бессмысленно — экран приходит АВТОМАТИЧЕСКИ из имени роута
        # (`App.tsx`, onStateChange), значит список обязан покрывать ВСЮ навигацию, а не то, что
        # успели посетить за сутки. Поэтому добрано сразу по `RootNavigator`.
        "BlockedUsers",
        "Feedback",
        # D-128: форма нового обращения — отдельный маршрут, и без строки здесь воронка
        # «написать ещё» молча дропалась бы как unknown_screen (тот же промах, что уже ловили
        # на D-66, ConsentGate и BlockedUsers — этот тест ради них и существует).
        "FeedbackCompose",
        "LegalDoc",
        # Экраны входа. Самая дорогая пропажа из всех: без них не видно, где сыплется воронка
        # регистрации — на вводе номера или на вводе кода. А за сутки 18.08 семь человек ввели
        # неверный код, один из них четыре раза подряд.
        "Splash",
        "Phone",
        "Code",
        # D-0.36: экраны SWAP Shop (08-ui-final §2.3: товар 12, магазин 14, фильтры 15). Заведены
        # до мобилки — иначе первые сутки после релиза дропались бы как `unknown_screen`, как уже
        # было со «Swaps» (D-147).
        "ShopProduct",
        "ShopStore",
        "ShopFilters",
        # Экран образа из пуша «Новый образ» (07.10).
        "ShopLook",
    }
)
# CTA-таргеты, утверждённые PM-гейтом (нейтральные функциональные; никаких report/block,
# payment-CTA и чужих профилей — trust-рамка).
CLIENT_TAP_TARGETS = frozenset(
    {
        "upload_start",
        "filter_open",
        # Поиск в ленте магазинов (02.10): лупа в шапке, чип полосы уточнений, разделитель стадии.
        "search_open",
        "refine_open",
        "search_divider_more",
        "search_divider_stay",
        "event_banner",
        "chat_open",
        "tryon_open",
        "look_tryon_open",  # §4.1: пилюля «Примерить» в композере образа (та же trust-рамка)
        "profile_open",
        # Переключатель слоя SWAP Kids. Мобилка шлёт его с релиза слоя (FeedScreen), а список
        # не обновили — за неделю 02–09.08 шесть открытий слоя выброшено. Нейтральный
        # функциональный CTA, в trust-рамку укладывается.
        "kids_layer_open",
        # §3.7 (D-107): «Собрать образ с этой вещью» в шторке вещи — вторая точка входа в
        # конструктор. Без неё шаг «замер» не отличит людей, пришедших этим путём, от тех, кто
        # дошёл до образов сам, то есть не сможет сказать, окупилась ли правка. Нейтральный
        # функциональный CTA — в trust-рамку D-60 укладывается (не платёжный, не чужой профиль).
        "look_build_from_item",
        # D-115: добавление вещи в гардероб. До него на этот путь не было НИ ОДНОГО события —
        # нечем отличить «сняла камерой» от «выбрала из галереи» от «импортировала из ленты», то
        # есть нечем проверить, сработала ли работа над наполнением шкафа (§3.1 wardrobe-core —
        # единственное узкое место ветки). `props.source`: camera | gallery_single | batch.
        "wardrobe_add_photo",
        # ⚠️ Сверка 2026-08-25 (по наводке UX-гейта): эти ДВА мобилка шлёт с релиза D-115, а
        # список их не знал — то есть они дропались молча всё это время. Особенно дорого первое:
        # `wardrobe_add_open` — ЗНАМЕНАТЕЛЬ воронки заведения, без него «сняли камерой N раз» не
        # с чем сравнить, а наполнение шкафа — единственное узкое место всей ветки гардероба.
        # Проверять расхождение надо не по логам («что дропнулось за сутки»), а сверкой списков -
        # команда в конце набора (переписана в P6: прежняя не видела JSX-пропов).
        "wardrobe_add_open",
        "wardrobe_drawer_open",
        # §3.3 «Сегодня». Три точки ленты: открыть предложенный образ, уйти собирать самой,
        # добавить недостающую вещь из приглашения. Соотношение первых двух — это agency ratio:
        # если «собрать самой» устойчиво побеждает, автоподбор не резонирует, и чинить надо
        # генератор, а не вёрстку.
        "daily_look_open",
        "daily_compose",
        "daily_add",
        # ⚠️ Сверка 2026-08-26 (тем же грепом, что заказан выше): эти ДВА мобилка шлёт с релиза
        # ленты, а список их не знал — то есть они дропались молча всё это время.
        #
        # `daily_own_open` — тап по СВОЕМУ образу в ленте. Без него у agency ratio нет второго
        # слагаемого: «собрала сама» меряется не только уходом в конструктор, но и возвратами к
        # уже собранному, а это как раз оно.
        #
        # `daily_pick_model` — переход в выбор фигуры из приглашения под лентой. Приглашение и
        # заведено ради того, чтобы человек дошёл до своей фигуры вместо средней; без события
        # проверить, доходит ли, нечем.
        "daily_own_open",
        "daily_pick_model",
        # Кнопка «Собрать» из строки «почему сегодняшнего образа нет» (`dailyEmpty.ts`). Отдельный
        # таргет от `daily_compose`, и это не дубль: `daily_compose` — обычная строка «Собрать
        # образ самой» под лентой с карточками, а этот приходит только из пустого состояния, то
        # есть меряет «ушла собирать сама, потому что нам нечего было предложить». Слить их значит
        # потерять ровно тот числитель, ради которого замер и заказан.
        #
        # Мобилка шлёт его с этой правки; не дописать сюда — значит молча выбрасывать (см. сверку
        # 2026-08-25 выше: так же тихо дропались `wardrobe_add_open` и `wardrobe_drawer_open`).
        "daily_empty_compose",
        # «Повторить» в строке «не получилось загрузить образы на сегодня». Отказ слейта раньше
        # выглядел как вечная загрузка и не оставлял следа нигде: ни в этом ряду, ни в
        # `client:daily_seen`. Теперь у него есть и состояние (`state: unavailable`), и тап —
        # то есть видно, как часто главная поверхность гардероба не открывается и помогает ли
        # повтор.
        "daily_retry",
        # D-125: «Добавить вещь» на полноэкранном анонсе образа дня. Отдельный таргет, а не
        # `wardrobe_add_open`, и это ровно та правка, ради которой замер вообще чинили: шторка
        # добавления шлёт `wardrobe_add_open` с ЛЮБОГО входа (таб гардероба, «Избранное», шторка
        # вещи), поэтому нажатие кнопки анонса в ней растворялось без следа. Числитель к
        # серверному `daily_look_promo_shown` — здесь.
        "daily_look_promo_add",
        # ⚠️ Сверка 2026-09-03 (прод-логи 31.08–03.09: пять `drop client:tap: unknown_tap_target
        # (push_banner)`). Тот же разъезд, что у `kids_layer_open` и `wardrobe_add_open`: мобилка
        # шлёт таргет с релиза плашки (`components/push/PushBanner.tsx`), а список о нём не знал.
        #
        # Плашка — единственный оставшийся вход в разрешение на уведомления после того, как
        # системный диалог отработан (iOS показывает его один раз за установку, Android 13
        # замолкает после двух отказов), поэтому без этого события у неё нет НИКАКОГО замера: ни
        # сколько раз по ней нажали, ни помогает ли увод в настройки. Нейтральный функциональный
        # CTA — в trust-рамку D-60 укладывается.
        #
        # Сверять расхождение по-прежнему грепом, а не логами. Но команда выше была
        # ЛОЖНО-ЗЕЛЁНОЙ и её пришлось переписать (P6, code-fixes.md §6.3): она ловила только
        # одинарные кавычки и пропускала JSX-пропы вида `target="daily_pick_model"`
        # (`components/wardrobe/TodayStrip.tsx`). Второй строки не было вовсе - именно поэтому
        # разъезд по ТИПАМ событий (`client:ota_reload_failed`) жил незамеченным:
        #
        #   grep -rhoE "target[:=] ?[\"'][a-z_]+[\"']" mobile/src \
        #     | grep -oE "[a-z_]+[\"']$" | tr -d "\"'" | sort -u
        #   grep -rho "'client:[a-z_]*'" mobile/src | sort -u
        #
        # Первую сверять с этим набором, вторую - с CLIENT_EVENT_ALLOWLIST.
        "push_banner",
        # D-172: тап «Обновить» на плашке новой версии. До 01.10 плашка тапов не слала вовсе, и
        # проверить гипотезу владельца («висит всегда — не тыкают») было не на чем.
        "update_banner",
        # ── D-137: «Витрина» + сессия разбора (§7 FR-6) ────────────────────────────────────────
        # Вписаны ПЕРВЫМ коммитом, до того как мобилка начнёт их слать: незнакомый таргет
        # дропается молча (`api/analytics.py`), и именно так уже терялись `wardrobe_add_open`,
        # `daily_empty_compose` и `push_banner`.
        #
        # `wardrobe_item_open` — тап по вещи в сетке/полосе/колоде (`props.source`:
        # grid | strip | deck). Один таргет с полем источника, а не три: воронка «увидела вещь →
        # что-то с ней сделала» читается одним GROUP BY, как у `client:claim_stub`.
        "wardrobe_item_open",
        # Вход в сессию разбора («Разобрать») — ЗНАМЕНАТЕЛЬ всей ветки: без него «отдала N вещей»
        # не с чем сравнить, а разбор и заведён ради моста в ленту.
        "wardrobe_sort_open",
        # Решение «Отдаю даром» внутри разбора. Числитель к нему — но считать конверсию моста надо
        # по ФАКТУ созданного Item (`item_uploaded` с `from_wardrobe`), а не по этому тапу: между
        # решением и публикацией стоит целая форма черновика, и разница между двумя числами и есть
        # то, сколько людей на ней отваливается.
        "wardrobe_sort_give",
        # ── D-170: гардероб «Образы · Вещи» ────────────────────────────────────────────────────
        # Переключение сегмента (`props`: from, to, looks — число своих образов). Главный замер
        # решения: как часто человек уходит с сегмента, открытого по умолчанию. Остальные входы
        # нового экрана шлют уже известные таргеты с полем `source` (`daily_compose` / header,
        # `daily_own_open` / looks_grid, `look_build_from_item` / looks_empty).
        "wardrobe_segment",
    }
)
# Известные версии схемы props per event (BA-gate schema_v): незнакомая версия → дроп события.
CLIENT_SCHEMA_V_SUPPORTED = frozenset({1})


# 72h-liquidity cohort by city + activation-day (D-34). Read-only; run against the prod DB.
liquidity_cohort_sql = """
SELECT
    u.city,
    date(i.activated_at AT TIME ZONE 'UTC') AS cohort_day,
    count(*) AS items_activated,
    count(*) FILTER (
        WHERE i.status = 'HANDED_OVER'
          AND i.terminal_at <= i.activated_at + interval '72 hours'
    ) AS handed_over_72h,
    round(
        count(*) FILTER (
            WHERE i.status = 'HANDED_OVER'
              AND i.terminal_at <= i.activated_at + interval '72 hours'
        )::numeric / nullif(count(*), 0) * 100, 1
    ) AS liquidity_pct
FROM items i
JOIN users u ON u.id = i.owner_id
WHERE i.activated_at IS NOT NULL
  AND i.activated_at >= now() - interval '14 days'
  -- D-86: посев не входит в метрику №1. Вещи, собранные владельцем на выездном расхламлении,
  -- он же и раздаёт, поэтому вместе с органикой они мерили бы его самого: в первые дни
  -- ликвидность была бы под сотню процентов, а с приходом живых вещей «упала» бы втрое —
  -- при том что ничего не сломалось. Смотреть надо органику (PM-гейт).
  AND u.is_seed = false
  -- D-138, security R-58: учётки CRM — не пользователи. Критерий — префикс `admin:` в телефоне,
  -- НЕ флаг `is_moderator`: флаг стоит и на личном аккаунте владельца, который раздаёт вещи, и
  -- по флагу его вещи выпадали бы из главной метрики MVP (ревью 14 W-1 / прод-линия 16 M-1).
  AND u.phone NOT LIKE 'admin:%'
GROUP BY u.city, cohort_day
ORDER BY cohort_day DESC, liquidity_pct DESC NULLS LAST;
"""


# ── D-125: окупился ли полноэкранный анонс образа дня ────────────────────────────────────────
#
# В D-125 записано условием: «если конверсия окажется хуже контекстных 8%, спор решают эти числа,
# а не мнения». Пока считать было нечем: показ — серверное событие без человека, добавление вещи —
# клиентское событие без человека, и между ними неделя. По потоку событий такой вопрос не
# решается в принципе, и не из-за нехватки полей: `user_id` в клиентских событиях запрещён
# политикой ПД (см. `_FORBIDDEN_PROP_KEYS`), а `session_id` — псевдоним, живущий вместе с
# access-токеном, то есть около получаса. Недельную дорожку одного человека склеить не из чего.
#
# Поэтому когорта считается ПО БОЕВЫМ ТАБЛИЦАМ — там связь по человеку законна и никуда не
# уезжает. Ровно тот же приём, что у метрики №1 (`liquidity_cohort_sql`).
#
# Знаменатель — `users.daily_look_promo_seen_at`: отметка ставится один раз за жизнь аккаунта и
# только на реальный флип, то есть это в точности «кому показали».
#
# Числитель — первая вещь в шкафу в течение недели после показа. «Любая вещь» и «первая вещь»
# здесь одно и то же, и это не приближение: анонс выпадает только на ПУСТОЙ шкаф (`promo_due`),
# так что на момент отметки вещей заведомо ноль.
#
# ⚠️ Отсечка `<= now() - interval '7 days'` — не украшение. Без неё в свежую неделю попадают люди,
# у которых окно ещё не закрылось, и конверсия занижается тем сильнее, чем ближе к сегодня: как
# раз в тот момент, когда на неё смотрят.
#
# Чего запрос НЕ доказывает, и об этом надо помнить, когда числа лягут на стол: контрольной группы
# нет — анонс видят все подходящие, поэтому «завёл бы и без экрана» отсюда не вычитается.
# Колонка `added_24h` — единственная замена: вещь, заведённая в сутки после показа, ещё сходит за
# заслугу экрана, заведённая на шестой день — уже вряд ли. И сравнение с «контекстными 8%»
# остаётся сравнением двух РАЗНЫХ замеров (там — тап по кнопке в ленте, здесь — неделя жизни
# аккаунта); честнее смотреть на них рядом, чем вычитать одно из другого.
daily_look_promo_cohort_sql = """
SELECT
    date_trunc('week', u.daily_look_promo_seen_at AT TIME ZONE 'UTC')::date AS cohort_week,
    count(*) AS promo_shown,
    count(*) FILTER (
        WHERE w.first_item_at < u.daily_look_promo_seen_at + interval '24 hours'
    ) AS added_24h,
    count(*) FILTER (WHERE w.first_item_at IS NOT NULL) AS added_7d,
    round(
        count(*) FILTER (WHERE w.first_item_at IS NOT NULL)::numeric
            / nullif(count(*), 0) * 100, 1
    ) AS conversion_pct
FROM users u
LEFT JOIN LATERAL (
    SELECT min(wi.created_at) AS first_item_at
    FROM wardrobe_items wi
    WHERE wi.user_id = u.id
      AND wi.created_at >= u.daily_look_promo_seen_at
      AND wi.created_at < u.daily_look_promo_seen_at + interval '7 days'
) w ON true
WHERE u.daily_look_promo_seen_at IS NOT NULL
  -- Неделя должна была ЗАКОНЧИТЬСЯ, иначе свежая когорта не «плохая», а недосозревшая.
  AND u.daily_look_promo_seen_at <= now() - interval '7 days'
  -- Посев не в метрике по той же причине, что и в №1: владелец мерил бы сам себя.
  AND u.is_seed = false
  AND u.phone NOT LIKE 'admin:%'
GROUP BY cohort_week
ORDER BY cohort_week DESC;
"""
