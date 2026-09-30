# SWAP — Механизм сделки (Favorites → Request → Accept → двухфазное подтверждение + спор)

> **Сверено с кодом 2026-09-29.** Построено целиком: T1a–T8 работают; T5 снят (D-141); сверх схемы в коде есть пост-спор после авто-зачёта (D-59), снятие вещи хозяйкой (D-23) и модератором (D-103), квота честных отмен (D-81). Это линия «Даром», вторая после Shop ([positioning.md](../positioning.md)). Источник правды — `backend/app/services/deal_service.py`, воркер — `backend/app/workers/deal_timeout.py`.
>
> Зафиксировано после HARD RULE #1 gate
> (`product-manager` + `business-analyst` + `ux-researcher`, все три — `approve_with_changes`) + owner-финализация, **2026-06-27**.
> Источник: owner-вводные 2026-06-27 + owner-выбор **accept-gate** (см. §7 R1).
> Решения — [DECISIONS.md](../DECISIONS.md) D-18…D-22 (амендят D-07/D-08/D-09/D-12), дальше D-23, D-54, D-59, D-81, D-97, D-103, D-129, D-133, D-141. Это «блок-схема», которую owner просил нарисовать.

> ⚠️ **Owner-amendment 2026-06-27:** ранняя формулировка «на момент клика «Хочу забрать» вещь уходит из выдачи И морозятся баллы» **заменена** на accept-gate: клик = **запрос** (вещь уходит из ленты, но **холда ещё нет**); резерв + холд ставятся, **когда Маша примет**. Причина — защита отдающей (женская аудитория, встреча вживую): Маша вет́ит, к кому поедет, *до* привязки баллов, а отказ небезопасному — **без штрафа**. Сознательно принят более медленный путь к 72ч-ликвидности.

---

## 0. Что меняется по сравнению со старой моделью (история пивота D-18)

| Слой | Было (Sprint 3 built / Sprint 4-5 planned) | Стало (этот пивот) |
| --- | --- | --- |
| Свайп вправо | `Interest(ACTIVE)` + **HOLD сразу** | **`Favorite`** (избранное), **без холда**, вещь видна всем |
| Кто инициирует | Отдающий выбирает из N (ChooseReceiver) | **Получатель** жмёт «Хочу забрать» → **запрос**, first-come на слот |
| Accept-gate | — | **Маша принимает/отклоняет** запрос, видя профиль Лены (рейтинг/сделки) |
| Когда вещь уходит из ленты | при выборе получателя | **при запросе** (item→PENDING_ACCEPTANCE) |
| Когда морозятся баллы | на свайпе | **когда Маша примет** (REQUESTED→AGREED) |
| Подтверждение передачи | single-party «Я отдал» → CREDIT (D-12) | **двухфазное**: Маша «Я отдала» → Лена «Я забрала» → расчёт |
| Защита от no-show | — | accept-gate (для Маши) + 72ч авто-зачёт + кнопка «проблема» (спор) |
| ChooseReceiver, `Interest` | планировался / built | **удаляются** → `Favorite` + Request/Accept-на-Deal |

`SwipeLeft` — без изменений. **Списание Лены (burn) и награда Маши (mint) — независимые ветки журнала** (D-07; обе = `price_points` для MVP, развязаны для будущего тюнинга).

---

## 1. Блок-схема сделки

```
        ЛЕНТА   свайп вправо → ☆ Избранное (без холда, вещь видна всем)
                                  │  Лена: «Хочу забрать»  (first-come на слот)
                                  ▼
        ┌─────────────────────────────────────────────────────────────────┐
        │ REQUEST (atomic: SELECT item FOR UPDATE, re-check ACTIVE → 409)   │
        │  • Deal(REQUESTED)  • БЕЗ холда  • item ACTIVE→PENDING_ACCEPTANCE │
        │  • вещь уходит из ленты у других · удалить Favorite Лены          │
        └────────────────────────────────┬─────────────────────────────────┘
                                         ▼
                    ┌──────────────────────────────────────┐
   Маша «Отклонить» │            REQUESTED                  │  таймаут окна ~6ч
   ИЛИ таймаут ◄────│  Маша видит профиль Лены (рейтинг,    │──► авто-отклон
   (T1c)            │  N сделок) → принять / отклонить       │    (T1c)
   item→ACTIVE      └──────────────────┬───────────────────┘
   Deal→CANCELLED                      │ Маша «Принять» (T1b)
   без штрафа, без холда               ▼
                    ┌──────────────────────────────────────────────────────┐
                    │ ACCEPT (atomic: advisory-lock(Лена) + balance-check)  │
                    │  • HOLD(−P) Лене   • item PENDING_ACCEPTANCE→RESERVED  │
                    │  • Deal REQUESTED→AGREED · открыть чат                 │
                    │  • баланс<P (Лена потратила) → 422, вещь в ленту       │
                    └──────────────────────────┬─────────────────────────────┘
                                              ▼
   Маша/Лена «Отменить» ◄────┐  ┌────────────────────┐  ┌────► «проблема» (любая)
        (T4a, штраф D-22)    │  │      AGREED        │  │         (T7)
        ▼                    └──│ вещь скрыта, холд,  │──┘            │
  ┌─────────────┐               │ чат                 │               │
  │  CANCELLED  │   72ч оба     └─────────┬──────────┘               │
  │ RELEASE Лене│   молчат  ◄─────────────┤ (T5 снят, D-141)            │
  │ item→ACTIVE │               Маша:«Я отдала» (T2)                 ▼
  │ no CREDIT   │                         ▼                   ┌──────────────┐
  └─────────────┘            ┌──────────────────────────┐     │   DISPUTED   │
        ▲ Лена «Отменить»────│     GIVER_CONFIRMED       │────►│ ручная       │
        │  (T4b)             │  кнопка Лены «Я забрала»  │     │ модерация    │
        │                    │  активна; таймер 72ч идёт │     │ (таймер       │
        │                    └────────────┬──────────────┘     │  заморожен)   │
        │                    Лена:«Я забрала» (T3)             └──────┬───────┘
        │                    ИЛИ 72ч молчание → авто (T6)             │
        │                                 ▼                    ┌──────┴───────┐
        │                    ┌────────────────────────────┐    │ в пользу Маши │──► COMPLETED
        └── «проблема» ──────│        COMPLETED           │◄───┤ в пользу Лены │──► CANCELLED
            (T7)             │  CREDIT(+P)→Маше (mint)     │    └──────────────┘    (RELEASE+
                             │  HOLD(−P) Лены = burn (D-07)│                        Маше −rating)
                             │  item→HANDED_OVER · рейтинг+ │
                             └────────────────────────────┘
```

---

## 2. Состояния Deal

| Состояние | Смысл | Действия |
| --- | --- | --- |
| `REQUESTED` | Лена запросила; **холда нет**; вещь out-of-feed; ждём Машу | Маша: «Принять» / «Отклонить» (без штрафа) · Лена: отозвать запрос |
| `AGREED` | Маша приняла → HOLD поставлен, item RESERVED, чат | Маша: «Я отдала» · обе: «Отменить» · обе: «проблема» |
| `GIVER_CONFIRMED` | Маша «Я отдала», ждём Лену; таймер 72ч | Лена: «Я забрала» (активна) · Лена: «Отменить» · обе: «проблема» |
| `DISPUTED` | спор → ручная модерация; таймеры/HOLD заморожены | модератор: → COMPLETED / → CANCELLED |
| `COMPLETED` | расчёт. **Терминал.** | Лена: «Вещь не получена?» — только после авто-зачёта T6, окно 72ч (D-59) |
| `CANCELLED` | отказ Маши / отзыв Лены / отмена / таймаут / спор-за-Лену / снятие вещи. **Терминал.** | — |

Поля `Deal` (`backend/app/models/deal.py`): `accepted_at?`, `giver_confirmed_at?`, `receiver_confirmed_at?`, `disputed_at?`, `cancelled_at?`, `cancelled_by?` (NULL = закрыло время или модератор), `cancel_reason?` (`DealCancelReason`: `GIVER_DECLINE`, `INSUFFICIENT_BALANCE`, `REQUEST_TIMEOUT`, `RECEIVER_WITHDRAW`, `USER_CANCEL_PRE_MEET`, `USER_CANCEL_POST_CONFIRM`, `DISPUTE_RECEIVER`, `OWNER_WITHDREW`, `MODERATOR_TAKEDOWN`; `AGREED_TIMEOUT` только в старых строках), `rating_exempt` (квота честных отмен, D-81), `settled_by?`/`settled_at?` (`RECEIVER`/`AUTO`/`ADMIN`, D-59), `post_dispute_*` (D-59), `giver_read_up_to`/`receiver_read_up_to` (непрочитанное в чате, D-110).
**Partial unique** `uq_deal_live_item`: `(item_id) WHERE status <> 'CANCELLED'` — одна не-отменённая сделка на вещь (single-slot, включая COMPLETED), но **новый запрос разрешён после отказа/отмены**.
`ItemStatus.PENDING_ACCEPTANCE` (ACTIVE→PENDING_ACCEPTANCE на запросе; →RESERVED на accept; →ACTIVE на decline/timeout/отзыв). Снятая хозяйкой вещь уходит в `WITHDRAWN` (D-23), снятая модератором — в `REJECTED` (D-103).

---

## 3. Переходы (триггер · guard · журнал · item · рейтинг)

### T1a · request → `REQUESTED` (Лена «Хочу забрать»)
`POST /items/{id}/request` (роутер `api/items.py`: пустое имя → 403 `profile_name_required`, rate-limit D-04 → 429; `?source=` — вход для аналитики, D-133). Atomic (`SELECT item FOR UPDATE`; пара заблокирована → 404, D-63; своя живая сделка → 409 `already_requested{mine:true}`, чужая при PENDING_ACCEPTANCE → 409 `already_requested{mine:false}`, иной не-ACTIVE статус → 409 `item_not_available`; своя вещь → 422; хозяйка удалила аккаунт → 409 `owner_unavailable`, B-85): Deal(REQUESTED) · **журнал: ничего** · item→PENDING_ACCEPTANCE (out-of-feed) · удалить Favorite · `request_count += 1` · `users.request_hint_seen_at` на первой заявке. **Жёсткий чек баллов на request (B-17 + D-97):** `balance − Σ цен живых REQUESTED-заявок Лены < P` → 422 `insufficient_points` («…N свободно (M в других заявках)», `details{need,free,committed}`) — «баллы как тормоз» срабатывает сразу, а не у Маши на принятии; заявки без холда резервируются этим гардом. С 2026-09-03 гард считается под `pg_advisory_xact_lock(Лена)` (D-133), TOCTOU двух параллельных заявок закрыт; accept остаётся финансовым бэкстопом. Потолка числа живых заявок нет. WS `deal:requested`→Маше (с профилем Лены) + пуш. Подробный контракт ошибок — [claim-prompt-spec.md](claim-prompt-spec.md) §3.2.

### T1b · `REQUESTED` → `AGREED` (Маша «Принять»)
Guard `status==REQUESTED & current==giver`. Atomic (`advisory_lock(Лена)` + balance-check): `HOLD(−P, key=hold:deal:{id})` Лене · item PENDING_ACCEPTANCE→RESERVED · `accepted_at=now()` · системное сообщение в чат. **Баланс Лены < P** (потратила за время ожидания) → **422 `receiver_insufficient`**, item→ACTIVE, Deal→CANCELLED (`INSUFFICIENT_BALANCE`), Маше «У получателя не хватило баллов — вещь вернулась в ленту.». WS `deal:accepted`→Лене (чат открыт) + пуш.

### T1c · `REQUESTED` → `CANCELLED` (Маша «Отклонить» ИЛИ таймаут окна ~6ч)
**Без штрафа, без холда** (холда и не было). item PENDING_ACCEPTANCE→ACTIVE (назад в ленту, re-claimable любым, включая ту же Лену). Отклонение (`GIVER_DECLINE`): WS `deal:declined`→Лене с названием вещи, тост «„{вещь}“ пока не отдают. Загляни в ленту за другими.» + пуш. Таймаут (`REQUEST_TIMEOUT`, окно `deal_request_timeout_hours=6`, крон `run_deal_timeouts` каждые 5 минут): WS и пуш `deal:cancelled` обеим; за час до сгорания — пуш `deal:request_expiring` Маше (D-129). *Таймаут → авто-отклон (Маша не авто-коммитится на встречу), вещь не теряется — возвращается в пул.*

### T1d · `REQUESTED` → `CANCELLED` (Лена «Отменить заявку», D-97)
Guard `status==REQUESTED & current==receiver`. **Без последствий:** журнал пуст (холда не было), рейтинг цел (`accepted_at NULL` → вне знаменателя обеих сторон), квота честных отмен не тратится. `cancel_reason=RECEIVER_WITHDRAW`, item PENDING_ACCEPTANCE→ACTIVE (назад в ленту, re-claimable). Идемпотентный CANCELLED-шорткат ДО записи причины — поздний повтор не переписывает REQUEST_TIMEOUT/GIVER_DECLINE. WS `deal:cancelled`→ТОЛЬКО Маше (зеркало T1c: инициатор получает REST-ответ; accept-карточка исчезает, тап по устаревшей → 409). Отдельная функция `withdraw()` (не ветка `cancel()` — у того RELEASE+штрафы). Анти-грифинг цикла «заявка прячет вещь → отозвал → повторил» — существующий rate-limit request'а (D-04).

### T2 · `AGREED` → `GIVER_CONFIRMED` (Маша «Я отдала»)
`status==AGREED & current==giver`; `SELECT deal FOR UPDATE` (идемпотентно). **Журнал: ничего.** `giver_confirmed_at=now()`, старт таймера T6. WS `deal:giver_confirmed` обеим (включает кнопку Лены), пуш только Лене. Напоминания Лене по GIVER_CONFIRMED — на 4/24/48/71 ч (`deal_reminder_hours`), пуш только на 4 и 71.

### T3 · `GIVER_CONFIRMED` → `COMPLETED` (Лена «Я забрала»)
`status==GIVER_CONFIRMED & current==receiver`; если `AGREED` → 422 `giver_not_confirmed`. Atomic (`advisory_lock(Маша)`): `CREDIT(+P, key=credit:deal:{id})` Маше (mint) · HOLD Лены остаётся (burn) · item→HANDED_OVER · рейтинги · status→COMPLETED · `settled_by=RECEIVER`. Необязательное тело `{condition_ok}` — ответ «вещь как на фото?»: `false` → штраф рейтингу Маши `condition_mismatch_penalty=0.15`, сеттлмент не меняется (D-54). WS `deal:completed` обеим (Маше с `credit`), пуш только Маше.

### T4a · `AGREED` → `CANCELLED` (любая сторона «Отменить»)
`RELEASE(+P, key=release:deal:{id})` Лене · item→ACTIVE · **no CREDIT** · `cancel_reason=USER_CANCEL_PRE_MEET` · системное сообщение в чат · WS `deal:cancelled` обеим, пуш только второй стороне. Рейтинг: Маша 0 (`giver_cancel_penalty`, амендмент D-81 2026-08-03; было −0.1) / Лена −0.05 (`receiver_cancel_penalty`). **Квота честных отмен** (D-81): пока у отменившего не больше `free_cancels_quota=2` амнистированных отмен за `free_cancels_window_days=30`, сделка помечается `rating_exempt`, штрафа нет и в знаменатель рейтинга она не идёт; контрагенту чужая отмена не засчитывается никогда.

### T4b · `GIVER_CONFIRMED` → `CANCELLED` (**только Лена**)
Маша после «Я отдала» отменить не может (sequencing) → 422 `giver_cannot_cancel`. Эффект как T4a, но `USER_CANCEL_POST_CONFIRM`: квоты нет, Лена −0.05, сделка идёт в знаменатель обеим.

### T5 · `AGREED` → `CANCELLED` (backstop-таймаут 72ч, worker) — **СНЯТ, D-141 (owner 2026-09-08)**
Было: оба молчат 72ч от `accepted_at` → авто-отмена, RELEASE Лене, item→ACTIVE, Лена −0.05. Стало: AGREED живёт до «Отменить» любой из сторон (T4a); воркер AGREED не трогает, штрафа за молчание нет. Напоминания 24/60ч обеим сторонам остались (owner 2026-08-03), они теперь единственный толчок к «Отменить»; после лестницы — раз в сутки бессрочно, пушем тоже (амендмент D-141 от 2026-09-09, `deal_agreed_reminder_hours`, `due_agreed_reminders`). Старые строки с `cancel_reason=AGREED_TIMEOUT` и ключ `release:deal:{id}:timeout` остаются в журнале как история.

### T6 · `GIVER_CONFIRMED` → `COMPLETED` (авто-зачёт 72ч, worker) — **в пользу Маши**
Маша подтвердила, Лена `deal_giver_confirmed_timeout_hours=72` **не подтвердила И не оспорила** → авто-завершение: `CREDIT(+P, key=credit:deal:{id})` Маше · HOLD Лены = burn · item→HANDED_OVER · `receiver_confirmed_at=now()`(система) · `settled_by=AUTO` · системное сообщение в чат. Вещь, выведенную из оборота (снята хозяйкой или модератором), T6 не закрывает. Рейтинг обеим пересчитывается как по завершённой сделке, штрафа Лене нет. WS и пуш `deal:completed` обеим. *Тот же ключ что в T3 → `ON CONFLICT` от двойного CREDIT.*

### T6b · пост-спор после авто-зачёта (D-59)
Только `settled_by=AUTO`, окно `post_dispute_window_hours=72` от `settled_at`. Лена «Вещь не получена?» (`POST /deals/{id}/post-dispute`) → флаг + очередь модератору, деньги и статус не трогаются, one-shot. Вердикт в CRM (`POST /admin/deals/{id}/post-dispute/resolve`): `REJECTED` — ничего не движется; `FRAUD_CONFIRMED` — DEBIT Маше не ниже нуля, полный RELEASE Лене, штраф −1.0 + бан, сделка выпадает из completed-числителя рейтинга Маши. Сделка остаётся COMPLETED, вещь HANDED_OVER.

### T7 · `AGREED`/`GIVER_CONFIRMED` → `DISPUTED` (любая «проблема»)
`disputed_at=now()`, таймер T6 **заморожен**, HOLD Лены заморожен, item RESERVED, **no CREDIT** → ручная очередь. («Out» Лены, если Маша соврала про передачу.) WS `deal:disputed` обеим, пуша нет сознательно (D-129). Вещь с живым спором нельзя ни снять хозяйке, ни снять модератору (423).

### T8 · `DISPUTED` → `COMPLETED` / `CANCELLED` (модератор, `POST /admin/deals/{id}/resolve`)
- **В пользу Маши:** `CREDIT(+P, key=credit:deal:{id})` · item→HANDED_OVER · COMPLETED · `settled_by=ADMIN` (пост-спор недоступен).
- **В пользу Лены:** `RELEASE(+P, key=release:deal:{id}:dispute)` Лене · item→ACTIVE · CANCELLED (`DISPUTE_RECEIVER`) · **Маше штраф рейтинга** `fraud_rating_penalty=1.0` + бан `fraud_ban_days=30` (`banned_until`, D-22).

### T9 · снятие вещи с живой сделкой (D-23 хозяйкой / D-103 модератором)
`deal_service.cascade_delete_item` / `moderator_takedown_item`: живой DISPUTED блокирует (423); REQUESTED закрывается без журнала, AGREED/GIVER_CONFIRMED — `RELEASE` Лене (ключи `:cascade` / `:takedown`), CREDIT нет. Хозяйка: вещь→`WITHDRAWN`, `OWNER_WITHDREW`, отмена тратит её квоту честных отмен, Лене сделка не засчитывается. Модератор: вещь→`REJECTED` с причиной, `MODERATOR_TAKEDOWN`, `cancelled_by=NULL`, рейтинг амнистирован обеим безусловно. Уже отданную (HANDED_OVER) вещь не снимает никто (409).

---

## 4. Поток баллов (D-07 сохранён; burn/mint — независимые ветки)

Лена B, цена P, Маша M. **Во время `REQUESTED` баланс Лены не тронут** (холда нет) — но request-гард (D-97) резервирует цены живых заявок: новые «Хочу забрать» проходят только в пределах `B − Σ REQUESTED`. `GET /points/balance` отдаёт этот резерв полем `committed`.

| Путь | Журнал | Лена | Маша |
| --- | --- | --- | --- |
| отказ/таймаут на REQUESTED (T1c) / отзыв Лены (T1d) | — | B | M |
| happy (принять→отдала→забрала) / авто-зачёт T6 / спор-за-Машу | HOLD(−P) Лене (burn) ; CREDIT(+P) Маше (mint) | B−P | M+P |
| отмена после accept (T4a/T4b; T5 снят D-141) / спор-за-Лену / снятие вещи после accept (T9) | HOLD(−P)→RELEASE(+P) Лене | B | M |
| авто-зачёт, потом пост-спор `FRAUD_CONFIRMED` (T6b) | HOLD Лене, CREDIT Маше, затем DEBIT Маше (не ниже нуля) и RELEASE Лене | B | M+P−min(P, баланс Маши) |

`balance = Σ amount`. Списание Лены (burn) и награда Маши (mint) — отдельные idempotency-keyed строки → отмена/спор разносятся независимо. Двойной CREDIT/RELEASE невозможен (key + status-guard под локом).

---

## 5. Защита обеих сторон от no-show (ядро owner-запроса)

**Маша (отдающая) защищена:**
- **Accept-gate (T1b):** видит профиль/рейтинг Лены *до* привязки баллов и встречи; небезопасному — «Отклонить» **без штрафа** (T1c). Это разрешает конфликт «отмена = штраф за безопасность».
- В `AGREED` (Лена забронировала и пропала) — «Отменить» → вещь в ленту, баллы Лене назад. Маше штрафа нет, в её знаменатель рейтинга сделка идёт только сверх квоты честных отмен. Лене рейтинг не трогается вовсе: отменила не она, а чужая отмена по D-81 не засчитывается. Эта инверсия («пропавшая выходит чище отменившей») известна и отложена владельцем — T-14 в [TECHDEBT.md](../TECHDEBT.md).
- В `GIVER_CONFIRMED` (Маша честно отдала, Лена молчит) — 72ч авто-зачёт (T6) **в её пользу** → CREDIT. Закрывает «получила вещь → молчу → верну баллы».

**Лена (получатель) защищена:**
- До accept баллы **не заморожены** — отказ Маши/таймаут ничего ей не стоят.
- В `AGREED` Лена «Отменить» в любой момент → полный RELEASE.
- Маша не получит CREDIT без передачи (CREDIT только в COMPLETED / авто-зачёт при молчании Лены).
- **Если Маша соврала «Я отдала»:** Лена жмёт **«проблема»** (не «забрала») → DISPUTED → модерация → в её пользу: возврат + штраф Маше. Пропустила 72ч и сделка закрылась авто-зачётом — ещё 72ч на «Вещь не получена?» (T6b, D-59).

**Развилка справедливости:** молчание Лены → в пользу Маши (публично подтвердила); **возражение** («проблема») → в пользу Лены (спор). Кнопка «проблема» **гасит таймер авто-зачёта**. Sequencing («забрала» только после «отдала») → нет deadlock-ожидания.

---

## 6. Сущности (FR-уровень)

### `Favorite` (новая)
`id`, `user_id`, `item_id`, `created_at`. `UNIQUE(user_id,item_id)` (повтор → `ON CONFLICT DO NOTHING`), `INDEX(item_id)`, **без холда**. «Забрали (не тобой)» — деривация (item.status + наличие своего Deal), не колонка. При запросе своя Favorite-строка удаляется.

### `Interest` — **удалена** (модели и `interest_service` в коде нет; заменена Favorite + Request/Accept-на-Deal).

### `Deal`
`id`, `item_id`, `giver_id`, `receiver_id`, `status` (REQUESTED/AGREED/GIVER_CONFIRMED/DISPUTED/COMPLETED/CANCELLED), `created_at` + поля из §2. Чат — `ChatMessage.deal_id`. **Partial unique** `uq_deal_live_item`: `(item_id) WHERE status <> 'CANCELLED'`.

### `Item` — `+ItemStatus.PENDING_ACCEPTANCE` (ACTIVE↔PENDING_ACCEPTANCE↔RESERVED).
### `PointsTransaction` — `+related_deal_id` (audit).

---

## 7. Owner-решения (2026-06-27) + остаточный тюнинг

| # | Вопрос | Решение |
| --- | --- | --- |
| **R1** | first-come vs giver-accept | **Accept-gate** (owner-выбор): клик = запрос (вещь out-of-feed, без холда); резерв+холд при «Принять» Маши; отказ — без штрафа. *Заменяет ранний «мгновенный reserve».* |
| **R2** | молчание Лены после «отдала» | **Авто-зачёт в пользу Маши** (owner-locked) |
| **R3** | таймауты сделки | **72ч** на GIVER_CONFIRMED-авто-зачёт (T6); AGREED-backstop (T5) снят D-141 |
| **R8** | спор | **DISPUTED в MVP**, кнопка «проблема» у каждой, → ручная модерация, два выхода (T8) |
| R-new | **таймаут окна accept** (REQUESTED) | старт **~6ч** → авто-отклон (вещь в ленту, Маша не авто-коммитится). Тюнинг по фидбеку. |
| R4 | штраф-матрица (D-22, заменяет D-09) | giver-cancel(после accept) **0** (амендмент D-81 2026-08-03, было −0.1) · receiver-cancel −0.05 · обе — только сверх квоты честных отмен 2 за 30 дней · decline-на-REQUESTED 0 · receiver-no-confirm 0 · «состояние хуже, чем на фото» Маше −0.15 (D-54) · fraud-в-споре Маше **−1.0 + бан 30 дней** (owner). Всё в `config.py` |
| R5 | rate-limit | перенесён со свайпа на `request` (`enforce_request`, ключи `swipe_rate_*`: 20 заявок/час на человека, 10 за 5 минут, 100/час с IP). Свайпы в избранное с включённым сбором сигналов ленты имеют только анти-DoS-потолок 90/мин и 3000/сутки (`swipe_signal_rate_*`) |
| R6 | видит ли Маша «N в избранном» | MVP: приватно (в `ItemRead` счётчика нет) |
| R7 | вкладка | было «Заявки» → «Избранное» + сегменты. Сейчас (D-147, флаг `FAVORITES_TRAY = true` в `mobile/src/lib/favoritesLayout.ts`) экран «Избранное» один скролл с лотком «Свопы» сверху; сделки — стек-экран `SwapsScreen` |

---

## 8. Re-scope спринтов (история, всё ниже построено; T5 потом снят D-141)

- **Sprint 4** → «Favorites + Request/Accept + Deal»: удалить ChooseReceiver/`/interests/{id}/choose`/mass-release; добавить `Favorite` + `POST /items/{id}/request` + `POST /deals/{id}/accept` + `POST /deals/{id}/decline` + `ItemStatus.PENDING_ACCEPTANCE` + `FavoritesScreen` + accept-карточка с профилем Лены; правка Sprint-3 (`swipes.py`, `interest_service.py`, mobile-дек, header баланса).
- **Sprint 5** → двухфазный `giver-confirm` + `receiver-confirm` + **DISPUTED + кнопка «проблема» + очередь модерации** + авто-зачёт-воркер.
- **Sprint 6** → `deal_timeout` (accept-окно ~6ч + 72ч AGREED-backstop + 72ч GIVER_CONFIRMED-авто-зачёт), заморозка таймеров на DISPUTED.
</content>
