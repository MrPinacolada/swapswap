"""Test fixtures. Points-ledger atomicity needs REAL Postgres (advisory locks,
ON CONFLICT) — SQLite can't stand in. Each test gets a fresh schema."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.deps import (
    get_bg_removal_enqueuer,
    get_daily_render_enqueuer,
    get_feed_bg_removal_enqueuer,
    get_moderation_enqueuer,
    get_redis,
    get_remoderation_enqueuer,
    get_session_factory,
    get_storage,
)
from app.core.config import get_settings
from app.core.db import get_session
from app.main import app
from app.models import Base
from app.services.storage import MemoryStorageProvider

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://bob@localhost:5432/swap_test"
)


# Схема создаётся ОДИН раз за процесс, дальше между тестами чистятся только данные.
_schema_ready = False
_truncate_sql: str | None = None


def _truncate_statement() -> str:
    """Одна команда на все таблицы разом: так это одна транзакция и один набор блокировок,
    а не тридцать пять по очереди. `RESTART IDENTITY` обязателен — тесты рассчитывают, что
    счётчики id начинаются заново (см. `_clear_rate_limits`: ключи rate-limit'а строятся из
    id пользователя и иначе сталкиваются между тестами). `CASCADE` снимает вопрос порядка
    внешних ключей."""
    global _truncate_sql
    if _truncate_sql is None:
        names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        _truncate_sql = f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE"
    return _truncate_sql


@pytest_asyncio.fixture
async def sm() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Изоляция теста — очистка ДАННЫХ, а не пересоздание схемы.

    Раньше здесь на каждый тест выполнялись `drop_all` + `create_all`. В схеме 35 таблиц,
    104 индекса, 28 enum-типов и 45 внешних ключей, то есть около 210 DDL-команд за тест; при
    937 тестах, которые ходят в базу, — под двести тысяч DDL-команд за прогон. Дело не только в
    их числе: такой объём DDL раздувает системные каталоги (`pg_depend`, `pg_attribute`,
    `pg_enum`) прямо ПО ХОДУ прогона, автовакуум за ним не поспевает, и каждая следующая команда
    просматривает всё больше страниц. Прогон замедлялся сам по себе — 247с, потом 786с, потом
    2000с, — и профилирование показывало, что в базе не выполняется вообще ничего прикладного,
    один лишь `CREATE TABLE` / `CREATE INDEX` / `DROP TABLE`.

    TRUNCATE даёт ту же изоляцию (пустые таблицы + сброшенные счётчики id) и не трогает каталоги
    вовсе, поэтому копить нечего.

    Почему НЕ «тест в транзакции с откатом», как обычно советуют: код сервисов открывает
    СОБСТВЕННЫЕ сессии и транзакции (advisory-локи в журнале баллов, `session.begin()` внутри
    `points_service`), и внешняя транзакция их не накрывает — половина проверяемых инвариантов
    просто перестала бы проверяться.

    Первый тест в процессе всё равно пересоздаёт схему целиком: это и стартовая чистка, и
    страховка от изменившихся моделей. `SWAP_TEST_FULL_SCHEMA=1` возвращает старое поведение на
    каждый тест — на случай, если понадобится исключить эту фикстуру из подозреваемых.
    """
    global _schema_ready
    engine: AsyncEngine = create_async_engine(TEST_DATABASE_URL)
    full_rebuild = os.environ.get("SWAP_TEST_FULL_SCHEMA") == "1"
    async with engine.begin() as conn:
        if _schema_ready and not full_rebuild:
            await conn.execute(text(_truncate_statement()))
        else:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
            _schema_ready = True
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(autouse=True)
def _quota_hits_on_test_db(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """D-138: фоновая запись «упёрлись в лимит» (`quota_hits.record_detached`) идёт СВОЕЙ
    сессией через `app.core.db.SessionFactory`, т.е. по `DATABASE_URL` процесса, а не по
    `TEST_DATABASE_URL` — сессия запроса к моменту 429/402 может быть в откате, поэтому
    `get_session_factory` её не накрывает (ревью 14 W-6). Любой тест, получивший 429/402 с
    `user_id`, писал бы мимо тестовой базы: в dev-данные при совпадающих id (`RESTART IDENTITY`)
    или в лог при отсутствующем FK. Подставляем фабрику тестовой базы ВСЕМ тестам, у которых она
    есть; тесты без `sm` до БД не доходят и подмены не требуют.

    `getfixturevalue`, а не параметр `sm`: иначе каждый чистый unit-тест поднимал бы движок."""
    from app.services import quota_hits

    if "sm" in request.fixturenames:
        monkeypatch.setattr(quota_hits, "_factory", request.getfixturevalue("sm"))


@pytest.fixture(autouse=True)
def _stub_neuro_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """B-40: keep the neuro kill-switch OFF in tests. get_settings() reads backend/.env
    (NEURO_PROVIDER=anthropic + a real key), and moderate_item_text would otherwise fire LIVE
    Anthropic calls during every moderation test. Force the cached Settings to stub via a setattr on
    the singleton — NOT cache_clear(), which would wipe other tests' settings overrides (e.g. the
    tryon cap on line 153)."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "neuro_provider", "stub")


@pytest.fixture(autouse=True)
def _stylist_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """§13 tg-autopost: стилист образа дня (Opus, платный) в тестах ВЫКЛЮЧЕН по умолчанию
    (tester M-2). Дефолт настройки — `true`, и любой тест, который собирает образ дня с ключом из
    личного `.env`, уходил бы в сеть (гард `_no_live_network` поймает, но падением теста, а не
    зелёным запасным путём). Тесты стилиста включают его сами (`stylist_on` в
    `test_autopost.py`). Тот же setattr-on-singleton, что у соседних глушилок."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "autopost_stylist_enabled", False)


@pytest.fixture(autouse=True)
def _fashion_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """§17 tg-autopost (D-181): мода выключена и без ключей — Wordstat и DataForSEO платные, а
    личный `.env` может нести живые ключи. Тесты моды включают флаг и ставят подставные ключи
    сами (`tests/test_fashion.py`)."""
    from app.core.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "fashion_trends_enabled", False)
    monkeypatch.setattr(s, "yandex_wordstat_api_key", "")
    monkeypatch.setattr(s, "yandex_cloud_folder_id", "")
    monkeypatch.setattr(s, "dataforseo_login", "")
    monkeypatch.setattr(s, "dataforseo_password", "")


@pytest.fixture(autouse=True)
def _all_shop_connectors_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Набор выключенных коннекторов тесты задают сами, а не берут из `backend/.env`.

    Там с 21.09 стоит `SHOP_DISABLED_CONNECTORS=gdeslon_zarina` (D-0.44, владелец: Зарину пока
    не интегрируем), и без этой фикстуры личная настройка разработчика роняла бы тесты реестра,
    CRM и стыков. Тест, которому нужен выключенный коннектор, ставит своё значение сам."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "shop_disabled_connectors", "")


@pytest.fixture(autouse=True)
def _stub_bg_removal(monkeypatch: pytest.MonkeyPatch) -> None:
    """D-66: keep background removal on the stub in tests — the real onnx provider would load the
    U2Net model and run onnxruntime on every wardrobe add, slowing the suite. Same setattr-on-
    singleton trick as _stub_neuro_provider (never cache_clear — it wipes other overrides)."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "bg_removal_provider", "stub")


@pytest.fixture(autouse=True)
def _stub_tryon_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-07-24: backend/.env теперь несёт TRYON_PROVIDER=fashn + живой ключ (dev-примерка), и
    без этой фикстуры worker-тесты look try-on шлют РЕАЛЬНЫЕ fashn-сабмиты с фейковыми байтами
    (шаг падает → ложные look:tryon_failed). Тот же setattr-on-singleton, что и выше."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "tryon_provider", "disabled")


@pytest.fixture(autouse=True)
def _stub_weather_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """§3.3: погода в тестах — стаб. Патчится ИМЕННО объект в `deps`, а не настройки.

    2026-08-26 суточный лимит OpenWeather (1000 вызовов) сожгли тесты: в backend/.env лежит
    `WEATHER_PROVIDER=openweather` с боевым ключом владельца, и каждый полный прогон уносил под
    три сотни живых запросов.

    Привычный для этого файла приём — `monkeypatch.setattr(get_settings(), ...)`, как у трёх
    соседних глушилок, — здесь ОПАЗДЫВАЕТ. `app/api/deps.py` собирает провайдер строкой уровня
    модуля (`_weather = make_weather_provider(get_settings())`), то есть в момент импорта
    `app.main`, задолго до первой фикстуры. К приходу фикстур настройки давно прочитаны, объект
    давно собран, и правка настроек его уже не переберёт. Поэтому подменяем сам готовый объект.

    Те несколько тестов, что ставят свой `app.dependency_overrides[get_weather_provider]`
    (`test_wardrobe_daily.py` — жара, холод, «провайдер лёг»), продолжают работать как раньше:
    FastAPI в `solve_dependencies` подставляет переопределённый callable ВМЕСТО
    `get_weather_provider`, и до `deps._weather` дело не доходит вовсе.

    Температура — дефолтные +14 стаба, а не `WEATHER_STUB_TEMP_C` из .env: тестам нужна величина,
    которая не поедет вслед за чужой правкой окружения.
    """
    from app.api import deps
    from app.services.weather import StubWeatherProvider

    monkeypatch.setattr(deps, "_weather", StubWeatherProvider())


@pytest.fixture(autouse=True)
def _no_live_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Живая сеть из тестов запрещена — падаем громко, а не тихо платим.

    Внешних интеграций сейчас три (нейро, fashn, погода), и каждая заглушена своей фикстурой
    выше. Это работает ровно до четвёртой: новый провайдер приезжает без глушилки, тесты зелёные,
    а счёт виден через сутки — так и сгорел суточный лимит погоды. Гард закрывает класс ошибок,
    а не очередной случай.

    Патчится СЕТЕВОЙ транспорт httpx. `httpx.ASGITransport`, которым фикстура `api` ходит В
    приложение, ему не наследник, а сосед по `AsyncBaseTransport`, — внутренние запросы гард не
    трогает. Тесты, которые сами подменяют клиента (`test_weather.py` ставит свой
    `httpx.AsyncClient` монкипатчем), до транспорта тоже не доходят.

    ⚠️ Тесту, которому нужен именно СБОЙ сети («сервис лёг → 502»), гард не подходит: `RuntimeError`
    не `httpx.HTTPError`, и обработчик его не поймает. Такой тест перекрывает транспорт своим
    `monkeypatch` и поднимает `httpx.ConnectError` — сокета по-прежнему нет, зато сбой того типа, на
    который код и рассчитан. Образец — `test_ops.test_logs_dump_loki_down_502`: раньше он полагался
    на то, что имя `loki` не резолвится, а это ровно та зависимость от чужой сети, которую гард и
    убирает.
    """

    async def _blocked(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        raise RuntimeError(
            f"Живая сеть в тестах запрещена: {request.method} {request.url}. "
            "Заглуши провайдера фикстурой в conftest.py — иначе прогон жжёт чужой лимит и деньги."
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _blocked)


@pytest_asyncio.fixture(autouse=True)
async def _push_redis(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Клиент Valkey для фанаута пушей — СВОЙ на каждый тест.

    `push_service` берёт глобальный async-singleton из `app.core.redis`, а он не переживает
    смену event loop между тестами pytest-asyncio (та же причина, по которой фикстура `api`
    делает себе отдельный клиент). Без подмены идемпотентность и частотный потолок молча
    деградировали бы в «Valkey недоступен» — то есть тесты на них проходили бы вхолостую.
    """
    from app.services import push_service

    client = Redis.from_url(get_settings().redis_url, decode_responses=True)
    monkeypatch.setattr(push_service, "redis", client)
    yield
    await client.aclose()


@pytest.fixture(autouse=True)
def _clear_feed_process_caches() -> None:
    """Кэши процесса ленты (кандидаты колоды, признаки и подложка живого профиля) ключуются по id
    вещей и людей, а id стартуют заново в каждом тесте — без сброса тест читал бы чужой intrinsic
    и чужую категорию."""
    from app.services import feed_deck, feed_profile

    feed_deck.reset_caches()
    feed_profile.reset_caches()


@pytest.fixture(autouse=True)
def _clear_rate_limits() -> None:
    """Rate-limit state lives in Valkey (rl:* keys). The per-test schema rebuild resets the
    user-id sequence, so ids (and thus rate-limit keys) collide across tests — clear them
    before EACH test. Sync client: the async singleton can't cross pytest-asyncio's per-test
    event loops."""
    import redis as redis_sync

    from app.core.config import get_settings

    client = redis_sync.from_url(get_settings().redis_url)
    # rl:* rate-limit · reminder:* Sprint-6 dedup (D-26 M-1) · sms:* SMS cooldown/daily-count
    # (the consent happy-path test drives the real /auth/request-code path — clear so a fast
    # local re-run doesn't trip the 60s cooldown / 3-per-day cap).
    patterns = (
        "rl:*",
        "reminder:*",
        "sms:*",
        "tryon:*",
        "look_tryon:*",  # §4.1 in-flight-лок примерки
        "upload:*",
        "feed:*",
        "report:*",
        "watched:*",
        "admin:*",  # QS-M10: admin-token revocation denylist
        "reactivate:*",  # QS-L3: account-reactivation tickets
        "analytics:*",  # D-60: client_event_id dedup (детерминированные id в тестах)
        "user-report:*",  # D-63: user-report daily quota + 24h per-pair dedup
        "vision:*",  # D-67: per-user daily auto-detect quota
        "feedback:*",  # D-72: per-user daily feedback quota (ids collide across per-test schemas)
        "tg:*",  # D-73: TG-фолбэк — тикеты/cooldown/дедуп апдейтов (телефоны совпадают в тестах)
        "ops:*",  # D-74: кэш /health/deep — иначе degraded-тест ест кэш ok-теста
        "seed:*",  # D-86: jti живого доступа к посевному аккаунту (id повторяются между тестами)
        "chat:*",  # D-80: дедуп client_message_id при отправке фото в чат
        "outctx:*",  # 05.10: почасовые счётчики контекста ухода в магазин
        "outctx-flushing:*",
        "shop:lookcard:*",  # 05.10: образы, унесённые с карточки в гардероб
        "shop:savedpush:*",  # 05.10: пуши по сохранённому — дневной и недельный счёт, память
        # D-129: идемпотентность фанаута пушей (`push:sent:*`). Ключ строится из id сделки/вещи,
        # а они повторяются между тестами — без уборки второй тест по той же сущности молча
        # получал бы «дубль» и ноль отправок.
        "push:*",
        # Security review 2026-08-19 (H-4/MED-3): дневные бакеты загрузок в гардероб и примерок
        # образа. `look_tryon:*` выше НЕ покрывает `look:tryon:*` — разные префиксы.
        "wardrobe:*",
        "look:*",
        # §3.3: кэш погоды ключуется по ГОРОДУ, а города в тестах повторяются — без уборки тест
        # «провайдер лёг» получал бы снимок, прогретый предыдущим тестом, и проходил бы по
        # ложной причине. Оба ключа: `weather:` (живой) и `stale:weather:` (подстилка).
        "weather:*",
        "stale:weather:*",
        # D-0.49 (фаза C ленты магазинов): кэш профиля `shop:profile:{uid}:{position}` и память
        # шторки `shop:sizes:…` / `shop:price_max:…`. Ключи по id пользователя, а id стартуют
        # заново в каждом тесте — без уборки тест получал бы профиль ЧУЖОГО человека из кэша.
        "shop:*",
        # D-136: кэш курса доллара для отчёта о себестоимости. Сейчас тесты его не пишут (сеть
        # заглушена, `_fetch` возвращает None), но ключ переживает тест по построению — и первый
        # же тест, который застабит источник, начнёт кормить своим курсом соседей. Рублёвые суммы
        # разъедутся молча: они останутся правдоподобными.
        "fx:*",
        "stale:fx:*",
        # D-0.36: лок снятия фида (`shop:sync:lock:<коннектор>`) и анти-DoS-окна Shop. Ключи
        # строятся из ключа коннектора и id юзера — и то и другое повторяется между тестами.
        "shop:*",
        # Волна 3: лупа стиль-профиля и кэш карты знака — по id пользователя, живут неделю/сутки.
        "style_lens:*",
        "stars_card:*",
        # Волна 3, шаг 5: бюджеты тарифа (`budget:{uid}:…`), запаркованные токены списания фоновой
        # примерки и признак «в приложении». Всё по id пользователя, а id повторяются.
        "budget:*",
        "tryon_saved:*",
        "presence:*",
        # Волна 5: суточный расход и семафор генерации, кэши картинок шеринга и проверки её фото,
        # очередь просьб удалить у Higgsfield. Ключи по id и по дню — повторяются между тестами.
        "mood:*",
    )
    # Один проход SCAN по всей базе, а не по проходу на образец (2026-10-08): на dev-базе Valkey
    # с ~4500 ключами 34 образца × `scan_iter` с COUNT=10 по умолчанию давали ~15 000 запросов
    # и ~380 мс на КАЖДЫЙ тест, то есть ~12 минут полного прогона уходили в эту фикстуру
    # (замер плагином-секундомером: `_clear_rate_limits 380 ms` у чистых юнит-тестов).
    prefixes = tuple(p[:-1] for p in patterns)
    assert all(p.endswith("*") for p in patterns)
    doomed: list[bytes] = []
    for key in client.scan_iter(count=2000):
        if key.startswith(tuple(p.encode() for p in prefixes)):
            doomed.append(key)
    for i in range(0, len(doomed), 500):
        client.unlink(*doomed[i : i + 500])
    client.close()


@pytest.fixture
def mem_storage() -> MemoryStorageProvider:
    return MemoryStorageProvider()


@pytest.fixture
def enqueued() -> list[int]:
    return []


@pytest.fixture
def remoderated() -> list[int]:
    return []


@pytest.fixture
def bg_enqueued() -> list[int]:
    return []


@pytest.fixture
def daily_renders() -> list[tuple[int, int, str, int, str]]:
    """Куда падают отрисовки образа дня, поставленные ЛЮБЫМ тестом.

    Заглушка общая и стоит в `api` по умолчанию именно потому, что с D-122 стоковая фигура
    рендерится без согласия — то есть отрисовку теперь заказывает почти каждое открытие гардероба,
    включая тесты, которые про деньги ничего не знают. Без заглушки они уходили бы в НАСТОЯЩИЙ
    пул ARQ, а тот живёт в своём event loop и на следующем тесте отвечает «Event loop is closed».
    """
    return []


@pytest_asyncio.fixture
async def api(
    sm: async_sessionmaker[AsyncSession],
    mem_storage: MemoryStorageProvider,
    enqueued: list[int],
    remoderated: list[int],
    bg_enqueued: list[int],
    daily_renders: list[tuple[int, int, str, int, str]],
) -> AsyncIterator[httpx.AsyncClient]:
    """ASGI client with DB session, storage (memory) and the job enqueuers overridden."""

    async def _session() -> AsyncIterator[AsyncSession]:
        async with sm() as session:
            yield session

    async def _enqueue(item_id: int) -> None:
        enqueued.append(item_id)

    async def _remoderate(item_id: int) -> None:
        remoderated.append(item_id)

    async def _bg_enqueue(item_id: int) -> None:
        bg_enqueued.append(item_id)

    async def _daily_render(
        user_id: int, look_id: int, model_key: str, plan: list[dict[str, object]], mode: str
    ) -> None:
        daily_renders.append((user_id, look_id, model_key, len(plan), mode))

    # Fresh Valkey client bound to THIS test's event loop (the global async singleton can't be
    # reused across pytest-asyncio's per-test loops → "Event loop is closed").
    test_redis = Redis.from_url(get_settings().redis_url, decode_responses=True)

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_session_factory] = lambda: sm  # atomic services → test engine
    app.dependency_overrides[get_redis] = lambda: test_redis
    app.dependency_overrides[get_storage] = lambda: mem_storage
    app.dependency_overrides[get_moderation_enqueuer] = lambda: _enqueue
    app.dependency_overrides[get_remoderation_enqueuer] = lambda: _remoderate
    app.dependency_overrides[get_bg_removal_enqueuer] = lambda: _bg_enqueue
    # D-142: у импорта из ленты своя зависимость (постановка с задержкой — окно отмены). Дубль
    # обязан покрывать ОБА входа: иначе from-feed уходит в живой ARQ, тест видит пустой
    # `bg_enqueued` и падает с чужой ошибкой про event loop, а не с внятным «задачу не поставили».
    app.dependency_overrides[get_feed_bg_removal_enqueuer] = lambda: _bg_enqueue
    app.dependency_overrides[get_daily_render_enqueuer] = lambda: _daily_render
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await test_redis.aclose()
    app.dependency_overrides.clear()
