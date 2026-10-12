# ruff: noqa: S608 — SQL собирается из констант модуля (источники, номера, окна) и демо-номера из
# env, который проходит строгую проверку формата до вставки (`_phone_literal`); ввода извне нет.
"""Активные люди — ОДНО определение на CRM, скрипты и отчёты (D-183, §3 спеки аналитики v2).

До 12.10 «активный» считался в трёх местах тремя способами (tester 12.10, HIGH №1): CRM брала
сердечки Даром из `favorites` (строки удаляются при снятии сердечка и при заявке — ряд усыхал
задним числом) и смахивания из `swipe_lefts` (на проде 3 дня), не выбрасывала учётки CRM и номера
команды, а «за 7 дней» считала по часам от «сейчас»; `liveness_dump.py` — по-своему; «MAU» на
вкладке «Окупаемость» вообще был «открывали приложение». Теперь источник один — этот модуль, а
CRM (`api/admin_analytics.py`), `scripts/liveness_dump.py` и `scripts/core_users_dump.py` берут
отсюда и список действий, и кого считать, и окна. Тест сверки — `tests/test_analytics_v2.py`.

ДЕЙСТВИЕ — строка в операционной таблице с настоящим `user_id` (`ACTIONS`): решение в любой
ленте, сердечко, уход в магазин, поиск, заявка, принятие и шаги передачи («Я отдала», «Я
забрала»), чат, вещь в Даром, вещь в гардероб, свой образ, примерка. НЕ действие: показы экранов,
заходы, пуши и плашки, автоподбор образа дня (`looks.daily_on`), автозачёт сделки через 72 ч и
решения модератора. Клиентские события сюда не входят: до D-183 у них не было человека, а после —
это показы и нажатия, не действия.

КОГО СЧИТАЕМ — `counted_where` (шаг 3а, одно правило на все ручки CRM, `money` и скрипты): без
учёток CRM (`admin:%`, D-138), без модераторов (решение владельца 12.10: «модераторы
пользователями не считаются нигде»), без номеров команды (`TEAM_PHONES`), без демо-аккаунта ревью
сторов (`DEMO_LOGIN_PHONE`) и без посевных (D-86), если явно не попросили. Удалённые аккаунты:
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
    # Шаги передачи (§3 спеки, шаг 3а). «Я отдала» штампует только сама отдающая
    # (`deal_service.giver_confirm`). А `receiver_confirmed_at` штампует и автозачёт через 72 ч
    # (T6, `settled_by = AUTO`, «для legacy-совместимости», кнопку никто не жал) — поэтому «Я
    # забрала» только у `settled_by = RECEIVER`. Вердикт модератора (`ADMIN`) поле не ставит, но
    # условие отсекает и его. Сделки до D-59 (`settled_by` NULL) не различить — они не считаются.
    (
        "deal_giver_confirm",
        "Даром: «Я отдала»",
        "SELECT giver_id, giver_confirmed_at FROM deals WHERE giver_confirmed_at IS NOT NULL",
    ),
    (
        "deal_receiver_confirm",
        "Даром: «Я забрала»",
        "SELECT receiver_id, receiver_confirmed_at FROM deals "
        "WHERE receiver_confirmed_at IS NOT NULL AND settled_by::text = 'RECEIVER'",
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
            "deal_giver_confirm",
            "deal_receiver_confirm",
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
    "deal_giver_confirm": "Отдающая нажала «Я отдала»: подтвердила передачу вещи.",
    "deal_receiver_confirm": "Получатель нажал «Я забрала». Автозачёт через 72 ч и решение "
    "модератора по спору сюда не входят: это не действие человека.",
    "chat": "Сообщение в чате сделки Даром.",
    "wardrobe_add": "Вещь добавлена в свой гардероб (своё фото, из Shop или из Даром).",
    "look_create": "Собран и сохранён свой образ в гардеробе (образы дня от автоподбора не "
    "считаются).",
    "tryon": "Списана примерка (вещь, товар или целый образ): фото отправлено в примерку. "
    "Неудачные возвращаются отдельной строкой, см. воронку примерки.",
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


def counted_where(*, with_seed: bool = False, alias: str = "u") -> str:
    """Предикат «человек в счёте» на таблице `users` под псевдонимом `alias` (D-183, шаг 3а).

    Вне счёта: учётки CRM, модераторы, номера команды, демо-аккаунт и (без `with_seed`) посевные.
    Удалённых НЕ выбрасывает: их прошлые действия — действия живых тогда людей."""
    phones = ", ".join(f"'{p}'" for p in excluded_phones())
    cond = (
        f"{alias}.phone NOT LIKE 'admin:%' AND {alias}.is_moderator = false "
        f"AND {alias}.phone NOT IN ({phones})"
    )
    return cond if with_seed else f"{cond} AND {alias}.is_seed = false"


def counted_ids_sql(*, with_seed: bool = False) -> str:
    """id людей в счёте (колонка `id`)."""
    return f"SELECT u.id FROM users u WHERE {counted_where(with_seed=with_seed)}"


def counted_user_ids(*, with_seed: bool = False) -> TextualSelect:
    """`counted_where` подзапросом для ORM: `User.id.in_(activity.counted_user_ids())`.

    Ручки CRM на ORM берут его, а не пишут своё условие на `is_seed` / `admin:` / модераторов:
    свои копии и разъехались до шага 3а (блок «Люди», «Платные», «Окупаемость», `money`)."""
    return text(counted_ids_sql(with_seed=with_seed)).columns(column("id", Integer))


def seed_user_ids() -> TextualSelect:
    """id посевных аккаунтов (D-86) — для экранов-разборов, где вопрос не «кого считаем», а
    «не забивать список посевом» (образы дня в CRM)."""
    return text("SELECT u.id FROM users u WHERE u.is_seed = true").columns(column("id", Integer))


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


def actions_sql(*, with_seed: bool = False, since: str, kinds: Iterable[str] | None = None) -> str:
    """Действия людей «в счёте» не раньше `since`: колонки `kind`, `uid`, `at`, `day` (МСК)."""
    return (
        f"SELECT r.kind, r.uid, r.at, (r.at AT TIME ZONE '{TZ}')::date AS day "
        f"FROM ({raw_union_sql(since=since, kinds=kinds)}) AS r JOIN users u ON u.id = r.uid "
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


def active_ids_sql(*, days: int, with_seed: bool = False) -> str:
    """id людей (колонка `uid`, без повторов), сделавших хоть одно действие за `days` московских
    дней, включая сегодня."""
    days = max(int(days), 1)
    acts = actions_sql(with_seed=with_seed, since=day_start_sql(days - 1))
    window = in_window_sql(days, col="a.day")
    return f"SELECT DISTINCT a.uid FROM ({acts}) AS a WHERE {window}"


def active_user_ids(*, days: int, with_seed: bool = False) -> TextualSelect:
    """`active_ids_sql` для ORM: подзапрос с колонкой `uid` (джойн или `in_`)."""
    return text(active_ids_sql(days=days, with_seed=with_seed)).columns(column("uid", Integer))


def active_users_sql(*, days: int, with_seed: bool = False) -> str:
    """Сколько людей сделали хоть одно действие за `days` московских дней, включая сегодня."""
    return f"SELECT count(*) FROM ({active_ids_sql(days=days, with_seed=with_seed)}) AS x"


def active_between_sql(*, with_seed: bool = False) -> str:
    """Сколько людей сделали хоть одно действие в полуинтервале [`:start`, `:end`) — моменты
    приходят параметрами запроса. Для окон, которые не «N дней по сегодня»: календарный месяц
    раздела «Деньги» (`money_monthly`) — те же действия и те же люди, другое окно."""
    acts = actions_sql(with_seed=with_seed, since=":start")
    return f"SELECT count(DISTINCT a.uid) FROM ({acts}) AS a WHERE a.at < :end"


def counts_by_kind_sql(*, days: int, kinds: Iterable[str], with_seed: bool = False) -> str:
    """Сколько строк-действий каждого вида из `kinds` у людей в счёте за `days` московских дней,
    включая сегодня: колонки `kind`, `n`. Источник вида — `ACTIONS`, копий SQL в ручках нет."""
    days = max(int(days), 1)
    acts = actions_sql(with_seed=with_seed, since=day_start_sql(days - 1), kinds=kinds)
    return f"SELECT a.kind, count(*) AS n FROM ({acts}) AS a GROUP BY a.kind"


def deal_steps_sql(*, days: int, with_seed: bool = False) -> str:
    """Сделки Даром за `days` московских дней, включая сегодня: `requested` (заявки),
    `accepted` (приняты), `completed` (переданы любым путём, включая автозачёт и решение
    модератора — это итог сделки, а не действие человека).

    Сделка в счёте, только если ОБЕ стороны в счёте (то же правило, что у сделок в
    `money.report`): иначе посевная вещь, которую попросил живой человек, попадала бы в «заявки»
    и не попадала бы в «приняты», и ряд показывал бы отвал, которого нет."""
    since = day_start_sql(max(int(days), 1) - 1)
    giver = counted_where(with_seed=with_seed, alias="g")
    receiver = counted_where(with_seed=with_seed, alias="r")
    # До D-59 у закрытых сделок нет `settled_at` — для них момент передачи «Я забрала».
    done_at = "coalesce(d.settled_at, d.receiver_confirmed_at)"
    return (
        f"SELECT count(*) FILTER (WHERE d.created_at >= {since}) AS requested, "
        f"count(*) FILTER (WHERE d.accepted_at >= {since}) AS accepted, "
        f"count(*) FILTER (WHERE d.status::text = 'COMPLETED' AND {done_at} >= {since}) "
        "AS completed "
        "FROM deals d JOIN users g ON g.id = d.giver_id JOIN users r ON r.id = d.receiver_id "
        f"WHERE {giver} AND {receiver}"
    )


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


async def active_users_between(
    session: AsyncSession, start: datetime, end: datetime, *, with_seed: bool = False
) -> int:
    """Активные в [`start`, `end`) — моменты с часовым поясом (см. `active_between_sql`)."""
    sql = text(active_between_sql(with_seed=with_seed))
    v = await session.scalar(sql, {"start": start, "end": end})
    return int(v or 0)


async def counts_by_kind(
    session: AsyncSession, *, days: int, kinds: Iterable[str], with_seed: bool = False
) -> dict[str, int]:
    """{вид: строк-действий} за окно (см. `counts_by_kind_sql`); вид без строк — 0."""
    wanted = list(kinds)
    sql = counts_by_kind_sql(days=days, kinds=wanted, with_seed=with_seed)
    got = {r.kind: int(r.n) for r in (await session.execute(text(sql))).all()}
    return {k: got.get(k, 0) for k in wanted}


@dataclass(frozen=True)
class DealSteps:
    requested: int
    accepted: int
    completed: int


async def deal_steps(session: AsyncSession, *, days: int, with_seed: bool = False) -> DealSteps:
    """Сделки Даром за окно (см. `deal_steps_sql`)."""
    r = (await session.execute(text(deal_steps_sql(days=days, with_seed=with_seed)))).one()
    return DealSteps(
        requested=int(r.requested or 0),
        accepted=int(r.accepted or 0),
        completed=int(r.completed or 0),
    )
