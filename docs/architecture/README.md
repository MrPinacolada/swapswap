# SWAP — Build Map

> Карта архитектуры. Авторитет по контракту/решениям — [CLAUDE.md](../../CLAUDE.md) + [docs/DECISIONS.md](../DECISIONS.md). Этот каталог — место для ADR и диаграмм по мере роста.

## Три независимых проекта

```
backend/            FastAPI async · SQLAlchemy 2.0 · asyncpg · Alembic · ARQ · Valkey · WebSocket
mobile/             React Native + Expo · EAS Build (APK off-store) · Expo Updates (OTA)
frontend-landing/   Vue 3 + Vite (раздача подписанного APK)
```

Общение только HTTP + WebSocket. No shared package: Pydantic-схемы бэка — источник правды контракта; TS-типы клиента зеркалят их вручную.

## Ядро ликвидности (главная петля)

```
upload ──► moderate ──► swipe(right) ──► interest+HOLD ──► giver chooses ──► confirm handover ──► settle (CREDIT)
  │           │             │                │                  │                   │
 S3        Moderation    rate-limit      points_service     mass-release       points_service
(EXIF      Provider      (Valkey)        (advisory-lock)    (one txn)          (idempotent)
 strip)    (stub→LLM/RF)
```

## Points ledger — инвариант №1

`balance = Σ PointsTransaction.amount`, append-only, никогда не колонка. Каждая мутация — serializable txn + `pg_advisory_xact_lock(user_id)` + пересчёт в локе + reject если < 0 + `idempotency_key ON CONFLICT DO NOTHING`. Подробности и тест-кейсы — [DECISIONS.md](../DECISIONS.md#инварианты-points-журнала-merge-blocker-тесты--test_points_servicepy).

## Машины состояний

Item · Interest · Deal — см. [DECISIONS.md → Машины состояний](../DECISIONS.md#машины-состояний-fr-линза-авторитетно-для-кода).

## Углублённые доки

- [moderation.md](moderation.md) — нейромодерация: провайдеры (stub/gemini/anthropic), vision-лестница, оси решения, ручная очередь, безопасность/152-ФЗ.
- [feed-algorithm.md](feed-algorithm.md) — ранжирование ленты (слои, веса, auto-hide, exploration).
- [deal-flow.md](deal-flow.md) — жизненный цикл сделки (таймауты, отмены, начисления).
- [claim-prompt-spec.md](claim-prompt-spec.md) — «Корешок» (D-133): заявка «Хочу забрать» прямо из ленты после свайпа вправо; контракт `details` в ошибках, advisory-лок под гардом D-97 (потолок живых заявок отклонён владельцем), состояния/копия/телеметрия, fail-safe при старом бэке, guardrails и критерий отката.
- [analytics.md](analytics.md) — аналитика: события D-34, все метрики + пороги, SQL-шпаргалка, пробелы, план клиентских событий с мобилки.
- [kids-layer-spec.md](kids-layer-spec.md) — **СПЕКА, НЕ ЗАКОДЕНО** (D-83): SWAP Kids как слой приложения + детский каталог (игрушки, книги, дробная одежда) + вторая ветка нейромодерации. Готова к постройке.
- [wardrobe.md](wardrobe.md) — спека фазы 1 гардероба (D-66/D-67): модель, self-host удаление фона, слоты лука, примерка.
- [wardrobe-core.md](wardrobe-core.md) — **ядро гардероба**: что из фазы 1 реально построено, чего нет, что заносим из ресёрча по возвращающим механикам и какие UI/UX-решения принимаются до кода.

## ADR

ADR добавляются сюда по мере принятия (формат: `ADR-NNNN-title.md`). Зафиксированные продуктовые/юр/лицензионные решения уже живут в [DECISIONS.md](../DECISIONS.md) (D-01…D-16).
