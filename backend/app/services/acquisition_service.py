"""Атрибуция регистраций к рекламе (owner 2026-08-12): клики лендинга ↔ новые юзеры.

Цепочка: лендинг шлёт POST /analytics/acquisition при каждом клике «скачать» (и приземлении
QR на /get) с UTM-метками → клик ложится в acquisition_clicks с ХЭШЕМ IP → при создании юзера
`match_registration` ищет последний клик с тем же IP за 72 часа и штампует UTM в `User.acq_*`.

Почему только IP, без user-agent: клик по QR буклета происходит в браузере телефона (Safari/
Chrome UA), а регистрация — из приложения (okhttp/CFNetwork UA). UA никогда не совпадёт, а IP
в типовом сценарии (тот же Wi-Fi / тот же оператор в течение часов) — совпадает. Плата —
ложные матчи на CGNAT; для альфы в одной Казани принято как «примерная атрибуция».

Матчинг никогда не роняет вход: любая ошибка здесь глотается с warning — аналитика не повод
сломать регистрацию.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, desc, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.acquisition_click import AcquisitionClick, AcquisitionDaily
from app.models.user import User

_log = logging.getLogger("swap.acquisition")

MATCH_WINDOW = timedelta(hours=72)
# Чистка: окно матчинга 72ч, дальше строки — накопление псевдонимизированных ПД без цели.
# Срок живёт ТОЛЬКО в настройках (`acquisition_clicks_retention_days`, P5.1): прежняя константа
# `RETENTION_DAYS = 7` рядом с ними никем не читалась, а комментарий обещал «фолбэк для вызовов
# без настроек», которого не существовало - два числа в одном файле разъехались бы молча
# (код-ревью 2026-09-07, L-3).
#
# Известные имена параметра клик-идентификатора (P2.1 / BA A1-FR-01). Незнакомое имя не
# записывается вовсе - вместе со значением: пара «значение + вид» без вида бесполезна, а
# доверять произвольному имени от лендинга нельзя (это ключ, по которому потом пойдёт выгрузка
# в кабинет площадки).
CLICK_ID_KINDS = frozenset({"yclid", "gclid", "vk_clickid"})
# Потолки ПУБЛИЧНЫЕ и живут в одном месте на весь проект: их читают и клик
# (`record_click`), и заявка самовывоза (`schemas/pickup.py`). Пока числа стояли в двух файлах,
# расхождение на единицу означало бы, что одна и та же метка одного визита обрезана по-разному в
# двух таблицах - и связка «клик → лид» по ней не сходится (код-ревью 2026-09-07, L-2).
# Значения совпадают с `String(...)` в моделях: 64 у меток, 128 у фразы и клик-идентификатора,
# 16 у имени параметра (BA A1-FR-02; 128/16 - допущение, точных максимумов в справочниках нет).
UTM_LIMIT = 64
TERM_LIMIT = 128
CLICK_ID_LIMIT = 128
KIND_LIMIT = 16


def ip_hash(ip: str) -> str:
    """HMAC-SHA256(секрет, ip) — НЕ голый sha256 (P2.7, legal-гейт §2.1).

    Пространство IPv4 - 2^32 значений: перебор голого хэша делается за минуты на бытовой
    видеокарте, то есть «псевдонимизация» без ключа была только на бумаге. Секрет живёт в
    окружении (`ACQUISITION_IP_HMAC_SECRET`), не в БД, поэтому дамп таблицы сам по себе IP не
    выдаёт.

    ⚠️ Цена: клики, записанные до выката (и до любой ротации секрета), перестают матчиться -
    72 часа слепоты, ровно окно матчинга. Это ожидаемое поведение, а не инцидент.
    """
    key = get_settings().acquisition_ip_hmac_secret.encode()
    return hmac.new(key, ip.encode(), hashlib.sha256).hexdigest()


def clip(v: str | None, limit: int = UTM_LIMIT) -> str | None:
    v = (v or "").strip()
    return v[:limit] or None


def normalize_click_id(click_id: str | None, kind: str | None) -> tuple[str | None, str | None]:
    """Клик-идентификатор как НЕДЕЛИМАЯ пара «значение + вид» (код-ревью 2026-09-07, L-2).

    Половина пары бесполезна в обе стороны: `click_id` без имени параметра некуда выгружать (мы
    не знаем, чей это идентификатор), а имя без значения - строка, по которой в отчёте видно
    площадку, которой не было. Раньше инвариант держался в двух местах и в обоих был неполным:
    `record_click` обнулял пару только при незнакомом имени (значение без имени затирал, а имя
    без значения писал), а валидатор заявки самовывоза - только в одну сторону (`click_id` без
    вида). Теперь это одна функция на оба контура.

    Возвращает пару целиком или (None, None). Обрезка и приведение имени к нижнему регистру
    здесь же: сравнение с allowlist'ом обязано быть одним и тем же в обоих вызовах.
    """
    value = clip(click_id, CLICK_ID_LIMIT)
    name = (clip(kind, KIND_LIMIT) or "").lower() or None
    if value is None or name is None or name not in CLICK_ID_KINDS:
        return None, None
    return value, name


@dataclass(frozen=True)
class UtmMarks:
    """Метки визита, приложенные лендингом к действию (P2.4).

    Живёт здесь, а не в схеме заявки: набор полей и их лимиты обязаны быть ОДНИ на все места,
    куда лендинг кладёт содержимое `swap.utm`, иначе клик и лид разъедутся по одному и тому же
    визиту - ровно та поломка, из-за которой Директ выпал из отчёта (§0).
    """

    utm_source: str | None = None
    utm_medium: str | None = None
    utm_campaign: str | None = None
    utm_content: str | None = None
    utm_term: str | None = None
    click_id: str | None = None
    click_id_kind: str | None = None

    def as_columns(self) -> dict[str, str | None]:
        return {
            "utm_source": self.utm_source,
            "utm_medium": self.utm_medium,
            "utm_campaign": self.utm_campaign,
            "utm_content": self.utm_content,
            "utm_term": self.utm_term,
            "click_id": self.click_id,
            "click_id_kind": self.click_id_kind,
        }


async def record_click(
    sm: async_sessionmaker[AsyncSession],
    *,
    ip: str,
    utm_source: str | None,
    utm_medium: str | None,
    utm_campaign: str | None,
    utm_content: str | None,
    platform: str | None,
    utm_term: str | None = None,
    click_id: str | None = None,
    click_id_kind: str | None = None,
) -> None:
    # Незнакомое имя параметра, значение без имени, имя без значения - дропаем ПАРУ целиком и
    # молча: аналитика не имеет права уронить скачивание, ответ остаётся 204 (G-01).
    value, kind = normalize_click_id(click_id, click_id_kind)
    async with sm() as s, s.begin():
        s.add(
            AcquisitionClick(
                ip_hash=ip_hash(ip),
                utm_source=clip(utm_source),
                utm_medium=clip(utm_medium),
                utm_campaign=clip(utm_campaign),
                utm_content=clip(utm_content),
                utm_term=clip(utm_term, TERM_LIMIT),
                click_id=value,
                click_id_kind=kind,
                platform=clip(platform, 32),
            )
        )


async def match_registration(sm: async_sessionmaker[AsyncSession], user_id: int, ip: str) -> None:
    """Штампует источник в свежесозданного юзера по последнему клику с его IP за 72ч.

    Вызывается ТОЛЬКО для is_new: источник — свойство прихода человека, перезапись при
    повторных входах превратила бы его в «последнюю рекламу, которую он видел».
    """
    try:
        since = datetime.now(UTC) - MATCH_WINDOW
        async with sm() as s, s.begin():
            click = (
                await s.execute(
                    select(AcquisitionClick)
                    .where(
                        AcquisitionClick.ip_hash == ip_hash(ip),
                        AcquisitionClick.created_at >= since,
                    )
                    .order_by(desc(AcquisitionClick.created_at))
                    .limit(1)
                )
            ).scalar_one_or_none()
            if click is None:
                return
            await s.execute(
                update(User)
                .where(User.id == user_id, *unattributed_filter())
                .values(
                    acq_source=click.utm_source,
                    acq_medium=click.utm_medium,
                    acq_campaign=click.utm_campaign,
                    acq_content=click.utm_content,
                    acq_term=click.utm_term,
                )
            )
    except Exception:  # noqa: BLE001 — аналитика не повод сломать вход
        _log.warning("acquisition match failed for user %s", user_id, exc_info=True)


# ── «Штамп ставится один раз» ────────────────────────────────────────────────────────────────
# Инвариант держался на `acq_source IS NULL`, и именно на этом Директ выпадал из отчёта
# (code-fixes.md §0): в кампаниях стоит `utm_campaign=search&utm_content={ad_id}&utm_term=
# {keyword}` БЕЗ `utm_source` и `utm_medium`, поэтому строка с записанной кампанией имела
# `acq_source = NULL` - и одновременно не попадала в разбивку по источникам, и попадала в
# `users_unattributed`. То есть знаменатель был завышен, а Директ выглядел нулём.
#
# Правильный признак - «ВСЕ acq_* пусты» / «хоть одно не пусто». Держим его одной парой
# предикатов на весь проект: у отчёта (`api/admin_analytics.py`) и у штампа критерий обязан
# совпадать буквально, иначе они разойдутся ровно так же, только тише.
def unattributed_filter() -> tuple[Any, ...]:
    """Строка человека, которого мы ещё ни к чему не привязали (все метки пусты)."""
    return (
        User.acq_source.is_(None),
        User.acq_medium.is_(None),
        User.acq_campaign.is_(None),
        User.acq_content.is_(None),
        User.acq_term.is_(None),
    )


def attributed_filter() -> Any:
    """Хоть одна метка не пуста - человек атрибуцирован."""
    return or_(
        User.acq_source.is_not(None),
        User.acq_medium.is_not(None),
        User.acq_campaign.is_not(None),
        User.acq_content.is_not(None),
        User.acq_term.is_not(None),
    )


def _rollup_window(days: int, now: datetime) -> tuple[datetime, datetime]:
    """Границы свёртки: только ЦЕЛЫЕ UTC-сутки, ни одних наполовину (код-ревью 2026-09-07).

    Было `since = now - timedelta(days=days)` - граница посередине суток. Самый старый день окна
    сворачивался частично (сутки в UTC начинаются раньше, чем `since`), а upsert перезаписывал
    им ПОЛНОЕ значение, посчитанное прошлым прогоном. Дальше сырьё удалялось, и заниженное число
    оставалось в бессрочном агрегате навсегда - то есть ошибка не самоисправлялась, а
    консервировалась.

    Верхняя граница - сегодняшняя полночь: текущие сутки ещё идут, и свернуть их сейчас значит
    записать в вечную таблицу заведомо неполное число. Они свернутся следующим прогоном, когда
    закончатся; сырьё к тому моменту живёт ещё `acquisition_clicks_retention_days` суток.

    Нижняя граница - первые сутки, ЦЕЛИКОМ пережившие чистку. `cleanup_clicks` режет по
    `now - retention`, то есть посередине суток `(now - retention).date()`: их сырьё уже неполно,
    и пересчитывать их поздно (свернуты они были сутками раньше, когда были целы). Отсюда «+1
    день»: между «день свёрнут целиком» и «у дня начали удаляться строки» ровно сутки запаса.
    Формально день D сворачивается любым прогоном в интервале [D+1 сутки, D+retention); значит
    ретеншн-джоба может пропустить до retention-1 суток подряд, дольше - день уедет в чистку не
    свёрнутым вовсе.

    `days` при этом остаётся верхним пределом окна (сколько полных суток назад заглядывать), а не
    единственным источником границы: вызывающий не обязан знать про чистку.
    """
    midnight = datetime.combine(now.date(), time.min, tzinfo=UTC)
    cut_day = (now - timedelta(days=get_settings().acquisition_clicks_retention_days)).date()
    intact_from = datetime.combine(cut_day + timedelta(days=1), time.min, tzinfo=UTC)
    return max(midnight - timedelta(days=days), intact_from), midnight


async def rollup_daily(sm: async_sessionmaker[AsyncSession], *, days: int) -> int:
    """P5.1: сложить сырые клики и регистрации в бессрочный агрегат `acquisition_daily`.

    Бежит ДО удаления сырых строк в том же ретеншн-проходе (`workers/retention.py`: rollup, потом
    `cleanup_clicks`) - иначе агрегат окажется пустым ровно за те дни, ради которых он и заведён.
    Пересчитывает окно целиком и upsert'ит по (день × связке меток), поэтому повторный прогон,
    второй инстанс воркера и догоняющий запуск дают одно и то же число, а не удвоенное.

    Окно - только целые сутки, см. `_rollup_window`.

    ПД в таблице нет: ни `ip_hash`, ни `utm_term`, ни `click_id` (см. докстринг модели).
    """
    since, until = _rollup_window(days, datetime.now(UTC))
    if since >= until:
        return 0
    # День — UTC ЯВНО, а не `date(created_at)`: без приведения PostgreSQL режет timestamptz по
    # таймзоне сессии, и одна и та же строка попадала бы в разные дни в зависимости от того,
    # где запущен воркер. Это хранимый агрегат, а не экран, поэтому UTC (отчётный MSK-бакет
    # `admin_analytics` живёт отдельно и на чтении).
    ac, day = AcquisitionClick, func.date(func.timezone("UTC", AcquisitionClick.created_at))
    # coalesce к '' здесь, а не в модели: NULL != NULL под уникальным индексом развалил бы
    # идемпотентность (каждый пересчёт плодил бы новую строку «без меток»).
    keys = (
        func.coalesce(ac.utm_source, ""),
        func.coalesce(ac.utm_medium, ""),
        func.coalesce(ac.utm_campaign, ""),
        func.coalesce(ac.utm_content, ""),
    )
    async with sm() as s, s.begin():
        click_rows = (
            await s.execute(
                select(day, *keys, func.count())
                .where(ac.created_at >= since, ac.created_at < until)
                .group_by(day, *keys)
            )
        ).all()
        uday = func.date(func.timezone("UTC", User.created_at))
        ukeys = (
            func.coalesce(User.acq_source, ""),
            func.coalesce(User.acq_medium, ""),
            func.coalesce(User.acq_campaign, ""),
            func.coalesce(User.acq_content, ""),
        )
        user_rows = (
            await s.execute(
                select(uday, *ukeys, func.count())
                .where(User.created_at >= since, User.created_at < until, attributed_filter())
                .group_by(uday, *ukeys)
            )
        ).all()
        merged: dict[tuple[Any, str, str, str, str], list[int]] = {}
        for d, src, med, camp, cont, n in click_rows:
            merged[(d, src, med, camp, cont)] = [int(n), 0]
        for d, src, med, camp, cont, n in user_rows:
            merged.setdefault((d, src, med, camp, cont), [0, 0])[1] = int(n)
        for (d, src, med, camp, cont), (clicks, users) in merged.items():
            stmt = pg_insert(AcquisitionDaily).values(
                day=d,
                utm_source=src,
                utm_medium=med,
                utm_campaign=camp,
                utm_content=cont,
                clicks=clicks,
                attributed_users=users,
            )
            await s.execute(
                stmt.on_conflict_do_update(
                    index_elements=[
                        AcquisitionDaily.day,
                        AcquisitionDaily.utm_source,
                        AcquisitionDaily.utm_medium,
                        AcquisitionDaily.utm_campaign,
                        AcquisitionDaily.utm_content,
                    ],
                    # GREATEST, а не слепая перезапись: число за прошедшие сутки может только
                    # расти, поэтому меньшее значение при пересчёте означает не «стало меньше», а
                    # «часть сырья уже удалена». Окно выше в такие сутки не заходит, но подъём
                    # `acquisition_clicks_retention_days` (P5.1, В-10) сдвинет его назад по уже
                    # почищенным дням - и без этого гарда бессрочный агрегат затёрло бы огрызком
                    # (код-ревью 2026-09-07). Идемпотентность сохраняется: повтор того же дня
                    # даёт то же число.
                    set_={
                        "clicks": func.greatest(AcquisitionDaily.clicks, stmt.excluded.clicks),
                        "attributed_users": func.greatest(
                            AcquisitionDaily.attributed_users, stmt.excluded.attributed_users
                        ),
                    },
                )
            )
        return len(merged)


async def cleanup_clicks(
    sm: async_sessionmaker[AsyncSession], *, days: int | None = None
) -> int:
    """Физическая чистка кликов старше окна. Возвращает число строк.

    Окно берётся из настроек (`acquisition_clicks_retention_days`, P5.1): срок в коде и срок в
    Политике - одно число, и менять его должно быть можно переменной окружения, а не правкой.
    Чистка остаётся физическим DELETE, а не флагом «скрыто» (legal-гейт §2.2 п. 5).
    """
    window = days if days is not None else get_settings().acquisition_clicks_retention_days
    cutoff = datetime.now(UTC) - timedelta(days=window)
    async with sm() as s, s.begin():
        res = await s.execute(delete(AcquisitionClick).where(AcquisitionClick.created_at < cutoff))
        return int(cast("CursorResult[Any]", res).rowcount or 0)
