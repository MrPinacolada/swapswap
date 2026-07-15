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

| Состояние (B-05: user-declared, нейро-санитар) | factor |
| ---------------------------------------------- | ------ |
| `NEW` (новое)                                  | 1.6    |
| `LIKE_NEW` (почти новое)                       | 1.35   |
| `GOOD` (хорошее)                               | 1.15   |
| `FAIR` (поношенное)                            | 0.8    |

**Worked example (джинсы = TOPS_BOTTOMS, base 6):** NEW=round(6×1.6)=**10**, LIKE_NEW=**8**, GOOD=**7**, FAIR=**5**. (OUTERWEAR base 12 → 19/16/14/10; FOOTWEAR 9 → 14/12/10/7. Числа стартовые, тюнятся по телеметрии.)
**Почему:** ×3 убирает «ощущение маленькости» и даёт видимые подвижки баланса. Состояние-в-цене вознаграждает отдачу более качественных вещей (выше — больше баллов), что усиливает экономику отдачи.
**⚠️ B-05 поправка (4 уровня + источник правды):** добавлен `LIKE_NEW` = **27/20 (1.35)** — выбран так, что на всех 7 base даёт различимое целое (нет коллизий с NEW/GOOD, business-analyst). Состояние теперь **декларирует юзер** при загрузке (`Item.declared_condition`), нейро — **санитар**: при завышении на **≥2 ранга** (или NEW при нейро GOOD/FAIR) цена считается по нейро (даунгрейд, толерантная политика — 1-ранговое завышение проходит, занижение честно); при ≥2 + низкой уверенности нейро → ручная очередь. Дефекты (`defect_flags`) — **отдельная описательная ось, цену НЕ двигают**.
**⚠️ Импликация:** раз состояние **прямо задаёт цену**, снимок `price_points` фиксируется на момент публикации (после модерации/санитара), не пересчитывается задним числом (D-07). Low-confidence по состоянию → ручная очередь (D-27).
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

### D-07 · Знаковая конвенция журнала + удаление DEBIT — `decided` (+ burn/mint framing D-19, 2026-06-27)
**Решение:** Signed-integer журнал: `SIGNUP_BONUS/RELEASE/CREDIT` положительные, `HOLD` отрицательный (`−price_points`). **DEBIT исключён из success-path MVP** — HOLD, записанный при свайпе, ЕСТЬ постоянный дебет получателя; при confirm записывается только CREDIT (`+price_points`) отдающему. `balance = Σ(amount)`. Тип DEBIT зарезервирован под будущие админ/штрафные корректировки. Каждая строка несёт `idempotency_key` с `INSERT … ON CONFLICT DO NOTHING`.
**Почему:** убирает запутанную семантику HOLD-then-DEBIT из исходного ТЗ. Завершённая сделка = ровно 1 строка получателю (HOLD) + 1 отдающему (CREDIT) — чисто, аудируемо, минимально, и снимает класс double-write багов. Idempotency-ключ делает ретраи воркера безопасными.
**Gate:** `voltagent-biz:business-analyst`

### D-08 · Таймаут истечения холда / интереса — `decided` · ⚠️ амендировано D-20 (2026-06-27, таймаут переехал на Deal)
**Решение:** HOLD авто-release через **72h** после перехода Item в ACTIVE, если отдающий не выбрал → Interest→CANCELLED + RELEASE + WS `interest:expired`. Interest помечается EXPIRED через 7 дней. Удаление вещи при активном интересе → авто-reject всех + RELEASE всех холдов.
**Почему:** 72h зеркалит главную метрику ликвидности и создаёт forcing-функцию на отдающих; не даёт баллам зависать навечно (дыра доверия, полностью отсутствовавшая в ТЗ). 7-дневное истечение интереса держит мёртвые вещи вне активного фильтра.
**Gate:** `voltagent-biz:business-analyst`

### D-09 · Правила баллов/рейтинга при отмене сделки — `superseded` by D-22 (2026-06-27)
**Решение:** Giver отменяет → receiver RELEASE, giver no CREDIT, giver рейтинг −0.1. Receiver отменяет → receiver RELEASE, no CREDIT, receiver −0.05. Авто-отмена на 7-дневном таймауте → RELEASE обоим, без штрафа если был чат за 48h. **ZERO CREDIT на каждом пути отмены.** При отмене: Item→ACTIVE с восстановлением прежних ACTIVE-интересов (холды сохранены).
**Почему:** асимметрия штрафа отражает бóльшую ответственность отдающего. Zero CREDIT на любой отмене — жёсткое правило против cancel-farming (отдал→отменил→перевыставил, чтобы собрать второй CREDIT). RESERVED→ACTIVE восстановление защищает 72h-метрику.
**Gate:** `voltagent-biz:business-analyst`

### D-10 · Push-уведомления — `deferred` (owner-directed: «в самом конце»)
**Решение:** push (RuStore Push SDK primary + FCM data-only fallback) делаем **в самом конце**, после рабочего ядра ликвидности — последним этапом перед/на публичной альфе. Перенесён из Sprint 7 в **финальный Sprint 8**. До тех пор уведомления ядра петли («N человек хотят твою вещь», «тебя выбрали») идут через **in-app WebSocket realtime** (этого достаточно для альфы с 20–30 тестерами при открытом приложении).
**Почему:** владелец расставил приоритеты — push не на критическом пути ядра ликвидности; WS покрывает realtime при открытом приложении. Когда дойдём до push — порядок остаётся RuStore-primary + FCM data-only (trans-border-safe), но это не блокер ранних спринтов.
**Gate:** owner (приоритизация) — техническое содержание (порядок провайдеров) от `voltagent-biz:license-engineer` сохраняется.

### D-10a · Push-праймер — оставлен и «прогревает» OS-разрешение (B-30, owner override PM)
**Решение:** permission-праймер «Не пропусти ответ» (`PushPrePrompt`) **НЕ удаляем**. Чиним: показ **строго один раз навсегда** (persist `push_primer_shown` в secure-store — раньше module-флаг сбрасывался на reload → шторка ре-появлялась, жалоба владельца), «Разрешить» → **реально дёргает Android `POST_NOTIFICATIONS`** (`PermissionsAndroid`, RN-core, без нового нативного dep) как «прогрев». **Доставка пушей по-прежнему отложена (D-10, Sprint 8)** — праймер только банкует OS-грант.
**Почему:** гейт `voltagent-biz:product-manager` (прогон B-30) рекомендовал **убрать** праймер до Sprint 8 (broken promise: разрешение без доставки). **Владелец override:** оставить и прогреть грант заранее, чтобы Sprint 8 был бесфрикционным; WS покрывает realtime до тех пор.
**Sprint 8 (при подключении push SDK):** RuStore+FCM + backend token-registration + iOS-permission (`expo-notifications`) + реальная доставка. Праймер уже на месте.
**Gate:** `voltagent-biz:product-manager` (вердикт «убрать» перекрыт owner-решением «починить»).

### D-11 · SMS-провайдер — `open` (HOLD: ждём стоимость подключения)
**Решение:** выбор реального SMS-шлюза **на паузе** — до выяснения владельцем стоимости подключения SMS. До этого работает **`DevSmsProvider`**: реальные SMS не отправляются, сгенерированный код возвращается бэком и показывается **прямо над полем ввода кода** (видимая dev-плашка «Код (dev): 1234»). Весь auth-флоу (rate-limit, истечение, verify-попытки, SIGNUP_BONUS-once) реализуется уже сейчас за `SmsProvider`-интерфейсом — смена на реальный шлюз потом не трогает call-site.
**SLA (применяются при подключении реального шлюза):** код 10 мин; rate-limit 3/phone/24h; max 5 verify-попыток → 30-мин soft-lockout; resend 60s с видимым countdown, max 3/сессия. Шлюз — RF-резидент под DPA (SMSC / МТС Exolve / Devino / SMS Aero, **не** Twilio/Vonage).
**Почему:** владелец не хочет коммитить расходы на SMS до оценки стоимости. Dev-код-над-инпутом разблокирует разработку и тестирование всей петли без реального шлюза; интерфейс сохраняет SLA-логику готовой к включению.
**⚠️ Dev-only:** показ кода в UI/ответе — строго dev-режим (флаг `SMS_DEV_MODE`), в prod выключается; иначе это дыра обхода аутентификации.
**Gate:** owner (HOLD по стоимости) — SLA/провайдеры от `voltagent-biz:legal-advisor` сохраняются как целевые.

### D-12 · Паттерн подтверждения сделки — `superseded` by D-19 (2026-06-27, single-party → двухфазное)
**Решение:** Single-party: отдающий тапает «Я отдал» = единственный триггер `CREDIT(giver)` + HANDED_OVER. Получатель опционально подтверждает за 48h (разблокирует рейтинговый сигнал). Нет подтверждения за 48h → авто-закрытие HANDED_OVER, рейтинг получателя нейтральный. Спор получателя за 48h → ручная очередь. Confirm идемпотентен (`SELECT FOR UPDATE` + status-check + idempotency_key).
**Почему:** двустороннее подтверждение — машина координационных провалов, прямо бьёт по 72h-метрике (получатель забыл тапнуть → отдающий не получил CREDIT → вещь застряла RESERVED). Отдающий держит вещь и мотивирован подтвердить; опциональное подтверждение получателя всё ещё собирает рейтинговый сигнал, не блокируя расчёт.
**Gate:** `voltagent-biz:ux-researcher`

### D-13 · Формула рейтинга надёжности — `decided`
**Решение:** `rating = (completed_deals / total_chosen) × 5.0`, floor 4.0 для <3 сделок, штраф no-show −0.5 за подтверждённый no-show (floor 1.0). Показ «X.X (N сделок)», никогда голое число.
**⚠️ Амендировано D-18-пивотом (2026-06-27, owner):** знаменатель `total_chosen` (Interest-эра «отдающий выбрал») → **`deals_reaching_agreed`** (сделки, дошедшие до AGREED с участием юзера). Отдельного −0.5 no-show в новой модели **нет** — штрафы за срыв заданы матрицей D-22 (−0.05/−0.1); T6-молчание получателя = нейтрально (owner-lock).
**⚠️ Уточнено (BA start-gate Sprint 5, 2026-06-27):** знаменатель = число `Deal`-строк, где `accepted_at IS NOT NULL` (когда-либо дошли до AGREED), для юзера как `giver` ИЛИ `receiver` (включает CANCELLED-после-AGREED и спор-за-Лену — штрафует no-show, это намеренно inclusive). Числитель = `Deal` в `COMPLETED` с участием юзера. **floor 4.0 когда знаменатель < 3.** `User.rating` (`Float`) — денормализованный снимок: пересчёт в T3/T8/T6 одним `UPDATE … SET rating = (подзапрос)` в той же txn — **без второго advisory-lock** (одно атомарное statement; лок T3 держится на `giver_id`).
Полный polish рейтинга → post-validation; MVP — формула + bio + deal-count на экране выбора.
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

### D-17 · Гео-fallback = выбор города (топ-30 РФ) — `decided` (owner, Sprint 3)
**Решение:** Ручной гео-fallback (когда геолокация запрещена/недоступна) — это выбор **города из топ-30 РФ**, не района. `GET /geo/cities` отдаёт список, `PATCH /users/me` валидирует выбранный город против него (server-authoritative, без self-assignment). Поле геоскоупа (`district`) хранит выбранный город для MVP; лента в этом режиме = вся вещь города (у города нет neighbor-ring). Если в городе пусто — UX даёт «Сменить город» (Профиль + пустая лента). Чип карточки: «твой город».
**Почему:** Район ничего не значит юзеру, который выключил геолокацию; город — узнаваемый и достаточный для альфы. **Гео-ТРЕКЕР (D-03) не отменён**: когда трекер даёт район — hyperlocal neighbor-ring feed остаётся; `_ADJACENCY` + `distance_bucket` в коде сохранены. Это уточнение fallback-ветки D-03, не отказ от гиперлокальности. Ликвидность на city-level менее гиперлокальна — приемлемо для альфы с seed-supply по городам.
**Gate:** owner-override (Sprint 3, по ходу демо); пере-валидация ликвидности city-vs-district после первых ~1k юзеров.

---

## Пивот «Избранное + сделка с защитой» (D-18 … D-22) — `owner-locked`, 2026-06-27

> Источник: owner-вводные 2026-06-27. Прогон HARD RULE #1 gate (`product-manager` + `business-analyst` + `ux-researcher`) → все три `approve_with_changes`. Полная блок-схема + переходы — [architecture/deal-flow.md](architecture/deal-flow.md). Эти решения **амендят/заменяют** D-07 (framing), D-08, D-09, D-12. Разработка **на паузе** до подтверждения остаточных мелочей (R4–R7 в deal-flow.md §7).

### D-18 · Свайп = избранное + Request/Accept-модель (accept-gate) — `decided` (owner-pivot)
**Решение:** Свайп вправо = добавление в приватное **Избранное** (`Favorite`), **без холда**, вещь остаётся в ленте у всех (можно удалить). Сделку инициирует **получатель**, нажимая «Хочу забрать» → **запрос** (`Deal(REQUESTED)`, **без холда**, `Item→PENDING_ACCEPTANCE`, вещь уходит из ленты для других, first-come на слот). **Отдающая видит профиль/рейтинг получателя и принимает/отклоняет** (accept-gate, R1): «Принять» → `REQUESTED→AGREED` + HOLD(−price) + `Item→RESERVED` + чат; «Отклонить»/таймаут окна (~6ч) → `Item→ACTIVE`, **без штрафа, без холда**. Старая «отдающий выбирает из N» (ChooseReceiver) и `Interest` **удаляются**. «Забрали (не тобой)» — деривация, не статус. Single-slot — partial unique `(item_id) WHERE status NOT IN ('CANCELLED')`.
**Почему:** нулевые стейки на свайпе = лента-discovery; accept-gate решает конфликт «отмена = штраф за безопасность» — Маша вет́ит, к кому поедет, **до** привязки баллов и встречи, а отказ небезопасному ничего не стоит (женская аудитория, встреча вживую).
**⚠️ Owner-amendment:** ранняя формулировка «на момент клика вещь уходит И морозятся баллы» **заменена** — резерв+холд переехали на «Принять». Сознательно принят более медленный путь к 72ч-ликвидности ради защиты отдающей.
**Gate:** owner-pivot + owner-выбор accept-gate (AskUserQuestion 2026-06-27); PM+BA+UX `approve_with_changes` (UX называла accept-gate safety-must-have №1).

### D-19 · Двухфазное подтверждение передачи — `decided` (owner-pivot) · **заменяет D-12**
**Решение:** Закрытие — **только двойное последовательное** подтверждение: Маша «Я отдала» (`AGREED→GIVER_CONFIRMED`) → затем Лене открывается «Я забрала» (`→COMPLETED`). Пока обе не нажали — сделка висит. Расчёт (CREDIT Маше) — в COMPLETED. **Списание Лены (burn) и награда Маши (mint) — независимые ветки журнала** (D-07 сохранён; обе суммы = price_points для MVP, но развязаны для будущего тюнинга «награды за отдачу»). Лена не может «забрала» раньше Маши → 422.
**Почему:** single-party D-12 не защищал получателя; sequencing + двухфазность закрывают это, anti-deadlock (всегда «ходит» одна сторона). Независимость веток → отмена/спор разносятся тривиально.
**Gate:** owner-pivot; UX-линза.

### D-20 · Таймауты сделки (авто-разрешение) — `decided` (owner-pivot) · **амендирует D-08**
**Решение:** Два предохранителя-таймаута, оба **72ч**, в воркере:
- `AGREED` backstop: оба молчат 72ч от создания → авто-отмена (RELEASE Лене, item→ACTIVE) — закрывает обоюдное молчание *до* передачи.
- `GIVER_CONFIRMED` авто-зачёт: Маша подтвердила, Лена 72ч **не подтвердила И не оспорила** → **авто-завершение в пользу Маши** (CREDIT Маше). Молчание трактуем «забыла нажать» → честно закрыть в пользу публично-подтвердившей Маши.
Таймеры **замораживаются** при открытом споре (D-21).
**Почему:** баллы/вещь не зависают навсегда; авто-зачёт защищает Машу от «получила вещь → молчу → верну».
**Gate:** owner-locked (явно решил в пользу Маши).

### D-21 · Спор (DISPUTED) + кнопка «проблема» — `decided` (owner-pivot)
**Решение:** Кнопка **«проблема»** у каждой стороны в `AGREED`/`GIVER_CONFIRMED` → `DISPUTED` → **ручная модерация** (в MVP, не отложено). Спор замораживает таймеры и HOLD, item остаётся RESERVED, CREDIT не пишется. Два выхода модератора: **в пользу Маши** (передача была → COMPLETED, CREDIT Маше) / **в пользу Лены** (Маша соврала → CANCELLED, RELEASE Лене, **Маше штраф рейтинга** за фрод). Это «out» Лены, если Маша соврала про «Я отдала» (вместо «забрала» жмёт «проблема»).
**Почему:** второй предохранитель рядом с таймаутом; исход делится по линии «промолчал (в пользу Маши) / возразил (спор → в пользу Лены)». Защищает Лену без авто-наказания.
**⚠️ MVP:** ручная очередь, без авто-арбитража (объём низкий на альфе); SLA модерации — Sprint 7+.
**Gate:** owner-override (рекомендация gate была отложить — owner включил в MVP).

### D-22 · Штраф-матрица отмены/no-show (accept-gate) — `decided` · **заменяет D-09**
**Решение:** (на стадии `REQUESTED` холда ещё нет — отказ ничего не стоит обеим)

| Триггер | Маша | Лена | Item | HOLD |
| --- | --- | --- | --- | --- |
| Маша отклоняет на REQUESTED / таймаут окна | — | — | →ACTIVE | холда не было |
| Маша отменяет после accept (AGREED) | −0.1 | — | →ACTIVE | RELEASE Лене |
| Лена отменяет (AGREED / GIVER_CONFIRMED) | — | −0.05 | →ACTIVE | RELEASE Лене |
| backstop 72ч (оба молчат) | — | **−0.05 безусловно** | →ACTIVE | RELEASE Лене |
| авто-зачёт 72ч (Лена молчит) | + (completed) | нейтрально | →HANDED_OVER | burn (постоянный дебет) |
| спор в пользу Лены | **−1.0 / врем. бан** (фрод, owner 2026-06-27) | — | →ACTIVE | RELEASE Лене |

**Zero CREDIT на любой отмене** (anti-cancel-farming). **Отказ Маши на REQUESTED — без штрафа** (safety-вет не наказывается). Маша после «Я отдала» отменить не может (только Лена / таймаут / спор). Асимметрия −0.1/−0.05 = бóльшая ответственность инициатора передачи; receiver-no-confirm = 0 (HOLD уже уплачен). Фрод (спор в пользу Лены) — **−1.0 / временный бан** (owner 2026-06-27): подтверждённый обман тяжелее простого срыва. **T5 backstop = −0.05 безусловно** (чат-поблажка убрана; BA+PM approve 2026-06-27 — геймится «приветом», симметрия с T4b); PM-гардрейл: WS-копи нейтральная, не-обвинительная (D-14).
**Gate:** owner-pivot; BA+PM (T5-sign-off 2026-06-27).

### D-23 · Удаление вещи с живым Deal — `decided` (owner, 2026-06-27) · заменяет Interest-clause D-08
**Решение:** `DELETE /items/{id}` при живом Deal — **по статусу**: `REQUESTED` → авто-decline (как T1c, без штрафа/холда); `AGREED`/`GIVER_CONFIRMED` → cascade-cancel + RELEASE получателю (zero CREDIT, D-22); `DISPUTED` → **блок 423** «спор открыт» (аудит-трейл сохраняется); терминальные (COMPLETED/CANCELLED) → удаление без эффекта на Deal. Sprint 4 — interim-guard (423 на любой живой Deal, закрывает orphaned-HOLD дыру сразу), Sprint 6 — полный cascade.
**Почему:** старый D-08 («удаление при активном интересе → авто-reject всех + RELEASE») — Interest-эра, ретайрнут. Гибкая политика держит orphaned-HOLD закрытой и защищает контекст спора от потери.
**Gate:** owner (2026-06-27); BA (атомарность cascade).

---

## Уточнения Sprint 5 start-gate (D-24 … D-25) — `decided`, 2026-06-27

> Источник: HARD RULE #1 start-gate Sprint 5 (`product-manager` + `business-analyst` + `ux-researcher` → все `approve_with_changes`, ноль revise). Это уточнения контракта/гард-предикатов под D-19/D-21, не новая экономика. Полная машина — [architecture/deal-flow.md](architecture/deal-flow.md).

### D-24 · Модератор-роль для admin-resolve (T8) — `decided` (BA-gate, Sprint 5)
**Решение:** MVP-гард модератора — колонка `User.is_moderator` boolean (`default False`, NOT NULL), выставляется через DB-seed / admin-CLI вручную (нет self-promotion-эндпоинта). JWT роль **не кодирует** — guard читает `is_moderator` из БД на каждом запросе (отзыв роли мгновенен, не ждёт ротации токена). `POST /admin/deals/{id}/resolve` доступен только при `is_moderator=True`, иначе **403** (это не enumeration-вектор — путь и так под auth). Колонка добавляется миграцией Sprint 5.
**Почему:** именованный auth-scope (D-21) требует, чтобы «модератор» был представлен в данных. DB-флаг — минимальная честная реализация для альфы; JWT-claim добавил бы revocation-лаг. UI-очередь модерации + SLA — Sprint 7 (D-21 «ручная очередь»); Sprint 5 = только backend-эндпоинт + логика двух исходов.
**Gate:** BA (start-gate Sprint 5).

### D-25 · Чат сделки — доступ и жизненный цикл — `decided` (BA+PM+UX gate, Sprint 5)
**Решение:** `GET /deals/{id}/chat` (cursor) + `POST /deals/{id}/chat` — guard: `current_user.id ∈ {giver_id, receiver_id}`, иначе **404** (анти-enumeration: deal-id последователен). **Write** разрешён в `AGREED` / `GIVER_CONFIRMED` / `DISPUTED` (чат = аудит-трейл спора), **422** в терминальных (`COMPLETED` / `CANCELLED`). **Read** — во всех статусах (история до purge). `ChatMessageRead` = `{id, sender_id, text, created_at}` — **без edit/delete API** (immutable, evidence-grade). **Persist-before-broadcast** (сообщение в БД → потом WS-fanout). Системные сообщения платформы (seed на AGREED «договоритесь о встрече», статус-переходы) — отдельный признак отправителя (`sender_id = NULL` → system). Purge по D-15 (90 дней после терминала) — воркер Sprint 6+.
**Почему:** deal-id-enumeration + leak истории чужой сделки = IDOR (зеркалит Sprint-2/3 item-IDOR-фикс). 404-вместо-403 не подтверждает существование сделки. Immutable-чат держит спор-evidence чистым (D-21). Write-в-DISPUTED нужен, чтобы стороны догрузили контекст для модератора.
**Gate:** BA + PM + UX (start-gate Sprint 5).

---

## Уточнения Sprint 6 start-gate (D-26) — `decided`, 2026-06-27

> Источник: HARD RULE #1 start-gate Sprint 6 (`product-manager` + `business-analyst` + `ux-researcher` → все `approve_with_changes`, ноль revise). Контракты реализации воркеров/отмен/cascade под залоченные D-20/D-22/D-23 — не новая экономика. Микрокопи — [ux/sprint-6-microcopy.md](ux/sprint-6-microcopy.md).

### D-26 · Контракты таймаут-воркеров, отмены и cascade — `decided` (BA+PM+UX gate, Sprint 6)
**Решение (атомарность/идемпотентность, обязательно при коде):**
- **B-1 TOCTOU:** воркеры T5/T6 берут `SELECT deal FOR UPDATE`, затем **под локом** re-check `status` + `disputed_at IS NULL` + порог времени. Кандидаты выбираются без лока, авторитетная проверка — под локом (гонка dispute-vs-таймаут на границе 72ч → проигравший no-op).
- **B-2 lock-order:** `deal FOR UPDATE` → потом `pg_advisory_xact_lock(user)` (через `apply_ledger_entry`), как в `receiver_confirm`. Обратный порядок = deadlock с параллельным T3.
- **B-3 / ключи (distinct):** T5 RELEASE `release:deal:{id}:timeout` (advisory-lock **receiver_id**); T6 CREDIT `credit:deal:{id}` (shared с T3/T8-giver → ON CONFLICT дедуп, advisory-lock **giver_id**); cascade RELEASE `release:deal:{id}:cascade`; T4a/T4b RELEASE bare `release:deal:{id}`. Все мутации баланса — через `apply_ledger_entry` + `atomic()` (инвариант №2).
- **M-4 cancel идемпотентность:** `cancel()` (T4a/T4b) — guard по статусу под `FOR UPDATE`: если уже `CANCELLED` → return **до** `apply_penalty` (двойной tap не задваивает −0.1/−0.05). actor-guard: `current_user ∈ {giver,receiver}` иначе 404; Маша после giver-confirm (GIVER_CONFIRMED) → **422** (sequencing, T4b только Лена).
- **M-1 reminder dedup:** Valkey `SET reminder:{deal_id}:{tp} EX 7d NX`; за один прогон шлём только **highest-passed** timepoint (нижние passed помечаем sent без отправки — no backfill). WS best-effort (offline-клиент дроп — до push S8).
- **m-2 single source:** `LIVE_DEAL_STATUSES = (REQUESTED, AGREED, GIVER_CONFIRMED, DISPUTED)` в `models/enums.py` — дедуп `deal_service._LIVE` / `items._LIVE_DEAL` / cascade-guard.
- **Cascade единый исполнитель** (PM M-2): логика `DELETE /items/{id}` (по статусу D-23) живёт в `deal_service`, не раздвоена с `items.py`. Удаление item → Deal/chat cascade-FK; ledger (no FK) сохраняется.
- **UX (HARD RULE #3, impeccable):** «Отменить сделку» = destructive text-link (не co-equal с primary, divider, между primary и «Есть проблема»); cancel-confirm-shim (generic `ConfirmSheet`, копи «показатель надёжности» не «штраф», CTA «Да, отменить» vs «Да, открыть спор»); **нет countdown'а Лене** (только Маше ≤24ч); reminder-баннер в слоте lead-text, не поверх.
- **Config (Settings, `ge=1`):** `DEAL_REQUEST_TIMEOUT_HOURS=6` / `DEAL_AGREED_TIMEOUT_HOURS=72` / `DEAL_GIVER_CONFIRMED_TIMEOUT_HOURS=72`; `deal_reminder_hours=[4,24,48,71]`; `giver_cancel_penalty=0.1` / `receiver_cancel_penalty=0.05` / `agreed_timeout_penalty=0.05`.
**Почему:** воркер на ARQ-cron (5мин) + параллельные user-action'ы создают гонки на границе таймаута; TOCTOU-под-локом + idempotency-ключи + status-guard делают исход детерминированным без double-credit/release. Cancel-by-status защищает от двойного штрафа на ретрае. Reminder-NX держит каденс без спама.
**Gate:** BA (B-1..B-3/M-1..M-4) + PM (scope/границы/каденс) + UX (копи-регистр/иерархия).
**Note (carry из S5 closure, амендит D-22):** temp-ban (`banned_until`) гейтит `request` + `accept` (новые engagement'ы), но **НЕ** in-flight `confirm`/`dispute` — сознательно, чтобы бан фродера не застрял контрагента в живой сделке.

---

## Уточнения Sprint 7 start-gate (D-27 … D-29) — `decided`, 2026-06-27

> Источник: HARD RULE #1 start-gate Sprint 7 (`product-manager` + `business-analyst` + `legal-advisor` + `ux-researcher` + `license-engineer` → все пять `approve_with_changes`, ноль revise, ноль концептуальных блокеров). Самый тяжёлый по гейтам спринт (реальная нейромодерация + 4 юр-документа + consent + trans-border). Owner-вводные 2026-06-27: провайдер = **Gemini Flash-Lite** (D-29), retention-воркеры → Sprint 8 (нота к D-15).

### D-27 · Confidence-routing + `NEEDS_REVIEW` + ручная очередь модерации — `decided` (PM+BA gate, Sprint 7)
**Решение:** Реальный провайдер возвращает расширенный `ModerationResult`: `confidence_category: float|None`, `confidence_condition: float|None` (состояние — высоко-ставочная ось, двигает цену D-02), `needs_manual_review: bool` (провайдер может потребовать ручную проверку даже при высокой уверенности — borderline-prohibited). Порог — `Settings.moderation_confidence_threshold = 0.80` (тюнинг без миграции, `ge=0.0,le=1.0`). **Роутинг — в `process_item_moderation` (НЕ в провайдере):**
- `approved & condition!=None & confidence_condition≥порог & confidence_category≥порог & !needs_manual_review` → `PENDING→ACTIVE` (снимок цены D-02, как раньше).
- `approved & (любая confidence<порог | needs_manual_review)` → `PENDING→NEEDS_REVIEW` (вне ленты, ждёт модератора).
- `!approved` → `PENDING→REJECTED` (reason обязателен).
- `StubModerationProvider` ставит обе confidence=1.0, `needs_manual_review=False` → поведение не меняется (регрессия зелёная).

**Новый `ItemStatus.NEEDS_REVIEW`** (миграция S7 — единственная новая enum-добавка). Переходы: `PENDING→NEEDS_REVIEW` (авто, low-confidence) · `NEEDS_REVIEW→ACTIVE` (ручной approve) · `NEEDS_REVIEW→REJECTED` (ручной reject) · `NEEDS_REVIEW→PENDING` (resubmit, тот же max-2 счётчик). NEEDS_REVIEW **не в ленте**, виден владельцу в MyItems как «На проверке».

**Manual-queue эндпоинты (moderator-only, `ModeratorUser`/`is_moderator` как D-24; `/admin/*` под auth → для admin-путей 404 на неизвестный id, 403 не-модератору):**
- `GET /admin/moderation/queue` — список `status=NEEDS_REVIEW`, FIFO `created_at ASC`, offset-пагинация; возвращает item-контент + confidence + moderation_meta.
- `POST /admin/moderation/items/{id}/approve` (body: `condition: ItemCondition`, `category_id: int`) — под `SELECT FOR UPDATE` re-check `status==NEEDS_REVIEW` иначе **422** (идемпотентность по статусу, без ledger-записи — нет цены до этого, нет HOLD); цена = `compute_price_points(category.base_price_points, condition)` (тот же call-site, без дублирования) → ACTIVE; moderation_meta += `{manual_approve, moderator_id}`.
- `POST /admin/moderation/items/{id}/reject` (body: `reason: RejectionReason`) — тот же FOR UPDATE-guard → REJECTED + `rejected_reason`.
- WS `item:moderated` владельцу после commit (best-effort, мобила реконсилит на focus-refetch — L2 из S6).

**MVP-объём (PM scope-discipline):** custom moderator-UI **НЕ строим** (альфа 20-30 тестеров → ~5-10 ручных кейсов всего); модератор работает через эндпоинты (curl/Postman/простая форма). Полный dashboard + SLA — post-alpha. Latency реального провайдера — **мониторимый config-knob, не hard-SLA** (`neuro_timeout_sec`, timeout→ручная очередь); p99>5min → fallback на stub (kill-switch). Re-submit ×2 (Sprint 2) не меняется; PROHIBITED → без re-submit.
**Почему:** состояние задаёт цену (D-02), поэтому low-confidence-состояние не должно молча выставлять цену — оно уходит человеку. NEEDS_REVIEW отделяет happy-path (auto-approve) от edge-case без раздувания ops-стека на альфе.
**Gate:** PM (3-tier scope) + BA (контракты/статус-машина/идемпотентность).

### D-28 · Явный захват согласия (152-ФЗ ст.9) + trans-border purpose — `decided` (legal+BA+UX gate, Sprint 7) · амендит D-14
**Решение:** Текущий неявный захват consent (timestamp как побочка `/auth/verify`, без действия пользователя) — **юридически ничтожен** под ст.9 152-ФЗ (legal HIGH#2). Заменяется явным:
- **`POST /auth/verify`** несёт `consent: {version, phone_pd, geo_pd, trans_border, age18, tos}` (все bool + version-строка). Сервер валидирует **до** создания пользователя.
- **Гейт регистрации (422 если false/mismatch):** `phone_pd && age18 && tos` обязательны (`consent_required`/`age_required`/`tos_required`); `version != settings.consent_version` → `consent_version_mismatch` (re-consent при бампе версии).
- **`geo_pd` может быть false** → приложение уходит в ручной fallback города (D-17), регистрация НЕ блокируется (ст.9 «свободность»: гео — отделимая цель с фолбэком, форсить нельзя).
- **`trans_border` может быть false** → юзер регистрируется/свайпает/получает, но `POST /items` (загрузка) → **422 `trans_border_consent_required`** (нейромодерация Gemini обязательна для публикации, фото = ПД → ст.12). Декларируемо разблокируется при выдаче согласия.
- **Хранение — append-only таблица `user_consents`** (миграция S7): `user_id`, `consent_version`, `phone_pd`/`geo_pd`/`trans_border`/`age18`/`tos` (bool), `given_at` (server-side), `platform`, `doc_hash_pp`/`doc_hash_tos` (SHA-256 текста документа на версии — аудит-доказательство под ст.9). `User.consent_given_at`/`consent_version` остаются денормализованным быстрым снимком (обновляются в той же atomic-txn; существующий юзер при ре-верификации с новой версией → UPDATE). Per-purpose booleans нужны, чтобы доказать Роскомнадзору, на какие цели согласие дано (особенно гео + trans-border).
- Age-18 — self-attestation (для альфы достаточно, хранится `age18` + timestamp).
**Почему:** ст.9 требует согласия **до** обработки + однозначного действия пользователя; неявный timestamp не переживёт аудит. Per-purpose + doc-hash = реконструируемое доказательство. Trans-border (ст.12) — отдельная цель, потому что фото уходит зарубежному провайдеру (D-29).
**Gate:** legal-advisor (ст.9/12 модель) + BA (контракт verify/таблица) + UX (4+2 чекбокс-структура, unchecked-default).

#### Амендмент D-28a · Consent — пост-логин гейт (B-08) — `decided` (legal+BA+ux gate, 2026-06-27)

**Проблема:** consent гейтился на `signed-out` (RootNavigator) и собирался внутри `/auth/verify` → переспрашивался на КАЖДОМ входе/выходе/протухшем токене. UX-баг + несоответствие «согласие берётся один раз».
**Решение (owner-директива, оба гейта `approve_with_changes`):**

- **Логин всегда первым:** `POST /auth/verify` больше НЕ несёт `consent` (тело = `{phone, code}`). Аутентификация по номеру — основание **ст. 6 ч. 1 п. 5 (исполнение договора)**, не ст.9 → согласия не требует, нет утечки enumeration (код шлём всем).
- **Согласие — ПОСЛЕ логина:** новый `POST /users/me/consent` (authed). Блокирующий пост-логин `ConsentGate` (mobile) живёт через любые перезагрузки, пока не подан consent. Returning-юзер с актуальной версией — гейт не видит.
- **Сигнал `consent_required`** = `consent_given_at is None || consent_version != settings.consent_version`. Источник истины — `GET /users/me` (на каждом старте/реконнекте) + `TokenOut.consent_required` (быстрый сигнал сразу после логина).
- **Required-to-proceed теперь `age18 && tos`** (НЕ `phone_pd` — он стал audit-only, т.к. телефон по ст.6, не ст.9). `geo_pd`/`trans_border` опциональны как раньше.
- **Гео-гард:** запись точных GPS (`lat`/`lon`) в `PATCH /users/me` → **422 `geo_consent_required`** без `geo_consent` (новая денорм-колонка `User.geo_consent`, зеркалит `trans_border_consent`). Ручной `district` (D-17, гео-денайд фолбэк) — БЕЗ гарда (это альтернатива GPS).
- **Legal-доки:** Цели 1 (аутентификация) и 5 (безопасность) в `pd-consent.md`/`privacy.md` переведены с ст.9 на **ст. 6 ч. 1 п. 5**; раздел 6.1 и шаблон 11.1 переписаны под пост-логин порядок.
**Правило bump/no-bump версии (legal):** существенное изменение (новая цель, новый trans-border-провайдер, расширение перечня ПД) → bump `consent_version` + повторный гейт всем. Несущественное (уточнение формулировок/основания, опечатки, без изменения объёма обработки) → без bump. Перевод основания ст.9→ст.6 для Целей 1/5 = уточнение характеристики (объём обработки не меняется) → версия остаётся, без форс-ре-консента.
**Gate:** legal-advisor (`approve_with_changes`: основания ст.6, гео-гард, тексты) + business-analyst (`approve_with_changes`: контракт consent_required, `/users/me/consent`, навигатор) + ux-researcher (mobile-спека гейта).

### D-29 · Провайдер нейромодерации (alpha) = Gemini Flash-Lite + trans-border-чеклист — `decided` (owner-directed, Sprint 7) · реализует слот D-05
**Решение:** Реальный провайдер для альфы — **Google Gemini Flash-Lite** (vision-LLM): классификация категории + состояния (NEW/GOOD/FAIR, двигает цену D-02) + скрининг запрещёнки одним vision-вызовом. Owner-выбор 2026-06-27 (D-05 оставлял выбор за владельцем; owner принимает trans-border legal-риск, «легал за мной»). За интерфейсом `ModerationProvider`: `make_moderation_provider` ветвится на `settings.neuro_provider` (`stub` | `gemini`); **`stub` — kill-switch + dev/test-дефолт** (флип `NEURO_PROVIDER=gemini` + рестарт воркера = включение, обратно = revert, без миграции). Gemini — **зарубежный (US)** → ст.12 trans-border (D-28 `trans_border` consent + раскрытие в Политике).
**Trans-border технический чеклист (license-engineer, обязателен в коде):**
- EXIF/GPS снят до вызова (Sprint 2, `images.py`, tested) + **defensive zero-EXIF assert** на провайдер-пути.
- **Data-minimization:** провайдеру уходят **только байты фото + category-hint**, НИКОГДА `user_id`/`phone`/`name`/`lat`/`lon`/`district` (адаптер не имеет доступа к user-объекту).
- **No-train флаг** (`neuro_no_train=True`) — адаптер обязан выставлять опцию отказа от обучения на наших фото; prod-guard: `is_prod & gemini & !no_train` → refuse boot.
- Фото **по значению** (bytes в запросе) либо short-TTL presigned GET (TTL ≤ таймаут вызова), не публичный URL.
- **Audit:** `Item.moderation_meta += {provider, model, confidence_*, trans_border: true}` — доказуемо, какие фото покинули РФ.
- Cost-guardrails: `neuro_timeout_sec` (timeout→ручная очередь, без retry-storm), дневной cap через Valkey-счётчик (reuse D-04 infra) → breach→ручная очередь + alert, bounded retries, провайдер-side budget cap out-of-band.
**Config (env-only, prod-guarded как JWT/SMS, dev-safe дефолты):** `neuro_provider="stub"`, `neuro_endpoint`, `neuro_model_id`, `neuro_api_key` (SECRET, `.env.example` — пустой плейсхолдер), `neuro_timeout_sec=30`, `moderation_confidence_threshold=0.80`, `neuro_no_train=True`, `neuro_trans_border` (audited). Prod-guards в `_forbid_insecure_prod`: prod & не-stub → `neuro_api_key`+`neuro_endpoint` непустые; prod & stub → loud warning (stub auto-approve = дыра запрещёнки); prod & gemini & !no_train → refuse boot.
**Lic-чистота (если позже self-host):** только MIT/Apache/BSD веса (CLIP MIT, SigLIP/DINOv2 Apache — ALLOW); **DENY** CC-BY-NC / research-only / non-commercial + Llama-community без legal-sign-off (состояние двигает цену → коммерческий критический путь).
**⚠️ Legal-риск:** trans-border передача фото в Google (US, не в перечне адекватной защиты РКН) — owner принял (D-05). НЕ снимает требование ст.12-согласия (D-28) — это разные правоотношения (риск оператора vs право субъекта).
**Gate:** owner (выбор Gemini) + license-engineer (trans-border чеклист/config/lic) + legal-advisor (ст.12-связка).

---

## Уточнения Sprint 8 start-gate (D-30 … D-34) — `decided`, 2026-06-27 (финальный спринт MVP)

> Источник: HARD RULE #1 start-gate Sprint 8 (`product-manager` + `business-analyst` + `legal-advisor` + `license-engineer` + `ux-researcher` → все пять `approve_with_changes`, ноль концептуальных блокеров). Финальный спринт — много кода + много **owner/infra-действий** (EAS, keystore, RF-OTA-деплой, реальная доставка RuStore/FCM, seed, dashboard-tool). Каждый scope-item разделён на buildable-code vs owner-action.

### D-30 · Push-события (перемап на deal-модель) + push-абстракция — `decided` (PM+BA+license gate, S8)
**Решение:** Push-события из старого скоупа (`interest:created`/`interest:chosen`) — **Interest-era, ретайрнуты** (D-18). Перемап на текущую deal-машину (D-18..D-26), payload = `{event_type, entity_id}` ТОЛЬКО (no PD; контент мобила тянет с RF-бэка по entity_id):
| event_type | trigger | получатель |
| --- | --- | --- |
| `deal:requested` | T1a | giver |
| `deal:accepted` | T1b | receiver |
| `deal:giver_confirmed` | T2 | receiver |
| `deal:completed` | T3/T6 | обе стороны |
| `deal:cancelled` | T4a/T4b/T5/cascade | обе стороны |
| `item:moderated` | модерация→ACTIVE/REJECTED/NEEDS_REVIEW | owner |
**Абстракция (BA Contract 5):** `PushProvider` Protocol (`send(device_token, platform, payload)`), `NoopPushProvider` — dev/test-дефолт + kill-switch (реальная доставка = owner, как `DevSmsProvider`); `make_push_provider` ветвится на `push_provider` (`noop`|`rustore`). **Push — additive к WS** (best-effort, не блокирует txn; шлётся всегда, не «только offline» — простота альфы). Типизированный payload с no-PD-инвариантом (тест: PD-поле не сериализуется). `device_tokens` (user_id FK CASCADE, token, platform, UNIQUE(user_id,platform)) + `POST /push/register` (upsert idempotent). Токены чистятся при account-deletion. Config: `push_provider="noop"`, `push_rustore_*`/`push_fcm_*` — env-only secrets, prod-guarded (rustore+empty-cred → refuse boot).
**License (license-engineer):** RuStore **Universal** Push SDK (multi-transport RuStore+FCM, RF-resident primary) + FCM data-only fallback (Apache-2.0 client; data-only = no PD → trans-border-clean, подтверждено legal); RN-wrapper `react-native-rustore-push` MIT (pin version, single-maintainer). Expo Go не тянет native push → custom dev-client + `expo prebuild` + локальный config-plugin. **Owner-action:** RuStore Console app + Project ID, Firebase project + `google-services.json`, реальная доставка на устройстве.
**Privacy Policy update (legal, до go-live push):** добавить Цель-7 (push-доставка), процессоры RuStore (RF) + Google FCM (US, data-only), retention device-token = 7д после account-deletion. Отдельный consent-чекбокс НЕ нужен (Google уже раскрыт по D-29; OS-permission = affirmative act).
**Gate:** PM (event-remap) + BA (контракты) + license-engineer (SDK/lic/trans-border) + legal (push-PD-граница).

### D-31 · Left-swipe recovery (без balance-check) — `decided` (PM+BA+UX gate, S8)
**Решение:** «one-tap reclaim с balance-check» из скоупа — **Interest-era формулировка**; D-18 убрал HOLD на свайпе, reclaim бесплатен. `GET /swipes/missed` (последние 10 left-свайпов за 72ч, только `Item.status=ACTIVE`, newest-first, `swiped_left_at` для countdown); `POST /swipes/missed/{item_id}/reclaim` (удаляет `SwipeLeft` → вещь возвращается в фид органически через `NOT EXISTS`; 404 если нет свежего left-свайпа, 409 если вещь уже не ACTIVE; идемпотентно). Без points-cost. Старые `SwipeLeft` >7д чистит retention-batch. Mobile: **3-й сегмент «Пропущенные» в FavoritesScreen** (НЕ новая таба — таб-бар уже на 5 слотах, максимум). Config `swipe_missed_window_hours=72`, `swipe_missed_max=10` (no migration).
**Gate:** PM (поведение) + BA (контракты) + UX (placement/копи).

### D-32 · Retention-воркеры (ст.21 152-ФЗ) — `decided` (legal+BA gate, S8) · **блокер закрытия S8**
**Решение:** Воркеры авто-удаления, делающие published-Политику честной (HIGH#3 из S7). ARQ-cron, daily, идемпотентны (re-run = 0 мутаций), tunable-windows (Settings, no migration), log-counts:
- **photo-S3-purge:** `Item.status IN (HANDED_OVER, REJECTED)` & `terminal_at < now()-7d` → `storage.delete(key)` + `Item.photos=[]` (идемпотентность по пустому массиву). Нужна колонка **`Item.terminal_at`** (set атомарно при переходе в HANDED_OVER/REJECTED) + **`StorageProvider.delete(key)`**. batch 200.
- **chat-purge:** `Deal.status IN (COMPLETED, CANCELLED)` & `COALESCE(receiver_confirmed_at, cancelled_at) < now()-90d` → `DELETE chat_messages WHERE deal_id IN batch`. Нужна колонка **`Deal.cancelled_at`** (set при любом переходе в CANCELLED). batch 500.
- **phone-pseudonymize:** `User.deleted_at < now()-30d` & `phone NOT LIKE 'pseudo:%'` → phone = `pseudo:{hmac_sha256(phone, PHONE_HASH_SALT)}` + null `name/avatar/lat/lon/city/district` (purpose-limitation, legal); хэш хранится 12мес → потом phone=`purged`. Нужны: account-deletion-якорь (D-33), secret **`phone_hash_salt`** (prod-guarded), колонка `User.phone` → **String(80)**.
- **ledger 36мес** (ст.196 ГК) — no purge на альфе (комментарий-якорь). **`moderation_meta`** — no purge (audit, no image-bytes — tester verify).
**После go-live воркеров:** убрать temporal-qualifier (§6.8) из Политики (он был переходным). **S8 не закрыт, пока воркеры не задеплоены + verified** (tester time-mocked).
**Gate:** legal (windows/ст.21) + BA (guard-предикаты/идемпотентность/колонки).

### D-33 · Account-deletion (Path A) + UserConsent переживает удаление (L2) — `decided` (legal+BA gate, S8)
**Решение:** ст.21 «право на удаление» требует deletion-триггер (он же якорь для D-32 phone-pseudonymize). **Path A (legal+BA recommend):** `DELETE /users/me` (auth, идемпотентно) → `User.deleted_at=now()` + null `name/avatar/city/district/lat/lon` (immediate PD-минимизация; phone — позже воркером 30д); деактивация: `get_current_user` при `deleted_at IS NOT NULL` → **403 `account_deleted`**; если есть живой Deal (`LIVE_DEAL_STATUSES`, giver|receiver) → **409 `active_deal_exists`** (защита HOLD/чата контрагента); чистит device_tokens. НЕ hard-delete (иначе каскад убьёт consent-аудит). Колонка `User.deleted_at` (nullable, index).
**L2 (legal §3 + BA Contract 2):** `UserConsent.user_id` FK `ondelete=CASCADE` → **`SET NULL`** (+ `user_id` nullable): consent-аудит **переживает** удаление юзера как доказательство законной обработки (ст.9), 3 года (ст.196 ГК); orphan-чистка >3г — позже. Миграция.
**Gate:** legal (ст.21/ст.9 survival) + BA (контракт/каскад).

### D-34 · Analytics (анонимны) + L3 trans-border-allowlist инверсия — `decided` (BA+legal+security gate, S8)
**Решение (analytics):** Воронки ликвидности — **first-party RF-бэк** (НЕ foreign SaaS — license DENY на GA4/Amplitude/Mixpanel/Firebase-Analytics). Таблица `analytics_events` (event_type, **session-псевдоним** не raw user_id, entity-refs item_id/deal_id, props JSONB, created_at; **no FK** — события переживают удаление юзера). **No-PD-инвариант (legal §5):** props НЕ содержат `phone/name/lat/lon/avatar_url/text/email` (guard-проверка в `emit()` → ValueError); city-level гео допустим; **session_id = sha256(token)[:16]** (не сам токен). Так published-Политика «обезличенном виде» (Цель-6) остаётся честной без апдейта. 5 воронок (sms_sent→verified; feed_loaded→swipe_right(favorite); deal_requested→accepted; giver_confirmed→completed; item_uploaded→active/rejected/needs_review). **72ч-cohort = SQL поверх prod-таблиц** (users.city + `Item.activated_at`/`terminal_at`), не dashboard-tool (альфа 20-30). Нужна колонка **`Item.activated_at`** (set при первом переходе в ACTIVE).
**Решение (L3, security S7-LOW):** `Settings.neuro_is_trans_border` — инвертировать в **RF-резидент-allowlist** `_RF_RESIDENT = {stub, yandex_vision}`; `return neuro_provider not in _RF_RESIDENT` → новый foreign-провайдер **fail-closed** (ст.12-гейт срабатывает по умолчанию). One-line, no migration.
**Gate:** BA (схема/emit) + legal (privacy-граница) + security (no-PD/fail-closed).

### D-35 · B-04 профиль — аватар = обычные ПД, RF-резидент, bio ≤ 120 — `decided` (legal-advisor, 2026-06-28)
**Решение:**
- **Классификация аватара:** фотография профиля пользователя обрабатывается как **обычные персональные данные** (изображение) по ст. 3 152-ФЗ. Статья 11 (биометрические ПД) **не применяется** — биометрической идентификации личности по аватару не производится ни Оператором, ни сторонними сервисами.
- **RF-резидент, без trans-border:** аватар хранится исключительно в Timeweb Cloud Storage (РФ). Аватар **не передаётся** зарубежным CV/vision/face-recognition провайдерам (в том числе Gemini) без отдельного явного биометрического согласия по ст. 11 ч. 4. В MVP нейромодерации аватара нет; нарушения реагируются на жалобы (reactive-report).
- **bio:** поле «о себе», String(160) в БД, `max_length=120` в Pydantic-схеме. Основание обработки — ст. 6 ч. 1 п. 5 (исполнение договора), согласия не требует. В bio запрещены ПД третьих лиц, контакты и спецкатегории ПД (ст. 10 152-ФЗ) — зафиксировано в ToS § 5.5.3 и community-rules § 4.6.
- **Удаление при account-deletion:** аватар (`avatar_url`) и bio обнуляются немедленно в `account_service.delete_account()`; файл аватара удаляется из S3 best-effort после коммита (≤ 24 ч).
- **Документы:** privacy.md, pd-consent.md, tos.md, community-rules.md обновлены (2026-06-28) — добавлены классификация аватара, bio в перечень категорий ПД Цели 1, сроки удаления, видимость профиля участникам сделки, запреты в bio/аватаре. consent_version не бампался (уточнение раскрытия без расширения объёма обработки — D-28а правило bump/no-bump).
**Почему:** аватар без face-recognition не подпадает под ст. 11; trans-border для аватара создал бы избыточный барьер при регистрации. bio ≤ 120 — принцип минимизации (ст. 5 ч. 1 п. 5).
**Gate:** `voltagent-biz:legal-advisor` (HARD RULE #1, изменение ПД-модели пользователя).

**Owner-action checklist (S8, не код — pre-launch блокеры онбординга):** заполнить плейсхолдеры оператора в 4 доках; Privacy Policy — добавить Цель-7 push + retention профиль-полей при удалении; Роскомнадзор ст.22-filing (Google как trans-border процессор — покрывает и FCM); EAS keystore-gen + out-of-band backup; RF-OTA-деплой (expo-open-ota на Timeweb S3 + RF CDN + code-signing); RuStore Console + Firebase creds; подписанный APK на лендинге; prod `docker-compose.yml` с `valkey/valkey:8-alpine` (D-16, no Redis 8+ SSPL); seed 50-100 вещей + 20-30 тестеров.

**Нота к D-15 (retention enforcement) — owner-directed 2026-06-27:** ARQ-воркеры авто-удаления по срокам D-15 (фото S3 через 7д после HANDED_OVER/REJECTED; псевдонимизация телефона 30д/хэш 12мес; chat 90д уже в S6) **отложены в Sprint 8** (S7 — самый тяжёлый: реальный провайдер + 4 документа + consent). Политика конфиденциальности публикуется с **честной временной оговоркой**: «Автоматическое удаление данных в указанные сроки вводится до начала публичного тестирования» (legal-advisor подтвердил: honest & defensible для альфы). **Sprint 8 — блокер закрытия:** retention-воркеры обязаны быть до публичного теста; tester/security S8 верифицируют. До тех пор published-обещание = ровно то, что энфорсится.

---

## Машины состояний (FR-линза, авторитетно для кода)

> ⚠️ **Амендировано пивотом D-18…D-22 (2026-06-27).** Авторитетная версия машины сделки + переходы (T1–T8) — [architecture/deal-flow.md](architecture/deal-flow.md). Ниже — синхронизированная сводка.

### Item
`PENDING` → `ACTIVE` (модерация) · `PENDING` → `REJECTED` (не прошла, `rejected_reason`) · `ACTIVE` → `PENDING_ACCEPTANCE` (**получатель запросил «Хочу забрать»**, без холда, вещь out-of-feed, D-18) · `PENDING_ACCEPTANCE` → `RESERVED` (**Маша «Принять»**, атомарно с HOLD + Deal→AGREED) · `PENDING_ACCEPTANCE` → `ACTIVE` (Маша «Отклонить» / таймаут окна — без холда, назад в ленту) · `ACTIVE` → `REJECTED` (админ) · `RESERVED` → `HANDED_OVER` (двойное подтверждение / авто-зачёт / спор-за-Машу, атомарно с CREDIT) · `RESERVED` → `ACTIVE` (отмена/таймаут/спор-за-Лену — назад в ленту; чужие избранные сами «доступно» по деривации) · `REJECTED` → `PENDING` (re-submit, max 2). Поля: `+PENDING_ACCEPTANCE`, `rejected_reason`, `resubmit_count`. Непредусмотренный переход → 422.

### Favorite (новая, D-18)
Не машина состояний — append-only множество пар `(user_id, item_id)`. `UNIQUE(user_id,item_id)` (повтор → `ON CONFLICT DO NOTHING`), `INDEX(item_id)`, **без холда**. Отображение «Забрали (не тобой)» — вычисляется на лету из `item.status` + наличия своего Deal (не колонка). При claim'е своя Favorite-строка удаляется.

### Interest — `retired` (D-18)
Удаляется. Свайп вправо → `Favorite` (без холда); инициация сделки → claim-на-Deal (HOLD ставится здесь). Паттерн HOLD/RELEASE/advisory-lock переезжает на claim-pathway.

### Deal (D-19/D-20/D-21/D-22; greenfield — ещё не построен)
`REQUESTED` (Лена запросила, **без холда**, ждём Машу) · `AGREED` (Маша приняла → HOLD, чат) · `GIVER_CONFIRMED` (Маша «Я отдала», таймер 72ч) · `DISPUTED` (кнопка «проблема», таймеры/HOLD заморожены) · `COMPLETED` (терминал) · `CANCELLED` (терминал). Переходы (T1a–T8 в deal-flow.md): request→REQUESTED (Item→PENDING_ACCEPTANCE, без журнала, удалить Favorite) · REQUESTED→AGREED (Маша «Принять» — атомарно HOLD(−P) + Item→RESERVED) · REQUESTED→CANCELLED (Маша «Отклонить»/таймаут окна — без холда, Item→ACTIVE, без штрафа) · AGREED→GIVER_CONFIRMED (Маша «отдала», **без журнала**) · GIVER_CONFIRMED→COMPLETED (Лена «забрала» или 72ч авто-зачёт — CREDIT(+P) Маше, Item→HANDED_OVER, рейтинги) · AGREED/GIVER_CONFIRMED→CANCELLED (отмена/backstop — RELEASE Лене, no CREDIT, Item→ACTIVE, штраф D-22) · AGREED/GIVER_CONFIRMED→DISPUTED→{COMPLETED | CANCELLED} (модератор). Маша после «отдала» отменить не может. **Списание Лены (burn) и награда Маши (mint) — независимые idempotency-keyed ветки** (D-07/D-19). **Partial unique** `(item_id) WHERE status NOT IN ('CANCELLED')` — single-slot, но re-request после отказа.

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

### D-36 · B-05 модерация — Gemini multi-photo + дефект-ось + tryon-prep; try-on отложен — `decided` (PM + business-analyst + ux-researcher + license-engineer, 2026-06-28)
**Решение:**
- **Шкала 3→4** (NEW/LIKE_NEW/GOOD/FAIR) + **user-declared источник правды с нейро-санитаром** — экономика в поправке к D-02. Толерантная политика: завышение на ≥2 ранга → нейро-даунгрейд; иначе declared (1-ранговое завышение и занижение — проходят); ≥2 + низкая уверенность нейро → ручная очередь.
- **Нейропровайдер:** `GeminiModerationProvider` (D-29) обогащён — шлёт ВСЕ фото вещи (≤5) за 1 вызов + structured `responseSchema`. Оценка состояния **независимая** (declared в промпт НЕ передаётся — честный кросс-чек). Data-minimized как и раньше: только байты фото вещи + хинт категории, без user-полей. ~$0.001/листинг.
- **Дефект-ось (`Item.defect_flags`):** описательные теги (stain/pilling/tear/zipper_button/stretched/pet_smell/discoloration), показываются получателю в карточке, **цену НЕ двигают**. `condition_note` (≤80) — опц. свободная заметка юзера.
- **Try-on (fashn.ai) — ОТЛОЖЕН.** tryon-prep поля (`best_tryon_photo_index/type`, `tryon_available`) **захватываются в `moderation_meta` для будущего**, сам вызов не делается. Когда дойдём — отдельный `license-engineer` + `legal-advisor` гейт: фото ТЕЛА юзера → зарубежный AI = спец-категория ПД, новый получатель, **новая отдельная цель trans-border-согласия** (не piggyback на Цель 4).
- **License (B-05):** Gemini multi-image = тот же провайдер/ToS/no-train, что D-29 (объём не меняет binding); `trans_border_consent` достаточно (категория «фотографии вещей» уже мн.ч.). Фикс единичного «Только фото»→мн.ч. в pd-consent §11.3.
**Gate:** `product-manager` + `business-analyst` (экономика) + `ux-researcher` (REVISE→учтено) + `license-engineer` (APPROVE, 1 non-blocker).

### D-37 · Try-on (fashn.ai) + Gemini оба ВКЛЮЧЕНЫ на альфе — owner risk-acceptance — `decided` (owner-directed, 2026-06-28)
**Решение (директива владельца «делаем все»):**
- На альфе **оба** зарубежных AI включены: `neuro_provider=gemini` (модерация вещей, D-29/D-36) + `tryon_provider=fashn` (виртуальная примерка, B-13). Раздельные kill-switch'и; **код по-умолчанию безопасен** (`stub` / `disabled`), альфа-окружение включает оба через env (creds env-only, prod-guarded — как D-29).
- **Try-on РАЗМОРОЖЕН** (отменяет «ОТЛОЖЕН» в D-36): фича строится целиком — UI (шторка-деталь в «Сохранённых», B-13), захват фото тела, вызов fashn, cost-guard. Размещение = «Сохранённые» (не лента — vanity-spend), подтверждено ux+PM гейтом D-36-сессии.
- **Legal/152-ФЗ — ПОЛНОСТЬЮ на владельце** («legal история полностью на мне» — расширяет D-05 на fashn + body-photo). Сознательный risk-acceptance: запуск на альфе **без подписанного DPA (R-08)** и **без поданного РКН ст.22-amendment (R-09)**.
- **Обоснование риска (владелец):** «РКН заинтересуется только при ≥1000 юзеров» — альфа-объём ниже порога регуляторного внимания. Это **явный задокументированный приём риска**, не молчаливый обход: гейты (legal-advisor R-08/R-09, license-engineer) отработали в D-36-сессии и зафиксировали требования; владелец берёт их на себя.
- **Что строим всё равно** (дёшево + load-bearing, не зависит от risk-appetite): (1) **Отдельная цель согласия «виртуальная примерка»** (в живых доках — `pd-consent.md` Цель 6 / `privacy.md` Цель 7; «Цель 5» в ранних заметках = это же) — фото тела = чувствительная категория ПД → отдельная цель trans-border (НЕ piggyback на Цель 4). Захват **point-of-use** (`User.tryon_consent`, отдельный `POST /users/me/tryon-consent` при первом «Примерить») — это **специфичное информированное согласие**, сильнее глобального `consent_version`-bump'а, и не форсит re-consent всех ради фичи, которой большинство не воспользуется. Текст Политики/Согласия дополняется Целью 5 (раскрытие); глобальный version-bump отложен; `UserConsent.tryon` пишет аудит-строку на грант; (2) **storage-first в РФ** (ст.18 ч.5): body-photo заливается в Timeweb-S3 (РФ) **до** любого вызова fashn, EXIF-strip как везде; (3) **no-train + delete-after-fetch** во `FashnTryOnProvider` (raw body-shot удаляется из S3 сразу после получения результата); (4) KZ-VPS — pure pass-through (см. память `ai-providers-kz-vps`, не легал-фикс).
- **Owner-action follow-ups (НЕ код, идут параллельно):** R-08 DPA с fashn.ai (+ Google CDPA через Vertex), R-09 РКН ст.22 amendment до ~1000 юзеров, owner re-acceptance body-photo trans-border. См. BUGFIXES B-13.
**Gate:** owner (risk-acceptance, расширяет D-05); технические условия зафиксированы legal-advisor + license-engineer (D-36-сессия). Владелец сознательно принимает R-08/R-09 как открытые на альфе.

### D-38 · «Баллы как тормоз» на request, не только на accept (амендмент §5.3 / D-18) — `decided` (PM + business-analyst, B-17, 2026-06-29)
**Решение:** «Хочу забрать» (T1a) проверяет `balance(receiver) ≥ item.price_points` и блокирует заявку при нехватке (422 `insufficient_points` «Нужно N, у тебя M»). Восстанавливает исходную §5.3.1 «нет баллов → нет заявки», потерянную в D-18-пивоте (где осталась только accept-проверка).
**Почему:** single-slot — нищий получатель занимает единственный слот вещи → хозяин верифицирует, жмёт «Принять» → 422 → вещь зря выходит из ленты. Бьёт по ликвидности (главная метрика) + непрозрачно для получателя. Earn-in-window (заработать баллы между request и accept) — <5%, не блокер.
**⚠️ Accept-backstop СОХРАНЁН:** request-проверка read-only (snapshot, без advisory-lock — иначе риск deadlock при незафиксированном порядке локов); между request и accept баланс мог упасть (параллельный request) → accept-проверка под advisory-lock остаётся жёсткой финансовой гарантией. Два независимых guard. Инвариант №1 не затронут (read-only).
**Gate:** `product-manager` (Option A + backstop) + `business-analyst` (FR) — оба APPROVE.

### D-39 · Accept-gate отдающего — закрываемый, с push-less страховками (амендмент D-18, R1) — `decided` (ux-researcher, B-18, 2026-06-29)
**Решение:** accept-шторка (AcceptCard) перестаёт быть жёстким модальным трапом — закрывается свайпом вниз и тапом по фону. Закрытие = «отложить», НЕ принять/отклонить: заявка остаётся `REQUESTED` и видна строкой «Хотят забрать» в «Сделках», тап по которой открывает шторку заново. Safety-gate — это сам **accept** (отдающая видит trust-профиль перед HOLD и встречей), а не принудительный немедленный ответ.
**Почему:** трап раздражает и (побочно) перекрывает backdrop'ом список «Сделки», глотая тапы. Для женской аудитории «подумаю чуть позже» = доверие к платформе, а не каприз.
**Push-less страховки (must-have, т.к. push отложен D-10 → закрытую заявку легко забыть → риск ликвидности):** (1) счётчик-бейдж «N» на сегменте «Сделки» = `pending.length`; (2) таймер «осталось ~Xч» (окно `deal_request_timeout_hours=6`, T1c) в строке `DealRow` и в шапке шторки; (3) trust по D-13 — рейтинг в формате «★ x.x (N сделок)» + реальный аватар если есть.
**Контракт (источник правды — бэкенд):** `DealRead +created_at`, `IncomingRequester +deal_count`, `IncomingRequestRead +created_at`; WS `deal:requested` дополнено `created_at` + `requester.deal_count` + presign аватара → паритет live-WS и `/deals/incoming`-refetch.
**НЕ делаем:** отдельный таймер-nudge-баннер без пушей (нереализуем + бейдж/таймер достаточны на альфе 20-30 тестеров). Дистанция до забирающего — defer на post-alpha.
**Gate:** `ux-researcher` (APPROVE + 3 must-have). `impeccable` — инлайн.

### D-40 · Профиль контрагента в сделке (trust/safety перед встречей) — `decided` (PM+BA+ux+legal, B-19, 2026-06-29)
**Решение:** в активной/завершённой сделке каждая сторона видит публичный профиль ВТОРОГО участника — имя, аватар, рейтинг надёжности ★, число завершённых сделок (D-13). Это «отзывы» в нашей модели; текстовых отзывов нет и не делаем. Раскрытие — через `GET /deals/{id}/partner` (строгая whitelist-схема `CounterpartyProfile`, НЕ «User минус телефон»), вычисляется относительно вызывающего (giver↔receiver).
**Почему:** самовывоз из рук в руки (§7) с незнакомцем; для женской аудитории видеть, КТО второй человек, перед встречей = доверие и безопасность → поддержка ликвидности (доведение сделок до встречи).
**Состав и границы (минимизация ПД, 152-ФЗ ст.5 ч.5):** раскрываются {id, name, avatar_url, rating, deal_count, is_deleted}. **НЕ раскрываются** bio, телефон, lat/lon, district, согласия. Видно только участникам сделки (404 чужим — анти-энумерация); только на `AGREED/GIVER_CONFIRMED/DISPUTED/COMPLETED`; **не после `CANCELLED`** и не на `REQUESTED` (там giver видит `IncomingRequester`). Soft-deleted контрагент (D-33) → name/avatar=null + `is_deleted=true` → плейсхолдер «Участник удалён».
**Cold-start (ux):** при <3 завершённых сделок числовой рейтинг НЕ показываем (пол 4.0 читается как «низкий») → нейтральное «Новый участник». Едино во всех местах (`trustLine`), вкл. AcceptCard.
**Конфликты гейтов (разведены):** механизм — endpoint (ux) вместо встраивания в DealRead (PM/BA); bio — НЕ показываем (legal/PM/BA против ux); статусы — закрыть после CANCELLED (legal) при показе на COMPLETED (BA); SMS-✓-бейдж (PM) пропущен (100% verified, не различает).
**Legal safeguards:** must-have доки (`deal_count` + контекст в privacy.md/pd-consent.md) — сделано. Owner-action (не блокер): подсказка под полем «имя», реквизиты оператора. Риск принимает владелец (альфа <1000).
**Gate:** `product-manager` + `business-analyst` + `ux-researcher` + `legal-advisor` — все APPROVE. `impeccable` — инлайн.

### D-41 · Расширение каталога типов вещей на 4 (wardrobe-only), «быт» отложен — `decided` (PM+BA, B-22, 2026-06-29)
**Решение:** +4 гардеробных типа к каталогу (было 7): SPORTSWEAR «Спортивная одежда» (6), NIGHTWEAR «Бельё и ночная одежда» (3), SWIMWEAR «Купальники и пляжная одежда» (6), FORMAL_ACCESSORIES «Аксессуары для праздников» (6). Все base_price_points на ×3-сетке {3,6,9,12} (D-02).
**Почему именно эти:** закрывают реальные женские сезонные расхламления (спорт, бельё, пляж, праздничные аксессуары), улучшают/не роняют ликвидность 72ч (PM). Cold-start: минимальный NEW-анлок = NIGHTWEAR 3×1.6=5 ≤ 9 бонус (D-01) → новичок всегда может что-то забрать.
**FORMAL_ACCESSORIES = 6, не 5:** PM предлагал 5 ради cold-start, но 5 вне ×3-сетки (BA-флаг). 6 — на сетке, выше повседневных ACCESSORIES (3), та же cold-start-постура, что у SPORTSWEAR/SWIMWEAR (6). ×3-грид сохранён.
**Механизм (BA):** НЕ Alembic data-migration — сид через `CATEGORY_SEED` в `category_service.py` + idempotent `seed_categories()` (on_conflict по уникальному `key`), деплой = `python -m app.seed`. Мобила не меняется (тянет `GET /categories`). Existing items не трогаются (только INSERT). Soft-гард `base_price_points % 3 == 0` (raise). **`_TAXONOMY` в moderation.py синхронизирован** — иначе wardrobe-gate отсеет новые типы как «не одежда».
**«Быт» (household) — НЕ добавлено, отложено:** позиционирование включает «гардероб и быт», но household ломает главную метрику (ликвидность 72ч), взрывает модерацию и unit-экономику (PM); в коде D-02/WRONG_CATEGORY/Gemini-промпт hard-locked на wardrobe-only. Household = отдельный **амендмент D-02** (product-manager gate + переписать rejection-копию + Gemini-промпт + community-rules). Ждёт явного решения владельца.
**Gate:** `product-manager` (wardrobe-only +4, быт-defer) + `business-analyst` (FR, механизм, ×3-гард, taxonomy-синк) — оба APPROVE. `impeccable` — не требуется (мобила без изменений, чипы рендерятся из API).

### D-42 · Фильтры ленты по типу вещи и состоянию — `decided` (PM+BA+ux, B-24, 2026-06-29)
**Решение:** в свайп-ленте «Рядом» — фильтры по **типу вещи** (category) и **состоянию/новизне** (ItemCondition). Триггер-иконка в строке заголовка (справа, бейдж при активном фильтре) → bottom-sheet с чипами (single-select) → лента перезапрашивается. Активный фильтр — плашка «Платья · Новое ✕» под шапкой + сброс.
**Контракт (BA):** `GET /items/feed` += опц. `category_ids: list[int]` + `conditions: list[ItemCondition]` (repeated query-params, `?category_ids=3&conditions=NEW`). **Multi-select в контракте, single-select в UI** (UI шлёт список из 1 значения — будущий multi без смены контракта). Фильтры — **additive AND** к гео/статус/owner/skip-скоупу, НИКОГДА не замена (фильтр не может достать вещь из чужого района). Невалидный enum → 422 (Pydantic), валидный-но-несуществующий category_id → пустой результат (без existence-check на hot-path). Клиент ОБЯЗАН сбрасывать cursor при смене фильтра (иначе `id < staleCursor` теряет верх нового набора) — реюз существующего `load()`-reset.
**Индекс — отложен:** текущий partial `ix_items_feed_active (district, id DESC) WHERE status=ACTIVE` покрывает hot-path; category/condition фильтруются в памяти на малом наборе. Составной индекс — премавзероптимизация, ревизия по p95 после запуска (BA FR-5).
**UX (ux-researcher):** триггер+шторка (НЕ инлайн-пилюли/персистентная лента чипов — свайп-лента = serendipity, не каталог); single-select (declutter-аудитория, меньше усталости выбора); empty-state «Пока пусто с такими фильтрами» + «Сбросить» (не пугать, не автосбрасывать). Живой счётчик «N вещей» — отброшен (нужен доп. count-запрос, scope).
**⚠️ Timing-caveat (PM):** на альфе (малый пул ~100 вещей) фильтр сузит выдачу → чаще пусто; PM советовал отложить до беты / feature-flag. Владелец запросил сейчас → строим сейчас + дружелюбный empty-state как страховка. Метрика для наблюдения: % юзеров с фильтром + не проседает ли ликвидность 72ч на отфильтрованных сессиях.
**Gate:** `product-manager` (product-fit + timing-caveat) + `business-analyst` (контракт/FR) + `ux-researcher` (паттерн/копия) — все APPROVE. `impeccable`/`mobile-design` — инлайн (шторка по паттерну PartnerSheet, императивный present B-18).

---

### D-43 · Точка передачи на карте + Airbnb-обфускация; карты = **Яндекс MapKit** (`react-native-yamap-plus`) — `decided` (owner-directed reversal, PM+BA+legal+license+ux+security, B-55, 2026-07-05)
**Решение:** при публикации вещи пользователь **по желанию** отмечает на карте место передачи. Точные координаты — приватны (только на сервере, РФ), другим показывается **приблизительная зона** («примерно здесь») — окружность радиусом 400 м, центр которой стабильно смещён от истины на 140–260 м (истина всегда внутри, но не в центре). Без точки вещь публикуется с привязкой к городу (B-46).
**Провайдер карт — РАЗВОРОТ на Яндекс (owner-directed, 2026-07-05):** первоначально (той же датой) был выбран MapLibre GL + self-hosted OSM (PMTiles) ради отсутствия внешнего SaaS/trans-border. Владелец переопределил: Яндекс.Карты привычнее аудитории РФ, а self-hosting тайлов — лишний ops-геморрой. Итог: **Яндекс MapKit через `react-native-yamap-plus` v6** (форк живого `react-native-yamap`; v6 = New Architecture, есть Expo config-plugin + `expo prebuild`, нативные компоненты `Circle`/`Marker`). Пересмотр прежних блокеров: (1) **геокодер** Яндекса НЕ используется (свой `resolve_city` по таблице центров, B-46) → ToS-ограничение на хранение результатов неприменимо; (2) **DAU-лимит** free-tier (~1000/день) — будущий счёт за рост, НЕ блокер альфы; (3) **New-Arch-обёртка** больше не мёртвая (`react-native-yamap-plus` 6.9.1, обновл. 2026-05). **Цена интеграции:** API-ключ MapKit (env `EXPO_PUBLIC_YANDEX_MAPKIT_KEY`, не в git), уход с Expo Go на кастомный dev-client (prebuild + EAS), config-plugin. **152-ФЗ:** Яндекс — РФ-резидент → трансграничной передачи НЕТ (проще, чем уже используемый Gemini/США, D-29). Яндекс добавлен процессором в pd-consent.md/privacy.md.
**Обфускация (security + legal):** смещение — **HMAC-SHA256(secret, item_id)**, ключ **per-item, НЕ per-user** (иначе несколько вещей одного владельца усредняются к его домашнему адресу — триангуляция, флаг legal-гейта; и раскрытие одной вещи не раскрывает остальные). Считается **на лету**, ничего не хранится. `ITEM_GEO_SECRET` — env-only, prod-guard (≥32 симв., не dev-дефолт). Истинные lat/lon **НИКОГДА** не сериализуются в API (нет полей в `ItemRead`; единственный выход — обфусцированный кружок). Кружок — **только в детали избранного/своей вещи, НЕ на свайп-карточке** (ux).
**Retention (legal, ст.21 152-ФЗ):** `geo_pinned` истинная точка **удаляется** воркером через N дней после терминального статуса вещи (тот же clock, что и фото-purge D-32) + при отзыве геосогласия. Цель 2б в privacy.md/pd-consent.md.
**Валидация (security):** точка принимается только при `geo_consent`; both-or-neither координаты; точка обязана резолвиться (B-46 `resolve_city`) в **свой город пользователя** (нельзя засеять чужую ленту — переоткрытие Sprint-2 geo-tamper находки узкой валидированной щелью). Квота загрузок (B-53 `items_max_uploads_per_day`) косвенно ограничивает и объём geo-сабмитов.
**Gate:** `product-manager` + `business-analyst` (fit/FR) + `legal-advisor` (152-ФЗ Цель 2б, триангуляция, retention) + `license-engineer` (MapLibre/OSM vs Яндекс) + `ux-researcher` (R-1..R-9: «Место передачи» не «адрес», кружок не на карточке, reassurance-копия) + `security-reviewer` (обфускация per-item, no-leak, prod-secret) — все APPROVE после ревизии Яндекс→MapLibre.

### D-44 · Атомарные категории (2-уровневая таксономия) + рекавери при несовпадении категории — `decided` (owner-directed, PM+BA+ux, 2026-07-06)
**Решение:** старая «каша» из 11 широких смешанно-осевых категорий (TOPS_BOTTOMS слепляла верх+низ; KIDSWEAR/SPORTSWEAR/NIGHTWEAR/FORMAL_ACCESSORIES кросс-резали тип возрастом/юзкейсом → структурные «несовпадения») заменена на **type-first таксономию**: **41 АТОМАРНАЯ категория** (Джинсы, Юбки, Куртки…) в **10 type-ГРУППАХ** (Верх, Низ, Платья, Верхняя одежда, Обувь, Сумки, Аксессуары, Бельё и домашнее, Пляжное, Детское). Пользователь выбирает атомарную (она задаёт цену), группа — навигация в пикере + granularity модерации.
**Разворот от гейта (owner-directed):** PM/BA/ux сначала свели к ~10 широким; владелец переопределил на **дробление** (атомарность чётче и для юзера, и для нейромодели). Атомарность растворяет SPORTSWEAR (кроссовки/легинсы/худи — просто типы) и FORMAL_ACCESSORIES (атрибут, не категория); «Детское» оставлено намеренным бакетом (мамы расхламляют пачкой — единогласно у гейтов).
**Ключевая развязка (CV):** нейромодель классифицирует **ГРУППУ** (10), НЕ 41 атом → её задача не усложняется; `category_consistent` сверяется на уровне группы (declared «Брюки» vs detected «Низ» → та же группа → НЕ mismatch). Снимает опасение гейтов «много категорий = хуже модель».
**Цены (D-02 ×3-грид держится):** каждая атомарная в тире {3,6,9,12}; внутри группы можно точечно отклонить (домашняя обувь 3 < кроссовки 9). Итоговые цены целые/положительные при всех состояниях (проверено).
**Рекавери при несовпадении (чинит дыру BA):** раньше `category_consistent` был мёртвым полем — вещь молча цеплялась под НЕВЕРНОЙ категорией юзера и так ценилась (открытая дыра ценообразования). Теперь: уверенное несовпадение группы → **`CATEGORY_MISMATCH`** рекаверабл-реджект («похоже, это X — смени категорию», one-tap через пикер, `resubmit(category_id)`), НЕ человек; неуверенное → человек (NEEDS_REVIEW); запрещёнка → REJECTED. Анти-фарм структурно закрыт (цена только после approve; фото-заземлённая проверка не даст перелейбить в дорогой тир). Промпт-инжиниринг через `senior-prompt-engineer` (HARD RULE #2).
**Мобилка (impeccable + mobile-design, HARD RULE #3):** чипы → **полноэкранный пикер с поиском + секциями** (`CategoryPicker`: SectionList, секция «Часто отдают» из 6 ходовых, pre-scroll к `suggested_group` при рекавери). Фильтр ленты (D-42) переведён с 41-атома на **10 групп** (эндпоинт += `groups`).
**Миграция:** `Category` += `group_key`/`sort_order`; 41 атом засеян; все старые вещи переехали best-effort (TOPS_BOTTOMS/SPORTSWEAR — сплит по ключевым словам title), старые 11 ключей удалены (FK RESTRICT → громкий фейл вместо сирот). `price_points` опубликованных НЕ пересчитывается (снимок, D-02/D-07).
**Gate:** `product-manager` + `business-analyst` (экономика/FR/миграция) + `ux-researcher` (ментальная модель, нейминг конкретными вещами, рекавери-копия) — APPROVE (+ owner-разворот на атомарность); `senior-prompt-engineer` (HARD RULE #2) + `impeccable`/`mobile-design` (HARD RULE #3). Бэк 272 теста + ruff + mypy зелёные; мобилка tsc + eslint зелёные.

---

### D-45 · Публичный профиль участника (#41) + opt-out — `decided` (PM+BA+ux+legal-lite, 2026-07-07)
**Решение:** любой авторизованный юзер может открыть публичный профиль другого участника (из карточки заявителя «Хотят забрать» / шапки чата сделки) и увидеть его **ACTIVE-вещи**. Гипотеза ценности: «одна встреча — две передачи» + браузинг отдающего → +ликвидность (PM оценил +15-20% на 72ч-метрику).
**Приватность (шире D-40):** видимость шире, чем `CounterpartyProfile` (D-40 = только текущий партнёр по сделке; #41 = любой по id). Поэтому строгий whitelist `PublicProfileRead` { id, name, avatar, rating, deal_count, is_deleted, items_count } — **НЕ** phone/bio/city/гео/consent/бан. **Anti-enum:** скрытый и несуществующий id дают одинаковый 404. **Opt-out** `users.public_hidden` (тумблер «Показывать мой профиль» в Профиле) — сейфгард минимизации (ст.5 ч.5) за более широкую видимость. `bio` НЕ включён (тот же вопрос, что #40 — выкинут).
**Эндпоинты:** `GET /users/{id}/public` + `GET /users/{id}/items` (только ACTIVE, offset-пагинация, форма `FeedItemRead`, без гео-фильтра — юзер осознанно открыл человека). Миграция `c1d2e3f4a5b6` (`users.public_hidden`, default visible).
**Найдено гейтом (BA):** preexisting-дыра — `delete_account` не закрывает ACTIVE-вещи удалённого юзера → висят в фиде/списке. Отдельный тикет (не чинить молча в #41).
**Gate:** PM approve + BA FR + legal-lite (owner risk-posture: сейфгарды + proceed, не хард-блок). Бэк 285 тестов (+6 новых) ruff/mypy зелёные; мобилка tsc/eslint зелёные. Вход «владелец на свайп-карточке» — отложен (нужен `FeedItemRead`+owner-контракт + impeccable).

### D-46 · Try-on consent — под входным трансгранич-согласием, БЕЗ отдельного point-of-use (owner override D-37) — `decided` (owner-directed, 2026-07-07)
**Решение владельца:** при выносе виртуальной примерки на свайп-карточку **НЕ плодить запросы consent** («не надо плодить запросы consent») — примерка идёт под тем же трансгранич/нейромодерация-согласием, что даётся на входе (флаг `trans_border` в ConsentGate), и только под ним.
**Переопределяет:** point-of-use `tryon_consent` (D-37) и рекомендацию `legal-advisor` «сохранить two-tap point-of-use gate». Записано как **owner risk-acceptance** (снижение UX-трения > per-purpose гранулярность; см. memory `owner-legal-risk-posture`).
**Обязательные тех-сейфгарды держатся:** EXIF/GPS-strip, RF-first запись (ст.18 ч.5), delete-after-fetch фото тела, backend-403 без согласия (единственный источник правды), **фото тела НЕ кэшируется** между карточками.
**Форма (гейт PM+ux+legal):** НЕ инлайн-примерка — иконка на **fit-категориях** (Верх/Низ/Платья/Верхняя/Пляжное) в углу карточки → примерочная **шторка поверх деки** (квота 5/день + fashn ~секунды физически несовместимы с ритмом ленты <500мс). **Статус: план готов, сборка отдельным сфокусированным заходом.**

### D-47 · Сигнатурные моменты #37 «Тебя выбрали» / #13 «Вещь дома +N» + обогащение `deal:completed` (role+credit) — `decided` (greenlit брейншторм B-57 + owner-assets + ux-gate + adversarial-review, 2026-07-08)
**Решение:** два полноэкранных ceremony-оверлея на дофаминовых пиках воронки — **#37** (получатель, роза `primaryDeep`, WS `deal:accepted`, Lottie «прыгающие», CTA «Написать {имя}» → чат сделки) и **#13** (отдающий, зелень `giveDeep`, WS `deal:completed`, Lottie «девочки с цветком», одометр «+N» #15, CTA «Отдать ещё» → таб Give). Единственные 2 места, где звучит `haptics.moment()` (`lib/haptics.ts`). Анимации — **owner-supplied Lottie** (`mobile/src/assets/lottie/chosen.json` + `item-home.json`).
**Архитектура:** глобальный `<SignatureMomentHost>` монтируется соседом `RootNavigator` → нативный `<Modal>` рендерится ПОВЕРХ табов И bottom-sheet'ов (обходит B-13/B-55 gesture-bug-класс — не шторка); навигация через `navigationRef` (host вне навигатора). Store `signatureMoment` — FIFO-очередь + session-dedupe (`kind:dealId`, гасит дубль-фрейм на reconnect) + частотный кап #13 (повтор в 3-мин окне → лёгкий тост, не takeover: persona bulk-declutter'ит несколько сделок за минуты). Presentation gated на `AppState==='active'`; reduced-motion (статичный кадр + snap одометра); tap-anywhere + видимый close; **в копии только имя** (без phone/гео — источник `GET /deals/{id}/partner`, whitelist D-40).
**КЛЮЧЕВОЙ разворот (adversarial-review поймал):** первая версия выводила роль+сумму #13 из **дельты баланса** `available` вокруг `refreshPoints()` (т.к. `deal:completed` шёл обоим без роли). Ревью **доказало реальную** (не теоретическую) поломку под конкурентными сеттлментами: (a) роль-мисатрибуция — получатель сделки A + отдающий сделки B в одном burst → чужая церемония на чужую сделку с чужим +N; (b) двойной счёт +N; (c) молчаливая потеря пика при HOLD-гонке / ошибке `GET /balance` / незагруженном балансе. → **`deal:completed` сделан self-describing per-recipient:** отдающему `{…, role:"giver", credit:price_points}`, получателю `{…, role:"receiver"}` (3 emit-сайта: `deals._broadcast`, T6-воркер `deal_timeout`, T8-admin resolve). Клиент читает `role`+`credit` из фрейма, дельта удалена. **Это обогащение уведомления, НЕ изменение экономики** — сеттлмент/суммы/леджер не тронуты; прецедент — `deal:requested` уже несёт title+профиль. `DealActionView.credit` (default 0) пробрасывается только на 3 settle-путях.
**Gate:** greenlit-брейншторм (B-57) + `ux-researcher` APPROVE с guardrails (ключевые внедрены; **follow-up:** gesture-responder-aware defer, durable AsyncStorage-dedup, offline-reconcile пропущенного пика на refresh списка) + adversarial-review (3 линзы → verify каждой; 4 confirmed → все пофикшены, +2 бэк-теста на payload). Бэк 288 тестов ruff/mypy зелёные; мобилка tsc/eslint зелёные. **lottie-react-native — нативный модуль → обязателен ребилд dev-client (`expo run:android`/EAS), Metro-релоад не подхватит.**

### D-48 · Склонение имён в моментах/сделках (падежи) через `pytrovich`, на бэке при сохранении — `decided` (owner-directed, license-gate, 2026-07-08)
**Решение владельца:** тёплые формулировки в сигнатурных моментах и на сделке склоняют имя партнёра по падежам («Написать **Ане**», «Договоритесь с **Аней**», «теперь у **Лены**») — без именительного «Написать Аня». Библиотека — **`pytrovich`** (официальный petrovich-порт), **на Python-бэке**, склонения считаются **при сохранении имени** (`update_me`) и хранятся.
**Важно (не petrovich-js):** владелец прислал `petrovich-js` (JS) — в Python-бэк не встаёт. Взят официальный Python-порт `pytrovich`. ⚠️ `pip install petrovich` резолвится в ДРУГОЙ, устаревший пакет — только `pytrovich` (MIT, актив. до июн-2026, есть `PetrovichGenderDetector`).
**Пол — автоопределение по имени** (`PetrovichGenderDetector`); **неоднозначные (ANDROGYNOUS: «Саша»/«Женя»), иностранные, ники → именительный падеж** (безопасный degrade, никогда не выдаём неверный падеж). Пол в профиле НЕ храним (без нового ПД/трения). — owner decision.
**Данные/152-ФЗ (license-gate APPROVE):** `pytrovich` — MIT, чистый локальный ruleset, **нет egress → trans-border N/A**, license/PD-блокеров нет. Склонения — **производные ПД** (из имени) → хранятся `users.name_cases` (JSONB, {dative,genitive,instrumental}); **обнуляются при удалении аккаунта вместе с именем** (`account_service.delete_account`). Backfill существующих имён — в миграции `f7eb991d27cd`.
**Контракт:** `CounterpartyProfile` (`GET /deals/{id}/partner`) += `name_dative/name_genitive/name_instrumental` (nullable; null → клиент берёт именительное `name`). `SignatureMomentHost` рендерит падеж с фолбэком на именительное первое имя. **Gate:** `license-engineer` (petrovich MIT/PD) + owner-решения (место=бэк, пол=автоопределение). Бэк 295 тестов (+7: unit склонения + partner-падежи) ruff/mypy зелёные; мобилка tsc/eslint зелёные; подтверждено вживую на iOS-симе.

### D-49 · Анонсы офлайн-свопов (admin-only broadcast) — `decided` (owner-pivot + PM+BA+ux gate, 2026-07-08)
**Разворот владельца:** от user-generated эвентов (прошлый разбор → BUILD-SLICE) к **только-админским анонсам**. Юзер эвенты НЕ создаёт — видит их как анонс. Это схлопывает почти весь риск-профиль UGC-версии: **нет ОРИ / ст.10.1 149-ФЗ** (нет обмена сообщениями между юзерами), **нет UGC-модерации** (контент только от админа), **нет риска женской безопасности-разведки** (админ курирует ПУБЛИЧНУЮ площадку, это официальный анонс, не квартира незнакомца). Убрано: user-CRUD, групп-чат/треды/фото, RSVP, приватные ссылки/QR, whitelist участников.
**Scope (owner через AskUserQuestion):** чистый анонс **без RSVP**; таргет **по городу** юзера; пересмотр деталей — **только оверлей + плашка → экран деталей** (без отдельного экрана-списка).
**Модель:** `Event` (admin-created: title, description?, city, address + lat/lon **точные — публичная площадка, БЕЗ D-43-обфускации**, starts_at, ends_at, cover_image?, status, created_by) + `EventSeen` (`(user_id, event_id)` PK, seen_at — **server-side per-user**, источник правды overlay-vs-плашка, переживает переустановку/смену устройства). Lifecycle `DRAFT → PUBLISHED → ENDED (воркер по ends_at) / CANCELLED (админ)`, terminal без обратных переходов. `GET /events/active` двойной фильтр (`status=PUBLISHED AND ends_at>now`) не зависит от лага воркера.
**Подача (ux APPROVE-WITH-CHANGES — критично):** первый показ — **ОТДЕЛЬНЫЙ** компонент `EventAnnouncementHost`, **НЕ** реюз механики signature-moment (стор/`MomentKind`/Lottie/`haptics.moment()`) — иначе обесценятся два реальных пика воронки (D-47, #30-регрессия «не размазывать `moment`»). Из общего — только тех-каркас (`Modal`, safe-area, reduce-motion, foreground-gate). **`haptics.arrive()`** (не `moment()`), **фото-first нейтральная подача**, тон-**приглашение** (без «Ура!/Поздравляем»). Full-screen — **ровно один раз на эвент** (persisted seen), любой дизмисс → дальше только **плашка** (на ленте, свой слот, не пересекается с `AppToast`). Экран деталей снимает тревожность female-персоны: маршрут-диплинк в Яндекс.Карты, **начало И конец**, «как найти вход», строка доверия («модерируется командой SWAP»), **«в календарь»** (единственный reminder без RSVP).
**Метрика (PM BUILD-NOW):** `liquidity_72h` в когорте `event_seen=true` vs контроль (target ≥ контроль, без деградации); строгое авто-скрытие мёртвых анонсов (city-таргет + `ends_at`-фильтр — топ-риск PM «мёртвая плашка»).
**Backend-контракт для CRM:** admin publish/CRUD (`/admin/events*`, `ModeratorUser`-гейт) закладываются **в этой таске** — их дёргает **следующая таска: Vue-CRM** (модерация вещей + сделок + публикация эвентов).
**Deps:** «в календарь» — оценить `expo-calendar` (MIT) на билде (license-gate как уведомление); маршрут — deep-link `yandexmaps://` через `Linking` (без новой зависимости). QR / realtime-SaaS — не вводим.
**Gate:** `product-manager` BUILD-NOW + `ux-researcher` APPROVE-WITH-CHANGES + `business-analyst` FR-пакет (12 тестов). Противоречие BA↔ux (BA предлагал реюз moment-стора) решено в пользу ux — отдельный компонент. `impeccable` (HARD RULE #3) — на визуал оверлея/плашки/деталей. Backend-тесты + ruff + mypy — зелёные (см. статус в SPRINTS).

### D-50 · Admin CRM (`frontend-admin`) + shared-password вход — `decided` (owner-directed, 2026-07-08)
**Контекст:** «следующая таска» из D-49 — внутренняя CRM для модерации вещей + сделок + **публикации офлайн-эвентов**. Отдельный Vue-3 проект `frontend-admin/` рядом с `backend`/`mobile`/`frontend-landing` (no shared package).
**Авторизация (owner-choice через AskUserQuestion):** **shared password**, НЕ телефон+SMS. `POST /admin/login {password}` сверяет с `ADMIN_PASSWORD` (env, constant-time `hmac.compare_digest`, per-IP rate-limit) → минтит **access-JWT для `ADMIN_USER_ID`** (засеянный `is_moderator`-юзер, 12h TTL `admin_session_ttl_min`). Все `/admin/*` остаются за `ModeratorUser` (сервер авторитетен; CRM-токен — удобство, не полномочие). Пустой `ADMIN_PASSWORD` → login отключён (403).
**Трейд-офф (осознанный, owner выбрал этот путь):** один общий пароль = **нет пер-модераторного аудита** (`created_by` эвентов / кто заапрувил вещь = один `ADMIN_USER_ID`). Для альфы с крошечной командой ок; апгрейд на phone+SMS (эндпоинты `/auth/*` готовы) — когда нужен «кто что сделал». Prod-guard: `ADMIN_PASSWORD` ≥16 символов если задан.
**Новые бэк-эндпоинты (единственный gap — остальное реюз):** `POST /admin/login`; `GET /admin/deals?status=DISPUTED` (список споров) + `GET /admin/deals/{id}` (детали + чат — модератор решает на evidence перед `/resolve`). Реюз: `/admin/events*` (D-49), `/admin/moderation/*` (D-27), `/geo/cities`.
**Форма эвента (owner-choice):** место — **ручной ввод lat/lon** (+ хинт «скопируй из Яндекс.Карт»), город из `GET /geo/cities`, обложка через multipart `POST /admin/events`.
**Статус:** бэк готов + **8 тестов** (319 всего, ruff/mypy зелёные). `frontend-admin` — каркас + data-слой (Vite/TS/tokens, api-client с bearer, auth/toast-стор, типы, events+moderation api) готовы; **страницы (Login/Events+Form/Moderation/Deals+Detail) + router/App.vue — остаются доделать** (продолжение).
**Gate:** owner («приступай без вопросов — данные есть») + self-applied `senior-security` на `/admin/login` (secret env-only, constant-time, rate-limit, prod-guard length). Отдельный BA/security-мультиагент-гейт по shared-password не прогонялся (owner-directed momentum); сейфгарды заложены в код.

---

### D-51 · Off-ramp благотворительности (минимум «в ленте») — `decided` (business-analyst + legal-advisor gate, 2026-07-13)
**Контекст:** `docs/architecture/feed-algorithm.md` §6 Слой 3. Вещь `ACTIVE` ≥7 дней **без единого отклика** (favorite_count=0 ∧ request_count=0) → воркер флажит `needs_handoff` + пуш владельцу с **3 равнозначными опциями**: «Передать в благотворительность» / «Оставить ещё» / «Убрать». Только явный тап; **воркер никогда сам не снимает** вещь.
**Границы (осознанно):** реальная передача (партнёр, логистика, физический трансфер третьему лицу) — **отдельный эпик со своим legal-гейтом**. Сейчас «благотворительность» = ТОЛЬКО запись намерения (`charity_intent_at`), без трансфера.
**BA-вердикт (APPROVE + связывающие FR):** N=7 дней = `feed_stale_full_h/24` (не раньше, чем застой-штраф §3 доиграл) — `Settings.handoff_offer_days`; частотный кап 2 (`handoff_offer_max_count`) — вечные ре-офферы = приговор измором; кулдаун ре-оффера от `handoff_offered_at`; **durable-идемпотентность в Postgres, НЕ Valkey** (решение на дни, переживает рестарт); race-guard на тапе (favorite/request пришёл после оффера → 409 «кто-то откликнулся», флаг гасим, выбор НЕ применяем). «Убрать» = реюз `cascade_delete_item` (D-23, без нового статуса). «Благотворительность» = **новый `ItemStatus.CHARITY_PENDING`**, СТРУКТУРНО изолирован от `HANDED_OVER` (иначе фейково раздул бы 72ч-ликвидность — метрика №1) и `REJECTED` (путь resubmit); **НЕ** в `retention._ITEM_TERMINAL` (фото/гео нужны будущему эпику).
**Legal-вердикт (PROCEED-WITH-SAFEGUARDS, alpha risk-acceptance):** запись голого intent-флага юридически безопасна (акта дарения нет — нет контрагента/трансфера); отдельного согласия на тап не требуется. Копи — только offer/preference-фрейминг, **никогда «передано»**, **не называть конкретную НКО** (нет партнёра), обратимо. **Записать сейчас (для защитимости будущего эпика):** (1) timestamp явного тапа, (2) версия показанной копии (`handoff_offer_version="v1"`, не булев). Будущий реальный трансфер — вероятно **ст.582 ГК пожертвование** (не 572), нужен named recipient + specific consent + custody-record — за отдельным эпиком. 152-ФЗ: нового процессинга нет.
**Данные (миграция `e2c7b419a6f3`):** `Item.needs_handoff` (bool), `handoff_offered_at`, `handoff_offer_count`, `handoff_offer_version`, `charity_intent_at` + enum `CHARITY_PENDING`. **Реализация:** воркер `offer_handoff` (cron 03:30) + `POST /items/{id}/handoff {choice}` + `item:handoff_offer` WS. **Мобилка:** промпт с 3 опциями в `MyItemCard` (equal-weight) + toast «Записали. Свяжемся, когда заработает передача.» / «кто-то откликнулся». **8 тестов** (worker eligibility/idempotency + endpoint keep/charity/remove/race/replay/owner). ruff/mypy/tsc зелёные.

---

### D-52 · Размер вещи (declared + фильтр) — `decided` (product-manager + business-analyst + ux-researcher gate, 2026-07-13)
**Контекст:** owner-запрос «добавить параметр размера при загрузке + в фильтрах, чипами типа 42/L». Размер зависит от категории → нельзя одной шкалой.
**PM (BUILD-SLICE):** размер двигает 72ч-ликвидность для женского гардероба (нужен свой размер), НО **опционален и category-conditional** — форсить = убить upload-конверсию (supply = метрика альфы). **ux (APPROVE-WITH-CHANGES):** размер после категории, conditional-render (one-size группы → ничего); **фильтр multi-select** (женщины носят 2 соседних размера); RU-first «44 / S» (не «L/44»); копи item-centric «размер вещи», никогда «твой»; **никогда CV-инференс**. **BA (APPROVE):** таксономия **per-atomic** (KIDS-одежда→рост, KIDS-обувь→shoe — одна группа, разные шкалы).
**Модель:** `SizeScale` {APPAREL, SHOE, KIDS_HEIGHT, KIDS_SHOE} на `Category.size_scale` (NULL = one-size); `ItemSize` — scale-namespaced коды (`APPAREL_44`, `SHOE_40`, `KIDS_H_92`, `KIDS_S_22`) → «42» никогда не двусмысленно, фильтр однозначен без выбора группы. Обе колонки nullable. Наборы: APPAREL 40–56 (+буква), SHOE 36–46, KIDS_HEIGHT 56–158 см, KIDS_SHOE 16–35. **None-scope** (BA-калл): домашняя обувь, носки, сумки, аксессуары, детские аксессуары.
**Валидация (server-authoritative, item_service.validate_size):** размер **опционален всегда** (PM/ux override BA's «required-if-scale» — «Не важно» = валидный конец); размер на scale-less категории → 422 `size_not_applicable`; размер не из шкалы категории → 422 `size_invalid_for_category`. Resubmit ре-валидирует против (возможно сменённой) категории. **Не трогает цену** (D-02): чисто descriptive/filterable.
**Контракт:** `GET /categories` += `size_scales` (scale→чипы) + `CategoryRead.size_scale` (мобилка не хардкодит); `POST /items` + resubmit += Form `size`; `GET /items/feed` += `sizes[]` (multi-select OR, additive AND); `ItemRead.size` + `FeedItemRead.size` (бейдж на карточке, безопасно — не ПД). **Мобилка:** upload size-пикер (conditional, «Не важно» ведущим), FeedFilterSheet «Мой размер» (multi-select, раскрывается после выбора группы, чипы под шкалу группы), бейдж «р. 44» на SwipeCard/FeedCard. Миграция `f3b8d2c091a4` (2 enum-типа + 2 nullable-колонки, additive). **12 тестов (374 total).** ruff/mypy/tsc зелёные. legal — не требуется (размер не новая ПД-категория).

### D-53 · Нейромодерация «сопоставлять, а не угадывать» — Фаза 1 (мультиагентная проработка + PM/license gates, 2026-07-14)
**Контекст (2 реальных прод-кейса):** А — зеркальное селфи (футболка+шорты) под «Юбки» → ACTIVE как юбка (Юбки↔Шорты в одной группе BOTTOMS, D-44 group-granularity не ловит); Б — то же фото под «Сумки» → человек (модель ВСЁ увидела верно, но захеджировалась: одна `category_confidence` не могла выразить «не уверен в главной группе, но уверен, что сумки нет» → needs_review). Мета-цель владельца: **человека звать реже, модель — не галлюцинирует**. Полный спек: [architecture/moderation-rework-spec.md](architecture/moderation-rework-spec.md) (14 агентов: разведка → гейты → 3 дизайна → синтез → 4 red-team → финал).
**Решение (Фаза 1, sonnet-5 остаётся):** (1) **направленный вердикт** в промпте: `declared_group_match` ∈ {main_match, other_match, no_match, unclear} со СВОЕЙ `declared_match_confidence` + анти-hedging калибровка с worked-example и **carve-out для condition_confidence** (консервативный прайсинг непромптуем); (2) **ось M0**: m==0 И no_match@≥0.70 → recoverable CATEGORY_MISMATCH за 1 vision-вызов, с анти-петлёй (`zero_match_repeat` → человек), KIDS-гардом (KIDS↔взрослая никогда не подсказывается), Haiku-корроборацией текстом (`detect_group_in_text`, nonce-fenced) и двойной подсказкой (группа + атомик); (3) **амендмент D-44**: атомарный пост-чек — ЦЕЛИКОМ КОДОВЫЙ (модель по-прежнему судит только 10 групп): токен-лексикон model-emitted лейблов + 12 курируемых пар из фактического прайса (`category_service.ATOMIC_LABEL_LEXICON`/`DISTINCT_ATOMIC_PAIRS`), 3 предохранителя red-team (первый лейбл; no-op при лейбле=заявленный; skip на clarify-пассе); честно НЕ покрыто: KIDS_ACCESSORIES↔KIDS_* (телеметрия downstream); (4) **PHOTO_UNCLEAR оживлён** с гейтом серьёзности (item_not_visible ЛИБО ≥2 issues + pq≤0.3; показ 1 раз за жизнь item'а по attempts-истории) + `photo_issues[]` enum в схеме + пер-тегный copy-map на карточке — «зеркальные селфи не реджектятся сами по себе» держится по построению; (5) **пер-осевые пороги**: счёт 0.70, M0 0.70, показ подсказки 0.75; **реджект-порог group-мисматча 0.80 НЕ снижен** (снижение — отдельный гейт PM+BA по телеметрии acceptance); (6) `needs_review` сужен промптом СТРОГО до пограничной запрещёнки; все пути к человеку тегированы (`fallback`: model_flagged/unpriceable/zero_match_repeat/count_uncertain/…); остаток count_uncertain → чипы/named-re-assess вместо человека (fail-to-human только при пустых лейблах), named-пасс проходит анти-inflation оси перед аппрувом.
**Амендмент D-05 (trans-border НЕ расширяется, license-gate):** title+description уже уходили в Anthropic (B-40/B-53 fenced-Haiku); новый `detect_group_in_text` = та же категория данных, тот же адресат, тот же nonce-fence → нового consent-scope нет, но использование текста «и для проверки соответствия категории» отражается здесь и в privacy-notice (**owner-action**). Текст юзера в vision-вызов НЕ попадает никогда (B-53 CRITICAL держится, подтверждено data-min тестами).
**Экономика:** `item_max_resubmits` 2→3 (recoverable-реджектов больше; счётчик остаётся анти-инъекционным лимитом B-53); cost-guard пере-выведен честно: 4 пасса × ≤6 vision, worst-item ≈ $0.9–1.0 (sonnet standard), потолок принят до $1.1; happy-path не дорожает (~$0.04). **Opus 4.8 — только Фаза 2** (env-ручка `neuro_escalation_model_id`, после недели метрик + shadow-eval; «не платить 3× за opus, чтобы замаскировать баг правил» — оба кейса провалились на правилах). 3 kill-switch'а: `MODERATION_ZERO_MATCH_ENABLED` / `_ATOMIC_CHECK_` / `_PHOTO_UNCLEAR_`; глобальный откат — `NEURO_PROVIDER=stub`.
**Gate:** `product-manager` APPROVE + `license-engineer` REVISE-с-условиями (все вшиты: транс-бордер не расширять, модели только env, cost пере-вывести, shadow-eval) + 4 red-team (14 критичных замечаний → каждое закрыто/опровергнуто, спек §11). **Условие деплоя: shadow-прогон** нового промпта на реальных фото (кейсы А/Б + borderline-запрещёнка) — критерий: prohibited/needs_review не ослабли, mismatch-catch A/Б = 100%. Реализовано PR-1…PR-4 (схема/промпт → M0 → атомик+мобила → count/PHOTO_UNCLEAR): бэк 419 тестов + ruff/mypy зелёные, мобилка tsc/eslint зелёные. STOP-метрики отката: abandon zero_match >40% ИЛИ acceptance <30% за 3 дня → kill-switch.

**Амендмент `tryon_photo_ok` (PM gate APPROVE, 2026-07-15):** полю `tryon_available` (B-05, эмитилось моделью ВСЛЕПУЮ — определения в промпте не было) даны явные критерии в §6 промпта («есть хотя бы один кадр, по которому примерка сядет прилично»; on-model кадр подходит; сомневаешься → true). Поле СТРОГО дескриптивное: на статусную машину/пути к человеку не влияет, вещь не реджектит. Наружу — `tryon_photo_ok: bool|null` в FeedItemRead/FavoriteItemRead (public по дизайну — предупреждение видит примеряющий); `null` (легаси/мусор) = клиент молчит, старые вещи не стигматизируются. Мобилка: `false` → мягкий дисклеймер «Фото вещи не студийное — примерка может быть неточной» (винит фото, не владельца — условие PM); кнопка НЕ блокируется. +0 vision-вызовов.

### D-54 · Подтверждение состояния получателем при передаче — `decided` (owner-directed, 2026-07-14)
**Контекст (#7):** владелец загрузил супер-поношенную футболку с заявкой NEW — прошла модерацию; по фото износ почти не читается (углублять CV-проверку — тупик). Owner-решение: **проверять руками получателя** (идея 2) + принято, что **экономика уже самонаказывает** завышение (получатель видит фото ДО холда; завышенная цена душит ликвидность вещи) — ценовую механику не трогаем (идея 1 «NEW не даётся авансом» — НЕ принята, лежит в запасе).
**Механика:** при «Я забрала» мобилка спрашивает «Вещь как на фото?» (Alert: «Да, всё ок» / «Хуже, чем на фото» — оба подтверждают сделку). `POST /deals/{id}/receiver-confirm` += необязательное тело `{condition_ok}` (без тела = старый клиент, работает как раньше). `condition_ok=false` → `rating_service.apply_penalty(giver, condition_mismatch_penalty=0.15)` (тюнится env; между receiver-cancel 0.05 и fraud 1.0) + телеметрия `deal_condition_mismatch`; `true` → `deal_condition_ok` (доля мисматчей = метрика для будущего тюнинга модерации состояния). **Сеттлмент НЕ меняется** в обоих случаях — получателю нельзя давать денежный рычаг (иначе враньё ради возврата); учитывается только на сеттлящем вызове (replay не переигрывает штраф). 3 теста (432 total).

### D-56 · Нижнее бельё запрещено к передаче — `decided` (owner-directed, 2026-07-15)
**Контекст:** owner: «нижнее бельё нельзя отдавать (плавательное не в счёт)» — гигиена + юр-гигиена. До этого правила сообщества ДОПУСКАЛИ бельё «в новом/санитарном состоянии» — противоречие устранено.
**Решение:** (1) категория `UNDER_UNDERWEAR` («Бельё») удалена из каталога — миграция `a1c9e7f2b8d4`: живые вещи → REJECTED с причиной (RESERVED не трогаем — сделка довершится), история → перемап на `UNDER_SLEEPWEAR`, ключ удалён; группа `UNDERWEAR_HOME` переименована «Бельё и домашнее» → «Домашнее» (ключ НЕ меняется — fashn-маппинг/промпт/mobile-гейты завязаны); пижамы/халаты и носки/колготки остаются; (2) промпт модерации §5: нижнее бельё (трусы/бюстгальтеры/комплекты/корректирующее) → `prohibited=true` **даже новое с бирками**; явные НЕ-бельё: купальники/пляжное, пижамы, халаты, носки, колготки, майки-как-верх; (3) правила сообщества §Одежда переписаны под запрет. **Owner-ответы (2026-07-15):** носки — ТОЖЕ запрещены (даже новые), колготки — разрешены (миграция `b7e2d4a9c1f3`: UNDER_SOCKS ретирована, вместо неё UNDER_TIGHTS «Колготки»; живые вещи → REJECTED с подсказкой «если это колготки — выложи заново»); «новое с бирками» — подтверждён полный запрет.

### D-57 · Try-on: запрет для детского + lifetime-лимит бесплатных примерок — `decided` (owner-directed, 2026-07-15)
**Решение 1 — детское не примеряется.** Свайп-карточка уже гейтила try-on fit-группами (D-46, `lib/tryon.ts FIT_GROUPS` без KIDS), но detail-шит избранного показывал примерку ЛЮБОЙ вещи (не было `group_key` в контракте), а сервер не проверял группу вовсе (прямой POST обходил UI-гейт). Закрыто с трёх сторон: `FavoriteItemRead += group_key` + гейт `canTryOnGroup` в шите; серверный гейт в `/tryon` (`TRYON_FIT_GROUPS` в services/tryon.py, зеркало мобильного списка) → 422 `tryon_not_available` для KIDS/обуви/сумок/аксессуаров/домашнего. Мотив: примерка детской вещи на взрослом фото бессмысленна и этически сомнительна.
**Решение 2 — бесплатные примерки НЕ суточные.** Owner: «нельзя скидывать счётчик на новые сутки — он всегда один для нового юзера, ставится через env». Суточный Valkey-счётчик (5/день, D-37) удалён; вместо него `users.tryon_used` (миграция `c3f8a1b6d9e2`, БД — переживает рестарты Valkey) + `TRYON_FREE_LIFETIME` (env, дефолт 10 — PM-грант альфы из D-55). Инкремент только после успешного вызова провайдера (фейл не тратит); wire-поле `remaining_today` сохранило имя для старых APK, семантика — lifetime; копия на мобиле — «Осталось бесплатных примерок: N» / «Бесплатные примерки закончились». Гонка двух параллельных примерок в худшем случае дарит одну лишнюю — примет ledger TryonCredit (D-55 PR-B1, который этот счётчик поглотит как WELCOME_GRANT).

### D-55 · Монетизация примерок: прямые пакеты через ЮKassa + Telegram-бот — `spec-approved` (PM + BA + legal + license gates, 2026-07-15)
**Контекст:** первая монетизация продукта. Try-on (D-37) стоит ~6 ₽/успешный вызов fashn.ai; бесплатный режим «5/день» не окупаем при росте. Полный спек: [architecture/payments.md](architecture/payments.md).
**Owner-инварианты:** (1) НИКАКОЙ покупной токен-валюты — продаём **пакеты примерок напрямую** (журнал `TryonCredit`, зеркало `PointsTransaction`, баланс = Σ); баллы за деньги не покупаются и не конвертируются (держит D-14 вне 161-ФЗ, антипересекающая формулировка — в оферту); (2) заработать примерки механиками НЕЛЬЗЯ — единственное исключение: разовый бонус за подключение TG-бота; (3) iOS-сборка платёжного кода не содержит (build-time исключение, Apple 3.1.1).
**Решение:** прайс 29/179/449/690 ₽ (1/10/30/50; пол маржи ~10 ₽/шт); гранты на альфе 10 welcome + 5 за бота (PM-гейт; сузить на бете — config); **фри-режим «5/день» УХОДИТ**, дневной cap остаётся анти-абьюзом 30/день. Одна интеграция — ЮKassa REST (httpx, hosted `confirmation_url`) на все 3 канала (кнопка в Android-приложении → внешний браузер; лендинг `/pay`; inline-кнопка в боте); Telegram Payments НЕ строим (Phase 2). Бот — НЕ отдельный сервис: роут `POST /tg/webhook` в том же FastAPI; линковка one-time-токеном `?start=`; 6 проактивных событий (zero-баланс → пакеты; оплата; бонус; interest:new/chosen; чат-офлайн) = alpha-замена пушей D-10; продающее сообщение только в ответ на действие юзера, промо-лексика — только после opt-in (ФЗ-38). Списание — SPEND −1 в быстром локе ДО вызова провайдера, фейл → SPEND_REVERT (HOLD/RELEASE-форма D-07); webhook верифицируется перечитыванием платежа из API ЮKassa; возвраты — пропорционально неиспользованному остатку (ЗоЗПП императивен, ст. 31/32), альфа — ручной флоу + `REFUND_CLAWBACK`.
**Trans-border (паттерн D-05):** Telegram = зарубежная инфраструктура (tg_chat_id + тексты уведомлений) → owner risk-acceptance; safeguards: ПД-минимизация в сообщениях (без ФИО/гео/телефонов/адресов), Telegram явно перечислен в Политике ПД, `tg_chat_id` обнуляется при удалении аккаунта (D-32/D-33). ЮKassa — РФ-резидент, обработчик ПД по поручению (строка в Политику), карта в наш бэк не попадает (SAQ-A).
**Пре-лонч чек-лист owner'а (54-ФЗ — штрафы не зависят от размера аудитории):** ЮKassa магазин → `SHOP_ID`/`SECRET_KEY` + продукт «Чеки» с арендой облачной кассы (признак «услуга», «без НДС»); оферта на `/oferta` (отдельный документ, НЕ в tos.md) + реквизиты ИП на `/pay`; правка tos.md §3.4 (ЗоЗПП carve-out: не применяется только к дарению между юзерами); `TG_BOT_TOKEN`/username бота; подтверждение прайса/грантов.
**Gate:** product-manager APPROVE (условия вшиты: гранты 10+5, ретест разовой 29 ₽ через 2 недели) + business-analyst REVISE→APPROVE (15 гэпов закрыты в спеке §12) + legal-advisor APPROVE (чек-лист выше) + license-engineer APPROVE (без новых зависимостей — raw httpx; aiogram MIT одобрен на вырост; python-telegram-bot LGPL — avoid). Реализация: PR-B1 (billing core) → PR-B2 (бот) → PR-L1 (лендинг-касса) → PR-M1 (мобила) → PR-D (docs), спек §13.
**Амендмент COGS (owner-directed, 2026-07-15):** try-on переведён с fashn tryon-v1.6 на **tryon-max** (`balanced`/1k = 2 кредита ≈ **12 ₽/вызов** вместо 6 ₽) — качество посадки, особенно низа, важнее (прод-кейс: брюки id=17). Прайс §2 считался от 6 ₽ → **перед включением продаж пересчитать маржу пакетов** (или окупить ценой/режимом: `TRYON_GENERATION_MODE=fast` возвращает 1 кредит). Откат модели = `TRYON_MODEL_ID=tryon-v1.6` (провайдер держит обе схемы запроса). Welcome-грант 10 примерок теперь стоит ~120 ₽ субсидии на юзера — на альфе приемлемо.

---

## Остаётся открытым (владелец продукта)

- **SMS-шлюз (D-11)** — на HOLD до выяснения стоимости подключения; пока `DevSmsProvider` (код над инпутом).
- **Legal по зарубежному AI (D-05/D-37)** — полностью за владельцем («legal история полностью на мне»); RF-резидент-харденинг — не блокер старта. **Owner-actions для try-on (D-37):** R-08 подписанный DPA с fashn.ai (+ Google CDPA через Vertex), R-09 РКН ст.22-amendment до ~1000 юзеров, re-acceptance body-photo trans-border. Альфа стартует с принятым риском R-08/R-09.
- **Точные тексты юр-документов** — за владельцем/юристом; формулировки баллов-не-валюта (D-14) обязательны при появлении реальных пользователей.
- Подтверждение значений D-01/D-02/D-04 после первых ~1k юзеров (тюнинг по телеметрии — стартовые, не финальные).
- **«Быт» (household) как тип вещей (D-41)** — позиционирование включает «гардероб и быт», но household отложен (ломает ликвидность 72ч / модерацию, PM). Добавление = амендмент D-02 (product-manager gate + rejection-копия + Gemini-промпт). Ждёт явного решения владельца.
- **Монетизация примерок (D-55)** — код не стартует без owner-инпутов: ЮKassa `SHOP_ID`/`SECRET_KEY` + «Чеки» (облачная касса), `TG_BOT_TOKEN` + username, подтверждение прайса 29/179/449/690 ₽ и грантов 10+5. Пре-лонч (до реальных денег): оферта `/oferta`, реквизиты ИП, правка tos.md §3.4.
