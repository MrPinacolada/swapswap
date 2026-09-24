# SWAP — Аналитика: что трекается, какие метрики, как считать

> Срез: 2026-07-15, **обновлено после D-60** (энричмент: клиентский канал + добитые серверные события + раздел «Аналитика» в CRM). Источники правды — [D-34 и D-60 в DECISIONS.md](../DECISIONS.md).
> Главная метрика MVP — **% вещей, нашедших нового хозяина за 72 часа** (ликвидность).
> **Смотреть теперь можно глазами:** CRM → «Аналитика» (`/analytics`) — KPI/тренды/когорты/воронки + `/analytics/events` (сырой поток). Raw SQL из §5 остаётся для ad-hoc.

---

## 1. Принципы (D-34)

1. **First-party, RF-only.** Никаких зарубежных аналитик-SDK — license-гейт выдал DENY на GA4 / Amplitude / Mixpanel / Firebase Analytics (Sentry отвергнут по той же причине — трансграничная ПД). Все события — в собственной Postgres-таблице `analytics_events`.
2. **Анонимизация — инвариант, а не привычка.** В событиях нет raw `user_id`; `props` не могут содержать ПД-ключи (`phone/name/lat/lon/avatar_url/text/email/district/user_id`) — guard в `emit()` кидает `ValueError` (fail-loud). City-level гео допустим, district — уже нет (код строже D-34). Так published-Политика «в обезличенном виде» (Цель-6) остаётся честной без апдейта и нового согласия.
3. **Событие коммитится только вместе с бизнес-действием.** `emit()` кладёт строку в транзакцию вызывающего — откатился свайп/сделка → нет и события (без фантомов).
4. **События переживают удаление юзера.** `item_id`/`deal_id` — BigInteger без FK: агрегатный сигнал, не ПД; ретеншн-воркер таблицу не трогает (by design).
5. **Никакого dashboard-туллинга на альфе.** «72ч-cohort = SQL поверх prod-таблиц, не dashboard-tool (альфа 20-30 юзеров)» — читаем raw SQL'ем; BI/viewer/CRM-дашбордов нет нигде.

## 2. Инфраструктура

| Что | Где |
|---|---|
| Модель / таблица | `backend/app/models/analytics_event.py` → `analytics_events`: `event_type` (≤60, idx), `session_id` (≤64, nullable), `item_id`/`deal_id` (без FK), `props` JSONB, `created_at`; композитный индекс `(event_type, created_at)` |
| Запись | `backend/app/services/analytics.py::emit()` — в транзакцию вызывающего + анти-ПД guard |
| Session-псевдоним | `analytics.session_hash(token)` = `sha256(token)[:16]` — **подключён (D-60)**: пишется в `feed_loaded`, `giver_confirmed` и во все `client:*`-события (считает сервер из bearer). Carry-over S9+ закрыт. Ротируется с 30-мин токеном → **не** идентификатор юзера/устройства |
| Клиентский канал | `POST /analytics/batch` (D-60): JWT + rate-limit 60/час, `client:`-префикс принудительно, серверные allowlist'ы (событие/screen/tap), `client_event_id`+Valkey-dedup 48ч, `launch_id` = эпизод приложения; мобилка — `mobile/src/lib/telemetry.ts` |
| Retention | строки с `session_id` — 12 мес (`purge_session_analytics`, legal D-60); агрегатные без session_id — вечные (D-34). Сноска о псевдонимной телеметрии добавлена в privacy.md (Цель-6) |
| Миграция | `b2c3d4e5f6a7` (2026-06-27) — та же миграция добавила якоря когорты `items.activated_at` / `items.terminal_at` / `deals.cancelled_at` |
| Готовый SQL | `analytics.py::liquidity_cohort_sql` — единственный заготовленный запрос в репо |

## 3. Что эмитится сейчас

### 3.1 Серверные (D-34 + D-60)

После D-60 добавлены: `sms_sent` · `feed_loaded {feed_mode}` (только 1-я страница, с session_id) · `giver_confirmed` · `item_resubmitted {attempt}` · `tryon_started/succeeded/failed` · `event_seen {event_id}` · `deal_declined` · `deal_cancelled {by: giver|receiver|request_timeout|agreed_timeout}` · `deal_disputed` · `charity_handoff {choice}` · ручные вердикты модерации (`item_moderated:active/rejected {manual: true}`). Исправлено: `deal_completed` теперь на **всех** settle-путях с `props {settled_by: receiver|auto|admin}` (эмит живёт в `_settle_to_giver`), `swipe_right` не инфлируется повтором, `item_moderated:*` пишется в lower() (чтение агрегаций тоже нормализует lower — старые строки в БД остаются как есть).

D-0.36 (SWAP Shop, за `SHOP_FEED_ENABLED`; справочник `analytics.SERVER_SHOP_EVENTS`): `shop_feed_loaded {position, filtered, count}` (только 1-я страница, с session_id) · `shop_favorite_add {product_id, store_id}` / `shop_favorite_remove {product_id}` (только на реальную вставку/удаление) · `shop_out {product_id, store_id, sku}` (session_id = subid — тот же хэш сессии, что ушёл в партнёрскую ссылку и в `shop_out_clicks`; `user_id` ни там, ни здесь) · `onboarding_completed {version, existing}` (первый проход онбординга v2).

### 3.2 Клиентские (D-60, `client:*` через /analytics/batch)

`client:session_end {swipes_take, swipes_skip, feed_mode, screens_visited_count, duration_sec, launch_id}` (одно на эпизод, при уходе в фон; персистится до ACK) · `client:screen_view {screen}` (роуты навигации, дедуп подряд) · `client:feed_opened` · `client:deck_exhausted` · `client:kids_mode_toggled {on}` (метрика D-58) · `client:tap {target}` (allowlist: filter_open, tryon_open, …) · `client:tryon_viewed` · `client:undo` · `client:claim_stub {event, first, shown_ms, reason?}` (D-133, корешок «Хочу забрать» в ленте; числитель конверсии — серверный `deal_requested`, см. [claim-prompt-spec.md §7](claim-prompt-spec.md)). Незнакомое значение сервер тихо дропает (warn-лог) — старый APK не ломает батч. D-0.36 (Shop): `client:shop_card_tap {source}` · `client:shop_swipe_left {dwell_ms}` · `client:shop_filter_applied {…числа/булевы}` · `client:shop_view {position, source}`; экраны `ShopProduct`, `ShopStore`, `ShopFilters` в `CLIENT_SCREENS`.

### 3.3 Исходная таблица D-34-событий

| event_type | Триггер | Ключевые поля |
|---|---|---|
| `sms_verified` | успешный `POST /auth/verify` | props `is_new_user` |
| `account_reactivated` | восстановление soft-deleted аккаунта (D-33) | — |
| `consent_granted` | подача 152-ФЗ согласия (D-28) | props `version, geo_pd, trans_border, platform` |
| `tryon_consent_granted` | point-of-use согласие на примерку (D-37) | props `platform` |
| `item_uploaded` | `POST /items` (только create, resubmit не эмитит) | item_id, props `category_id` |
| `item_moderated:{ACTIVE\|REJECTED\|NEEDS_REVIEW}` | вердикт нейромодерации (воркер) | item_id |
| `item_moderated:needs_review` ⚠️ нижний регистр | sweep зависших PENDING > 2ч (B-53) | item_id |
| `item_reported_recheck:{rejected\|manual\|kept}` | re-check по жалобам | item_id |
| `swipe_right` | `POST /swipes/right` (= favorite, D-18) | item_id |
| `deal_requested` | «Хочу забрать» (T1a) | item_id, deal_id |
| `deal_accepted` | «Принять» (T1b, HOLD) | item_id, deal_id |
| `deal_completed` | «Я забрала» (T3) — **только этот путь**, см. §6 | item_id, deal_id |
| `deal_condition_ok` / `deal_condition_mismatch` | чек состояния при T3 (D-54) | item_id, deal_id |
| `post_dispute_opened` / `post_dispute_resolved` | пост-спор D-59 (открытие / вердикт CRM) | item_id, deal_id |

Левый свайп в `analytics_events` не пишется, но он и не потерян: `POST /swipes/left` кладёт строку в бизнес-таблицу **`swipe_lefts`** (user_id, item_id, created_at — основа «Пропущенных», D-31). Правый — аналогично в `favorites`. Это важно для §7.

## 4. Метрики: полный список

### 4.1 Ликвидность-72ч (метрика №1) — готовый SQL

`analytics.py::liquidity_cohort_sql` — когорты «город × день активации» за 14 дней: из активированных вещей какая доля дошла до `HANDED_OVER` не позднее 72ч от **первой** активации (`activated_at` не сбрасывается при повторной активации — часы честные). Запускать руками в psql к prod. Не подглядывать в когорты моложе 72ч.

Целостность защищена структурно: `CHARITY_PENDING` (D-51) и `REJECTED` изолированы от `HANDED_OVER`; фрод-пост-спор (D-59) не переписывает Item из `HANDED_OVER` — историю/метрику не трогаем.

### 4.2 Считаются кодом автоматически

- **Рейтинг надёжности** (`rating_service.py`, D-13/D-22/D-59): `clamp(5·completed/denominator − rating_penalty, 1..5)`; знаменатель — сделки, дошедшие до AGREED; из числителя выпадает подтверждённый фрод; < 3 сделок → нейтральные 4.0. Хранится в `users.rating`.
- **`feed_score` + сигналы ленты** (`feed_ranking.py` + воркер, cron 5 мин): свежесть/состояние/качество фото/доли favorite и request (со сглаживанием)/Wilson-LB штраф за «влево»/staleness. Сырьё — счётчики на `items` (`favorite_count`, `request_count`, `left_count`, `impressions`). Score и показы **никогда не отдаются клиенту** (poison-field).
- **Авто-hide crowd-rejected**: `impressions ≥ 20 ∧ WilsonLB95(left/impr) ≥ 0.60 ∧ left ≥ 8` → NEEDS_REVIEW.
- **Off-ramp D-51**: ≥7 дней ACTIVE без единого favorite/request → оффер благотворительности (кап 2).

### 4.3 Договорённости с порогами (считать руками)

| Метрика | Порог / красный флаг | Как считать |
|---|---|---|
| **D-59 пост-споры** | >30% удовлетворённых = красный флаг (PM) | SQL по `deals` (§5) |
| **D-53 STOP-метрики модерации** | abandon zero_match > 40% ИЛИ acceptance < 30% за 3 дня → kill-switch | руками по JSONB `items.moderation_meta` (fallback-теги, mismatch_kind) |
| **D-54 condition-mismatch доля** | тюнинг модерации состояния | `deal_condition_mismatch / (ok + mismatch)` по `analytics_events` |
| **Модерация §8** (спека moderation-rework §8) | 10 пунктов ежедневной сводки (доля NEEDS_REVIEW, confidence-гистограммы, overturn-rate, cost/вещь) | сырьё в `moderation_meta` есть, SQL не заготовлены |
| **D-58 переключения Kids-режима в сессии** | ux-гейт: частые интерливы → пересмотреть персистентность | **сейчас никак** — режим живёт в клиентском zustand, телеметрии нет (см. §7) |
| **A/B ленты** (feed-algorithm §12) | switchback по городам, guardrail «доля влево падает» | методология описана, механизма веток нет; baseline — SQL §4.1 |
| **D-55 КПЭ монетизации** (payments §14) | adoption, zero→purchase, channel/package mix | только спека; события `tryon_purchase_*`, `bot_linked` и т.д. появятся с PR-B1. Сам try-on сегодня не эмитит ничего; adoption — руками по `users.tryon_used > 0` |

## 5. Шпаргалка SQL (psql в postgres-контейнере)

```sql
-- Метрика №1: 72ч-ликвидность — скопировать из backend/app/services/analytics.py::liquidity_cohort_sql

-- Воронка сделок за 14 дней
SELECT event_type, count(*) FROM analytics_events
WHERE created_at >= now() - interval '14 days'
  AND event_type IN ('swipe_right','deal_requested','deal_accepted','deal_completed')
GROUP BY 1;

-- Воронка вещи: загрузка → вердикт (join по item_id работает)
SELECT event_type, count(DISTINCT item_id) FROM analytics_events
WHERE created_at >= now() - interval '14 days' AND event_type LIKE 'item_%'
GROUP BY 1;

-- Красный флаг D-59 (>0.30 — плохо)
SELECT round(count(*) FILTER (WHERE post_dispute_outcome = 'FRAUD_CONFIRMED')::numeric
       / nullif(count(*), 0), 2) AS fraud_share
FROM deals WHERE post_dispute_resolved_at IS NOT NULL;

-- «Сколько раз свайпнул за сессию» — УЖЕ отвечается без клиентского кода:
-- свайпы лежат в бизнес-таблицах favorites (take) + swipe_lefts (skip); гэп > 30 мин = новая сессия
WITH sw AS (
  SELECT user_id, created_at, 'take' AS dir FROM favorites
   WHERE created_at >= now() - interval '7 days'
  UNION ALL
  SELECT user_id, created_at, 'skip' FROM swipe_lefts
   WHERE created_at >= now() - interval '7 days'
), marked AS (
  SELECT *, CASE WHEN lag(created_at) OVER w IS NULL
                   OR created_at - lag(created_at) OVER w > interval '30 min'
             THEN 1 ELSE 0 END AS new_session
  FROM sw WINDOW w AS (PARTITION BY user_id ORDER BY created_at)
), sess AS (
  SELECT *, sum(new_session) OVER (PARTITION BY user_id ORDER BY created_at) AS n FROM marked
)
SELECT user_id, n AS session_no, count(*) AS swipes,
       count(*) FILTER (WHERE dir = 'take') AS takes,
       min(created_at) AS started, max(created_at) AS ended
FROM sess GROUP BY user_id, n ORDER BY started DESC;
```

(Запросы к `favorites`/`swipe_lefts` — операционные, по своим prod-таблицам; анонимизационный инвариант касается потока `analytics_events`.)

## 6. Пробелы инвентаризации 2026-07-15 — статус после D-60

**Закрыто D-60:** пп. 1–8 ниже (sms_sent/feed_loaded/giver_confirmed эмитятся; session_id пишется; deal_completed на T6/T8; ручная модерация эмитит; регистр нормализован; swipe_right/resubmit пофиксены) и из п. 9 — try-on, события D-49, отмены/decline/таймауты/споры, charity. **Осталось открытым:** `refresh_token_reuse` (security carry-over M-2, pre-launch) и события монетизации D-55 (придут с PR-B1). Две воронки (sms→verified, feed→swipe) — теперь считаются, но как **агрегатные ratio** (per-record джойн структурно невозможен — BA D-60).

<details><summary>Исходный список пробелов (историческая справка)</summary>

Разрывы против пяти заявленных воронок D-34:

1. **`sms_sent` не эмитится** — воронка «sms_sent→verified» без входа.
2. **`feed_loaded` не эмитится** — конверсия «лента→свайп» без знаменателя.
3. **`giver_confirmed` не эмитится** — шаг T2 восстановим только из `deals.giver_confirmed_at`.
4. **`session_id` всегда NULL** — session-склейка воронок невозможна (официальный перенос S9+).

Искажения существующих событий:

5. **`deal_completed` пишется только на T3** (receiver-confirm). T6-авто-закрытие и админ-вердикт «в пользу отдающего» completions НЕ эмитят — воронка недосчитывает как раз молчащих получателей (WS `deal:completed` при этом уходит на всех трёх путях — расхождение WS vs analytics).
6. **Ручная модерация (CRM approve/reject) не эмитит терминальный вердикт** — вещь из NEEDS_REVIEW для аналитики «зависает» навсегда.
7. **Регистровая коллизия**: `item_moderated:needs_review` (sweep, нижний регистр) vs `item_moderated:NEEDS_REVIEW` (вердикт-путь) — GROUP BY разъедется; при чтении нормализовать `lower(event_type)`.
8. **`swipe_right` инфлируется** идемпотентным повтором (emit вне `if inserted`), **`item_uploaded`** не пишется на resubmit (числитель модерации > знаменателя загрузок).
9. Без телеметрии вообще: try-on (adoption неизмерим до D-55 PR-B*), офлайн-эвенты D-49, отмены/decline/таймауты/первичные споры (T1c/T4/T5/T7/T8), charity off-ramp, `refresh_token_reuse` (security carry-over M-2).

Фиксы дешёвые (досыпать emit'ов + `lower()`/гварды), но это изменение аналитики → по HARD RULE #1 перед реализацией — прогон `product-manager` + `business-analyst`. *(Прогнано и реализовано — D-60.)*

</details>

## 7. Клиентские события с мобилки — РЕАЛИЗОВАНО (D-60)

План ниже воплощён с правками гейтов (PM+BA+legal, все APPROVE_WITH_CHANGES): batch-эндпоинт и `telemetry.ts` живут, session_id считает сервер, `launch_id` обязателен, `client:session_end` персистится до ACK, DAU в CRM — из операционных таблиц (не session_id). Детали контракта — §2-таблица и D-60. Исходное обоснование:

**Сейчас в мобилке аналитики нет** (ни SDK — их и нельзя, D-34; ни собственной). Но канал клиент→сервер уже существует и проверен: `POST /client-logs` (`backend/app/api/client_logs.py` — JWT, rate-limit 30/час, батчи ≤20) + очередь `mobile/src/lib/clientLog.ts` (fire-and-forget, flush по таймеру). Он пишет в **логи**, не в БД — как транспортный шаблон годится, как хранилище аналитики нет.

**Шаг 0 — уже работает без кода.** «Сколько раз свайпнул до закрытия» ≈ SQL из §5: оба направления свайпа давно лежат в бизнес-таблицах. Чего SQL не даст: точную границу «ушёл в фон», просмотры без свайпа, client-only события (открыл ленту, доскроллил деку, время на карточке, переключение Kids-режима — метрика D-58).

**Шаг 1 — рекомендованная реализация** (когда захочется client-only событий):

- **Backend (~70 строк)**: `POST /analytics/batch` по образцу client_logs → пишет через существующий `analytics.emit()` в существующую таблицу (миграция не нужна). Обязательно: `event_type` только с принудительным префиксом **`client:`** (иначе клиент сможет подделывать серверные воронки — `deal_completed` и т.п.); rate-limit ~60/час; `session_id` считает **сервер** через уже готовый `session_hash(token)` — заодно закрывается carry-over S9+.
- **Mobile (~60 строк)**: `src/lib/telemetry.ts` — копия паттерна `clientLog.ts`; flush по таймеру и по `AppState → 'background'` (listener в `App.tsx` — это и есть граница «закрыл приложение»); в props — свой `launch_id` (uuid на cold start) для гранулярности «за запуск».
- **Первые события-кандидаты**: `client:session_end {swipes_take, swipes_skip, feed_mode}` (одним событием на сессию — дёшево по трафику и rate-limit'у), `client:feed_opened`, `client:deck_exhausted`, `client:kids_mode_toggled` (закрывает неизмеримую метрику ux-гейта D-58).
- **Рамки те же**: RF-БД, no-PD guard энфорсится существующим кодом, события обезличены. Юридических/архитектурных блокеров нет.
- **Процесс**: новый эндпоинт + расширение аналитики = фича → HARD RULE #1 (`product-manager` + `business-analyst`) перед кодом.
