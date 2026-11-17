# ruff: noqa: S608 — SQL собирается из констант модуля (источники, номера, окна) и демо-номера из
# env, который проходит строгую проверку формата до вставки (`_phone_literal`); ввода извне нет.
"""Активные люди — ОДНО определение на CRM, скрипты и отчёты (D-183, §3 спеки аналитики v2).

До 12.10 «активный» считался в трёх местах тремя способами (tester 12.10, HIGH №1). Теперь
источник один — этот модуль, а CRM (`api/admin_analytics.py`), `money` и скрипты берут отсюда и
список действий, и кого считать, и окна. Тест сверки — `tests/test_analytics_v2.py`.

ДЕЙСТВИЕ — строка в операционной таблице с настоящим `user_id` (`ACTIONS`): решение в ленте
магазинов, сердечко, уход в магазин, поиск, вещь в гардероб, свой образ, примерка. НЕ действие:
показы экранов, заходы, пуши и плашки, автоподбор образа дня (`looks.daily_on`). Клиентские
события сюда не входят: это показы и нажатия, не действия. Действия Даром (сердечки, заявки,
сделки, чат) ушли вместе с его таблицами 25.10 — ряды до этой даты пересчитываются без них.

КОГО СЧИТАЕМ — `counted_where` (шаг 3а, одно правило на все ручки CRM, `money` и скрипты): без
учёток CRM (`admin:%`, D-138), без модераторов (решение владельца 12.10: «модераторы
пользователями не считаются нигде»), без номеров команды (`TEAM_PHONES`) и без демо-аккаунта ревью
сторов (`DEMO_LOGIN_PHONE`). Удалённые аккаунты:
их прошлые действия в счёте остаются (день, когда человек был активен, не перестаёт им быть);
там, где считаются «все люди сейчас», вызывающий добавляет `deleted_at IS NULL` сам. ORM-ручкам —
`counted_user_ids()` (тот же текст подзапросом), а не своя копия условия.

ОКНА — день по Москве. «За 7 дней» и «за 30 дней» — СКОЛЬЗЯЩИЕ 7 и 30 московских дней, включая
сегодняшний (D−6…D и D−29…D), а не 7×24 часа от «сейчас» и не ISO-неделя/календарный месяц.

SQL здесь — строки из констант модуля (ввода извне нет; единственное значение из env, номер
демо-аккаунта, вставляется только после проверки формата): так один и тот же текст исполняют и
CRM, и скрипты в терминале контейнера, где ORM-моделей рядом может не быть.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache

from sqlalchemy import Integer, column, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import TextualSelect

from app.core.config import get_settings

_log = logging.getLogger(__name__)

TZ = "Europe/Moscow"
#: Свои аккаунты команды: из «людей» выбрасываются везде (CRM, liveness, трекшн, воронки).
#: Раньше жили копиями в трёх скриптах и ни одной — в CRM.
TEAM_PHONES: tuple[str, ...] = ("+79179187957", "+79656086813")
#: Окна «за 7 дней» и «за 30 дней» в московских днях, включая сегодняшний.
WAU_DAYS = 7
MAU_DAYS = 30

#: Действия: (ключ, подпись, SQL с колонками uid, at). Порядок — как в отчётах.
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
    # ── SWAP 2.0 (SPEC-0-1, 1.4; 16.11.2026) ───────────────────────────────────────────────
    # Действия нового ядра. Открытие «Сегодня» сюда не входит: это показ, а не решение человека.
    # Примерка по тарифу или бесплатному лимиту не пишет `tryon_credits` (кошелёк D-55), поэтому
    # считается отдельной строкой по журналу расхода; покупные (`funding='d55'`) остаются выше.
    (
        "tryon_plan",
        "Примерка по тарифу",
        "SELECT user_id, created_at FROM feature_usage "
        "WHERE feature IN ('tryon_look', 'tryon_feed') "
        "AND funding IN ('budget', 'free', 'incl') AND user_id IS NOT NULL",
    ),
    (
        "stylist_ask",
        "Нить: свой вопрос",
        "SELECT user_id, created_at FROM stylist_messages WHERE author_kind = 'user' "
        "AND coalesce(payload->>'auto', '') = ''",
    ),
    (
        "look_reaction",
        "Реакция на образ",
        "SELECT user_id, reacted_at FROM looks WHERE reacted_at IS NOT NULL",
    ),
    (
        "mood_build",
        "Мудборд собран",
        "SELECT user_id, created_at FROM mood_builds WHERE status = 'done'",
    ),
)
#: Свайпы (решение по карточке): для отчётов «сколько свайпают».
SWIPE_KEYS: tuple[str, ...] = ("shop_heart", "shop_skip")

ACTION_GROUP: dict[str, str] = {
    **dict.fromkeys(
        ("shop_heart", "shop_skip", "shop_unheart", "shop_wardrobe", "shop_search", "shop_out"),
        "Shop",
    ),
    **dict.fromkeys(("wardrobe_add", "look_create", "tryon"), "Гардероб и образы"),
    **dict.fromkeys(("tryon_plan", "stylist_ask", "look_reaction", "mood_build"), "SWAP 2.0"),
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
    "wardrobe_add": "Вещь добавлена в свой гардероб (своё фото или из Shop).",
    "look_create": "Собран и сохранён свой образ в гардеробе (образы дня от автоподбора не "
    "считаются).",
    "tryon": "Списана примерка (товар или целый образ): фото отправлено в примерку. "
    "Неудачные возвращаются отдельной строкой, см. воронку примерки.",
    "tryon_plan": "Примерка товара или образа за счёт тарифа или бесплатного лимита (без списания "
    "из кошелька примерок). Состав действий расширен 16.11.2026: ряды до этой даты ниже.",
    "stylist_ask": "Человек сам написал Нити: вопрос текстом, фото или быстрый вопрос. Ответы "
    "Нити и её сообщения на входе не считаются.",
    "look_reaction": "Реакция на образ: «нравится» или «не очень» на «Сегодня», во входе, в Нити.",
    "mood_build": "Коллаж мудборда собран (сборка дошла до готового коллажа).",
}


#: Номер, который можно вставить в SQL литералом: только `+` в начале и 6–15 цифр (ASCII).
_PHONE_LITERAL = re.compile(r"\+?[0-9]{6,15}")


@lru_cache(maxsize=8)
def _phone_literal(raw: str) -> str | None:
    """`raw`, если он годится в литерал SQL, иначе None. Кэш — чтобы предупреждение о негодном
    номере ушло в лог один раз, а не на каждый запрос CRM."""
    if _PHONE_LITERAL.fullmatch(raw):
        return raw
    # Сам номер в лог не пишем: это всё-таки номер телефона.
    _log.warning(
        "activity: DEMO_LOGIN_PHONE не похож на номер (+ и 6–15 цифр) — демо-аккаунт не исключён "
        "из счёта людей"
    )
    return None


def excluded_phones() -> tuple[str, ...]:
    """Номера вне счёта: команда и демо-аккаунт ревью сторов (`DEMO_LOGIN_PHONE`, если задан).

    Демо-номер приходит из env и уходит в SQL литералом (текст исполняют и скрипты, без
    параметров), поэтому сначала строгая проверка формата: негодный не вставляется. Скриптам —
    для строки «сколько вычтено»; сам предикат — `counted_where`."""
    demo = get_settings().demo_login_phone
    literal = _phone_literal(demo) if demo else None
    return (*TEAM_PHONES, literal) if literal and literal not in TEAM_PHONES else TEAM_PHONES


def counted_where(*, alias: str = "u") -> str:
    """Предикат «человек в счёте» на таблице `users` под псевдонимом `alias` (D-183, шаг 3а).

    Вне счёта: учётки CRM, модераторы, номера команды и демо-аккаунт. Удалённых НЕ выбрасывает:
    их прошлые действия — действия живых тогда людей."""
    phones = ", ".join(f"'{p}'" for p in excluded_phones())
    return (
        f"{alias}.phone NOT LIKE 'admin:%' AND {alias}.is_moderator = false "
        f"AND {alias}.phone NOT IN ({phones})"
    )


def counted_ids_sql() -> str:
    """id людей в счёте (колонка `id`)."""
    return f"SELECT u.id FROM users u WHERE {counted_where()}"


def counted_user_ids() -> TextualSelect:
    """`counted_where` подзапросом для ORM: `User.id.in_(activity.counted_user_ids())`.

    Ручки CRM на ORM берут его, а не пишут своё условие на `admin:` / модераторов: свои копии и
    разъехались до шага 3а (блок «Люди», «Платные», «Окупаемость», `money`)."""
    return text(counted_ids_sql()).columns(column("id", Integer))


def today_sql() -> str:
    """Сегодняшний московский день (SQL, тип date)."""
    return f"(now() AT TIME ZONE '{TZ}')::date"


def day_start_sql(days_back: int) -> str:
    """Начало московского дня «сегодня − `days_back`» как момент времени (SQL, timestamptz).

    Нижняя граница выборки для каждого источника: без неё CTE с действиями материализовал бы
    все таблицы целиком (`item_interactions` — будущая крупнейшая таблица проекта)."""
    return f"(({today_sql()} - {int(days_back)})::timestamp AT TIME ZONE '{TZ}')"


def _pick(kinds: Iterable[str] | None) -> list[tuple[str, str, str]]:
    """Виды действий по ключам (все — если `kinds` не задан). Незнакомый ключ — ошибка, а не
    тихий ноль в отчёте."""
    if kinds is None:
        return list(ACTIONS)
    by_key = {key: (key, label, sql) for key, label, sql in ACTIONS}
    wanted = list(kinds)
    unknown = [k for k in wanted if k not in by_key]
    if unknown:
        raise ValueError(f"нет таких действий: {unknown}")
    return [by_key[k] for k in wanted]


def raw_union_sql(*, since: str | None = None, kinds: Iterable[str] | None = None) -> str:
    """Все действия всех аккаунтов: колонки `kind`, `uid`, `at`; `since` — SQL-выражение нижней
    границы времени (или без границы); `kinds` — только эти виды (по умолчанию все). Кого
    считать, здесь НЕ решается — см. `actions_sql`."""
    cond = f" WHERE t.at >= {since}" if since else ""
    return " UNION ALL ".join(
        f"SELECT '{key}' AS kind, t.uid, t.at FROM ({sql}) AS t(uid, at){cond}"
        for key, _label, sql in _pick(kinds)
    )


def actions_sql(*, since: str, kinds: Iterable[str] | None = None) -> str:
    """Действия людей «в счёте» не раньше `since`: колонки `kind`, `uid`, `at`, `day` (МСК)."""
    return (
        f"SELECT r.kind, r.uid, r.at, (r.at AT TIME ZONE '{TZ}')::date AS day "
        f"FROM ({raw_union_sql(since=since, kinds=kinds)}) AS r JOIN users u ON u.id = r.uid "
        f"WHERE {counted_where()}"
    )


def in_window_sql(days: int, *, col: str = "day") -> str:
    """Условие «московский день `col` — в скользящем окне из `days` дней, включая сегодня»."""
    return f"{col} >= {today_sql()} - {max(int(days), 1) - 1}"


def active_by_day_sql(*, days: int) -> str:
    """Ряд за `days` московских дней по сегодня: `day`, `dau`, `wau` (D−6…D), `mau` (D−29…D),
    `actions` (строк-действий за день). Тот же текст исполняет `liveness_dump.py`."""
    days = max(int(days), 1)
    acts = actions_sql(since=day_start_sql(days - 1 + MAU_DAYS - 1))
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


def active_ids_sql(*, days: int) -> str:
    """id людей (колонка `uid`, без повторов), сделавших хоть одно действие за `days` московских
    дней, включая сегодня."""
    days = max(int(days), 1)
    acts = actions_sql(since=day_start_sql(days - 1))
    window = in_window_sql(days, col="a.day")
    return f"SELECT DISTINCT a.uid FROM ({acts}) AS a WHERE {window}"


def active_user_ids(*, days: int) -> TextualSelect:
    """`active_ids_sql` для ORM: подзапрос с колонкой `uid` (джойн или `in_`)."""
    return text(active_ids_sql(days=days)).columns(column("uid", Integer))


def active_users_sql(*, days: int) -> str:
    """Сколько людей сделали хоть одно действие за `days` московских дней, включая сегодня."""
    return f"SELECT count(*) FROM ({active_ids_sql(days=days)}) AS x"


def active_between_sql() -> str:
    """Сколько людей сделали хоть одно действие в полуинтервале [`:start`, `:end`) — моменты
    приходят параметрами запроса. Для окон, которые не «N дней по сегодня»: календарный месяц
    раздела «Деньги» (`money_monthly`) — те же действия и те же люди, другое окно."""
    acts = actions_sql(since=":start")
    return f"SELECT count(DISTINCT a.uid) FROM ({acts}) AS a WHERE a.at < :end"


def counts_by_kind_sql(*, days: int, kinds: Iterable[str]) -> str:
    """Сколько строк-действий каждого вида из `kinds` у людей в счёте за `days` московских дней,
    включая сегодня: колонки `kind`, `n`. Источник вида — `ACTIONS`, копий SQL в ручках нет."""
    days = max(int(days), 1)
    acts = actions_sql(since=day_start_sql(days - 1), kinds=kinds)
    return f"SELECT a.kind, count(*) AS n FROM ({acts}) AS a GROUP BY a.kind"


@dataclass(frozen=True)
class ActiveDay:
    day: date
    dau: int
    wau: int
    mau: int
    actions: int


async def active_by_day(session: AsyncSession, *, days: int) -> list[ActiveDay]:
    """Ряд активных по дням (см. `active_by_day_sql`); последний элемент — сегодня."""
    rows = (await session.execute(text(active_by_day_sql(days=days)))).all()
    return [
        ActiveDay(day=r.day, dau=int(r.dau), wau=int(r.wau), mau=int(r.mau), actions=int(r.actions))
        for r in rows
    ]


async def active_users(session: AsyncSession, *, days: int) -> int:
    """Активные за скользящее окно из `days` московских дней (7 — WAU, 30 — MAU)."""
    v = await session.scalar(text(active_users_sql(days=days)))
    return int(v or 0)


async def active_users_between(session: AsyncSession, start: datetime, end: datetime) -> int:
    """Активные в [`start`, `end`) — моменты с часовым поясом (см. `active_between_sql`)."""
    sql = text(active_between_sql())
    v = await session.scalar(sql, {"start": start, "end": end})
    return int(v or 0)


async def counts_by_kind(
    session: AsyncSession, *, days: int, kinds: Iterable[str]
) -> dict[str, int]:
    """{вид: строк-действий} за окно (см. `counts_by_kind_sql`); вид без строк — 0."""
    wanted = list(kinds)
    sql = counts_by_kind_sql(days=days, kinds=wanted)
    got = {r.kind: int(r.n) for r in (await session.execute(text(sql))).all()}
    return {k: got.get(k, 0) for k in wanted}
