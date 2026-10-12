#!/usr/bin/env python3
# ruff: noqa: S608, E501 — SQL собирается из констант модуля (ввода извне нет); строки SQL длинные.
"""Насколько живое приложение (запрос владельца 2026-10-12): активные люди по дням, что делают
чаще и реже, как часто свайпают, возвращаются ли. Выход — JSON для страницы-отчёта.

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend):

    python scripts/liveness_dump.py > /tmp/liveness.json && cat /tmp/liveness.json
    SEED=1 python scripts/liveness_dump.py     # включить посевные аккаунты
    DAYS=90 python scripts/liveness_dump.py    # окно рядов (по умолчанию 60 дней)

Если скрипт ещё не доехал деплоем — положить файлом и запустить так:

    PYTHONPATH=/app python /tmp/liveness_dump.py > /tmp/liveness.json

Только чтение: транзакция `READ ONLY`, запись база отобьёт сама. Сводка словами уходит в stderr,
JSON — в stdout.

КОГО СЧИТАЕМ И ЧТО ТАКОЕ «АКТИВНЫЙ» — `app/services/activity.py` (D-183): одно определение с CRM
(главная «Аналитики» и «Окупаемость»), тест сверки в `tests/test_analytics_v2.py`. Действия —
решения в лентах Shop и Даром, уходы в магазин, поиск, заявки, «Я отдала» / «Я забрала» (без
автозачёта) и чат, вещи, гардероб, свои образы, примерки; без учёток CRM (`admin:%`),
модераторов, номеров команды (`activity.TEAM_PHONES`), демо-аккаунта ревью сторов и посевных
(`is_seed`), если не задан SEED=1. День по Москве, «за 7 / 30 дней» — скользящие 7 и 30
московских дней, включая сегодня. Удалённые аккаунты: их прошлые действия в активности остаются,
в «живых людях» их нет. Чистый просмотр без единого действия сюда не попадает: клиентские события
считаем отдельно — по запускам и заходам.

СМЫСЛ ЦИФР (12.10, после ошибок второго аналитика). Каждое действие, экран, нажатие и событие
несёт `label` и `what` прямо в выгрузке (словари ACTION_WHAT, SCREENS, TAPS, CLIENT_EVENTS,
SERVER_EVENTS). Плюс `context` (касса, бесплатные примерки, сроки хранения), `shop_catalog`,
воронки `shop_funnel` / `tryon_funnel` / `darom_funnel` с источником каждого шага (`people` —
люди без команды и посева, `client` — сессии приложения, `server` и `all` — журналы без
человека) и `swipe_concentration_7d` (доля свайпов у самых активных).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Определение активности — одно на CRM и скрипты (D-183, tester 12.10 HIGH №1). Имена ниже —
# прежний интерфейс модуля: `core_users_dump.py` импортирует их отсюда.
from app.services.activity import (  # noqa: E402
    ACTION_GROUP,
    ACTION_WHAT,
    ACTIONS,
    MAU_DAYS,
    SWIPE_KEYS,
    TZ,
    actions_sql,
    active_by_day_sql,
    counted_where,
    day_start_sql,
    in_window_sql,
    raw_union_sql,
)
from app.services.activity import TEAM_PHONES as EXCLUDE_PHONES  # noqa: E402

__all__ = ["ACTIONS", "EXCLUDE_PHONES", "SWIPE_KEYS", "TZ"]

#: «Сессия» клиентских событий. До D-183 — `session_id` (жизнь access-токена); в строках с
#: человеком его нет по построению, там заход (`episode_id`), у старых клиентов — запуск
#: (`launch_id`). Без `coalesce` счёт сессий обнулился бы в день включения ключей.
SESSION_KEY = "coalesce(session_id, episode_id, launch_id)"

#: Шаг воронки: (ключ, подпись, что значит, источник, SQL с колонками n и, если есть, u / s).
Step = tuple[str, str, str, str, str]

# ── Словарь: что значит каждая цифра ───────────────────────────────────────────────────────────
# Владелец 12.10: второй аналитик читал выгрузку и путал смысл («детское — самый кликаемый
# элемент», «Избранное — экран Shop», «лента Shop кончается»). Поэтому каждая строка отчёта несёт
# `label` и `what` прямо в данных, а не в голове того, кто её писал. Подписи действий
# (`ACTION_WHAT`, `ACTION_GROUP`) — в `app/services/activity.py`, экранов и событий — здесь.

#: Экраны (`client:screen_view.props.screen`): имя маршрута → (подпись, что это).
SCREENS: dict[str, tuple[str, str]] = {
    "Feed": (
        "Лента",
        "Один экран на все три ленты: Shop, Kids и Даром. По показам экрана ленты не различить; "
        "показы именно Shop — событие client:shop_view.",
    ),
    "Favorites": (
        "Избранное",
        "Общее избранное: сохранённые товары Shop и сердечки Даром на одном экране.",
    ),
    "Profile": ("Профиль", "Вкладка своего профиля."),
    "Swaps": ("Сделки", "Список сделок Даром."),
    "Wardrobe": ("Гардероб", "Вкладка гардероба: вещи, образы, образ дня."),
    "DealChat": ("Чат сделки", "Чат сделки Даром."),
    "MyItems": ("Мои вещи", "Вещи, выложенные в Даром."),
    "PublicProfile": ("Чужой профиль", "Профиль другого человека (из Даром)."),
    "Onboarding": ("Онбординг", "Первые экраны после входа."),
    "ShopProduct": ("Карточка товара", "Полный экран товара Shop с кнопкой «В магазин»."),
    "Code": ("Ввод кода", "Вход: ввод кода из звонка, SMS или Telegram."),
    "Give": ("Отдать вещь", "Вкладка «+»: загрузка вещи в Даром."),
    "ConsentGate": ("Согласия", "Экран согласий при входе."),
    "EventDetail": ("Анонс события", "Анонс офлайн-свопа."),
    "Phone": ("Ввод телефона", "Вход: ввод номера."),
    "Splash": ("Заставка", "Заставка при запуске."),
    "LookComposer": ("Сборка образа", "Редактор образа в гардеробе."),
    "EditItem": ("Правка вещи", "Правка своей вещи Даром."),
    "Feedback": ("Обратная связь", "Список обращений в поддержку."),
    "ShopLook": ("Образ из Shop", "Подборка-образ к товару Shop."),
    "ShopStore": ("Страница магазина", "Все товары одного магазина."),
    "Looks": ("Образы", "Список своих образов."),
    "WardrobeSort": ("Разбор шкафа", "Сессия «носишь или отдать»."),
    "FeedbackCompose": ("Написать отзыв", "Форма обращения в поддержку."),
    "BlockedUsers": ("Заблокированные", "Список заблокированных людей."),
    "WardrobeGive": ("Отдать из шкафа", "Загрузка вещи в Даром прямо из гардероба."),
    "LegalDoc": ("Юр-документ", "Оферта, политика и т. п."),
}

#: Нажатия (`client:tap.props.target`): цель → (подпись, что это).
TAPS: dict[str, tuple[str, str]] = {
    "kids_layer_open": (
        "Шторка выбора ленты",
        "Тап по имени активной ленты в шапке: открывает выбор Shop / Kids / Даром. Это НЕ "
        "«детское»: имя события историческое. Сколько людей реально включали Kids — "
        "client:kids_mode_toggled.",
    ),
    "filter_open": ("Фильтры ленты Даром", "Кнопка фильтров в ленте Даром (у Shop свои фильтры)."),
    "upload_start": ("«+ Отдать»", "Кнопка выложить вещь в Даром (вкладка «+»)."),
    "profile_open": ("Профиль из ленты Даром", "Аватар в шапке ленты Даром."),
    "wardrobe_item_open": ("Открыть вещь в шкафу", "Тап по вещи в сетке гардероба или в разборе."),
    "wardrobe_add_open": ("«Добавить» в шкафу", "Открыть шторку добавления вещи в гардероб."),
    "wardrobe_segment": ("«Образы / Вещи»", "Переключатель разделов гардероба."),
    "daily_own_open": ("Образ дня из своих вещей", "Открыть образ дня, собранный из гардероба."),
    "wardrobe_add_photo": ("Фото вещи в шкаф", "Снять или выбрать фото вещи для гардероба."),
    "tryon_open": (
        "Открыть примерку",
        "Открылась шторка примерки (вещь Даром или товар Shop). Дальше человек выбирает своё фото "
        "в полный рост; без фото примерки не будет.",
    ),
    "push_banner": ("Баннер про уведомления", "Плашка с просьбой включить уведомления."),
    "search_open": ("Поиск Shop", "Лупа в шапке ленты Shop."),
    "look_build_from_item": ("Образ от вещи", "Собрать образ, начиная с выбранной вещи."),
    "daily_look_promo_add": ("Плашка «образ дня»", "Добавить образ дня с плашки."),
    "refine_open": ("Уточнить поиск", "Открыть уточнения поиска Shop."),
    "daily_look_open": ("Открыть образ дня", "Открыть образ дня в гардеробе."),
    "daily_compose": ("Собрать образ дня", "Попросить собрать образ дня."),
    "update_banner": ("Баннер обновления", "Плашка «вышла новая версия»."),
    "look_tryon_open": ("Примерка образа", "Примерить весь образ из сборки образа."),
    "wardrobe_sort_open": ("Разбор шкафа", "Начать разбор гардероба."),
    "daily_add": ("Добавить из образа дня", "Добавить вещь из образа дня."),
    "wardrobe_sort_give": ("Отдать из разбора", "Отдать вещь в Даром из разбора шкафа."),
    "chat_open": ("Открыть чат", "Открыть чат сделки."),
    "event_banner": ("Баннер события", "Плашка анонса офлайн-свопа."),
    "search_divider_more": ("Поиск: «ещё»", "Показать ещё результаты поиска Shop."),
    "search_divider_stay": ("Поиск: «остаться»", "Остаться в результатах поиска Shop."),
    "wardrobe_drawer_open": ("Ящик шкафа", "Открыть ящик (категорию) в гардеробе."),
    "daily_empty_compose": ("Образ дня при пустом шкафе", "Собрать образ дня без своих вещей."),
    "daily_pick_model": ("Образ дня: модель", "Выбрать фигуру для образа дня."),
    "daily_retry": ("Образ дня: повторить", "Пересобрать образ дня."),
    "kids_chip": (
        "Чип Kids в Даром",
        "Чип «Детское» в ленте Даром (с волны 2 D-183, 12.10). Смена самой ленты — "
        "client:feed_switch.",
    ),
}

#: Клиентские события (`analytics_events.event_type`): тип → (подпись, что это). У них нет
#: человека (D-60), только сессия устройства; команда и посевные в них не отделяются.
CLIENT_EVENTS: dict[str, tuple[str, str]] = {
    "client:screen_view": ("Показ экрана", "Любой экран; какой — props.screen."),
    "client:session_end": (
        "Уход в фон",
        "Приложение ушло в фон; props.duration_sec — длина захода. Одна сессия может дать "
        "несколько заходов.",
    ),
    "client:app_open": ("Запуск", "Запуск приложения."),
    "client:tap": ("Нажатие", "Нажатие на отслеживаемую кнопку; какую — props.target."),
    "client:deck_exhausted": (
        "Лента Даром кончилась",
        "Колода ленты ДАРОМ досмотрена до конца. Конец любой ленты, Shop и Kids тоже, с 12.10 — "
        "client:deck_end.",
    ),
    "client:claim_stub": ("Корешок «Хочу забрать»", "Корешок заявки после свайпа вправо в Даром."),
    "client:shop_card_tap": (
        "Открыть товар (старые бандлы)",
        "Тап по товару Shop, открывает карточку; props.source: feed (лента Shop или Kids), store "
        "(магазин), look (образ). С волны 2 D-183 новый бандл шлёт client:product_open, а это "
        "событие — только старые; открытия товара считаются объединением двух.",
    ),
    "client:product_open": (
        "Открыть товар",
        "Открыт полный экран товара Shop (с волны 2 D-183, 12.10); props.source: feed, kids, "
        "favorites, wardrobe, push, look, search, store, duel, deeplink. Заменяет "
        "client:shop_card_tap.",
    ),
    "client:shop_view": (
        "Показ ленты Shop",
        "Лента Shop или Kids показана; props.position: main (Shop) или kids.",
    ),
    "client:shop_swipe_left": ("Свайп влево в Shop", "Клиентская копия пропуска товара."),
    "client:shop_filter_applied": ("Фильтр Shop", "Применён фильтр ленты Shop."),
    "client:shop_duel_shown": ("Дуэль показана", "Карточка «Дуэль» из двух товаров в Shop."),
    "client:shop_duel_pick": ("Дуэль: выбор", "Выбран один из двух товаров."),
    "client:shop_duel_both": ("Дуэль: оба", "Сохранены оба товара."),
    "client:shop_duel_skip": ("Дуэль: пропуск", "Пропущена пара."),
    "client:shop_duel_next": ("Дуэль: дальше", "Следующая пара."),
    "client:shop_duel_undo": ("Дуэль: отмена", "Отмена выбора."),
    "client:shop_look_card_shown": ("Образ в ленте Shop", "Показана карточка-образ в ленте Shop."),
    "client:shop_look_card_skip": ("Образ в Shop: пропуск", "Карточка-образ пропущена."),
    "client:shop_look_card_tryon": ("Образ в Shop: примерить", "Примерка с карточки-образа."),
    "client:post_look_open": ("Образ из поста", "Открыт образ дня из Telegram-поста."),
    "client:post_look_tryon": ("Образ из поста: примерить", "Примерка образа из поста."),
    "client:tryon_viewed": ("Результат примерки показан", "Человек увидел готовую примерку."),
    "client:tryon_photo_picked": (
        "Фото для примерки выбрано",
        "Выбрано своё фото для примерки (с волны 2 D-183); props.source: camera, gallery, saved; "
        "props.subject: item, product, look.",
    ),
    "client:look_tryon_result_viewed": (
        "Результат примерки образа показан",
        "Человек увидел примерку образа (с волны 2 D-183); props.partial — легли не все вещи.",
    ),
    "client:chat_open": (
        "Открыт чат сделки",
        "Чат сделки Даром открыт (с волны 2 D-183); props.role: giver или receiver.",
    ),
    "client:feed_switch": (
        "Смена ленты",
        "Переключение между Shop, Kids и Даром (с 12.10, D-183); props.from, props.to, props.via.",
    ),
    "client:deck_end": (
        "Лента кончилась",
        "Колода любой ленты досмотрена до конца (с 12.10, D-183); props.feed: shop, kids, free.",
    ),
    "client:episode_start": (
        "Заход",
        "Приложение вышло на передний план (с 12.10, D-183); props.cold — холодный старт.",
    ),
    "client:paywall": (
        "Примерки закончились",
        "Экран нуля примерок; props.event: shown и т. д., props.wallet: tryon или look, "
        "props.cassa: показаны ли пакеты. На Android и в вебе с него покупают пакет, на iOS "
        "кассы нет (Apple 3.1.1), там только бот. Включена ли касса — context.billing_enabled.",
    ),
    "client:kids_mode_toggled": ("Kids вкл/выкл", "Человек реально переключил ленту Kids."),
    "client:feed_opened": ("Лента Даром открыта", "Показ ленты Даром."),
    "client:undo": ("Отмена свайпа", "Вернуть последнюю карточку."),
    "client:banner_shown": (
        "Показ плашки",
        "Показ плашки про пуши или обновление; props.banner. Знаменатель к тапам push_banner и "
        "update_banner.",
    ),
    "client:daily_seen": ("Образ дня показан", "Блок образа дня в гардеробе показан."),
    "client:wardrobe_home": ("Гардероб показан", "Главный экран гардероба с его состоянием."),
    "client:wardrobe_sort": ("Разбор шкафа", "События разбора шкафа; props.event."),
    "client:wardrobe_add_camera": ("Камера для шкафа", "Съёмка вещи в гардероб."),
    "client:push_primer_shown": ("Просьба о пушах", "Показан экран с просьбой включить пуши."),
    "client:push_permission": ("Ответ на пуши", "Разрешила или нет; props.granted."),
    "client:push_registered": ("Пуш-токен", "Устройство зарегистрировано для пушей."),
    "client:push_opened": ("Открыт пуш", "Переход по уведомлению."),
    "client:push_settings_open": ("Настройки пушей", "Переход в настройки уведомлений."),
    "client:push_ask_decline": ("Отказ от пушей", "Отказ на нашей просьбе о пушах."),
    "client:ota_reload_failed": ("Сбой обновления", "Не применилось обновление по воздуху."),
}

#: Серверные события (`analytics.emit` на бэке, без `client:`): без человека и обычно без сессии.
SERVER_EVENTS: dict[str, tuple[str, str]] = {
    "shop_feed_loaded": ("Лента Shop отдана", "Бэк отдал первую страницу ленты Shop или Kids."),
    "feed_loaded": ("Лента Даром отдана", "Бэк отдал страницу ленты Даром."),
    "shop_favorite_add": ("Shop: в сохранённое", "Товар добавлен в сохранённое (бэк)."),
    "shop_favorite_remove": ("Shop: из сохранённого", "Товар убран из сохранённого (бэк)."),
    "shop_search": ("Shop: поиск", "Поисковый запрос Shop (бэк)."),
    "shop_out": (
        "Shop: уход в магазин (до 12.10)",
        "Нажатие «В магазин» (бэк). С 12.10 (D-183) в этот поток не пишется: все уходы — "
        "журнал shop_out_clicks, люди — shop_out_intents.",
    ),
    "swipe_right": ("Даром: сердечко", "Свайп вправо в Даром (бэк)."),
    "swipe_left": (
        "Даром: смахнуть",
        "Свайп влево в Даром (бэк, с 12.10, D-183). В отличие от таблицы swipe_lefts живёт "
        "столько же, сколько остальные события.",
    ),
    "tryon_no_credits": ("Примерка: ноль", "Запрос примерки при нулевом балансе (402)."),
    "tryon_started": ("Примерка запущена", "Бэк принял фото и вызвал примерку."),
    "tryon_succeeded": ("Примерка готова", "Примерка вернулась с результатом."),
    "tryon_failed": ("Примерка упала", "Сервис примерки вернул ошибку; кредит вернулся."),
    "tryon_spend": ("Примерка списана", "Списание после успешной примерки."),
    "look_tryon_started": ("Примерка образа запущена", "Бэк поставил примерку образа."),
    "look_tryon_succeeded": ("Примерка образа готова", "Образ примерен целиком."),
    "look_tryon_partial": ("Примерка образа частично", "Примерены не все вещи образа."),
    "look_tryon_failed": ("Примерка образа упала", "Ошибка примерки образа."),
    "look_tryon_no_credits": ("Примерка образа: ноль", "Запрос при нулевом балансе образов."),
    "sms_sent": ("Код отправлен", "Отправлен код входа."),
    "sms_verified": ("Код подтверждён", "Вход по коду."),
    "onboarding_completed": ("Онбординг пройден", "Человек прошёл первые экраны."),
    "consent_granted": ("Согласие дано", "Согласие на обработку данных."),
    "wardrobe_item_added": ("Вещь в гардероб", "Вещь добавлена в гардероб (бэк)."),
    "item_uploaded": ("Вещь выложена", "Вещь выложена в Даром (бэк)."),
    "deal_requested": ("Заявка", "«Хочу забрать» (бэк)."),
    "deal_accepted": ("Заявка принята", "Отдающая приняла заявку (бэк)."),
    "deal_declined": ("Заявка отклонена", "Отдающая отклонила заявку."),
    "deal_cancelled": ("Сделка отменена", "Отмена сделки Даром."),
}


def _named(table: dict[str, tuple[str, str]], key: str | None) -> dict[str, str]:
    label, what = table.get(key or "", (key or "", ""))
    return {"label": label, "what": what}


def _resolve_url() -> str | None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        try:
            from app.core.config import get_settings

            url = get_settings().database_url
        except Exception:  # noqa: BLE001 — вне контейнера пакета app просто нет
            return None
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


def _say(msg: str) -> None:
    print(msg, file=sys.stderr)


async def main() -> int:  # noqa: C901, PLR0915 — линейный отчёт, дробить нечего
    url = _resolve_url()
    if not url:
        _say("не нашёл адрес базы: ни DATABASE_URL, ни настроек приложения")
        return 2

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    with_seed = os.environ.get("SEED") == "1"
    days = max(14, min(int(os.environ.get("DAYS", "60")), 180))
    counted = counted_where(with_seed=with_seed)
    live = f"{counted} AND u.deleted_at IS NULL"
    people = f"SELECT u.id FROM users u WHERE {counted}"
    # Все действия всех аккаунтов без нижней границы — для давности последнего действия.
    union = raw_union_sql()
    # Действия людей «в счёте» с днём по Москве: не короче окна рядов и не короче 30 дней (окна
    # «за 7 / 30 дней» ниже — скользящие московские дни, `in_window_sql`).
    acts = actions_sql(with_seed=with_seed, since=day_start_sql(max(days, MAU_DAYS) - 1))
    now = datetime.now(UTC)
    out: dict[str, object] = {
        "generated_at": now.isoformat(),
        "window_days": days,
        "with_seed": with_seed,
        "tz": TZ,
        "actions": [
            {"key": k, "label": label, "group": ACTION_GROUP[k], "what": ACTION_WHAT[k]}
            for k, label, _s in ACTIONS
        ],
    }

    engine = create_async_engine(url)
    async with engine.connect() as conn:
        await conn.execute(text("SET TRANSACTION READ ONLY"))

        async def rows(sql: str) -> list[object]:
            return list((await conn.execute(text(sql))).all())

        async def one(sql: str) -> object:
            return (await conn.execute(text(sql))).one()

        # ── люди ─────────────────────────────────────────────────────────────────────────
        p = await one(
            "SELECT count(*) AS total, "
            f"count(*) FILTER (WHERE u.created_at >= now() - interval '7 days') AS new_7d, "
            f"count(*) FILTER (WHERE u.created_at >= now() - interval '30 days') AS new_30d, "
            f"count(*) FILTER (WHERE u.last_app_seen_on >= (now() AT TIME ZONE '{TZ}')::date) AS seen_today, "
            f"count(*) FILTER (WHERE u.last_app_seen_on >= (now() AT TIME ZONE '{TZ}')::date - 6) AS seen_7d, "
            f"count(*) FILTER (WHERE u.last_app_seen_on >= (now() AT TIME ZONE '{TZ}')::date - 29) AS seen_30d, "
            "count(*) FILTER (WHERE u.last_app_seen_on IS NULL) AS seen_never "
            f"FROM users u WHERE {live}"
        )
        out["people"] = dict(p._mapping)  # type: ignore[attr-defined]
        out["signups_by_day"] = [
            {"day": str(r.day), "count": int(r.n)}  # type: ignore[attr-defined]
            for r in await rows(
                f"SELECT (u.created_at AT TIME ZONE '{TZ}')::date AS day, count(*) AS n FROM users u "
                f"WHERE {counted} AND u.created_at >= now() - interval '{days} days' GROUP BY 1 ORDER BY 1"
            )
        ]
        out["platforms"] = [
            {"platform": r.platform, "users": int(r.n), "seen_7d": int(r.s7)}  # type: ignore[attr-defined]
            for r in await rows(
                "SELECT u.last_platform AS platform, count(*) AS n, "
                f"count(*) FILTER (WHERE u.last_app_seen_on >= (now() AT TIME ZONE '{TZ}')::date - 6) AS s7 "
                f"FROM users u WHERE {live} GROUP BY 1 ORDER BY 2 DESC"
            )
        ]

        # ── активные по дням: DAU, WAU и MAU скользящие — тот же SQL, что у CRM ──────────
        daily = await rows(active_by_day_sql(days=days, with_seed=with_seed))
        out["active_by_day"] = [
            {
                "day": str(r.day),
                "dau": int(r.dau),
                "wau": int(r.wau),
                "mau": int(r.mau),
                "actions": int(r.actions),
            }  # type: ignore[attr-defined]
            for r in daily
        ]

        # ── что делают: за 30 и 7 дней ──────────────────────────────────────────────────
        def breakdown_sql(window: int) -> str:
            return (
                f"WITH a AS ({acts}) SELECT kind, count(*) AS events, count(DISTINCT uid) AS users, "
                f"count(DISTINCT (uid, day)) AS user_days FROM a "
                f"WHERE {in_window_sql(window, col='a.day')} GROUP BY kind"
            )

        for window in (7, 30):
            got = {r.kind: r for r in await rows(breakdown_sql(window))}  # type: ignore[attr-defined]
            total = await one(
                f"WITH a AS ({acts}) SELECT count(DISTINCT uid) AS users FROM a "
                f"WHERE {in_window_sql(window, col='a.day')}"
            )
            out[f"actions_{window}d"] = {
                "active_users": int(total.users),  # type: ignore[attr-defined]
                "by_kind": [
                    {
                        "key": key,
                        "events": int(got[key].events) if key in got else 0,
                        "users": int(got[key].users) if key in got else 0,
                        "user_days": int(got[key].user_days) if key in got else 0,
                    }
                    for key, _l, _s in ACTIONS
                ],
            }

        # ── свайпы ──────────────────────────────────────────────────────────────────────
        kinds = ", ".join(f"'{k}'" for k in SWIPE_KEYS)
        win30 = in_window_sql(MAU_DAYS, col="a.day")
        out["swipes_by_day"] = [
            {
                "day": str(r.day),
                "shop": int(r.shop),
                "darom": int(r.darom),
                "swipers": int(r.swipers),
            }  # type: ignore[attr-defined]
            for r in await rows(
                f"WITH a AS ({acts}) SELECT day, "
                "count(*) FILTER (WHERE kind IN ('shop_heart','shop_skip')) AS shop, "
                "count(*) FILTER (WHERE kind IN ('darom_like','darom_skip')) AS darom, "
                f"count(DISTINCT uid) FILTER (WHERE kind IN ({kinds})) AS swipers "
                f"FROM a WHERE {in_window_sql(days, col='a.day')} GROUP BY day ORDER BY day"
            )
        ]
        per = await one(
            f"WITH a AS ({acts}), d AS (SELECT uid, day, count(*) AS n FROM a "
            f"WHERE kind IN ({kinds}) AND {win30} GROUP BY uid, day) "
            "SELECT count(*) AS swiper_days, "
            "coalesce(avg(n), 0) AS avg, "
            "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY n), 0) AS p50, "
            "coalesce(percentile_cont(0.75) WITHIN GROUP (ORDER BY n), 0) AS p75, "
            "coalesce(percentile_cont(0.9) WITHIN GROUP (ORDER BY n), 0) AS p90, "
            "coalesce(max(n), 0) AS max, "
            "count(*) FILTER (WHERE n < 10) AS b_1_9, "
            "count(*) FILTER (WHERE n BETWEEN 10 AND 49) AS b_10_49, "
            "count(*) FILTER (WHERE n BETWEEN 50 AND 99) AS b_50_99, "
            "count(*) FILTER (WHERE n >= 100) AS b_100 FROM d"
        )
        out["swipes_per_user_day_30d"] = {
            k: (float(v) if isinstance(v, (int, float)) or v is not None else None)
            for k, v in dict(per._mapping).items()  # type: ignore[attr-defined]
        }
        freq = await one(
            f"WITH a AS ({acts}), d AS (SELECT uid, count(DISTINCT day) AS days FROM a "
            f"WHERE kind IN ({kinds}) AND {win30} GROUP BY uid) "
            "SELECT count(*) AS swipers, "
            "count(*) FILTER (WHERE days = 1) AS d1, "
            "count(*) FILTER (WHERE days BETWEEN 2 AND 3) AS d2_3, "
            "count(*) FILTER (WHERE days BETWEEN 4 AND 9) AS d4_9, "
            "count(*) FILTER (WHERE days >= 10) AS d10 FROM d"
        )
        out["swipe_days_per_user_30d"] = {k: int(v) for k, v in dict(freq._mapping).items()}  # type: ignore[attr-defined]
        out["swipe_hours_msk_30d"] = [
            {"hour": int(r.h), "count": int(r.n)}  # type: ignore[attr-defined]
            for r in await rows(
                f"WITH a AS ({acts}) SELECT extract(hour FROM a.at AT TIME ZONE '{TZ}')::int AS h, "
                f"count(*) AS n FROM a WHERE kind IN ({kinds}) AND {win30} "
                "GROUP BY 1 ORDER BY 1"
            )
        ]

        # ── возвращаются ли: недельные когорты по регистрации ───────────────────────────
        cohorts = await rows(
            f"WITH people AS (SELECT u.id, date_trunc('week', u.created_at AT TIME ZONE '{TZ}')::date AS wk "
            f"FROM users u WHERE {counted} AND u.created_at >= now() - interval '10 weeks'), "
            f"raw AS ({union}), "
            f"a AS (SELECT r.uid, date_trunc('week', r.at AT TIME ZONE '{TZ}')::date AS wk FROM raw r "
            "JOIN people p ON p.id = r.uid GROUP BY 1, 2) "
            "SELECT p.wk AS cohort, count(DISTINCT p.id) AS size, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk) AS w0, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk + 7) AS w1, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk + 14) AS w2, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk + 21) AS w3, "
            "count(DISTINCT a.uid) FILTER (WHERE a.wk = p.wk + 28) AS w4 "
            "FROM people p LEFT JOIN a ON a.uid = p.id GROUP BY 1 ORDER BY 1"
        )
        out["cohorts_weekly"] = [
            {k: (str(v) if k == "cohort" else int(v)) for k, v in dict(r._mapping).items()}  # type: ignore[attr-defined]
            for r in cohorts
        ]

        # ── давность последнего действия у живых людей ──────────────────────────────────
        rec = await one(
            f"WITH raw AS ({union}), last AS (SELECT uid, max(at) AS at FROM raw GROUP BY uid) "
            "SELECT count(*) FILTER (WHERE l.at >= now() - interval '1 day') AS d1, "
            "count(*) FILTER (WHERE l.at < now() - interval '1 day' AND l.at >= now() - interval '7 days') AS d2_7, "
            "count(*) FILTER (WHERE l.at < now() - interval '7 days' AND l.at >= now() - interval '30 days') AS d8_30, "
            "count(*) FILTER (WHERE l.at < now() - interval '30 days') AS d31, "
            "count(*) FILTER (WHERE l.at IS NULL) AS never "
            f"FROM users u LEFT JOIN last l ON l.uid = u.id WHERE {live}"
        )
        out["last_action_recency"] = {k: int(v) for k, v in dict(rec._mapping).items()}  # type: ignore[attr-defined]

        # ── анонимные события клиента: запуски и экраны ─────────────────────────────────
        out["app_opens_by_day"] = [
            {"day": str(r.day), "launches": int(r.n)}  # type: ignore[attr-defined]
            for r in await rows(
                f"SELECT (created_at AT TIME ZONE '{TZ}')::date AS day, "
                "count(DISTINCT coalesce(session_id, launch_id)) AS n "
                "FROM analytics_events WHERE lower(event_type) = 'client:app_open' "
                f"AND created_at >= now() - interval '{days} days' GROUP BY 1 ORDER BY 1"
            )
        ]
        # Псевдоним не `t`: у строки результата SQLAlchemy это служебное свойство.
        out["client_events_30d"] = [
            {
                "event": r.etype,
                "kind": "client" if r.etype.startswith("client:") else "server",  # type: ignore[attr-defined]
                **_named({**CLIENT_EVENTS, **SERVER_EVENTS}, r.etype),
                "events": int(r.n),
                "sessions": int(r.s),
            }  # type: ignore[attr-defined]
            for r in await rows(
                f"SELECT lower(event_type) AS etype, count(*) AS n, count(DISTINCT {SESSION_KEY}) AS s "
                "FROM analytics_events WHERE created_at >= now() - interval '30 days' "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 60"
            )
        ]
        # Экраны и нажатия — по свойствам клиентских событий (`screen`, `target`), 30 дней.
        out["screens_30d"] = [
            {"screen": r.name, **_named(SCREENS, r.name), "views": int(r.n), "sessions": int(r.s)}  # type: ignore[attr-defined]
            for r in await rows(
                f"SELECT props->>'screen' AS name, count(*) AS n, count(DISTINCT {SESSION_KEY}) AS s "
                "FROM analytics_events WHERE lower(event_type) = 'client:screen_view' "
                "AND created_at >= now() - interval '30 days' AND props ? 'screen' "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 40"
            )
        ]
        out["taps_30d"] = [
            {"target": r.name, **_named(TAPS, r.name), "taps": int(r.n), "sessions": int(r.s)}  # type: ignore[attr-defined]
            for r in await rows(
                f"SELECT props->>'target' AS name, count(*) AS n, count(DISTINCT {SESSION_KEY}) AS s "
                "FROM analytics_events WHERE lower(event_type) = 'client:tap' "
                "AND created_at >= now() - interval '30 days' AND props ? 'target' "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 40"
            )
        ]
        # Длина сессии из `client:session_end.duration_sec` (клиент шлёт при уходе в фон).
        sess = await one(
            "WITH d AS (SELECT (props->>'duration_sec')::numeric AS sec FROM analytics_events "
            "WHERE lower(event_type) = 'client:session_end' AND created_at >= now() - interval '30 days' "
            "AND props->>'duration_sec' ~ '^[0-9]+(\\.[0-9]+)?$') "
            "SELECT count(*) AS sessions, "
            "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY sec), 0) AS p50, "
            "coalesce(percentile_cont(0.75) WITHIN GROUP (ORDER BY sec), 0) AS p75, "
            "coalesce(percentile_cont(0.9) WITHIN GROUP (ORDER BY sec), 0) AS p90, "
            "count(*) FILTER (WHERE sec < 30) AS s_lt30, "
            "count(*) FILTER (WHERE sec >= 30 AND sec < 120) AS s_30_120, "
            "count(*) FILTER (WHERE sec >= 120 AND sec < 600) AS s_2_10m, "
            "count(*) FILTER (WHERE sec >= 600) AS s_10m FROM d"
        )
        out["sessions_30d"] = {k: float(v) for k, v in dict(sess._mapping).items()}  # type: ignore[attr-defined]

        # ── контекст: настройки, без которых цифры читаются неверно ─────────────────────────
        ctx: dict[str, object] = {
            "shop_launch": "2026-09-28",
            "who": "Люди без посевных, учёток CRM и номеров команды. Клиентские события "
            "(экраны, нажатия, client:*) без человека: в них команда и посевные не отделяются.",
            "windows": "День по Москве; «за 7 / 30 дней» — скользящие 7 и 30 московских дней, "
            "включая сегодня. Определение активности одно с CRM (app/services/activity.py).",
        }
        try:
            from app.core.config import get_settings

            st = get_settings()
            ctx.update(
                billing_enabled=st.billing_enabled,
                tryon_welcome_credits=st.tryon_welcome_credits,
                wardrobe_tryon_free_looks=st.wardrobe_tryon_free_looks,
                # Решения обеих лент (darom_* и shop_*) живут столько — старше дни пустеют.
                interaction_retention_days=st.interaction_retention_days,
                shop_intent_retention_days=st.shop_intent_retention_days,
            )
        except Exception:  # noqa: BLE001 — вне контейнера настроек нет, отчёт всё равно нужен
            ctx["settings"] = "недоступны"
        out["context"] = ctx

        # ── каталог Shop: сколько товаров реально может попасть в ленту ──────────────────────
        out["shop_catalog"] = [
            {
                "store": r.name,  # type: ignore[attr-defined]
                "placement": r.placement,  # type: ignore[attr-defined]
                "enabled": bool(r.enabled),  # type: ignore[attr-defined]
                "ready_for_feed": bool(r.ready_for_feed),  # type: ignore[attr-defined]
                "active": int(r.active),  # type: ignore[attr-defined]
                "all_cards": int(r.all_cards),  # type: ignore[attr-defined]
            }
            for r in await rows(
                "SELECT s.name, s.placement::text AS placement, s.enabled, s.ready_for_feed, "
                "count(p.id) FILTER (WHERE p.status::text = 'ACTIVE') AS active, "
                "count(p.id) AS all_cards FROM shop_stores s "
                "LEFT JOIN shop_products p ON p.store_id = s.id "
                "GROUP BY s.id, s.name, s.placement, s.enabled, s.ready_for_feed ORDER BY 5 DESC"
            )
        ]

        # ── воронки: шаг, что он значит, откуда число ───────────────────────────────────────
        # source: people — действия людей (без команды и посева); client — события приложения по
        # сессиям (без человека); all — журнал без человека, включая команду.
        def client_q(window: int, etype: str | tuple[str, ...], cond: str = "") -> str:
            types = (etype,) if isinstance(etype, str) else etype
            listed = ", ".join(f"'{t}'" for t in types)
            return (
                f"SELECT count(*) AS n, count(DISTINCT {SESSION_KEY}) AS s FROM analytics_events "
                f"WHERE lower(event_type) IN ({listed}) "
                f"AND created_at >= now() - interval '{window} days'{cond}"
            )

        # Открытие товара (D-183, волна 2): новый бандл шлёт `client:product_open`, старые —
        # `client:shop_card_tap`, и одно открытие даёт ровно одно из двух. Источник у обоих в
        # `props.source`; `feed` у старого события — лента Shop или Kids, у нового Kids — `kids`.
        card = ("client:product_open", "client:shop_card_tap")

        def card_q(w: int, *sources: str) -> str:
            listed = ", ".join(f"'{x}'" for x in sources)
            return client_q(w, card, f" AND props->>'source' IN ({listed})")

        def people_q(window: int, kinds: str) -> str:
            return (
                f"WITH a AS ({acts}) SELECT count(*) AS n, count(DISTINCT uid) AS u FROM a "
                f"WHERE kind IN ({kinds}) AND {in_window_sql(window, col='a.day')}"
            )

        def server_q(window: int, etype: str) -> str:
            return (
                "SELECT count(*) AS n FROM analytics_events WHERE lower(event_type) = "
                f"'{etype}' AND created_at >= now() - interval '{window} days'"
            )

        def credit_q(window: int, wallet: str, kind: str) -> str:
            return (
                "SELECT count(*) AS n, count(DISTINCT c.user_id) AS u FROM tryon_credits c "
                f"JOIN ({people}) p ON p.id = c.user_id WHERE c.wallet::text = '{wallet}' "
                f"AND c.type::text = '{kind}' AND c.created_at >= now() - interval '{window} days'"
            )

        def shop_steps(w: int) -> list[Step]:
            return [
                (
                    "view_shop",
                    "Показ ленты Shop",
                    "Лента Shop показана: открыли на ней приложение или переключились.",
                    "client",
                    client_q(w, "client:shop_view", " AND props->>'position' = 'main'"),
                ),
                (
                    "view_kids",
                    "Показ ленты Kids",
                    "Лента Kids показана.",
                    "client",
                    client_q(w, "client:shop_view", " AND props->>'position' = 'kids'"),
                ),
                (
                    "swipes",
                    "Свайпы Shop",
                    "Сердечки и пропуски в ленте Shop.",
                    "people",
                    people_q(w, "'shop_heart','shop_skip'"),
                ),
                (
                    "hearts",
                    "Сердечки",
                    ACTION_WHAT["shop_heart"],
                    "people",
                    people_q(w, "'shop_heart'"),
                ),
                (
                    "unhearts",
                    "Сняли сердечко",
                    ACTION_WHAT["shop_unheart"],
                    "people",
                    people_q(w, "'shop_unheart'"),
                ),
                (
                    "card_all",
                    "Открыли товар",
                    "Все открытия полного экрана товара: client:product_open (новый бандл) и "
                    "client:shop_card_tap (старые), одно открытие — одно событие.",
                    "client",
                    client_q(w, card),
                ),
                (
                    "card_feed",
                    "Открыли товар из ленты",
                    "Тап по товару в ленте Shop или Kids.",
                    "client",
                    card_q(w, "feed", "kids"),
                ),
                (
                    "card_store",
                    "Открыли товар в магазине",
                    "Тап по товару на странице магазина.",
                    "client",
                    card_q(w, "store"),
                ),
                (
                    "card_look",
                    "Открыли товар из образа",
                    "Тап по товару в подборке-образе.",
                    "client",
                    card_q(w, "look"),
                ),
                (
                    "card_saved",
                    "Открыли товар из Избранного или шкафа",
                    "Только client:product_open (волна 2 D-183): у старых бандлов эти входы "
                    "события не слали.",
                    "client",
                    card_q(w, "favorites", "wardrobe"),
                ),
                (
                    "card_other",
                    "Открыли товар из пуша, поиска, дуэли или ссылки",
                    "Только client:product_open (волна 2 D-183).",
                    "client",
                    card_q(w, "push", "search", "duel", "deeplink"),
                ),
                (
                    "product_screen",
                    "Карточка товара",
                    "Показы полного экрана товара: из ленты, "
                    "магазина, образа и из Избранного (по экрану источник не виден, он — в "
                    "client:product_open).",
                    "client",
                    client_q(w, "client:screen_view", " AND props->>'screen' = 'ShopProduct'"),
                ),
                (
                    "to_wardrobe",
                    "В шкаф",
                    ACTION_WHAT["shop_wardrobe"],
                    "people",
                    people_q(w, "'shop_wardrobe'"),
                ),
                (
                    "search",
                    "Поиск",
                    ACTION_WHAT["shop_search"],
                    "people",
                    people_q(w, "'shop_search'"),
                ),
                (
                    "out",
                    "Ушли в магазин",
                    ACTION_WHAT["shop_out"],
                    "people",
                    people_q(w, "'shop_out'"),
                ),
                (
                    "out_all",
                    "Все уходы в магазин",
                    "Журнал shop_out_clicks: все нажатия «В "
                    "магазин», включая команду и посевных (у журнала нет человека); с ним сверяется "
                    "кабинет Admitad.",
                    "all",
                    f"SELECT count(*) AS n FROM shop_out_clicks WHERE created_at >= now() - interval '{w} days'",
                ),
            ]

        def tryon_steps(w: int) -> list[Step]:
            return [
                (
                    "open",
                    "Открыли примерку",
                    TAPS["tryon_open"][1],
                    "client",
                    client_q(w, "client:tap", " AND props->>'target' = 'tryon_open'"),
                ),
                (
                    "open_look",
                    "Открыли примерку образа",
                    TAPS["look_tryon_open"][1],
                    "client",
                    client_q(w, "client:tap", " AND props->>'target' = 'look_tryon_open'"),
                ),
                (
                    "open_shop_look",
                    "Примерка с образа в Shop",
                    "Кнопка примерки на карточке-образе в ленте Shop.",
                    "client",
                    client_q(w, "client:shop_look_card_tryon"),
                ),
                (
                    "open_post_look",
                    "Примерка образа из поста",
                    "Кнопка примерки у образа дня из Telegram-поста.",
                    "client",
                    client_q(w, "client:post_look_tryon"),
                ),
                (
                    "photo_picked",
                    "Выбрали фото для примерки",
                    CLIENT_EVENTS["client:tryon_photo_picked"][1],
                    "client",
                    client_q(w, "client:tryon_photo_picked"),
                ),
                (
                    "paywall",
                    "Упёрлись в ноль примерок",
                    CLIENT_EVENTS["client:paywall"][1],
                    "client",
                    client_q(w, "client:paywall", " AND props->>'event' = 'shown'"),
                ),
                *(
                    (
                        f"srv_{name}",
                        SERVER_EVENTS[name][0],
                        SERVER_EVENTS[name][1],
                        "server",
                        server_q(w, name),
                    )
                    for name in (
                        "tryon_no_credits",
                        "tryon_started",
                        "tryon_succeeded",
                        "tryon_failed",
                    )
                ),
                (
                    "spent",
                    "Отправили на примерку",
                    "Списан кредит TRYON: фото ушло в примерку вещи или товара.",
                    "people",
                    credit_q(w, "TRYON", "SPEND"),
                ),
                (
                    "failed",
                    "Примерка не удалась",
                    "Кредит вернулся (SPEND_REVERT): примерка упала, человек ничего не потерял.",
                    "people",
                    credit_q(w, "TRYON", "SPEND_REVERT"),
                ),
                (
                    "viewed",
                    "Увидели результат",
                    CLIENT_EVENTS["client:tryon_viewed"][1],
                    "client",
                    client_q(w, "client:tryon_viewed"),
                ),
                (
                    "look_spent",
                    "Отправили образ на примерку",
                    "Списан кредит LOOK: примерка целого образа.",
                    "people",
                    credit_q(w, "LOOK", "SPEND"),
                ),
                (
                    "look_failed",
                    "Примерка образа не удалась",
                    "Кредит LOOK вернулся.",
                    "people",
                    credit_q(w, "LOOK", "SPEND_REVERT"),
                ),
                (
                    "look_viewed",
                    "Увидели примерку образа",
                    CLIENT_EVENTS["client:look_tryon_result_viewed"][1],
                    "client",
                    client_q(w, "client:look_tryon_result_viewed"),
                ),
                (
                    "bought",
                    "Купили пакет примерок",
                    "Оплаченный пакет TRYON начислен (PURCHASE, после подтверждения ЮKassa).",
                    "people",
                    credit_q(w, "TRYON", "PURCHASE"),
                ),
                (
                    "look_bought",
                    "Купили пакет образов",
                    "Оплаченный пакет LOOK начислен (PURCHASE).",
                    "people",
                    credit_q(w, "LOOK", "PURCHASE"),
                ),
                (
                    "bot_bonus",
                    "Бонус за бота",
                    "Бесплатные примерки за привязку Telegram-бота (BOT_BONUS).",
                    "people",
                    credit_q(w, "TRYON", "BOT_BONUS"),
                ),
            ]

        def darom_steps(w: int) -> list[Step]:
            return [
                (
                    "likes",
                    "Сердечки",
                    ACTION_WHAT["darom_like"],
                    "people",
                    people_q(w, "'darom_like'"),
                ),
                (
                    "requests",
                    "Заявки «Хочу забрать»",
                    ACTION_WHAT["deal_request"],
                    "people",
                    people_q(w, "'deal_request'"),
                ),
                (
                    "accepted",
                    "Заявки приняты",
                    ACTION_WHAT["deal_accept"],
                    "people",
                    people_q(w, "'deal_accept'"),
                ),
                (
                    "completed",
                    "Вещь передана",
                    "Сделка закрыта передачей (подтверждение или "
                    "автозачёт через 72 ч); человек здесь получатель.",
                    "people",
                    "SELECT count(*) AS n, count(DISTINCT d.receiver_id) AS u FROM deals d "
                    f"JOIN ({people}) p ON p.id = d.receiver_id WHERE d.status::text = 'COMPLETED' "
                    f"AND d.settled_at >= now() - interval '{w} days'",
                ),
                (
                    "uploads",
                    "Вещей выложено",
                    ACTION_WHAT["item_upload"],
                    "people",
                    people_q(w, "'item_upload'"),
                ),
                (
                    "deck_end",
                    "Лента Даром кончилась",
                    CLIENT_EVENTS["client:deck_exhausted"][1],
                    "client",
                    client_q(w, "client:deck_exhausted"),
                ),
            ]

        async def funnel(build: Callable[[int], list[Step]]) -> list[dict[str, object]]:
            res: list[dict[str, object]] = []
            for w in (30, 7):
                for key, label, what, src, sql in build(w):
                    r = dict((await one(sql))._mapping)  # type: ignore[attr-defined]
                    res.append(
                        {
                            "window": f"{w}d",
                            "key": key,
                            "label": label,
                            "what": what,
                            "source": src,
                            "events": int(r.get("n") or 0),
                            "people": int(r["u"]) if r.get("u") is not None else None,
                            "sessions": int(r["s"]) if r.get("s") is not None else None,
                        }
                    )
            return res

        out["shop_funnel"] = await funnel(shop_steps)
        out["tryon_funnel"] = await funnel(tryon_steps)
        out["darom_funnel"] = await funnel(darom_steps)

        # Кошелёк примерок: грант выдаётся при первом обращении к балансу (открыли примерку) и
        # задним числом тем, кто был до D-55, поэтому «получили» не равно «открывали».
        wal = await one(
            "WITH b AS (SELECT c.user_id, sum(c.amount) AS bal FROM tryon_credits c "
            f"JOIN ({people}) p ON p.id = c.user_id WHERE c.wallet::text = 'TRYON' GROUP BY c.user_id) "
            "SELECT count(*) AS wallets, count(*) FILTER (WHERE bal <= 0) AS used_up, "
            "count(*) FILTER (WHERE bal > 0) AS has_left FROM b"
        )
        out["tryon_wallet"] = {k: int(v) for k, v in dict(wal._mapping).items()}  # type: ignore[attr-defined]

        # ── перекос: какая доля свайпов за 7 дней у самых активных ──────────────────────────
        async def concentration(feed: str, kinds: str) -> dict[str, object]:
            r = await one(
                f"WITH a AS ({acts}), per AS (SELECT uid, count(*) AS n FROM a WHERE kind IN ({kinds}) "
                f"AND {in_window_sql(7, col='a.day')} GROUP BY uid), "
                "ranked AS (SELECT n, row_number() OVER (ORDER BY n DESC) AS rk FROM per) "
                "SELECT count(*) AS swipers, coalesce(sum(n), 0) AS swipes, "
                "coalesce(sum(n) FILTER (WHERE rk = 1), 0) AS top1, "
                "coalesce(sum(n) FILTER (WHERE rk <= 3), 0) AS top3, "
                "coalesce(sum(n) FILTER (WHERE rk <= 5), 0) AS top5, "
                "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY n), 0) AS p50 FROM ranked"
            )
            m = dict(r._mapping)  # type: ignore[attr-defined]
            return {"feed": feed, **{k: (float(v) if k == "p50" else int(v)) for k, v in m.items()}}

        out["swipe_concentration_7d"] = [
            await concentration("Shop", "'shop_heart','shop_skip'"),
            await concentration("Даром", "'darom_like','darom_skip'"),
        ]

    await engine.dispose()

    a30 = out["actions_30d"]
    last = out["active_by_day"][-1] if out["active_by_day"] else {}  # type: ignore[index]
    _say(
        f"живых людей {out['people']['total']}, активных за 30 дней {a30['active_users']}, "  # type: ignore[index]
        f"сегодня {last.get('dau')}, за 7 дней {last.get('wau')}"
    )
    print(json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
