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

КОГО СЧИТАЕМ — как `traction_dump.py`: без учёток CRM (`admin:%`), своих номеров команды и
посевных (`is_seed`), если не задан SEED=1. Удалённые аккаунты: их прошлые действия в активности
остаются, в «живых людях» их нет.

ЧТО ТАКОЕ «АКТИВНЫЙ» ЗДЕСЬ. В отличие от DAU в CRM (`admin_analytics._activity`), здесь есть лента
Shop: решения по карточкам (`shop_interactions`: сердечко, пропуск, снятие сердечка, в шкаф,
поиск) и уходы в магазин (`shop_out_intents`). Плюс Даром (лайк, смахивание, загрузка вещи,
заявка, принятие, чат), гардероб, образы, примерки. Чистый просмотр без единого действия сюда не
попадает: у клиентских событий нет user_id (D-60), их считаем отдельно — по анонимным запускам.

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

#: Свои аккаунты команды — те же, что в funnel_dump.py и traction_dump.py.
EXCLUDE_PHONES = ("+79179187957", "+79656086813")
TZ = "Europe/Moscow"
#: «Сессия» клиентских событий. До D-183 — `session_id` (жизнь access-токена); в строках с
#: человеком его нет по построению, там заход (`episode_id`), у старых клиентов — запуск
#: (`launch_id`). Без `coalesce` счёт сессий обнулился бы в день включения ключей.
SESSION_KEY = "coalesce(session_id, episode_id, launch_id)"

#: Действия: (ключ, подпись, SQL с колонками uid, at). Порядок — как в отчёте.
ACTIONS: tuple[tuple[str, str, str], ...] = (
    (
        "shop_heart",
        "Shop: сердечко",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'HEART'",
    ),
    (
        "shop_skip",
        "Shop: пропуск",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'SKIP'",
    ),
    (
        "shop_unheart",
        "Shop: снять сердечко",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'UNHEART'",
    ),
    (
        "shop_wardrobe",
        "Shop: в шкаф",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'WARDROBE'",
    ),
    (
        "shop_search",
        "Shop: поиск",
        "SELECT user_id, created_at FROM shop_interactions WHERE outcome::text = 'SEARCH'",
    ),
    ("shop_out", "Shop: уход в магазин", "SELECT user_id, created_at FROM shop_out_intents"),
    ("darom_like", "Даром: сердечко", "SELECT user_id, created_at FROM favorites"),
    ("darom_skip", "Даром: смахнуть", "SELECT user_id, created_at FROM swipe_lefts"),
    ("item_upload", "Даром: выложить вещь", "SELECT owner_id, created_at FROM items"),
    ("deal_request", "Даром: «Хочу забрать»", "SELECT receiver_id, created_at FROM deals"),
    (
        "deal_accept",
        "Даром: принять заявку",
        "SELECT giver_id, accepted_at FROM deals WHERE accepted_at IS NOT NULL",
    ),
    (
        "chat",
        "Чат сделки",
        "SELECT sender_id, created_at FROM chat_messages WHERE sender_id IS NOT NULL",
    ),
    ("wardrobe_add", "Гардероб: добавить вещь", "SELECT user_id, created_at FROM wardrobe_items"),
    # Только собранные самим человеком: строки с daily_on — показы автоподбора «образ дня», не действие.
    (
        "look_create",
        "Собрать образ",
        "SELECT user_id, created_at FROM looks WHERE daily_on IS NULL",
    ),
    (
        "tryon",
        "Примерка",
        "SELECT user_id, created_at FROM tryon_credits WHERE type::text = 'SPEND'",
    ),
)
SWIPE_KEYS = ("shop_heart", "shop_skip", "darom_like", "darom_skip")

#: Шаг воронки: (ключ, подпись, что значит, источник, SQL с колонками n и, если есть, u / s).
Step = tuple[str, str, str, str, str]

# ── Словарь: что значит каждая цифра ───────────────────────────────────────────────────────────
# Владелец 12.10: второй аналитик читал выгрузку и путал смысл («детское — самый кликаемый
# элемент», «Избранное — экран Shop», «лента Shop кончается»). Поэтому каждая строка отчёта несёт
# `label` и `what` прямо в данных, а не в голове того, кто её писал. Источник правды для подписей
# здесь; дашборд и любые выгрузки берут их отсюда.

ACTION_GROUP: dict[str, str] = {
    **dict.fromkeys(
        ("shop_heart", "shop_skip", "shop_unheart", "shop_wardrobe", "shop_search", "shop_out"),
        "Shop",
    ),
    **dict.fromkeys(
        ("darom_like", "darom_skip", "item_upload", "deal_request", "deal_accept", "chat"), "Даром"
    ),
    **dict.fromkeys(("wardrobe_add", "look_create", "tryon"), "Гардероб и образы"),
}

ACTION_WHAT: dict[str, str] = {
    "shop_heart": "Свайп вправо или сердечко на товаре в ленте Shop: товар ушёл в сохранённое.",
    "shop_skip": "Свайп влево в ленте Shop: товар пропущен.",
    "shop_unheart": "Сердечко снято (в ленте или в Избранном): товар убран из сохранённого.",
    "shop_wardrobe": "Товар Shop добавлен в свой гардероб («В шкаф»).",
    "shop_search": "Поисковый запрос в ленте Shop.",
    "shop_out": "Нажатие «В магазин»: открылся сайт магазина по партнёрской ссылке. Покупка и "
    "её факт на сайте магазина, у нас их нет.",
    "darom_like": "Сердечко на вещи в ленте Даром: закладка, баллы не замораживаются.",
    "darom_skip": "Свайп влево в Даром. Хранится несколько дней (context.swipe_left_retention_days, "
    "на проде 3), старше удаляет ретеншн: за 30 и за 7 дней их одинаково, а на графике по "
    "дням смахивания видны только за последние дни. Это срок хранения, не рост.",
    "item_upload": "Вещь выложена в Даром (любой итог модерации).",
    "deal_request": "«Хочу забрать»: заявка на вещь Даром.",
    "deal_accept": "Отдающая приняла заявку (здесь замораживаются баллы получателя).",
    "chat": "Сообщение в чате сделки Даром.",
    "wardrobe_add": "Вещь добавлена в свой гардероб (своё фото, из Shop или из Даром).",
    "look_create": "Собран и сохранён свой образ в гардеробе (образы дня от автоподбора не считаются).",
    "tryon": "Списана примерка (вещь, товар или целый образ): фото отправлено в примерку. "
    "Неудачные возвращаются отдельной строкой, см. воронку примерки.",
}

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
        "Колода ленты ДАРОМ досмотрена до конца. В Shop конец ленты не отслеживается вовсе.",
    ),
    "client:claim_stub": ("Корешок «Хочу забрать»", "Корешок заявки после свайпа вправо в Даром."),
    "client:shop_card_tap": (
        "Открыть товар",
        "Тап по товару Shop, открывает карточку; props.source: feed (лента), store (магазин), "
        "look (образ).",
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
    phones = ", ".join(f"'{p}'" for p in EXCLUDE_PHONES)
    counted = f"u.phone NOT LIKE 'admin:%' AND u.phone NOT IN ({phones})" + (
        "" if with_seed else " AND u.is_seed = false"
    )
    live = f"{counted} AND u.deleted_at IS NULL"
    people = f"SELECT u.id FROM users u WHERE {counted}"
    union = " UNION ALL ".join(
        f"SELECT '{key}' AS kind, t.uid, t.at FROM ({sql}) AS t(uid, at)"
        for key, _l, sql in ACTIONS
    )
    # Все действия людей «в счёте» за окно, с днём по Москве.
    acts = (
        f"WITH people AS ({people}), raw AS ({union}) "
        f"SELECT r.kind, r.uid, r.at, (r.at AT TIME ZONE '{TZ}')::date AS day FROM raw r "
        f"JOIN people p ON p.id = r.uid WHERE r.at >= now() - interval '{days} days'"
    )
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

        # ── активные по дням: DAU, WAU и MAU скользящие ──────────────────────────────────
        daily = await rows(
            f"WITH a AS ({acts}), days AS (SELECT generate_series("
            f"(now() AT TIME ZONE '{TZ}')::date - {days - 1}, (now() AT TIME ZONE '{TZ}')::date, "
            "interval '1 day')::date AS d) "
            "SELECT d.d AS day, "
            "(SELECT count(DISTINCT uid) FROM a WHERE a.day = d.d) AS dau, "
            "(SELECT count(DISTINCT uid) FROM a WHERE a.day BETWEEN d.d - 6 AND d.d) AS wau, "
            "(SELECT count(DISTINCT uid) FROM a WHERE a.day BETWEEN d.d - 29 AND d.d) AS mau, "
            "(SELECT count(*) FROM a WHERE a.day = d.d) AS actions "
            "FROM days d ORDER BY d.d"
        )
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
                f"WHERE a.at >= now() - interval '{window} days' GROUP BY kind"
            )

        for window in (7, 30):
            got = {r.kind: r for r in await rows(breakdown_sql(window))}  # type: ignore[attr-defined]
            total = await one(
                f"WITH a AS ({acts}) SELECT count(DISTINCT uid) AS users FROM a "
                f"WHERE a.at >= now() - interval '{window} days'"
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
                "FROM a GROUP BY day ORDER BY day"
            )
        ]
        per = await one(
            f"WITH a AS ({acts}), d AS (SELECT uid, day, count(*) AS n FROM a "
            f"WHERE kind IN ({kinds}) AND a.at >= now() - interval '30 days' GROUP BY uid, day) "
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
            f"WHERE kind IN ({kinds}) AND a.at >= now() - interval '30 days' GROUP BY uid) "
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
                f"count(*) AS n FROM a WHERE kind IN ({kinds}) AND a.at >= now() - interval '30 days' "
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
        }
        try:
            from app.core.config import get_settings

            st = get_settings()
            ctx.update(
                billing_enabled=st.billing_enabled,
                tryon_welcome_credits=st.tryon_welcome_credits,
                wardrobe_tryon_free_looks=st.wardrobe_tryon_free_looks,
                swipe_left_retention_days=st.swipe_left_retention_days,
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
        def client_q(window: int, etype: str, cond: str = "") -> str:
            return (
                f"SELECT count(*) AS n, count(DISTINCT {SESSION_KEY}) AS s FROM analytics_events "
                f"WHERE lower(event_type) = '{etype}' "
                f"AND created_at >= now() - interval '{window} days'{cond}"
            )

        def people_q(window: int, kinds: str) -> str:
            return (
                f"WITH a AS ({acts}) SELECT count(*) AS n, count(DISTINCT uid) AS u FROM a "
                f"WHERE kind IN ({kinds}) AND a.at >= now() - interval '{window} days'"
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
            card = "client:shop_card_tap"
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
                    "card_feed",
                    "Открыли товар из ленты",
                    "Тап по товару в ленте Shop.",
                    "client",
                    client_q(w, card, " AND props->>'source' = 'feed'"),
                ),
                (
                    "card_store",
                    "Открыли товар в магазине",
                    "Тап по товару на странице магазина.",
                    "client",
                    client_q(w, card, " AND props->>'source' = 'store'"),
                ),
                (
                    "card_look",
                    "Открыли товар из образа",
                    "Тап по товару в подборке-образе.",
                    "client",
                    client_q(w, card, " AND props->>'source' = 'look'"),
                ),
                (
                    "product_screen",
                    "Карточка товара",
                    "Показы полного экрана товара: из ленты, "
                    "магазина, образа и из Избранного (отдельно Избранное не отслеживается).",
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
                "AND a.at >= now() - interval '7 days' GROUP BY uid), "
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
