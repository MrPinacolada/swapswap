"""Liquidity-funnel analytics (D-34). First-party events: no raw user_id, no PD in props
(enforced here, fail-loud). City-level geo is allowed. The 72h-liquidity cohort is computed by
SQL over the production tables (see `liquidity_cohort_sql`), not from this stream.

`emit()` inserts one row into the CALLER's transaction — the event is committed iff the
business action commits (no phantom events from a rolled-back swipe/deal).

D-183 (аналитика v2, амендмент D-34/D-60/D-125): строка может нести ЧЕЛОВЕКА — псевдоним
`actor_id` = HMAC(`ANALYTICS_ACTOR_KEY`, user_id). Считает его только сервер (`emit(actor=…)`),
от клиента он не принимается и наружу не уходит: ни в ответы API, ни в JWT, ни в логи, ни в
выдачу CRM, ни в AppMetrica / Метрику / Admitad. В строке с человеком нет `session_id`, а из
props вырезаны `product_id` и `store_id` (security 12.10): иначе строка сводилась бы к уходу в
магазин (`shop_out_clicks`) одним джойном. Без обоих ключей (`ANALYTICS_ACTOR_KEY`, `SUBID_KEY`)
всё работает ровно как до D-183.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.analytics_event import AnalyticsEvent
from app.models.user import User, is_admin_phone
from app.schemas.shop import SHOP_OUT_ENTRIES
from app.services import activity, push_copy

# Keys that would make an event ПД — forbidden in props (152-ФЗ «обезличенном виде», Цель-6).
_FORBIDDEN_PROP_KEYS = frozenset(
    {
        "phone",
        "name",
        "lat",
        "lon",
        "avatar_url",
        "text",
        "email",
        "district",
        "user_id",
        # SWAP 2.0 (волна 0, §3.6; legal + security 19.10): мерки, дата рождения и знаки — ПД,
        # в аналитику не уходят никогда, и держаться это должно не на дисциплине схем событий.
        "birth_day",
        "birth_month",
        "birth_year",
        "height_cm",
        "size_top",
        "size_bottom",
        "size_shoe",
        "sun_sign",
        "venus_sign",
        # Тип фигуры — физическая характеристика, как рост и размеры (security L-4, 19.10).
        "figure",
    }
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
    "birth",  # SWAP 2.0: дата рождения под любым именем (`birthday`, `dob_birth`…)
)
# Легитимные ключи, случайно попадающие под подстроки: geo_pd — булев флаг согласия (не гео),
# platform — android/ios (ловится подстрокой «lat»: p-lat-form).
_PROP_KEY_EXCEPTIONS = frozenset({"geo_pd", "platform"})


def _prop_key_forbidden(key: str) -> bool:
    k = key.lower()
    if k in _PROP_KEY_EXCEPTIONS:
        return False
    return k in _FORBIDDEN_PROP_KEYS or any(s in k for s in _FORBIDDEN_PROP_SUBSTRINGS)


#: Тот же денилист для клиентского канала: ingest проверяет props ДО вырезания незнакомых ключей
#: схемой (волна 2), иначе ПД-ключ вырезался бы молча, а событие с ним принималось бы.
prop_key_forbidden = _prop_key_forbidden


@functools.lru_cache(maxsize=1)
def _sign_words() -> frozenset[str]:
    """Имена 12 знаков во всех формах, которые пишет приложение: ключ, именительный, родительный,
    дательный, предложный (строки Венеры). Лениво: словари знаков тянут модули автопостинга."""
    from app.services import style_dicts  # noqa: PLC0415
    from app.services.autopost import zodiac  # noqa: PLC0415

    words: set[str] = set(_SIGN_EXTRA_FORMS)
    for p in zodiac.profiles():
        words |= {p.name, p.name_gen, p.name_dat}
    for v in style_dicts.DICTS.venus.values():
        words.add(v.prep.split()[-1])
    return frozenset(w.lower() for w in words)


#: Винительный и творительный — их словари приложения не пишут, но текст может (гейт tester 21.10,
#: L-12). Одушевлённые мужские в винительном совпадают с родительным — они уже в словах выше.
_SIGN_EXTRA_FORMS = frozenset(
    {
        "Деву",
        "Овном",
        "Тельцом",
        "Близнецами",
        "Раком",
        "Львом",
        "Девой",
        "Весами",
        "Скорпионом",
        "Стрельцом",
        "Козерогом",
        "Водолеем",
        "Рыбами",
    }
)
_LATIN_WORD = re.compile(r"[a-z]+")
#: ♈…♓ — глифы знаков (с селектором U+FE0E или без).
_SIGN_GLYPHS = frozenset(chr(c) for c in range(0x2648, 0x2654))


_SIGN_KEYS = frozenset(
    {
        "aries",
        "taurus",
        "gemini",
        "cancer",
        "leo",
        "virgo",
        "libra",
        "scorpio",
        "sagittarius",
        "capricorn",
        "aquarius",
        "pisces",
    }
)
_RU_WORD = re.compile(r"[а-яё]+")


def prop_value_forbidden(props: dict[str, Any]) -> bool:
    """Знак в значении props (волна 3, 1.4: запрет по ключам есть, а знак может уехать и под
    невинным ключом). Целыми словами: латинский ключ знака и русское имя в любой форме, глиф ♈…♓;
    во вложенных списках и словарях тоже (гейт tester 21.10, L-12: «sign:scorpio», «Деву»,
    вложенное и глифы проходили). Целые слова, а не подстроки: «девушка» и «весна» — не знаки."""
    words = _sign_words()

    def leaks(v: Any) -> bool:
        if isinstance(v, dict):
            return any(leaks(x) for x in v.values())
        if isinstance(v, list | tuple | set | frozenset):
            return any(leaks(x) for x in v)
        if not isinstance(v, str):
            return False
        low = v.lower()
        return (
            any(ch in _SIGN_GLYPHS for ch in v)
            or any(w in _SIGN_KEYS for w in _LATIN_WORD.findall(low))
            or any(w in words for w in _RU_WORD.findall(low))
        )

    return any(leaks(v) for v in props.values())


def session_hash(token: str | None) -> str | None:
    """Pseudonymous session id from a bearer token (sha256 prefix) — never the token itself,
    never user_id. ~30-min granularity (rotates with the access token) — NOT a stable device id,
    и это осознанно (D-60/legal): псевдоним короткоживущий.

    D-183: в строку с человеком он не пишется никогда (`emit` обнуляет), а партнёрская метка
    при заданном `SUBID_KEY` считается отдельно (`subid`)."""
    return hashlib.sha256(token.encode()).hexdigest()[:16] if token else None


def launch_hash(launch_id: str) -> str:
    """P3: session_id для pre-auth-строк - sha256(launch_id)[:16].

    Не NULL и не сам launch_id: строки с `session_id` чистятся 365-дневной политикой, а
    агрегатные без него живут вечно - вечный анонимный поток был бы лишним вопросом к legal.
    Соль не нужна и была бы вредна: `launch_id` - uuid одного холодного старта, не идентификатор
    устройства, а склейка событий одного запуска между собой обязана работать без ключа.
    """
    return hashlib.sha256(launch_id.encode()).hexdigest()[:16]


# ── D-183: человек в строке ──────────────────────────────────────────────────────────────────
#: Версия ключа `ANALYTICS_ACTOR_KEY` в строке (`actor_kv`). Смена ключа = новая версия здесь:
#: строки под разными ключами не склеиваются, и по колонке видно, какие из них уже несравнимы.
ACTOR_KV = 1
#: `actor_kv` у строки, с которой привязку СНЯЛИ (180 дней или удаление аккаунта): `actor_id` уже
#: NULL, а метка остаётся, чтобы 12-месячная чистка D-183 эту строку не потеряла. Без неё строка
#: без человека и без сессии считалась бы агрегатной (D-34) и жила бы вечно.
ACTOR_KV_DETACHED = 0
_ACTOR_DOMAIN = "actor:v1:"
_SUBID_DOMAIN = "subid:"
_LAUNCH_DOMAIN = "launch:v1:"
#: Что снимается со строки вместе с человеком (180 дней, удаление аккаунта, смена ключа): всё,
#: что связывает строку с его путём. `launch_id` и `client_at` тоже (security 12.10, L-1): по
#: ссылке на запуск и точному времени устройства отвязанные строки одного запуска снова
#: собирались бы в путь, только без подписи. Одно место для ретеншна и `account_service`.
DETACH_VALUES: dict[str, Any] = {
    "actor_id": None,
    "actor_kv": ACTOR_KV_DETACHED,
    "episode_id": None,
    "launch_id": None,
    "client_at": None,
}
#: Что вырезается из props строки с человеком (security 12.10): товар и магазин рядом с
#: человеком и временем — это тот же уход в магазин, что лежит в `shop_out_clicks` с меткой
#: партнёра. Даромовский `item_id` остаётся: у Даром нет партнёрской цепочки.
ACTOR_STRIPPED_PROPS = frozenset({"product_id", "store_id"})


def _hmac_hex(key: str, msg: str) -> str:
    return hmac.new(key.encode(), msg.encode(), hashlib.sha256).hexdigest()


def actor_enabled() -> bool:
    """Привязка к человеку включена: заданы оба ключа (прод-гард уже обнулил негодные)."""
    return get_settings().analytics_actor_enabled


def actor_id_for(user_id: int) -> str | None:
    """`actor_id` человека или None, если ключа нет. 24 hex = 96 бит: коллизий на нашем масштабе
    нет, а короче колонка и индекс. Только сервер; наружу значение не отдаётся никогда.

    Смотрит на `ANALYTICS_ACTOR_KEY` отдельно от `SUBID_KEY`: удалению аккаунта нужно найти
    строки человека даже тогда, когда второй ключ уже убрали и новые строки не пишутся."""
    key = get_settings().analytics_actor_key
    if not key:
        return None
    return _hmac_hex(key, f"{_ACTOR_DOMAIN}{user_id}")[:24]


def subid(token: str | None) -> str:
    """Партнёрская метка Admitad для ухода в магазин (`shop_out_clicks.subid`, ссылка партнёра).

    С `SUBID_KEY`: HMAC(ключ, "subid:" + токен)[:16] — отдельный псевдоним, который не совпадает
    ни с `session_id`, ни с чем в строках человека (security 12.10, CRITICAL). Без ключа —
    прежнее поведение (`session_hash`). Токена нет (маршрут под CurrentUser, так не бывает) —
    случайная метка, но никогда не `user_id`."""
    if not token:
        return hashlib.sha256(secrets.token_bytes(16)).hexdigest()[:16]
    key = get_settings().subid_key
    if key:
        return _hmac_hex(key, f"{_SUBID_DOMAIN}{token}")[:16]
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def launch_ref(launch_id: str) -> str | None:
    """Ссылка на запуск в строке с человеком: HMAC(`ANALYTICS_ACTOR_KEY`, "launch:v1:" +
    launch_id)[:16]; None без ключа. Открытый `launch_id` в строку человека не пишется НИКОГДА.

    Почему (security 12.10, H-1; tester 12.10, №4): до включения ключей — и в старых строках, и в
    режиме без ключей — открытый запуск лежит в props рядом с `session_id` = sha256(токена), то
    есть рядом со старой партнёрской меткой `subid`. Тот же запуск открытым текстом в колонке
    строки человека давал цепочку «метка магазина → строка без человека → запуск → человек»
    одним джойном. Без ключа ссылку из открытого запуска не посчитать.

    Тот же хэш — `session_id` строк публичного pre-auth канала при включённой привязке
    (`preauth_session_id`): связанные строки запуска (колонка `launch_id`) и несвязанные
    (`session_id`) склеиваются в CRM как ОДИН запуск (`coalesce(session_id, launch_id)`,
    tester 12.10 №8)."""
    key = get_settings().analytics_actor_key
    if not key:
        return None
    return _hmac_hex(key, f"{_LAUNCH_DOMAIN}{launch_id}")[:16]


def preauth_session_id(launch_id: str) -> str:
    """`session_id` строк публичного pre-auth канала (P3) для запуска `launch_id`.

    С включённой привязкой — `launch_ref` (HMAC запуска), а не голый sha256: открытый запуск
    лежит в props старых строк, и sha256 от него посчитает любой читатель базы. Без привязки —
    прежний `launch_hash`.
    """
    ref = launch_ref(launch_id) if actor_enabled() else None
    return ref if ref is not None else launch_hash(launch_id)


#: Окно, в котором принимается время устройства (`at`): батч доезжает до 48 ч (досылка
#: `session_end` на следующем холодном старте, офлайн), часы телефона спешат на минуты.
CLIENT_AT_PAST = timedelta(hours=48)
CLIENT_AT_FUTURE = timedelta(minutes=5)


def parse_client_at(raw: str | None, *, now: datetime | None = None) -> datetime | None:
    """Время устройства из события (`at`, ISO) или None. Нужно одно — восстановить ПОРЯДОК
    действий внутри захода: весь батч ложится с одним `created_at`. Вне окна [now − 48 ч,
    now + 5 мин], без зоны или не ISO — None (часы устройства или подделка), событие при этом
    не дропается."""
    if not raw:
        return None
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        return None
    ref = now or datetime.now(UTC)
    if not ref - CLIENT_AT_PAST <= at <= ref + CLIENT_AT_FUTURE:
        return None
    return at.astimezone(UTC)


def _strip_for_actor(props: dict[str, Any] | None) -> dict[str, Any] | None:
    if not props:
        return props
    kept = {k: v for k, v in props.items() if k not in ACTOR_STRIPPED_PROPS}
    return kept or None


def _crm_account_in_session(session: AsyncSession, user_id: int) -> bool:
    """Security 12.10, L-3: учётка CRM (`admin:%`, D-138) человеком в строке не становится — как
    и в батче (`api/analytics._actor_mode`). Без запроса в базу: смотрим только объект `User`,
    УЖЕ загруженный в эту сессию (на HTTP-путях это `CurrentUser` — он и сессия общие), и только
    его загруженные поля (`state.dict`: истёкший атрибут не догружается, иначе async-сессия
    упала бы на ленивой загрузке). Не загружен — проверять нечем, и не нужно: основной замок
    структурный — `get_current_user` не пускает учётку CRM ни на одну ручку вне `/admin` (403),
    а пути CRM пишут события без человека."""
    key = sa_inspect(User).identity_key_from_primary_key((user_id,))
    obj = getattr(session, "sync_session", session).identity_map.get(key)
    if obj is None:
        return False
    phone = sa_inspect(obj).dict.get("phone")
    return isinstance(phone, str) and is_admin_phone(phone)


def emit(
    session: AsyncSession,
    event_type: str,
    *,
    session_id: str | None = None,
    item_id: int | None = None,
    deal_id: int | None = None,
    props: dict[str, Any] | None = None,
    actor: int | None = None,
    launch_id: str | None = None,
    episode_id: str | None = None,
    schema_version: int | None = None,
    client_at: datetime | None = None,
) -> None:
    """Stage one analytics row in the caller's transaction. Raises if props carries a PD key.

    D-183: `actor` — user_id того, кто совершил действие. При включённой привязке строка
    получает `actor_id`/`actor_kv`, `session_id` в ней NULL, из props вырезаны `product_id` и
    `store_id`; `launch_id` / `episode_id` / `schema_version` / `client_at` пишутся ТОЛЬКО в
    строку с человеком (в строке без него эпизод связал бы её с его строками). `launch_id`
    передаётся открытым, а в колонку ложится его ссылка `launch_ref` — открытый запуск в строку
    человека не попадает ни одним путём (H-1). Привязка выключена — `actor` игнорируется, и
    строка ровно та же, что до D-183. Учётка CRM человеком не становится (L-3).
    """
    if props:
        leaked = sorted(k for k in props if _prop_key_forbidden(k))
        if leaked:
            raise ValueError(f"analytics props must not contain PD keys: {leaked}")
        if prop_value_forbidden(props):
            raise ValueError("analytics props must not contain zodiac signs")
    actor_col = (
        actor_id_for(actor)
        if actor is not None and actor_enabled() and not _crm_account_in_session(session, actor)
        else None
    )
    if actor_col is not None:
        session.add(
            AnalyticsEvent(
                event_type=event_type,
                session_id=None,
                item_id=item_id,
                deal_id=deal_id,
                props=_strip_for_actor(props),
                actor_id=actor_col,
                actor_kv=ACTOR_KV,
                launch_id=launch_ref(launch_id) if launch_id else None,
                episode_id=episode_id,
                schema_version=schema_version,
                client_at=client_at,
            )
        )
        return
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
# С волны 2 D-183 у каждого типа есть и схема props (`CLIENT_PROP_SCHEMAS` ниже); пометки
# «серверного enum'а нет» в комментариях этого списка верны только для строк без человека.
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
        # `shop_favorite_add/remove` (см. SERVER_SHOP_EVENTS ниже); уходы в магазин с D-183 —
        # только `shop_out_clicks` и `shop_out_intents`.
        #   client:shop_card_tap       — открытие карточки товара из колоды/сетки; props: {source}.
        #                                С волны 2 D-183 — только старые бандлы, новый шлёт
        #                                `client:product_open` (отчёты считают объединение)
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
        # ── D-183: аналитика v2, волна 1 (docs/research/analytics-v2-2026-10-12 §4) ──────────
        # Вписаны ПЕРВЫМ коммитом, до OTA, которая начнёт их слать (тот же урок, что у
        # `wardrobe_add_open` и `push_banner`). Схемы props ЗАКРЫТЫЕ — `CLIENT_CLOSED_SCHEMAS`
        # ниже: лишний ключ, пропущенный ключ или значение вне перечисления роняют событие.
        #   client:episode_start — начало захода (выход на передний план); props: {cold: bool}
        #   client:feed_switch   — переключение ленты; props: {from, to ∈ shop|kids|free,
        #                          via ∈ header|sheet|chip|cta}. До него было только открытие шторки
        #                          (`kids_layer_open`), самого переключения не было видно
        #   client:deck_end      — колода кончилась в ЛЮБОЙ ленте; props: {feed ∈ shop|kids|free}
        #                          (`deck_exhausted` есть только у Даром и остаётся как был)
        "client:episode_start",
        "client:feed_switch",
        "client:deck_end",
        # ── D-183, волна 2 (§4 спеки): события, которых не хватало. Схемы — ниже, закрытые ──────
        #   client:product_open  — открыт полный экран товара Shop; props: {source}. Заменяет
        #                          `shop_card_tap`: новый бандл шлёт только его, старые бандлы —
        #                          только `shop_card_tap` (принимается как раньше), поэтому отчёты
        #                          считают объединение: одно открытие — одно событие
        #   client:tryon_photo_picked — выбрано фото для примерки; props: {source, subject}
        #   client:look_tryon_result_viewed — человек увидел результат примерки образа;
        #                          props: {partial} (часть вещей не легла)
        #   client:chat_open     — открыт чат сделки; props: {role} (кем человек в этой сделке)
        # Плюс таргет `kids_chip` у `client:tap` (чип Kids в ленте Даром — до волны 2 он прятался в
        # `kids_mode_toggled`) и счётчики свайпов по лентам в `client:session_end`.
        "client:product_open",
        "client:tryon_photo_picked",
        "client:look_tryon_result_viewed",
        "client:chat_open",
    }
)

# Имена колонок строки, которые клиент НЕ может прислать в props ни при каком режиме: человека и
# его заходы считает только сервер (security 12.10), а подделка рядом с настоящей колонкой
# путала бы любую выгрузку. `launch_id` в props до D-183 кладёт сам сервер — не клиент.
CLIENT_RESERVED_PROP_KEYS = frozenset(
    {"actor_id", "actor_kv", "episode_id", "launch_id", "session_id", "schema_version"}
)

# Форма props клиентского события в строке с человеком (security 12.10): только плоские
# скаляры, строки короткие, числа ограничены, ключей немного. Свободный текст, вложенные
# структуры и длинные строки — ровно то, через что в событие уезжает то, чего там быть не должно
# (поисковый запрос, название вещи, id в обход денилиста).
ACTOR_PROPS_MAX_KEYS = 12
ACTOR_PROPS_MAX_STR = 64
ACTOR_PROPS_MAX_ABS = 10_000_000
#: Имя ключа props строки с человеком (security 12.10, M-1): только строчные латинские буквы и
#: подчёркивание. Значения ограничены формой, а имя ключа — нет: в нём самом уезжали бы данные
#: (`{"ivanova_moskva": true}`, id в имени, кириллица в обход денилиста по подстрокам).
#: Все ключи нынешних клиентов в набор укладываются (`schema_v` снимается до проверки).
_ACTOR_PROP_KEY_RE = re.compile(r"[a-z_]{1,40}")


def actor_props_violation(props: dict[str, Any]) -> str | None:
    """Причина дропа по форме props строки с человеком или None. `None` как значение допустим:
    это «поля нет», а не данные (старые клиенты так шлют необязательные поля).

    Первый эшелон, до схемы типа (`check_client_props`): кривое имя ключа или вложенная
    структура роняют событие, а не вырезаются — такой клиент шлёт не то, что мы знаем."""
    if len(props) > ACTOR_PROPS_MAX_KEYS:
        return "props_too_many_keys"
    if not all(isinstance(k, str) and _ACTOR_PROP_KEY_RE.fullmatch(k) for k in props):
        return "props_bad_key"
    for value in props.values():
        if value is None or isinstance(value, bool):
            continue
        if isinstance(value, str):
            if len(value) > ACTOR_PROPS_MAX_STR:
                return "props_long_string"
            continue
        if isinstance(value, int | float):
            # NaN не проходит сравнение, бесконечность — потолок.
            if not abs(value) <= ACTOR_PROPS_MAX_ABS:
                return "props_number_range"
            continue
        return "props_not_scalar"
    return None


# ── D-0.36: серверные события Shop — справочник для отчётов (`admin_analytics`) и мобилки ─────
# Серверного allowlist'а как гейта нет (сервер эмитит только то, что сам написал); список — чтобы
# имена были в одном месте и не разъезжались между сервисом и отчётами.
#   shop_feed_loaded     — первая страница колоды; props {position, filtered, count}, session_id
#   shop_favorite_add    — реальная вставка в `shop_favorites`; props {product_id, store_id}
#   shop_favorite_remove — реальное удаление; props {product_id}
#   shop_out             — СНЯТО D-183 (12.10): уход к магазину больше не пишется в этот поток.
#                          Жил с props {product_id, store_id, sku} и `session_id = subid`, то есть
#                          партнёрская метка лежала рядом с сессией — с человеком в строках это
#                          сводило бы метку к человеку одним запросом (security 12.10, CRITICAL).
#                          Все уходы — `shop_out_clicks` (без человека, сверка с Admitad), люди —
#                          `shop_out_intents`. Старые строки доживают свой срок; имя здесь только
#                          для отчётов по истории.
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
# ── D-183: серверные события С человеком (там, где он известен) ──────────────────────────────
# Справочник, а не гейт: человек попадает в строку только через `emit(actor=…)` на месте
# вызова. Список держит места вызова и отчёты в одном словаре; тест сверяет его с кодом.
# `actor` — тот, кто СОВЕРШИЛ действие: у заявки получатель, у принятия отдающая и т. д.; пути
# без живого человека (таймауты, автозачёт, CRM, вебхуки без пользователя) пишутся без него.
#
# БЕЗ человека остаются и останутся: sms_* и вход, acquisition, shop_out_context (часовой
# агрегат), push_send:*, tg_* / bot_* (канал бота), consent_* и *_consent_granted, всё, что
# пишет CRM, и любые строки учёток `admin:%`.
SERVER_ACTOR_EVENTS = frozenset(
    {
        "swipe_right",
        "swipe_left",
        "deal_requested",
        "deal_accepted",
        "deal_declined",
        "deal_cancelled",
        "deal_completed",
        "giver_confirmed",
        "deal_condition_ok",
        "deal_condition_mismatch",
        "item_uploaded",
        "item_withdrawn",
        "tryon_no_credits",
        "tryon_started",
        "tryon_succeeded",
        "tryon_failed",
        "tryon_spend",
        "tryon_purchase_initiated",
        "tryon_purchase_completed",
        "look_tryon_no_credits",
        "look_tryon_started",
        "look_tryon_succeeded",
        "look_tryon_partial",
        "look_tryon_failed",
        "wardrobe_item_added",
        "shop_favorite_add",
        "shop_favorite_remove",
        "shop_search",
        "feed_loaded",
        "shop_feed_loaded",
        "onboarding_completed",
        "chat_photo_sent",
        # SWAP 2.0, волна 1 (§5.4): образ дня без вещи магазина — знаменатель цели ≥ 95 %.
        "catalog_fill",
        # Волна 4 (9.3): ответ Нити и сбой — p95, доля ошибок, доля образов с магазином;
        # без текстов.
        "stylist_answer",
        "stylist_error",
        # Волна 5 (9.2): итог сборки коллажа — время, модель, её фото или нет, перерисовка брака;
        # без текстов и ответов анкеты.
        "mood_build_done",
        # Волна 6 (2.7): создание платежа-периода и выданный период — действия человека.
        "access_payment_created",
        "access_period_granted",
        # Волна 7 (1.4): выключатель «Образ на мне» — её действие, без значения мерок.
        "daily_on_me_toggled",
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
        "update_wall",  # SWAP 2.0, волна 0 (§1.3): кнопка стены обновления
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
        # ── D-183, волна 2: чип Kids в ленте Даром. До волны 2 его нажатие уезжало только в
        # `kids_mode_toggled` вместе со сменой режима, и чип от переключения ленты было не
        # отличить. Смена самой ленты — `client:feed_switch`.
        "kids_chip",
    }
)
# Известные версии схемы props per event (BA-gate schema_v): незнакомая версия → дроп события.
CLIENT_SCHEMA_V_SUPPORTED = frozenset({1})

# ── D-183: схемы props ВСЕХ клиентских типов (security 12.10 M-1, волна 2) ─────────────────────
# У каждого типа авторизованного канала props — словарь «ключ → правило». Для строки с человеком
# (`check_client_props`):
#   - незнакомый ключ ВЫРЕЗАЕТСЯ (событие остаётся, вырезанное считается в drop-логе батча):
#     новый бандл с лишним полем не теряет событие, а поле, о котором сервер не знает, в строку
#     человека не попадает;
#   - значение не того типа или вне перечисления — событие ДРОПАЕТСЯ: значит, клиент шлёт не то,
#     что мы думаем, и молча принять его — завести ряд, которому нельзя верить;
#   - обязательного ключа нет — дроп (обязательные есть только у типов, заведённых закрытыми).
# Строка без человека (ключи не заданы) проверяется так только у `CLIENT_CLOSED_TYPES` — типов,
# заведённых с D-183; у прежних всё как до D-183 (денилист ПД, `screen` и `tap.target`).
#
# Правила выведены из вызовов `track(...)` в mobile/src (сверка 12.10) и из прежних комментариев
# allowlist'а выше. Строки — только перечисления или узкие шаблоны-«токены» (`[a-z0-9_]`, ≤ 40):
# свободного текста ни в одном ключе нет. Числа — целые в пределах, кроме `price_max`.
_BOOL = "bool"
_MS_MAX = 10_000_000


@dataclass(frozen=True)
class _Int:
    """Целое (не bool) в [lo, hi]."""

    lo: int
    hi: int


@dataclass(frozen=True)
class _Num:
    """Число (int или float, не bool, не NaN) в [lo, hi]."""

    lo: float
    hi: float


_Rule = frozenset[str] | str | _Int | _Num | re.Pattern[str]


@dataclass(frozen=True)
class PropSchema:
    """Ключи props типа события и их правила; `required` — ключи, без которых событие дропается."""

    keys: dict[str, _Rule]
    required: frozenset[str] = frozenset()


def _closed(keys: dict[str, _Rule], more: dict[str, _Rule] | None = None) -> PropSchema:
    """Схема типа, заведённого закрытым: все ключи обязательны. `more` — ключи, дописанные позже
    (волна 1): у событий 2.0 старых клиентов нет, поэтому и они обязательны."""
    keys = {**keys, **(more or {})}
    return PropSchema(keys, frozenset(keys))


_FEEDS = frozenset({"shop", "kids", "free"})
#: Счётчики (свайпы, вещи, карточки): целые от нуля, потолок — тот же, что у формы props.
_COUNT = _Int(0, 10_000_000)
_MS = _Int(0, _MS_MAX)
#: Номер шага, цикла, показа в сессии — малые целые.
_SMALL = _Int(0, 1000)
_WARDROBE_BUCKETS = frozenset({"0", "1-2", "3-5", "6-11", "12+"})
_PUSH_TRIGGERS = frozenset(
    {
        "first_item",
        "first_request",
        "second_chance",
        "banner",
        "shop_heart",
        "unknown",
        # SWAP 2.0, волна 1: шторка П1 на ожидании примерки и строка П4 на «Сегодня».
        "onboarding_wait",
        "today_row",
        # Волна 5: шторка П2 на ожидании коллажа мудборда.
        "mood_build",
    }
)
# `scroll` — вертикальная лента 2.0 (волна 2): просьбу пролистнули дальше, это её «не сейчас».
_PUSH_VIA = frozenset({"button", "swipe", "scroll"})
#: Откуда открыт полный экран товара Shop (контракт мобильной линии 12.10).
PRODUCT_OPEN_SOURCES = frozenset(
    {
        "feed",
        "kids",
        "favorites",
        "wardrobe",
        "push",
        "look",
        "search",
        "store",
        "deeplink",
        # Волна 3: «Не хватает …» в карте знака и «Вещи в твоём направлении» на результате мудборда.
        "stars",
        "mood",
        # Волна 4: вещь магазина из образа Нити (11п с `outEntry='stylist'`).
        "stylist",
    }
)

#: Таргеты `client:tap` со своими полями (кроме `target`). У остальных таргетов полей нет.
CLIENT_TAP_PROPS: dict[str, dict[str, _Rule]] = {
    # D-115: камера, одна из галереи, пачка из галереи.
    "wardrobe_add_photo": {"source": frozenset({"camera", "gallery_single", "batch"})},
    # D-137: сетка, полоса, колода разбора.
    "wardrobe_item_open": {"source": frozenset({"grid", "strip", "deck"})},
    # D-170: входы нового экрана гардероба шлют известные таргеты с полем источника.
    "daily_compose": {"source": frozenset({"header"})},
    "daily_own_open": {"source": frozenset({"looks_grid"})},
    "look_build_from_item": {"source": frozenset({"looks_empty"})},
    "wardrobe_segment": {
        "from": frozenset({"looks", "items"}),
        "to": frozenset({"looks", "items"}),
        "looks": _COUNT,
    },
    # Волна 2: чип Kids в ленте Даром; `on` — необязательный (включила или сняла).
    "kids_chip": {"on": _BOOL},
}

CLIENT_PROP_SCHEMAS: dict[str, PropSchema] = {
    # Единственное событие, кормящее KPI: счётчики захода. `sw_*` — свайпы по лентам (волна 2):
    # прежние `swipes_take` / `swipes_skip` считают только Даром, и старые бандлы шлют только их.
    "client:session_end": PropSchema(
        {
            "swipes_take": _COUNT,
            "swipes_skip": _COUNT,
            "feed_mode": frozenset({"all", "kids"}),
            "screens_visited_count": _COUNT,
            "duration_sec": _MS,
            "media_retry": _COUNT,
            "media_fail": _COUNT,
            # Потолок как у прочих счётчиков: при прежних 10 000 марафонский заход терял ВСЁ
            # событие (вне диапазона = дроп), а с ним длительность и экраны.
            "sw_shop": _COUNT,
            "sw_kids": _COUNT,
            "sw_free": _COUNT,
        }
    ),
    "client:screen_view": PropSchema({"screen": CLIENT_SCREENS}, frozenset({"screen"})),
    "client:feed_opened": PropSchema({}),
    "client:deck_exhausted": PropSchema({}),
    "client:kids_mode_toggled": PropSchema({"on": _BOOL}),
    # Поля сверх `target` — по таргету, `CLIENT_TAP_PROPS`.
    "client:tap": PropSchema({"target": CLIENT_TAP_TARGETS}, frozenset({"target"})),
    "client:tryon_viewed": PropSchema({}),
    "client:undo": PropSchema({}),  # старые бандлы: кнопки «Вернуть» нет с 14.08
    "client:daily_seen": PropSchema(
        {
            "state": frozenset(
                {
                    "ready",
                    "deficit",
                    "variety",
                    "rotation_exhausted",
                    "hidden",
                    "weather_exhausted",
                    "no_weather",
                    "unavailable",
                    "blocked",
                    "absent",
                }
            ),
            "count": _COUNT,
            "own": _COUNT,
        }
    ),
    "client:push_primer_shown": PropSchema(
        {
            "trigger": _PUSH_TRIGGERS,
            "kind": frozenset({"ask", "settings"}),
            "step": _SMALL,
            "cycle": _SMALL,
        }
    ),
    "client:push_permission": PropSchema(
        {
            "granted": _BOOL,
            "trigger": _PUSH_TRIGGERS,
            "step": _SMALL,
            "cycle": _SMALL,
            "via": _PUSH_VIA,
        }
    ),
    "client:push_ask_decline": PropSchema({"step": _SMALL, "cycle": _SMALL, "via": _PUSH_VIA}),
    "client:push_settings_open": PropSchema(
        {"trigger": _PUSH_TRIGGERS, "step": _SMALL, "cycle": _SMALL, "via": _PUSH_VIA}
    ),
    # Тип пуша из payload: только те, что сервер шлёт (каталог текстов `push_copy`, там же
    # трёхчастные `item:moderated:*`, которые прежний шаблон ронял). Новый пуш без строки в
    # каталоге получил бы запасной текст, так что каталог — полный список.
    "client:push_opened": PropSchema({"event_type": push_copy.known_event_types()}),
    "client:push_registered": PropSchema({"platform": frozenset({"android", "ios"})}),
    "client:claim_stub": PropSchema(
        {
            "event": frozenset(
                {
                    "shown",
                    "claimed",
                    "dismissed",
                    "replaced",
                    "taken",
                    "already_sent",
                    "insufficient",
                    "name_required",
                    "error",
                    "cancelled",
                }
            ),
            "first": _BOOL,
            "shown_ms": _MS,
            "reason": frozenset({"timeout", "keep", "swipe", "close", "nav", "reset"}),
            # `mode` нет: вид один, а у старых бандлов поле вырезается как незнакомое.
        }
    ),
    "client:banner_shown": PropSchema(
        {"banner": frozenset({"push", "update"}), "action": frozenset({"primer", "settings"})}
    ),
    # Старые бандлы (до жёсткого OTA 12.10).
    "client:ota_reload_failed": PropSchema(
        {"reason": frozenset({"cancelled", "watchdog", "rejected"})}
    ),
    "client:ota_update": _closed(
        {
            "stage": frozenset({"shown", "applied", "timeout", "failed", "cancelled"}),
            "cold": _BOOL,
            "ms": _MS,
        }
    ),
    "client:app_open": PropSchema({}),
    "client:wardrobe_home": PropSchema(
        {
            "state": frozenset({"empty", "seed", "filled"}),
            "items_bucket": _WARDROBE_BUCKETS,
            "own_bucket": _WARDROBE_BUCKETS,
            "shop_bucket": _WARDROBE_BUCKETS,
            "looks_bucket": _WARDROBE_BUCKETS,
            "variant": frozenset({"a", "b"}),
            "segment": frozenset({"looks", "items"}),
        }
    ),
    "client:wardrobe_sort": PropSchema(
        {
            "event": frozenset({"opened", "give", "ended"}),
            "deck_size": _COUNT,
            "own_total": _COUNT,
            "position": _COUNT,
            "reason": frozenset({"finished", "closed", "filled"}),
            "seen": _COUNT,
            "kept": _COUNT,
            "given": _COUNT,
            "undos": _COUNT,
            "exhausted": _BOOL,
            "pile": _COUNT,
            "duration_sec": _MS,
        }
    ),
    "client:wardrobe_add_camera": PropSchema(
        {
            "own": _BOOL,
            # `denied_<что>` — какое разрешение не дали (имя задаёт код камеры).
            "outcome": re.compile(
                r"shot|failed|to_gallery|canceled|too_big|unreadable|denied_[a-z_]{1,24}"
            ),
        }
    ),
    # Старые бандлы; `grid` — сетка магазина до D-0.36 финала.
    "client:shop_card_tap": PropSchema({"source": PRODUCT_OPEN_SOURCES | {"grid"}}),
    # `dwell_ms` ingest снимает ДО проверки (гейт 25.09), поэтому его здесь нет.
    # SWAP 2.0 (04 §3, приложение А спеки волны 0): `scroll` — пролистнула (скрытие 3 дня),
    # `dismiss` — крестик (7 дней), как `shop_swipes_left.gesture`. Нет ключа — старый клиент,
    # свайп колоды.
    "client:shop_swipe_left": PropSchema({"gesture": frozenset({"scroll", "dismiss"})}),
    "client:shop_filter_applied": PropSchema(
        {
            "categories": _COUNT,
            "sizes": _COUNT,
            "price_max": _Num(0, 10_000_000),
            "stores": _COUNT,
            "colors": _COUNT,
            "details": _COUNT,
            "q": _COUNT,  # число слов остатка запроса, не текст (legal 02.10)
        }
    ),
    "client:shop_view": PropSchema(
        {"position": frozenset({"main", "kids"}), "source": frozenset({"open", "switcher"})}
    ),
    "client:shop_look_card_shown": PropSchema(
        {"own_items": _COUNT, "saved_items": _COUNT, "shop_items": _COUNT}
    ),
    "client:shop_look_card_tryon": PropSchema({"saved_items_added": _COUNT}),
    "client:shop_look_card_skip": PropSchema({}),
    "client:post_look_open": PropSchema({"source": frozenset({"link", "deferred", "latest"})}),
    "client:post_look_tryon": PropSchema({}),
    "client:paywall": PropSchema(
        {
            "wallet": frozenset({"tryon", "look"}),
            "event": frozenset({"shown", "pack_selected", "closed"}),
            "trigger": frozenset({"open_zero", "after_last", "api_402"}),
            "cassa": _BOOL,
            "pack": re.compile(r"(tryon|look)_[0-9]{1,3}"),  # ключ пакета из `billing_products`
        }
    ),
    "client:episode_start": _closed({"cold": _BOOL}),
    "client:feed_switch": _closed(
        {
            "from": _FEEDS,
            "to": _FEEDS,
            # `cta` — кнопки «Открыть SWAP Даром» в конце колоды Shop и «Выйти из SWAP Kids» в
            # пустой детской ленте (контракт мобильной линии 12.10).
            "via": frozenset({"header", "sheet", "chip", "cta"}),
        }
    ),
    "client:deck_end": _closed({"feed": _FEEDS}),
    # Волна 2 (контракт мобильной линии 12.10). Id товара, магазина, вещи и сделки — нет нигде.
    "client:product_open": _closed({"source": PRODUCT_OPEN_SOURCES}),
    "client:tryon_photo_picked": _closed(
        {
            "source": frozenset({"camera", "gallery", "saved"}),
            "subject": frozenset({"item", "product", "look"}),
        }
    ),
    "client:look_tryon_result_viewed": _closed({"partial": _BOOL}),
    "client:chat_open": _closed({"role": frozenset({"giver", "receiver"})}),
}
# ── SWAP 2.0, волна 0 (§3.9, приложение А спеки): события клиента 2.0 ──────────────────────
# Заводятся заранее, иначе клиент 2.0 шлёт, а сервер молча дропает незнакомый тип
# (`api/analytics._validate_event`). Все закрытые: старых клиентов у них нет. Пропсы плоские и
# короткие, без миллисекунд у `feed_view` (бакеты; join-ключ псевдоним → человек закрыт 25.09).
# Имена зеркалятся в мобилке — менять парой.
_PLANS = frozenset({"free", "basic", "pro"})
_LOOK_KINDS = frozenset({"manual", "daily", "week", "onboarding", "stylist", "stars"})
_SURFACES = frozenset(
    {"feed", "today", "look", "missing", "stylist", "stars", "saved", "search", "wardrobe"}
)
_WALL_TRIGGERS = frozenset({"openings", "new_item", "tryon", "video"})
#: Волна 6: поводы экрана доступа (зеркало `access.OFFER_TRIGGERS`).
_OFFER_TRIGGERS = frozenset({"wall", "tryon_out", "video", "ending", "profile"})
#: Входы ухода в магазин (`schemas.shop.SHOP_OUT_ENTRIES`) — словарь шторки «В магазин».
_OUT_SURFACES = SHOP_OUT_ENTRIES
#: Волна 1 (PM 19.10): время шага и до ответа — бакетом, без миллисекунд (как `feed_view`).
_T_BUCKET = frozenset({"lt5", "5_15", "15_30", "30_60", "gt60"})
EVENTS_2_0: dict[str, PropSchema] = {
    "client:onboarding_step": _closed({"step": _SMALL}, {"t": _T_BUCKET}),
    "client:onboarding_photo": _closed(
        {"ok": _BOOL, "reason": frozenset({"ok", "dark", "crop", "many", "none", "other"})}
    ),
    "client:reveal_shown": _closed({"kind": frozenset({"photo", "video"})}),
    # `reasons` — как в приложении А (tester MINOR-5): причины «не то» через запятую, до пяти
    # разных, плоской строкой (пропсы плоские); `none` — только одна.
    "client:reveal_reaction": _closed(
        {
            "reaction": frozenset({"like", "meh"}),
            "reasons": re.compile(
                r"none|(?:fit|color|style|photo|other)(?:,(?:fit|color|style|photo|other)){0,4}"
            ),
        },
        # Волна 1 (README §12): версия раскладки кнопок и время до ответа — долю «Нравится»
        # сравниваем только внутри одной версии.
        {"layout": _SMALL, "t": _T_BUCKET},
    ),
    "client:today_open": _closed(
        {
            "open_count": _SMALL,
            "cached": _BOOL,
            "source": frozenset({"fresh", "favorite", "flatlay"}),
        }
    ),
    "client:look_shown": _closed(
        {"kind": _LOOK_KINDS, "has_shop_slot": _BOOL},
        # Волна 1 (§5.4): знаменатель доли образов дня с вещью магазина (цель ≥ 95 %).
        {"shop_slot": frozenset({"missing", "to_look", "none"})},
    ),
    # `surface: today` — ответ на «Сегодня», метрика возврата PM (сессия с просмотром и ответом).
    "client:look_reaction": _closed(
        {"kind": _LOOK_KINDS, "reaction": frozenset({"like", "meh"})},
        # Волна 4: ♥ и «Не очень» на образе Нити.
        {"surface": frozenset({"today", "reveal", "wardrobe", "stylist"})},
    ),
    "client:wall_shown": _closed(
        {"trigger": _WALL_TRIGGERS, "open_count": _SMALL, "plan": _PLANS},
        {"zero_liked": _BOOL},
    ),
    "client:wall_dismissed": _closed({"trigger": _WALL_TRIGGERS}),
    "client:tryon_counter_shown": _closed({"left": _SMALL, "total": _SMALL, "surface": _SURFACES}),
    "client:new_item_rendered": _closed({"reserve": _BOOL, "own_item_n": _SMALL}),
    "client:video_played": _closed({"kind": frozenset({"week", "reveal"})}),
    "client:feed_view": _closed(
        {
            "bucket": frozenset({"lt05", "05_12", "12_3", "gt3"}),
            "gesture": frozenset({"scroll", "dismiss", "tap"}),
            "source": _SURFACES,
        }
    ),
    "client:stylist_open": _closed(
        {"entry": frozenset({"style", "today", "item", "push", "profile"})}
    ),
    "client:stylist_send": _closed({"kind": frozenset({"text", "chip", "photo", "context"})}),
    "client:stylist_answer": _closed({"model": frozenset({"haiku", "sonnet", "human"})}),
    "client:stylist_report": _closed(
        {"reason": frozenset({"body_health", "offensive", "wrong", "ads", "other"})}
    ),
    # Волна 4 (`18-wave4-spec.md` 6.6): без текстов, только коды.
    "client:stylist_error": _closed(
        {"reason": frozenset({"consent", "timeout", "provider", "unavailable", "offline"})}
    ),
    "client:stylist_shop_open": _closed({"role": frozenset({"fill", "complement", "saved"})}),
    "client:stylist_scope_view": _closed({}),
    "client:stylist_look_reaction": _closed(
        {"reaction": frozenset({"like", "meh"})},
        {
            "reason": frozenset(
                {"not_my_style", "not_weather", "too_bold", "other", "too_much_shop"}
            )
        },
    ),
    "client:stars_closest_tap": _closed({}),
    "client:mood_step": _closed({"step": _SMALL}),
    "client:mood_built": _closed({}),
    "client:mood_refine": _closed({"kind": frozenset({"plant", "place", "phrase"})}),
    "client:stars_set": _closed({"has_year": _BOOL}),
    "client:stars_tryon": _closed({}),
    "client:subscription_wall": _closed({"trigger": _WALL_TRIGGERS, "plan": _PLANS}),
    "client:subscription_start": _closed({"plan": frozenset({"basic", "pro"})}),
    "client:subscription_cancel": _closed({}),
    "client:fit_set": _closed({}),
    "client:consent_renewed": _closed({}),
    # Волна 2 (`11-wave2-spec.md` 2.6, 4.2). Шкаф: стадия по своим вещам и числа половин; какая
    # половина открыта; строка «не хватает» и лесенка; откуда начат образ. Без id вещей.
    "client:wardrobe_open": _closed(
        {"stage": frozenset({"empty", "few", "full"}), "own": _SMALL, "shop": _SMALL}
    ),
    "client:wardrobe_half": _closed({"half": frozenset({"mine", "shop"})}),
    "client:wardrobe_missing_shown": _closed({}),
    "client:wardrobe_missing_tap": _closed({}),
    "client:wardrobe_ladder_tap": _closed({}),
    "client:wardrobe_compose_start": _closed({"from": frozenset({"shelf", "all", "item"})}),
    # Шторка перехода «В магазин» (13и): лишний шаг до магазина — без отдельного счёта отказ на
    # шторке читался бы как потеря интереса. Без товара: уход к товару с человеком не связываем
    # (D-60), вход — тот же словарь, что `shop_out_clicks.surface`.
    "client:shop_go_sheet": _closed({"surface": _OUT_SURFACES}),
    # Волна 3 (`14-wave3-spec.md` 1.9, 2.10, 3.4, 4.5, 5.8). Без знаков, дат и содержимого
    # ответов анкеты: что выбирают, считает ночная сводка без человека, не события.
    "client:stars_manual": _closed({}),
    "client:stars_boundary": _closed({}),
    "client:stars_card_open": _closed({"from": frozenset({"tab", "after_set"})}),
    "client:stars_missing_tap": _closed({}),
    "client:mood_resume": _closed({}),
    "client:mood_reset": _closed({}),
    "client:mood_reaction": _closed({"value": frozenset({"like", "meh"})}),
    # Причины «Не очень» через запятую, до пяти разных, плоской строкой (как `reveal_reaction`).
    "client:mood_meh": _closed(
        {
            "reasons": re.compile(
                r"(?:colors|mood|common|items|not_me|other)"
                r"(?:,(?:colors|mood|common|items|not_me|other)){0,4}"
            )
        }
    ),
    "client:mood_word_change": _closed({"slot": _Int(1, 3), "own": _BOOL}),
    "client:mood_shop_tap": _closed({}),
    "client:style_explain_open": _closed({}),
    "client:style_source_change": _closed(
        # `nit` — строка «Из разговоров с Нитью» (волна 4, 7.5).
        {"source": frozenset({"palette", "mood", "sign", "avoid", "hidden", "fit", "city", "nit"})}
    ),
    "client:style_feed_open": _closed({}),
    # «В духе знака» — лента с карты знака (владелец 21.10).
    "client:sign_feed_open": _closed({}),
    "client:tryon_bg_start": _closed(
        {
            "surface": frozenset({"feed", "stars", "product", "look_card"}),
            "funding": frozenset({"free", "budget", "d55"}),
        }
    ),
    "client:tryon_photo_delete": _closed({}),
    # Волна 5 (`21-wave5-spec.md` 9.2): коллаж мудборда. Без слов, ответов анкеты и картинок.
    "client:mood_consent_shown": _closed({"body_ready": _BOOL}),
    "client:mood_consent": _closed({"choice": frozenset({"allow", "without"})}),
    "client:mood_build_wait": _closed({}),
    "client:mood_build_long": _closed({}),
    "client:mood_result_view": _closed({"face": _BOOL}),
    "client:mood_rebuild": _closed(
        {"trigger": frozenset({"first", "rebuild", "meh", "refine"})},
        {
            "reason": frozenset(
                {
                    "colors",
                    "mood",
                    "common",
                    "not_me",
                    "other",
                    "plant",
                    "place",
                    "phrase",
                    "boards",
                    "face",
                    "no_face",
                }
            )
        },
    ),
    "client:mood_rebuild_blocked": _closed({"why": frozenset({"limit", "service"})}),
    "client:mood_restore_prev": _closed({}),
    "client:mood_share_open": _closed({"kind": frozenset({"mood", "stars"}), "face": _BOOL}),
    "client:mood_report": _closed(
        {"reason": frozenset({"not_me", "indecent", "someone_else", "other"})}
    ),
    # Волна 6 (`24-wave6-spec.md` 2.7): экран доступа открыт, нажатие оплаты (Android), нажатие
    # «Открыть Telegram» (iOS). Повод — закрытый список 2.4; без цен и сумм.
    "client:access_screen_view": _closed(
        {"trigger": _OFFER_TRIGGERS, "platform": frozenset({"android", "ios"})}
    ),
    "client:access_cta_tap": _closed(
        {
            "trigger": _OFFER_TRIGGERS,
            "product_key": frozenset({"basic_30", "pro_30", "tryon_1", "tryon_10"}),
        }
    ),
    "client:bot_offer_tap": _closed({"trigger": _OFFER_TRIGGERS}),
}
CLIENT_EVENT_ALLOWLIST = CLIENT_EVENT_ALLOWLIST | frozenset(EVENTS_2_0)
CLIENT_PROP_SCHEMAS.update(EVENTS_2_0)
#: Экраны 2.0 (навигация волны 1): сервер заранее, мобилка добавит по мере волн.
CLIENT_SCREENS = CLIENT_SCREENS | frozenset(
    {"Today", "Style", "Stars", "Stylist", "Subscription", "UpdateWall", "Fit"}
    # Волна 1: стек входа 2.0, вкладка «Магазины» и профиль по аватару «Сегодня».
    | {"OnbDeck", "OnbPhoto", "OnbWait", "OnbReveal", "Shops", "Me"}
    # Волна 2: карточка образа и «Все образы» Шкафа 2.0.
    | {"LookCard2", "AllLooks2"}
    # Волна 3: мудборд, звёзды, «Что учитываю» (гейт tester 21.10: без них просмотры дропались).
    | {"Mood", "MoodResult", "StarsDate", "StarsBoundary", "StarsCard", "StyleExplain"}
    # Волна 4: экран образа Нити.
    | {"StylistLook"}
    # Волна 5: «Нарисовать с тобой?», сборка коллажа, «Поделиться».
    | {"MoodConsent", "MoodBuild", "MoodShare"}
    # Волна 6: экран доступа (Android — оплата, iOS — бот).
    | {"Access"}
    # Волна 7: «Данные и приватность» и «Документы» профиля 2.0 (tester №1).
    | {"Privacy2", "ProfileDocs"}
)

#: Типы, заведённые с D-183: их схема действует и в строке без человека (у них нет старых
#: клиентов, которых она могла бы сломать).
CLIENT_CLOSED_TYPES = frozenset(
    {
        "client:episode_start",
        "client:feed_switch",
        "client:deck_end",
        "client:ota_update",
        "client:product_open",
        "client:tryon_photo_picked",
        "client:look_tryon_result_viewed",
        "client:chat_open",
        *EVENTS_2_0,
    }
)


def _rule_ok(rule: _Rule, value: Any) -> bool:
    if rule == _BOOL:
        return isinstance(value, bool)
    if isinstance(value, bool):
        return False  # bool — подкласс int, числом он не считается
    if isinstance(rule, _Int):
        return isinstance(value, int) and rule.lo <= value <= rule.hi
    if isinstance(rule, _Num):
        # NaN не проходит сравнение.
        return isinstance(value, int | float) and rule.lo <= value <= rule.hi
    if isinstance(rule, re.Pattern):
        return isinstance(value, str) and rule.fullmatch(value) is not None
    return isinstance(value, str) and value in rule


def check_client_props(
    event_type: str, props: dict[str, Any]
) -> tuple[dict[str, Any], int, str | None]:
    """Props клиентского события по его схеме: (props без незнакомых ключей, сколько вырезано,
    причина дропа или None). `schema_v` сюда не доезжает — его снимает ingest.

    `None` у необязательного ключа — «поля нет», а не данные (старые клиенты так шлют): остаётся.
    Тип без схемы (такого в allowlist нет — тест сверяет) пропускается как есть."""
    schema = CLIENT_PROP_SCHEMAS.get(event_type)
    if schema is None:
        return props, 0, None
    rules = schema.keys
    if event_type == "client:tap":
        target = props.get("target")
        extra = CLIENT_TAP_PROPS.get(target) if isinstance(target, str) else None
        if extra:
            rules = {**rules, **extra}
    kept = {k: v for k, v in props.items() if k in rules}
    stripped = len(props) - len(kept)
    for key in schema.required:
        if kept.get(key) is None:
            return kept, stripped, "schema_missing_key"
    for key, value in kept.items():
        if value is not None and not _rule_ok(rules[key], value):
            return kept, stripped, "schema_bad_value"
    return kept, stripped, None


# 72h-liquidity cohort by city + activation-day (D-34). Read-only; run against the prod DB.
#
# Чьи вещи считаем — `activity.counted_where` (D-183, шаг 3а), то же правило, что у карточки
# ликвидности на «Обзоре» CRM и у «активных» везде:
# - D-86: посев не входит в метрику №1. Вещи, собранные владельцем на выездном расхламлении, он же
#   и раздаёт, поэтому вместе с органикой они мерили бы его самого: в первые дни ликвидность была
#   бы под сотню процентов, а с приходом живых вещей «упала» бы втрое, хотя ничего не сломалось
#   (PM-гейт);
# - D-138, security R-58: учётки CRM — не пользователи;
# - решение владельца 12.10 (№4): модераторы пользователями не считаются нигде. Это отменяет
#   прежнее исключение (ревью 14 W-1 / прод-линия 16 M-1), по которому вещи личного аккаунта
#   владельца с флагом модератора входили в метрику; вместе с ним выпадают номера команды и
#   демо-аккаунт ревью сторов.
# Функция, а не константа: демо-номер приходит из настроек.
def liquidity_cohort_sql() -> str:
    return f"""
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
  AND {activity.counted_where(alias="u")}
GROUP BY u.city, cohort_day
ORDER BY cohort_day DESC, liquidity_pct DESC NULLS LAST;
"""  # noqa: S608 — предикат из `activity` (константы и проверенный демо-номер), ввода нет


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
