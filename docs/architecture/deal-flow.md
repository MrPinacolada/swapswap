# SWAP — Механизм сделки (Favorites → Request → Accept → двухфазное подтверждение + спор)

> **Статус: owner-locked core, pending-confirm на тюнинге (см. §7).** Зафиксировано после HARD RULE #1 gate
> (`product-manager` + `business-analyst` + `ux-researcher`, все три — `approve_with_changes`) + owner-финализация, **2026-06-27**.
> Источник: owner-вводные 2026-06-27 + owner-выбор **accept-gate** (см. §7 R1).
> Решения — [DECISIONS.md](../DECISIONS.md) D-18…D-22 (амендят D-07/D-08/D-09/D-12). Это «блок-схема», которую owner просил нарисовать.

> ⚠️ **Owner-amendment 2026-06-27:** ранняя формулировка «на момент клика «Хочу забрать» вещь уходит из выдачи И морозятся баллы» **заменена** на accept-gate: клик = **запрос** (вещь уходит из ленты, но **холда ещё нет**); резерв + холд ставятся, **когда Маша примет**. Причина — защита отдающей (женская аудитория, встреча вживую): Маша вет́ит, к кому поедет, *до* привязки баллов, а отказ небезопасному — **без штрафа**. Сознательно принят более медленный путь к 72ч-ликвидности.

---

## 0. Что меняется по сравнению со старой моделью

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
| `COMPLETED` | расчёт. **Терминал.** | — |
| `CANCELLED` | отказ Маши / отмена / таймаут / спор-за-Лену. **Терминал.** | — |

Поля `Deal`: `accepted_at?`, `giver_confirmed_at?`, `receiver_confirmed_at?`, `disputed_at?`.
**Partial unique** `(item_id) WHERE status NOT IN ('CANCELLED')` — один живой Deal на вещь (single-slot), но **новый запрос разрешён после отказа/отмены** (как partial-unique у старого Interest).
Новый `ItemStatus.PENDING_ACCEPTANCE` (ACTIVE→PENDING_ACCEPTANCE на запросе; →RESERVED на accept; →ACTIVE на decline/timeout).

---

## 3. Переходы (триггер · guard · журнал · item · рейтинг)

### T1a · request → `REQUESTED` (Лена «Хочу забрать»)
Atomic (`SELECT item FOR UPDATE`, re-check ACTIVE → иначе 409 «уже ждёт подтверждения / забрали»): Deal(REQUESTED) · **журнал: ничего** · item→PENDING_ACCEPTANCE (out-of-feed) · удалить Favorite. **Жёсткий чек баллов на request (B-17 + D-97):** `balance − Σ цен живых REQUESTED-заявок Лены < P` → 422 `insufficient_points` («…N свободно (M в других заявках)») — «баллы как тормоз» срабатывает сразу, а не у Маши на принятии; заявки без холда резервируются этим гардом. Read-only (без advisory-lock, TOCTOU принят) — авторитетен по деньгам всё равно accept. WS `deal:requested`→Маше (с профилем Лены).

### T1b · `REQUESTED` → `AGREED` (Маша «Принять»)
Guard `status==REQUESTED & current==giver`. Atomic (`advisory_lock(Лена)` + balance-check): `HOLD(−P, key=hold:deal:{id})` Лене · item PENDING_ACCEPTANCE→RESERVED · `accepted_at=now()`. **Баланс Лены < P** (потратила за время ожидания) → **422**, item→ACTIVE, Deal→CANCELLED, Маше «у получателя не хватило баллов». WS `deal:accepted`→Лене (чат открыт).

### T1c · `REQUESTED` → `CANCELLED` (Маша «Отклонить» ИЛИ таймаут окна ~6ч)
**Без штрафа, без холда** (холда и не было). item PENDING_ACCEPTANCE→ACTIVE (назад в ленту, re-claimable любым, включая ту же Лену). WS `deal:declined`→Лене (мягко: «Маша пока не готова отдать тебе»). *Таймаут → авто-отклон (Маша не авто-коммитится на встречу), вещь не теряется — возвращается в пул.*

### T1d · `REQUESTED` → `CANCELLED` (Лена «Отменить заявку», D-97)
Guard `status==REQUESTED & current==receiver`. **Без последствий:** журнал пуст (холда не было), рейтинг цел (`accepted_at NULL` → вне знаменателя обеих сторон), квота честных отмен не тратится. `cancel_reason=RECEIVER_WITHDRAW`, item PENDING_ACCEPTANCE→ACTIVE (назад в ленту, re-claimable). Идемпотентный CANCELLED-шорткат ДО записи причины — поздний повтор не переписывает REQUEST_TIMEOUT/GIVER_DECLINE. WS `deal:cancelled`→ТОЛЬКО Маше (зеркало T1c: инициатор получает REST-ответ; accept-карточка исчезает, тап по устаревшей → 409). Отдельная функция `withdraw()` (не ветка `cancel()` — у того RELEASE+штрафы). Анти-грифинг цикла «заявка прячет вещь → отозвал → повторил» — существующий rate-limit request'а (D-04).

### T2 · `AGREED` → `GIVER_CONFIRMED` (Маша «Я отдала»)
`status==AGREED & current==giver`; `SELECT deal FOR UPDATE` (идемпотентно). **Журнал: ничего.** `giver_confirmed_at=now()`, старт таймера T6. WS `deal:giver_confirmed`→Лене (включает её кнопку).

### T3 · `GIVER_CONFIRMED` → `COMPLETED` (Лена «Я забрала»)
`status==GIVER_CONFIRMED & current==receiver`; если `AGREED` → 422 «сначала отдающий подтверждает». Atomic (`advisory_lock(Маша)`): `CREDIT(+P, key=credit:deal:{id})` Маше (mint) · HOLD Лены остаётся (burn) · item→HANDED_OVER · рейтинги · status→COMPLETED. WS `deal:completed` обеим.

### T4a · `AGREED` → `CANCELLED` (любая сторона «Отменить»)
`RELEASE(+P, key=release:deal:{id})` Лене · item→ACTIVE · **no CREDIT**. Рейтинг (D-22): Маша −0.1 / Лена −0.05. *(Штраф Маши здесь честен — она уже осознанно приняла запрос; safety-вет был на стадии REQUESTED.)*

### T4b · `GIVER_CONFIRMED` → `CANCELLED` (**только Лена**)
Маша после «Я отдала» отменить не может (sequencing) → 422. Эффект как T4a (Лена −0.05).

### T5 · `AGREED` → `CANCELLED` (backstop-таймаут 72ч, worker) — **СНЯТ, D-141 (owner 2026-09-08)**
Было: оба молчат 72ч от `accepted_at` → авто-отмена, RELEASE Лене, item→ACTIVE, Лена −0.05. Стало: AGREED живёт до «Отменить» любой из сторон (T4a); воркер AGREED не трогает, штрафа за молчание нет. Напоминания 24/60ч обеим сторонам остались (owner 2026-08-03), они теперь единственный толчок к «Отменить». Старые строки с `cancel_reason=AGREED_TIMEOUT` и ключ `release:deal:{id}:timeout` остаются в журнале как история.

### T6 · `GIVER_CONFIRMED` → `COMPLETED` (авто-зачёт 72ч, worker) — **в пользу Маши**
Маша подтвердила, Лена 72ч **не подтвердила И не оспорила** → авто-завершение: `CREDIT(+P, key=credit:deal:{id})` Маше · HOLD Лены = burn · item→HANDED_OVER · `receiver_confirmed_at=now()`(система). Рейтинг: Маше +, Лене нейтрально. *Тот же ключ что в T3 → `ON CONFLICT` от двойного CREDIT.*

### T7 · `AGREED`/`GIVER_CONFIRMED` → `DISPUTED` (любая «проблема»)
`disputed_at=now()`, таймер T6 **заморожен**, HOLD Лены заморожен, item RESERVED, **no CREDIT** → ручная очередь. («Out» Лены, если Маша соврала про передачу.)

### T8 · `DISPUTED` → `COMPLETED` / `CANCELLED` (модератор)
- **В пользу Маши:** `CREDIT(+P, key=credit:deal:{id})` · item→HANDED_OVER · COMPLETED.
- **В пользу Лены:** `RELEASE(+P, key=release:deal:{id}:dispute)` Лене · item→ACTIVE · CANCELLED · **Маше штраф рейтинга** (фрод, D-22).

---

## 4. Поток баллов (D-07 сохранён; burn/mint — независимые ветки)

Лена B, цена P, Маша M. **Во время `REQUESTED` баланс Лены не тронут** (холда нет) — но request-гард (D-97) резервирует цены живых заявок: новые «Хочу забрать» проходят только в пределах `B − Σ REQUESTED`. `GET /points/balance` отдаёт этот резерв полем `committed`.

| Путь | Журнал | Лена | Маша |
| --- | --- | --- | --- |
| отказ/таймаут на REQUESTED (T1c) / отзыв Лены (T1d) | — | B | M |
| happy (принять→отдала→забрала) / авто-зачёт T6 / спор-за-Машу | HOLD(−P) Лене (burn) ; CREDIT(+P) Маше (mint) | B−P | M+P |
| отмена после accept (T4a/T4b; T5 снят D-141) / спор-за-Лену | HOLD(−P)→RELEASE(+P) Лене | B | M |

`balance = Σ amount`. Списание Лены (burn) и награда Маши (mint) — отдельные idempotency-keyed строки → отмена/спор разносятся независимо. Двойной CREDIT/RELEASE невозможен (key + status-guard под локом).

---

## 5. Защита обеих сторон от no-show (ядро owner-запроса)

**Маша (отдающая) защищена:**
- **Accept-gate (T1b):** видит профиль/рейтинг Лены *до* привязки баллов и встречи; небезопасному — «Отклонить» **без штрафа** (T1c). Это разрешает конфликт «отмена = штраф за безопасность».
- В `AGREED` (Лена забронировала и пропала) — «Отменить» → вещь в ленту, баллы Лене назад, Лене −rating.
- В `GIVER_CONFIRMED` (Маша честно отдала, Лена молчит) — 72ч авто-зачёт (T6) **в её пользу** → CREDIT. Закрывает «получила вещь → молчу → верну баллы».

**Лена (получатель) защищена:**
- До accept баллы **не заморожены** — отказ Маши/таймаут ничего ей не стоят.
- В `AGREED` Лена «Отменить» в любой момент → полный RELEASE.
- Маша не получит CREDIT без передачи (CREDIT только в COMPLETED / авто-зачёт при молчании Лены).
- **Если Маша соврала «Я отдала»:** Лена жмёт **«проблема»** (не «забрала») → DISPUTED → модерация → в её пользу: возврат + штраф Маше.

**Развилка справедливости:** молчание Лены → в пользу Маши (публично подтвердила); **возражение** («проблема») → в пользу Лены (спор). Кнопка «проблема» **гасит таймер авто-зачёта**. Sequencing («забрала» только после «отдала») → нет deadlock-ожидания.

---

## 6. Сущности (FR-уровень)

### `Favorite` (новая)
`id`, `user_id`, `item_id`, `created_at`. `UNIQUE(user_id,item_id)` (повтор → `ON CONFLICT DO NOTHING`), `INDEX(item_id)`, **без холда**. «Забрали (не тобой)» — деривация (item.status + наличие своего Deal), не колонка. При запросе своя Favorite-строка удаляется.

### `Interest` — **ретайрится** (заменяется Favorite + Request/Accept-на-Deal).

### `Deal` (greenfield)
`id`, `item_id`, `giver_id`, `receiver_id`, `status` (REQUESTED/AGREED/GIVER_CONFIRMED/DISPUTED/COMPLETED/CANCELLED), `accepted_at?`, `giver_confirmed_at?`, `receiver_confirmed_at?`, `disputed_at?`, чат-привязка, `created_at`. **Partial unique** `(item_id) WHERE status NOT IN ('CANCELLED')`.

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
| R4 | штраф-матрица (D-22, заменяет D-09) | giver-cancel(после accept) −0.1 · receiver-cancel −0.05 · decline-на-REQUESTED 0 · receiver-no-confirm 0 · fraud-в-споре Маше **−1.0/врем.бан** (owner) |
| R5 | rate-limit | перенести с свайпа на `request` (~5/час); избранное не лимитим |
| R6 | видит ли Маша «N в избранном» | MVP: приватно |
| R7 | вкладка | «Заявки» → «Избранное» + сегменты «Сохранённые / Активные сделки» — через `impeccable`+`mobile-design` |

---

## 8. Re-scope спринтов

- **Sprint 4** → «Favorites + Request/Accept + Deal»: удалить ChooseReceiver/`/interests/{id}/choose`/mass-release; добавить `Favorite` + `POST /items/{id}/request` + `POST /deals/{id}/accept` + `POST /deals/{id}/decline` + `ItemStatus.PENDING_ACCEPTANCE` + `FavoritesScreen` + accept-карточка с профилем Лены; правка Sprint-3 (`swipes.py`, `interest_service.py`, mobile-дек, header баланса).
- **Sprint 5** → двухфазный `giver-confirm` + `receiver-confirm` + **DISPUTED + кнопка «проблема» + очередь модерации** + авто-зачёт-воркер.
- **Sprint 6** → `deal_timeout` (accept-окно ~6ч + 72ч AGREED-backstop + 72ч GIVER_CONFIRMED-авто-зачёт), заморозка таймеров на DISPUTED.
</content>
