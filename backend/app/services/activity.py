# ruff: noqa: S608 — SQL собирается из констант модуля (источники, номера, окна), ввода извне нет.
"""Активные люди — ОДНО определение на CRM, скрипты и отчёты (D-183, §3 спеки аналитики v2).

До 12.10 «активный» считался в трёх местах тремя способами (tester 12.10, HIGH №1): CRM брала
сердечки Даром из `favorites` (строки удаляются при снятии сердечка и при заявке — ряд усыхал
задним числом) и смахивания из `swipe_lefts` (на проде 3 дня), не выбрасывала учётки CRM и номера
команды, а «за 7 дней» считала по часам от «сейчас»; `liveness_dump.py` — по-своему; «MAU» на
вкладке «Окупаемость» вообще был «открывали приложение». Теперь источник один — этот модуль, а
CRM (`api/admin_analytics.py`), `scripts/liveness_dump.py` и `scripts/core_users_dump.py` берут
отсюда и список действий, и кого считать, и окна. Тест сверки — `tests/test_analytics_v2.py`.

ДЕЙСТВИЕ — строка в операционной таблице с настоящим `user_id` (`ACTIONS`): решение в любой
ленте, сердечко, уход в магазин, поиск, заявка и принятие, чат, вещь в Даром, вещь в гардероб,
свой образ, примерка. НЕ действие: показы экранов, заходы, пуши и плашки, автоподбор образа дня
(`looks.daily_on`). Клиентские события сюда не входят: до D-183 у них не было человека, а после —
это показы и нажатия, не действия.

КОГО СЧИТАЕМ — `counted_where`: без учёток CRM (`admin:%`, D-138), без номеров команды
(`TEAM_PHONES`) и без посевных (D-86), если явно не попросили. Удалённые аккаунты: их прошлые
действия в счёте остаются (день, когда человек был активен, не перестаёт им быть).

ОКНА — день по Москве. «За 7 дней» и «за 30 дней» — СКОЛЬЗЯЩИЕ 7 и 30 московских дней, включая
сегодняшний (D−6…D и D−29…D), а не 7×24 часа от «сейчас» и не ISO-неделя/календарный месяц.

SQL здесь — строки из констант модуля (ввода извне нет): так один и тот же текст исполняют и
CRM, и скрипты в терминале контейнера, где ORM-моделей рядом может не быть.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

TZ = "Europe/Moscow"
#: Свои аккаунты команды: из «людей» выбрасываются везде (CRM, liveness, трекшн, воронки).
#: Раньше жили копиями в трёх скриптах и ни одной — в CRM.
TEAM_PHONES: tuple[str, ...] = ("+79179187957", "+79656086813")
#: Окна «за 7 дней» и «за 30 дней» в московских днях, включая сегодняшний.
WAU_DAYS = 7
MAU_DAYS = 30

#: Действия: (ключ, подпись, SQL с колонками uid, at). Порядок — как в отчётах.
#:
#: Даром — из `item_interactions` (90 дней, решение колоды = строка, D-127): сердечко, смахивание
#: и снятие сердечка. Не `favorites` (строка удаляется при снятии сердечка и при заявке) и не
#: `swipe_lefts` (на проде 3 дня). Сердечко вне колоды (`POST /favorites/{id}`) мобилка не шлёт.
#: Журнал пишется при `FEED_SIGNALS_ENABLED` (на проде включён с 25.09).
#:
#: Shop — решения из `shop_interactions` (явный список исходов: новый исход, например показ, не
#: должен молча стать действием) и уходы из `shop_out_intents`. У намерения время огрублено до
#: суток UTC (M-1): уход между 00:00 и 03:00 МСК ложится на предыдущий московский день.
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
    (
        "darom_like",
        "Даром: сердечко",
        "SELECT user_id, created_at FROM item_interactions WHERE outcome::text = 'FAVORITE'",
    ),
    (
        "darom_skip",
        "Даром: смахнуть",
        "SELECT user_id, created_at FROM item_interactions WHERE outcome::text = 'SKIP'",
    ),
    (
        "darom_unlike",
        "Даром: снять сердечко",
        "SELECT user_id, created_at FROM item_interactions WHERE outcome::text = 'UNFAVORITE'",
    ),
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
    # Только собранные самим человеком: строки с daily_on — показы автоподбора «образ дня».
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
#: Свайпы обеих лент (решение по карточке): для отчётов «сколько свайпают».
SWIPE_KEYS: tuple[str, ...] = ("shop_heart", "shop_skip", "darom_like", "darom_skip")

ACTION_GROUP: dict[str, str] = {
    **dict.fromkeys(
        ("shop_heart", "shop_skip", "shop_unheart", "shop_wardrobe", "shop_search", "shop_out"),
        "Shop",
    ),
    **dict.fromkeys(
        (
            "darom_like",
            "darom_skip",
            "darom_unlike",
            "item_upload",
            "deal_request",
            "deal_accept",
            "chat",
        ),
        "Даром",
    ),
    **dict.fromkeys(("wardrobe_add", "look_create", "tryon"), "Гардероб и образы"),
}

#: Что значит каждое действие — словами, прямо в выгрузках (владелец 12.10: второй аналитик путал
#: смысл цифр). Источник правды подписей — здесь.
ACTION_WHAT: dict[str, str] = {
    "shop_heart": "Свайп вправо или сердечко на товаре в ленте Shop: товар ушёл в сохранённое.",
    "shop_skip": "Свайп влево в ленте Shop: товар пропущен.",
    "shop_unheart": "Сердечко снято (в ленте или в Избранном): товар убран из сохранённого.",
    "shop_wardrobe": "Товар Shop добавлен в свой гардероб («В шкаф»).",
    "shop_search": "Поисковый запрос в ленте Shop.",
    "shop_out": "Нажатие «В магазин»: открылся сайт магазина по партнёрской ссылке. Покупка и "
    "её факт на сайте магазина, у нас их нет. Время — до суток (UTC).",
    "darom_like": "Сердечко на вещи в ленте Даром: закладка, баллы не замораживаются. Журнал "
    "решений колоды (item_interactions, 90 дней).",
    "darom_skip": "Свайп влево в Даром. Журнал решений колоды (item_interactions, 90 дней), а не "
    "таблица swipe_lefts, которая на проде живёт 3 дня.",
    "darom_unlike": "Сердечко на вещи Даром снято (в Избранном).",
    "item_upload": "Вещь выложена в Даром (любой итог модерации).",
    "deal_request": "«Хочу забрать»: заявка на вещь Даром.",
    "deal_accept": "Отдающая приняла заявку (здесь замораживаются баллы получателя).",
    "chat": "Сообщение в чате сделки Даром.",
    "wardrobe_add": "Вещь добавлена в свой гардероб (своё фото, из Shop или из Даром).",
    "look_create": "Собран и сохранён свой образ в гардеробе (образы дня от автоподбора не "
    "считаются).",
    "tryon": "Списана примерка (вещь, товар или целый образ): фото отправлено в примерку. "
    "Неудачные возвращаются отдельной строкой, см. воронку примерки.",
}


def counted_where(*, with_seed: bool = False, alias: str = "u") -> str:
    """Предикат «человек в счёте» на таблице `users` под псевдонимом `alias`."""
    phones = ", ".join(f"'{p}'" for p in TEAM_PHONES)
    cond = f"{alias}.phone NOT LIKE 'admin:%' AND {alias}.phone NOT IN ({phones})"
    return cond if with_seed else f"{cond} AND {alias}.is_seed = false"


def today_sql() -> str:
    """Сегодняшний московский день (SQL, тип date)."""
    return f"(now() AT TIME ZONE '{TZ}')::date"


def day_start_sql(days_back: int) -> str:
    """Начало московского дня «сегодня − `days_back`» как момент времени (SQL, timestamptz).

    Нижняя граница выборки для каждого источника: без неё CTE с действиями материализовал бы
    все таблицы целиком (`item_interactions` — будущая крупнейшая таблица проекта)."""
    return f"(({today_sql()} - {int(days_back)})::timestamp AT TIME ZONE '{TZ}')"


def raw_union_sql(*, since: str | None = None) -> str:
    """Все действия всех аккаунтов: колонки `kind`, `uid`, `at`; `since` — SQL-выражение нижней
    границы времени (или без границы). Кого считать, здесь НЕ решается — см. `actions_sql`."""
    cond = f" WHERE t.at >= {since}" if since else ""
    return " UNION ALL ".join(
        f"SELECT '{key}' AS kind, t.uid, t.at FROM ({sql}) AS t(uid, at){cond}"
        for key, _label, sql in ACTIONS
    )


def actions_sql(*, with_seed: bool = False, since: str) -> str:
    """Действия людей «в счёте» не раньше `since`: колонки `kind`, `uid`, `at`, `day` (МСК)."""
    return (
        f"SELECT r.kind, r.uid, r.at, (r.at AT TIME ZONE '{TZ}')::date AS day "
        f"FROM ({raw_union_sql(since=since)}) AS r JOIN users u ON u.id = r.uid "
        f"WHERE {counted_where(with_seed=with_seed)}"
    )


def in_window_sql(days: int, *, col: str = "day") -> str:
    """Условие «московский день `col` — в скользящем окне из `days` дней, включая сегодня»."""
    return f"{col} >= {today_sql()} - {max(int(days), 1) - 1}"


def active_by_day_sql(*, days: int, with_seed: bool = False) -> str:
    """Ряд за `days` московских дней по сегодня: `day`, `dau`, `wau` (D−6…D), `mau` (D−29…D),
    `actions` (строк-действий за день). Тот же текст исполняет `liveness_dump.py`."""
    days = max(int(days), 1)
    acts = actions_sql(with_seed=with_seed, since=day_start_sql(days - 1 + MAU_DAYS - 1))
    return (
        f"WITH a AS ({acts}), "
        f"d AS (SELECT {today_sql()} - i AS day FROM generate_series(0, {days - 1}) AS i) "
        "SELECT d.day, "
        "(SELECT count(DISTINCT a.uid) FROM a WHERE a.day = d.day) AS dau, "
        f"(SELECT count(DISTINCT a.uid) FROM a WHERE a.day BETWEEN d.day - {WAU_DAYS - 1} "
        "AND d.day) AS wau, "
        f"(SELECT count(DISTINCT a.uid) FROM a WHERE a.day BETWEEN d.day - {MAU_DAYS - 1} "
        "AND d.day) AS mau, "
        "(SELECT count(*) FROM a WHERE a.day = d.day) AS actions "
        "FROM d ORDER BY d.day"
    )


def active_users_sql(*, days: int, with_seed: bool = False) -> str:
    """Сколько людей сделали хоть одно действие за `days` московских дней, включая сегодня."""
    days = max(int(days), 1)
    acts = actions_sql(with_seed=with_seed, since=day_start_sql(days - 1))
    window = in_window_sql(days, col="a.day")
    return f"SELECT count(DISTINCT a.uid) FROM ({acts}) AS a WHERE {window}"


@dataclass(frozen=True)
class ActiveDay:
    day: date
    dau: int
    wau: int
    mau: int
    actions: int


async def active_by_day(
    session: AsyncSession, *, days: int, with_seed: bool = False
) -> list[ActiveDay]:
    """Ряд активных по дням (см. `active_by_day_sql`); последний элемент — сегодня."""
    rows = (await session.execute(text(active_by_day_sql(days=days, with_seed=with_seed)))).all()
    return [
        ActiveDay(day=r.day, dau=int(r.dau), wau=int(r.wau), mau=int(r.mau), actions=int(r.actions))
        for r in rows
    ]


async def active_users(session: AsyncSession, *, days: int, with_seed: bool = False) -> int:
    """Активные за скользящее окно из `days` московских дней (7 — WAU, 30 — MAU)."""
    v = await session.scalar(text(active_users_sql(days=days, with_seed=with_seed)))
    return int(v or 0)
