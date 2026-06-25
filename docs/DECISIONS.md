# SWAP — Decisions Register

> Авторитетный реестр решений по открытым параметрам [SWAP_project_spec.md §12](../SWAP_project_spec.md) и архитектурным развилкам. Источник — voltagent-biz approval gate (см. [SPRINTS.md](../SPRINTS.md)).
> **Статусы:** `decided` — зафиксировано, кодим по нему · `recommended` — рекомендация, ждёт подтверждения владельца · `open` — не решено.
> Любое изменение `decided`-решения проходит профильный gate (HARD RULE #1 в [CLAUDE.md](../CLAUDE.md)). В коде ссылаемся на ID решения (`# D-07`), а не хардкодим «магию» молча.

---

## Реестр (D-01 … D-16)

### D-01 · Стартовый бонус баллов — `decided` (owner-directed)
**Решение:** **9 баллов** (`PointsTxType.SIGNUP_BONUS`, ровно один раз на номер телефона за всю жизнь).
**Почему:** масштабирован ×3 вслед за D-02 (цены тоже ×3), чтобы сохранить cold-start unlock «новичок сразу может забрать одну вещь» при новой шкале. 9 баллов покрывают одну вещь CLOTHING в состоянии GOOD (7 б.) с остатком → индикатор баланса ненулевой после первого холда. Низко настолько, что перерегистрация фейк-номера невыгодна при стоимости SMS + лимите 3 SMS/phone/24h.
**⚠️ Coupling:** значение пересчитано вслед за D-02 ради сохранения соотношения бонус/цена, заданного gate'ом. Если владелец хочет другой бонус — это отдельный явный вызов.
**Gate:** owner (product) — изначально `voltagent-biz:product-manager` предлагал 3 при старой шкале.

### D-02 · Таблица «категория → баллы» + модификатор состояния — `decided` (owner-directed)
**⚠️ Scope (owner):** продукт — **ТОЛЬКО одежда / гардероб** (одежда, обувь, аксессуары, сумки, детская одежда). НЕ быт, НЕ техника, НЕ книги, НЕ посуда. Категории — гардеробные.
**Решение:** цена вещи = `round(base_price_points[category] × condition_factor[condition])`, минимум 1. Базовая шкала ×3, **состояние двигает баллы за качество**:

| Категория (гардероб)                                    | base (×3) |
| ------------------------------------------------------- | --------- |
| `ACCESSORIES` (шарфы, шапки, ремни, бижутерия)          | 3         |
| `TOPS_BOTTOMS` (футболки, рубашки, джинсы, брюки, юбки)  | 6         |
| `KIDSWEAR` (детская одежда)                             | 6         |
| `DRESSES` (платья, нарядное)                            | 9         |
| `FOOTWEAR` (обувь)                                      | 9         |
| `BAGS` (сумки)                                          | 9         |
| `OUTERWEAR` (куртки, пальто, пуховики)                  | 12        |

| Состояние (от нейромодуля) | factor |
| -------------------------- | ------ |
| `NEW` (почти новое)        | 1.6    |
| `GOOD` (средне)            | 1.15   |
| `FAIR` (сильно поношено)   | 0.8    |

**Worked example (джинсы = TOPS_BOTTOMS, base 6):** NEW=round(6×1.6)=**10**, GOOD=**7**, FAIR=**5** — ровно пример владельца. (OUTERWEAR base 12 → 19/14/10; FOOTWEAR 9 → 14/10/7. Числа стартовые, тюнятся по телеметрии.)
**Почему:** ×3 убирает «ощущение маленькости» и даёт видимые подвижки баланса. Состояние-в-цене вознаграждает отдачу более качественных вещей (выше — больше баллов), что усиливает экономику отдачи.
**⚠️ Импликация:** раз состояние теперь **прямо задаёт цену**, точность классификации состояния нейромодулем — высоко-ставочная. Усиливает важность ручной очереди для low-confidence (см. D-05) и снимок `price_points` фиксируется на момент публикации (после модерации), не пересчитывается задним числом.
**Gate:** owner (product) — изначально `voltagent-biz:product-manager` предлагал ×1 без состояния-в-цене.

### D-03 · Гео-трекер + раздача по району — `decided` (owner-clarified)
**Решение:** в приложении **обязателен гео-трекер** (доступ к геолокации устройства) — лента и раздача формируются **по району пользователя**. Гранулярность: district-binary (текущий район + 1 соседний, one-tap «расширить на соседний»); radius-слайдер/heatmap → Этап 2. Суть решения — не «локальный запуск», а то, что **сам продукт геопривязан**: без геолокации лента по району не строится.
**Почему:** ядро ценности — отдать/забрать рядом (самовывоз в пределах района). Гео-трекер — функциональное требование, не маркетинговое: feed_service фильтрует по `User.district`/координатам, вычисляет distance для экрана выбора получателя. District-binary ловит ~95% локального предложения без когнитивной нагрузки km-пикера.
**⚠️ Связка:** геолокация — ПД (152-ФЗ) → отдельная цель в согласии + OS-permission rationale должен совпадать с Политикой конфиденциальности (см. legal-findings, D-14). Дев-режим: если permission не выдан — fallback на ручной выбор города/района.
**Gate:** owner (product) + `voltagent-biz:ux-researcher` (гранулярность).

### D-04 · Rate-лимиты (антибот свайпы) — `decided`
**Решение:** 20 right-свайпов/user/rolling-60min + burst 10/5min + 100 right/IP/час (global). 2 вещи/user/день. Valkey sliding-window, тюнится без миграции. Еженедельный мониторинг swipe/hold-release ratio: >50% released → поднять, <20% → ужать.
**Почему:** реальная declutter-сессия — 2–5 свайпов; механика холда уже органически тормозит реальных юзеров, поэтому rate-limit — бэкстоп для ботов, не основной тормоз. 20/час + burst-потолок бьют скриптовый rapid-fire; IP-кап ловит proxy-рои; 2 вещи/день блокируют фейк-фермы (<5% реальных юзеров превышают).
**Gate:** `voltagent-biz:product-manager`

### D-05 · Провайдер нейромодерации — `decided` (owner-directed)
**Решение:** MVP — `StubModerationProvider` (auto-approve + эвристики формат/размер/aspect) за `ModerationProvider`-интерфейсом для ранней тестируемости петли. Реальная модерация — через тот же интерфейс. **Зарубежные LLM/vision-API (OpenAI, Google Vision, Anthropic, и т.п.) РАЗРЕШЕНЫ на старте** — полного отказа от них на запуске не будет; выбор провайдера за владельцем. RF-резидентные опции (Yandex Vision / self-hosted CV) остаются целью харденинга, но **не блокер запуска**. EXIF/GPS снимается до вызова модерации (базовая гигиена в любом случае).
**Почему:** скорость итерации на старте важнее trans-border-харденинга; владелец сознательно берёт это в работу. Раз состояние теперь задаёт цену (D-02), важна точность классификации — допускается лучшая доступная модель + ручная очередь для low-confidence.
**⚠️ Legal ownership:** ответственность за 152-ФЗ/trans-border при использовании зарубежного LLM на старте — **на владельце продукта** («легал за мной»). Это сознательное снятие license/legal-gate как блокера для этого слота; gate остаётся как уведомление, не как стоп.
**Gate:** owner (берёт legal-риск на себя) — изначально `voltagent-biz:license-engineer` рекомендовал RF-only.

### D-06 · Провайдер S3 / хранилища фото — `decided` (owner-directed)
**Решение:** **Timeweb Cloud Storage** (S3-совместимое, РФ-резидент) для фото вещей. minio — только dev. Ко-локация с compute на Timeweb (один провайдер → нет cross-provider egress и второго DPA).
**Почему:** владелец выбрал Timeweb как хранилку (и вероятный compute-хост). РФ-резидент, S3-API, 152-ФЗ-совместим. Один провайдер на compute + storage упрощает DPA и убирает движение данных между облаками.
**Gate:** owner (product) — изначально `voltagent-biz:license-engineer` дефолтил Yandex Object Storage.

### D-07 · Знаковая конвенция журнала + удаление DEBIT — `decided`
**Решение:** Signed-integer журнал: `SIGNUP_BONUS/RELEASE/CREDIT` положительные, `HOLD` отрицательный (`−price_points`). **DEBIT исключён из success-path MVP** — HOLD, записанный при свайпе, ЕСТЬ постоянный дебет получателя; при confirm записывается только CREDIT (`+price_points`) отдающему. `balance = Σ(amount)`. Тип DEBIT зарезервирован под будущие админ/штрафные корректировки. Каждая строка несёт `idempotency_key` с `INSERT … ON CONFLICT DO NOTHING`.
**Почему:** убирает запутанную семантику HOLD-then-DEBIT из исходного ТЗ. Завершённая сделка = ровно 1 строка получателю (HOLD) + 1 отдающему (CREDIT) — чисто, аудируемо, минимально, и снимает класс double-write багов. Idempotency-ключ делает ретраи воркера безопасными.
**Gate:** `voltagent-biz:business-analyst`

### D-08 · Таймаут истечения холда / интереса — `decided`
**Решение:** HOLD авто-release через **72h** после перехода Item в ACTIVE, если отдающий не выбрал → Interest→CANCELLED + RELEASE + WS `interest:expired`. Interest помечается EXPIRED через 7 дней. Удаление вещи при активном интересе → авто-reject всех + RELEASE всех холдов.
**Почему:** 72h зеркалит главную метрику ликвидности и создаёт forcing-функцию на отдающих; не даёт баллам зависать навечно (дыра доверия, полностью отсутствовавшая в ТЗ). 7-дневное истечение интереса держит мёртвые вещи вне активного фильтра.
**Gate:** `voltagent-biz:business-analyst`

### D-09 · Правила баллов/рейтинга при отмене сделки — `decided`
**Решение:** Giver отменяет → receiver RELEASE, giver no CREDIT, giver рейтинг −0.1. Receiver отменяет → receiver RELEASE, no CREDIT, receiver −0.05. Авто-отмена на 7-дневном таймауте → RELEASE обоим, без штрафа если был чат за 48h. **ZERO CREDIT на каждом пути отмены.** При отмене: Item→ACTIVE с восстановлением прежних ACTIVE-интересов (холды сохранены).
**Почему:** асимметрия штрафа отражает бóльшую ответственность отдающего. Zero CREDIT на любой отмене — жёсткое правило против cancel-farming (отдал→отменил→перевыставил, чтобы собрать второй CREDIT). RESERVED→ACTIVE восстановление защищает 72h-метрику.
**Gate:** `voltagent-biz:business-analyst`

### D-10 · Push-уведомления — `deferred` (owner-directed: «в самом конце»)
**Решение:** push (RuStore Push SDK primary + FCM data-only fallback) делаем **в самом конце**, после рабочего ядра ликвидности — последним этапом перед/на публичной альфе. Перенесён из Sprint 7 в **финальный Sprint 8**. До тех пор уведомления ядра петли («N человек хотят твою вещь», «тебя выбрали») идут через **in-app WebSocket realtime** (этого достаточно для альфы с 20–30 тестерами при открытом приложении).
**Почему:** владелец расставил приоритеты — push не на критическом пути ядра ликвидности; WS покрывает realtime при открытом приложении. Когда дойдём до push — порядок остаётся RuStore-primary + FCM data-only (trans-border-safe), но это не блокер ранних спринтов.
**Gate:** owner (приоритизация) — техническое содержание (порядок провайдеров) от `voltagent-biz:license-engineer` сохраняется.

### D-11 · SMS-провайдер — `open` (HOLD: ждём стоимость подключения)
**Решение:** выбор реального SMS-шлюза **на паузе** — до выяснения владельцем стоимости подключения SMS. До этого работает **`DevSmsProvider`**: реальные SMS не отправляются, сгенерированный код возвращается бэком и показывается **прямо над полем ввода кода** (видимая dev-плашка «Код (dev): 1234»). Весь auth-флоу (rate-limit, истечение, verify-попытки, SIGNUP_BONUS-once) реализуется уже сейчас за `SmsProvider`-интерфейсом — смена на реальный шлюз потом не трогает call-site.
**SLA (применяются при подключении реального шлюза):** код 10 мин; rate-limit 3/phone/24h; max 5 verify-попыток → 30-мин soft-lockout; resend 60s с видимым countdown, max 3/сессия. Шлюз — RF-резидент под DPA (SMSC / МТС Exolve / Devino / SMS Aero, **не** Twilio/Vonage).
**Почему:** владелец не хочет коммитить расходы на SMS до оценки стоимости. Dev-код-над-инпутом разблокирует разработку и тестирование всей петли без реального шлюза; интерфейс сохраняет SLA-логику готовой к включению.
**⚠️ Dev-only:** показ кода в UI/ответе — строго dev-режим (флаг `SMS_DEV_MODE`), в prod выключается; иначе это дыра обхода аутентификации.
**Gate:** owner (HOLD по стоимости) — SLA/провайдеры от `voltagent-biz:legal-advisor` сохраняются как целевые.

### D-12 · Паттерн подтверждения сделки — `decided`
**Решение:** Single-party: отдающий тапает «Я отдал» = единственный триггер `CREDIT(giver)` + HANDED_OVER. Получатель опционально подтверждает за 48h (разблокирует рейтинговый сигнал). Нет подтверждения за 48h → авто-закрытие HANDED_OVER, рейтинг получателя нейтральный. Спор получателя за 48h → ручная очередь. Confirm идемпотентен (`SELECT FOR UPDATE` + status-check + idempotency_key).
**Почему:** двустороннее подтверждение — машина координационных провалов, прямо бьёт по 72h-метрике (получатель забыл тапнуть → отдающий не получил CREDIT → вещь застряла RESERVED). Отдающий держит вещь и мотивирован подтвердить; опциональное подтверждение получателя всё ещё собирает рейтинговый сигнал, не блокируя расчёт.
**Gate:** `voltagent-biz:ux-researcher`

### D-13 · Формула рейтинга надёжности — `decided`
**Решение:** `rating = (completed_deals / total_chosen) × 5.0`, floor 4.0 для <3 сделок, штраф no-show −0.5 за подтверждённый no-show (floor 1.0). Показ «X.X (N сделок)», никогда голое число. Полный polish рейтинга → post-validation; MVP — формула + bio + deal-count на экране выбора.
**Почему:** completion-rate прозрачна и объяснима простыми словами. Floor 4.0 для новичков предотвращает cold-start-стигму (все одинаковы на 0); число сделок даёт контекст («4.8 (1 сделка)» взвешивается адекватно). Уходит от недоверия к непрозрачному числу.
**Gate:** `voltagent-biz:ux-researcher`

### D-14 · Юр-фрейминг баллов + обязательные документы — `decided`
**Решение:** Баллы — внутренняя, **непередаваемая, невыводимая, непокупаемая** метрика активности с нулевой денежной стоимостью — зафиксировано в ToS дословно + footer истории; UI «баллы активности», никогда «кошелёк/счёт/деньги/монеты/токены». 4 документа до любого реального онбординга: Политика конфиденциальности, Пользовательское соглашение (information-intermediary + no-warranty + ст.572 ГК + ЗоЗПП disclaimer), Правила сообщества (banned-list), Согласие на обработку ПД. Age-gate 18+. Roskomnadzor ст.22 filing до первой prod-регистрации. Докупка баллов (Этап 2) требует **отдельного** legal-gate.
**Почему:** без «не-валюта» фрейминга баллы рискуют переклассификацией в денежный суррогат/э-деньги под 161-ФЗ. Без 4 документов + consent у платформы нет законного 152-ФЗ-основания (ст.13.11 КоАП штрафы до 300–500k₽) и нет ст.572 ГК liability shield. Banned-list создаёт документированную добросовестную enforcement-позицию (уголовная/админ ответственность по ст.222/228/180/242 УК независимо от gift-модели).
**Gate:** `voltagent-biz:legal-advisor`

### D-15 · Политика хранения данных — `decided`
**Решение:** Телефон удалённого аккаунта: псевдонимизация за 30 дней, хранение хэша 12 мес для анти-фрода, потом purge. Сообщения чата: 90 дней после HANDED_OVER/CANCELLED, потом delete. Фото вещей: удаление из S3 за 7 дней после HANDED_OVER/REJECTED. Журнал баллов: 36 мес (ст.196 ГК срок исковой давности). Энфорс через ARQ-задачи; указано в Политике конфиденциальности.
**Почему:** ст.21 152-ФЗ требует удаления при достижении цели обработки; неопределённое хранение = бессрочное = нарушение. Значения балансируют purpose-limitation против легитимного анти-фрода (детект перерегистрации) и защиты в гражд-споре (3-летний журнал баллов).
**Gate:** `voltagent-biz:legal-advisor`

### D-16 · EAS Build + OTA-хостинг + версия кэша/брокера — `decided`
**Решение:** Cloud EAS Build для MVP-APK (только build-time data, без ПД конечного юзера); keystore как EAS secret, бэкап out-of-band, никогда в git; escape-hatch локальной сборки (`eas build --local`) задокументирован если юрист отвергнет иностранный build-транзит. Self-host Expo Updates через expo-open-ota / xavia-ota (MIT) на RF-облаке + RF CDN, с expo-updates code signing. Кэш/брокер: **Valkey 8 (BSD-3) или Redis 7.x — никогда Redis 8+ (SSPL).**
**Почему:** 152-ФЗ регулирует ПД субъекта, которые build-pipeline не обрабатывает, поэтому cloud EAS Build защитим; keystore — реальная crown-jewel, нуждается в явном handling. Self-host OTA держит update-check эндпоинт (device-ID/IP) RF-резидентным. Valkey/Redis-7 держит слот брокера license-clean без SSPL/copyleft.
**Gate:** `voltagent-biz:license-engineer`

---

## Машины состояний (FR-линза, авторитетно для кода)

### Item
`PENDING` → `ACTIVE` (модерация прошла) · `PENDING` → `REJECTED` (модерация не прошла, `rejected_reason`) · `ACTIVE` → `RESERVED` (giver выбрал, атомарно с Interest→CHOSEN + Deal) · `ACTIVE` → `REJECTED` (админ) · `RESERVED` → `HANDED_OVER` (confirm, атомарно с CREDIT) · `RESERVED` → `ACTIVE` (сделка отменена — вещь в ленту, прочие ACTIVE-интересы восстановлены, холды сохранены) · `REJECTED` → `PENDING` (re-submit владельцем, max 2). Поля: `rejected_reason` (text, nullable), `resubmit_count` (int, default 0). Любой непредусмотренный переход → 422.

### Interest
`ACTIVE` (холд поставлен) · `CHOSEN` (giver выбрал, Deal создан) · `REJECTED` (giver выбрал другого — RELEASE атомарно) · `CANCELLED` (юзер отозвал / холд истёк — RELEASE атомарно). Переходы: created→ACTIVE (на свайпе, с HOLD, под balance-check + advisory-lock) · ACTIVE→CHOSEN (giver выбрал — атомарно с массовым переводом прочих ACTIVE→REJECTED + их RELEASE) · ACTIVE→CANCELLED (юзер отменил или воркер на 72h-истечении) · CHOSEN→CANCELLED (сделка отменена — RELEASE, вещь RESERVED→ACTIVE). **Partial unique index** `(item_id, user_id) WHERE status IN ('ACTIVE','CHOSEN')` — разрешает re-interest после CANCELLED/REJECTED.

### Deal
`AGREED` (создан при выборе, чат открыт) · `HANDED_OVER` (терминальный — giver подтвердил) · `CANCELLED` (терминальный — любая сторона или 7-дневный no-action). Переходы: created→AGREED (атомарно с Item→RESERVED, Interest→CHOSEN, прочие→REJECTED+RELEASE) · AGREED→HANDED_OVER (confirm — SELECT FOR UPDATE Deal, check AGREED, CREDIT giver +price_points, Item→HANDED_OVER, рейтинги — одна serializable txn + idempotency_key) · AGREED→CANCELLED (явная отмена или 7d-таймаут — RELEASE receiver, no CREDIT, Item→ACTIVE с восстановлением интересов, штраф по D-09). Из HANDED_OVER/CANCELLED переходов нет. Unique `[item_id]` на Deal.

---

## Инварианты points-журнала (merge-blocker тесты — `test_points_service.py`)

1. `balance = Σ PointsTransaction.amount` — баланс **никогда** не колонка.
2. Append-only; каждая мутация — serializable txn + `pg_advisory_xact_lock(user_id)` + пересчёт баланса внутри лока + reject если post-mutation < 0.
3. `idempotency_key` UNIQUE + `INSERT … ON CONFLICT DO NOTHING` — ретраи воркера безопасны, no double-credit.
4. `SIGNUP_BONUS` ровно один раз на номер за всю жизнь.
5. Знаки: SIGNUP_BONUS/RELEASE/CREDIT > 0, HOLD < 0; DEBIT не в success-path.
6. Обязательные кейсы: `concurrent_hold_prevents_negative_balance` (10 параллельных, balance=2 → ровно 1 успех, 9 → 422); `choose_releases_all_other_holds` (3 интереса → 2 RELEASE + 2 REJECTED + 1 CHOSEN в одной txn); `confirm_is_idempotent` (дважды → ровно 1 CREDIT); `expiry_worker_releases_hold` (advance 73h); `deal_cancel_restores_item_to_active`; `signup_bonus_issued_once`; `balance_formula_consistency` (система нетит в ноль кроме SIGNUP_BONUS/CREDIT).

---

## Риски

| # | Риск | Severity | Митигейт |
| - | ---- | -------- | -------- |
| 1 | Дрейф баланса / double-credit / negative из гонок (ledger IS the product) | **HIGH** | D-07 + advisory-lock паттерн + 7 merge-blocker тестов, зелёные на каждом коммите |
| 2 | Trans-border ПД через FCM-primary и/или иностранный vision API | **HIGH** | D-10, D-05, D-06, D-11 + Roskomnadzor ст.22 filing; license + legal gate на Sprint 7 |
| 3 | Запуск без юр-фундамента (ст.13.11 КоАП до 500k₽, потеря ст.572 ГК shield) | **HIGH** | 4 документа + consent + age-18 + non-monetary framing + filing как hard Sprint-7 prereq (D-14, D-15) |
| 4 | Cold-start chicken-and-egg (пустая лента → death spiral) | **HIGH** | D-01 bonus + seed 50–100 + 20–30 тестеров + trust-сигналы D-13 + per-city cohort-dashboard |
| 5 | Гонки choose/confirm (дубль Deal / double-settle на ретрае) | MEDIUM | SELECT FOR UPDATE + 409 + Unique[item_id] + idempotency_key; adversarial-reviewer на choose |
| 6 | Зависшие холды / zombie-deals (баллы заперты, ликвидность убита) | MEDIUM | D-08 expiry-воркеры + RESERVED→ACTIVE restoration (D-09) + no-double-release тесты |
| 7 | Single-channel SMS-фейл (RF-carrier задержки → uninstall) | MEDIUM | D-11 SLA + видимый countdown + явный already-registered (никогда silent wipe) + per-carrier инструментация |
| 8 | False-positive reject убивает вещь навсегда | LOW | re-submit ×2 + ручная очередь <80% + 3 enumerated причины + stub-first |

---

## Остаётся открытым (владелец продукта)

- **SMS-шлюз (D-11)** — на HOLD до выяснения стоимости подключения; пока `DevSmsProvider` (код над инпутом).
- **Legal по зарубежному LLM (D-05)** — за владельцем («легал за мной»); RF-резидент-харденинг — не блокер старта.
- **Точные тексты юр-документов** — за владельцем/юристом; формулировки баллов-не-валюта (D-14) обязательны при появлении реальных пользователей.
- Подтверждение значений D-01/D-02/D-04 после первых ~1k юзеров (тюнинг по телеметрии — стартовые, не финальные).
