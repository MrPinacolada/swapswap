# SWAP — Build Map

> ⚠️ **25.10.2026: линия SWAP Даром и клиент 1.x удалены** (`docs/research/new-accent-2026-10-13/29-darom-removal.md`).
> Карта ниже снята 29.09, до выпила: поток «вещь → модерация → заявка → сделка → баллы», журнал баллов,
> документы [deal-flow.md](deal-flow.md), [claim-prompt-spec.md](claim-prompt-spec.md),
> [feed-deck-spec.md](feed-deck-spec.md), [moderation.md](moderation.md),
> [moderation-rework-spec.md](moderation-rework-spec.md) и части про Даром в остальных — история, в коде
> этого нет. Актуальная карта 2.0 — [CLAUDE.md](../../CLAUDE.md) и спеки волн
> `docs/research/new-accent-2026-10-13/`.

> Сверено с кодом 2026-09-29. Карта архитектуры: что где лежит и какой документ читать. Авторитет по
> контракту и решениям — [CLAUDE.md](../../CLAUDE.md), [docs/DECISIONS.md](../DECISIONS.md) и полное
> описание по коду [SWAP_project_spec.md](../../SWAP_project_spec.md). Подача продукта наружу —
> [docs/positioning.md](../positioning.md) (Shop-first).

## Четыре независимых проекта

```text
backend/            FastAPI async · SQLAlchemy 2.0 · asyncpg · Alembic · ARQ (2 очереди) · Valkey · WebSocket
mobile/             React Native + Expo · EAS Build (AAB в Google Play, iOS в App Store, APK запасной) · EAS Update (OTA)
frontend-landing/   Vue 3 + Vite — главная Shop-first, /darom, оплата примерок, реферальная страница
frontend-admin/     Vue 3 + Vite — CRM: модерация, магазины, промокоды, аналитика, деньги, учётки
```

Общение только HTTP + WebSocket. No shared package: Pydantic-схемы бэка — источник правды
контракта; TS-типы клиентов зеркалят их вручную. Прод — Coolify, каждый сервис отдельным ресурсом
из своего Dockerfile ([docs/operations/deploy-timeweb.md](../operations/deploy-timeweb.md)).

## Петля Shop (основная подача)

```text
Admitad YML ──► ночное снятие ──► коннектор магазина ──► shop_products ──► выпуск магазина ──► лента Shop ──► «В магазин»
 (фид, 02:10 UTC)  (workers/shop.py)  (категория, размеры,   (ACTIVE/UNMAPPED/   (enabled +          (скор по вкусу,  (out_url + subid,
                                       кадры, описание)       HIDDEN/SOLD_OUT)    ready_for_feed, CRM) квоты, размер)   shop_out_clicks)
```

Подробно — [shop.md](shop.md). Сердце кладёт товар в сохранённые, товар можно положить в гардероб и
примерить образом до покупки. Заказа внутри SWAP нет.

## Петля Даром (ликвидность)

```text
загрузка ──► модерация ──► свайп вправо ──► «Хочу забрать» ──► отдающий принял ──► «Я отдала» ──► «Я забрала» / 72 ч ──► CREDIT
   │            │          = Favorite, 0     Deal(REQUESTED),      HOLD −price,        GIVER_          COMPLETED,
  S3, EXIF    Moderation    баллов           гард D-97 под локом   Deal AGREED,        CONFIRMED       вещь HANDED_OVER
  strip       Provider                        (баланс − живые        вещь RESERVED
                                              заявки ≥ цена)
```

Отклонение, таймаут окна ответа (12 ч, D-174) или отзыв возвращают вещь в ленту; отмена после AGREED пишет
`RELEASE`. Машина сделки — [deal-flow.md](deal-flow.md), заявка из ленты — [claim-prompt-spec.md](claim-prompt-spec.md).

## Points ledger — инвариант №1

`balance = Σ PointsTransaction.amount`, append-only, никогда не колонка. Мутация — одна транзакция
(READ COMMITTED) + `pg_advisory_xact_lock(user_id)` + пересчёт в локе + отказ при минусе +
`idempotency_key ON CONFLICT DO NOTHING` (`backend/app/services/points_service.py`). Типы: SIGNUP_BONUS,
HOLD, RELEASE, CREDIT, DEBIT (пост-спор D-59), REFERRAL_REWARD / REFERRAL_CLAWBACK (D-132), PROMO
(D-151, D-166). Кредиты примерки — отдельный журнал `tryon_credits` (D-55), с баллами не смешиваются.

## Машины состояний

Item · Favorite · Deal — [CLAUDE.md](../../CLAUDE.md) (перечисления) и
[SWAP_project_spec.md §13](../../SWAP_project_spec.md). Модели `Interest` нет с пивота D-18.

## Углублённые доки

Каждый документ несёт плашку «Сверено с кодом 2026-09-29» со статусом: живое описание, построено
частично или исторический.

### Shop и ленты

- [shop.md](shop.md) — SWAP Shop: коннекторы, снятие фида, каталог и CRM, кадры, лента, переход в магазин.
- [feed-algorithm.md](feed-algorithm.md) — ранжирование Даром (intrinsic-скор, автоскрытие, ε) и §13 Shop.
- [feed-deck-spec.md](feed-deck-spec.md) — персональная колода Даром (снапшот в Valkey, пересортировка).
- [feed-signals.md](feed-signals.md) — сбор сигналов и вкус (спека; расхождения с кодом в начале).
- [kids-layer-spec.md](kids-layer-spec.md) — SWAP Kids: детский каталог и ветка модерации (построено; Kids теперь лента Shop).

### Даром

- [deal-flow.md](deal-flow.md) — жизненный цикл сделки: переходы, таймауты, отмены, рейтинг.
- [claim-prompt-spec.md](claim-prompt-spec.md) — «Корешок»: заявка «Хочу забрать» прямо из ленты (D-133).
- [moderation.md](moderation.md) — нейромодерация: провайдеры, лестница осей, ручная очередь, приватность.
- [moderation-rework-spec.md](moderation-rework-spec.md) — спека переделки модерации D-53 (исторический).
- [doors-card-spec.md](doors-card-spec.md) — «двери» карточки (снесены; заменены вторым экраном `CardInfoPage`).

### Гардероб, образы, примерка, деньги

- [wardrobe-core.md](wardrobe-core.md) — ядро гардероба: что построено, лимиты D-142, вырезка фона.
- [wardrobe.md](wardrobe.md) — спека фазы 1 (исторический).
- [wardrobe-home-variants.md](wardrobe-home-variants.md) — «Витрина» и разбор шкафа (вариант A построен).
- [look-of-the-day.md](look-of-the-day.md) — образ дня и погода (пассивная поверхность построена).
- [payments.md](payments.md) — касса D-55: пакеты примерок, ЮKassa, кошельки TRYON и LOOK, возвраты.

### Вход, бот, рост, уведомления, аналитика

- [tg-code-fallback-spec.md](tg-code-fallback-spec.md) — код входа через Telegram (D-73).
- [smsprofi-flashcall-spec.md](smsprofi-flashcall-spec.md) — флешкол SMSProfi (не построено).
- [telegram-bot.md](telegram-bot.md) — бот D-65 (построен частично: касса, нуджи, код входа).
- [referral-spec.md](referral-spec.md) — пользовательская рефералка D-132.
- [push-notifications-research.md](push-notifications-research.md), [push-release-1-handoff.md](push-release-1-handoff.md) — пуши D-129 (исторические, расхождения в начале).
- [analytics.md](analytics.md) — события, отчёты CRM, AppMetrica, SQL-шпаргалка, метрики.

**Эксплуатация** — [docs/operations/](../operations/): выпуск ([releasing.md](../operations/releasing.md)),
деплой, бэкапы, мониторинг, исходящий прокси, foreign-edge, выкатка ленты v2.

**Решения Shop** — [docs/research/shop-transition-2026-09-18/](../research/shop-transition-2026-09-18/00-roadmap.md)
(D-0.1…D-0.49, роадмап §7).

## ADR

Отдельных ADR-файлов нет: решения живут в [DECISIONS.md](../DECISIONS.md) (D-01…D-167) и в
решениях Shop (D-0.x).
