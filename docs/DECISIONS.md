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
**Амендмент 2 (owner-directed, коммит `e782751`):** бонус снижен до **20 баллов**. Это действующее значение.

**⚠️ Число захардкожено в четырёх местах и уже разъезжалось.** При правке бонуса обойти все:
`backend/app/core/config.py` (`signup_bonus_points`, источник правды) · `frontend-landing`
(`PointsSection` — кошелёк и сумма баланса, `StepsSection` — шаг 03) · `mobile`
(`OnboardingScreen`, тот же кошелёк) · `backend/app/legal/tos.md` §6.1. После снижения 30→20
обновили только конфиг: лендинг и онбординг обещали 30, ToS — вообще исходные 9, а начислялось
20 (owner заметил 2026-07-31, разъезд прожил с момента коммита). Значение ещё и env-overridable
(`SIGNUP_BONUS_POINTS`), то есть способно разойтись с клиентами без единой правки кода.

**Амендмент 1 (owner-locked 2026-07-25, отменён амендментом 2):** на **альфе бонус = 30 баллов** (`SIGNUP_BONUS_POINTS` — env-overridable, дефолт в коде тоже 30; правится без передеплоя). Мотив — сильнее «первый experience»: с 30 юзер забирает почти любую вещь сразу (ликвидность↑). Цены категорий не трогаются (моковые, owner-directed). 4 слоя анти-абьюза (баллы-тормоз/HOLD/рейтинг/rate-limit) держат: после 2–3 заявок HOLD упирает свайпы. Онбординг мобилки + кошелёк лендинга (PointsSection) показывают 30. **Gate:** `voltagent-biz:product-manager` APPROVE + телеметрия «время первого пика»/abuse-сигналы (на спринт).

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

### D-11 · SMS-провайдер — `decided`: SigmaSMS, flash call + SMS-фолбэк (owner-directed + legal APPROVE_WITH_CHANGES + license APPROVE, 2026-07-15)
**Решение:** прод-шлюз — **SigmaSMS** (sigmasms.ru, РФ-резидент). Канал: **flash call primary** (звонок-сброс, код = последние 4 цифры входящего номера, ~1.9₽) с **фолбэком на SMS** (~5–10₽ по операторам, в 3–5× дороже — поэтому строго fallback: ошибка сабмита flash-звонка или ресенд «не пришло»). Интеграция — raw httpx за существующим `SmsProvider`-интерфейсом (замена провайдера = один адаптер; SMSC/Devino/Exolve — дешёвый exit). Сторонний PyPI-пакет `sigmasms` **отвергнут** (нет LICENSE = all-rights-reserved); официальный SDK отсутствует (api-examples — справка, не пакет).
**152-ФЗ (legal):** SigmaSMS — обработчик по поручению (ст. 6 ч. 3), РФ-резидент → трансграничности НЕТ (раздел 4 Политики не затрагивается). Передаётся **только номер телефона** (без имени/user_id/аватара — код `# D-11` в интеграции). **Договор поручения — обязателен до первого прод-запроса с реальным номером** (разработку/dev не блокирует). privacy.md §3.1 (flash-call как канал) и §7.1 п.2 (SigmaSMS в перечне процессоров) — обновлены этим же решением.
**Регуляторика flash call:** запрета нет; проект поправок Минцифры (серые SIM/массовые обзвоны) — стадия проекта, горизонт 2027–2030, не про auth-flash-call. Реальный риск — технический (операторы блокируют flash-звонки, успешность ~50–70% по рынку) → митигирован SMS-фолбэком + per-carrier телеметрия (risk-register №7). Код по запросу пользователя = транзакционная коммуникация, не реклама (ФЗ-38 не применяется) и не «массовая рассылка» (ФЗ «О связи» 2025); отдельного consent-экрана не требуется.
**Имя отправителя SMS** — регистрирует SigmaSMS по договору на юрлицо/ИП владельца (то же, что в privacy.md §2 — синхронизировать при финализации юрлица, существующий open по D-14). Для flash call текстового имени нет.
**SLA (без изменений):** код 10 мин; rate-limit 3/phone/24h; max 5 verify-попыток → 30-мин soft-lockout; resend 60s countdown. `DevSmsProvider` остаётся для dev (`SMS_DEV_MODE`, в prod запрещён — дыра обхода auth).
**Открыто (owner):** креды кабинета SigmaSMS (env), договор поручения + SLA из договора, регистрация sender-name.
**Gate:** owner (провайдер/канал) + `legal-advisor` APPROVE_WITH_CHANGES (правки применены) + `license-engineer` APPROVE (httpx, 0 новых OSS).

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

> **РЕТАЙРНУТО 2026-08-03 (owner).** §6 off-ramp снят с продукта целиком: предложение
> «передать в благотворительность / оставить / убрать» убрано с карточки («никаких трёх кнопок
> в карточке»), а следом и с бэка («убирать, если не юзаем»). Удалены: ночной воркер
> `offer_handoff`, ручка `POST /items/{id}/handoff`, WS-событие `item:handoff_offer`, колонки
> механизма предложения (миграция `f3c81b06de24`), мобильный клиент и фильтр телеметрии в CRM.
> ОСТАВЛЕНО намеренно: `items.charity_intent_at` (след решения живого человека) и
> `ItemStatus.CHARITY_PENDING` — PostgreSQL не умеет DROP VALUE, а уже проставленные строки
> обязаны читаться; на «Моих вещах» они живут в сегменте «История». Новых не появится.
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

**Амендмент 2026-09-23 (owner: «давай расширим шкалу»):** края шкал раздвинуты по данным фида Спортмастера (роадмап Shop §7 п. 14): `SHOE_35` (женская обувь с 35), `KIDS_S_36…40` (подростковая обувь), `KIDS_H_164/170/176` (подростковый рост). Миграция `e0f1a2b3c4d5` добавляет значения `item_size` с позицией (`BEFORE`/`AFTER`), чтобы порядок enum'а в базе совпадал с `ItemSize` — по нему сортируются чипы и `sizes_in_stock`. Пикер Даром и фильтры лент берут шкалы с бэка, мобилка коды не хардкодит — правка одной точки.

### D-53 · Нейромодерация «сопоставлять, а не угадывать» — Фаза 1 (мультиагентная проработка + PM/license gates, 2026-07-14)
**Контекст (2 реальных прод-кейса):** А — зеркальное селфи (футболка+шорты) под «Юбки» → ACTIVE как юбка (Юбки↔Шорты в одной группе BOTTOMS, D-44 group-granularity не ловит); Б — то же фото под «Сумки» → человек (модель ВСЁ увидела верно, но захеджировалась: одна `category_confidence` не могла выразить «не уверен в главной группе, но уверен, что сумки нет» → needs_review). Мета-цель владельца: **человека звать реже, модель — не галлюцинирует**. Полный спек: [architecture/moderation-rework-spec.md](architecture/moderation-rework-spec.md) (14 агентов: разведка → гейты → 3 дизайна → синтез → 4 red-team → финал).
**Решение (Фаза 1, sonnet-5 остаётся):** (1) **направленный вердикт** в промпте: `declared_group_match` ∈ {main_match, other_match, no_match, unclear} со СВОЕЙ `declared_match_confidence` + анти-hedging калибровка с worked-example и **carve-out для condition_confidence** (консервативный прайсинг непромптуем); (2) **ось M0**: m==0 И no_match@≥0.70 → recoverable CATEGORY_MISMATCH за 1 vision-вызов, с анти-петлёй (`zero_match_repeat` → человек), KIDS-гардом (KIDS↔взрослая никогда не подсказывается), Haiku-корроборацией текстом (`detect_group_in_text`, nonce-fenced) и двойной подсказкой (группа + атомик); (3) **амендмент D-44**: атомарный пост-чек — ЦЕЛИКОМ КОДОВЫЙ (модель по-прежнему судит только 10 групп): токен-лексикон model-emitted лейблов + 12 курируемых пар из фактического прайса (`category_service.ATOMIC_LABEL_LEXICON`/`DISTINCT_ATOMIC_PAIRS`), 3 предохранителя red-team (первый лейбл; no-op при лейбле=заявленный; skip на clarify-пассе); честно НЕ покрыто: KIDS_ACCESSORIES↔KIDS_* (телеметрия downstream); (4) **PHOTO_UNCLEAR оживлён** с гейтом серьёзности (item_not_visible ЛИБО ≥2 issues + pq≤0.3; показ 1 раз за жизнь item'а по attempts-истории) + `photo_issues[]` enum в схеме + пер-тегный copy-map на карточке — «зеркальные селфи не реджектятся сами по себе» держится по построению; (5) **пер-осевые пороги**: счёт 0.70, M0 0.70, показ подсказки 0.75; **реджект-порог group-мисматча 0.80 НЕ снижен** (снижение — отдельный гейт PM+BA по телеметрии acceptance); (6) `needs_review` сужен промптом СТРОГО до пограничной запрещёнки; все пути к человеку тегированы (`fallback`: model_flagged/unpriceable/zero_match_repeat/count_uncertain/…); остаток count_uncertain → чипы/named-re-assess вместо человека (fail-to-human только при пустых лейблах), named-пасс проходит анти-inflation оси перед аппрувом.
**Амендмент D-05 (trans-border НЕ расширяется, license-gate):** title+description уже уходили в Anthropic (B-40/B-53 fenced-Haiku); новый `detect_group_in_text` = та же категория данных, тот же адресат, тот же nonce-fence → нового consent-scope нет, но использование текста «и для проверки соответствия категории» отражается здесь и в privacy-notice (**owner-action**). Текст юзера в vision-вызов НЕ попадает никогда (B-53 CRITICAL держится, подтверждено data-min тестами).
**Амендмент D-05, обращение #150 (2026-09-15, license-gate approve with changes):** в текстовый скрин (B-40, Haiku) добавлено имя атомарной категории из справочника `category_service._ATOMICS` («Топы»): это НАШЕ значение, не текст пользователя и не ПД, категория и так уходила в каждый vision-вызов как `group_key`, а согласие (pd-consent, цель 4) «категорию» уже перечисляет. Scope и адресат те же, стоит ВНЕ nonce-ограждения как подсказка. Сама правка промпта: по тексту бельё только по однозначным названиям, спорное (топы, боди, бралетты, сорочки) решают фото; `temperature` у вызова НЕТ намеренно (как у vision: на новых Claude 400 и тихий fail-open). Регресс-набор `backend/scripts/text_screen_eval.py`: до 15 ложных отказов из 24 разрешённых, после 0. Гейты: PM 8 approve, license 7, prompt-engineer 7 revise (все must-fix внесены). Owner-action из D-53 по-прежнему открыт: `privacy.md` и `pd-consent.md` говорят «провайдеру передаётся только изображение», а с B-40 уходят и название, описание, заметка, теперь и категория.
**Экономика:** `item_max_resubmits` 2→3 (recoverable-реджектов больше; счётчик остаётся анти-инъекционным лимитом B-53); cost-guard пере-выведен честно: 4 пасса × ≤6 vision, worst-item ≈ $0.9–1.0 (sonnet standard), потолок принят до $1.1; happy-path не дорожает (~$0.04). **Opus 4.8 — только Фаза 2** (env-ручка `neuro_escalation_model_id`, после недели метрик + shadow-eval; «не платить 3× за opus, чтобы замаскировать баг правил» — оба кейса провалились на правилах). 3 kill-switch'а: `MODERATION_ZERO_MATCH_ENABLED` / `_ATOMIC_CHECK_` / `_PHOTO_UNCLEAR_`; глобальный откат — `NEURO_PROVIDER=stub`.
**Gate:** `product-manager` APPROVE + `license-engineer` REVISE-с-условиями (все вшиты: транс-бордер не расширять, модели только env, cost пере-вывести, shadow-eval) + 4 red-team (14 критичных замечаний → каждое закрыто/опровергнуто, спек §11). **Условие деплоя: shadow-прогон** нового промпта на реальных фото (кейсы А/Б + borderline-запрещёнка) — критерий: prohibited/needs_review не ослабли, mismatch-catch A/Б = 100%. Реализовано PR-1…PR-4 (схема/промпт → M0 → атомик+мобила → count/PHOTO_UNCLEAR): бэк 419 тестов + ruff/mypy зелёные, мобилка tsc/eslint зелёные. STOP-метрики отката: abandon zero_match >40% ИЛИ acceptance <30% за 3 дня → kill-switch.

**Амендмент `tryon_photo_ok` (PM gate APPROVE, 2026-07-15):** полю `tryon_available` (B-05, эмитилось моделью ВСЛЕПУЮ — определения в промпте не было) даны явные критерии в §6 промпта («есть хотя бы один кадр, по которому примерка сядет прилично»; on-model кадр подходит; сомневаешься → true). Поле СТРОГО дескриптивное: на статусную машину/пути к человеку не влияет, вещь не реджектит. Наружу — `tryon_photo_ok: bool|null` в FeedItemRead/FavoriteItemRead (public по дизайну — предупреждение видит примеряющий); `null` (легаси/мусор) = клиент молчит, старые вещи не стигматизируются. Мобилка: `false` → мягкий дисклеймер «Фото вещи не студийное — примерка может быть неточной» (винит фото, не владельца — условие PM); кнопка НЕ блокируется. +0 vision-вызовов.

### D-54 · Подтверждение состояния получателем при передаче — `decided` (owner-directed, 2026-07-14)
**Контекст (#7):** владелец загрузил супер-поношенную футболку с заявкой NEW — прошла модерацию; по фото износ почти не читается (углублять CV-проверку — тупик). Owner-решение: **проверять руками получателя** (идея 2) + принято, что **экономика уже самонаказывает** завышение (получатель видит фото ДО холда; завышенная цена душит ликвидность вещи) — ценовую механику не трогаем (идея 1 «NEW не даётся авансом» — НЕ принята, лежит в запасе).
**Механика:** при «Я забрала» мобилка спрашивает «Вещь как на фото?» (Alert: «Да, всё ок» / «Хуже, чем на фото» — оба подтверждают сделку). `POST /deals/{id}/receiver-confirm` += необязательное тело `{condition_ok}` (без тела = старый клиент, работает как раньше). `condition_ok=false` → `rating_service.apply_penalty(giver, condition_mismatch_penalty=0.15)` (тюнится env; между receiver-cancel 0.05 и fraud 1.0) + телеметрия `deal_condition_mismatch`; `true` → `deal_condition_ok` (доля мисматчей = метрика для будущего тюнинга модерации состояния). **Сеттлмент НЕ меняется** в обоих случаях — получателю нельзя давать денежный рычаг (иначе враньё ради возврата); учитывается только на сеттлящем вызове (replay не переигрывает штраф). 3 теста (432 total).

### D-56 · Нижнее бельё запрещено к передаче — `decided` (owner-directed, 2026-07-15)
**Контекст:** owner: «нижнее бельё нельзя отдавать (плавательное не в счёт)» — гигиена + юр-гигиена. До этого правила сообщества ДОПУСКАЛИ бельё «в новом/санитарном состоянии» — противоречие устранено.
**Решение:** (1) категория `UNDER_UNDERWEAR` («Бельё») удалена из каталога — миграция `a1c9e7f2b8d4`: живые вещи → REJECTED с причиной (RESERVED не трогаем — сделка довершится), история → перемап на `UNDER_SLEEPWEAR`, ключ удалён; группа `UNDERWEAR_HOME` переименована «Бельё и домашнее» → «Домашнее» (ключ НЕ меняется — fashn-маппинг/промпт/mobile-гейты завязаны); пижамы/халаты и носки/колготки остаются; (2) промпт модерации §5: нижнее бельё (трусы/бюстгальтеры/комплекты/корректирующее) → `prohibited=true` **даже новое с бирками**; явные НЕ-бельё: купальники/пляжное, пижамы, халаты, носки, колготки, майки-как-верх; (3) правила сообщества §Одежда переписаны под запрет. **Owner-ответы (2026-07-15):** носки — ТОЖЕ запрещены (даже новые), колготки — разрешены (миграция `b7e2d4a9c1f3`: UNDER_SOCKS ретирована, вместо неё UNDER_TIGHTS «Колготки»; живые вещи → REJECTED с подсказкой «если это колготки — выложи заново»); «новое с бирками» — подтверждён полный запрет.

### D-67 · Авто-детект категории + названия вещи по фото (лента + гардероб) — `spec` (ux+BA APPROVE_WITH_SPEC 2026-07-20; **бэк альфы реализован 2026-07-22** — `POST /vision/detect` + `services/vision_detect.py`, провайдер `anthropic` за kill-switch, 10 тестов; ждёт: интеграция в мобилку, self-host CV Phase-2 — license/CV-гейт)
**Контекст (owner 2026-07-20, навеяно aidentika):** при добавлении фото авто-подставлять категорию и название вещи. Обе фичи, ОБА флоу — загрузка в ленту (`Item`) и загрузка своей вещи в гардероб (`WardrobeItem` OWN). Правило owner'а: заполняем **только пустые** поля, **никогда не перетираем** ввод юзера; триггер — добавление фото.
**Архитектура (BA):** новый **stateless** `POST /vision/detect` (multipart фото + `flow`), работает **на сырых байтах в памяти, БЕЗ записи в БД/S3, без побочек**. НЕ переиспользует `process_item_moderation` (тот пост-паблиш, требует item_id/category_id/S3, тянет тяжёлую 20-полёвую схему) — только низкоуровневую обвязку (`foreign_client`, error-типы, санитайзер свободного текста модели, forced-tool-use паттерн). Два независимых провайдера + kill-switch:
- **АЛЬФА-РЕШЕНИЕ (owner 2026-07-22): категория + название = ОДИН Claude-vision вызов; self-host CV отложен в Phase-2.** Раз фото всё равно уходит к Claude ради названия, отдельный self-host CV для категории **не экономит trans-border** (тот же снимок) — только лишний код/веса/воркер; Claude вдобавок точнее на слабом классе KIDS. Провайдер альфы: `vision_detect_provider="anthropic"` — Claude Haiku vision, один вызов → `{group_key, title_suggestion}`. Ниже — выбранный self-host путь как **Phase-2 опция** (включить, если вырастут объём/стоимость или ужесточится 152-ФЗ).
- `CategoryDetectProvider` (**Phase-2, отложено**) — **self-host CV** (тот же CPU-бокс, что rembg D-66), классифицирует в **10 групп** `CATEGORY_GROUP_KEYS`, **РФ-резидент, НЕ trans-border**. **Веса выбраны (license-гейт 2026-07-22): FashionCLIP 2.0 (`patrickjohncyh/fashion-clip`, ViT-B/32, веса MIT) через onnxruntime (MIT)** — ~0.1–0.4с/фото, ~0.5 ГБ. Деплой: только image-энкодер → ONNX + 10 текст-эмбеддингов групп предвычислены офлайн (константа) → в проде БЕЗ torch/transformers (onnxruntime + pillow + numpy). Фолбэк за тем же интерфейсом — open_clip ViT-B/32 (MIT, generic). На вырост — Marqo-FashionSigLIP (Apache-2.0) или linear-probe-голова на бесплатных метках `moderation.detected_group`. **Запреты:** MobileCLIP (apple-amlr non-commercial), любые веса на DeepFashion2 (non-commercial датасет), SaaS-классификаторы (trans-border недопустим — смысл D-67 в том, что фото гардероба РФ не покидает). Weak-spot: класс KIDS zero-shot CV путает (масштаб не читается) — заложить в UX-ожидания. Provenance-caveat весов (Farfetch-датасет FashionCLIP) — низкий, зеркалит DIS5K D-66.
- `TitleSuggestProvider` — **Claude Haiku** (`claude-haiku-4-5`, не Sonnet — дешевле/быстрее для синхронного UX-вызова), **foreign → trans-border**.
**Лента:** категория → `CategoryPicker` открывается сразу на секции детектнутой группы; **атомик (~40) НЕ авто-выбирается** (ценовой safety-gate: CV в 10 классов не различает Джинсы vs Брюки внутри BOTTOMS, молчаливый неверный auto-select исказил бы цену D-02). Название → предзаполняет пустое поле. `moderation_service` остаётся **единственным авторитетом категория→цена** после сабмита — рассинхрон исключён структурно (детект не пишет в Item/Category, `create_item` не меняется).
**Гардероб OWN:** категория → авто-выбор 4-группы прямой (цены нет, безопасно); маппинг 10→4 — таблица-коллапс (DRESSES→Верх, дефолт). Название → **только если у вещи гардероба появится поле имени** (owner-решение, см. ниже).
**Контракт «только пустое»:** гарант — **клиент** (сервер stateless, отдаёт голую суггестию). Per-field boolean `titleTouched`/`catTouched`; авто-применение НЕ ставит touched (чтобы второй детект мог обновить нетронутую суггестию); monotonic-seq против гонок при добавлении второго фото; потолок видимого спиннера ~5-6с; ошибка/нет-consent/таймаут → пустое поле, визуально неотличимо от «фичи нет» (fail-to-empty, НЕ fail-to-human).
**152-ФЗ:** лента — Цель 4 (модерация вещи) покрывает один-в-один, **ноль нового транс-бордера**. Гардероб-OWN title (Claude) — фото своей вещи впервые уходит за рубеж → гейтится существующим `trans_border_consent`, нужна **новая/расширенная формулировка Цели** (`legal-advisor`, по owner-риск-постуре — записать+проследить, не хард-блок). Self-host категория-детект consent'ом НЕ гейтится (РФ). EXIF/GPS-strip + resize (`process_image`) до любого вызова; фото in-memory, в S3 не пишем.
**Анти-абуз:** триггер только на ПЕРВОМ фото за сессию формы (не ×N фото); Valkey sliding-window `vision_detect_max_per_day` (дефолт 60); лимит размера 8 МБ.
**Решено owner 2026-07-20:** у `WardrobeItem` есть `title` — FEED_ITEM наследует снимком `Item.title` карточки-источника, OWN = ввод юзера ИЛИ авто-детект (fill-only-if-empty). Дефолты приняты: DRESSES→«Верх» в 4-группах гардероба; детект на первом фото за сессию. **Провайдер альфы (owner 2026-07-22):** ОДИН Claude Haiku-vision вызов → `{group, title}` (`vision_detect_provider="anthropic"`); self-host FashionCLIP MIT (license-гейт) — Phase-2 upgrade, не строим в альфе. Осталось: узкий `product-manager` на Haiku-экономику + числа лимитов (не блокирует). **Открыто (гейты):** self-host CV веса/лицензия (`license-engineer`+`senior-cv`); узкий `product-manager` на Haiku-экономику + числа лимитов.
**Файлы:** `backend/app/api/vision.py` (новый), `services/category_detect.py` + `services/title_suggest.py` (новые), `core/config.py` (провайдеры+лимиты+таймауты), `core/ratelimit.py`, `mobile/src/screens/upload/UploadItemScreen.tsx` (touched-флаги + вызов на 1-м фото), будущий `mobile/src/screens/wardrobe/*`, `legal/pd-consent.md`+`privacy.md`.

### D-66 · Гардероб: комбинирование образов + self-host удаление фона — `spec` (6 owner-решений приняты 2026-07-20; бэк-фундамент разблокирован, примерка A ждёт эконом-гейт)
**Контекст:** фича «Свой гардероб» уже анонсирована на лендинге (одно из трёх УТП) — vaporware-долг. Эпик owner'а (5 пунктов): вход из профиля → добавление вещи из ленты → авто-удаление фона (с откатом на оригинал) → комбинирование лука в UI → примерка лука через fashn.ai.
**Гейты:** `product-manager` REVISE (это retention-фича, на ликвидность 72ч прямо не работает → в альфе резать до минимума, закрывающего обещание лендинга; косвенная гипотеза оборота требует A/B, не факт); `business-analyst` APPROVE_WITH_SPEC (полная FR-декомпозиция); `ux-researcher` APPROVE по флоу; `license-engineer` APPROVE self-host bg-removal.
**Решения (спека — `docs/architecture/wardrobe.md`):**
- **Модель:** новые `WardrobeItem`/`Look`/`LookItem` — НЕ переиспользуем Item (публикация в ленту) и НЕ Favorite (вишлист «хочу забрать»). Гардероб и Избранное живут раздельно (единогласно все гейты — разный жизненный цикл). `original_photo_key` — **server-side снапшот** в момент добавления, не live-ссылка на `Item.photos` (иначе D-15 purge через 7 дней ломает гардероб). S3-префикс `wardrobe/` — приватный (фон своей вещи = интерьер жилья).
- **Удаление фона:** self-host `rembg` (MIT) + веса `isnet-general-use` (Apache-2.0) через onnxruntime CPU в ARQ-воркере (паттерн `workers/moderation.py`). **Ноль trans-border, 0₽/фото** — не нужна D-05-оговорка, не нужен KZ-egress, не нужен DPA. Фолбэк — `u2net` (Apache-2.0, без DIS5K-caveat). **BRIA RMBG-1.4/2.0 — ЗАПРЕТ** (CC BY-NC 4.0, non-commercial; rembg сам гейтит эти веса — гейт оставить включённым). SaaS (Photoroom/remove.bg) не берём. `BgRemovalProvider`-интерфейс + kill-switch по образцу `ModerationProvider`. **Caveat:** датасет DIS5K у isnet имеет отдельные terms-of-use (коммерция не запрещена, желателен email-terms) — риск низкий, зафиксирован; чистый фолбэк u2net его не имеет.
- **Примерка лука:** fashn.ai принимает ОДНУ вещь за вызов, лимит 10 примерок **на всю жизнь** аккаунта (D-57). Фаза 1 = **B+C**: примеряем одну «якорную» вещь (1 кредит, существующий `/tryon`, приоритет DRESS>OUTERWEAR>TOP>BOTTOM) + честный flat-lay-коллаж остальных рядом (0₽). Цепочка вызовов (вариант A, ×N кредитов + ×N trans-border body-photo) — только фаза 2 через `product-manager`+`business-analyst`+`legal-advisor`. ⚠️ **До любого outfit-режима сверить прайс fashn Try-On Max** (код считает 1-3 кредита/режим, changelog fashn — 4).
- **UI (перед вёрсткой — `impeccable`+`mobile-design`, HARD RULE #3):** вход строкой в профиле (НЕ 5-й таб) + coachmark; «в гардероб» кнопкой в `FavoriteDetailSheet` (не вторая иконка на карточке); свои вещи — батч-съёмка + импорт из «Мои вещи»; лук — три горизонтальные рулетки-слота (НЕ drag-canvas); тумблер фона на уровне вещи.
**Owner-решения (2026-07-20, детали — §7 доки):** (1) примерка лука → **вариант A (цепочка вызовов)**, не B+C — требует эконом-гейт PM+BA до кода этой части (COGS ×N, кап цепочки, число квоты) + сверка прайса fashn; (2) квота примерок → **отдельная под гардероб** (env `wardrobe_tryon_*`, число из гейта); (3) лимиты → **50 вещей / 20 луков / 6 аксессуаров-на-лук** (дефолт); (4) отданная вещь → **серая + плашка «Отдана» ТОЛЬКО если владелец гардероба был giver**; receiver (вещь у него) — без маркировки; роль по `Deal`; (5) категория своей вещи → **мини-тег 4 группы** (Верх/Низ/Обувь/Другое); (6) роллаут → **фичефлаг, поэтапно** (как Kids D-58). **Бэк-фундамент** (модели/enum/миграция + bg-removal-воркер + wardrobe CRUD + мини-тег + giver/receiver-маркировка) разблокирован; **примерка A** — после эконом-гейта.

### D-65 · Telegram-бот: уведомления (фаза 1) + платежи на лендинге (фаза 2) — `decided` (PM APPROVE + legal OK-с-условиями, 2026-07-17)
**Контекст:** пушей нет до Sprint 8 (D-10) → «тебя выбрали» живёт только в in-app WS и висит непрочитанным, встречи срываются — бьёт по 72ч-ликвидности. Telegram-проникновение ЦА ~90%+. Заодно канал платёжных ссылок вне Google Play (Play Billing для РФ-разработчиков отключён Google с 26.12.2024).
**Фаза 1 — бот-уведомления (строим):**
- **Привязка ≠ авторизация (149-ФЗ ч.10 ст.8, штрафы с 07.07.2026):** токен только через аутентифицированный `POST /users/me/telegram-link-token` (одноразовый, TTL 10 мин), deep-link `t.me/<bot>?start=<token>`; бот НЕ создаёт сессий и не логинит; никакого Telegram Login Widget; UI-копия строго «подключить уведомления», + пункт в ToS «привязка ≠ способ идентификации»; отвязка в профиле и /stop.
- **Каталог (PM):** обязательные — deal:accepted («тебя выбрали»), deal:requested (батч 5 мин), deal:completed+баллы, deal:reminder (за 2ч), item:moderated REJECTED; опционально — moderated ACTIVE, факт нового сообщения чата (батч час, БЕЗ текста и имён — legal-таблица «можно/нельзя»: без адресов, телефонов, имён контрагента; детали всегда в приложении). Тихие часы 23–08, ≤1 увед/мин на сделку. НЕ слать: промо в альфе, тексты чата, «вещь всё ещё в ленте».
- **Онбординг (PM):** после первой публикации вещи + плашка на «Заявках» + тумблер в профиле; НЕ в онбординге, НЕ обязательный гейт. Метрики: привязка ≥60%/2нед, open→app ≥40%, no-show <15%, time-to-handover <24ч.
- **152-ФЗ (legal):** отправка бэком в Telegram FZ-LLC (ОАЭ) = трансграничка; DPA у Telegram не бывает → отдельное активное согласие в момент подключения (формулировка от legal), privacy +цель/получатель, РКН-уведомление дополнить ДО передачи, риск-акцепт владельца (та же модель, что Gemini/fashn D-05). Данные в уведомлениях минимизированы.
- **Практика:** РКН с 10.02.2026 замедляет Telegram (~80% недоступности) → Telegram строго ДОПОЛНИТЕЛЬНЫЙ канал (WS/in-app остаётся основным), backend→Bot API сразу через KZ-egress (D-37, squid уже стоит). Growth-триггер: ревизия канала при ~50-70k DAU (ч.8 ст.10 149-ФЗ, порог 100k — сервисы объявлений подпадают).
- **Архитектура:** webhook в FastAPI (секретный путь) + отправка ARQ-тасками; `TelegramLink(user_id PK, chat_id, linked_at)`; fan-out в той же точке, что WS `send_to_user`.
**Фаза 2 — платежи (решение владельца по срокам; PM рекомендует после 2000+ юзеров):** рублёвая оферта возмездных услуг (отдельный документ, гл.39 ГК + ЗоЗПП ст.32 возвраты), агрегатор ЮKassa/Robokassa (встроенная облачная касса 54-ФЗ), первые фичи — доп. слоты заявок, потом буст; ссылки на оплату ТОЛЬКО через бота/лендинг, в приложении и Play-листинге — ноль упоминаний (policy-риск Google принят owner'ом как operational). **НАВСЕГДА запрещено:** продажа баллов (легал: денежный суррогат ст.27 ЗоЦБ + разрушение модели дарения ст.572; PM: смертельно для доверия), суперлайк-приоритет, безлимит свайпов, платное снятие no-show. Платные фичи архитектурно не касаются `PointsTransaction`.
**Гейты:** PM APPROVE ✓, legal OK-с-условиями ✓, BA APPROVE_WITH_SPEC ✓ (полная FR-спека + тексты Цели 8 + каталог с PM-уточнением «reminder только на рубежах 48/71ч» — всё в `docs/architecture/telegram-bot.md`); license-engineer (Telegram Bot API + агрегатор) — уведомлением при старте кодинга. **Кодинг фазы 1 — on hold по owner'у (2026-07-17, «просто запиши доку»)**; старый набросок `user.tg_chat_id` в payments.md §5 заменён на TelegramLink.

### D-64 · Foreign Edge: GeoDNS + KZ-релей для VPN-юзеров — `LIVE 2026-07-17` (owner-directed «посмотри koych», 2026-07-16)
**Активация подтверждена смоуком:** NS у RIPN → ns1/ns2.swapswap.ru; гео-развилка работает (RU → ориджин, не-RU/VPN → релей); приложение под VPN: API+WS+чат ✓, фото ✓ через `uploads.swapswap.ru` (Traefik-прокси в S3, фаза 2 — прямой S3 у части VPN-клиентов в приложении не работал при живом браузере, per-app маршрутизация); почта ImprovMX ✓. Известное: фото под VPN медленнее (физика пути VPN-exit→Алматы→Москва + первый прогрев); оптимизации-кандидаты — Cache-Control на S3-объектах при заливке + стабильный cacheKey для presigned в мобилке (см. заметку ниже в тексте фазы 2 foreign-edge.md).
**Контекст:** РФ-юзеры сидят с VPN и вынуждены выключать его для SWAP — трафик из-за рубежа до Timeweb-Москвы доезжает нестабильно. Диагноз-нюанс: «чистые» зарубежные IP достигают и api, и s3.twcstorage.ru (проверено US-фетчером) — душатся, видимо, именно диапазоны VPN-провайдеров.
**Решение (паттерн koych.me, у них в проде с 2026-06):** авторитативный CoreDNS на ориджине (geoip-view: RU-резолверы → ориджин напрямую, остальные → релей) + nginx L4 TCP-passthrough на **существующем** KZ-VDS (том же, что egress-прокси D-05/D-37 — порты не конфликтуют: WG/squid vs 80/443). TLS сквозной — релей не видит ПД, хранение остаётся в РФ (не трансграничная передача: получатель — наш РФ-ориджин, KZ — транзит шифртекста). Мобилке изменений не нужно. Фазы и валидация ДО смены NS: `docs/operations/foreign-edge.md`; конфиги: `config/geodns/`, `config/foreign-edge/`. **PROXY protocol v2 — с первого дня** (owner: «без деградаций»): nginx-stream шлёт PP, Traefik принимает его только с IP VDS (trustedIPs) → per-IP rate-limit'ы (QS-M1) и аналитика видят реальный IP клиента, прямой РФ-трафик не затронут. Порядок включения жёсткий: сначала Traefik trustedIPs, потом nginx (иначе рвутся соединения через релей). Конфигурацию показать security-гейту при закрытии спринта. Статус `staged`: код в репо, включение = фазы 0–1 руками владельца (подтверждение IP VDS, Traefik PP, nginx на VDS, Coolify-ресурс, NS у reg.ru).

### D-63 · Блокировка + жалоба на пользователя + владелица на карточке — `decided` (BA APPROVE_WITH_SPEC, Play-P0 UGC compliance, 2026-07-16)
**Контекст:** Google Play UGC policy требует in-app report/block — типовая причина reject. Заодно закрыт вход в профиль с карточки свайпа (owner: «мини-аватарка + имя на карточку»).
**Решение (по BA-спеке, все рекомендации приняты):**
- **`user_blocks (blocker_id, blocked_id, UNIQUE pair)`** — одна строка на направление, enforcement **симметричный** (блок в любом направлении действует на обоих; «кто кого» не раскрывается никогда — ни кодом ошибки, ни копией). Поверхности: лента (симметричный `~exists` в base_where), новые заявки «Хочу забрать» → **404 анти-энум** (тот же код, что несуществующая вещь — заблокированный не получает сигнала), публичные профили друг друга → 404. **ЖИВЫЕ СДЕЛКИ И ЧАТ НЕ ТРОГАЮТСЯ** (иначе блок = бесплатный обход D-22-штрафа за отмену; авто-release по блоку = изменение экономики → отдельный gate, сознательно НЕ входит). Рейтинг/история — не трогаются. Разблокировка: экран «Заблокированные» в Профиле (список + кнопка), идемпотентные 204.
- **`user_reports (reporter, reported_user, reason enum, note?, resolution?)`** — жалоба на человека идёт ТОЛЬКО в человеческую CRM-очередь («Жалобы»), **никакой авто-эскалации по порогу** (в отличие от вещей — риск бригейдинга); число уникальных репортёров влияет только на сортировку очереди. Причины: HARASSMENT / SCAM_NO_SHOW / INAPPROPRIATE_PROFILE / SPAM / FAKE_ACCOUNT / OTHER (note обязателен). Квота 10/день + дедуп пары 24ч. Жаловаться на скрытый/удалённый профиль МОЖНО («спрятался ≠ неприкосновенен»). Резолюции модератора: DISMISSED / WARNED / BANNED (BANNED = существующий D-22-механизм banned_until +30д, нового флага нет). Точки входа UI: публичный профиль (низ, тихие ссылки «Пожаловаться · Заблокировать») + (бэклог: чат сделки).
- **Владелица на карточке свайпа:** пилюля слева под баллами (аватар 22px + имя, тёмная полупрозрачная — фикс-координаты, т.к. тап ловит жест деки четвёртой зоной, паттерн try-on) → PublicProfile. Фид отдаёт `owner_id/name/avatar` батч-запросом; **скрытые профили (#41 public_hidden) приходят без owner_* → пилюли нет** (opt-out уважается). Состав = уже публичный D-40-набор.
**Сознательно НЕ делаем (BA FR-5):** авто-cancel/release сделок по блоку; раскрытие факта блокировки; авто-санкции по числу жалоб/блоков; email-алертинг (CRM pull); влияние на прошлые COMPLETED; гейт кнопки блока состоянием сделки.
**Миграция:** `e6a1d4c8b3f7` (user_blocks + user_reports + pg-энумы).

### D-62 · Боевая ревизия юр-доков + реквизиты оператора — `decided` (4×doc-audit + legal NO-GO→GO, owner-решения, 2026-07-16)
**Контекст:** owner дал реквизиты (ИП Хабирова Ралия Рамилевна, ОГРНИП 322169000159273, ИНН 021604068528) и спросил «боевые ли доки». Аудит 4 документов против фактического кода: **NO-GO** — плейсхолдеры, «черновик» в теле, неверный трансграничный получатель, устаревшая экономика в ToS (до-D-18), несуществующие каналы отзыва/жалоб, неверные статутные сроки (ст. 14/30 дней вместо ст. 20/10 раб. дней), pd-consent называл ИП «юридическим лицом».
**Owner-решения:** (1) try-on остаётся на ЕДИНОМ трансграничном согласии (D-46 подтверждён) — доки переписаны под код, отдельного point-of-use согласия нет (risk-accepted: фото фигуры — чувствительная категория); (2) **трансграничные получатели БЕЗ имён** — категориями («зарубежный провайдер автоматизированной обработки изображений (США)» / «…сервиса виртуальной примерки (США)»), страна сохранена; risk-accepted: ст. 12 тяготеет к именованию получателя, зато смена провайдера не требует пере-согласия; РФ-процессоры (Timeweb, SigmaSMS, Яндекс) — по именам; (3) **CONSENT_VERSION остаётся 1.0** («прода нет»).
**Применено (редакция от 16.07.2026, все 4 файла):** реквизиты ИП везде; email `support@swapswap.ru` (**owner-action: завести ящик на домене** — gmail нельзя, обращения субъектов ПД = ПД на серверах США); почтовый адрес — «по письменному запросу» (домашний адрес ИП не публикуем, законно); сроки по ст. 20 (10 раб. дней + 5) и ст. 21 ч. 5 (30 дней на прекращение); Цели синхронизированы privacy↔pd-consent (1 auth · 2/2б гео · 3 сделки · 4 модерация · 5 безопасность · 6 метрика · 7 примерка), основания Целей 1/3/5/6 — ст. 6 ч. 1 п. 5 (договор), согласие — только 2/4/7; ToS-экономика переписана под D-18 (свайп бесплатный, холд при принятии заявки, CREDIT отдающему, **невозврат при T6-автозакрытии и споре в пользу отдающего раскрыт** + пост-спор D-59); каналы отзыва/жалоб — только email + удаление аккаунта; реестр согласий — фактический состав (без IP/fingerprint); гео и tryon-результат — честные сроки хранения (результат примерки БЕЗ обещания удаления — **tech-debt: purge-пасс tryon-ключей не существует**); community-rules: только одежда/обувь/аксессуары, санкции как право оператора (реальный механизм — бан 30 дней при фроде D-22), лестница санкций/страйки/«потеря баллов» удалены; push-токен раскрыт как категория ПД; «черновик»-футеры и HTML-TODO удалены. Мобилка: ConsentScreen — «Google» → категория (США), футер «отозвать в настройках» → email/удаление аккаунта.
**Принятый долг (не блокеры, зафиксировано):** 36-мес чистки без воркеров → формулировка «до достижения целей»; purge tryon-результатов; экран управления согласиями; кнопка «Пожаловаться» в приложении (бэкенд `/report` есть, UI нет — доки обещают email-only); DPA fashn.ai/SigmaSMS-поручение — owner; РКН ст. 22 — risk-accepted до ~1000 (штраф ИП 30–50 тыс. с 2025, подача бесплатна); ОКВЭД: добавить 63.12 (+62.01/63.11) формой Р24001 **до первой выручки** (115-ФЗ-риск при монетизации), для бесплатной альфы не блокер.
**Вердикт после правок:** кросс-чек чистый (0 плейсхолдеров/имён/«черновиков», цели и реквизиты консистентны, экономика = коду) → **GO на публикацию** при закрытии owner-action: завести `support@swapswap.ru`.
**Gate:** 4×doc-audit + legal-advisor (NO-GO→GO) + owner (3 решения выше).

### D-60 · Энричмент аналитики + раздел «Аналитика» в CRM — `decided` (PM+BA+legal все APPROVE_WITH_CHANGES→учтено, owner-directed «дотошно считаем всё», 2026-07-15)
**Контекст:** инвентаризация ([architecture/analytics.md](architecture/analytics.md)) показала: 3 из 5 воронок D-34 без первых шагов, `session_id` никогда не писался (carry-over S9+), try-on/отмены/D-49 без телеметрии, метрика ux-гейта D-58 неизмерима, читать всё — только raw SQL. Owner: «дотошно считаем всё, куда тыкают и как свайпают + раздел аналитики в CRM с графиками».
**Решение (3 слоя):**
- **A. Серверные события добиты:** `sms_sent`, `feed_loaded` (1-я страница = открытие ленты, с session_id), `giver_confirmed`, `deal_completed` на ВСЕХ settle-путях (перенесён в `_settle_to_giver`, props `settled_by ∈ {receiver, auto, admin}` — T6/T8 больше не молчат), терминальные вердикты ручной модерации (`props {manual: true}`), `item_resubmitted` (числитель≠знаменатель пофикшен), `tryon_started/succeeded/failed` (props только duration/error_code — **НИКОГДА ключ/URL фото**, legal), `event_seen` (первый показ, D-49), `deal_declined/cancelled/disputed` (+таймауты с `props.by`), `charity_handoff {choice}`. Фиксы: `swipe_right` только на реальную вставку (не инфлируется повтором), регистровая коллизия `item_moderated:*` → lower() на запись И на чтение (старые строки нормализуются при агрегации).
- **B. Клиентский канал:** `POST /analytics/batch` (JWT, rate-limit 60/час, батчи ≤50) → существующая `analytics_events`. Правила (BA): принудительный `client:`-префикс (подделка серверных воронок → 422), event/screen/tap-**allowlist'ы на сервере** (неизвестное — тихий дроп события + warn, батч живёт: APK отстаёт от бэка неделями), `client_event_id` + Valkey NX 48ч (ретрай не задваивает), `schema_v`, item_id/deal_id от клиента НЕ принимаются, `session_id` считает сервер (`session_hash` наконец подключён — S9+ закрыт), `launch_id` (uuid на cold start) = граница эпизода. События: `client:session_end {swipes_take, swipes_skip, feed_mode, screens_visited_count, duration_sec}` (персистится в AsyncStorage до ACK — эмитится в фоне, самый ненадёжный момент), `client:screen_view` (роуты навигации), `client:feed_opened`, `client:deck_exhausted`, `client:kids_mode_toggled` (**метрика D-58 закрыта**), `client:tap` (только PM-одобренные нейтральные CTA: filter_open/tryon_open и т.п. — таргеты-«не-экраны»; report/block/чужие профили/платёжные CTA — запрещены), `client:tryon_viewed`, `client:undo`. Мобилка: `lib/telemetry.ts` (паттерн clientLog) + AppState-граница.
- **C. CRM `/analytics`:** KPI (ликвидность-72ч с порогами PM ≥60/40–60/<40, DAU, свайпы, сделки) + тренды (рукописный SVG, **без chart-зависимости** — сознательно, мимо license-гейта) + когорты город×день + воронки (entity-joined по item_id/deal_id **визуально отдельно** от агрегатных ratio sms→verified и feed→swipe — у тех per-record джойна НЕТ структурно: pre-auth/страница из N вещей, BA) + `/analytics/events` (сырые события, фильтр, пагинация). **DAU — `COUNT(DISTINCT user_id)` по операционным таблицам** (favorites/swipe_lefts/items/chat/deals), НЕ по session_id (он ротируется с 30-мин токеном — считал бы токен-эпохи). Day-бакеты CRM — **Europe/Moscow** (владелец читает «сегодня» по Москве); UTC-бакет liquidity-когорты не тронут.
**Legal (152-ФЗ, все safeguards в коде):** session_id = псевдонимизация, не строгое обезличивание → **сноска к Цели-6 в privacy.md** (без нового согласия/bump consent_version — прецедент D-35/D-28а) уже добавлена; **retention 12 мес** для строк с session_id (воркер `purge_session_analytics`; агрегатные без session_id — вечные by design D-34); анти-ПД guard усилен подстрочным эшелоном (`photo/image/url/geo/name/…`, исключения geo_pd/platform); **обратный поиск «чей session_id» не строится никогда** (ни join, ни lookup — деанонимизация только как отдельная ручная процедура); координаты тапов / свободный текст / гео в событиях — запрещены.
**PM-порезка (учтена в UI, события owner оставил по «дотошно всё»):** PM считал event_seen/screen_view/tryon_* переизбыточными для альфы — оставлены (legal/BA approve, стоимость ~нулевая), но дашборд их не выпячивает (доступны через timeseries/events). Kill-switch D-53 — только мониторинг/алерт по метрикам, НЕ авто-стоп загрузок (уточнение PM). Авто-закрытия T6 СЧИТАЮТСЯ в 72ч-ликвидности (структурно так и было: metrика читает `Item.HANDED_OVER/terminal_at`; PM-вопрос закрыт фиксацией).
**Тесты:** `test_analytics_d60.py` — 6 шт (session/launch-штамповка, dedup+частичный дроп, 422 на подделку, moderator-gate+lower()-нормализация, sms_sent/feed_loaded, retention только session-строк). Итог: 449 backend-тестов зелёные.

### D-59 · Пост-спор для авто-закрытых сделок — `decided` (PM APPROVE + BA REVISE→учтено + owner, 2026-07-15)
**Контекст:** T6 авто-закрывает GIVER_CONFIRMED>72ч в пользу отдающего; после закрытия канала справедливости не было. Кейс: «Я отдала» нажато злонамеренно/ошибочно без встречи, получатель проспал 4 напоминания → заплатил за вещь, которой нет.
**Решение:** спор ПОСЛЕ закрытия — строго для сделок, закрытых воркером. `Deal.settled_by ∈ {RECEIVER, AUTO, ADMIN}` (BA: 3 значения — ADMIN-закрытые не пересуживаются, double jeopardy; RECEIVER = осознанное подтверждение, финально) + честный `settled_at` (BA-дыра: `receiver_confirmed_at` на T6 штампуется, хотя кнопку никто не жал). Окно `POST_DISPUTE_WINDOW_HOURS=72` (открытый параметр). `POST /deals/{id}/post-dispute` (receiver-only, причина 10..1000 обязательна — PM; идемпотентен до вердикта; one-shot после). **Открытие НЕ трогает статус/Item/деньги** — только флаг + очередь модератору (CRM: вкладка «Пост-споры», вердикты «Отклонить»/«Подтверждён обман»). `FRAUD_CONFIRMED`: **DEBIT обманщику с полом на нуле** (журнал запрещает минус — потраченный кредит невзыскуем, осознанное решение, не баг; впервые DEBIT в проде — D-07 anticipated) + **RELEASE получателю полный** (mint/burn decoupling, D-19) + D-22 штраф/бан + **фрод-сделка выпадает из completed-числителя рейтинга и «N сделок»** (остаётся в знаменателе). Item остаётся HANDED_OVER (owner: историю/72ч-метрику не переписываем, перевыставление руками). Реплики отдающего на альфе нет (owner: вариант Б — модератор судит по переписке + причине; канал реплики = амендмент D-25 при живом объёме). Фото вещи не пуржатся ретеншном, пока пост-спор не решён (улики). Кнопка на мобиле — по СЕРВЕРНОМУ `post_dispute_available`; копия сдержанная, без обещаний возврата (PM). Метрика: `post_dispute_opened/resolved`; >30% удовлетворённых = красный флаг (PM). Security-чек floor-at-zero пути — в sign-off ближайшего спринта (BA) — **выполнен: security-gate PASS 2026-07-15** (двухслойная защита: `min(price, balance)` под advisory-локами + независимый overdraft-reject в `apply_ledger_entry`; идемпотентный replay; deadlock-safe sorted locks). **Уведомления гиверу (QA-gate фиксация):** об ОТКРЫТИИ пост-спора гивер не уведомляется осознанно (реплики нет — вариант Б, нечего отвечать → нечего и сигналить, модератор судит по переписке); о ВЕРДИКТЕ обе стороны получают WS `deal:post_dispute_resolved` (мобилка: баланс + список сделок + нейтральный тост гиверу / исходный тост получателю).

### D-58 · SWAP Kids — детская лента как РЕЖИМ (не фильтр, не таб) — `decided` (ux-researcher gate + owner-итерации, 2026-07-15)
**Контекст:** детские вещи были замешаны в общую ленту: не-родителям — шум, родителю нечем искать целенаправленно (тоглер «показывать детское» решает только первое). Owner: «две ленты из одной, SWAP Kids»; 6-й таб не влезает и облагает всех.
**Решение (после ux-gate REVISE + двух owner-итераций дизайна):**
- **Режим, не фильтр.** `useFeedMode.kids` (zustand + AsyncStorage — персистится между сессиями); Kids = вся лента детская (клиент шлёт `groups=['KIDS']` в существующий D-44-фильтр — сервер под режим не менялся), фильтры адаптируются.
- **Бэк: детское исключено из общей ленты по умолчанию** (`Category.group_key != 'KIDS'` в `base_where` при отсутствии явного groups-фильтра — одна точка на все ветки: ranked/explore/FAIR-count). Любой явный groups отключает исключение.
- **Переключатель — в шторке фильтров** (owner: сегмент в шапке «слишком бросается в глаза»; изначальную пилюлю ux-gate тоже завернул): секция «Лента» с чипами «Вся лента / SWAP Kids · детское», применяется по «Показать вещи», при смене режима черновик фильтров чистится. Это же — мост «где детское?» для искавших его в фильтрах (ux-gate must-have).
- **Маркер режима — ФОН ленты** (owner: не чип-стрип): бесшовный паттерн (`assets/kids-bg@2x.jpg`, пастельные треугольники 15348, тайл 800pt, `repeat` без масштабирования; @2x-нейминг обязателен — как 1x паттерн рендерится вдвое крупнее) под шапкой и контентом через новый слот `Screen.background`, вход/выход плавным фейдом (dur.d3, ease-out, reduce-motion). + чип «SWAP Kids» справа от заголовка «Рядом» (новый слот `Screen.titleAccessory`).
- **Kids-фильтры: размеры — два RANGE-СЛАЙДЕРА** «от–до» (рост 56–158 см; детская обувь 16–35) вместо стены чипов (owner; первая версия свалила обе шкалы в один список без подписей — нечитаемо). Новый переиспользуемый `ui/RangeSlider` (дискретные шаги, haptics.tick-детенты, не дерётся со скроллом шторки); диапазон мапится в тот же `sizes[]`-контракт, полный диапазон = без фильтра.
- **Выход из режима**: та же шторка + CTA «Выйти из SWAP Kids» на пустом состоянии (mode-aware empty state — ux-gate).
- Try-on в Kids скрыт по построению (D-57 fit-гейт), цвета — существующая палитра (ux-gate: без нового «детского» хью).
**Gate:** ux-researcher REVISE→учтено (мост в фильтрах ✓, mode-aware empty ✓, без нового хью ✓, try-on ✓; вместо «громкого стрипа» выхода owner выбрал фон-маркер — осознанное отступление, компенсировано переключателем с двумя видимыми опциями в шторке + empty-CTA). Post-launch метрика гейта: частота переключений режима внутри сессии (если мамы интерливят своё+детское — пересмотреть персистентность).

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
**Амендмент реализации (owner-directed, 2026-07-29) — код построен.** Прайс поднят: **49 / 249 / 599 / 890 ₽** (1/10/30/50) — закрывает удвоенный COGS 12 ₽ (маржа при карточной комиссии: ~35/~120/~218/~259 ₽ на пакет; тонкое место — tryon_50, ~5 ₽/шт). Гранты подтверждены 10+5. Объём бота на альфе — **только платёжный контур** (линковка `link_`-payload в вебхуке D-73 + BOT_BONUS с анти-фармом `tg_bonus_chats` «1 раз на юзера И на chat_id» + `/balance` `/buy` `/stop` + события №1–3); уведомления о сделках (№4–6 / D-65 фаза 1) — следующим заходом. Реализовано: PR-B1 (ledger `tryon_credits` + `payments`, миграция `b3d5f7a9c1e2` поглотила `users.tryon_used` бэкфиллом welcome−spent; advisory-локи в своём пространстве `(0x55D, user_id)`; `/billing/config|balance|payments|webhook/{secret}`; `/tryon` → баланс-гейт 402 `tryon_no_credits` + дневной кап 30 + spend-then-revert), PR-B2 (миграция `c5e7a9b1d3f4`: `telegram_links`/`tg_bonus_chats`/consent-цель; `tg_bot_service` в общем вебхуке; Цель 9+10 в privacy, зеркала в pd-consent, ЗоЗПП-carve-out в tos §3.4), PR-L1 (лендинг `/pay` + `/pay/success` + оферта-каркас slug `oferta`), PR-M1 (нудж бота: **карточка после каждого 5-го свайпа + шторка на каждый вход в профиль** — owner-размещение 2026-07-29, агрессивнее PM-спеки §8, принято как есть; строка в профиле = точка отвязки FR-7; zero-экран в шторке примерки с пакетами на Android, iOS — build-time стаб `lib/payments/index.ios.ts` + CI grep-гейт). Kill-switch `BILLING_ENABLED` (выкл по умолчанию).
**Экономика и налоговый режим (owner-directed, 2026-07-30).** Значения: стартовый бонус **20 баллов** (D-01; было 30, до того 9), бесплатных примерок вещи **3** (было 10 — при COGS ~12 ₽ это 120 ₽ субсидии на юзера), бесплатных примерок образа **1** (без изменений). Все три — env с дефолтом в коде (`SIGNUP_BONUS_POINTS`, `TRYON_WELCOME_CREDITS`, `WARDROBE_TRYON_FREE_LOOKS`); гранты идемпотентны на юзера, поэтому смена значений касается ТОЛЬКО новых аккаунтов, а литерал 10 в миграции `b3d5f7a9c1e2` — исторический факт бэкфилла и не меняется. **Налоговый режим — НПД, не УСН** (owner: «мы работаем по НПД»): плательщик НПД не платит НДС и **не применяет ККТ** (54-ФЗ ст. 2 п. 2.2), чек формируется в приложении ФНС «Мой налог» (при безналичных расчётах — в срок ч. 3 ст. 14 ФЗ-422). Следствия: (1) продукт ЮKassa «Чеки» с арендой облачной кассы из пре-лонч чек-листа **больше не нужен**; (2) объект `receipt` в платёж ЮKassa не отправляется — флаг `YOOKASSA_SEND_RECEIPT=false` по умолчанию (магазину без ККТ лишний receipt ломает создание платежа), появится касса — один флип; (3) оферта §2.2/§3.2, privacy Цель 10 + процессоры, pd-consent и копия на `/pricing` и `/pay` переписаны с УСН на НПД. **⚠️ Требует проверки владельцем:** статус НПД надо заявить ЮKassa при регистрации магазина (у них разные требования к чекам для ККТ и для самозанятых), учесть лимит дохода НПД 2,4 млн ₽/год и ставку 4 % с поступлений от физлиц. Гейты PM/BA/legal по HARD RULE #1 не прогонялись — субагенты в сессии запрещены; значения owner-directed, юридические формулировки — под финальную проверку юриста вместе с офертой.
**Витрина цен `/pricing` (owner-directed, 2026-07-30, требование ЮKassa):** при верификации магазина провайдер просит скриншот прайса, а `/pay` открывал цены только после SMS-входа. Добавлены публичная страница `/pricing` (оба кошелька, условия, возвраты, реквизиты ИП) + публичный `GET /billing/products` (каталог и размеры бесплатных грантов; без баланса → без ПД, без auth; `enabled` отдельно, поэтому цены видны и при выключенной кассе). Прайс на лендинге НЕ хардкодится — единственный источник конфиг бэка. Реквизиты ИП (Хабирова Р. Р., ОГРНИП 322169000159273, ИНН 021604068528) заполнены в `oferta.md` и вынесены в `frontend-landing/src/lib/merchant.ts` — одно место на лендинг (дублирование уже дало баг: `/pay` показывал «ИП [ФИО]», когда `/pricing` был заполнен).
**Кошелёк ОБРАЗОВ (owner-directed, 2026-07-29, тем же днём):** «примерки и луки — две разные схемы, не связывать балансы» → в журнале `tryon_credits` колонка `wallet` (TRYON|LOOK, миграция `d6f8b0c2e4a5`), балансы независимы, конвертации нет. Пакеты образов: **99 / 399 / 990 ₽** (1/5/15; COGS лука до ~36 ₽ = до 3 fashn-вызовов; продаются во всех каналах — бот/лендинг/приложение). Лук-флоу: промо → бесплатный счётчик `wardrobe_tryon_used` (1 лук, как был) → SPEND −1 из кошелька LOOK; пустой кошелёк → 402 `look_no_credits` (paywall образов в LookTryOnSheet, Android; iOS — текст). Charge-токен `"" | "quota" | "spend:<key>"` едет в воркер цепочки — partial/fail возвращает списание в свой источник (SPEND_REVERT идемпотентен). Welcome-гранта у LOOK в ledger'е нет (бесплатный лук — счётчик D-66).

---

### D-68 — Имя обязательно для публикации и «Хочу забрать» (owner-directed, 2026-07-24)

Публикация вещи и заявка — социальные действия: отдающая видит, кто просит, получатели — кто отдаёт. Безымянный профиль ломает доверие. **Решение:** `POST /items` и `POST /items/{id}/request` → 403 `profile_name_required` при пустом `User.name`; мобилка ловит код (и пре-флайтом в загрузке — до тяжёлого multipart) → Alert «Как тебя зовут?» с кнопкой «В профиль» (все три поверхности: загрузка, избранное, превью-шит публичного профиля). Заодно в верх формы загрузки добавлен блок-рамка ожиданий «Что можно отдавать» (копия owner'а: чистые постиранные вещи, «то, что отдала бы подруге»; фото — свет/фон/вещь целиком).

### D-69 — Сезонность в ранжировании ленты (owner-directed, 2026-07-24)

«Сильно несезонное — в конец ленты, сезон по календарю». **Решение:** `season_penalty` в `compute_feed_score` — штраф `FEED_W_SEASON` (дефолт 100 ≈ полный позитивный бюджет: вещь гарантированно в хвосте, но в ленте) по таблице `_OFF_SEASON_MONTHS` (сев. полушарие): SWIMWEAR — окт–апр, OUTERWEAR — июнь–авг. Консервативно: межсезонье не штрафуем (куртка в мае — норма); тюнинг таблицы — правкой кода, вес — env. Применяется 5-минутным rescore-кроном (join `Category.group_key`); freshness_seed при активации штраф не знает — крон догоняет за ≤5 мин.

### D-70 — Хард-бар качества фото в нейромодерации (owner-directed, 2026-07-24)

«Фотка нормального качества и освещения, иначе не пускать». **Решение:** PHOTO_UNCLEAR (PR-4) ужесточён: реджект на КАЖДОЙ попытке (once-per-lifetime-гейт и условие «состояние не оценить» сняты; цикл ограничивает resubmit-кап 3) при `item_not_visible` ИЛИ `presentation_quality ≤ MODERATION_MIN_PRESENTATION_QUALITY` (дефолт 0.35; промпт-калибровка: 0.1–0.3 = реально плохо читаемый кадр, 0.5 = норма смартфона). Селфи-инвариант жив: одиночный мягкий флаг при читаемом кадре не реджектится. Реджект остаётся recoverable — пер-тегные подсказки («темновато — к окну») + resubmit.

### D-71 — Запрет купальников (owner-directed, 2026-07-25)

«Купальники тоже убрать из категорий и запретить модератору пускать их». **Решение:** купальники приравнены к нижнему белью/носкам (D-56) — гигиена, надеваются на голое тело. Атомарная категория `SWIM_SWIMSUITS` («Купальники») ретирована (миграция `c3f8a1d6e40b`, зеркало socks-миграции `b7e2d4a9c1f3`: живые → REJECTED с recoverable-подсказкой, история → перемап на `SWIM_BEACHWEAR`, ключ удалён). Нейромодерация помечает купальник `prohibited=true` (vision-промпт §5 + text-промпт): «слитные и раздельные, плавки, бикини — даже новые». **Разрешено:** пляжная одежда, надеваемая ПОВЕРХ (парео, туники, пляжные платья — `SWIM_BEACHWEAR`), пижамы, халаты, колготки. **Gate:** `voltagent-biz:product-manager` APPROVE (scope верный — бан именно купальников, не всей пляжной группы; downside — потеря ~5–10% летнего инвентаря, но чистота каталога↑).

### D-72 — Форма обратной связи «Написать нам» (owner-directed, 2026-07-25)

«Где-то запилить форму для обратной связи и пожеланий (и в админке тоже)». **Решение:** in-app канал багов/пожеланий для первых альфа-юзеров + триаж в CRM. Модель `Feedback` (миграция `a2f4c6b8d1e3`): `user_id` (авторизованный), `kind` (BUG/WISH/OTHER), `text` (≤2000, trimmed non-empty, **DB-only, НЕ логируется** — как D-60 props), `app_version`/`platform` (диагностика, не ПД, `IOS`/`ANDROID`), `status` (NEW→SEEN→DONE, **forward-only**, DONE terminal). `POST /feedback` (auth, per-day quota `FEEDBACK_MAX_PER_DAY=10` — паттерн report/upload; НЕ content-модерируется: единственный получатель — модератор). CRM: `GET /admin/feedback` (открытые NEW+SEEN по умолчанию, фильтр kind/status, page/limit) + `POST /admin/feedback/{id}/status` (action-verb, forward-only → 409). Мобилка: вход «Написать нам» в Профиле (UX-gate: рядом с утилитами, не у выхода). **Ретеншн:** DONE-строки пуржатся через `FEEDBACK_RETENTION_DAYS=180` (retention worker) — UGC с ПД, окно как у прочих таблиц. **Gate:** `product-manager` APPROVE (toast + quota + мета + CRM-фильтры) + `business-analyst` REVISE→учтено (forward-only статус, per-day quota вместо hourly, action-verb POST, cut контакт/скриншот, SCREAMING_SNAKE platform, ретеншн-окно). **⚠️ legal-advisor PENDING до реальных юзеров:** privacy.md (D-62) декларирует «каналы отзыва/жалоб — только email + удаление аккаунта»; форма добавляет новую in-app цель обработки → перед выходом за альфа-когорту нужен legal-pass (маппинг на цель обработки + правка «email-only» формулировки). Альфа стартует с задокументированным риском (owner risk-posture, [[owner-legal-risk-posture]]).

### D-73 — Telegram-фолбэк доставки кода входа (owner-directed, 2026-07-27)

Sigma voice «Неудачно» у части операторов (скрин ЛК: MTS, −1.89₽, статус Неудачно) → юзеры не могут войти. **Решение:** резервная доставка ТЕКУЩЕГО кода через Telegram-бот `@swap_app_bot` со сверкой контакта. Флоу: CodeScreen через ~30с → кнопка «Получить код в Telegram» → **Alert-чекпойнт согласия** (трансграничка, до deep-link — pre-auth, ConsentGate недоступен) → `POST /auth/telegram-ticket` (живая code-сессия обязательна, cooldown 30с + кап 5/сутки + per-IP окно) → `t.me/<bot>?start=otp_<ticket>` (TTL 600с = TTL кода) → бот просит `request_contact` → **сверка номера + анти-спуфинг `contact.user_id == from.id`** (форвард чужой карточки = contact-сообщение!) → код текстом, ввод в приложении ВРУЧНУЮ (149-ФЗ: без авто-логина). Burn тикета — атомарный GETDEL на обработке контакта (матч и мисматч), `/start` идемпотентен. Вебхук `/tg/webhook/{path_secret}` + `X-Telegram-Bot-Api-Secret-Token`, всегда 200, дедуп `update_id` (24ч). Связка телефон↔chat_id — **только Valkey TTL≤10мин, не Postgres**; код/телефон/тикет не логируются. Payload-неймспейс `otp_` (D-65 `link_` уживётся в том же вебхуке). Kill-switch: `TELEGRAM_CODE_FALLBACK_ENABLED` (дефолт off) + пустые креды → 503. privacy.md: **Цель 8** + §4.1-абзац про Telegram (редакция 27.07.2026). Аналитика D-60 (без ПД): `tg_ticket_issued/bot_opened/delivered/mismatch/expired/contact_spoofed`; алярм PM: >50% входов через TG = Sigma мертва. **Gates:** PM revise→учтено (копия, TTL=коду, метрики), BA revise→учтено (оба блокера: legal sign-off получен, анти-спуфинг в FR), legal approve-with-conditions (чекпойнт до deep-link, Цель 8, Valkey-only, ручной ввод; Gateway API/RF-SMS — целевое состояние). **Отвергнуто:** «полноценный вход через Telegram» — триггерит SIWA (Guideline 4.8) посреди ресабмита build 21 + смена модели аккаунтов; «слать код без сверки» — оракул перехвата OTP по чужому номеру. **Риск-акцепт владельца (паттерн D-05):** остаточный риск трансграничной обработки через Telegram для альфы (<1000 юзеров) принят owner'ом (запрошен 2026-07-27, подтверждение фиксируется здесь). Спека: docs/architecture/tg-code-fallback-spec.md.

### D-74 — Мониторинг (UptimeRobot) + логи (Loki) (owner-directed, 2026-07-27)

«Мониторинг повешу на uptimerobot — нужен один роут, который проверит бэк, лендинг и админку; логи — локи + роут, который отдаст дамп по периоду». **Решение:** (1) `GET /health/deep` — публичная точка для UptimeRobot: параллельные пробы БД (`SELECT 1`), Valkey (PING), лендинга и админки (внутренние compose-DNS, env-переопределяемо) → 200/503 + JSON чеков; кэш результата 20с в Valkey (анти-амплификация публичного эндпоинта), URL проб только из конфига (no SSRF). (2) Loki 3.4 + Promtail в prod-compose: promtail читает docker-логи всех сервисов (docker.sock ro, лейбл `service`), Loki — файловое хранилище, ретеншн 720h, **наружу не экспонирован** (только docker-сеть). (3) `GET /admin/logs/dump?service&frm&to` за `ModeratorUser`: постраничный `query_range` (5000/стр, forward, слияние стримов по ts), StreamingResponse-attachment, кап 100k строк, allowlist сервисов (ввод не попадает в LogQL), `loki_ready` до старта стрима (иначе 502 не отдать). Grafana сознательно НЕ ставим (альфа: дамп + UptimeRobot закрывают потребность). **Лицензия (license-уведомление):** Loki/Promtail AGPL-3.0 — запускаем немодифицированными как отдельные сетевые сервисы, не линкуемся и не распространяем → обязательств AGPL не возникает; ревизит при коммерческом масштабировании. ПД: инвариант «код/телефон/текст юзера не логируются» действует; дамп-канал всё равно только модераторский; ретеншн 30д. Гайд: docs/operations/monitoring.md.

### D-75 — Оферта примерок v1.1: черновик → рабочий документ (owner-directed, 2026-07-30)

«Почему тут заглушка? Запускай субагентов, чтобы дали готовый документ; и не надо пихать оферту в футер — пусть будет там, где происходит покупка». **Решение:** `app/legal/oferta.md` v1.0 (черновик с ЧЕРНОВИК-баннером, 6 разделов) заменён на v1.1 — 11 разделов, баннер снят. Оферта убрана из футера лендинга (`inFooter: false` в `legalDocs.ts`) и живёт на точках покупки — `/pay`, `/pricing`. Прогон: 4 юр-линии (ГК/ЗоЗПП · 152-ФЗ+152.1 ГК · НПД/54-ФЗ/чеки · ЭП/63-ФЗ) + состязательная проверка критичных находок.

**Закрытые дыры (4 критичных, каждая пережила попытку опровержения):** (1) адрес исполнителя «по письменному запросу» — нарушение п. 1–2 ст. 8 + абз. 9 п. 2 ст. 10 ЗоЗПП: информация нужна ДО акцепта, а не по запросу после; санкция по п. 1 ст. 12 ЗоЗПП — возврат ВСЕЙ уплаченной суммы мимо пропорционального расчёта раздела 4. (2) Не был указан срок оказания услуги и момент «услуга оказана» → неприменима ст. 28 при зависании (теперь п. 2.8–2.10: 3 мин типово / 24 ч предел, оказано = результат доступен в учётной записи). (3) П. 5.2 v1.0 («несоответствие ожиданиям не является недостатком») — ничтожное условие по пп. 4 п. 2 ст. 16 ЗоЗПП; заменено на раскрытие потребительских свойств (симуляция, не фото) + прямое сохранение прав по ст. 4 и 29. (4) Возврат с `floor` занижал выплату (10 за 249 ₽ → 240 ₽ при нулевом использовании) и «не более текущего остатка» позволял съесть возврат бесплатными начислениями; теперь округление В ПОЛЬЗУ пользователя, бесплатные единицы в расчёт не входят и тратятся первыми, комиссия платёжного сервиса не удерживается (ст. 32 ЗоЗПП, п. 1 ст. 782 ГК — только документально подтверждённые расходы). Плюс новые разделы: изменение/отзыв оферты (без одностороннего изменения — пп. 1 п. 2 ст. 16), претензии и подсудность (без обязательного досудебного порядка и без ограничения выбора суда — п. 2 ст. 17), форс-мажор, простая ЭП, чеки НПД (в момент расчёта при ЭСП, аннулирование при возврате, сценарий утраты права на НПД).

**Фото пользователя — НЕ биометрия** (owner: «фото юзеру не является биометрией»). Обоснование зафиксировано в п. 6.5: изображение обрабатывается только для формирования результата, личность по нему не устанавливается, шаблоны (векторы) не формируются и не хранятся, поиск/сопоставление не ведётся → ст. 11 152-ФЗ и 572-ФЗ не применяются. Согласуется с трактовкой аватара в privacy.md §33. **Граница:** любая функция, устанавливающая личность по изображению, требует отдельного согласия по ст. 11 — это записано в самом пункте, чтобы не уехало молча.

**Правки текста агентов под реальный код (документ не должен обещать больше, чем делает система):** провайдер называется как в privacy.md/pd-consent («зарубежный провайдер сервиса виртуальной примерки (США)»), а не выдуманным именем; убран пункт «передача начинается не ранее уведомления РКН» (R-09 не подан — писать это в договор = ложное заверение); нет утверждения о подписанном DPA (R-08 не подписан) — вместо него честное «передаём технический признак no-train, хранение на стороне провайдера регулируется его политикой», как во `FashnTryOnProvider` (комментарий в коде: binding control = DPA); сроки хранения приведены к фактическим (`tryon.py` — `delete-after-fetch` в `finally`; результаты образов чистит `account_service`, разовые результаты — по заявлению); дневной кап назван числом (30, `tryon_daily_cap`), а не «отображается в Сервисе» — в UI его нет; канал одноразового кода описан как SMS/звонок **или Telegram** (D-73); ссылка на `/oferta/archive` снята — страницы не существует.

**Адрес для претензий — электронная почта (owner-directed, 2026-08-01).** Адресом для юридически значимых сообщений (ст. 165.1 ГК РФ) назначен `support@swapswap.ru`; почтовый адрес публиковаться не будет и предоставляется по письменному запросу. Подставлено в §1.1 и §11 оферты. В `merchant.ts` поле `address` намеренно оставлено ПУСТЫМ (оно под физический адрес; почта в нём дала бы на /pricing две одинаковые строки подряд) — изменена подпись `addressNote`.

**⚠️ Принятый риск.** Абз. 9 п. 2 ст. 10 и п. 1–2 ст. 8 ЗоЗПП требуют сообщить потребителю адрес продавца ДО акцепта, и электронная почта его не заменяет. При непредоставлении информации ст. 12 ЗоЗПП даёт потребителю право вернуть **всю** уплаченную сумму, минуя пропорциональный расчёт раздела 4 оферты, — то есть в споре наша собственная формула возврата не применится. Риск озвучен владельцу и принят сознательно («понимаю, что речь про физический — пока делаем так»). Пока `BILLING_ENABLED` выключен, он не реализуется; **перед включением кассы вернуться к вопросу.**

**Дата регистрации и регистрирующий орган — сняты (owner-directed, 2026-08-01).** Оба поля убраны из §1.1 и §11, а не оставлены плейсхолдерами: на живой оферте «[ДД.ММ.ГГГГ]» хуже, чем отсутствие строки. Сторона договора при этом определена однозначно — ОГРНИП 322169000159273 идентифицирует предпринимателя сам по себе, ФИО и ИНН на месте. В отличие от адреса, эти два поля закон для оферты не требует: они обычны в блоке реквизитов, но не входят в перечень сведений о продавце по п. 2 ст. 10 ЗоЗПП. Плейсхолдеров в документе не осталось — публикации ничто не блокирует.

### D-76 — Платёжный контур после состязательного аудита (owner-directed, 2026-07-31)

«Мы не проверяли платёжку с пристрастием — надо проверить» → аудит 5 линиями + состязательная
проверка (отчёт: docs/research/payments-audit-2026-07-30.md, 44 находки). Вердикт аудита:
happy-path герметичен (подделать оплату и задвоить зачисление нельзя, цены только серверные,
кошельки не смешиваются, на iOS платежей нет), но **возвращать деньги было нельзя, а потерянный
платёж не подбирал никто**. Все правки ниже — owner-directed «фиксить по списку».

**2.1 CRITICAL — возврат денег не снимал примерки.** `REFUND_CLAWBACK` был объявлен в enum'е и
не писался ни одной строкой; вебхук обрабатывал только `succeeded`/`canceled`. Возврат 890 ₽ в
кабинете оставлял пользователю все 50 примерок, а событие `refund.succeeded` уходило в
`GET /payments/{refund_id}` → 404 → 502 → сутки ретраев. Теперь: маршрутизация по `body.event`,
`GET /refunds/{id}`, `REFUND_CLAWBACK` с ключом `refund:{refund_id}`, накопительные
`Payment.refunded_rub/refunded_credits` (частичных возвратов может быть несколько), статус
`REFUNDED` только при полном возврате. Миграция `a4c91e73b8d2`.

**Лотовый учёт (2.6) — код подогнан под опубликованный договор, а не наоборот.** Оферта п. 4.2
считает возврат от «неиспользованных единиц ЭТОГО пакета», п. 4.5 обещает, что бесплатные
тратятся первыми, а в журнале `SPEND −1` не помнит, из какого начисления списан. `allocate_lots`
проигрывает журнал ПОСЛЕДОВАТЕЛЬНО (списание уходит только в уже существующий лот — иначе бонус,
пришедший после того как пакет потрачен, задним числом «оплачивает» те списания и раздувает
возврат); порядок — бесплатные, затем покупки FIFO; `SPEND_REVERT` возвращает единицу в тот же
лот. Чистая функция → политика возвратов тестируется без БД. **Gate PM approve 2026-07-31**
(LIFO отвергнут как противоречащий опубликованному тексту).

**Перерасход при возврате — вариант А (PM approve).** Полный возврат по частично потраченному
пакету снимает только неиспользованный остаток; баланс в минус не уходит и пользователь не
блокируется. Это ошибка оператора, и платит за неё владелец, а не пользователь. Расхождение
пишется в лог и видно в `refunded_rub` vs `refunded_credits`.

**2.2 HIGH — потерянный вебхук = деньги списаны, примерки нет, навсегда.** Вебхук был
ЕДИНСТВЕННОЙ точкой зачисления, свипа не существовало. Добавлен крон `reconcile_payments`
(каждые 5 минут, общий с вебхуком код `_settle_payment`, идемпотентен по `purchase:{id}`) +
чек `payments` в `/health/deep` (`stuck:N` при PENDING >30 мин). Ветки «платёж не найден» и
«сумма не сошлась» отвечали **200** — ЮKassa считала уведомление доставленным и переставала
ретраить; теперь `WebhookRetry` (503). 200 допустим только когда решение окончательное.
**Следствие для ротации секретов:** менять `BILLING_WEBHOOK_PATH_SECRET` можно ТОЛЬКО вместе с
URL в кабинете — иначе платежи между двумя действиями зависают (их подберёт крон, но с задержкой).

**2.3/2.5/2.9 — компенсации списаний.** `/tryon`: компенсируется весь пост-спенд-путь, а не
только вызов провайдера (падение на заливке результата уносило оплаченную примерку — прямое
нарушение п. 2.7 и 2.9 оферты); `BaseException`, потому что `CancelledError` наследуется не от
`Exception`. Примерка образа: компенсация вынесена в `process_look_tryon` и срабатывает на любом
падении вне цикла шагов, задача завершается штатно (ретрай ARQ всё равно обречён — фото тела
удалено), WS-события обёрнуты так, чтобы моргнувший Valkey не убивал оплаченную цепочку. Возврат
бесплатной квоты стал идемпотентным (`Look.tryon_charge_refunded`) — ретрай возвращал её дважды.

**2.4 — результат одиночной примерки теперь хранится** (`tryon_results` + `GET /tryon/results`,
миграция `b7d2f61c084e`). Раньше жил только в presigned-ссылке ответа: не доехал ответ или
протухла ссылка → единица списана, картинка недостижима. Удаляется вместе с учётной записью
(оферта п. 6.8). **2.10** — дневной кап инкрементится после дешёвых валидаций (404/422 сжигали
слот). **2.11** — валюта платежа сверяется явно (890 USD ≠ 890 ₽).

**2.7 — `POST /admin/billing/adjust`** (`ADMIN_ADJUST`, идемпотентность по номеру обращения).
Без неё п. 5.2 оферты («дефектный результат → единица восстанавливается») исполнялся INSERT'ом
в боевую БД руками: `revert_spend` привязан к ключу, живущему только внутри HTTP-запроса.

**2.8 — токен бота уходил в логи** (httpx на INFO печатает полный URL, Telegram носит токен в
пути; логи отдаются через `/admin/logs/dump`). Закрыто фильтром маскировки в `logging_setup`,
список секретов строится по имени поля в конфиге. Ротация токена всё равно нужна — он уже в
исторических логах.

**Тесты:** 40 новых кейсов (`test_billing_refunds.py`, `test_tryon_compensation.py`,
`test_log_redaction.py` + дополнения в `test_look_tryon.py`/`test_ops.py`), включая чистые
юнит-тесты политики лотов. Прогон: `./scripts/preflight.sh` (HARD RULE #4).

### D-80 — Фото в чате сделки (owner-directed, 2026-08-01)

> Нумерация: D-77 (капча Яндекса) и D-78 (заявка на вывоз) живут в коде, но записей в этом
> реестре не имеют; D-79 зарезервирован под служебный аккаунт вывоза
> (`docs/research/pickup-service-account-gates-2026-07-31.md`). Реестр отстаёт от кода —
> при следующем решении проверять занятые ID **по коду**, а не по заголовкам этого файла.

«Юзеры в чате должны иметь возможность обмена фотографиями» + два owner-решения на входе:
**без премодерации** (защита — жалоба и блокировка) и **доступ модератора к чату из админки**.
Прогон гейтов: PM `APPROVE_WITH_CHANGES` · BA `APPROVE_WITH_SPEC` · UX `APPROVE_WITH_CHANGES` ·
legal `GO_WITH_CONDITIONS`. Ни один не завернул, но каждый добавил условий, и скоуп вырос с
«кнопка фото» до «кнопка фото + три дыры, которые она вскрывает».

**Зачем это на самом деле (PM).** На ликвидность 72ч при 50–100 юзерах фото не подвинет: до
`AGREED` доходят единицы сделок в неделю. Настоящая ставка — **удержание разговора на
платформе**: чат без картинок в 2026-м это причина №1 уйти в мессенджер, а вместе с разговором
уходит транскрипт для разбора спора (D-21/D-59) и возможность применить D-22. Приоритизировать
как защиту уже построенного контура сделки, не как драйвер метрики. Сценарии по убыванию (UX):
бирка/дефект/цвет ДО поездки через район с замороженными баллами (~40%), ориентир у подъезда
(~20% — точка на карте обфусцирована на 400 м, D-43, «третий подъезд с торца» текстом не
объяснить), бесконтактная передача «оставила у двери, вот пакет» (~15%, стратегически главный:
единственный формат, где вещь отдают, вообще не встречаясь).

**Структурный инвариант, на котором стоит вся защита: фото-канал существует ТОЛЬКО внутри
принятой сделки** (`AGREED`/`GIVER_CONFIRMED`/`DISPUTED`). Нет чата из ленты, нет чата из
профиля — прежде чем что-то прислать, человек проходит accept-гейт живого пользователя. Это же
главный ответ Apple на вопрос про фильтрацию. **Не размывать**: любой фото-канал вне `Deal`
отменяет обоснование «без премодерации».

**Автопроверки содержимого фото НЕТ — owner-decided 2026-08-01.** Legal предлагал синхронный
порог-фильтр на аплоаде как единственный способ закрыть Apple 1.2 («filtering objectionable
material **from being posted**»), и владелец сначала согласился, а затем отменил, разобрав
аргумент по существу: **личное сообщение — не публикация**. Приватные мессенджеры (Telegram,
WhatsApp, Signal) живут в App Store без всякой фильтрации изображений; у нас позиция вдобавок
сильнее, чем у мессенджера — случайного мэтчинга нет вообще, чат открывается только после того,
как человек **принял заявку**. Ревьюеру предъявляется связка: жалоба на сообщение, скрытие кадра
до вердикта, блокировка, бан, срок реакции, публичный контакт.

Проверка формата остаётся чисто технической (JPEG/PNG по декодеру, EXIF/GPS-strip, ресайз,
защита от decompression bomb) — как у любого другого фото в продукте.

**Что при этом снято, честно.** Условие 3 legal-гейта не исполнено: риск реджекта по Apple 1.2
из «обычного риска ревью» возвращается в «открытый». Требования закона это не нарушает —
обязанности премодерировать UGC в РФ нет. Первый инцидент теперь перехватывается только
постфактум; блюр на первом кадре означает, что он не прилетит во весь экран внезапно.

**Работа license-гейта не выброшена, а припаркована.** Если решение вернётся (подача в App Store,
инцидент, требование ревьюера): `Marqo/nsfw-image-detection-384` @ ревизия
`0c26ec22111b83f106d72a55f611ec35962bcb65`, **Apache-2.0 и на код, и на веса** (база — ViT augreg
Google Research через timm, тоже Apache-2.0), ViT-Tiny 22 МБ, 150–400 мс на CPU, +150–250 МБ RSS.
Запрещены: **NudeNet** (AGPL-3.0 включая веса — сетевой копилефт требует раскрыть исходники
сервиса, хуже SSPL из D-16; плюс это детектор частей тела, а не классификатор),
**safety-checker CompVis** (OpenRAIL-M — use-based ограничения надо протаскивать вниз в наш ToS),
**DINOv3** (кастомная лицензия Meta с обязательной плашкой и trade-control), **GantMan**
(выделенный класс «sexy», куда по определению падают бельё и купальники — наш контент).
Калибровка порога — на нашем же корпусе `ACTIVE`-фото вещей (истинно-отрицательные по
построению, распределение наше), цель FPR ≤ 0.1%, порог ≥ 0.90; позитивный корпус **не собирать**
(скачивание порноматериалов российским ИП — самостоятельный риск по ст. 242 УК). Два тихих
способа сломать: у модели метка NSFW идёт НУЛЕВЫМ индексом, и нормализация 0.5/0.5/0.5, а не
ImageNet — копипаста из `bg_removal.py` испортит скоры без единой ошибки.

**Жалоба на конкретное сообщение — блокер, а не «заодно».** D-63 оставил точку входа в чате в
бэклоге: сегодня путь от полученного фото до жалобы это пять экранов через публичный профиль.
То есть защита, на которой держится «без премодерации», со стороны пользователя не существует.
Решение: `UserReport.source_message_id` (FK `chat_messages`, `ON DELETE SET NULL` — purge
переписки не должен уносить жалобу на человека) + новая причина в `UserReportReason` + вход по
long-press на сообщении. Правило D-63 «никакой авто-эскалации по числу жалоб» сохраняется.

**Что происходит сразу после жалобы — три гейта разошлись, взята версия legal** (самая строгая):
с момента жалобы presigned-ссылка на это фото **не выдаётся ни одному из участников** до
вердикта, но объект остаётся в хранилище и доступен модератору по триггеру. PM предлагал
схлопывать последующие фото, BA возражал против любого авто-скрытия (стирание улики), UX — прятать
только у пожаловавшейся. Версия legal снимает возражение BA целиком: улика цела и видна
модератору, канал травли закрыт. Сделка, холд и рейтинг не трогаются (FR-1.3/1.5 D-63) — иначе
блок становится бесплатным обходом штрафа за отмену. Отправителю не показывается ничего:
«кто на кого пожаловался» не раскрывается ни кодом ошибки, ни копией.

**Показ входящих (UX).** Входящее фото **никогда** не открывается на весь экран само — только
плитка в пузыре, полноэкранный просмотр по явному тапу. Плюс **первое** входящее фото в сделке
приходит свёрнутым под блюром, после раскрытия остальные показываются сразу. Блюрить всё подряд
отвергнуто: цена ложится на главный сценарий (она стоит у подъезда, ей нужно увидеть дверь), а
вязкость гонит людей обратно в мессенджер вместе с транскриптом. Своё отправленное фото
показывается сразу — она выбрала этот кадр сама.

**Иммутабельность: сообщение — да, бинарник — нет.** D-25 запрещает править и удалять сообщения,
и для текста это правильно (append-only транскрипт = нарушитель не заметёт следы). Но
распространить это на файл нельзя: без админского удаления мы физически не исполним ни ст. 21,
ни требование изображённого по ст. 152.1, ни обязанность прекратить оборот запрещёнки. Решение:
модератор удаляет **объект**, строка сообщения и метаданные остаются, на месте фото — отметка
«изображение удалено». Пользователю удаления не даём (иначе отправитель мерзости стирает улику
раньше, чем жертва оформит жалобу).

**Доступ модератора — правомерен, но гейтится.** Основание: ст. 6 ч. 1 п. 5 (разбор спора прямо
предусмотрен договором) + п. 7 (законные интересы). Немотивированный доступ ко всем чатам
провалит проверку минимизации (ст. 5 ч. 5), поэтому фото отдаются модератору **только** при
триггере: `DISPUTED`, открытый пост-спор (D-59) или привязанная к сделке/сообщению жалоба; иначе
403. Каждый факт доступа пишется в журнал (кто/когда/какая сделка/какой объект/по какому
триггеру), хранение 12 месяцев — это ст. 19 ч. 2 + ПП-1119, а не best practice.
**Слабое место, принято как риск альфы:** вход в CRM по shared-password (D-50) уничтожает
персонификацию — журнал покажет «модератор», а не «кто». Приемлемо, пока модератор ровно один
(владелец); при появлении второго — индивидуальные учётки, до этого фичу не масштабировать.

**Ретеншн — дыра, которую эпик открывает, и две, которые он делает дорогими.**

1. `purge_chats` удаляет **строки**, а не объекты S3. С фото это значит: переписка формально
   удалена, а приватные фото подъездов и квартир живут в бакете вечно, и опубликованная Политика
   начинает врать. Порядок операций именно такой: **строки, потом объекты**. Наоборот нельзя —
   упав между шагами, получим транскрипт с битым ключом (у модератора улика превращается в 404),
   и следующий проход этого уже не увидит: строка есть, объекта нет, снаружи неотличимо от нормы.
   Обратная ошибка восстановима подметанием сирот.
2. **Сироты**: put в S3 прошёл, коммит не случился (или `kill -9` между ними). Компенсирующий
   `delete` в `except` этого не переживает → отдельный sweeper по префиксу `chat/` с порогом по
   возрасту, зеркало `purge_orphan_tryon_src`.
3. **Зависший `DISPUTED` не пуржится НИКОГДА** — якорь purge только терминальные статусы, а SLA
   модерации сверху не ограничен. Для текста терпимо, для фото с лицами и интерьером нет →
   абсолютный потолок по возрасту сделки.
**Сроки:** текст — прежние 90 дней после терминального статуса, **фото — 30** (ст. 5 ч. 7: не
дольше, чем требуют цели; доказательная ценность исчерпывается вместе с окном пост-спора 72ч,
держать интимный по природе контент вчетверо дольше нечем оправдать). Отдельным проходом.
**Legal hold:** при открытом споре, пост-споре, жалобе или требовании госоргана автоматическое
удаление приостанавливается (ст. 6 ч. 1 п. 7). При удалении аккаунта фото отправителя уходят
немедленно (как аватар, §6.1а Политики), но legal hold сильнее.

**Ст. 152.1 ГК — экспозиция ниже, чем кажется.** Отправка одному адресату в приватный чат
**не является обнародованием** (п. 43–44 Пост. Пленума ВС РФ № 25): обнародование — это действие,
впервые делающее изображение доступным неопределённому кругу лиц. Это принципиально отличает
эпик от аватара. Ответственность на отправителе; оператор отвечает по логике информационного
посредника — то есть **работающий канал уведомления и есть защита оператора**, а не формальность.

**Owner-решения 2026-08-01:**

- фильтр — сначала «делаем сразу», **затем отменён в тот же день** после разбора аргумента
  «личное сообщение — не публикация» (см. выше). Автопроверки содержимого нет;
- скоуп — **полный**, включая жалобу из чата, ретеншн, tombstone и правки юр-доков;
- `CONSENT_VERSION` — **не бампаем**. Legal просил 1.1 с повторным показом экрана согласий,
  ссылаясь на наше же обещание в `pd-consent.md` §12.2 (повторный показ при смене категорий ПД).
  Владелец отказал. Следствие, которое нужно закрыть: §12.2 приводится в соответствие с тем, что
  мы реально делаем — повторное согласие относится к тому, что обрабатывается **на основании
  согласия**, а фото чата ложатся в Цель 3, где основание договорное (ст. 6 ч. 1 п. 5). Иначе
  документ обещает пользователю действие, которого не происходит;
- **штраф рейтинга при выходе из сделки — переделывается отдельно.** UX вскрыл, что жертва
  харассмента платит рейтингом за выход (единственный способ прекратить общение — отмена, D-22).
  Владелец: «выход из сделки даже через 5 минут — потеря репутации, будем переделывать этот
  функционал отдельно». В этот эпик не входит; до переделки копия **не подталкивает к отмене** —
  предлагает блокировку (она рейтинг не трогает).

**Дефекты, найденные попутно (существуют СЕЙЧАС, эпик их не создаёт):** `POST /deals/{id}/chat`
не лимитирован вообще (долг с закрытия Sprint 5 — вешать на него 8-мегабайтный аплоад нельзя,
это и деньги за хранилище, и способ травли) · доступ модератора к транскрипту не оставляет следа ·
комментарий в `chat_message.py` про «sender CASCADE-deletes with the user» **неверен**: D-33 это
soft-delete, каскад не срабатывает никогда, и построенная на этом утверждении логика удаления
фото дала бы либо сирот, либо потерянные улики · гардероб (D-66) не описан в юр-документах вообще.

**Остаточные риски владельца:** ПД третьих лиц в UGC (ст. 18 ч. 3 требует уведомить субъекта,
чьи данные получены не от него — для приватного чата неисполнимо, исключения в законе нет;
компенсируем гарантией отправителя, минимизацией и каналом удаления) · спецкатегории ст. 10 на
фото (письменного согласия нет и не будет) · ст. 10.1 149-ФЗ ОРИ — **это экспозиция уже
существующего текстового чата**, фото её не создают, но повышают ставку; при уведомлении РКН
немедленно остановить ретеншн-воркеры и идти к юристу · **Apple 1.2 без фильтра — открытый
риск**, принят владельцем на прецеденте приватных мессенджеров; если ревьюер упрётся, ответ
готов (модель выбрана, точка вызова в ручке — до заливки в хранилище) · первый инцидент
перехватывается только постфактум: блюр первого кадра, жалоба в один тап, скрытие до вердикта.

### D-81 — Рейтинг не наказывает за естественную отмену + снятая вещь остаётся в метрике (owner-directed, 2026-08-03)

> Нумерация проверена **по коду** (grep `D-\d+` по backend/mobile/docs): последний занятый — D-80.

Владелец: «отменить необоснованные минусы по рейтингу из-за естественных отмен сделок».
Исходное предложение — кнопка «Договорились» внутри сделки, до неё отмена бесплатна, после
со штрафом. **Кнопку отклонили** (PM: REJECT, UX: NO-GO, BA: REVISE): её невыгодно нажимать
ни одной стороне — набор действий после неё тот же, а бесплатный выход она забирает у обеих;
кто разобрался — не жмёт никогда, кто нажал честно — наказан за добросовестность. Плюс слово
«Договорились» уже занято ярлыком статуса AGREED в шести местах, включая чип на том же экране.

**Что было сломано.** Отмена наказывала дважды, и второе тяжелее в 20 раз. Дискретный штраф
(giver −0.1 / receiver −0.05, D-22) — это 0.2 у человека с 7 отданными вещами и 3 сорвавшимися
сделками; остальное давал ЗНАМЕНАТЕЛЬ: `5.0 × 7/10 − 0.2 = 3.30`, и попадание в `denom` без
попадания в `completed` не восстанавливается никогда. Снятие одного штрафа дало бы 3.50 —
косметика, 94% ущерба сидело в дроби. Вдобавок сорванная сделка засчитывалась ОБЕИМ сторонам:
человек платил рейтингом за поступок контрагента.

**Решение (владелец выбрал из трёх вариантов третий — правило + квота):**
1. Сделка не идёт в знаменатель пользователя, если умерла отменой до всякого физического
   действия И вины его нет: отменил контрагент, либо отменил он сам в пределах квоты.
2. **Квота честных отмен** — `free_cancels_quota=2` за `free_cancels_window_days=30`. Решение
   замораживается в строке (`Deal.rating_exempt`), а не пересчитывается на лету: иначе рейтинг
   менялся бы задним числом от будущих поступков. Сверх квоты — считается полностью и получает
   дискретный штраф, как раньше. Порог нужен потому, что одним знаменателем развилку не решить:
   если своя отмена не считается никогда — сорвавшая 40 сделок держит ★5.0.
3. **Молчание не амнистируется никому** (`cancelled_by IS NULL` на T5/таймаутах): пропасть
   должно быть дороже, чем честно нажать «Отменить».
4. **При снятии вещи вторая сторона не при чём НИКОГДА**, даже после «Я отдала» — иначе прямое
   противоречие уже записанному в D-23 «RELEASE без штрафа, вины получателя нет».
5. Новые поля `Deal.cancelled_by / cancel_reason / rating_exempt` — без них шесть путей отмены
   оставляли в базе НЕОТЛИЧИМЫЕ строки, и предикат не мог отделить честную отмену от ghosting'а.

**Побочно найдено и починено (важнее рейтинга).** `cascade_delete_item` делал
`session.delete(item)`, а 72ч-ликвидность считается как `count(*) FROM items WHERE
activated_at IS NOT NULL` — снятая вещь исчезала из ЗНАМЕНАТЕЛЯ, то есть каждый развалившийся
кейс, закрытый через «убрать вещь», метрику **улучшал**. Введён `ItemStatus.WITHDRAWN`
(строка живёт, из витрин уходит), сделки закрываются штатно с `OWNER_WITHDREW`.
Закрыто попутно: T6 ставил снятой вещи HANDED_OVER (загонял её в ЧИСЛИТЕЛЬ метрики); T5 писал
второй RELEASE по несовпадающему ключу (эмиссия баллов в append-only журнале); ретеншн не
забирал фото и точные `lat/lon` снятых вещей (регресс по 152-ФЗ против прежнего поведения);
`needs_handoff` залипал навсегда.

**Копирайт отмены** разведён по ролям и стадиям (`mobile/src/lib/deal.ts`). Порог мягкости
СОЗНАТЕЛЬНО не назван ни числом, ни стадией — назвать значит научить отменять за минуту до
дедлайна. После «Я отдала» текст остался строгим: там мягкость была бы враньём.

**Разрыв ряда данных.** Вещи, снятые до релиза, удалены физически вместе с `activated_at`.
Ликвидность за весь прошлый период завышена, восстановить нечем. День выката — точка разрыва,
до/после напрямую **не сравнивать**.

**Амендмент к owner-locked D-22 (owner 2026-08-03): `giver_cancel_penalty` 0.1 → 0.0.**
Стимул был перевёрнут: честно нажать «Отменить» стоило хозяйке 0.1, а пропасть на 72 часа —
ноль (T5 штрафует только получательницу), при том что вещь всё это время висела вне ленты и
физически не могла попасть в 72ч-метрику. Ноль — это и есть «уровень молчания» для отдающей
стороны. Сдерживание не пропало: сверх квоты сделка идёт в знаменатель полным весом, а он и
есть основной рычаг. Получательницу не трогали — у неё отмена и молчание уже стоили одинаково
(0.05 против 0.05). Инвариант закреплён тестом `test_honest_cancel_never_costs_more_than_ghosting`.

**Напоминания в AGREED (owner 2026-08-03):** лестница `[24, 60]` часов от `accepted_at`, ОБЕИМ
сторонам и РАЗНЫМИ текстами (T5 бьёт только по получательнице — обещать хозяйке те же
последствия было бы враньём; ей говорим то, что правда её касается: вещь не видна другим).
Ключ дедупа с префиксом `reminder:agreed:` — у обычной лестницы те же timepoint'ы, без
префикса напоминания глушили бы друг друга.

**Остаётся открытым:** число квоты (2/30 дней — подобрано, не выведено).

**Gate:** owner-directed; BA (REVISE→учтено), PM (REJECT кнопки, APPROVE_WITH_CHANGES
альтернативы), UX (NO-GO кнопки, APPROVE WITH CHANGES альтернативы) + 7 состязательных проходов.

---

## Остаётся открытым (владелец продукта)

- **SMS-шлюз (D-11)** — на HOLD до выяснения стоимости подключения; пока `DevSmsProvider` (код над инпутом).
- **Legal по зарубежному AI (D-05/D-37)** — полностью за владельцем («legal история полностью на мне»); RF-резидент-харденинг — не блокер старта. **Owner-actions для try-on (D-37):** R-08 подписанный DPA с fashn.ai (+ Google CDPA через Vertex), R-09 РКН ст.22-amendment до ~1000 юзеров, re-acceptance body-photo trans-border. Альфа стартует с принятым риском R-08/R-09.
- **Точные тексты юр-документов** — за владельцем/юристом; формулировки баллов-не-валюта (D-14) обязательны при появлении реальных пользователей.
- Подтверждение значений D-01/D-02/D-04 после первых ~1k юзеров (тюнинг по телеметрии — стартовые, не финальные).
- **«Быт» (household) как тип вещей (D-41)** — позиционирование включает «гардероб и быт», но household отложен (ломает ликвидность 72ч / модерацию, PM). Добавление = амендмент D-02 (product-manager gate + rejection-копия + Gemini-промпт). Ждёт явного решения владельца.
- **Монетизация примерок (D-55)** — ВКЛЮЧЕНА: магазин ЮKassa заведён, боевые креды и вебхук прописаны, живой платёж прошёл целиком (2026-07-30, подтверждён логами). Остаётся owner'у: чеки НПД в «Мой налог» (срок формирования уточнить у бухгалтера — оферта §3.2 обещает «в момент расчёта» при оплате ЭСП) и три реквизита для оферты v1.1 (см. D-75).

### D-82 — Посадочная /zaberem под платный трафик (owner-directed, 2026-08-05)

Услуга вывоза (D-78) существовала только секцией на главной. Под Яндекс.Директ понадобилась
отдельная точка входа: «мне нужно загнать это в Директ и рекламировать, чтобы наполнить ленту
шмотками». Прогон гейтов — 7 агентов (`pickup-landing-gates`).

**Отдельный маршрут, не домен и не якорь.** Домен отпал: весь юр-контур услуги раздаётся
бэком с swapswap.ru, второй домен = вторая копия юр-текстов, которая разъедется на первой
правке. Якорь на главной отпал: человек из объявления падал бы в середину лендинга про APK,
где фикс-док «Скачать приложение» перехватывает оплаченный клик. На `/zaberem` целевое
действие ровно одно — шапочные «Скачать» и якоря там скрыты (`SiteHeader.focused`).

**Форма — общий компонент** (`PickupRequestForm.vue`), одна на модалку главной и на страницу:
один контракт, один honeypot, один анти-бот-тайминг, одна цель `pickup_request`, на которую
оптимизируется кампания. Копия формы означала бы, что правка на бэке чинит половину входов.

**Решения владельца.** Мощность не ограничиваем («потянем всё, что есть») — мягкого потолка
открытых заявок, который предлагали гейты, на странице нет. Реквизиты исполнителя показываем,
но тихо. Про непринятое пишем «в фонд» БЕЗ имени: имя фонда в рекламе требует его письменного
согласия. Instagram скрыт в футере на этой странице (ссылка на ресурс Meta ломает модерацию
РФ-рекламы) — механика `AD_ROUTES` в `SiteFooter.vue`, на органических страницах ссылка живёт.
**Юр-документы править запрещено**, поэтому страница не ссылается на разделы Политики по
номерам, а формулировка про аккаунт SWAP взята дословно из уже согласованной секции главной.

**Капчу под платный трафик НЕ включаем.** `VITE_SMARTCAPTCHA_CLIENT_KEY` инлайнится в бандл на
сборке: если ключ не попадёт в образ при включённом `CAPTCHA_ENABLED`, флаг «капча не
загрузилась» уйдёт у ВСЕХ, весь трафик уедет в путь с квотой 20/сутки и форма умрёт для живых
людей. Одна забытая переменная = молча сожжённый бюджет. Защита остаётся на honeypot + тайминг
+ дедупе по телефону.

**Квоты по IP придётся ослабить перед кампанией** (env, без правок кода). `PICKUP_IP_PER_DAY=3`
и бурст `1/5мин` рассчитаны на органический ручеёк, а Директ — это мобильный трафик за CGNAT
оператора, где сотни жителей Казани делят один адрес. Дедуп по телефону стоит РАНЬШЕ квот,
поэтому окно тратят только РАЗНЫЕ номера: 20/сутки на IP безопасно, а настоящий потолок ущерба
держит глобальный `PICKUP_GLOBAL_PER_DAY=200`.

**Сигнал владельцу о новой заявке** (`tg_ops_chat_id`, BackgroundTasks после ответа). Без него
оплаченный лид лежит в CRM, пока о нём не вспомнят. В сообщении **нет ни байта
пользовательского текста** — только сгенерированный нами номер обращения и объём из закрытого
enum: Telegram зарубежный, а контакты заявителей живут в РФ-контуре ровно потому, что мы их
туда не отправляем (152-ФЗ). Город сознательно не шлём — это свободный текст публичной формы,
и в него можно вписать адрес. Пустой `TG_OPS_CHAT_ID` → в Telegram не ходим вовсе; упавший
Telegram не стоит заявки.

**Остаётся открытым (владелец знает, решил не трогать).** Политика конфиденциальности не
описывает эту форму: код (`models/pickup_request.py`, `.env.example`) ссылается на §3.11,
которого в документе нет — он кончается на §3.10, готовый текст лежит в
`docs/research/pickup-form-gates-2026-07-31.md`. И `tos.md` («Оператор не является стороной
сделок дарения, не имеет права собственности на вещи») спорит с обещанием страницы выложить
вещи от аккаунта SWAP. На органике это тлело; с рекламой мы покупаем объём.

---

### D-83…D-84 — см. `docs/architecture/kids-layer-spec.md` и `workers/metrika_conversions.py`

Слой SWAP Kids (D-83) и серверные офлайн-конверсии Метрики (D-84) описаны в своих документах;
дублировать сюда не стали, чтобы не расходились.

---

### D-85 — Разбор вердиктов нейронки в админке (owner-directed, 2026-08-06)

**Решение.** Ось ЦЕНЫ закрывается наблюдением на проде, а не постановочным набором. В CRM
появился раздел «Вердикты нейронки» (`GET /admin/moderation/audit`,
`frontend-admin/src/pages/NeuroAuditPage.vue`): фото вещи, назначенные баллы и рассуждение
модели рядом, с фильтрами по ветке, статусу и группе.

**Почему так.** Золотой набор (D-83 фаза 3, 63 кадра на боевом Sonnet 5) закрыл две оси из
трёх: безопасность (запрещёнка 9/9, ни один запрещённый предмет не дошёл до ленты ни разу) и
воронку (конструкторы 10/10, книги 6/6). Третью — цену — он закрыть не мог: у кадров не было
эталонного состояния, сверять было не с чем. Косвенно она выглядит здоровой (модель использует
всю шкалу FAIR→NEW с перекосом в GOOD, то есть в консервативную сторону), но это отсутствие
СИСТЕМНОГО сдвига, а не проверка.

Постановочная съёмка нужных кадров — книга с заломанным корешком, раскраска с рисунками,
пазл с недостачей — стоит времени владельца и всё равно даёт десяток точек. Прод даёт их
непрерывно и на настоящем распределении.

**Что панель НЕ делает.** Не редактирует. Цену задним числом не починить в принципе:
`Item.price_points` — снимок на публикации (D-02), журнал баллов append-only (D-07). Панель
копит основания для правки ПРОМПТА, а не подкручивает отдельные вещи; для ручного решения
уже есть очередь модерации (D-27).

**Что показано и почему именно так.** Цена дана арифметикой — «база 6 × 1.15 (Хорошее) = 7»,
а не готовым числом: разброс множителей NEW↔FAIR ровно двукратный, и по одному результату не
видно, какое звено врёт. Расхождение «человек заявил ↔ модель решила» подсвечено — это самый
дешёвый признак кривой цены. Рассуждение модели — поле `visible_summary` (describe-first,
B-56): собственные слова о том, что видно, зафиксированные ДО того, как её якорит заявленная
категория. Цепочки рассуждений модель не отдаёт, и делать вид, что отдаёт, мы не будем.

**Доступ.** Только `ModeratorUser`: на странице чужие фото и внутренние поля модели.

---

### D-86 — Посевные («сервисные») аккаунты (owner-directed, 2026-08-09)

**Задача.** Владелец забирает вещи на выездном расхламлении и выкладывает их сам. Если всё идёт
с одного профиля, лента выглядит как склад одного человека — а продукт обещает обмен между
людьми. Отсюда несколько профилей, распределённых по городам, и вся работа с ними из CRM.

**Чего схема НЕ решает и решать не должна.** Это не анонимность и не «магазин под видом людей».
Профиль помечен в приложении как сервисный, и снять пометку нельзя — на этом условии
конструкцию пропустили legal- и PM-гейты. Владелец просил спрятать объяснение как можно дальше,
и оно спрятано (ярлык + шторка по тапу), но сам факт остаётся видимым. Разница принципиальная:
мы прячем ПОДРОБНОСТИ, а не ПРИРОДУ профиля.

**Почему не «просто несколько аккаунтов на телефонах».** У посевного профиля нет ни телефона,
ни устройства, ни сессии в приложении: вход в него выдаётся модератором из CRM на час и живёт
ровно один. Аккаунт — объект администрирования, а не вторая жизнь владельца.

**Пометка публична, и это условие, а не украшение.** Она обязана быть видна ДО того, как человек
договорился о встрече — на этом legal-гейт и пропустил конструкцию (ст. 152.1 ГК, правила
магазинов про имперсонацию). Раскрытие, спрятанное в пользовательском соглашении, не защищает
никого.

**Три места.** Публичный профиль, карточка участника сделки (открывается перед личной встречей —
там вопрос «кто именно приедет» не деталь) и строка отдающего в сохранённой вещи. **В самой
ленте пометки нет** — осознанное решение владельца: изначальная идея схемы в том, чтобы не
выглядело, будто всё отдаёт один человек, и чип на каждой карточке колоды сводил бы её на нет.
Следствие, которое надо понимать: пометка попадётся только тому, кто ткнул в профиль, открыл
сохранённое или дошёл до сделки. Флаг `owner_is_seed` на карточке ленты бэк по-прежнему
отдаёт — вернуть чип это одна строка.

**Ярлык, а не абзац.** Объяснение живёт в шторке по тапу: два серых предложения в шапке профиля
никто не читает, зато они отодвигают вещи вниз (owner 2026-08-09). Прячем подробности — не факт.

**Мина, на которой это ломается молча.** Шторка объяснения зовётся ИЗНУТРИ двух других шторок, а
gorhom по умолчанию (`stackBehavior: 'switch'`) закрывает родительскую, открывая новую. На
симуляторе это выглядело так: тап по ярлыку схлопывает карточку собеседника и не показывает
ничего — то есть раскрытия нет, а экран потерян. Лечится `stackBehavior="push"`. Ни типы, ни
линтер, ни preflight этого не видят — только глаза.

**Пометка ЗАМЕЩАЕТ строку доверия.** Первая версия рисовала её рядом, и под именем оказывалось
два meta-блока сразу — «Сервисный профиль SWAP» и «Новый участник». Человеку предлагалось самому
примирить две несовместимые модели того, с кем он имеет дело (нашёл ux-гейт). Рейтинг и счётчик
сделок у профиля платформы не показываем вовсе: копирайт «Будь первой, кто оставит хорошее
впечатление» написан голосом живого новичка и к сервису неприменим.

**Цвет нейтральный.** Зелёный в палитре занят под «отдаю», роза — под «беру». Сервисный профиль
не действие, а свойство собеседника, и чужой семантический цвет занимать не должен.

**Два веса.** Плоская подпись с иконкой — для шапок профиля и карточки контрагента;
заливка-пилюля — только для плотных строк, где рядом и так подписи. Не наоборот: ниже по экрану
идут чипы размера и состояния той же формы, и пометка идентичности, неотличимая от них,
перестаёт читаться как сигнал доверия.

**Выравнивание задаёт родитель.** `alignSelf` внутри компонента перебивал центрированную шапку
профиля — грабли, на которые уже наступали.

**Внутри сессии CRM ходит ОБЫЧНЫМИ ручками приложения** — теми же, что телефон: `POST /items`,
`PATCH /users/me`, `/users/me/avatar`, `/deals/*`, чат сделки. Отдельных «админских» копий нет
намеренно. В `PATCH /users/me` живут склонение имени в падежи и валидация города, в загрузке
аватара — EXIF-strip и ресайз. Вторая копия однажды разъедется, и первым симптомом будет
«Написать Марина» вместо «Марине» на живом экране у реального человека.

**Никаких привилегий по флагу `is_seed`.** Та же суточная квота в 30 загрузок, та же
нейромодерация, тот же двухфазный порядок передачи. Иначе теряется весь смысл схемы, где
поведение обязано совпадать с приложением (BA-гейт): посевной аккаунт должен вести себя как
участник, а не как администратор с чёрного хода.

**Посевной токен намеренно урезан.** Ему закрыты `/admin`, `/auth`, `/billing`, правка согласий и
самоудаление: всё, что означает распоряжение аккаунтом как объектом или чужую зону. Проверка
живёт ВНУТРИ `get_current_user`, а не отдельной зависимостью — через неё проходит каждый
аутентифицированный запрос, и «новый роут забыл повесить гард» тут невозможно по построению.

**Аудит.** Каждое не-GET действие пишет в лог `mod=… seed=… METHOD path`. Без этой строки
действие посевного аккаунта неотличимо от действия живого человека — а объясняться придётся по
конкретному сообщению в чате или конкретной вещи. Токен в лог не попадает никогда.

**Аналитика фильтруется по ВЛАДЕЛЬЦУ, а не по флагу в момент события.** Активность посевных
аккаунтов не должна попадать в продуктовые метрики: иначе ликвидность, воронки и DAU показывают
нашу собственную работу и врут ровно в ту сторону, в которую приятно смотреть.

Очевидный вариант — писать `is_seed` в props события при эмите — отвергнут. События эмитятся из
многих мест: одна забытая точка молча отравляет метрику, и заметить это нельзя, цифра просто чуть
красивее. Задним числом это тоже не работает: у уже записанных событий флага нет.

Выбраны подзапросы на ЧТЕНИИ по `Item.owner_id` и `Deal.giver_id` с `users.is_seed`. Одно место,
работает ретроспективно и переживает появление новых точек эмита: чтобы посевная активность
просочилась в метрику, теперь надо не «забыть флаг», а сознательно снять фильтр. Это осознанное
отступление от совета PM/BA-гейта, который предлагал per-emit props. Умолчание
`include_seed=false` на сводке, таймсериях и воронках; когорта ликвидности получила
`AND u.is_seed = false`.

**Согласия проставляет модератор явным действием.** За посевным аккаунтом нет человека, поэтому
«согласия дал пользователь» было бы выдумкой. В append-only журнал пишется строка с
`platform="admin"`: журнал обязан оставаться полным, а предъявить «кто и когда согласился» по
такому аккаунту иначе просто нечего. `phone_pd=false` — телефона у него нет (поле `phone` держит
синтетический `seed:<слаг>`), и записать обратное значило бы соврать собственному аудиту.
Синтетический телефон заодно гарантирует, что посевной аккаунт не столкнётся с реальным номером
и не получит SMS.

Какие согласия и зачем: `trans_border_consent` гейтит публикацию (фото уезжают внешнему
модератору), `geo_consent` — запись точки. Без них первая же попытка выложить вещь упирается в
422. **Ловушка:** пользователь, помеченный `is_seed` руками в базе мимо сервиса, согласий не
имеет и публиковать не может — выглядит как поломка продукта, а на деле аккаунт заведён не тем
путём. Заводить только ручкой.

**Посевной не может быть модератором** — `CHECK (NOT (is_seed AND is_moderator))` на уровне БД:
две несовместимые роли, и пересечение означало бы, что урезанный токен где-то получит админские
права.

**Доступ к аккаунту живёт ровно ОДИН.** `seed:tok:{user_id}` в Valkey — не денайлист, а
наоборот, «кто сейчас действующий»: новая выдача перезаписывает ключ, и предыдущий токен умирает
в ту же секунду. Денайлист копил бы отозванные `jti` и при этом позволял держать пять
параллельных доступов к одному профилю — а это ровно то, чего быть не должно: два человека,
одновременно пишущие в чат от имени одной «Марины».

**Токен уходит во ФРАГМЕНТЕ адреса**, не в query: фрагмент не отправляется на сервер и не оседает
в логах прокси. Из адресной строки он вычищается сразу, чтобы не утёк копипастом ссылки.

**Сессия открывается ОТДЕЛЬНОЙ вкладкой.** В CRM один токен на весь модуль; подмени его в текущей
вкладке — и следующий клик по «Модерации» уйдёт с посевным bearer'ом. Бэк ответит отказом, но
выглядеть это будет как поломка, а не как защита. Отдельная вкладка — свой JS-рантайм, свой токен
и сам по себе сигнал «это другое место». Свой обработчик 401 там тоже нужен: дефолтный дёргает
`auth.logout()` и чистит `localStorage`, то есть выкинул бы владельца из АДМИНКИ в соседней
вкладке из-за протухшей сессии в этой.

**Час, и таймер тикает.** Обвязка вкладки намеренно не похожа на админку: другой фон целиком, нет
бокового меню (некуда случайно уйти), имя в заголовке вкладки. Не тонкая полоска сверху — за час
однообразных загрузок её перестают видеть. Движущийся таймер цепляет боковое зрение там, где
статичный текст уже не читается, и за пять минут до конца меняет цвет: иначе форма с выбранным
фото умирает молча.

---

### D-87 — Passkey вторым фактором входа в CRM (owner-directed, 2026-08-10)

**Что решено.** Вход в админку остаётся по общему паролю, но при заведённом ключе пароль сам по
себе сессии больше не даёт: `POST /admin/login` отвечает `mfa_required` и коротким
промежуточным токеном, которым можно ровно одно — подтвердить WebAuthn-ключ и получить сессию.

**Чего это НЕ чинит.** Персонального аудита. Ключи висят на одной учётке `ADMIN_USER_ID`, и два
человека со своими ключами в журнале по-прежнему неотличимы (`mod=28` у всех действий). Схема
(FK на `users`) к пер-модераторным учёткам готова, сам вход — нет. Выдавать passkey за решение
этой проблемы нельзя.

**Где стоит гейт и почему именно там.** В `get_moderator` (`api/deps.py`), а не на префиксе
`/admin`. Через эту зависимость ходят `admin.py`, `admin_analytics.py` и `ops.py` с
`GET /admin/logs/dump`, роутер которого лежит ВНЕ admin-префикса. Гейт на пути оставил бы дамп
логов — включая чужие проекты с того же хоста — однофакторным. Тест на это есть.

**Бутстрап и локаут.** При нуле ключей гейт спит даже с включённым `WEBAUTHN_REQUIRED` — иначе
флаг, выставленный раньше регистрации, закрывает админку навсегда, включая ручки, через которые
ключ заводится. Порядок раскатки: выкатить с `false` → завести ДВА ключа → включить. Удалить
последний ключ при включённом флаге нельзя (409): один клик иначе снимает второй фактор целиком.

**Два ключа — не перестраховка.** У ключа есть `backed_up`: синхронизированный (iCloud Keychain,
Google Password Manager) переживает потерю устройства, аппаратный или Windows Hello без синка —
нет. Флаг хранится и показывается в интерфейсе, а один-единственный ключ подсвечен как риск.

**Домен.** RP ID берётся ТОЛЬКО из env, никогда из заголовка `Host` — иначе подменой хоста ключ
выпускается на чужой домен. Ставится самый узкий домен CRM: `swapswap.ru` сделал бы ключ
валидным и для лендинга, и для любого будущего поддомена. Следствие, о котором легко забыть:
ключи дева и прода — разные, локальная проверка про прод ничего не доказывает. Прод-гард в
`config.py` ловит `rp_id=localhost`, http-origin и рассогласование origin↔rp_id на старте, потому
что в браузере обе эти ошибки выглядят как немой `SecurityError` без текста.

**Мелочи, на которых это ломается молча.** Челлендж читается через `GETDEL` (иначе перехваченный
ответ аутентификатора валиден весь TTL) и лежит в base64url, а не сырыми байтами — общий
Valkey-клиент декодирует ответы как UTF-8, и 32 случайных байта падают на чтении. Правило
«новый счётчик ≤ сохранённого = клон» применяется ТОЛЬКО когда оба больше нуля: у
синхронизированных passkey счётчик всегда 0, и жёсткая проверка отказывала бы на втором входе.
Промежуточный токен живёт в памяти вкладки, не в localStorage, и гасится по `jti` после успеха.

**Библиотеки** (лицензионный гейт): `webauthn` 3.0.0 (BSD-3) на бэке,
`@simplewebauthn/browser` 13.3.0 (MIT) в CRM. `attestation=none` — не ходим в FIDO MDS наружу.

---

### D-88 — Служебные уведомления оператора в Telegram (owner-directed, 2026-08-10)

**Зачем.** Дыру открыл сам D-86: у посевного аккаунта нет ни устройства, ни WS-сокета, поэтому
заявка «хочу забрать» видна только пока открыта вкладка CRM. Окно на ответ — 6 часов (T1c),
после чего сделка авто-отменяется, и живой человек получает «нажала и ничего».

**Кому можно слать.** Владелец просил пикер по существующим пользователям, чтобы добавить себя.
Сделан пикер с поиском по имени и телефону среди тех, кто привязал бота, — но **добавить можно
только модератора**, и не-модератор в списке виден с объяснением, а не спрятан.

Причина не техническая. Человек привязывал бота под СВОИ коды входа и свои сделки (Цель 9
согласия). Служебный поток об активности платформы — другая цель обработки, а вдобавок в этом
потоке живут ПД третьих лиц, у которых согласия на раскрытие постороннему нет вообще. Оператор,
пишущий сам себе, — другой случай: передачи третьему лицу нет. Модератор — лицо, допущенное к
обработке, и для него это служебная переписка. Хочешь подключить помощника — сделай его
модератором; это осознанный жест, а не строка в форме.

**Что уходит наружу.** Только факт события: тип, наше название вещи, имя нашего же посевного
профиля, номер сделки и дедлайн. Никогда — имя, телефон, рейтинг, район контрагента и текст
переписки. Города нет даже в заявке на вывоз: это свободный текст публичной формы, туда физически
можно вписать адрес (правило из D-78, и оно чуть не потерялось при переезде — поймал тест).
Инвариант закреплён тестом на белый список полей, а не только комментарием.

**Цель следует за человеком, не за чатом.** Для `kind=MODERATOR` храним `user_id`, а chat_id
резолвим в момент отправки. Иначе сработает правило «последний привязавшийся забирает чат»
(D-65), и сохранённый chat_id однажды молча доставится другому человеку. Роль и согласие
перечитываются на КАЖДОЙ отправке: снятый `is_moderator` или снятая галка гасят цель немедленно.

**Один транспорт.** Заявки на вывоз (D-78) переведены на тот же фанаут в этом же изменении. Два
параллельных канала для одного и того же гарантированно разъезжаются: часть сигналов уходила бы
в env-чат, часть в таблицу, и при смене оператора половина терялась бы молча. `TG_OPS_CHAT_ID`
остаётся фолбэком, когда включённых целей нет, — поведение до D-88 сохраняется дословно.

**Рубильник `SEED_NOTIFY_ENABLED` гасит только НОВЫЕ сигналы по посевным аккаунтам.** Заявки на
вывоз ходят всегда: выключенная по умолчанию настройка не должна молча отключать канал, который
уже работает в проде.

**Недоставка видна.** Ошибка пишется в цель и показывается в CRM красной плашкой. Молчащий канал
иначе читается как «событий не было» — и владелец перестаёт открывать админку ровно тогда, когда
уведомления перестали доходить. Кнопка «Отправить тест» обязательна по той же причине: без неё
первую проверку канала делает боевая заявка.

**Чего в v1 НЕТ (сознательно).** Батчинга по вещи и тихих часов. Вместо батчинга — дедуп по
событию (сутки) и по сделке+часу для чата, плюс потолок сообщений на цель в минуту. Тихие часы
не заводили специально: главное событие — заявка с шестичасовым окном, и ночная блокировка
убивала бы ровно то, ради чего канал сделан. Вернуться к обоим стоит, когда посевных аккаунтов
станет больше горстки.

**Граница на будущее.** Следующий естественный запрос — «покажи в боте, кто именно хочет
забрать, чтобы решать прямо в телеге». Это момент, когда сообщение перестаёт быть обезличенным,
а Telegram остаётся зарубежным. Ответ всегда «в CRM».

### D-89 — Баннер «сердечко ≠ заявка» вместо блокирующего тура (gates, 2026-08-12)

**Проблема.** За 3 дня рекламы: 39 свайпов «беру» → 1 заявка «Хочу забрать» (2.6%). Люди
считают свайп вправо заявкой и ждут — а сердечко после пивота D-18 ничего не бронирует.
Онбординг-слайд про двухшаговость есть, но upfront-обучение до момента действия не доживает.

**Владелец предложил** блокирующий пошаговый coach-mark тур через экраны на первом свайпе
вправо. **Все четыре гейта (PM, UX, BA, CSM) завернули механику** (хрупкий cross-screen
spotlight, рвётся на прерываниях сессии, режет скан-режим свайпов) и одобрили цель; владелец
принял ревизию.

**Решение (shipped).** Неблокирующая floating-карточка над декой в полосе тоста (от верха
экрана + insets.top, поверх шапки): «В избранном, но пока не твоя» + CTA «Открыть избранное».
Триггер — первый УСПЕШНЫЙ свайп вправо (ack сервера, не жест: оптимистичный офлайн-свайп сжёг
бы показ). Уходит через 8с / по крестику / по CTA. Показ — один раз в жизни.

**Флаг — server-side** (`User.favorite_hint_seen_at`, поле `favorite_hint_seen` в `/users/me`,
идемпотентный `POST /users/me/favorite-hint-seen`), НЕ AsyncStorage: «once ever» переживает
переустановку/второе устройство, прецедент бага per-install флага — store/onboarding.ts.
Ставится в момент ПОКАЗА, не закрытия (убитое на баннере приложение не перезапускает
обучение). Backfill миграции b7d4e2f8a913: у кого была заявка ПОЛУЧАТЕЛЕМ
(`deals.receiver_id`) — «видел»; giver-only — нет (сторону заявки не проходил). Старые юзеры
без заявок получают баннер на следующем свайпе вправо. Клиент трактует отсутствие поля как
«видел» (fail-safe при рассинхроне релизов). Аналитика — server-emit `favorite_hint_shown`
на реальный флип (без нового client:*-типа, D-60 allowlist не трогаем).

**Метрика фикса:** конверсия избранное→заявка (`swipe_right` → `deal_requested` по дням,
до/после релиза). **Незакрытый хвост из тех же гейтов:** accept-сторона — единственная заявка
не была принята владельцем вещи; починка видимости заявок для отдающих (сид-аккаунты) — выше
по воронке, чем любое обучение получателя.

### D-90 — Своё избранное уходит из ленты (owner-directed, 2026-08-13)

**Было.** Лента исключала только свайпнутое влево; избранное оставалось в колоде — в коде это
стояло как «favorites stay visible by design (D-18)». Владелец поймал на проде: сохранил вещь,
перезапустил приложение, вещь снова первой в ленте.

**Разбор.** D-18 говорит «вещь остаётся в ленте **у всех** (можно удалить)» про ДРУГИХ
смотрящих: лайк ничего не резервирует, вещь обязана оставаться доступной остальным. При
реализации это распространили и на самого сохранившего. Плюс всплыл побочный эффект: лайкнутую
вещь можно было свайпнуть влево — она получала `SwipeLeft` и пропадала из ленты, оставаясь при
этом в избранном. Два противоречащих состояния на одну вещь.

**Решение (owner).** В `base_where` ленты добавлено `~saved` — вещи, лежащие в избранном у
смотрящего, из его ленты исключаются (у остальных остаются). Условие применяется ко всем веткам
запроса: ранжированной, explore и подсчёту свежего остатка для FAIR-блендинга. Удаление из
избранного и undo свайпа стирают запись `Favorite`, поэтому вещь штатно возвращается в ленту.

**Мотив владельца:** «иначе лента постоянно одинаковая». На альфе вещей в городе десятки, и
сохранённые занимали слоты колоды повторно.

**PM-гейт: approve с оговорками.** Главная: правка убирает симптом, но корень — дефицит
контента, и после неё колода становится физически короче. Что смотреть в аналитике: рост
`client:deck_exhausted` (ожидаем — колода без повторов короче), долю правых свайпов на сессию,
отношение удалений из избранного к добавлениям (резкий рост = людям не хватает повторного
показа). Если исчерпание колоды упрётся в единицы вещей — возвращаться не к старому поведению,
а к компромиссу: показывать сохранённое в хвосте колоды, когда свежее кончилось.

Отложено в бэклог из того же гейта: пометка «уже видел» в «Избранном» и явное предупреждение
при свайпе влево по сохранённой вещи.

---

### D-91 — Точка передачи правится ПОСЛЕ публикации (owner-directed, 2026-08-14)

**Было.** `POST /items` принимал пин (`pin_lat`/`pin_lon`, B-55) только в момент публикации.
Ни `resubmit`, ни какая-либо другая ручка точку не меняли. При этом посевной аккаунт (D-86)
заводится с гео-фолбэком по городу, и в `seed_service.create` прямо стоял комментарий «точку
владелец ставит потом сам» — механизма для этого не существовало. Посевные вещи висели в ленте
с координатами всего города, а форма публикации в CRM пин вообще не отправляла.

**Решение (owner: «в админку в страницу посевного аккаунта срочно нужно добавить редактирование
шмотки в части добавления адреса — пока без карты, пусть просто вставка координат»).**

- Новая ручка `PATCH /items/{id}/geo` с телом `{lat, lon}`. `null, null` = снять точку.
- **Валидация переиспользуется целиком** — тот же `_validate_pin`, что и на публикации: обе
  координаты или ни одной, согласие на обработку гео, точка обязана попасть в свой город. Второй
  копии правил нет намеренно: разъехавшись, они дали бы «при публикации нельзя, а правкой можно».
- **Чужая вещь → 404, не 403** (перебором id нельзя подтвердить, что вещь существует).
- **Заблокировано в `PENDING_ACCEPTANCE` / `RESERVED` / `HANDED_OVER` / `WITHDRAWN`** → 409
  `geo_locked`. По забронированной вещи уже есть договорённость с живым человеком, и молчаливый
  перенос места встречи увёл бы его по старому адресу; менять его надо в чате сделки, где вторая
  сторона это увидит.
- **Снятие точки затирает координаты**, возвращая грубые координаты владельца, а не просто
  сбрасывает `geo_pinned`. Иначе круг пропадает с карточки, а точный адрес остаётся лежать в
  строке — ПД, которые больше никто не показывает и никто уже не удалит осознанно.
- `district` не трогается: он приходит от владельца, а пин по правилу «свой город» и так лежит
  в его городе — вещь не может уехать в чужую ленту.

**CRM (D-86, `SeedItemsTab.vue`).** Поле «Адрес (координаты)» в форме публикации + правка строкой
под вещью в таблице. Одна строка вида `55.7601, 37.6210` — ровно то, что отдаёт «скопировать
координаты» в Яндекс.Картах; разделитель запятая или пробел. Десятичная запятая НЕ поддерживается
намеренно: `55,76 37,62` неотличимо от `55.76, 37.62`, и угадывание означало бы молча поставить
вещь не туда. Адрес **сохраняется между отправками партии** — вещи заливают из одного места
хранения. Разбор идёт на каждый ввод, и недописанные координаты блокируют кнопку: сервер вернул
бы 422 уже ПОСЛЕ заливки фото, то есть партия сжигала бы суточную квоту на ошибке в одной строке.

**Координаты не показываются обратно даже владельцу** — в `ItemRead` их нет вообще (B-55), наружу
выходит только смещённый круг. Поэтому в CRM видно «Адрес задан» или «Задать адрес», поле правки
всегда открывается пустым, а новая пара перезаписывает старую целиком.

**Требование legal-гейта посевных аккаунтов вынесено в саму форму**, а не оставлено в документе:
точка обязана быть реальным местом хранения вещи, имитация районов случайными координатами
запрещена — по ней поедет живой человек.

**Тесты:** `tests/test_items_geo_pin.py` — постановка точки на опубликованной вещи (район не
поехал), снятие с затиранием координат, 404 на чужой вещи, 409 при живой сделке, и отдельный тест
на то, что правка не стала обходным путём вокруг трёх правил публикации.

**Не сделано:** карта в CRM (owner: «пока без карты»); правка адреса с телефона — ручка есть,
мобильный UI под неё не строился.

---

### D-92 — Гардероб остаётся в профиле; переезд в навбар — по метрике, на место «Отдать» (owner-directed, 2026-08-14)

**Контекст.** Ресёрч по возвращающим механикам гардероба ([wardrobe-core.md](architecture/wardrobe-core.md))
упёрся в вопрос §4.1: ежедневный триггер («образ дня», «надела сегодня») физически не срабатывает из
экрана, до которого три тапа вглубь профиля, а D-66 сознательно отказался от пятого таба. Пять гейтов
замкнули круг: `product-manager` — таба не давать без данных; `impeccable` — данных не будет без
ежедневного содержимого, а содержимое бессмысленно строить без таба.

**Решение (owner):** «пока оставляем там где он есть, если вес гардероба получится хорош то вынесем
его в навбар вместо кнопки отдать и уже будем думать куда деть кнопку отдать».

- Гардероб **остаётся строкой в Профиле** (D-66 в силе, пятого таба нет).
- Переезд в нижнюю панель — **не добавлением пятого таба, а заменой** кнопки «Отдать». Судьба самой
  кнопки решается тогда же, отдельно.
- Условие переезда — «наберёт вес», меряется по факту, а не постулируется.

**Следствия, принятые вместе с решением:**

1. **§3.3 «образ дня» отложен.** Честная развилка `impeccable`: строить ежедневную поверхность там,
   куда ежедневно не заходят, значит потратить самую дорогую разработку на механику, которая не может
   сработать. Спека сохранена в §3.3 на случай переезда.
2. **§3.2 журнал носки лишается однотапового входа.** Гейты держали его на «полосе Сегодня», которая
   отпадает вместе с §3.3. Остаётся строка в `WardrobeItemSheet` — два тапа, ровно та цена, которую
   §5 п.6 ядра запрещает (у Stylebook она подпёрта вечерним напоминанием, а пушей у нас нет, D-10).
   **До сборки §3.2 нужен отдельный проход `ux-researcher` + `impeccable` по этому вопросу.**
3. **Сначала строится обещанный D-66 коачмарк.** Проверено грепом: не построен вообще, ноль вхождений
   по `mobile/src`. То есть обнаружимость входа сейчас **хуже** той, на которой D-66 отказывался от
   таба. Мерить «вес» гардероба, не построив вход, — мерить не интерес, а ненайденную дверь.

**Как меряем «вес» (инструменты существуют, строить нечего).** `client:screen_view` уже принимает
`Wardrobe`, `Looks`, `LookComposer` (`services/analytics.py`, `CLIENT_SCREENS`). Плюс один SQL по
`wardrobe_items` на наполненность шкафов. Замер снимается **после** коачмарка и после §3.1 (дешёвое
заведение вещей), не раньше: на пустых шкафах он измерит отсутствие контента, а не отсутствие интереса.

**Что переезд потребует отдельно (не сейчас).** «Отдать» — это сторона предложения главной метрики
MVP (процент вещей, нашедших хозяина за 72 часа). Замена её в навбаре на retention-фичу меняет баланс
главной петли, поэтому переезд идёт через `product-manager` + `ux-researcher`, а не как вёрстка.
Жёсткое ограничение к тому моменту: публикация вещи обязана остаться **в один тап от ленты** — куда бы
кнопка ни переехала.

**Не решено сейчас:** порог «веса», при котором переезд запускается. Числа нет ни у кого; гейты
единогласно потребовали вычитать его SQL-ом после работы §3.1, а не постулировать.

**⚠️ Амендировано владельцем 2026-08-14, в тот же день.** Владелец развернул решение: «давай пойдём
с другой стороны, давай придумаем куда засунуть кнопку отдать а в навбар засунем гардероб». То есть
не «сначала замер, потом переезд», а сначала освободить место в навигации.

**Зафиксированная раскладка бара (owner, дословно «ну мне вот так понравилось»):**

```
Лента · Избранное · [＋] · Гардероб · Профиль
```

Четыре назначения плюс одно ДЕЙСТВИЕ: «Отдать» перестаёт быть табом и становится приподнятой над
баром зелёной кнопкой. Реализация — кастомный `tabBar`.

**Почему именно так, а не иначе.** Отсекались варианты, уносящие «Отдать» на ленту (FAB, кнопка в
шапке): сегодня публикация доступна в один тап с ЛЮБОГО таба, а это сторона предложения главной
метрики. FAB на ленте сделал бы её двухтаповой из «Избранного» и «Профиля», плюс встал бы в зону
drag-жестов деки; `headerRight` ленты занят триггером фильтров. Оставались пять слотов в баре: либо
пять честных табов, либо четыре назначения плюс действие. Второе заодно снимает притворство B-12
(«Отдать» это действие, открывающее форму, а не место) и костыль с ручной покраской иконки и лейбла
в обход `tabBarActiveTintColor`.

**Следствия, которые снимают часть ограничений исходного D-92:** у гардероба появляется свой таб,
значит §3.3 «образ дня» и однотаповая отметка носки §3.2 снова в игре — развилка `impeccable`
«нет таба → не строим ежедневную поверхность» разрешилась в пользу таба.

**Техника, проверенная по коду до начала работ:**
- Дырки в баре при `WARDROBE_ENABLED=false` не будет: `Tab.Screen` рендерится условно, бар собирается
  из четырёх слотов.
- Флаг приезжает из `EXPO_PUBLIC_*`, который переинлайнивается на каждом `eas update` → таб гардероба
  зажигается и гасится по OTA, без новой сборки. Покогортного раскатывания на проценты нет и не будет:
  флаг общий на сборку.
- `Wardrobe` сейчас маршрут КОРНЕВОГО стека (drill-in из профиля), а не таб — переезд это перенос
  между навигаторами.
- Дев-гард `VALID_TABS` в `TabNavigator.tsx` пополнить, иначе неизвестный `initialRouteName` из
  `EXPO_PUBLIC_DEV_TAB` роняет навигатор (там же в комментарии).
- «В гардероб» из `FavoriteDetailSheet` меняет природу: был push поверх стека с кнопкой «назад»,
  станет прыжок на таб без возврата.
- Зелёный трогать нельзя: по DESIGN.md `give` это строго семантика «отдаю», гардероб получает
  нейтральную иконку в общей схеме бара.

**Гейты по раскладке (PM + `ux-researcher` + `impeccable`, HARD RULE #1 и #3) — в работе,** вердикты
дописываются сюда. Кастомный `tabBar` руками переписывает логику safe-area и Android edge-to-edge
(B-27/B-23, `Math.max(insets.bottom, 12)`) — это главный технический риск варианта и предмет
дизайн-гейта.

**Вердикты гейтов (2026-08-14): три из трёх APPROVE_WITH_CHANGES, вариант A единогласно.**

Одно расхождение внутри A, и оно поменяло реализацию: PM и `ux-researcher` подразумевали кнопку,
вынесенную НАД баром; `impeccable` вынос снял. Причина техническая, а не вкусовая: **Android не
доставляет касание в часть вью за границами родителя**, поэтому у «парящей» кнопки верхняя треть
была бы мёртвой зоной. Принята версия `impeccable` — единственная, опирающаяся на замеры.

Оттуда же снят и кастомный `tabBar`: слот повышается через `tabBarButton` + `tabBarItemStyle`.
Замена бара целиком означала бы руками воспроизвести пол `Math.max(insets.bottom, 12)` (B-27 под
edge-to-edge B-23), landscape-паддинги, hairline, ripple и роли доступности — регресс-риск ради
одного слота.

⚠️ **Вердикт PM фактчек НЕ выдержал** (`verdict_stands: false`): выбор варианта, отклонение FAB и
шапки держались на «инварианте D-92 п.6 — публикация в один тап ВЕЗДЕ». Такого пункта в D-92 нет.
Вывод (вариант A) устоял, но на другом основании: узкое место метрики 72ч — предложение, а не спрос,
и удорожание публикации с трёх экранов из четырёх бьёт по числителю. Формулировку переписали.

**Реализовано 2026-08-14:**

- `TabParamList` +`Wardrobe`, из `RootStackParamList` убран; `RootNavigator` больше не держит экран
  гардероба (корень таба не может лежать в стеке над табами). `Looks` и `LookComposer` остались
  пушами корневого стека.
- Слот «Отдать» — `GiveTabButton`: залитый круг 36dp `give`, белый глиф `add` 20dp (не `add-circle`,
  иначе круг в круге), подпись тем же зелёным. Вровень с баром, без выноса. Высота бара 54 → 58
  (круг 36 + зазор 2 + строка 13.2 = 51.2 ≤ 52), формула пола не тронута. Нажатие: scale 0.94,
  `dur.d1`, ease-out; под reduce-motion — только прозрачность.
- Роут `Give` остался обычным табом: `navigate('Give')` зовут из ленты по концу колоды
  (demand→supply), модалка оборвала бы сценарий.
- Гаптика: `tick` на кнопке, четыре таба немые. `commit` запрещён — он занят моментом «решение
  приземлилось» (кнопка публикации в конце формы).
- Подписи всех пяти слотов — общий компонент с `numberOfLines={1}` и `maxFontSizeMultiplier={1.2}`:
  на Android при типовом системном масштабе 1.15× «Избранное» рвалось посередине.
- Иконка гардероба `file-tray-stacked` / `-outline` — та же, что стояла строкой в Профиле, символ
  уже выучен. Зелёным не красится: по DESIGN.md зелёный это строго «отдаю».
- **Строка «Гардероб» из Профиля убрана.** Дублировать вход нельзя: тап по строке переключал бы
  весь бар, и это читается как сбой навигации, а не как переход.
- `onBack` снят с `WardrobeScreen` — у корня таба нет «назад».
- `VALID_TABS` пополнен. Уточнение к прошлой записи: неизвестное значение `EXPO_PUBLIC_DEV_TAB`
  навигатор **не роняет**, гард молча откатывает на «Ленту».
- Добавлен `client:tap` с таргетом `upload_start` на кнопке. Таргет лежал в серверном allowlist
  (`services/analytics.py`) и **не эмитился ни одной строкой мобилки** — вход в публикацию до сих
  пор не измерялся вообще.

**Закрыто этим решением:** обещанный D-66 one-time коачмарк входа в гардероб. Он придумывался под
сценарий «фича спрятана строкой в профиле»; постоянно видимый таб задачу снимает. В бэклоге не
держать.

**Осталось за владельцем (глазами, не кодом):**

1. Сверить `file-tray-stacked` против `albums` (Лента) на 24dp вживую — оба «стопка чего-то» и могут
   слиться. Запасной вариант `shirt-outline` занят как глиф вещи в `WardrobeScreen` и `SlotReel`.
2. **Померить бюджетный Android.** `detachInactiveScreens={false}` (обход react-native-screens#3550)
   означает, что пятый экран висит смонтированным постоянно, а гардероб держит до 50 вещей с фото.
   Это измеряется, а не предполагается.
3. Порог «веса» из исходного D-92 после переезда в задуманном виде **не измерим**: `client:screen_view`
   по табу мерит позицию в баре, а не интерес. Если мерить всё-таки нужно — метрика уезжает вглубь
   (вещей заведено, образов собрано).

**Финал итераций по бару (owner, 2026-08-14, вечер).** Простая пятая иконка прожила один показ:
«как будто оно, но всё ещё не очень». Полировочный гейт (impeccable + ux, оба устояли в фактчеке)
нашёл главное: подпись «Отдать» цветом give была БЛЕДНЕЕ серых неактивных (5.64:1 против 5.82) —
главное действие подписано слабее всех; а у глифа `add-circle` диск занимает 0.812em, то есть
прибавка размера доезжала до экрана вполсилы. После примерки референса Venmo владелец зафиксировал
итог:

- **Диск 44dp рисуется руками** (свой View, не глиф): полный диаметр зелёного, контроль пропорции
  плюса (0.461, штрих 20×3), кольцо 3dp цветом полотна бара.
- **Диск живёт ВНЕ навигатора** (абсолют в обёртке над баром) — единственный способ дать вылет без
  мёртвой тач-зоны на Android (касание не доставляется за границы родителя). Слот таба под ним
  пустой, но живой: тап по пустому месту тоже ведёт в форму.
- **«Впадина» без нативных зависимостей**: круг цвета бумаги `color.bg` с центром на кромке бара —
  сверху сливается с экраном (Screen красит фон ровно в bg), снизу читается вырезом; диск парит
  над ней с просветом 4dp. Ноль SVG → едет по OTA.
- **Слово «Отдать» из бара убрано** (owner: зазор между диском и строкой подписей). Слово теперь
  живёт только в CTA конца колоды. Риск понимания «+» новичком принят; замер — `upload_start`.
- **Контекстная анимация (owner)**: на ленте диск ВЫПЛЫВАЕТ над бар (парит над впадиной), на
  остальных табах ЗАПЛЫВАЕТ внутрь и стоит в своём слоте как обычная иконка; впадина гаснет.
  `dur.d2`, ease-out, reduce-motion → мгновенный скачок. Фокус экрана загрузки диск показывает
  углублением give → giveDeep.
- **Нижний отступ бара ужат**: `max(insets.bottom − 10, 8)` вместо `max(insets.bottom, 12)` —
  полный home-indicator-инсет делал бар пузатым; строка иконок остаётся выше зоны индикатора.
- **Из деки убрана средняя кнопка undo «Вернуть»** (owner): центр под карточкой занял диск.
  «Мимо» и «беру» разведены gap 96 на прежние места. Откат «беру» остался естественным путём —
  удаление из избранного (D-90 возвращает вещь в ленту); **свайп влево теперь необратим** —
  осознанная потеря, ручка `reclaimMissed` осталась на бэке без вызовов (кандидат на выпил или
  на возврат другой поверхностью).
- Подпись, вернись она когда-нибудь, красится `giveDeep`, не `give` (правило DESIGN.md: give для
  заливки, giveDeep для текста).

Телеметрия `upload_start` эмитится с диска. Мёртвый токен `shadow.chip` удалён из theme.ts.
Изменения чисто JS-ные — OTA без нативной сборки. Оставшееся из полировочного гейта не в работе:
вес подписи 600 (подписи больше нет), сверка пика пульса D-89 с диском на живом устройстве.

---

### D-93 — Гардероб §3.1: мультивыбор партией + амендмент D-67 для батча (2026-08-14)

**Контекст.** Гейты по ядру гардероба (wardrobe-core.md §8) единогласно поставили §3.1 «дешёвое
заведение вещей» первым — единственное подтверждённое схождение категории (Stylebook: «пять способов
добавить одежду вообще без фотографирования»), при этом у нас мультивыбора не было вовсе:
`AddWardrobeSheet` звал `pickItemPhotos(1)`, а кнопка пустого шкафа «Сфотографировать» открывала
галерею.

**Сделано (батч-контракт §8 п.2):**

- `pickItemPhotos(10)` — до десяти кадров за заход (BATCH_CAP: не лимит шкафа, а размер партии —
  больше = очередь детект-вызовов на минуту с лишним). Один кадр — прежний одиночный флоу.
- Несколько кадров — лёгкий грид-превью в шторке + одна кнопка «Добавить все (N)». После тапа
  шторка закрывается, вещи по одной приземляются на сетку со своей PENDING-церемонией вырезки фона
  — **никакого блокирующего прогресс-экрана**.
- Промах детекта → бакет `OTHER` (иначе вещь без бакета не создаётся), название пустое; правится
  чипом в карточке вещи. Детект с потолком 6с через `Promise.race` — медленный ответ не стопорит
  партию. Сорвавшаяся вещь не роняет партию; итог — тостом «Добавлено N из M».
- Честные лейблы: кнопка пустого шкафа теперь «Добавить вещи», подсказка «Выбери из галереи —
  можно сразу несколько» (камеры в гардеробе нет и не было).
- Тупик пустого «Из понравившегося» доведён до двери: кнопка «Открыть ленту» (раньше совет «сходи
  в ленту» стоял без перехода).

**Амендмент D-67 (пере-решение, потребованное гейтом).** Норма D-67 «детект только на ПЕРВОМ фото
за сессию формы» писалась для формы ленты, где N фото = ОДНА вещь, и второй кадр той же вещи ничего
нового не говорит. В гардеробе каждый кадр партии — **отдельная вещь**, поэтому батч зовёт детект
по каждому кадру: это «первое фото каждой вещи», смысл нормы (анти-абуз: не жечь вызовы на кадры
одной вещи) сохранён. Суточная квота `vision_detect_max_per_day` (60) остаётся серверным потолком —
партия в 10 вещей тратит 10 единиц. Экономика: ~10 Haiku-vision вызовов на полный заход — в рамках
уже принятой D-67-альфа-модели.

**Принятая потеря (альфа):** уход с экрана гардероба посреди партии обрывает хвост (компонент
размонтируется) — уже добавленные вещи остаются, остаток молча не доехал. Починка = вынос очереди
в стор; делать при первом реальном ожоге, не впрок.

**§4.7 тем же заходом:** `FlatList` сетки получил явный контракт виртуализации
(`initialNumToRender 12` / `maxToRenderPerBatch 9` / `windowSize 7` / `removeClippedSubviews` на
Android) и **гейт вход-анимации**: каскад FadeInDown играет один раз на первом наполнении — раньше
он перезапускался на каждой пересозданной виртуализацией ячейке и на каждой смене фильтра.
`getItemLayout` не поставлен осознанно, вопреки букве гейта: шапка списка переменной высоты, и
фиксированные оффсеты дали бы слепые прыжки (причина продублирована комментарием в коде).

### D-94 — Кастомные категории гардероба: 4 базовых + свои «полки» (2026-08-15)

**Продиктовано owner'ом:** в пикере категории вещи — ровно 4 базовых (Верх/Низ/Платья/Обувь), БЕЗ
«Другое»; вместо «Другое» юзер заводит **свою категорию** — из пикера шторки вещи, пикера шторки
добавления и «+ Своя категория» в фильтр-баре; кастомная категория **уходит в Haiku**: детект может
сам положить вещь на подходящую полку, а выбранная юзером учитывается при подборе названия.

**Архитектура.** Полка живёт ПОВЕРХ тонкой группы: `wardrobe_items.group_key` сохраняет
10-групповую модераторскую идентичность (примерка `TRYON_FIT_GROUPS` и слоты образов кормятся ей),
новый nullable FK `custom_category_id` → `wardrobe_custom_categories (user_id, name≤24,
uniq(user_id, lower(name)), cap 8/юзера)`. Видимая категория вещи = полка ?? бакет(группы).
Категория у вещи одна: выбор бакета снимает с полки (PATCH `/group` чистит FK), выбор полки не
трогает группу (PATCH `/custom-category`). Создание идемпотентно (дубль имени → существующая),
rename есть (`PATCH /wardrobe/categories/{id}`, гейт BA: cap без правки — билет в один конец;
UI rename пока не строим), delete вне MVP (FK ondelete SET NULL — вещь упадёт обратно в бакет).

**Детект.** `/vision/detect` (wardrobe-флоу) грузит полки юзера и передаёт провайдеру; имена
проходят NFKC + whitelist (буквы/цифры/пробел/дефис, ≤24) — это анти-инъекция в промпт
(провайдер был «photo-only»); выбор модель отдаёт **enum-ключом** (`custom_key: c<id>`) в
форс-туле, не свободным текстом; невалидный ключ схлопывается в null. `category_hint` (выбранная
полка) — только контекст для названия.

**Сознательные сломы.** (1) `group_key` теперь валидируется на записи (10 групп + OTHER; раньше —
любая строка ≤32). (2) Инвариант «Σ бакетов == total» в фильтр-баре УМЕР: вещь на полке считается
на полке, бирка «Другое» видна только при count>0 («вечная бирка с нулём» и была поводом фичи);
вещи OTHER-бакета без полки живут во «Все» и в бирке «Другое», когда она есть. (3) Тап по
«родному» бакету в пикере вещи НЕ загрубляет тонкую группу (OUTERWEAR остаётся OUTERWEAR под
«Верх» — гейт BA), выбор ДРУГОГО бакета — осознанное перетэгивание. (4) Полка без детекта →
`group_key='OTHER'` (вещь не выпадает из слотов примерки — гейт BA).

**Гейты (2026-08-15):** PM/BA/UX — revise → учтено: enum-матчинг, IDOR-чеки, NFKC-нормализация,
серверный whitelist групп, rename-ручка, collapse-сравнение бакета, «Другое» только при count>0,
`custom_category_id` в Read-контракте. Отклонено с обоснованием: PM-пункт «детект не должен
матчить кастомные» противоречит прямому указанию owner'а; композитный индекс фильтра — не нужен
(фильтрация клиентская); UI rename — отложен до запроса owner'а.

### D-95 — Гардероб = «Комод»: экран ящиков вместо фильтр-бара (2026-08-15)

**Продиктовано owner'ом:** никакого навбара с категориями; инишиал-экран гардероба — сетка ЯЩИКОВ
в ячейках размера плитки вещи: 4 базовых (Верх/Низ/Платья/Обувь) + по ящику на каждую полку D-94 +
ящик «+» (новая полка); тап «открывает» ящик — вещи выезжают вправо и расползаются по гриду.
Рисунок ящика — плейсхолдер (`WardrobeDrawerTile`: surface-фронт с крышкой и ручкой; «+» —
пунктирный) до owner-SVG.

**Реализация.** Локальный `view: 'drawers' | бакет | c<id>` в WardrobeScreen (не навигация — корень
таба), один FlatList с тремя режимами данных (партия → транзитный плоский грид стабов; комод →
ящики; открытый ящик → вещи категории). Строка «‹ Имя · N» на месте бывшего фильтр-бара; Android
hardware back перехвачен BackHandler'ом (открытый ящик → комод, не выход из таба — гейты BA+UX).
Каскад «из ящика» (FadeInLeft со ступенькой) играет на КАЖДОЕ открытие через штамп
openCascadeUntil — отдельно от разового §4.7-замка intro (гейт BA); reduce-motion гасит как всюду.
Пустой ящик тапабелен и открывается в «В этом ящике пока пусто» (зеркало решения про 0-count
бирки); опустевший под юзером ящик НЕ телепортирует назад. «Другое» — ящик только при count>0.
Батч: герой-цифра видима, кот+стабы поверх транзитного грида, reveal — комод каскадом со свежими
счётчиками. `WardrobeFilterChips` с экрана снят (файл оставлен до решения owner'а).

**Зафиксированные alpha-приёмки (из revise-вердиктов гейтов):** (1) обзора «Все» больше нет — прямое
указание owner'а; PM/UX считают потерю общей витрины риском retention-моста «не ношу N дней» —
решение за owner'ом после прогона глазами (вариант компромисса: ящик «Все вещи» первым). (2) Reveal
партии по ящикам-счётчикам вместо каскада реальных вещей — PM/UX предлагали авто-открытие ящика с
новинками; отложено до вердикта owner'а. (3) Вещь, перенесённая в другую категорию из открытого
ящика, исчезает из грида без подсказки «куда» (шторка показывает новую категорию в селекте) —
принято для альфы, кандидат на тост. (4) >12 ящиков при полном капе полок — вертикальный скролл.

**Амендмент D-95 (owner, тот же день): всё на ОДНОМ экране.** Первая реализация переключала вид
(комод ↔ грид категории со строкой «‹ назад») — owner поправил: ящики никуда не уходят. Финал:
открытый ящик раскладывает свои вещи в тот же грид сразу ЗА собой (остальные ящики съезжают ниже),
повторный тап/тап другого ящика закрывает, сам ящик визуально «выдвинут» (утоплен, ручка ниже;
пустой открытый подписан «пусто»). Строки «назад» нет; Android back закрывает открытый ящик.
Плавного сдвига соседних ячеек нет осознанно: reanimated itemLayoutAnimation не работает с
numColumns>1 — каскад FadeInLeft вещей несёт эффект сам.

**Амендмент D-95 №2 (owner, тот же день): настоящая layout-анимация.** «Появиться» мало — вещи
должны ВЫЕЗЖАТЬ из ящика, раздвигая соседние ячейки, и ЗАЕЗЖАТЬ обратно при закрытии. FlatList
заменён на `WardrobeAnimatedGrid` (ScrollView + абсолютная раскладка, ячейки единого размера):
смена позиций соседей — withTiming-переезд, открытие — spawn из позиции ящика со ступенькой,
закрытие — leaving-ячейки доигрывают полёт в ящик и только потом размонтируются, высота грида
анимируется. Виртуализация §4.7 для этого экрана снята осознанно (комод + одна категория =
десятки ячеек, не сотни); замер бюджетного Android — в бэклоге. Замок §4.7 и карты слот-ключей/
локальных кадров переведены из ref в state (refs-линт: чтение в рендере).

**Амендмент D-95 №3 (owner, тот же день): простая анимация списка вместо змейки.** После трёх
итераций тактовой «змейки» (прямой разлёт → фазы → покадровое толкание, артефакты-«призраки» на
закрытии в каждой) owner переформулировал: «это же простая анимация списка — добавление элементов
и удаление». Финал: flex-wrap + reanimated layout-transitions — вещи открытого ящика вставляются
за ним и появляются на своих клетках (ZoomIn со ступенькой), соседние ящики плавно съезжают
(LinearTransition), на закрытии вещи растворяются на месте (FadeOut), соседи съезжаются обратно.
Прерывания безопасны из коробки (transition продолжает с текущей позиции) — замок «комод занят»
снят. Кастомный тактовый грид — в git-истории до 2026-08-15, если змейка вернётся в планы.

**Амендмент D-95 №4 (owner, тот же день): edit mode «как иконки на айфоне».** Лонгтап по ящику →
режим редактирования: открытые задвигаются, ящики уменьшаются (0.92) и покачиваются (reduce-motion
выключает), у КАСТОМНЫХ полок крестик удаления (Alert-подтверждение: «вещи вернутся в основные
ящики»; DELETE /wardrobe/categories/{id}, FK SET NULL), любой ящик таскается пальцем — соседи
разъезжаются вживую (DrawerEditGrid: абсолютная сетка + Pan-жест). Базовые 4 не удаляются (как
системные приложения), «+» в редакторе не участвует. Порядок хранится на сервере НАВСЕГДА
(wardrobe_drawer_prefs, GET/PUT /wardrobe/drawer-order, whitelist-ключи+дедуп+кап 32; миграция
e5b2c7a91d03); клиент мержит: известные ключи по сохранённому порядку, новые в конце. Выход —
«Готово» или Android-back (порядок сохраняется в обоих случаях); партия закрывает редактор.

**Уточнение к амендменту №4 (owner, следом): удаление ящика удаляет и ВСЕ вещи в нём** — вместе с
фото в хранилище (паттерн delete_item; LookItem CASCADE). SET NULL-фолбэк остаётся только страховкой
схемы. Alert переписан честно: «Ящик удалится вместе со всеми вещами в нём. Это не отменить».

**Пост-гейт BA к амендменту №4 (2026-08-16):** кап 32 в set_drawer_order применяется ПОСЛЕ
whitelist+дедупа (до — терялся валидный хвост); первый PUT под pg_advisory_xact_lock (гонка
двойного PUT била в PK → 500); контракт сохранения порядка зафиксирован: PUT один раз на выходе
из редактора («Готово»/back), фейл сети — честный Alert («применится в этой сессии, но не
запомнится»). Крестик удаления — ТОЛЬКО у `c<id>`-полок: базовые 4 и «Другое» не удаляемы.
Рисунок ящика (2026-08-16, owner: «нарисуй нормальный»): слоёные View в языке «Ателье» — корпус
surfaceSunk со щелью, фасад с фрезерованной рамкой и ручкой-скобой (блик + плотная кромка), тень-
щель; открытый — тёмный проём с внутренней тенью, борт лотка, фасад ниже и шире («на зрителя»).
Без react-native-svg осознанно (нативная зависимость сломала бы OTA); owner-SVG позже поедут
через expo-image.

**Амендмент D-95 №5 (owner 2026-08-16): drag-n-drop вещей по ящикам.** Long-press (220мс) по вещи
в открытом ящике поднимает её (lift 1.06), тащится на ЛЮБОЙ ящик — открытый или закрытый; цель
под пальцем подрастает (1.07); дроп = смена категории с той же семантикой, что пикер шторки
(бакет через collapse-guard сохраняет тонкую группу; полка не трогает group_key), optimistic с
откатом. Реализация в WardrobeAnimatedGrid: реестр позиций ячеек (onLayout, чистится от
исчезнувших — иначе призрак «Другое» ловил бы дропы) + measureInWindow для маппинга пальца;
long-press-активация не конфликтует со скроллом и тапом (тап по вещи по-прежнему открывает
шторку). Дроп в свой ящик и на «+» — no-op; в партии драг выключен.

**Амендмент D-95 №6 (owner 2026-08-16): откат к «тап открывает отдельный вид».** Инлайн-раскладка
(вещи вклиниваются в грид комода за своим ящиком, мульти-открытие) снята по слову owner'а: тап по
ящику снова открывает вид с вещами ТОЛЬКО этой категории, над гридом «‹ Имя · N», назад — тап по
ней или Android-back; партия/редактор возвращают на комод. Код инлайн-раскладки ЗАКОМЕНЧЕН на
месте (WardrobeScreen, блок «ИНЛАЙН-РАСКЛАДКА») — вернуть, если механика снова понадобится.
Drag-n-drop вещей (№5) остаётся в гриде, но в раздельных видах целей-ящиков рядом с вещами нет —
механика спит до возвращения инлайна либо до дроп-целей в строке «назад».

**Амендмент D-95 №7 (owner 2026-08-16): перестановка вещей внутри шкафа + копирайт «Шкаф».**
(1) Long-press-драг вещи в открытом шкафу переставляет её по сетке: дроп на ячейку = позиция
(мимо сетки = в конец), соседи съезжаются layout-анимацией; порядок хранится на бэке —
`wardrobe_items.sort_order` (миграция f8c3d1a27b04), `PUT /wardrobe/items-order {ids}` (чужие id
тихо игнорируются), выдача: непереставленные ПЕРВЫМИ по новизне (свежая вещь всплывает наверх
даже в упорядоченном шкафу), затем ручной порядок. (2) Пользовательский копирайт переведён на
метафору шкафа: «Шкаф» вместо «Категория» в пикерах/шторках, «+ Свой шкаф», «Шкаф удалится вместе
со всеми вещами», «Перетащи шкафы как удобно», «В этом шкафу пока пусто». Идея «пикер шкафа в
шторку вещи» снята owner'ом — это и есть пикер категории.

## D-96 — Композер образов: рулетки = шкафы юзера (2026-08-16)

**Owner-directed.** На экране создания образа хардкод-структура (рулетки «Верх», «Низ»/«Платье»
через тумблер, «Обувь», чипы «Аксессуары») заменена на секции ИЗ ШКАФОВ КОМОДА юзера — та же
ментальная модель, что на экране гардероба (D-95): «пусть fashn ai сам разбирается» с категориями.

**Гейты (HARD RULE #1): product-manager + ux-researcher — оба revise → ревизия → оба approve.**
Итоговый дизайн:

1. **Секции**: 4 базовых рулетки фиксированно анатомически (Верх, Низ, Платья, Обувь — пустые
   видимы с «+ Добавить», это каркас образа), затем полки с надеваемыми вещами в юзерском порядке
   комода (пустые скрыты), внизу чипы-мультиселект: полки-аксессуарницы и «Другое» (непустые).
   Шкаф без единой надеваемой вещи рендерится чипами — мультивыбор аксессуаров СОХРАНЁН
   (главный кейс: аксессуары в «Другом»).
2. **Слот вещи — производный**, из group_key нейродетекта (`lib/wardrobe.derivedSlot`): TOPS→TOP,
   OUTERWEAR→OUTERWEAR, BOTTOMS→BOTTOM, DRESSES→DRESS, FOOTWEAR→FOOTWEAR, остальное→ACCESSORY
   (в цепочку не идёт; KIDS — owner-запрет D-57; BAGS кладём как ACCESSORY — открытый слот,
   легаси-BAG эквивалентен при diff'е). API/бэк НЕ менялись: слоты, цепочка, DRESS-валидация,
   экономика примерок (D-55) на месте.
3. **Конфликты — недеструктивный приоритет по свежести** (не сброс): побеждает более свежий выбор;
   проигравшая рулетка приглушается (opacity 0.45, живая) с подписью «Не войдёт — X уже в образе»
   и возвращается в образ, как только победитель снят. Toast — один раз в момент возникновения
   конфликта, дебаунс 350ms после устаканивания рулетки. Сейв шлёт только победителей → серверный
   422 look_dress_conflict недостижим.
4. **Легаси-луки**: вещи, не поместившиеся в single-select рулетку своего шкафа (стопка
   аксессуаров старого формата), — carryover: остаются в луке и на сцене, не удаляются при сейве.
   Watch-item UX-гейта (не блокер): carryover невидим в секциях — «+N» на подписи шкафа отдельным
   тикетом; N-way коллизии одного слота — в QA-чеклист спринта.

**Контекст fashn (ресёрч 2026-08-16):** tryon-max категорию определяет сам (product_image,
параметра category нет) — производный слот нужен только порядку цепочки и откату на v1.6.
Новое у провайдера: Max fast/1k = 1 кредит (мы на balanced = 2 — выбор owner'а за качество посадки,
D-COGS-амендмент остаётся), webhooks (без подписи, поллинг не deprecated), `prompt`-параметр
(стилизация слоёв «open jacket over t-shirt»), `background-remove` за 1 кредит, `GET /v1/credits`
для мониторинга баланса; заголовок X-Fashn-No-Train из доков исчез (no-train теперь дефолт
политики) — слать продолжаем, безвредно. Мульти-garment в один вызов НЕТ — цепочка остаётся.

**Амендмент D-96 (пост-ревью, 2026-08-16).** Адверсарное ревью диффа (3 линзы × 2 скептика,
17 подтверждённых находок с дублями) → фиксы, верифицированы повторным скептиком (все FIXED, новых
багов нет): (1) carryover участвует в конфликт-резолве самыми старыми записями — раньше обходил
его, и сейв ловил серверный 422 look_dress_conflict / молчаливый eviction / вечный dirty;
проигравший carryover честно удаляется сейвом из лука (материализация видимого образа) и после
сейва подрезается локально (не «воскресает»); (2) вещи загруженного лука резолвятся и сейвятся по
их СЕРВЕРНОМУ слоту (restoredSlots) — дрейф group_key после сохранения не делает экран dirty на
открытии и не удаляет нетронутые вещи; мягкие TOP↔OUTERWEAR/BAG↔ACCESSORY-эквивалентности diff'а
убраны (строгое сравнение); (3) SlotReel ремаунтится по голове списка — prepend новой вещи больше
не разъезжает центр рулетки с выбором; (4) клиентский кап аксессуаров 6 (зеркало
wardrobe_max_accessories_per_look, сервер авторитетен) — 422 look_accessories_full посреди батча
недостижим; (5) toast конфликта группирует проигравших по одному блокеру; (6) подпись причины
приглушения — вне затемнённой обёртки, рулетка остаётся интерактивной.

Принятые residual'ы (не блокеры, на QA-чеклист спринта): дрейф надеваемой вещи в чип-шкаф даёт
dirty на маунте с перекладкой слота в ACCESSORY (осознанно — чип-слой не протаскивает надеваемое
мимо резолва); restoredSlots не сбрасывается при re-add в рамках сессии (легаси-слот
самовоспроизводится); сцена рисует max 4 мелких вещи при капе 6 (доревьюшное поведение);
флип полки chips→reel посреди сессии оставляет её чип-выбор невидимым до перезахода; carryover
не имеет собственного UI (гейтовый watch-item «+N» — отдельным тикетом).

## D-97 — Заявки: overcommit-гард на request + отзыв заявки получателем (2026-08-16)

**Owner-репорт: два бага сделок.** (1) «Юзер без баллов может отправить заявку — отказ всплывает
только на принятии»; (2) «нужна отмена „Хочу забрать" до принятия без последствий».
**Гейты: product-manager approve + business-analyst approve** (пять имплементационных условий BA
приняты все, см. ниже).

**Разбор (1).** Жёсткий чек баланса на request уже стоял с 2026-07-01 (B-17) — репро owner'а
это либо непередеплоенный прод, либо вторая дыра: у REQUESTED холда нет (D-19), юзер с балансом
5 мог подать N заявок по 5 — первый accept съедал баллы, остальные заявки умирали
INSUFFICIENT_BALANCE у владельцев. Закрыто overcommit-гардом: на request проверяется
`balance − Σ цен живых REQUESTED-заявок < price` → 422 сразу. Σ СТРОГО по REQUESTED (не
LIVE-статусы — AGREED+ уже вычтены из баланса реальным HOLD'ом, иначе двойной вычет).
`InsufficientPoints` при перерасходе показывает эффективный остаток с хвостом «(N в других
заявках)»; старый формат «Нужно N, у тебя M» при нуле заявок не тронут. `GET /points/balance`
получил поле `committed` (профиль не противоречит тосту; в мобилке — вторая пилюля на карте
баланса). TOCTOU двух параллельных request'ов принят — деньги авторитетно защищает
accept-backstop (INSUFFICIENT_BALANCE), он остаётся.

**Разбор (2) — T1d.** `POST /deals/{id}/withdraw`, `deal_service.withdraw()` — сиблинг
decline(), НЕ ветка cancel() (у того RELEASE + штрафы D-22 — чужая семантика). REQUESTED →
CANCELLED: `cancel_reason=RECEIVER_WITHDRAW` (новое значение enum, миграция a3f8c2d91e06),
журнал пуст, рейтинг цел (accepted_at NULL — вне знаменателя, предикат rating_service), квота
честных отмен не тратится, item → ACTIVE. Идемпотентный CANCELLED-шорткат ДО записи причины
(поздний повтор не переписывает REQUEST_TIMEOUT/GIVER_DECLINE — важно для воронки D-60).
WS `deal:cancelled` ТОЛЬКО владельцу (зеркало decline, не `_broadcast`). Телеметрия:
`deal_cancelled` c props `{by, reason}`; в `_timeout_request` заодно добавлен `reason` — единая
форма REQUESTED-терминалов. Пуш владельцу отложен (D-10, WS достаточно). Анти-грифинг цикла
request→withdraw→request — существующий rate-limit D-04, отдельного лимита нет.
Мобилка: кнопка «Отменить» на строке «Ждём ответа хозяина» (DealRow, receiver+REQUESTED),
Alert-подтверждение, 409-гонка «уже приняли» — честный тост.

Тесты: overcommit (вторая заявка 422 → отзыв → проходит), withdraw (без журнала, вещь в ленте,
IDOR 404, идемпотентность с сохранением чужой причины, 409 после accept), accept-backstop
пересобран на честную просадку журнала (DEBIT), балансовая детализация (10,0,7).

**Амендмент D-97 (пост-ревью, 2026-08-16).** Адверсарное ревью диффа (2 линзы × 2 скептика, 9
подтверждённых) → фиксы: (1) `DealActionView.transitioned` — WS `deal:cancelled` владельцу летит
ТОЛЬКО на реальном переходе; идемпотентный replay по сделке, закрытой другой причиной, больше не
транслирует ложный RECEIVER_WITHDRAW и не даёт бесплатного WS-спама; (2) `withdraw()` переведён
на Item-first порядок локов (QS-L8) — Deal-first давал зеркальный дедлок с `cascade_delete_item`
(«owner снимает вещь» vs «receiver отзывает»); (3) отрицательное «у тебя −4 свободно» при
TOCTOU/DEBIT клампится в 0 (гард считает по сырой арифметике); (4) мобилка: `deal:cancelled`
теперь снимает заявку из очереди accept-карточек (бейдж «Сделки N» не указывал в пустоту), отзыв
бампит ленту (копия обещает «вещь вернётся в ленту») и рефрешит пилюлю committed, заявка из
шторки/избранного тоже рефрешит поинты; (5) a11y: ненавигабельная строка заявки не схлопывает
кнопку «Отменить» в disabled-узел скринридера. Pre-existing (не трогали): decline/_timeout_request
несут ту же лок-форму Deal-first — гонка с cascade там существовала до D-97.

## D-98 — Слоистые образы: платье уживается с верхом и низом (2026-08-16)

**Owner-directed, дословно:** «почему не даёт примерить платье + куртка + юбка? по логике — так
можно одеться (если не юбка, то джинсы хотя бы). думаю стоит разрешить так делать».

**Что отменено.** Правило «DRESS взаимоисключён с TOP+BOTTOM» было **инженерным дефолтом,
принятым без owner'а** (wardrobe.md §4.1, помечено «BA-open, решены без owner») и запрещало
реальные слоистые образы: платье поверх водолазки, платье поверх юбки/джинсов, платье с пальто.
Снято. Единственное структурное правило образа — **одна вещь на одиночный слот** (аксессуары
множественные до капа). БД-констрейнта не было — правило жило одним `if` в сервисе + зеркалом в
клиентском резолвере D-96, миграция не нужна.

**Гейты (HARD RULE #1): product-manager approve + business-analyst approve_with_spec.** Плюс
дизайн-прогон сцены через `impeccable` (HARD RULE #3) — новая слоистая композиция.

1. **Сервер:** убрана валидация `look_dress_conflict` из `look_service.set_item` (код ошибки
   больше не используется).
2. **Порядок цепочки примерки** (`look_tryon._CHAIN_ORDER`): BOTTOM → **TOP** → **DRESS** →
   OUTERWEAR → FOOTWEAR. Раньше DRESS стоял перед TOP, и это было безразлично (слоты исключали
   друг друга); теперь важно: `model_image` шага N — это output шага N-1, платье надетое раньше
   верха оказалось бы ПОД ним. Мобильная копия порядка (`LookComposerScreen.CHAIN_ORDER`) —
   синхронизирована; расхождение = юзеру показали не тот порядок шагов (находка BA-гейта).
3. **Клиент:** из резолвера D-96 убраны ветки «платье блокирует верх/низ». Остался единственный
   конфликт — две вещи на один одиночный слот; копия тоста переписана под него.
4. **Кап цепочки — ОСТАЁТСЯ 3** (PM: поднимать до 4 = +12₽ COGS на лук и +40₽ субсидии на юзера
   для фичи, чья retention-гипотеза ещё не подтверждена; вернуться после замера). Авто-обрезку
   плана отвергли (BA: молча спишет лук за состав, который юзер не выбирал). Вместо этого
   клиент предупреждает ДО тапа: «Примерка берёт до 3 вещей — сними лишнее»; сервер
   по-прежнему авторитетен (422 `look_tryon_too_many`).
5. **Сцена образа** (`LookStage`): раньше при наличии платья верх/низ/верхняя одежда не
   рисовались вовсе — с разрешённой слоистостью это молча прятало бы вещи образа. Композиция
   переделана на слои (спека — через `impeccable`).

**Известный риск, требует живого прогона owner'а (не блокер):** fashn Try-On Max определяет
категорию сам и на шаге DRESS может ЗАМЕНИТЬ торс+ноги целиком, а не «надеть поверх» — тогда
оплаченный кадр покажет только платье, хотя юзер собрал слои. Проверяется одним смоук-прогоном
(как с обувью 2026-07-24); если подтвердится — фиксируем как ограничение в wardrobe.md §4.1.

**Порядок выката (BA):** сначала бэкенд (изменение обратно-совместимо: старый клиент просто не
шлёт такие комбинации), потом OTA. Обратный порядок даст 422 на сохранении.

**Амендмент D-98 №1 (легаси-слот верхней одежды).** Старый композер не знал отдельного слоя
верхней одежды и клал пальто в слот TOP (`one('TOP') ?? one('OUTERWEAR')`). После D-98 верх и
верхняя одежда уживаются, поэтому композер чинит такие вещи на лету: восстановленный слот TOP у
вещи с `group_key=OUTERWEAR` читается как OUTERWEAR. Без этого легаси-пальто навсегда занимало бы
слот свитера, а в цепочке примерки ехало шагом «верх» — то есть ПОД платьем вместо «поверх всего».
Побочный эффект осознан: такой образ при открытии становится «изменённым» (слот реально
переезжает на сервере при сохранении) — это разовая честная миграция, вещи не теряются.

**Амендмент D-98 №2 (сцена образа, impeccable-спека).** `LookStage` переведён с ветки «платье
соло» на **колонну слоёв**: порядок в потоке TOP → DRESS → BOTTOM, отрисовка целиком по единой
z-шкале `{ground 0, outer 1, bottom 2, seam 3, top 4, dress 5}` (поток и z намеренно расходятся —
это зафиксировано комментарием, «наводить порядок» нельзя). Перекрытия: платье −100 если есть
верх, низ −98 под платьем (иначе прежние −28 под верхом), позы под платьем разведены диагонально
(верх dx −14/−6°, низ dx +16/+5°) — чтобы читалось «надето поверх», а не «две картинки
наложились». Высота сцены стала константой 312 (было 300↔312 — сцена подпрыгивала при смене
состава); `Skeleton` в композере синхронизирован. Верхняя одежда теперь рисуется и рядом с
платьем (раньше при платье пропадала вместе с верхом и низом). Добавлены: **шов-тень** в месте
контакта подола и хвоста низа (длинное платье может закрыть юбку целиком — шов оставляет видимой
границу «одно лежит на другом»); чип «Отдана» у низа под платьем переезжает вниз (иначе не виден);
стаггер входа слоёв «от тела наружу» ТОЛЬКО на первом наполнении сцены; layout-переход слоёв
(они теперь не размонтируются, а меняют отступ); «+N» на последней мелочи, если аксессуаров
больше четырёх (та же болезнь «молча съели вещь»); пресеты углов уступают место верхней одежде и
обуви. Видимое изменение отполированного кейса, сказано вслух: **низ-соло опускается на ~28pt**
(прежний отступ применялся всегда, даже когда над низом ничего нет).

## D-99 — «Цвет шкафа»: расцветки ящиков комода (2026-08-16)

**Owner-directed:** «когда экран с ящиками входит в режим редактирования — нужно крестик вправо,
а слева иконку шестерёнки, по клику на которую открывается рулетка расцветок шкафа — можно
выбрать и сохранить нужную расцветку».

**Гейты: PM revise→условный approve, UX revise (5 правок), impeccable (палитра).** Гейты разошлись
в двух местах, развёл по формулировке owner'а: (а) объём — PM предлагал только кастомные полки,
UX и owner («шкаф», не «полка») → шестерёнка на ВСЕХ ящиках, перекраска не деструктивна;
(б) сохранение — PM за мгновенное, UX за явную кнопку, owner сказал «выбрать и сохранить» →
кнопка «Готово» (плюс это контракт уже существующей рулетки SlotReel: скролл = локальный выбор).

**Палитра (impeccable).** Модель тумбы переведена с одной rgba-базы + альф на непрозрачные hex'ы
по слоям: старая модель ДРУГОЙ тон выразить не могла — поверх розовой сцены джинсовый #3f5570
при α .38 композитится в серо-сиреневый, и семь расцветок стали бы семью оттенками розы.
7 расцветок (Пыльная роза — дефолт, байт-в-байт прежний рисунок; Терракота, Мёд, Лаванда,
Джинса, Дымка, Каштан) стоят на ОДНОЙ лестнице светлот, снятой с уже одобренного ящика: контрасты
(фасад/корпус 1.66, фасад/ручка 2.95) одинаковы у всех по построению — рисунок не может
«сломаться» на одной расцветке. Хрома корпуса 0.007–0.058 OKLCH («детское» начинается ~0.10).
Зелёного нет сознательно — он занят семантикой «отдаю»; «Мёд» сдвинут на hue 72, чтобы не спорить
с ней. Не красятся: столешница (это свет — один источник склеивает разноцветные ящики в одну
мебель) и бейдж-счётчик (интерфейс на объекте, а не объект; текст ink/surface = 14.87:1 всегда).

**Хранение.** Расцветки легли в существующую строку настроек комода (`wardrobe_drawer_prefs`)
вторым JSON-полем `drawer_colors` — это те же предпочтения раскладки, что и порядок ящиков,
читаются одним экраном. Миграция b5d9e0c31f27 (server_default '{}' — иначе NULL в NOT NULL у
существующих юзеров). `GET/PUT /wardrobe/drawer-colors`, словарь целиком, тот же контракт, что у
порядка. Валидация значения — ФОРМАТ (`^[a-z][a-z0-9-]{1,15}$`), а не белый список: палитра живёт
в клиенте, неизвестный ключ рисуется дефолтом, значит добавить цвет можно одним OTA без деплоя
бэка. Ключ никуда не подставляется, кроме поиска по словарю стилей.

**UI.** В режиме редактирования: шестерёнка слева, крестик справа (крестик по-прежнему только у
кастомных полок — базовые неудаляемы), оба 24×24 с hitSlop 10 = фактические 44pt. Счётчик вещей
в редакторе СКРЫТ (`editing`) — UX-гейт посчитал оверлап: пилюля счётчика и крестик пересекались
на 14×9pt; в редакторе расставляют мебель, а не считают вещи. Шторка: заголовок «Расцветка»,
подпись «Только этот шкаф. Остальные не тронем.», живое превью настоящей тумбы 140pt, рулетка
образцов (56×66, три полосы лестницы фасад/корпус/глубина + точка-ручка — кружок показал бы одну
краску из девяти), название под каналом, кнопка «Готово». Сохранение оптимистичное с откатом и
тостом при фейле.

**Проверить глазами (риски спеки):** комод, где стоят все семь расцветок разом (не рябит ли);
«Каштан» рядом с «Дымкой» и «Джинсой» (он единственный вне лестницы — тяжелее соседей);
«Роза» и «Терракота» встык в рулетке (минимальная пара, ΔE 4.2); «Мёд» рядом с зелёным чипом
«отдаю» (не читается ли оливкой); открытый ящик в каждой расцветке (pulledFace/pulledTray легко
забыть). Откат, если сетка рябит: вернуть сцену ячейки к общему `accentTint` — одна строка,
цвет останется в самой тумбе.

**Амендмент к рефрешу комода (2026-08-16, ревью).** Счётчик образов в шапке гардероба не рос
после создания образа — экран грузил данные только на монтировании. Добавлен рефетч на возврате
фокуса, но адверсарное ревью нашло в нём HIGH: рефетч безусловно применял СЕРВЕРНЫЙ порядок
ящиков, а в режиме перестановки порядок живёт локально до «Готово» — из редактора можно уйти в
«Образы» (шапка кликабельна) и вернуться, и работа терялась молча, после чего «Готово»
записывало на сервер уже затёртый порядок. Фикс: на фокусе не тянем пользовательскую раскладку
вовсе (`withPrefs: false` — её пишет только этот экран, принести новости оттуда невозможно, а
затереть локальное — можно) и не рефетчим, пока открыт редактор или идёт партия. Заодно перестал
молчать фейл сохранения порядка вещей: раньше `catch(() => undefined)` — теперь тост, иначе
следующий рефетч молча откатывал перестановку.

**Амендмент D-99 №1 + прод-инцидент вырезки фона (2026-08-16).** (1) Android: шторка расцветки
перехватывала горизонтальный жест рулетки — её собственный pan выигрывал у ScrollView внутри.
Лечится `enableContentPanningGesture={false}`: тянуть шторку вниз можно за ручку, закрывать —
тапом по подложке, барабан внутри получает жесты целиком. (2) Подзаголовок «Только этот шкаф»
убран по слову owner'а — превью и так показывает, какой ящик красим.

**Вырезка фона — таймаут, которого не было.** Owner: «фон не убирается, висит в постоянной
загрузке». По логам прода вырезка НЕ висела, а ползла: соседние вещи 1.33с и 2.24с, а одна —
**134.64с**, и завершилась успешно. Клиент опрашивает раз в 4с, поэтому две минуты шимера
читаются как «сломалось навсегда». Причина живучести: `bg_removal_timeout_sec = 20` была
объявлена в конфиге с самого начала и **нигде не применялась** — гарантии «упадём за 20с» не
существовало, а семафор (одна вырезка за раз) всё это время держал очередь. Теперь таймаут
реально оборачивает вызов провайдера; `asyncio.CancelledError` ловится намеренно — без этого
отмена ушла бы наверх и вещь осталась бы в PENDING навсегда (тот же вечный шимер). Патология
падает в FAILED, интерфейс честно показывает оригинал и даёт «повторить». Тест-регрессия:
провайдер-«зависалка» + timeout_sec=1 → FAILED, cutout не записан. ПОЧЕМУ одна вырезка уехала на
134с (u2netp — 4.6 МБ, вход 512px, обычно 1-2с) — из логов не видно; кандидаты: нехватка
памяти/CPU на общем боксе или залипшая сессия onnxruntime, которая строится ЗАНОВО на каждый
вызов. Если повторится — смотреть в эту сторону (кешировать InferenceSession в процессе воркера).

## D-100 — Взрослый шкаф: четвёртая (и объяснённая) итерация рисунка (2026-08-16)

**Owner:** «картинки шкафов обозвали детскими — давай делать более взрослыми (возможно уйти от
комода и делать прямо шкаф). Еще думаю что дело в цветовой гамме».

**Почему на этот раз не перерисовка вслепую.** Рисунок заворачивали ТРИ раза («плохо нарисовал»
→ «не похоже на ящик» → «выглядят детскими» → снова «детские»). Вместо четвёртой попытки —
дизайн-панель: три независимых направления (двустворчатый шкаф · плитка = реальные вещи без
мебели вовсе · ячейка-как-фасад), трое судей с разными линзами (аудитория / крафт / арт-дирекшн),
синтез. Победил ШКАФ (просьба owner'а) с прививками от проигравших.

**Панель нашла факт, отменивший потолок носителя.** Все три направления исходили из «градиента в
проекте нет». Это неверно: RN 0.85 New Arch отдаёт из JS `experimental_backgroundImage`
(linear-gradient) и `boxShadow` с `inset` — нативная часть уже в собранном бинаре, значит
материал доступен обычным OTA, без зависимости и license-гейта. Три прошлые итерации бились в
потолок «заливка + радиус» — словарь стикера. Теперь можно рисовать освещённую поверхность.

**Девять механик детскости — и что с ними сделано.** (1) Плашка с радиусом иконки хоумскрина
(radius 20 на ячейке 86-123pt = 16-23% стороны, и это была ЕДИНСТВЕННАЯ плашка в сетке — плитки
вещей стоят прямо на бумаге) → плашки нет вовсе. (2) Нет тёмного якоря: диапазон 93.8→57.5 L*,
самое тёмное — кружок 7pt → диапазон 92→21 L*, фурнитура #3a3238, контраст к фасаду 8.6:1 вместо
2.95:1. (3) Фасад = фон страницы байт-в-байт (#f4ebef), предмет был СВЕТЛЕЕ стены за ним → фасад
L*86, объект темнее страницы во всех слоях. (4) Хрома РОСЛА в тень («затеняем фломастером») →
пик хромы в середине лестницы, тень обесцвечена. (5) Три точки зрения в одном предмете (skewX
-32° столешницы, skewY -11° боковины, фронтальные ножки) → ни одного skew; глубина = свес
карниза, утопленный цоколь, вертикальный градиент двери, inset-тени. (6) Две круглые ручки-
«глазки» = формула лица, пять плиток в ряд читались мордочками → вертикальные штанги 2pt.
(7) Белый пузырь-счётчик (очки в игре) + «0»-упрёк → сухая цифра в утопленной табличке-держателе
на ящике; при нуле табличка пустая. (8) Пропорция кубика на лапках 1:1.2 → корпус 1:1.7, дверь
1:2.5-2.8, ножек нет, цоколь. (9) Светлая обводка `color.line` (конвенция раскраски) → планы
разделяются светлотой и тенью.

**Owner прав про гамму, но не в том, что она розовая:** мебель была СДЕЛАНА из бренд-цвета
(подложка и корпус — один тон в семиградусном секторе, соседние светлоты → ячейка читалась
цветным свотчем), фасад равнялся фону, насыщенность росла в тень. Палитра D-99 заменена: 7 слотов
(top/face/faceLow/carcass/reveal/plinth/interior) вместо 10, id и хьюи сохранены — **миграции
данных нет**, сохранённый `drawer_colors` продолжает работать. Фурнитура вынесена ИЗ расцветки:
один графит склеивает семь шкафов в гарнитур (раньше эту роль играла белая столешница — самое
светлое пятно кадра, тянувшее взгляд на декор вместо вещей).

**Сопутствующее (обязательное).** Бейджи режима редактирования стали графитовыми с глифом
`onDeep`: они лежали на плашке, а без неё на бумаге дали бы контраст 1.1:1 — исчезли бы. Бонусом
они теперь тот же металл, что ручки шкафа. Плитка «+» — пунктирный след шкафа по его футпринту,
а не пустой квадрат.

**Правки после первого живого прогона (мои глаза, симулятор):** шкаф увеличен в кадре (корпус
48→52%, карниз 54→58%, цоколь 44→48%) — судья предсказал, что миниатюра в пустой ячейке останется
«игровым инвентарём»; «земля» расширена до 60% и заведена ПОД цоколь — иначе читалась отдельной
розовой плашкой той же ширины, что и шкаф.

**Проверить глазами (в порядке важности):** градиенты и inset-тени на ЖИВОМ Android (на
симуляторе рендерятся; связка градиент+radius исторически бажила — если плоско, сработал
фолбэк, и это чинить, а не принимать); шкаф рядом с рейлом «Образы» — читается предметом того же
каталога или снова плейсхолдером; сетка из разных расцветок (не рябит ли); режим редактирования
с графитовыми бейджами; узкий телефон 320dp. Записано вне скоупа: синяя системная шестерёнка в
шапке — самый нефирменный элемент кадра, часть претензии «детское» переживёт редизайн.

**Амендмент D-100 №1 (owner, живой прогон).** (1) «Каунтер не читается» — цифра физически не
помещалась: табличка была 9pt при шрифте 10pt. Ящик 13→16pt, табличка 22×9→26×12, цифра 10→11pt
(lineHeight 12). (2) «Шкаф выглядит слишком высоко — убери 10% высоты»: низ объекта оставлен на
месте (он стоит на тени), опущен верх — карниз 4%→12.6%, корпус 9%→17.6%, двери 10.5%→19.1%
стороны; высота объекта 86%→77.4%. Пропорция двери стала ~1:2.1 (была 1:2.5) — всё ещё шкаф, но
приземистее; если поедет в «тумбу», вернуть можно одним числом corniceTop.

## D-101 — Стопки вещей вместо мебели (2026-08-16)

**Owner:** «а сможешь нарисовать стопки вещей вместо шкафов?» — сразу после того, как шкаф
(D-100) был готов. Направление ровно то, которое в дизайн-панели защищал один из трёх вариантов:
нарисованная мебель в приложении ПРО ОДЕЖДУ конкурирует с фотографиями вещей на том же экране.

**Почему стопку проще сделать взрослой.** Половина из девяти механик детскости (D-100) —
врождённые беды именно предметной иллюстрации: наивная перспектива, круглые ручки-«глазки»,
симметрия кукольного домика, обводка-раскраска. У стопки их нет ПО ПОСТРОЕНИЮ: горизонтальные
мягкие полосы, ни одной линии перспективы, никакой фурнитуры. Осталось не завалить материал —
и тут работает то же открытие D-100: градиенты доступны из JS (`experimental_backgroundImage`),
значит сгиб можно осветить, а не залить плоско.

**Что нарисовано.** Стопка снизу вверх: широкое и тёмное в основании, узкое и светлое сверху
(так лежит настоящая стопка и так падает свет). Ширины и сдвиги слоёв НЕ повторяются —
ровный столбик одинаковых плашек читается стопкой блинов. Под каждым сгибом — тонкая тень
(разделение слоёв без единой обводки), на трети ширины — риска сгиба (ткань сложена руками, а
не нарисован кирпич). Тона берутся из той же лестницы расцветок D-100, поэтому все семь
расцветок и сохранённый выбор юзера продолжают работать без миграции.

**Высота стопки = количество вещей** (2-4 сгиба, у пустой полки один): наполненность шкафа видна
с одного взгляда. **Счётчик ушёл из картинки в подпись типографикой** («Обувь · 3») — бейдж-пузырь
на рисунке был самым громким детским сигналом прошлых версий, и здесь он не нужен вовсе.
Стопка центрируется по ячейке, а не прижимается к низу: она горизонтальная, и нижнее
выравнивание оставляло сверху пустое поле в половину плитки (правка после первого прогона).

**Мебель не потеряна:** рисунок шкафа целиком лежит в коммите 70511e6 — вернуться на него можно
одним revert'ом файла, палитра и вся обвязка общие.

### Поправка 2026-08-17: рисуем не кодом, а готовыми иллюстрациями

Процедурная стопка не пережила проверку глазами. Первая версия (слоями `View`) читалась стопкой
книг: плоские заливки, прямые торцы, ровные слои. Вторую переписали на SVG с кривыми Безье — и
владелец назвал её «колбасками»: радиус торца в половину толщины слоя даёт валик, а не сгиб, и
починить это, не потеряв мягкость ткани, за две итерации не вышло. Владелец принёс семь готовых
SVG-иллюстраций: «убери фон и юзай их».

**Что взято.** Шесть из одиннадцати принесённых файлов, и отвергнуты они по трём разным причинам:

- **два — по палитре.** «Неон» и «Лимон» написаны кислотным салатом и оранжем; на пыльно-розовом
  фоне они звучали громче всего остального на экране. Снял владелец.
- **два — по фону.** Подложка впечена в сотни мелких ЦВЕТНЫХ контуров (тёмная в одном, голубая
  плашка в другом). Внутри это векторизованный растр на 1400–2000 путей; ретушь такого дороже,
  чем взять другую картинку.
- **один — по сути картинки, а не по чистке.** В середине стопки белая вещь, и держалась она
  только на тёмном фоне: сняли фон — в стопке дыра. Плюс композиция обрезана краем холста. Это
  свойство иллюстрации, скриптом не лечится, и заметно оно только на настоящем фоне приложения —
  поэтому каждый кандидат смотрится на `#f4ebef` в размер плитки, а не в редакторе на белом.

**Чистка — скриптом, не руками** (`<metadata>` C2PA-манифеста, полнохолстовые пути подложки, всё
покрашенное в её цвет — это обрезки по углам, и мелкие пути, не касающиеся НИ ОДНОЙ крупной вещи:
звёзды и пыль вектора). Последнее правило сравнивает бокс крапины с боксами вещей ПООТДЕЛЬНОСТИ.
Первая версия сравнивала с их объединением и не сняла ничего: стоит одной вещи дотянуться до края
холста, объединение растягивается на весь квадрат и «внутри рисунка» оказывается весь сор.

Итог — 636 КБ на диске, 206 КБ в gzip.

**Чем заплачено — три вещи, все осознанно:**

1. **«Расцветка» стала «Картинкой».** Иллюстрации не перекрашиваются: цвет вшит в тысячи путей.
   Барабан выбора теперь крутит не лестницы светлот, а сами картинки в миниатюре, и образец —
   тоже миниатюра: по трём полоскам не угадать, стопка это свитеров или джинсы.
2. **Высота стопки больше не показывает наполненность полки.** Картинок фиксированное число,
   сгибы в них не добавишь. Счётчик остаётся в подписи («Обувь · 3»), пустая полка отличается
   приглушением (`opacity: 0.4`), а не другим рисунком.
3. **Прежние id расцветок частично сменились** (`raspberry`/`coral`/`denim`/`neon`/`lemon` вместо
   семи оттенков). Миграции нет и не нужно: сервер хранит `drawer_colors` как `{ключ ящика: id}` и
   в значения не смотрит, а неизвестный id клиент разрешает в дефолт (`artOf`). Полки, покрашенные
   до правки в «дымку» или «каштан», просто станут «Малиной».

**Технически.** Файлы подключаются обычным `require()` и рендерятся `expo-image` (SVG поддержан
нативно) — никакой новой зависимости, `react-native-svg` потребовал бы сборки и убил бы OTA.
Растеризация платится один раз, битмап держится в кэше (`cachePolicy="memory-disk"`), иначе каждый
ре-рендер комода заново разбирал бы двухтысячепутёвый вектор.

### Вторая поставка (2026-08-17, вечер): девять стопок в палитре приложения

Владелец принёс те же иллюстрации **перекрашенными в розовую палитру** (`#9b3a57` и вокруг) и уже
без подложки — в файлах нет ни `<metadata>`, ни полнохолстовых путей, чистить нечего. Разнобой
двух цветовых семейств из первой поставки этим снимается: девять картинок звучат как один набор.

**Отдельно поучительно:** картинка, забракованная утром (белая вещь в середине стопки, исчезавшая
вместе с тёмным фоном), в этой поставке живёт как «Плед» — её перекрасили, середина стала розовой
и на `#f4ebef` держится. То есть дефект был не в чистке и не в композиции, а в контрасте, и лечится
он на стороне исходника, а не скриптом.

**Набор:** `stripe` «Полоса», `plain` «Гладь», `rib` «Рубчик», `collar` «Ворот», `tower` «Башня»,
`charcoal` «Уголь», `knit` «Вязка», `throw` «Плед», `denim` «Джинсы». Дефолт — `stripe`.

**Имена описывают форму, а не цвет.** Раз все девять в одной палитре, цветовое имя («Малина»,
«Коралл») больше ничего не различает — различают ворот, рубчик, высота стопки. `rib`, `charcoal` и
`denim` сохранили id на тех же картинках: полки, покрашенные в них, пережили смену набора без
сброса, остальные съехали на дефолт (проверено холодным стартом).

**Цена — вес:** 1.2 МБ на диске, 397 КБ в gzip против прежних 636 КБ / 206 КБ. Две трети веса дают
две картинки — «Вязка» (443 КБ) и «Джинсы» (319 КБ), обе с плотной штриховкой ткани в полторы
тысячи контуров. Остальные семь укладываются в 45–121 КБ. Если бандл начнёт жать — резать надо
эти две, а не набор целиком.

**Третья поставка (тот же день):** те же девять картинок, самый тёмный розовый заменён на почти
чёрный. Это возвращает рисунку ТЁМНЫЙ ЯКОРЬ — ту самую претензию, с которой начинался D-100
(«диапазон светлот 36 → 71 L*, тёмного пятна не было вовсе»). Файлы пришли чистыми, имена и вес
совпали байт-в-байт, поэтому **правки кода не потребовалось ни строчки**: те же девять `require()`
на те же пути, все сохранённые `drawer_colors` пережили замену без сброса. Это и есть выгода от
того, что id не привязаны к цвету — перекраска набора стоит копирования файлов.

**Открыто, за владельцем:** права на коммерческое использование (Recraft AI + Vecteezy) —
`license-engineer` уведомлён.

### Плакат офлайн-свопа: фото реальных юзеров (2026-08-17)

`marketing/event_poster.py` собирает плакат КультТорга из **скриншотов боевой ленты**: карточки на
нём — настоящие вещи из прода, с именем автора в чипе. В финальном наборе (слева направо) кардиган,
пальто, летнее платье (герой), свитшот и свитер; четыре из пяти — от аккаунта SwapSwap, пальто от
пользователя.

**Вопрос был задан и решён владельцем:** фото вещи — это контент, загруженный человеком (его
авторское право, его квартира в кадре), а имя в чипе — персональные данные. `marketing/README.md`
уже фиксирует смежное правило: в ПЛАТНОЙ рекламе только кадры без людей, потому что лицензия стока
не даёт model release. Здесь владелец **сознательно взял риск на себя** («любые из ленты»),
как и по остальным legal-вопросам альфы — см. memory `owner-legal-risk-posture`.

Что из этого следует практически: если кто-то из авторов попросит убрать вещь, правка — это замена
файла в `marketing/photos/feed-shots/` и один прогон скрипта, потому что карточки не вклеены в
макет руками, а вырезаются из кадра по границам, найденным сканом. Скан работает на любом кадре —
владелец присылал и весь экран в 62%, и одну карточку, — поэтому мерки держатся долями от ширины
карточки, а не пикселями, и совпадение с настоящей карточкой проверяется ассертом по соотношению
сторон.

---

## D-102 — Строка «Образы» без знака (2026-08-17)

**Owner:** «надо что-то вот с этой кринжой делать, нужны иконки образов вместо картинок юзера» —
про веер из трёх пользовательских фото слева в строке-ссылке «Образы» на экране гардероба. Потом
принёс Lottie-анимацию, посмотрел на результат и сказал «получилась фигня». Третий заход прогнали
через `impeccable` + `voltagent-biz:ux-researcher`; оба независимо пришли к «знака здесь быть не
должно», и владелец это принял.

**Почему не «найти иконку получше», а убрать слот.** Пространство изобразимого исчерпано, и каждый
выход из него уже закрыт отдельным решением:

- пользовательские фото — забраковано владельцем (веер из трёх кропов по 34×42 читался коллажем из
  несвязанных вещей: идиома «стопка карточек, листай», тогда как образ — ОДНА вещь из частей);
- сторонний клипарт — забраковано владельцем (плюс палитра мимо токенов, включая `#FF99CC` —
  прямой анти-референс DESIGN.md «НЕ саккариновый женский розовый»);
- рисовать свой глиф руками — запрещено B-33 («нужен нормальный icon set, а не рисованные глифы»);
- готовый глиф из набора — соседние заняты: `hanger` это таб гардероба, `albums` — лента,
  `sparkles` — метка «Примерен». Любой «стопочный» глиф воспроизводит коллизию, из-за которой уже
  снимали `file-tray-stacked` (сливалась с `albums`, обе читались как «стопка чего-то»);
- иллюстрация в языке плиток полок — нечитаема арифметически: у снятой Lottie 15 из 23 групп
  рендерились мельче 2.6px. Работает только если слот растить до ~56pt, а тогда строка перестаёт
  быть строкой.

**И главный довод, которого не было ни в одной попытке:** одинокая ведущая иконка не окупается. В
профиле такие строки живут группой по 4–6, и колонка иконок нужна, чтобы глаз скакал МЕЖДУ соседями.
Здесь строка одна — сканировать не с чем, польза нулевая, остаётся чистый декор. «Образы» — шесть
однозначных букв, а плашка с шевроном уже говорит «нажимается и ведёт».

**Что стало вместо.** Геометрия `ProfileScreen.setRow` (12/16, minHeight 52) — форма строки-ссылки
в приложении уже есть, вторая её версия однажды разъехалась бы с первой. Счётчик — идиомой подписи
плитки («Образы · 2», как «Обувь · 3»), а из подписи героя убран: число образов печаталось ДВАЖДЫ в
пятидесяти точках друг от друга, в разных контейнерах — близость говорила «связаны», рамка «нет».
Граница вместо `shadow.card`: плитки комода стоят на голой бумаге, и парящая пилюля была
единственным левитирующим объектом зоны — ровно та механика, которую D-100 назвал первой из девяти
«детских». Пустое состояние теперь отличается СЛОВАМИ (заголовок-инструкция + подзаголовок
«Верх, низ, обувь — и примерь целиком»), а не гашением рамки до контраста 1.20:1, который видел
каждый новый пользователь. Добавлен `haptics.tick()` — это единственный тап, уводящий с экрана, и
он молчал, тогда как плитки в 10px ниже отвечали.

**Заодно починен смежный баг.** `looks` инициализировался пустым массивом, а `getLooks()` глотал
ошибку — поэтому ПЕРВАЯ неудачная загрузка показывала человеку с полным лукбуком «Собери первый
образ», и из героя молча пропадало «· N образов». Теперь `Look[] | null`: `null` = ещё не знаем,
`[]` = знаем, что пусто; пока не знаем, строка не утверждает «пусто». Для вещей строкой выше такая
защита стояла с ревью 2026-08-16, для образов её забыли.

**Ставки тут выше, чем кажется по 40 пикселям:** `navigate('Looks')` встречается в мобильном коде
ровно один раз — эта строка единственный вход во всю подсистему образов, на которой висит платная
примерка (LOOK-кошелёк, D-55).

**Открыто (UX-гейт, P0):** аналитики на создание образа НЕТ вовсе — в `backend/app/api/wardrobe.py`
единственное событие `look_tryon_started`. Значит «сработала ли строка» неизмеримо: нельзя отличить
«тапнул и ушёл» от «тапнул и собрал». Второе: в момент тапа не пишется, сколько образов уже было, —
0-состояние не отделить от возврата.

---

## D-103 — Снятие опубликованной вещи модератором (2026-08-18)

**Что было.** Модерация в CRM умела ровно одно: вынести первичный вердикт по вещи из очереди
`NEEDS_REVIEW`. Вещь, уже прошедшая проверку и висящая в ленте, была неприкосновенна — жалоба на
запрещёнку упиралась в то, что снять её нечем. `manual_approve` / `manual_reject` жёстко требуют
статус `NEEDS_REVIEW`, а `/moderation/audit` (D-85) только читает.

**Что решено.** Ручка `POST /admin/moderation/items/{id}/takedown`: вещь уходит в `REJECTED`,
хозяйка видит текст, который написал человек. Плюс список `GET /admin/moderation/live` (поиск по
номеру и названию) и обратный ход `POST .../restore`. В CRM — второй таб на странице модерации.

### Причина: код + текст, оба обязательны

Владелец просил свободный текст. Гейты разошлись: `product-manager` требовал пресеты («первый
канал, где неотревьюенный текст админа идёт пользователю дословно»), `legal-advisor` — гибрид.
Взят гибрид: `TakedownReason` (7 значений, каждое ссылается на пункт Правил) **плюс** обязательный
текст 10–200 символов. Код даёт провалидированное основание и разбираемую статистику, текст —
то, ради чего всё затевалось: человек должен понять, что не так с ЕГО вещью.

Хранятся раздельно: `Item.rejected_reason` — текст, `moderation_meta.takedown_reason` — код.
Склеенные в одну строку они перестают быть и тем, и другим. **Текст причины не попадает ни в
аналитику, ни в чат сделки** — он написан про хозяйку и адресован ей; в него может попасть что
угодно, включая ПД третьих лиц.

Дисклеймер модератору — несворачиваемый и вплотную к полю ввода. Предупреждение, показанное один
раз при открытии модалки, на третьей вещи перестают читать; поэтому модалки здесь и нет.
`privacy.md` получил Цель 4-бис в том же PR (ст. 6 ч. 1 п. 7) — иначе бессрочно хранимый текст
про человека остался бы недекларированным.

### Что оказалось дороже, чем сама фича

**Рейтинг.** `rating_service._rating_value` амнистирует отменённую сделку только при
`cancelled_by IS NOT NULL` — так отделяли честную отмену от молчания. Но takedown это ни то, ни
другое: инициатор вообще не участник сделки. `cancelled_by` оставлен NULL (иначе отмена ела бы
чью-то квоту честных отмен), и заведена **безусловная** ветка на `MODERATOR_TAKEDOWN` — работающая
и после «Я отдала», как ветка `OWNER_WITHDREW`. Без неё снятие роняло рейтинг ОБЕИМ невиновным
сторонам: тест ловит разницу ★5.0 против ★3.75.

**Двойной RELEASE.** Защита от повторного возврата холда стояла в ЧЕТЫРЁХ местах и везде
сравнивала статус с одним `WITHDRAWN` (свипы T5/T6 и два запроса напоминаний). Терминал takedown —
`REJECTED`, и он обошёл бы все четыре разом: T6 дописал бы CREDIT и поставил снятой вещи
`HANDED_OVER`, то есть загнал бы её в ЧИСЛИТЕЛЬ 72ч-ликвидности. Сведено в
`ITEM_OUT_OF_CIRCULATION`.

**Аналитика.** Событие `item_taken_down`, а не `item_moderated:rejected`: воронка модерации
считает стадии как `COUNT(DISTINCT item_id)`, а снятая вещь уже дала `:active` — она попала бы
разом в «прошло модерацию» и в «отклонено».

**Пред-существующий баг, найденный по дороге.** `manual_reject` писал в мету ключ `reason`, а
читатели (`_moderated_payload`, `_to_read`) смотрят `reason_code`. То есть у вещи, отклонённой
ЧЕЛОВЕКОМ, мобильная карточка теряла свою ветку (подсказки по съёмке, чипы, смена категории) и
сваливалась в дефолт. Ошибка невидима с обеих сторон: в базе поле есть, на клиенте пусто.
Исправлено.

### Пересдача: не запрет, а маршрут к человеку

Первая версия запрещала resubmit после takedown — иначе один тап отправляет вещь на
автомодерацию, которая её уже одобряла, и машина отменяет решение человека. Но карточка отказа на
мобиле общая для всех реджектов, её кнопку «Исправить и отправить снова» никуда не деть, а экран
глотает текст серверной ошибки: запрет дал бы вечное «Не получилось, попробуй ещё раз».

Поэтому пересдача разрешена, но одобряющий вердикт по снятой вещи ведёт **в ручную очередь, а не
в ленту** (`_apply_verdict`, флаг `manual_takedown`). Последнее слово остаётся за человеком, и
тупика нет. `manual_approve` метку гасит — иначе вещь падала бы в очередь вечно.

### Границы

Разрешённые статусы — `ACTIVE`, `PENDING_ACCEPTANCE`, `RESERVED`, списком РАЗРЕШЁННЫХ, а не
запрещённых: перечисление запретов пропускало `PENDING` (вердикт ещё пишет автомодерация),
`NEEDS_REVIEW` (своя очередь) и `CHARITY_PENDING` (обещана партнёру). `HANDED_OVER` → 409, спор →
423. Режим `?taken_down=true` показывает уже снятые — без него обжалование неисполнимо: на разбор
14 дней (Правила §5.4), а из списка живых вещь уходит в ту же секунду. Восстановление требует
живых фото: ретеншн чистит их на 7-й день после терминала, и вернуть вещь пустой карточкой нельзя.

**G-4, решение PM.** Снятие из `GIVER_CONFIRMED` разрешено: хозяйка уже нажала «Я отдала», CREDIT
ей не пишется, холд получательнице возвращается. Блокировать снятие запрещённой вещи хуже, чем не
заплатить баллы тому, кто её разместил. В CRM это предупреждение отдельной строкой.

**Расхождение гейтов, зафиксировано.** `ux-researcher` считал, что снятую вещь надо исключать из
знаменателя 72ч-ликвидности («административное удаление, а не отсутствие интереса»).
`product-manager` решил включать — по прецеденту `WITHDRAWN`, где исключение сделало бы снятие
способом чистить метрику. Принято решение PM.

**Мобилка не тронута** (владелец, 2026-08-18): состояние `REJECTED` уже умеет показывать
`rejected_reason`, и текст модератора доезжает по нему без единой правки. Никаких пояснений,
лид-строк и путей обжалования в приложении — «кроме того что админ напишет в реджекте».

---

## D-104 — Мужские вещи не принимаем (2026-08-18)

**Повод.** Вещь #86 в проде: модель написала «На фото пара МУЖСКИХ кожаных туфель», а вердикт —
ACTIVE, 7 баллов, вещь в ленте. Владелец назвал это багом.

**Это был не баг, а отсутствующее правило.** Гендерной оси в модерации не было вообще: грепы по
`мужск|женск|gender|unisex` в `moderation.py` давали ноль. Слово «мужских» жило исключительно в
`visible_summary` — свободном describe-first тексте (B-56), который ни во что не парсится. Ни в
промпте, ни в `RejectionReason`, ни в Правилах сообщества про пол не было ни строчки. То есть
нарушенного правила не существовало.

**Решение владельца, принятое ВОПРЕКИ гейтам.** Оба профильных гейта вернули REVISE и
рекомендовали сначала померить, а вместо реджекта понижать вещь в ранжировании: supply — узкое
место альфы и знаменатель метрики №1, а женщина, разбирающая дом, регулярно отдаёт вещи мужа и
сына. Владелец: «мы точно вырезаем мужские вещи не смотря на то что говорит гейт». Расхождение
записано здесь целиком, чтобы решение осталось объяснимым, а не выглядело недосмотром.

### Как устроено

Новая ось `target_gender` (WOMEN / MEN / UNISEX / KIDS / UNCLEAR) + своя уверенность. Реджект —
только при `MEN` и уверенности ≥ `moderation_menswear_threshold` (0.85, ВЫШЕ общего 0.80).
Порог выше намеренно: унисекс — 22 атомика каталога из ~35 (джинсы, кроссовки, худи, футболки,
рюкзаки), и ошибаться надо в сторону «пропустили мужской свитер», а не «отбили женский оверсайз».
Всё остальное — `UNISEX`, `UNCLEAR`, низкая уверенность, отсутствующее поле — fail-open.
Kill-switch `moderation_menswear_enabled`: правило спорное, откат обязан быть в одну переменную.

### Детское защищено дважды, и это не перестраховка

Первый барьер — в промпте, отдельным абзацем по просьбе владельца: «ДЕТСКОЕ — ВСЕГДА 'KIDS' И
НИКОГДА 'MEN'», с признаками (малый размер, детские пропорции, школьный принт) и правилом
«сомневаешься между KIDS и MEN — ставь KIDS». Там же поимённо перечислен унисекс и сказано, что
крупный размер, тёмный цвет и простой фасон мужского НЕ означают.

Второй — в коде, по группе: `"KIDS" not in (declared_group, base.detected_group)`.

Почему двух мало не бывает: **детская ветка промпта покрывает только игрушки и книги**
(`_KIDS_ATOMICS`), детская одежда и обувь судятся ВЗРОСЛОЙ веткой (прежняя директива владельца
«давай одежда на том же промте будет»). Значит естественный guard «не применять ось при
branch == kids» мальчиковую футболку не защитил бы вообще — она в adult-ветке. А мама,
разбирающая шкаф сына, — ядро сценария продукта.

### Где именно стоит проверка

На `base`, то есть ПОСЛЕ разрешения мульти-оси (B-53) и ДО оси категории (D-44).

После мульти-оси — потому что на первом чтении она отбивала бы платье за мужскую рубашку,
попавшую в тот же кадр фоном. До оси категории — потому что сменить категорию мужскому пиджаку
нельзя, и карточка «выбери категорию заново» пообещала бы человеку выход, которого нет, попутно
сожгя попытку.

`_FOCUS_HINT` дополнен: фокус-прогон получает лейбл ПРОШЛОГО прохода, и лейбл вполне может
звучать как «Мужская рубашка» — без явного «пол определи заново по кадрам» второе мнение стало
бы эхом первого.

**Анти-петля** по образцу `zero_match_repeat`: повторный MENSWEAR на той же вещи уходит в ручную
очередь, а не во второй реджект. Это единственная причина отказа, где пересдача структурно
бесполезна при верном вердикте — вещь между попытками не меняется, — а карточка отказа на мобиле
общая и всё равно предлагает «Исправить и отправить снова». Без анти-петли человек молча сжёг бы
все попытки и упёрся в «попытки закончились».

### Заодно закрыто слепое пятно аналитики

Авто-путь модерации эмитил `item_moderated:*` БЕЗ props — по потоку событий нельзя было отличить
«отклонено как запрещёнка» от «отклонено за плохое фото». Теперь в props едут `reason_code`,
`target_gender` и `fallback`. Пятно старше этой фичи, просто здесь оно стало мешать: без него
долю мужских загрузок не посчитать. ПД там нет — это атрибуты вещи, не человека.

`scripts/gender_mix.py` считает долю мужского по УЖЕ накопленным `visible_summary`, без правки
модели и без недели ожидания: оценка снизу, но порядок величины сразу. Детское в ней отделено
от мужского — иначе итог завышен ровно на разрешённые вещи.

### Границы

Правила сообщества §3.1 дописаны — иначе отказ ссылался бы на несуществующий пункт. Формулировка
подчёркивает, что ограничение относится к ВЕЩИ, а не к пользователю: разместить объявление вправе
любой человек независимо от пола.

Детская схема (игрушки и книги) оси не получает вовсе — у плюшевого мишки пола нет, а мёртвая ось
это лишние токены на каждом вызове и повод модели что-нибудь придумать (та же логика, что у
try-on-полей).

**Мобилка не тронута** (директива владельца по D-103 остаётся в силе): текст отказа приезжает в
существующее поле `rejected_reason`, карточка рисует его сама. TS-union `rejected_reason_code`
про `menswear` не знает — значит ветка восстановления не покажется, а покажется дефолтная
карточка с текстом. Это ровно то поведение, которое нужно.

**Что осталось открытым.** Уже висящие в ленте мужские вещи (как #86) правило не трогает — оно
работает с момента деплоя. Разовая чистка делается вручную через takedown (D-103).

---

## D-105 — Порванные вещи не принимаем (2026-08-18)

**Повод.** Джинсы #75 в проде: модель написала «крупный план с небольшой дыркой на ткани у шва»,
поставила дефект-теги `tear` + `discoloration`, состояние FAIR — и вещь ушла в ленту за 5 баллов.
Модератор снял её руками: «по правилам площадки вещи с дырками в ленту не идут — хозяйка должна
получить вещь в хорошем состоянии». Владелец: отклонять такие автоматически.

**Ключевая формулировка владельца:** «если нейронка понимает что дырка там **не по дизайну**, а
как что-то испорченное». Граница названа сразу, и она же — вся сложность задачи.

### Почему отдельная ось, а не то, что уже есть

**Не дефект-тег `tear`.** Он описательный: честно предупреждает получательницу и одинаково верен
и на рваных джинсах, и на дыре у шва. Реджект по нему вырезал бы distressed-джинсы — массовую
женскую вещь. Различать замысел и порчу тег не умеет и не должен.

**Не `UNUSABLE`.** Он означает «негодна к передаче», ведёт к человеку и по смыслу шире (грязная,
сломанная). Дыра у шва вещь негодной не делает — модель и поставила честный FAIR. Ужесточать
`UNUSABLE` значило бы сдвинуть всю шкалу состояния, от которой считается цена (D-02), ради одного
правила публикации.

Поэтому ось своя, трёхзначная: `tear_kind` ∈ {`none`, `by_design`, `damage`} + уверенность.
Реджект только на `damage` при уверенности ≥ 0.85. Ортогональна состоянию: фасонная дырка может
быть и на NEW, и на FAIR, и цену не двигает.

### Граница живёт в промпте

Модели объяснено, чем замысел отличается от порчи по МЕСТУ и КРАЮ: дизайн живёт там, где его
носят напоказ (колено, бедро, край), у него ровные симметричные края, часто бахрома, и он
повторяется; порча одиночная и случайная — у шва, в подмышке, на спине, с рваным краем и
торчащими нитками. Потёртость без сквозной дыры — не `damage`, а износ. И прямое указание:
«не уверена — ставь `by_design` или `none`, а не `damage`».

Порог 0.85 (выше общего 0.80) по той же причине, что у D-104: рваные джинсы носят намеренно, и
отбить фасон ошибкой дороже, чем пропустить одну дырку.

### Границы правила

**Только сквозные повреждения.** Пятна, выцветание и катышки под правило НЕ попадают — вердикт
PM-гейта, и он верный: это косметика, она уже двигает цену через состояние, а расширение
вырезало бы половину б/у гардероба на площадке, где вещь отдают ДАРОМ. Тест
`test_stains_alone_never_reject` держит эту границу.

**Анти-петля мягче, чем у D-104.** Там пересдача бесполезна по построению (вещь не меняется).
Здесь она осмысленна: крупный кадр реально переубеждает модель, если это фасон или дырки нет.
Поэтому в ручную очередь уходит только ВТОРОЙ одинаковый вердикт — спор идёт уже не про резкость.

Детская схема (игрушки и книги) оси не получает: «дырка по дизайну» — понятие про одежду, у
игрушек для этого свой тег `broken`.

Правила сообщества §3.1 дописаны — с явным исключением для фасонных прорех и следов носки.
Мобилка не тронута: текст отказа приезжает в существующее `rejected_reason`.

### Барьер качества кадра спрашивается заранее

Проверка `PHOTO_UNCLEAR` стоит в лестнице НИЖЕ этой оси, а вердикт «дырка или фасон» держится на
мелкой детали — крае прорехи. На тёмном или смазанном кадре модель вполне выдаёт уверенное
«порвано», и человек получал бы «у тебя дырка» вместо честного «пересними»: первое звучит
обвинением по фото, на котором ничего не разглядеть, второе поправимо в один тап. Поэтому
предикат «кадр не читается» вынесен в `_photo_unreadable` и спрашивается ДО реджекта
(находка BA-гейта).

Промпту отдельно сказано, что аккуратно зашитая или заштопанная дырка — не `damage`: вещь
починена и носится.

### Расхождения с гейтами, зафиксированные сознательно

**Детская одежда под правило ПОПАДАЕТ.** BA-гейт требовал такой же KIDS-гард, как у D-104. Отказано,
и разница принципиальная: у пола гард чинил ОШИБКУ КЛАССИФИКАЦИИ — мальчиковая футболка не
«мужская», модель просто путалась. Здесь ошибки нет: дырка на детских джинсах — настоящая дырка,
и правило «забирающий получает вещь в порядке» к ней применимо ровно так же. Исключение означало
бы «рваное детское можно, рваное взрослое нельзя», чего владелец не просил. Если окажется, что
детский износ отбивается слишком часто, — это одна строка в том же условии.

**Порог 0.85, а не 0.90.** BA просил выше, чем у пола: инференс намерения структурно ненадёжнее
классификации по крою. Довод принят как справедливый, но правило должно СРАБАТЫВАТЬ — при 0.90
мелкая дыра у шва (ровно кейс #75) чаще всего до порога не дотянет, и владелец получит правило,
которого нет. Смещение в сторону фасона держит промпт («сомневаешься — by_design»), а не порог.

**Ось идёт РАНЬШЕ пути UNUSABLE → человек.** Часть тяжёлых повреждений теперь не доезжает до
второго взгляда модератора, а отбивается сразу. Это осознанно: UNUSABLE ловит «негодна к
передаче» целиком (грязная, сломанная), а здесь вопрос узкий и с готовым ответом.

### Что мерить

PM-гейт назвал сигналы переусердствования: доля FAIR среди опубликованных (если провалится ниже
~10% каталога — правило душит supply) и метрика №1. Просадка 72ч-ликвидности больше 5% — повод
откатывать. Откат — в одну переменную: `MODERATION_DAMAGED_ENABLED=false`.

Уже висящие в ленте порванные вещи (включая сам #75) правило не тронет — оно работает с момента
деплоя; чистка руками через снятие с ленты (D-103).

---

## D-73 амендмент — телеграм-выход и при отказе КАНАЛА (2026-08-18)

**Повод.** Из логов прода:

```
12:16:44 – 12:17:14  Sigma недоступна, 8 отказов POST /auth/request-code подряд
12:23:23, 12:23:36   другой человек, уже на экране кода, нажал телеграм-выход — он тоже упал
                     успешных входов в этом окне нет
```

**Что было не так.** Телеграм-выход (D-73) существовал, но жил ТОЛЬКО на экране кода и появлялся
через ~30 секунд отсчёта. А на экран кода попадают лишь при УСПЕШНОМ запросе кода. То есть в
инциденте человек стоял на экране номера, видел «Не получилось отправить код, попробуй ещё раз» —
и ждать полминуты не мог физически: кнопка была за дверью, которая не открылась.

**Что сделано.** При `sms_send_failed` экран номера ведёт на экран кода с новым состоянием канала
`sms_failed`: своя копия («Код придёт в Telegram» / «Звонок и СМС сейчас не проходят на …»),
телеграм-кнопка сразу, без ожидания, и переименованный ресенд («Попробовать позвонить или прислать
СМС ещё раз»), чтобы он не выглядел рекомендованным путём.

Ключевая правка против первой версии — находка UX-гейта, без которой фича не работала бы вовсе:
сначала я поставил кнопку прямо на экран номера. Человек ушёл бы в Telegram, получил код — и
вернулся туда, где НЕТ поля для ввода. Поле живёт на экране кода, значит и вести надо туда.

**Почему это технически возможно.** Бэкенд пишет код в Valkey ДО вызова провайдера, поэтому при
`sms_send_failed` живая code-сессия уже есть и `/auth/telegram-ticket` сработает. И он же
откатывает кулдаун при неудачной отправке, поэтому `resendIn: 0` — правда, а не UX-уловка.

**Различение по коду ошибки.** `sms_send_failed` (502) → телеграм. `phone_unroutable` (400, заведён
в тот же день) → только текст про номер: телеграм лечит недоступный канал, а не неверный ввод.
До 18.08 оба случая приходили как 502 и были неотличимы.

**Тексты согласия не тронуты** — переиспользованы один-в-один через общий хук
`lib/tgCodeFallback.ts`, а не скопированы: внутри формулировка про передачу номера в зарубежный
сервис, прошедшая legal-гейт (D-73). Две копии однажды разъехались бы — и разъехалась бы та,
которую показывают реже, то есть аварийная.

**Попутно исправлено.** `channelDown` сделан состоянием, а не производным от параметра маршрута:
канал ложится на секунды, и после удачного ресенда экран продолжал бы утверждать «звонок и СМС не
проходят» — врать ровно в момент, когда всё заработало. И сырая сетевая ошибка на экране номера
больше не показывается как есть: у неё английский текст «Network request failed».

**Иерархия экрана (impeccable, после показа владельцу).** Первая сборка была неправильной, и это
видно с одного взгляда на симулятор: в состоянии `sms_failed` у человека НЕТ кода, а экран вёл
пустым полем «0 0 0 0» и залитой кнопкой «Войти», нажать которую нечем, — тогда как единственное
действие, добывающее код, лежало мелкой ссылкой внизу. Порядок переписан: объяснение → БОЛЬШАЯ
кнопка «Получить код в Telegram» → подписанное поле «Код из Telegram» → «Войти» → тихий ретрай.

Заливка всегда у той кнопки, которая реально двигает вперёд: пока кода нет — у телеграма, как
только код введён — у «Войти». Двух залитых кнопок на экране не бывает.

Ритм задан ГРУППАМИ, а не общим `gap: 12`: на равных зазорах объяснение, действие, поле и ретрай
читались шестью равнозначными пунктами.

**Попутно найден и починен баг вордмарка.** На экране кода `SwapLogo` рисовался в несколько
пикселей — при том что компонент общий с экраном номера, где он был нормальным. Виновата
`adjustsFontSizeToFit`: проверено экспериментом на симуляторе (с ней логотип схлопнут, без неё
верен). Кегль теперь СЧИТАЕТСЯ от ширины окна по замеренному отношению ширины слова к кеглю
(3.75 em, снято с рендера), а не отдаётся iOS на подгонку. Побочный выигрыш: результат зависит
только от ширины экрана, поэтому оба экрана рисуют вордмарк одинаково по построению, а не по
стечению обстоятельств.

Там же выправлено центрирование ретрай-ссылки: `alignSelf: 'center'` центрирует БОКС, и длинная
строка, распирая его во всю ширину, выключалась влево. Добавлен `textAlign: 'center'` и
тап-таргет 44pt.

**Открыто (находка UX-гейта, не блокер).** `resend()` не обновляет `channel`, поэтому при смене
канала Sigma на повторе заголовок останется от прошлого.

**Бэкендная часть отказоустойчивости логина НЕ сделана** и остаётся открытой: повтор вызова Sigma
на ошибках соединения (спас бы большинство тех восьми отказов) и маршрут Telegram через уже
существующий KZ-прокси (те два провала в 12:23 — прямые вызовы `api.telegram.org` с РФ-хоста).


---

## D-106 — Энвелоп списка гардероба + общий потолок шкафа (2026-08-19)

**Статус:** `decided`, код в этом же изменении. Шаг 2 порядка сборки
[wardrobe-core.md](architecture/wardrobe-core.md) §8, блокирующая правка №10.

**Решение.** `GET /wardrobe/items` отдаёт энвелоп `{items, total, own_total, counts, limits,
next_cursor}` вместо голого массива. `next_cursor` пока всегда `null`.

**Почему сейчас, а не вместе с пагинацией.** Пагинация нужна не раньше подъёма лимита 50, но
менять форму ответа тогда пришлось бы уже на наполненных шкафах — то есть ровно у тех, кому
подъём и понадобился. Место под курсор занято заранее, чтобы его включение осталось аддитивным.

**Счётчики считает сервер, но живая сетка продолжает считать сама.** Это не забытый провод:
экран обязан учитывать вещи партии, которые ещё летят на сервер (герой-цифра прыгает один раз в
момент тапа — owner 2026-08-15), а сервер о них не знает. Серверные агрегаты станут источником
правды в момент включения пагинации, когда клиентское сведение из полного массива начнёт молча
считать страницу вместо шкафа.

**Агрегаты выводятся из уже загруженных строк, а не отдельным `GROUP BY`** (правка после ревью).
Второй стейтмент в READ COMMITTED берёт свой снапшот: коммит партии между выборкой списка и
агрегатом давал `total`, не равный `len(items)` в одном и том же ответе — а батч и поллинг списка
идут одновременно, это штатный флоу. Плюс лишний round-trip на каждый четырёхсекундный поллинг.
⚠️ Вместе с пагинацией счётчики обязаны стать SQL-агрегатом по всему шкафу.

**Разбивка по сырому `group_key`, а не по бакетам.** Коллапс десяти модераторских групп в пятёрку
живёт в `mobile/src/lib/wardrobe.ts collapseToBucket`. Вторая копия этого правила на сервере
разъехалась бы с первой при первой же правке разбивки, поэтому сервер отдаёт то, что хранит, а
сводит по-прежнему клиент. Ключ `""` — вещь без группы; в `OTHER` его сводит `bucketOf`
(это он делает `?? 'OTHER'`), а не сам `collapseToBucket`, который на неизвестной строке
возвращает `null`. Подключать счётчики к ящикам — только через `bucketOf`. Инвариант: Σ `by_group` + Σ `by_category` == `total` (вещь на полке в
группе не считается — D-94).

**Потолок импорта `wardrobe_max_items = 200`.** До этого капа на импорт из ленты не было вовсе:
`add_feed_item` не принимал лимита, а 50 из D-66 держали только свои фото. То есть размер ответа
списка и число S3-пресайнов в нём не были ограничены ничем.

**Кап висит ТОЛЬКО на импорте и никогда не блокирует свои фото** (правка после адверсариального
ревью). Первая редакция ставила общий потолок на оба пути, и это било мимо цели: человек,
набравший импортом 200 чужих вещей, не мог сфотографировать НИ ОДНОЙ своей при нуле своих из
пятидесяти. Гардероб — про свои вещи, закрывать их чужим избранным нельзя. Отсюда потолок шкафа =
`max_items` + `max_own_items`, и это сознательно.

Сообщение об отказе называет ФАКТИЧЕСКОЕ число, а не потолок: легаси-шкаф, набранный до появления
капа, может быть больше потолка, и «уже 200» при реальных 340 не даёт понять, сколько удалять.
Проверка идёт под `pg_advisory_xact_lock(user_id)` — прецедент и объяснение в
`create_custom_category` того же модуля: без лока двойной тап или ретрай на таймауте пробивает
count-check-then-insert гонкой.

⚠️ Кап ограничивает РОСТ, но не чинит уже накопленные тяжёлые шкафы: `list_items` по-прежнему без
`LIMIT` и по-прежнему пресайнит каждую вещь, причём поллинг дёргает его каждые 4 секунды, пока в
шкафу есть `PENDING`. Это закрывается пагинацией, а не капом.

⚠️ **Число 200 выбрано инженерно, не владельцем** — если оно должно быть другим, меняется одной
строкой в `config.py`.

**Порядок проверок в `add_feed_item`:** идемпотентная ветка ВЫШЕ капа (повтор уже добавленной
вещи на полном шкафу обязан остаться успешным, иначе ретрай клиента превращается в ошибку), сам
кап — до заливки фото (отказ не должен оставлять сироту в S3, как в `add_own_item`).

**Выкат — с ремнём безопасности, а не синхронный** (пере-решение владельца 2026-08-19: «чтобы не
поломать юзеров»). Первая редакция решения предполагала синхронный выкат без совместимости; это
было ошибкой ровно в одном месте — OTA доезжает не ко всем. Второй холодный старт нужен тому, кто
приложение открывает; тот, кто не открывал неделю, остаётся на старом JS сколько угодно долго, и
безусловная смена формы ответа роняла бы ему экран в момент деплоя бэка.

Поэтому защищены обе половины, и порядок деплоя перестал иметь значение:

| | старый бэк | новый бэк |
| --- | --- | --- |
| **старый клиент** | как было | флага не шлёт → получает голый массив |
| **новый клиент** | флаг не понят → массив, клиент сводит сам | энвелоп |

Механика: энвелоп отдаётся ТОЛЬКО по явному `?envelope=1`; клиент этот флаг шлёт всегда и умеет
разобрать обе формы (`toPage` в `mobile/src/api/wardrobe.ts`). Счётчики в клиентской ветке
считаются по тому же правилу D-94, что и на сервере, чтобы форма ответа не зависела от того, кто
его собрал. `limits` в этой ветке НЕ подставляются (поле необязательное): старый бэк их не
присылал, а выдумать число — значит соврать клиенту о лимите.

**Это временно и помечено к удалению.** Флаг на сервере, ветка `toPage` на клиенте и тест
`test_items_bare_array_without_envelope_flag_d106` снимаются вместе, когда сборок без флага не
останется. Все четыре места помечены `D-106`, чтобы их нашли одним грепом.

**Мобильная половина §4.7 (виртуализация) не делалась и не является долгом.** D-95 заменил грид
с чипами комодом с дрилл-ином: на экране одновременно один ящик, десятки ячеек. Решение записано
в `WardrobeAnimatedGrid.tsx` и здесь подтверждается.

**Правки после адверсариального ревью (2026-08-19), кроме уже перечисленных:**

- Флаг `envelope` разбирается мягко: всё непонятное считается «не просили». Объявленный `bool`
  отвечал 422 на `?envelope=` и на `?envelope` без значения — то есть ремень безопасности сам
  ронял бы экран на пустом флаге. Ручка обязана деградировать в старую форму, а не падать.
- Партия добавления прерывается на `wardrobe_full` и показывает текст сервера. Раньше цикл молча
  доедал все кадры, сжигая платную vision-квоту на заведомо обречённых фото, и заканчивался
  «Добавлено 0 из 20 — остальные не получилось» без причины.
- `limits` в ответе пока никем не читаются: остаток в интерфейсе не показывается, в кап человек
  въезжает лбом через 422. Осознанный долг — поверхность остатка проектируется вместе с подъёмом
  лимита.
- `_settings` — снапшот на импорте, поэтому смена любого из капов требует редеплоя, а не только
  правки `config.py`.
- `set_items_order` держит свой `ids[:300]` — второй, независимый лимит на то же множество.
---

## D-107 — Обнаружимость примерки: вход из вещи, префилл, одноразовая подсказка (2026-08-19)

**Статус:** `decided`, код в этом же изменении. Шаг 3 порядка сборки
[wardrobe-core.md](architecture/wardrobe-core.md) §8, блокирующая правка №12 (§3.7 + §4.6).

**Проблема.** Примерку образа — платный флагман — почти невозможно найти. Единственный путь:
догадаться зайти в «Образы» → «+ Собрать образ» → пустой конструктор → набрать вещи в рулетках →
и только тогда появится пилюля «Примерить». Три поверхности, которые о ней рассказывали (слайд
онбординга, подзаголовок строки «Образы», пустой лукбук), **гаснут навсегда после первого
созданного лука** — то есть ровно тогда, когда человек ближе всего к первой попытке.

**Построено три вещи:**

1. **«Собрать образ с этой вещью»** — кнопка в шторке вещи, сразу под фото и названием, до блока
   «Шкаф». Не внизу рядом с «Убрать из гардероба»: там она по весу читалась бы как второстепенное
   действие при деструктивном (UX-гейт).
2. **Префилл конструктора** — `LookComposer` принимает `prefillItemId` и кладёт вещь в её шкаф.
   Драфт при этом НЕ создаётся: лук по-прежнему рождается лениво, при первом размещении, поэтому
   брошенный конструктор не оставляет «трупов».
3. ~~Одноразовая подсказка «Здесь можно примерить образ на себе»~~ — **построена и СНЯТА тем же
   днём по требованию владельца.** Плашка вставала над пилюлями поверх содержимого конструктора и
   выглядела мусором на живом экране. Снята целиком: разметка, стор `store/tryonHint.ts` и его
   тест удалены, мёртвого кода не осталось. Обнаружимость примерки держат оставшиеся два пункта:
   вход из вещи приводит человека в конструктор с уже готовым составом, где пилюля «Примерить»
   видна сразу.

**Кнопка называется «Собрать образ», а НЕ «Примерить», и это не осторожность.** Цепочка примерки
не берёт сумки, аксессуары и одинокую обувь (`CHAIN_ORDER`), поэтому на такой вещи кнопка
«Примерить» привела бы человека в конструктор, где примерить нечем — прямой обман. «Собрать
образ» честна для любой вещи; примерку обещает подпись под кнопкой. Это же снимает запрет §5 п.7
(одна кнопка на два намерения): намерения разнесены на два контрола в последовательности —
кнопка в шторке «собрать», пилюля в конструкторе «примерить».

**Это не кнопка формы, а вход во вторую фичу — и две забракованные попытки провалились именно
потому, что его верстали кнопкой** (владелец 2026-08-19: сначала «тут каша», потом «ещё хуже»).

Первая ставила `Button` между «Название» и «Без фона» — действие разрезало блок правки пополам
(поле → действие → снова поля). Вторая подняла его под фото, и вылезло следующее: чёрная
primary-плита стала самым тяжёлым элементом экрана и встречала человека первой, хотя шторку
открывают ПОСМОТРЕТЬ вещь; две полноширинные кнопки (чёрная сверху, ghost-удаление снизу) зажали
форму с обоих концов; подпись выключена по центру при левом выравнивании всего остального.

**Итог (UX-гейт, третий заход):** строка-действие с шевроном — клон `looksRow` из
`WardrobeScreen`. Тот же смысловой класс задачи («видимый, но не доминирующий вход»), уже
принятый владельцем на соседнем экране, поэтому изобретать вес контрола не потребовалось.
Ведущей иконки нет по тому же разбору, что и там: строка одна, сканировать не с чем, а плашка с
шевроном и так говорит «нажимается и ведёт». Оба симптома второй попытки снимаются весом, а не
позицией: фото остаётся безоговорочно главным, внизу снова ровно одна полноширинная кнопка.

Порядок: фото → строка-действие → hairline-разделитель → сплошной блок правки (название, фон,
шкаф) → удаление с отступом `space.md`. Внизу рядом с «Убрать из гардероба» действие ставить
нельзя — там оно по весу читается как второстепенное при деструктивном (запрет UX-гейта).

**Подпись оставлена, но переехала внутрь строки** (вторая строка, левый край, мелкий кегль) и
уехала в `accessibilityLabel`. Она не декоративная: кнопка называется «собрать», а не
«примерить», именно потому что цепочка не берёт сумки, аксессуары и одинокую обувь — примерку
обещает подпись. Убрать её значит вернуть двусмысленность.

**Заодно:** у переключателя «Без фона / Оригинал» не было лейбла, хотя у «Название» и «Шкаф» он
есть. Добавлен «Фон» — один на обе ветки (тумблер и «фон убрать не вышло»), поле вещи одно.

**Цена перехода.** Сегодня от комода до старта примерки пять целевых действий, и все требуют
заранее знать, что идти надо в «Образы». Теперь: открыть ящик и тапнуть вещь (это человек делает
и так при обычном просмотре) плюс два новых тапа. Реальная цена — **два тапа**, а не пять
действий с нуля.

**Телеметрия.** Добавлен tap-таргет `look_build_from_item` в серверный allowlist
(`CLIENT_TAP_TARGETS`) — без него шаг «замер» не отличит пришедших этим путём от дошедших самим и
не сможет сказать, окупилась ли правка. Событие нейтрально-функциональное, в trust-рамку D-60
укладывается.

**Про гейты и ложную вводную.** PM-гейт вернул `REVISE` с доводом «не рекламируем платное, пока
касса выключена». Довод построен на моей ошибке: я взял `billing_enabled=false` из дефолта
`config.py`. **Касса на проде ВКЛЮЧЕНА** — `GET /billing/products` отдаёт `enabled: true` и живые
пакеты 99/399/990 ₽ за 1/5/15 луков (проверено 2026-08-19). Прод-окружение живёт в Coolify, и
дефолты репозитория о нём не говорят ничего — тот же капкан уже был с `wardrobe_enabled`.
Устаревшие утверждения в §8 документа выправлены. UX-гейт — `APPROVE_WITH_CHANGES`, все правки
внесены.

**Промо-механизм `WARDROBE_TRYON_PROMO_*` остаётся выключенным** — решение владельца не
запрашивалось и не требуется: касса работает, стены без выхода нет.

---

## D-108 — Замер гардероба: журнал носки откладывается, возврат к §3.1 (2026-08-19)

**Статус:** `decided` данными, не мнением. Шаг 4 порядка сборки
([wardrobe-core.md](architecture/wardrobe-core.md) §8) выполнен; полные числа и оговорки — там же,
§2-бис.

**Контекст, без которого числа читаются неверно:** реклама крутится НЕДЕЛЮ, живым людям продукт
доступен неделю. Все 74 аккаунта набраны примерно за это время. Это ранний срез первой недели, а
не приговор фиче.

**Что намерили:** шкаф завели 6 человек из 74, вещей на юзера — медиана **2** (p90 9, макс 15),
порог сборки образа (3 вещи) перевалили 2 шкафа, на пользовательских полках **0** вещей. При этом
гардероб открывают в **21.3% сессий** (127 из 597 за 14 дней).

**Решение 1: §3.2 «журнал носки» откладывается.** Гейты 2026-08-14 разошлись, ядро это или
бэклог, и специально припарковали спор на этом замере («порог не постулировать, а вычитать SQL»).
Медиана 2 — ровно случай, который §4.5 называет мёртвым: «все механики §3 бесполезны на шкафе из
двух вещей». Спор разрешился в пользу позиции PM.
⚠️ Отложено ПО НАПОЛНЕННОСТИ, а не отменено. Замер обязателен к повтору через 2-4 недели, когда у
первой когорты появится время наполнить шкафы. Отменять §3.2 по недельным данным нельзя.

**Решение 2: §3.4 (мост) и §3.3 (образ дня) ждут там же** — оба производны либо от журнала, либо
от наполненного шкафа.

**Решение 3: следующая работа идёт НАЗАД, в §3.1 (дешёвое заведение вещей),** а не дальше по
списку. Наполненность — единственный блокер всего остального, и §4.5 документа предупреждал об
этом заранее. Непостроенным там остаётся: камера в гардеробе (кнопка «Добавить вещи» открывает
только галерею), приём скриншотов через share-sheet, вставка из буфера, полноэкранный набор из
собственной ленты вместо шторки с добавлением по одному тапу. Последнее весомее, чем кажется:
**9 из 23 заведённых вещей пришли импортом из ленты**, то есть треть шкафа набирается именно этим
неудобным путём.

**Побочное наблюдение, влияющее на выбор следующей работы.** Слой пользовательских полок, комода и
расцветок (D-94/D-95/D-99…D-101, построен 15-17 августа) не используется: 0 вещей на полках. Это
не приговор качеству — на шкафу из двух вещей полки не нужны по построению. Но это второй случай
подряд, когда работа уходит в механику поверх шкафа, которого ещё нет.

**Что замер не показал.** Воронка примерки в первой редакции скрипта смешивала примерку ОБРАЗА и
примерку ОДНОЙ ВЕЩИ из ленты (D-55) — разные фичи, разные события. Достоверны только клиентские
шаги: 7 открыли конструктор, 4 нажали «Примерить». Скрипт исправлен; события в базе есть,
следующий прогон покажет.

**Оговорка о выборке.** Шесть шкафов. Всё выше — направление, а не доказательство. Именно поэтому
решения сформулированы как «отложить и перемерить», а не как «отменить».

**Технический долг:** `backend/scripts/wardrobe_baseline.py` и строка `COPY scripts ./scripts` в
`backend/Dockerfile` — временные, живут в образе только ради прогонов с прода. Снять, когда
повторный замер отработает.

---

## D-109 — Пуши: инвентарь готовности и цена выката (2026-08-19, исследование)

**Статус:** `research`, решения о выкате НЕТ. Записано, потому что вопрос «чего будет стоить выкатить
пуши» задавался при живом проде и ответ нельзя держать в переписке.

**RuStore из плана убран** (owner 2026-08-19: «его пока нет» — приложения в RuStore нет). Значит
Android — это FCM, iOS — APNs. Формулировка D-10 «RuStore primary + FCM fallback» этим отменена в
части primary; заготовка `mobile/plugins/withRustorePush.js` писалась под RuStore, от неё
переиспользуются только куски про FCM и `POST_NOTIFICATIONS`.

**Что УЖЕ построено** (первый греп по `push_token|expo_push` этого не нашёл — искать надо по
`device_token`):

| | где |
| --- | --- |
| Таблица токенов устройств, уникальность (user, platform) | `backend/app/models/device_token.py` |
| `POST /push/register`, идемпотентный upsert, валидация платформы | `backend/app/api/push.py` |
| Клиент регистрации токена | `mobile/src/api/push.ts` |
| Запрос Android-разрешения `POST_NOTIFICATIONS` | `mobile/src/lib/registerForPush.ts` |
| Праймер «Не пропусти ответ», один раз навсегда (D-10a) | `mobile/src/components/push/PushPrePrompt.tsx` |

Праймер **уже работает у живых пользователей** и банкует OS-грант заранее — ровно чтобы момент
включения прошёл без трения.

**Чего нет:** нативной зависимости (`expo-notifications`), entitlement `aps-environment`,
`google-services.json`, воркера отправки на бэкенде.

**Главная цена — необратимая, и она не про трудозатраты.** Пуши требуют НОВОЙ НАТИВНОЙ СБОРКИ, а
`runtimeVersion.policy = appVersion` при версии `0.1.0`. Как только выйдет `0.1.1`, все установки
`0.1.0` **навсегда и молча отрезаются от OTA**: обновления целятся в свой runtimeVersion, а старая
сборка о новой сама не узнает (магазина для APK нет; баннер про новую версию — только для тех, кто
ставил с лендинга).

⚠️ **Прямое следствие для очереди работ:** всё, что сделано и ещё не выкачено (D-106 энвелоп, D-107
вход в образ и подсказка, правки копирайта), обязано уехать OTA **ДО** пуш-сборки. Иначе до старых
установок это не доедет вообще никогда.

**Что осталось выяснить** (внешние условия, на момент записи проверяются):
- Android на 6-м дне closed testing в Play, аккаунт персональный: сбрасывает ли новая сборка
  14-дневный отсчёт до продакшена.
- APNs-ключ под ЧУЖИМ индивидуальным Apple-аккаунтом (польский, друг): что можно сделать нашим
  ASC API-ключом, а что обязан сделать владелец аккаунта лично.
- Достижимость FCM и APNs с сервера в РФ; годится ли существующий казахстанский egress-прокси;
  152-ФЗ по передаче токена и текста.

**Связь с бейджами непрочитанного (текущая таска).** Работы не конкурируют, а складываются: пуш —
уведомление одноразовое (пришло, смахнул, забыл), а признак «тебя ждут» обязан пережить смахивание.
Серверный счётчик непрочитанного, который строится для бейджа, — это ровно то число, которое потом
поедет цифрой на иконке приложения. Бейджи — фундамент, пуш — второй канал доставки поверх него.

---

## D-110 — Непрочитанные сообщения в сделке: видно, не заходя в чат (2026-08-19)

**Статус:** `decided`, код в этом же изменении. Гейты: `product-manager`, `business-analyst`,
`ux-researcher` — все три APPROVE_WITH_CHANGES, правки внесены.

**Жалоба владельца:** «Когда отдающий принял мой запрос и чего-то написал — я вообще никак не вижу,
что он мне написал, пока не зайду в чат специально».

**Диагноз точнее жалобы:** сигнала не было ВООБЩЕ. WS-событие клалось в бридж `store/chat.ts`,
который держит одно последнее сообщение и роняет его, если экран чата не смонтирован (это его
задокументированный дизайн — «re-fetched on next open»). Список сделок подписан только на смену
статуса, не на сообщения. Тоста на `deal:message` не было. `tabBarBadge` не встречался в проекте ни
разу.

### Что построено

**Серверное состояние прочтения** — потому что владелец просил признак, который переживёт появление
пушей, а пушу нужен серверный счётчик для цифры на иконке; плюс переустановка и второе устройство.

Пара колонок на `deals`: `giver_read_up_to` / `receiver_read_up_to`. **ID последнего прочитанного
сообщения, а не время** (гейт BA): индекс `ix_chat_deal_id (deal_id, id)` уже есть и покрывает
сравнение без новой миграции; курсор чата тоже по `id`; два `created_at` теоретически могут
совпасть, два `id` — никогда. **Не FK**: `purge_chats` физически удаляет сообщения через 90 дней,
и FK заставил бы либо ложно откатывать знак, либо учить ретеншн про сделки.

**Не считаются непрочитанными:** системные сообщения (`sender_id IS NULL`) — иначе счётчик
загорался бы сам в момент `accept()`, до первого слова человека; и собственные — защита структурная,
а не через порядок операций.

**Счётчик — один агрегат на весь список**, не запрос на строку: список сделок перезапрашивается на
каждом фокусе экрана. Роль (giver/receiver) разруливается `CASE` внутри SQL.

**Отметка прочтения** — `POST /deals/{id}/chat/read`, идемпотентная через `GREATEST`: повторный или
гоняющийся вызов не откатывает знак назад, поэтому счётчик не уходит в минус и не залипает. Лока не
нужно, это не денежная мутация.

### Два инварианта, которые нельзя нарушать

⚠️ **Водяные знаки НЕ читаются в `deal_timeout.py` и `rating_service.py`.** Если «не прочитал»
начнёт продлевать дедлайн, получатель, которому выгодно тянуть время, узнает, что не открывать чат —
рабочая стратегия. Таймеры T5/T6 считаются от `accepted_at`/`giver_confirmed_at` и активность чата
не смотрят. Поле наблюдательное, как `post_dispute_available`.

⚠️ **Никогда не отдаётся контрагенту.** Тик «прочитано» как в мессенджерах превратил бы передачу
вещи между малознакомыми людьми в социальный трекинг («видела и молчишь») и создал бы споры,
которых сейчас нет. Владелец просил видеть, что ЕМУ написали, а не показывать другому, что он
прочитал. `unread_count` строго self-only, WS-эха на прочтение нет.

### Три уровня видимости на клиенте

| Где | Что | Почему так |
| --- | --- | --- |
| Таб «Избранное» | **точка**, не число | Рядом уже висит пилюля «Сделки N» про входящие заявки. Две цифры разного смысла в одном месте нечитаемы; точка отвечает на «загляни», а сколько и куда — говорит строка |
| Строка сделки | **число** у превью | Вернувшись через пару дней, по нему решаешь, в какую переписку зайти первой. Привычный по мессенджерам паттерн. На завершённой сделке не рисуется — там чат уже квитанция |
| Момент прихода | **тост**, если приложение открыто и ты не в этом чате | Немедленность; стойкость даёт бейдж |

**Текста сообщения в тосте НЕТ.** Прецедент строкой выше в том же файле: «No requester PII in the
ambient toast». Чат сделки — это адрес, время встречи, бытовые детали, а телефон может лежать
открытым на людях.

**Тост ведёт в список сделок, а не прямо в чат:** маршрут `DealChat` принимает объект сделки
целиком, у WS-кадра его нет, а догрузка из обработчика тоста — async в жесте. В списке человека
встречает счётчик на нужной строке, цель достигнута. Тот же приём, что у тоста «Хотят забрать».

**Подавление в открытом чате:** `activeDealId` в `store/chat.ts`, ставится `useFocusEffect`
экрана. Сообщение, которое человек видит живьём, не даёт ни тоста, ни счётчика.

**Прочитано = открыл экран.** Скролла до конца не требуем: список инвертированный, новейшее
сообщение и так первое видимое. Попытка быть умнее оставила бы счётчик гореть там, где человек
ждёт, что он погаснет.

### Миграция бэкфиллит «всё прочитано»

Оставить дефолт `0` значит в день деплоя зажечь счётчик у КАЖДОЙ живой сделки с перепиской — все
прошлые сообщения партнёра, которые люди давно видели (иначе сделка не дошла бы до своего статуса).
Ложная тревога на новом доверительном сигнале — худший первый опыт с фичей, ровно то, от чего она
должна защищать.

### Что осталось за рамками (гейт PM, сознательно)

Конфиг-флаг на выключение внутриаппных уведомлений и три новых события телеметрии
(`message_sent` / `message_read` / лаг между ними) — не построены. Флаг не нужен, пока канал один;
события имеет смысл заводить вместе с пушами, когда появится с чем сравнивать. Записано, чтобы не
считалось забытым.

---

## D-111 — Гео-обфускация ключуется на владельце: триангуляция закрыта (2026-08-20)

**Контекст.** Полное security-ревью (см. [security-review-2026-08-19.md](security-review-2026-08-19.md))
нашло HIGH в `services/geo.py`. Точка самовывоза приватна, наружу отдаётся круг 400 м «примерно
здесь» со смещённым центром — но смещение вычислялось от **(владелец + округлённая точка)**.

**Почему это текло.** Любой вход, меняющийся между вещами владелицы, порождает независимые образцы,
а независимые образцы пересекаются. `PATCH /items/{id}/geo` разрешает двигать пин, каждая новая
ячейка сетки давала свежее смещение, а `_OFFSET_MIN_M=140` / `_OFFSET_MAX_M=260` — публичные
константы в коде. Значит каждый круг сообщает не «где-то в круге», а «в кольце шириной 120 м, и
точно не в центре». Пересечение колец: при ~5 вещах и разбросе пинов ±60 м медианная ошибка —
**76 м** вместо обещанных 400. Это один-два подъезда, аудитория преимущественно женская, продукт
гиперлокальный.

Это второй заход на ту же грабли: до этого ключевали по `item_id`, и смещения усреднялись в правду.

**Решение.** Ключ — **только `owner_id`**. Сколько бы пинов владелица ни поставила и как бы далеко
их ни двигала, вектор смещения один. Пересекать нечего.

**Принятый остаток (осознанно).** (1) Одно кольцо всё ещё сужает область до ~15 га против 50 га у
честного диска 400 м — это проектный предел схемы, не регресс. (2) Кто узнал ОДНУ настоящую точку
вне системы (реальная встреча на передаче), вычисляет смещение и снимает обфускацию с остальных её
пинов. Размен сознательный: требует физического контакта и раскрывает в основном то, что контакт и
так раскрыл, тогда как триангуляция была пассивной, масштабируемой и не требовала ничего, кроме
публичного API.

**Поведение.** Круги у **уже опубликованных** вещей переезжают — владелец принял это явно
(«не страшно, если это решает вопрос безопасности», 2026-08-20). Ничего не хранится, смещение
считается на лету, миграции не нужно.

**Тест.** `test_offset_is_identical_across_all_of_an_owners_pins_anti_triangulation` — четыре пина
от соседнего дома до другого конца города обязаны дать один вектор (допуск 1 м — округление выдачи
до 6 знаков). На старой схеме тест краснеет с разбросом 371 м.

---

## D-112 — Откат миграций не поддерживается; путь восстановления — бэкап (2026-08-20)

**Контекст.** Ревью показало: `alembic downgrade base` проходит, но оставляет осиротевшие enum-типы,
после чего `upgrade head` падает на дубликате и база остаётся заклиненной. Хуже: откат ниже
`b3d5f7a9c1e2_billing_d55` **удаляет таблицы `payments` и `tryon_credits`** — историю реальных
платежей. CI гоняет только `upgrade` на пустой базе, поэтому этого никто не видел.

**Решение — не чинить.** Прод так не откатывают: при аварии восстанавливаются из бэкапа. Починенный
`downgrade` создал бы худшее из возможного — **ложную уверенность**, что откатиться ниже кассы
безопасно. Опасность не в отсутствии задней передачи, а в том, что она выглядит рабочей.

Вместо этого: факт зафиксирован здесь и в шапке
[operations/backups.md](operations/backups.md), а сама инструкция по бэкапам написана и
приоритизирована (Coolify, ежедневно, в отдельный S3-бакет, с обязательной проверкой
ВОССТАНОВЛЕНИЯ, а не только наличия файла).

**Что важно помнить помимо базы.** Бэкап Postgres не содержит ни фото (S3), ни переменных окружения
(живут только в UI Coolify). Отдельно критична **`PHONE_HASH_SALT`**: её потеря необратимо ломает
сверку псевдонимизированных телефонов (D-32) — старые `pseudo:<hmac>` больше никогда не сопоставятся
с номером. Подробности и чек-лист — в backups.md §3.

---

## D-113 — Журнал привилегированных действий модератора (2026-08-20)

**Контекст.** Security-ревью (M-3) нашло: журнала не существовало **вовсе**. Коррекция баланса,
бан, takedown, снос посевного аккаунта, выдача seed-токена оседали только в логе приложения — Loki
старит его за 30 дней, и он же выдаётся наружу ручкой `GET /admin/logs/dump`. При этом вход в CRM
идёт по **общему паролю** (D-49): если операторов станет двое, различить их нечем в принципе.

**Решение.** Таблица `admin_audit_log`, append-only, миграция `e4b2c9d71a83`. Одна точка записи —
`services/audit_service.record()`, пишет в ТУ ЖЕ транзакцию, что и само действие (свой commit
означал бы «действие откатилось, а запись осталась» — журнал, которому нельзя верить).

**Что пишем — закрытый и намеренно узкий список:** `BILLING_ADJUST`, `USER_BANNED`,
`ITEM_TAKEDOWN`, `SEED_ACCOUNT_DELETED`, `SEED_TOKEN_ISSUED`, `NOTIFY_TARGET_DELETED`,
`CHAT_PHOTO_REMOVED`. Только необратимое и денежное. Просмотры, выгрузки и одобрения модерации не
пишем: они обратимы, а шум обесценивает журнал — искать в нём станет некому.

**Поля:** `moderator_id` (FK `SET NULL` — удаление учётки модератора не имеет права стереть историю
его решений), `moderator_ip` (единственное, что различает операторов при общем пароле),
`action`, `target_type`/`target_id` (**без FK** — строка обязана пережить удаление своей цели, иначе
журнал теряет самые интересные записи), `reason` (свободный текст, режется по 500 символов ДО
вставки), `amount` + `balance_before`/`balance_after` для денежных, `created_at`.

**Гейт `legal-advisor` (2026-08-20) — ключевые ответы:**

- **Срок хранения — 1095 дней (3 года)**, по общему сроку исковой давности (ст. 196 ГК РФ). Это
  верхняя граница, за которой у записи нет цели. Меньше (90/365, по аналогии с чатом) подрезало бы
  ровно то, ради чего журнал заводится: споры по бану и балансу всплывают не в первый месяц.
  Бессрочно — хранение без цели (ст. 5 ч. 7).
- **Запись НЕ чистится при удалении аккаунта затронутого пользователя.** Основание обработки у
  журнала своё (ст. 6 ч. 1 п. 7, законный интерес) и не совпадает с основанием обработки профиля;
  запись о бане — это в первую очередь запись о РЕШЕНИИ ОПЕРАТОРА. Ретроактивная зачистка
  противоречила бы самой цели: учёт решений обязан переживать попытку «замести следы». Деанонимизация
  происходит сама собой — `target_id` ссылается на внутренний `User.id`, а `pseudonymize_phones`
  (D-32) через 30 дней превращает телефон в `pseudo:<hmac>` и обнуляет имя/город/координаты.
- **Лимит на `reason` — не стилистика.** Без потолка модератор скопирует туда кусок переписки или
  телефон, и это создаст ВТОРУЮ копию тех же ПД с горизонтом 3 года, поверх уже принятых окон
  (чат 90 дней, фото чата 30). Ссылаться следует на `deal_id`/`message_id`.
- **Проактивно уведомлять субъекта не нужно** — обязанность ст. 18.1 закрывается раскрытием
  практики в Политике; по запросу (ст. 14) запись входит в объём ответа.

**Заодно (tester-gate):** удаление ПОСЛЕДНЕГО включённого адресата ops-уведомлений теперь
запрещено (409). Такой же гард уже стоял на пасскеях; здесь его не было, а отвал всего алертинга
проявляется тишиной — тем, что невозможно заметить.

**Ретеншн:** проход `purge_admin_audit` в `workers/retention.py`, якорь — `created_at` записи.

**Осталось владельцу:** добавить абзац в Политику на swapswap.ru/legal/privacy — цель, основание
(ст. 6 ч. 1 п. 7), состав, срок 3 года и явная оговорка «не удаляется при удалении аккаунта
пользователя, в отношении которого применено действие». Текст — в отчёте ревью.

---

## D-114 — Редактирование вещи из «Моих вещей» (2026-08-21)

**Запрос владельца:** «переходим к эпику редактирования шмотки из экрана моих шмоток. в моем
представлении при нажатии на три точке должно вылезать две опции - редактировать и удалить. на
редактировании тебя кидает за экран загрузки шмотки где все заполненой этой шмоткой - сохранение
отправляет на ре-модерацию».

Это отложенный **B-39 Phase 2**: в 2026-07 гейты PM+ux одобрили сплит (Phase 1 — показать
существующие resubmit/delete; Phase 2 — полноценная правка, «свой гейт PM+BA»), и владелец выбрал
Phase 1. Гейты прогнаны заново 2026-08-21 — `product-manager`, `business-analyst`, `ux-researcher`,
все три вернули REVISE с вопросами, ответы на которые ниже.

### Что проверили руками (и что при этом развалилось)

**Экономика правки ACTIVE-вещи — не проблема, вопреки первому впечатлению.** ux-гейт требовал
каскадного возврата баллов заинтересованным. Такого случая не существует: `deal_service.request`
в той же залоченной транзакции уводит вещь в `PENDING_ACCEPTANCE`, а `HOLD` ставится ещё позже, на
`accept`. У вещи в ленте замороженных чужих баллов быть не может, и сделочные статусы в allow-list
не входят.

**Гейт ошибся, потому что читал CLAUDE.md.** Там в «Экономике баллов» до сих пор написано «свайп
вправо → `Interest(ACTIVE)` + `HOLD`». Код живёт по D-18 больше года: свайп вправо кладёт в
избранное, модели `Interest` нет вовсе. Спека врала в самом чувствительном разделе — поправлена
этим же решением.

**72ч-метрика уже защищена.** `activated_at` ставится только на ПЕРВОЙ активации
(`models/lifecycle.py`) и на пересдаче не сбрасывается, а ликвидность считается от него. Правкой
вещь не «омолодить» — риск, которого опасался PM-гейт, закрыт полтора эпика назад.

**Гонка с воркером закрыта эпохами.** `moderation_epoch` растёт на каждом входе в PENDING, вердикт
сверяет его под локом. Условие — новый путь ОБЯЗАН идти через `_stamp_pending`, то есть через тот
же `resubmit_item`.

### Решения

1. **Один эндпоинт, а не новый `PATCH`.** Правка въехала в `POST /items/{id}/resubmit`: там уже
   живут порядок локов, эпоха, запрос по живым сделкам, восстановление категории (D-44) и
   ре-валидация размера (D-52). Вторая копия этого аппарата разъехалась бы багами — ровно так уже
   было, см. историю в комментарии к проверке живой сделки.
2. **Allow-list: `ACTIVE`, `REJECTED`, `NEEDS_REVIEW`.** `PENDING` — нет (вердикт по этим снимкам
   уже считается; в меню пункт просто не показываем). Сделочные и терминальные — нет.
3. **«Умный пасс» вместо полной лестницы на каждую правку** (выбор владельца из двух предложенных).
   Вещь уходит на проверку ВСЕГДА, как он и просил, но воркер смотрит, что изменилось: фото и
   категория те же, что у действующего одобрения → только дешёвый текстовый скрин (B-40, Haiku),
   состояние и цена переносятся с строки, вещь возвращается в ленту за секунды. Иначе — лестница
   целиком. Цена правки текста стремится к нулю против ≈$0.05 среднего и ≈$0.22 худшего пасса
   (cost-guard, `config.py`).
4. **Дешёвый проход возможен ТОЛЬКО из ленты.** Без этого условия вещь, отклонённая за фото,
   правила бы одно слово в описании и проезжала в ленту мимо модели. Отказ снимается только тем,
   что его вызвало.
5. **Бюджет попыток не тратится на правку живой вещи.** `resubmit_count` заведён как
   анти-инъекционный лимит на ОТКЛОНЁННУЮ вещь (B-53) — и остаётся им: пересдача после отказа
   по-прежнему списывает попытку, включая clarify-тап. Списывать те же три за «поправила описание»
   значило бы оставить хозяйку без бюджета ровно тогда, когда вещь реально отклонят. Трату на
   правку ограничивает суточная квота загрузок, общая на create + resubmit.
6. **Состояние в правке — только для чтения** (решение владельца). `declared_condition` иммутабелен
   с B-05 и служит якорем анти-фарма: модель сверяет заявленное со снимком и умеет понизить. Дать
   его перебирать — значит дать подбирать баллы, пока не выпадет цифра побольше. Это отдельное
   решение по экономике, в этот эпик не входит.
7. **Категория и размер редактируемы.** Смена категории двигает цену (D-02), поэтому она всегда
   тянет за собой полную лестницу: новую категорию обязана подтвердить модель по снимку.
8. **Гео в правку не входит.** У точки передачи своя ручка (`PATCH /items/{id}/geo`), и подставить
   её в форму нечем: бэкенд не отдаёт настоящие координаты никому, включая владелицу — только
   обфусцированный круг (B-55). Пин при правке сохраняется нетронутым.
9. **Состав фото — позициями, а не ключами.** Клиент присылает `keep_photo_idx` (какие из уже
   загруженных кадров остаются, в нужном порядке) плюс новые файлы. Ключей у клиента нет вовсе, в
   `ItemRead.photos` лежат presigned-URL'ы; позиция вдобавок ограничена собственным набором вещи,
   так что подставить чужой кадр невозможно в принципе.
10. **Аналитика.** `item_resubmitted` получил `source` (`owner_edit` / `reject_recovery`) и
    `pass_kind`. Без метки добровольные правки попали бы в числитель воронки «отказ → пересдача →
    результат», под которую эта воронка и строилась.

### Заодно починено: фото-сироты в S3

`_store_photos` при замене кадров никогда не удалял старые ключи, а `purge_item_photos` подбирает
только то, что лежит в массиве на момент терминала — подменённого снимка там уже нет. То есть
**каждая замена фото с самого начала оставляла кадр человека в публичном бакете навсегда**. На
пересдаче отклонённых вещей это было редким событием; правка живой вещи сделала бы течь на порядок
шире. Теперь `resubmit_item` возвращает выпавшие ключи, и роутер удаляет их после коммита
(best-effort: мусорный ключ не должен ронять сохранение).

### UI

Кебаб «•••» на карточке открывает меню с двумя действиями вместо мгновенного удаления.

**Меню привязано к кнопке, а не выезжает снизу** — и к этому пришли не сразу. Первая версия жила
вариантом `AppDialog`, по вчерашнему правилу «должна быть шторка, а не +1 новый паттерн». Владелец
сразу спросил, почему тултипа нет, и был прав: тап приходится по «•••» в правом верхнем углу
карточки, а список открывался у нижнего края экрана — палец и взгляд едут через весь экран ради
двух пунктов. Разделение получилось честнее прежнего: **шторка отвечает за ВОПРОСЫ** («убрать
вещь?» — на него надо ответить, и он вправе занять центр внимания), **меню — за выбор действия**,
и оно обязано появляться там, где стоит кнопка. `AnchoredMenu` на RN `<Modal>` (шторка не умеет
вставать в произвольную точку), геометрия считается ДО первого кадра из собственных стилей —
замер по `onLayout` дал бы видимый прыжок; у нижнего края экрана меню разворачивается вверх.

Две правки по итогам первого показа: **у меню нет заголовка** (название вещи дублировало строку в
сантиметре над ним — у шторки заголовок нужен, она приезжает вне контекста, а у привязанного меню
контекст это сама позиция) и **поверхность чисто белая с лёгким затемнением фона**: `surface` —
цвет самой карточки, а фирменная тень розовая и мягкая, то есть цвета страницы, и меню на пудровой
бумаге не читалось вовсе.

Порядок пунктов авторский: сортировка вопроса вытолкнула бы «Убрать вещь» над «Редактировать» —
редкий деструктив над частым безопасным. Кнопки «Отмена» нет: тап мимо уже значит «передумал».

Деструктив набран токеном `danger` (#b23a48). Здесь я сначала ошибся: со слов ux-гейта записал,
что «красного в палитре нет», и покрасил удаление глубокой розой. Токен есть, заведён ровно под
деструктивные действия и уже так работает в листе действий по фото в чате
(`ChatPhotoActionsSheet`). Роза при этом означает «беру» — красить ею удаление значило размывать
цветовой закон.

Подсветка нажатой строки идёт ВПЛОТНУЮ к краям карточки, без вертикальных полей: с полями
прямоугольная заливка вставала внутрь скруглённого меню, оставляя над собой белую полоску, и
читалась как баг. `overflow: hidden` режет её по радиусу — как в системных меню.

**Заодно:** такой же обманный кебаб висел в конструкторе образов — «•••» вёл прямо в подтверждение
удаления. Там действие ровно одно, поэтому меню из одного пункта не заводили, а назвали кнопку
тем, что она делает (иконка корзины).

Правка открывается ОТДЕЛЬНЫМ роутом `EditItem` с тем же `UploadItemScreen`, а не тем же
смонтированным инстансом таба «Отдать» — иначе она молча затирала бы недописанный черновик новой
вещи. В режиме правки нет рамки «что можно отдавать», автоопределения по фото, точки передачи и
церемонии «Спасибо, что отдаёшь» (она про отдачу, а не про исправленную запятую). Выход с
несохранённым спрашивает через `showDialog`, а не `confirmDialog`: у последнего свайп по шторке
неотличим от «Не сохранять», то есть жест закрытия ВЫБРАСЫВАЛ бы правки.

**Тесты:** `backend/tests/test_item_edit.py` — 12 штук, из них сторожевые: отказ не снимается
правкой текста, бюджет восстановления не тратится, дешёвый проход не ходит в vision, устаревшее
одобрение отбрасывается эпохой, позиция вне диапазона отбрасывается.

---

## D-115 — Камера в гардеробе: системная, серия отложена (2026-08-21)

**Запрос владельца:** «давай делать камеру». Следующий шаг после замера 19.08 (§2-бис
[wardrobe-core](architecture/wardrobe-core.md)): шкаф завели 6 из 74, медиана 2 вещи, наполнение —
единственный блокер всей ветки гардероба.

**Почему камера, а не буфер/share-sheet/каталог** (PM-гейт советовал начать с буфера): все
остальные источники §3.1 требуют, чтобы **фото уже существовало**. Камера единственная его
создаёт — и ровно она отвечает сценарию «разбираю шкаф, вещи лежат передо мной, в фотоплёнке их
нет». Отдельно: PM строил приоритет на том, что камера «требует новой сборки за разрешение» —
это неверно, `cameraPermission` объявлен в `app.json` и едет в текущей сборке (камера уже
работает в чате и на аватаре), так что вариант А летит по OTA.

### Развилка, которую решал владелец

| | А — системная камера | Б — своя камера (`expo-camera`) |
| --- | --- | --- |
| Тапов на вещь | ~3 (затвор → «оставить» → «снять ещё») | 1 (только затвор) |
| Что это по сути | одиночное добавление по кругу | серия: камера не закрывается, лоток снизу |
| Доставка | OTA, сразу | новая зависимость + гейт лицензии + нативная сборка + ревью сторов |

**Решение владельца: А. Б — в бэклог** (записан в §3.1 wardrobe-core).

Довод за А не «дешевле», а «дешевле ПРОВЕРИТЬ»: шкаф завели шесть человек, и гипотезу «камера
двигает наполнение» разумнее проверить тем, что доезжает сегодня, чем вкладываться в сборку и
ревью до первых чисел. Если замер покажет, что камерой пользуются и упираются в трёхтаповость —
Б окупается данными, а не догадкой.

⚠️ **А честно НЕ является серией**, и подавать его так нельзя ни в текстах, ни в отчётах.

### Что сделано

- `shootItemPhoto()` в `lib/pickItemPhotos.ts` — один кадр, тот же `assetToJpegFile`, что у
  галереи. Отказ в разрешении возвращается **различимо**: `once` (можно переспросить) против
  `blocked` (система больше не спросит).
- Первый экран `AddWardrobeSheet`: вместо пунктирного квадрата, который молча открывал галерею, —
  два источника словами, камера первой. Единая точка входа «Добавить вещи» сохранена (owner
  2026-07-23: «одна кнопка, оба пути внутри»).
- Кадр с камеры идёт в СУЩЕСТВУЮЩИЙ одиночный флоу: детект D-67, шкаф, название. Своей формы у
  камеры нет — быстрый ввод не должен превращаться в анкету.

### Закрыто попутно — три дыры, найденные гейтами

1. **Тупик с разрешением.** `Linking.openSettings` и `canAskAgain` не встречались в проекте
   **нигде**: отказал в камере один раз — и кнопка молча перестаёт работать навсегда (аватар,
   фото в чат). Для второстепенного действия терпимо, для основного способа завести вещь — нет.
   Теперь на `blocked` показывается диалог с «Открыть настройки».
2. **Поворота кадра в гардеробе не было.** В ленте он с 2026-08-01 («снятое боком нечем было
   поправить, приходилось перефотографировать»). При галерее это не болело — человек видит превью
   до выбора; с камерой кривой кадр становится обычным делом. `rotateJpeg` протянут в шторку.
3. **Аналитики на добавление в гардероб не было вовсе** — ни одного события. То есть нечем
   отличить камеру от галереи от импорта, то есть нечем проверить работу над наполнением: ровно
   та ошибка, из-за которой пришлось заводить отдельный замер. Добавлен tap-таргет
   `wardrobe_add_photo` с `props.source` = `camera` | `gallery_single` | `batch`. Значение обязано
   лежать в `CLIENT_TAP_TARGETS` на бэке, иначе событие молча дропается — на этом уже потеряли
   неделю событий по слою Kids.

**Бэкенд:** одна строка в allowlist. Контракт `POST /wardrobe/items` не менялся.

## D-116 — Погода: OpenWeather One Call, запрос по городу, сортировка вместо фильтра (2026-08-24)

**Статус:** `decided` (owner-directed). Часть §3.3-owner в
[wardrobe-core.md](architecture/wardrobe-core.md). Источник построен, таблица порогов — из
[ресёрча](research/weather-thresholds-2026-08-24.md) + [гендерной калибровки](research/weather-gender-calibration-2026-08-24.md).

**Зачем.** Гардероб подбирает одежду по погоде — и не только на экране «что надеть сегодня»:
владелец уточнил, что погода нужна и когда человек просто собирает образ руками, «никто не пойдёт
собирать зимние образы летом». То есть это линза на весь шкаф, а не фича одного экрана.

**Вендор — OpenWeather.** Сравнивались трое:

| | бесплатно | коммерческое использование | наш объём |
| --- | --- | --- | --- |
| Яндекс.Погода | 7 дней | дальше **50 000 ₽/мес** | отклонён по цене |
| Open-Meteo | есть | **запрещено** на бесплатном; $29/мес | платили бы за лицензию, не за объём |
| **OpenWeather One Call** | 1000 вызовов/сутки | разрешено (ODbL) | 720/сутки — влезает |

Решал не объём, а лицензия: по трафику мы помещались всюду.

**Одним запросом, не двумя.** Взят One Call, а не классические ручки `2.5`: он отдаёт текущую
погоду и дневной ход за один вызов, то есть 30 городов × 24 = **720 в сутки** против 1440 у пары
«weather + forecast». Это внутри бесплатной тысячи, вдвое дешевле по квоте и проще в коде — не надо
вылавливать сегодняшние точки из пятидневного прогноза. Плюс `2.5` местами объявлены устаревшими.
Кап аккаунта выставлен владельцем на 2000/сутки: худший случай ограничен ~$1.5 в день.

**Потолок по географии — 41 город, и он не в коде.** Тариф One Call считается по СУТКАМ, а не по
месяцам, как старые `2.5`. При часовом кэше каждый город стоит ровно 24 вызова в день, значит
бесплатная тысяча кончается на 1000 ÷ 24 ≈ 41 городе; сейчас в `CITY_CENTERS` их 30. Строчка в
списке городов выглядит безобидно, но сорок вторая переводит погоду на платный счёт — расширение
географии дальше сорока это решение про деньги, а не про геоданные.

**Окно подбора — ближайшие 8 часов** (owner, 2026-08-24), а не календарные сутки. Человек
одевается на выход: в девять утра ему важно, что будет до вечера, а не то, что в одиннадцать
ночи ударит минус. Отсюда же поправки на дождь и ветер считаются по ХУДШЕМУ за окно, а не по
текущей минуте — сухо сейчас и ливень в три часа дня это зонт, и переспросить человек не придёт.

**Таблица порогов — одна, а не два слоя.** Первая редакция ресёрча (базовые кривые + гендерная
калибровка поверх) приёмку не прошла: композиция давала двойной счёт и выносила верхнюю одежду на
1-е место из 11 при +30 с грозой — ровно тот антипаттерн, о котором предупреждал сам ресёрч.
Переделка ([v2](research/weather-thresholds-v2-2026-08-24.md)) вшила гендер в ось температуры одним
сдвигом. Порог премии за слои под восьмичасовое окно пересчитан: 5 °C вместо 7 °C (окно ловит
медианно ~70 % суточного размаха).

**Три отступления от v2, найденные прогоном по сетке** перед реализацией. Ресёрч проверял
инварианты аналитически по сегментам; сетка −30…+40 с шагом 0,1 при всех сочетаниях модификаторов
дала три нарушения на стыке премии с огибающей — там, где аналитика смотрела на слагаемые
по отдельности. У премии убран нижний гейт (он ломал монотонность: куртка РОСЛА при потеплении
с +3 к +5), верхний спад растянут с 2 до 3 °C, поправки суммируются с потолком на категорию
(свободное сложение дождя, снега и ветра разгоняло скачок до 1,34 балла на 0,1 °C при пределе 1,0).
После правок все восемь инвариантов держатся, максимальный скачок 0,85. Подробности — §I ресёрча.

**Числа не заперты тестами, свойства заперты.** Ресёрч сам называет числа калибровочными — их
будут двигать по живым данным. Тесты держат то, что двигать нельзя ни при какой калибровке: верхняя
одежда не всплывает в жару, аксессуары не проваливаются в мороз, оценка не прыгает от сотой доли
градуса.

⚠️ **Новая группа в таксономии = правка весов.** Погодная сортировка ключуется на `group_key`, и
таблица кривых перечисляет группы поимённо. Группа, которой там нет, не роняет запрос и не пишет в
лог — она молча получает нейтральные 50 и навсегда встаёт посередине выдачи при любой погоде.
Рассинхрон `_ALLOWED_GROUP_KEYS` и `_CURVES` ловит тест, но согласовать восемь опорных точек новой
кривой с соседними всё равно придётся руками: инварианты проверяются по ВСЕЙ таблице разом. Тонкая
категория внутри существующей группы и пользовательская полка (D-94) весов не трогают.

**Запрос по ГОРОДУ, не по координатам человека.** Для подбора одежды разницы нет (+27 в Казани
везде +27), зато точка пользователя не уезжает наружу вовсе. В провайдера идёт центроид города из
`geo.CITY_CENTERS` — публичная константа, одинаковая для всех жителей города. Следствие: 152-ФЗ
здесь не задет, ПД не передаются, DPA не нужен.

**Кэш на город, час.** Все обращения читают кэш; наружу уходит один вызов в час на город
независимо от числа заглядываний. Без этого «погода на каждый чих» разорила бы квоту.

**Погода — украшение, а не условие работы.** `weather.get()` никогда не бросает: провайдер лёг,
ключ протух, сеть отвалилась — возвращается `None`, и вещи показываются в обычном порядке. Есть
подстилка протухшим ответом: погода часовой давности полезнее её отсутствия.

**Сортируем, а не прячем (owner-решение).** Вещь не по сезону уезжает в конец, но остаётся на
месте. Причина — гардероб ещё и хранилище: человек, у которого в июле исчезла половина шкафа,
читает это как «где мои вещи?», а не как заботу. Это тот же антипаттерн, что кардиган в жару,
только с другой стороны: слишком усердный фильтр ломает доверие не хуже.

**Ощущаемую температуру НЕ считаем сами.** Ресёрч предлагал формулы NWS/MSC 2001 и Rothfusz, но
провайдер отдаёт `feels_like` готовым, с ветром и влажностью. Своя реализация означала бы два
разных определения одной величины в одном продукте — и расхождение ровно там, где принимается
решение.

**Обязательство по лицензии:** ODbL требует ВИДИМОЙ атрибуции там, где виден результат. Пока
показываем только порядок вещей — вопрос спорный; выведем температуру строкой — кредит обязателен.
Владелец принял, размещение отложено («кредит засунем куда-нибудь позже»).

**Достижимость из РФ** проверена владельцем — работает без прокси. Если это изменится, есть рельс:
`egress_proxy_url` (KZ-узел, через него ходят Anthropic и fashn), провайдер его уже поддерживает.

**Ключ** живёт в окружении (`WEATHER_API_KEY`), в репозиторий не попадает. Пока переменной нет,
работает стаб.

**Гейт `license-engineer` не прогонялся:** первый запуск был отменён вместе с Яндексом, повторный
владелец не запрашивал. Лицензионные условия (коммерческое использование, атрибуция, кэширование)
проверены по документации вручную и записаны выше.

---

## D-117 — Постоянное фото модели для примерки: хранение, согласие, оферта (2026-08-25)

**Статус:** `decided` (owner-directed). Часть §3.3 в
[look-of-the-day.md](architecture/look-of-the-day.md).

**Что изменилось по существу.** До этого фото тела загружалось под КАЖДУЮ примерку и удалялось
сразу после результата. Теперь человек может один раз выбрать модель — своё фото либо одну из пяти
готовых фигур — и она используется для всех последующих примерок и для карточек образа дня.
Причина: владелец забраковал карточки из вырезок («как ни сделай, выглядит некрасиво»), а
рендерить на теле, переспрашивая фото каждый раз, невозможно.

**Биометрия? Нет.** Гейт `legal-advisor`: решающий признак ст. 11 152-ФЗ — использование данных
ОПЕРАТОРОМ для установления личности, а не узнаваемость человека на снимке. Мы не строим
биометрический шаблон, не сопоставляем с базой, не используем фото для входа. Значит отдельного
письменного согласия не требуется. Остаточный интерпретационный риск (прямой практики РКН по
«примерочным» фото нет) укладывается в принятую владельцем позицию по альфе.

**Согласие: версия поднята до 1.1, повторный экран показывается.** Формально §12.2 самого
документа этого не требовал — состав целей, категории ПД и получатель не изменились, изменился
только срок хранения. Владелец решил испросить согласие заново: человек, соглашавшийся на «фото
удаляется сразу после примерки», не соглашался на его хранение, и формальная допустимость молчания
здесь хуже лишнего экрана.

**Оферта: редакция 1.2, десятидневный срок §8.1 пропущен под ответственность владельца.** Документ
предписывает вводить новую редакцию не ранее чем через 10 календарных дней после публикации.
Редакция вступает в силу датой публикации, 2026-08-25. Решение владельца, зафиксировано здесь
именно потому, что это отступление от собственной процедуры договора, а не мелочь оформления.

**Тексты разведены на два режима** (owner: «храним фото из функционала гардероба, но не
остальные»): разовая примерка вещи из ленты — фото удаляется сразу после результата, как и было;
постоянная модель гардероба — хранится до замены, отказа в пользу готовой фигуры либо удаления
учётной записи. Правка в трёх местах: оферта §6.8, согласие Цель 7 и текст уведомления,
показываемый В ПРИЛОЖЕНИИ — последнее важнее прочего, человек читает именно его.

**Две дыры, найденные гейтами в уже написанном коде и закрытые:**

1. Рендер образа дня уходил зарубежному провайдеру БЕЗ проверки согласия на трансграничную
   передачу — ручная примерка её делает с самого начала, а на новый путь не перенесли. Хуже, чем у
   ручной: там человек получает 403, здесь рендер асинхронный, и фото уехали бы молча.
2. Своё фото модели переживало удаление аккаунта. Подобрать его было бы некому: уборка сирот
   считает сиротой то, на что никто не ссылается, а удаление у нас мягкое — строка остаётся. Тот
   же класс промаха, что ловили в августе с фото гардероба.

**Обязательное к моменту показа экрана выбора модели:** уведомление В МОМЕНТЕ, что фотография
сохраняется. Без него согласие не информированное даже при верном тексте документов.

---

## D-118 — Утепление вещи (`WardrobeItem.warmth`): второй уровень атрибутов гардероба

**Дата:** 2026-08-25 · **Статус:** принято, реализовано · **Триггер:** вопрос владельца «а почему
свитер и майка неразличимы для шкалы?»

**Что было.** Погодный подбор ключевался на `group_key` — одиннадцать групп модератора. Свитер и
майка обе `TOPS`, при +30 обе получали 72 балла и обе проходили порог отсева. О вещи в гардеробе
было известно ровно четыре факта: группа, фото, полка, название. Ни теплоты, ни ткани, ни сезона
не было не потому, что плохо распознавали, — их не спрашивали.

Групповой промах («пуховик в июле») таблица закрывала. Вещевой не закрывала и не могла: сигнала
такой точности в данных не существовало. Это было записано в `outfit_service` как признанный
предел, чтобы «погода готова» не читалось шире, чем есть.

**Что сделано.** У вещи появилась ось `warmth`: `LIGHT` / `MID` / `WARM`. Три ступени, а не пять —
шкале нужен знак и порядок величины, а не граммы утеплителя; пять сделали бы разметку по фото
менее надёжной, ничего не добавив к решению «этот свитер сегодня не надо».

**Почему это оказалось дёшево.** `POST /vision/detect` уже вызывался ОДИН РАЗ на каждую
добавляемую вещь и возвращал `{group_key, title, custom_category_id}`. Фотография уже улетала,
вызов уже был оплачен. Добавление четвёртого поля — правка промпта и схемы форс-тула: **ни нового
вызова, ни новых денег, ни новой трансграничной передачи.** Это ровно тот «уровень 2 атрибутов»,
который `wardrobe-core.md` держал отдельным этапом, и его цена подтвердилась на практике.

**Почему слагаемое, а не сдвиг оси.** Гендерная поправка вшита в ось температуры одним сдвигом, и
соблазн повторить приём был. Он не работает: сдвиг переносит кривую, а кривая `TOPS` — плато
(68…80…66). Сдвинутое плато остаётся плато, и свитер при +30 так и остался бы уместным. Нужен
завал, а не перенос.

Форма завала одна на все группы, вес у каждой группы свой (`_WARMTH_WEIGHT`) — «насколько для этой
группы важно утепление», одно число с понятным смыслом. Отдельные кривые на каждую пару
(группа × тепло) дали бы 144 согласовываемых вручную числа при том же результате.

**`warmth = NULL` — рабочее значение, а не незаполненность.** Вещь без распознанного тепла
считается по кривой ГРУППЫ, побитово как до D-118. На этом стоит весь выкат: у всех вещей,
заведённых раньше, тепла нет, и они не имеют права поехать в выдаче — человек утром увидел бы
переехавший шкаф, не сделав ничего. Тождественность проверяется тестом по сетке, а не обещанием.
Отсюда же: **бэкфилл не требуется.** Он есть (`scripts/backfill_warmth.py`), он платный — вызов на
вещь — и запускает его владелец, не агент; без `--apply` скрипт только считает.

**Два инварианта переформулированы, и это исправление, а не смягчение.** Оба были записаны про
группу и на уровне вещи просто неверны:

- «Верхняя одежда монотонно теряет уместность с теплом» — неверно для ветровки: у неё пик около
  +5…+10, в −15 она хуже, чем в +7. Монотонность осталась за базовой кривой и за тёплой верхней
  одеждой.
- «Аксессуары не падают по мере похолодания» — неверно для панамы и очков. Холодовая прибавка
  (+10 в мороз) была написана про шапку, а доставалась и солнечным очкам: различить их было нечем.
  Теперь лёгким она не начисляется.

Продуктовая гарантия при этом усилена, а не ослаблена: в жару отсеивается не только группа
«верхняя одежда», но и любая тёплая вещь в любой группе. Заперто двумя новыми тестами.

**Липшицев предел выдержан: 0,93 при пределе 1,0** (было 0,85 до оси). Запас пришлось выторговывать
осознанно — в полосе 16…21 °C у верхней одежды огибающая и спад премии уже съедали 8,4 из 10, и
первая редакция формы завала давала 0,98. Два следствия: крутой участок завала стоит на 10…16, где
огибающая ещё спит, и **тёплой вещи не платят премию за слои** (заодно это и содержательно верно —
пуховик не тот слой, который скидывают в обед).

**Прогон по сетке нашёл дыру, которую рассуждение не нашло.** Снежная прибавка ботинкам
срабатывала при +30 и вытаскивала их обратно за порог отсева. Лечится тем же приёмом, что у
верхней одежды, — огибающей: в жару никакой дождь не делает ботинки уместнее, а босоножки хуже.

**Что осталось групповым.** Цвет и сочетаемость. Отдельно: «босоножки в дождь» решены
проксированием через утепление и решены НЕТОЧНО — шкала спрашивает про утепление, а промокают
вещи по открытости и материалу; лёгкие резиновые сапоги проксирование ловит неверно. Оставлено
сознательно: цена ошибки здесь «сапоги уехали на строчку ниже», а не «система советует несезонное».

**Ручной правки утепления в интерфейсе пока нет.** Ось едет только с распознавания. Это осознанный
пропуск, а не забывчивость: экранный элемент под неё — отдельная работа с дизайном (HARD RULE #3),
а без него ошибка распознавания не чинится руками. Ближайший кандидат на добор.

**Сток экрана выбора модели — в публичном бакете, не в бандле (owner 2026-08-25).** Пять готовых
фигур (`models/<size>.jpg`) и пара «так / не так» из инструкции «Как сфотографироваться»
(`guide/model-photo-*.jpg`) заливаются одним скриптом `backend/scripts/upload_model_presets.py`.
Картинки инструкции сначала были вшиты в бандл — владелец перерешил: сток должен меняться
заливкой, без пересборки приложения.

Префикс `guide/`, а НЕ `models/`, и это несущее различие, а не вкус: `model_presets.is_preset_key`
опознаёт готовую фигуру ровно по `models/`. Лежи картинки инструкции там — они считались бы
выбираемой фигурой, и `_drop_own_photo` перестал бы отличать их от общего стока. Заперто тестом
`test_wardrobe_model.py::test_the_guide_pictures_are_public_but_are_not_a_choosable_figure`.

Контракт: `GET /wardrobe/model` → `photo_guide {good_url, bad_url}`, приезжает всегда. На клиенте
поле необязательное, и блок примеров не рисуется, если его нет: сборки, разошедшиеся до этой
правки, поля не получат, а незалитые картинки не имеют права уронить экран.

⚠️ **Ватермарку с этой пары снимал отдельный проход, не `_strip_watermark`.** Тот рассчитан на
ровный студийный фон фигур; на комнатных кадрах (плитка, косяк двери, мебель) он размазал знак в
серую полосу и не покрыл логотип — его бокс начинался правее. Правильная заплатка здесь —
вертикальная интерполяция между чистыми строками над знаком и под ним: фон вертикально-структурный,
и столбцы обязаны пройти сквозь заплатку насквозь.

**Оригиналов фигур в репозитории нет — сознательно (owner 2026-08-26).** Пять PNG 1536×2720 весят
27 МБ, и в git это остаётся навсегда. Точка восстановления — сам публичный бакет: там лежит ровно
то, что видит человек (1200px, JPEG, ватермарка снята, ~100 КБ), и перезаливка, переезд к другому
провайдеру или восстановление бакета делаются из этой же копии почти без потерь — одна
JPEG-перекодировка. Оригиналы нужны ровно в одном случае: если однажды поднять предел конвейера
выше 1200px, вверх из опубликованной копии не отмасштабируешь. Поэтому они не выброшены, а лежат у
владельца (`~/Downloads/{xs,s,m,l,xl}_model.png`) и передаются скрипту аргументом. Без аргумента
заливается только пара кадров инструкции — она в репозитории есть (`backend/assets/photo-guide/`).
Партии намеренно независимы: раньше отсутствие фигур роняло весь запуск, и чинить две картинки
инструкции было нельзя, не найдя пять чужих файлов.

**Выбор модели — отдельный полноэкранный шаг, а не блок в ленте (owner 2026-08-25, разворот
решения того же дня).** Утром выбор поставили инлайном в ленту образов: аргумент был про воронку —
шкаф завели шестеро из 74, и каждый лишний экран её режет. Владелец посмотрел вживую: «не
считывается вообще».

Причина оказалась структурной, а не в оформлении, и это стоит запомнить:

- заголовок блока и заголовок ленты были ОДНИМ токеном `type.h2` — набраны как ровня, поэтому
  выбор читался как ещё одна секция ленты, а не как шаг;
- блок лежал НИЖЕ шапки ленты (погода, «Все образы»), то есть структурно был подчинённым;
- фигуры шириной 84pt. Это фотографии людей в полный рост, и на 84pt телосложение не разглядеть —
  единственный признак, по которому идёт выбор, был не виден.

Блок не «плохо оформили»: внутри чужой иерархии ему было нечем заявить о себе. Отсюда экран
(`ModelPickerScreen`, RN `Modal` тем же приёмом, что `ModelPhotoSheet` — переиспользуемого
компонента полноэкранной поверхности в проекте нет, каждая скопирована с `CategoryPicker`).

Экран показывается САМ при первом открытии гардероба — один раз за запуск, не при каждом входе: в
ленте остаётся приглашение и ждёт столько, сколько нужно. Приглашение НЕ заголовок, и это главное:
им блок и провалился. Форма — та же карточка с кнопкой, что у дефицита вещей.

Сетка 2×3 предлагалась и отклонена владельцем: ряд держит фигуры в одном горизонтальном сравнении,
а человек выбирает не «нравится», а «ближе ко мне» — это сравнение соседей. Ширина карточки — 52 %
экрана, считается от устройства: фиксированные 200pt на 320-точечном экране убили бы сравнение.

Своё фото получает такую же клетку в том же ряду (равноправие второй дороги), а после загрузки
показывается ПРЕДПРОСМОТР с «Подходит» / «Сфотографироваться заново». Снимок один и живёт дальше:
без предпросмотра о промахе человек узнаёт из готовой карточки образа — когда рендер уже оплачен.

**Кадры примерки переживают уход со своего фото — и это правило, а не недосмотр (2026-08-26).**
Решение D-117 описывало срок хранения ФОТО модели («до замены, отказа в пользу готовой фигуры
либо удаления учётной записи») и не рассматривало производные от него кадры. Пробел закрыт так:

- переключение на готовую фигуру удаляет исходник (`_drop_own_photo`) — он больше не нужен ни для
  чего, это минимизация;
- **готовые кадры примерки остаются.** Это результат, который человек получил, иногда заплатив;
  стирать его из-за смены настройки значило бы уничтожать чужую работу;
- убираются кадры вместе с образом: `look_service.delete_look` возвращает ключ, роут стирает файл
  из хранилища. Плюс полная зачистка при удалении аккаунта (`account_service`).

Проверялось это как предполагаемый баг (B-68) и снято владельцем: «человек примерил на своей
фотке, потом выбрал фигуру — пусть остаётся как есть». Довод про путаницу («две карточки, два
тела, одна подпись») не выдержал проверки: метка «Примерен» говорит «этот образ примеряли», а не
«на твоей нынешней модели».

⚠️ **Открытый хвост:** нигде не сказано, что кадры сохраняются после ухода с личного фото и
убираются вместе с образом. Ни в инструкции «Как сфотографироваться», ни в тексте согласия. Это
про информированность, а не про хранение, и закрывается словами.

---

## D-119 — лукбук на манекене, примерка внутри образа, ручная раскладка (2026-08-26)

Три правки одного узла, заказанные владельцем и прогнанные через гейты PM + UX и `impeccable`.

### Один сорт карточки вместо двух

Лукбук показывал примеренные образы фотокадром примерки, а остальные коллажем из вырезок. Владелец
попросил вернуть вещи на всех карточках, «но на манекене, а не на фотке».

Побочно это чинит дефект, который владелец до того показывал скриншотом («карточки разные»): у
кадра высоту задавала пропорция 768×1376, у коллажа — содержимое, и ряд из двух плиток не сходился
по низу. Причина была не в настройке, а в том, что это два разных способа мерить высоту; свести их
можно было, только убрав один. Теперь ширину плитки знает экран (`TILE_W`), высоту даёт пропорция
сцены, а `LookStage` принимает `width` и считает масштаб от неё — скелетон загрузки наконец знает
свою высоту заранее.

### Манекен — контур, а не силуэт

Гейт UX возражал против единого женского силуэта: у проекта уже есть осознанное решение не
подписывать фигуры размерами («сказать про СЕБЯ „я L“ — самооценка тела, и в этот момент она ни к
чему»), а общий силуэт на каждой карточке говорит ровно это с другой стороны — «вот форма, на
которую рассчитаны вещи».

Владелец принёс модный croquis-шаблон: контурный рисунок фигуры, линии занимают около 2 % площади.
Контур читается как лекало, инструмент, а не как чьё-то тело, и рифмуется с названием раздела
(«Ателье»). Рисунок приглушён и подкрашен в брендовую розу — он подложка, вещи лежат поверх.
Вырезки под него НЕ подгоняются: это фото вещей, снятых как попало, и совмещение рукава с плечом
дало бы рассинхрон, который на плитке в две колонки читается как поломка. Манекен появляется
только когда в образе есть что надеть: одна сумка на фигуре — не наряд.

**Лицензия:** файл с pngtree, принёс владелец. Права на коммерческое использование — на владельце,
тот же порядок, что с картинками стопок (D-101); `license-engineer` уведомляется отдельно.

### Примерка переехала внутрь образа

Кадр ушёл с обложки под переключатель «Раскладка · Примерка» над сценой композера, открытый на
«Примерке», когда кадр есть.

Это не косметика. До правки оплаченный результат доставался ЕДИНСТВЕННЫМ путём — тапом по пилюле
«Примерить», то есть человек, уже заплативший, чтобы увидеть своё, должен был нажать кнопку
«сделать это ещё раз». Ровно те условия, что дали инцидент 2026-08-01, только на уровень глубже и с
более обманчивой надписью. Пилюля «Примерить» теперь означает только новое платное действие.

Метка «Примерен» на карточке лукбука остаётся на месте: она и была ответом на тот инцидент, а
теперь это единственный след оплаченного результата в списке.

### Ручная раскладка — дельтой, с сохранением на сервере

Вещи на сцене двигаются пальцем, масштабируются и вращаются двумя. Четыре решения внутри:

1. **Отдельный режим, а не всегда включённые жесты.** Сцена живёт внутри вертикального скролла, а
   рулетки вещей под ней скроллятся горизонтально: одно-пальцевый drag дрался бы с обоими. Вход в
   режим глушит скролл экрана и заодно даёт аффорданс — до него не понять, что вещи подвижны.
2. **Дельта к автопозе, а не абсолютные координаты.** Поза считается из состава образа (D-98).
   Абсолют заморозил бы ту версию правил, при которой человек двигал вещь. Единицы — доли кадра, не
   пиксели: образ рисуется и плиткой, и полной сценой, и карточкой ленты.
3. **Сохраняется на сервере** (`look_items.layout_*`, миграция `d7f1c4a90b26`). Владелец выбрал это
   вместо эфемерного варианта: раскладка, молча сбрасывающаяся при выходе, читается как баг. **Все
   четыре поля NULL ≡ поведение до D-119** — та же гарантия, что у `warmth` в D-118. Запись — одним
   `PUT` на всю сцену по «Готово»: пока палец возит вещь, сеть молчит. Вещь, которой нет в списке,
   теряет раскладку, поэтому «Сложить как было» — это пустой массив, а не отдельная ручка.
4. **Порядок слоёв остаётся семантическим.** Пальто не всплывает поверх платья от того, что его
   подвинули последним: инвариант D-98 (порядок = порядок надевания) правка не трогает. Вещь,
   закрытую другой, видно после сдвига — этого достаточно.

Однопальцевая альтернатива обязательна и сделана (WCAG 2.5.1: у multipoint-жеста должен быть
одно-точечный путь): тап выделяет вещь, под сценой кнопки крупнее / мельче / повернуть, плюс
increment-decrement для скринридера. Позиция клэмпится в кадр — уехавшая за край вещь для человека
просто пропадает.

⚠️ **Принятый риск приоритета.** Оба гейта сказали одно: узкое место — наполнение шкафа (медиана 2
вещи, живых шкафов 6 из 74), а не тонкая настройка образа, и жесты обслуживают вовлечённое
меньшинство. Владелец заказал их зная это. Перемер наполненности через 2–4 недели остаётся в силе.

---

## D-120 — экран «Собрали образ на сегодня» (2026-08-26)

Полноэкранное предложение забрать образ дня себе. Заказ владельца: «надо показывать юзеру экран по
типу как мы показываем экран когда его шмотку забрали, он должен быть привлекательным».

### Сосед церемонии, а не её третий вид

С `SignatureMomentHost` делится только техническая обвязка — RN `Modal` поверх табов, safe-area,
reduce-motion, — но не грамматика праздника. Так же устроены `ItemSentHost` и
`EventAnnouncementHost`; правило записано в их шапках, и это уже четвёртый сосед, а не третий
`MomentKind`.

Разница не в оформлении, а в поводе. Церемония — НАГРАДА за то, что человек совершил. Здесь он не
совершал ничего: мы сами принесли картинку и просим забрать. Отсюда сам кадр вместо Lottie и
`haptics.arrive()` вместо `moment()` — последний закреплён за двумя социальными пиками воронки, и
третий повод обесценил бы оба.

Кадр показан на светлой плите, как в лукбуке, а не голым на подложке, как в `LookViewer`: цвет вещи
судят только на некрашеной поверхности.

### Заливка — не фанфары (пересмотр того же дня)

Первая редакция вывела из запрета праздничной грамматики ещё и запрет на заливку экрана цветом и
поставила модалку на ту же бумагу `color.bg`, что и весь интерфейс. Владелец посмотрел вживую дважды
и оба раза сказал «не цепляет». UX-гейт разобрал почему: это два РАЗНЫХ решения, и второе из первого
не следует. Праздник — это набор сигналов «ты чего-то добилась»: `moment()`-хаптика, Lottie со
всплеском, счётчик, восклицательная копия, пружинный вход. Заливка не говорит ничего из этого, она
говорит «это для тебя и отдельно от всего остального» — ровно как витрина или разворот журнала. А
модалка на общей бумаге не регистрируется глазом как что-то другое, и «не цепляет» было реакцией на
неразличимость, ещё до чтения текста.

Цвет заливки — графит `btnBg`. Роза `primaryDeep` занята церемонией «Тебя выбрали», зелёный
`giveDeep` — двумя экранами отдачи, а цветовой закон (роза «беру», зелёный «отдаю») не даёт занять ни
то, ни другое под нейтральный повод. Графит — единственный тёмный в палитре без семантики: он
читается сценой, а не оценкой. Свечение `primarySoft` на тёмном наконец работает светом — на бумаге
тот же приём читался жёстким розовым пятном с видимым краем, и на графите повторил ту же ошибку,
пока диск не вырос вдвое (720) и не сел на 0.13: край должен уходить за экран, иначе это фигура, а
не свет.

Порядок чтения перевёрнут: раньше первым шёл заголовок, теперь кадр. Экран, чья единственная
ценность — сам образ, не должен требовать сперва расшифровать фразу. Кадр и подпись входят двумя
независимыми значениями, подпись догоняет через 180 мс.

Подпись доказывает происхождение образа МИНИАТЮРАМИ вещей, а не словами: рендер на фигуре сам по
себе легко принять за сток из каталога, а весь смысл предложения в том, что оно собрано из уже
лежащего в шкафу. Заголовок ротируется по номеру дня из пула в четыре строки (ежедневный показ с
одной зашитой строкой первым превращается в фон), а текст кнопки, её место и анимация входа
неизменны всегда — предсказуемость запуска и делает повторяющийся экран ритуалом, а не рекламной
вставкой.

Кадр рисуется `contain`, а не `cover`. В проде примерка приходит ровно 768×1376 и разницы нет, но
любой кадр другой пропорции (частичная цепочка, смена провайдера, заглушка в dev) при `cover`
увеличивается вдвое и обрезает человеку голову и обувь. Поля по краям — честный отказ, обрезанная
обувь в образе — нет.

### Частота: раз в сутки, и она самоограничена

Гейт предлагал показать один раз за жизнь аккаунта, рассуждая, что лента и так даёт картинку каждый
день по тапу. Владелец развернул: экран заказан как ежедневный повод зайти в гардероб, и «раз в
жизни» этого повода не создаёт, а оплаченный рендер каждого дня остаётся невостребованным.

Довод, которого у гейта не было, потому что правило появилось после его запуска: **запрет на повтор
состава уже делает экран самоограниченным.** Свежих составов нет — слейта нет — показывать нечего.
Шкаф из двух составов даёт два показа и двенадцать дней тишины. «Каждый день» на практике означает
«в те дни, когда действительно есть что-то новое».

Сверху предохранитель усталости: три молчаливых закрытия подряд — молчим неделю. Он на устройстве
(AsyncStorage), а не в БД: это про поведение на конкретном телефоне, и потеря при переустановке
стоит одного лишнего показа.

### Кто решает, показывать

Сервер, полем `reveal` в слейте. Условий четыре: образ есть, кадр дошёл, сегодня ещё не показывали,
согласие на трансграничную передачу есть. Три из них живут на бэке, и вторая их копия на клиенте
неизбежно разъехалась бы с первой.

Отметка о показе (`users.daily_look_revealed_on`, дата) ставится КЛИЕНТОМ и только после того, как
экран появился. На выдаче слейта её ставить нельзя: слейт запрашивается и при обычном заходе в
гардероб, и единственный за сутки показ сгорал бы, ни разу не показавшись.

Состояний ровно два: кадр есть — экран показывается; во всех остальных случаях его НЕ СУЩЕСТВУЕТ.
Дефицит вещей здесь не оформляется намеренно — до экрана такой человек не доезжает, потому что порог
разнообразия (`MIN_VARIETY`) отсекает раньше. Состояние «у тебя мало вещей» не нужно оформлять
красиво, его нужно не показывать во весь экран; для него есть маленькая карточка в ленте гардероба.

### Кнопка выполняет то, что обещает

«Сохранить в образы» → копия на сервере → тост → переход в гардероб. Дальше специально ничего не
делается: если фигура не выбрана, её экран откроется там сам (он так устроен с 2026-08-26).
Владелец просил именно такую последовательность и сам же признал расхождение обещания с действием;
порядок «сначала сохранить, потом предложить фигуру» его снимает. Обратный порядок означал бы, что
человек нажал «сохранить», а получил вопрос про телосложение — в худшую для этого секунду.

### Идемпотентность сохранения

`looks.src_look_id` + уникальность пары (владелец, источник). До этого второй вызов создавал ВТОРУЮ
копию в лукбуке: клиентская защита живёт в открытом экране и умирает при его переоткрытии, а входов
в сохранение стало два. Побочно дубли ели слоты из двадцати. Повтор теперь возвращает существующую
копию, а признак `saved` позволяет кнопке сказать «уже у тебя» вместо того, чтобы молча предлагать
сохранить ещё раз — молчание и было причиной вторых нажатий.

Миграция `f1a6d2c8e470`.

---

## D-121 — лента «Твои образы» и скрытие предложения (2026-08-26)

Владелец: «мне не нравится, что в ленте нет моих же образов — они должны там быть; первыми идут
последние созданные, в том числе созданные системой» и следом «главное, чтобы юзер мог убрать из
ленты образ, который сделал не он».

### Что было не так

Вся витрина гардероба отдавалась одной алгоритмической догадке — карточке образа дня, — а
собранное руками пряталось за ссылкой «Все образы». Асимметрия реальная: человек не видел в
гардеробе того, что сам же и сделал.

### Лента = сегодняшняя карточка + свои образы

Порядок — «последние созданные первыми», ровно тот, каким лукбук их и отдаёт (`ORDER BY id DESC`).
Отдельного `created_at` в контракте для этого не завели, хотя гейт предлагал: обе величины
проставляются в момент вставки строки, порядок по ним совпадает всегда, и поле дало бы лишнюю
поверхность контракта при нулевом изменении выдачи.

Своих образов в ленту пускаем не больше десяти — хвост живёт за ссылкой «Все образы». Лента
рассчитана на «три в кадре плюс край четвёртой»; утаскивать в неё весь архив значит платить длинным
горизонтальным скроллом за то, для чего рядом есть отдельный экран.

Свой образ рисуется коллажем на манекене (`LookStage`, как плитка лукбука), а не кадром примерки, и
это не упрощение: у своих образов примерка чаще всего не запускалась, и карточка «нет кадра →
скелет со спиннером» висела бы вечно, изображая загрузку, которой нет.

**Заголовок секции — «Твои образы», а не «Сегодня».** Со второй карточки прежний заголовок начинал
врать. Строка погоды ушла вместе с ним и стала подписью под первой карточкой («На сегодня · +18°»):
она объясняет ОДНО предложение, а не архив, и заодно решает вторую задачу — отличить сегодняшнее от
своего. Искорку для этого переиспользовать нельзя: она значит «это генерация, а не фото» и стоит на
любой карточке с примеркой, включая собранные руками.

**Ветвление развязано.** Раньше «лента ИЛИ приглашение» решалось одним только слейтом. С своими
образами в ленте это означало бы: в день, когда системе нечего предложить, вместе с её карточкой
пропали бы и все собственные образы человека, а экран сказал бы «добавь вещей» тому, у кого полный
шкаф. Теперь приглашение — строка ПОД лентой.

### Скрытие, а не удаление

Строка образа дня — не контент, а РАБОЧАЯ ПАМЯТЬ подбора: `_recently_shown` и `_shown_combos`
читают именно такие строки за 14 дней, чтобы не повторять вещи и составы. Жёсткое удаление стирает
память вместе со строкой, и отвергнутый состав через несколько дней вернулся бы как новый — эффект,
обратный смыслу просьбы. Поэтому nullable `looks.hidden_at`, а не `DELETE`.

**Отсев по `hidden_at` стоит в роуте `GET /wardrobe/daily`, а НЕ в подборе.** `_existing` отвечает
на вопрос «слейт на сегодня уже собран», и спрятанная строка обязана продолжать отвечать «да».
Отфильтруй её там — и следующее открытие гардероба молча соберёт и оплатит новый образ взамен, то
есть скрытие превратится в кнопку «нарисуй другой» без счётчика и без решения по экономике.

**Взамен скрытого нового не собираем.** Сегодня лента без карточки дня, завтра придёт новая.
`SLATE_SIZE = 1` выбран ради денег; мгновенная замена по клику — это тот же платный вызов, только
спрятанный за другим триггером. Вдобавок на медиане шкафа в две вещи пул различимых составов
конечен, и «не понравилось → трать следующий» выжигал бы за день то, чего должно хватить на две
недели.

Наружу едет флаг `hidden` в слейте: «карточки нет» и «карточку убрали» — разные вещи для текста
рядом с лентой. Без него человеку с полным шкафом сразу после его же действия говорилось бы «в
шкафу нет ничего подходящего под такую погоду», то есть неправда.

Скрытие доступно ТОЛЬКО у образов дня (иначе 400 `not_daily`). Свой образ удаляется насовсем в
конструкторе; второй, более мягкий способ убрать то же самое с глаз плодил бы два похожих действия
рядом. Сохранённая копия образа дня — уже обычный образ, и удаляется жёстко, как любой свой.

Подтверждения в просмотре нет: отмена ждёт в тосте (`variant: 'action'`, 4.5 с), а тост живёт в
корне табов и переживает уход с экрана — Undo работает и после закрытия просмотра. Модальный вопрос
на каждое «не понравилось» отвадил бы от самого действия, ради которого фича заведена. В
конструкторе подтверждение осталось: там корзина стоит рядом с редактированием, и промах дороже.

Кап в 20 сохранённых образов скрытое не считает — он и не считал: `daily_on IS NOT NULL` вне капа.

---

## D-122 — трансграничное согласие на образ дня зависит от того, чья фигура (2026-08-26)

Владелец: рендер на стоковой фигуре согласия не требует и должен работать всегда; рендер на своём
фото — требует по-прежнему.

### Что было не так

Отрисовка образа дня не ставилась вообще, если у человека нет `trans_border_consent`. Правило
пришло с ручной примерки, где оно верное, и на новый путь его перенесли целиком — вместе со
случаем, к которому оно не относится.

Цена: у человека без галочки нет и своего фото, фигура у него стоковая (а если он до выбора не
дошёл — дефолтная M), и наружу уезжала бы НАША картинка из публичного бакета. То есть молчали мы
перед тем, чьего изображения у нас нет. Молчали буквально: рендер асинхронный, отказывать некому,
и человек просто видел плоскую раскладку вещей вместо картинки на теле — ровно то, ради чего в
гардероб и заходят.

### Правило: согласие спрашивается у ЭФФЕКТИВНОЙ фигуры, а не у пользователя

- стоковая фигура (`models/*`, наш сток из публичного бакета) — согласия не требует;
- своё фото (`tryon-model/*`, загружено через `POST /wardrobe/model/photo`) — требует.

Тип считается из КЛЮЧА (`model_presets.is_preset_key`), а не хранится вторым полем: тот же ключ уже
решает и режим рендера, и способ передачи провайдеру, и второй источник правды разъехался бы с
первым. Одна функция на всё — `tryon_model.foreign_render_allowed(user, source)`; спрашивать
`user.trans_border_consent` напрямую на пути образа дня больше нельзя, иначе развилка снова
размажется по вызывающим.

Порядок в `daily_slate` теперь такой: сначала `resolve_or_default` (на ком рисуем), потом вопрос про
согласие. Обратный порядок и был прежней ошибкой.

**Фотографии самих ВЕЩЕЙ уезжают провайдеру в обоих случаях.** Владелец решил, что снимок вещи
трансграничного согласия не требует. Это записано как его решение, а не как вывод из архитектуры:
код одинаково умеет и так, и иначе, и разворот сюда — правка одной строки.

### Воркер перечитывает согласие, а не верит снимку на момент постановки

Согласие перечитывается перед каждым шагом цепочки: задача успевает пролежать в отложенной очереди
минуты (`run_daily_look_render`, 24 попытки по 20 секунд), а решение по снимку состояния на момент
постановки означало бы отправить наружу то, на что разрешения уже нет. Один SELECT против
двадцатисекундного платного вызова — цена, которую не обсуждают.

Проверка встала рядом со сверкой эффективной фигуры, которая тогда стояла в том же месте. ⚠️ Сверки
фигуры БОЛЬШЕ НЕТ — её удалил D-123 вечером того же дня. Осталось только согласие, и спрашивает оно
про `expect_model_key` — ту картинку тела, с которой цепочка реально работает, а не про то, что
выбрано у человека сейчас (`workers/look_tryon._render_permitted`).

**Кнопки отзыва согласия в приложении НЕТ, и это ПРОБЕЛ, а не удобство** (проверено по коду при
этой правке). `POST /users/me/trans-border-consent` умеет только ставить `true`; обратной ручки не
существует, и ни один хендлер не пишет во флаг `false` по просьбе человека. Заявленный канал отзыва
— письмо на support@swapswap.ru или удаление аккаунта (`privacy.md` §8.4, `pd-consent.md` §9.5), то
есть ручная операция вне продукта, о которой человек узнаёт, только если открыл юр-документ.

Единственный путь, которым флаг сегодня уходит в `false` сам, — побочный: `POST /users/me/consent`
перезаписывает все цели разом, так что на бампе `CONSENT_VERSION` человек увидит экран согласий
заново и сможет снять галочку. Это не механизм отзыва: он работает только когда МЫ бампнем версию.

Рядом видно, насколько это именно недоделка. В том же `record_consent` снятие ГЕО-согласия тянет
последствие в данных — точки самовывоза вычищаются тут же (D-43). Снятие трансграничного не тянет
ничего: флаг меняется, и всё.

Из этого следует, как читать гард в воркере. Он срабатывает редко — но редко ПОТОМУ, что снять
галочку почти нечем, а не потому, что отзыв мы обработали хорошо. Порядок при этом верный: гард
раньше кнопки, иначе кнопка появилась бы над путём, который её игнорирует. Долг — сама кнопка:
`POST /users/me/trans-border-consent` с `false` (или `DELETE`) плюс место для неё в интерфейсе.

### Ручную примерку не трогали

`POST /wardrobe/looks/{id}/tryon` требует согласия безусловно, и это не второй ответ на тот же
вопрос. Кадр тела приходит ФАЙЛОМ в том же запросе, сохранённую фигуру ручная примерка не читает
вовсе — развилки «сток или своё фото» там просто нет, всегда своё. Появится вход на сохранённой
фигуре — туда обязана прийти та же `foreign_render_allowed`, а не новая ветка рассуждений.

### Что осталось долгом

1. **Отказ по согласию человеку по-прежнему не объясняется** — но теперь ТОЛЬКО для своего фото.
   `trans_border_consent` не отдаётся в `UserRead`, слейт из-за него не 403-ит, и карточка молча
   показывает раскладку вещей. Формулировка долга сужена везде, где записана
   (`schemas/wardrobe.py`, `types/wardrobe.ts`, `components/wardrobe/dailyEmpty.ts`): раньше она
   пугала всех, теперь — тех, кто загрузил своё фото и согласия не дал. На стоковой фигуре, то есть
   у всех остальных, отказа больше нет.
2. **Пятивещевой слоистый образ обрезается** — см. D-122-спутник ниже про кап цепочки.

### Заодно: кап длины цепочки 3 → 4 (решение владельца)

`WARDROBE_TRYON_CHAIN_MAX_GARMENTS` = 4. Закрывает верх + низ + верхняя одежда + обувь — самый
частый холодный комплект, который прежний кап резал молча и с хвоста, то есть в мороз человек
получал образ дня без куртки либо без обуви, причём на пути, где состав собрали мы, а не он.

НЕ закрывает полный слоистый образ D-98 (платье поверх верха и низа, плюс верхняя одежда и обувь) —
пять надеваемых, пятая по-прежнему режется. Осознанный остаток, а не недосмотр: скелет
`DRESS + TOP + BOTTOM` стоит последним в `outfit_service.SKELETONS`, случай редкий, а шаг цепочки
стоит столько же, сколько первый.

Цена: каждый шаг — отдельный платный вызов fashn (~12 ₽ на balanced/1k), потолок одной цепочки
~36 ₽ → ~48 ₽. Дневной кап отрисовок (`DAILY_LOOK_RENDERS_MAX_PER_DAY`) считает ЦЕПОЧКИ, а не их
длину, так что от этой правки он не рассогласовался — дороже стала цепочка, а не их количество.
Само его значение вечером того же дня опущено 10 → **3** (D-123): смены фигуры перестали заказывать
новые цепочки, и десятка, посчитанная по сценарию с ними, потеряла основание.

---

### Принятие риска владельцем: фотографии вещей (2026-08-26)

Фото самих ВЕЩЕЙ уезжают провайдеру в обоих случаях — и на стоковой фигуре тоже. В нашем же
согласии (`backend/app/legal/pd-consent.md`, Цель 4) они названы персональными данными, а текст
галочки на экране говорит: «Ваши фотографии вещей будут отправлены зарубежному провайдеру…».
Владельцу это показано дословно.

Его ответ: «ваши» — про принадлежность, а не про изображённого; согласие задумано про людей, а не
про вещи. И отдельно: «мы же фон у шмоток вырезаем, так что там его не будет». Решение — не считать
это блокером, риск берёт на себя.

**Проверенный факт, на котором стоит рассуждение.** Провайдеру уходит `wardrobe_service.display_key`
— то есть вырезка ТОЛЬКО при `display_mode == AUTO`, `bg_status == DONE` и реально существующей
вырезке, отличной от оригинала. Во всех остальных случаях едет ОРИГИНАЛ:

- вырезание фона упало (`bg_status == FAILED`);
- провайдер вырезания в заглушке (dev, а также любая конфигурация без onnx);
- человек сам переключил показ вещи на «Оригинал»;
- вырезка совпала с оригиналом.

То есть «фона там не будет» верно для основного пути и неверно для четырёх перечисленных. Записано
не чтобы оспорить решение, а чтобы было видно, на чём оно стоит: если однажды вырезание отключат
или оно начнёт падать, изменится и посылка.

Отдельная оговорка, тоже прозвучавшая: нейромодерация отдельно учится отличать «фото вещи» от
«человек в одежде», то есть снимки с людьми к нам приходят регулярно.

### Следствие, которое видно только рядом: `/vision/detect` и fashn отвечают по-разному (27.08.2026)

Записано при уборке перед закрытием спринта. Решение по фотографиям вещей — владельца, и здесь оно
не оспаривается; фиксируется только то, что после этого спринта в коде перестало держаться.

Одна и та же фотография одной и той же вещи уходит к двум зарубежным получателям, и ответ на вопрос
«нужно ли согласие» у них противоположный:

- `POST /vision/detect` (`api/vision.py`) без `trans_border_consent` не делает вызова вообще —
  возвращает пустые поля, молча, ещё до чтения файла;
- та же фотография в цепочке образа дня уезжает к fashn.ai БЕЗ всякого согласия, если фигура
  стоковая (D-122). А стоковая она у всех, кто галочку не ставил, — то есть ровно у тех, перед кем
  молчит vision.

Данные одного класса, оба получателя зарубежные, пороги разные. До этого спринта инвариант
формулировался просто: **согласие гейтит весь зарубежный выход фотографий**. В коде он больше не
держится, и полагаться на него при следующей правке нельзя — надо смотреть по месту.

Выбор остаётся ОТКРЫТЫМ, и вариантов ровно два, оба законные:

1. **Снять гейт с `/vision/detect`** — тогда пороги сойдутся вниз, и авто-распознавание заработает
   у тех, у кого сейчас молча не работает (сегодня это выглядит как «фича сломана», а не как
   «мы вас защищаем»).
2. **Объяснить разный порог** — записать, чем распознавание вещи отличается от её же примерки, и
   почему первое требует согласия, а второе нет. Пока такого объяснения нет ни в одном документе,
   и следующий читатель кода честно решит, что одно из двух мест — баг.

Чего делать НЕ надо: чинить «на глаз» ту сторону, что подвернулась под руку. Оба места про
трансбордер, и разъехаться им во второй раз будет уже некуда.

## D-123 — смена фигуры не перерисовывает сегодняшний образ (2026-08-26)

Владелец, дословно: «состояния всего 2 — фигура либо выбрана, либо нет. Если выбрана — рисуем на
ней, если не выбрана — рисуем на M. Смена фигуры в пределах суток не вызывает перерисовки, то есть
человек, который увидел новую фичу на фигуре M, пошёл выбрал фигуру L — увидит слейт образ всё ещё
на фигуре M, и это окей. Новая фигура применится в новые сутки».

### Это отмена B-71, принятого утром того же дня

Утром «выбрал XL, вижу M» чинили как баг: гейт D-120 нашёл, что смена фигуры не сбрасывает кадр, и
сброс завели. Решение развёрнуто владельцем в тот же день, ему это названо явно. Отмена записана и
в BUGFIXES.md — тест, запиравший прежнее поведение, удалён, а не подогнан.

### Что удалено вместе с механикой

Перерисовка тянула за собой четыре куска кода, и все они существовали только ради неё:

- `_reset_today_renders` в роутах смены фигуры и `daily_look_service.drop_today_renders` — сброс
  кадров и снятие redis-маркера отрисовки;
- гард «та же фигура — ничего не делаем» (`same_figure`), заведённый в третьем круге починки,
  чтобы тап по уже выбранной фигуре не стирал оплаченный кадр;
- сверка фигуры в воркере: цепочка, начатая на прежней фигуре, выбрасывала свой результат.

Последнее пришлось не просто убрать, а развернуть. По новому правилу второй цепочки не бывает
вовсе, и выбросить результат первой означало бы оставить человека без картинки на сутки — за
которую уже заплачено. Осталась только проверка согласия (D-122), и она теперь спрашивает про ту
картинку тела, с которой цепочка реально работает, а не про текущую фигуру: человек мог
переключиться на пресет посреди цепочки, а наружу всё это время едет его собственное фото.

### Чего правило НЕ означает

«Не перерисовываем» — это «не выбрасываем ГОТОВЫЙ кадр». Если кадра ещё нет (цепочка сорвалась,
маркер истёк, упёрлись в дневной кап), следующее открытие гардероба честно пробует снова, и эта
попытка идёт на ТЕКУЩУЮ фигуру. Иначе человек, сменивший фигуру до прихода первого кадра, залип бы
на средней навсегда. Заперто отдельным тестом.

### Дневной кап отрисовок: 10 → 3

Прежние десять считались по сценарию «первый кадр плюс пять смен фигуры плюс две перезаливки
своего фото». Смены фигуры больше не платные, и счёт рассыпался: остаётся одна цепочка в сутки,
плюс запас в две на честный повтор сорвавшейся. Это же меняет и способ упереться в кап — теперь он
единственный, и тесты про кап ходят именно им.

---

## D-124 — экран согласий повторно не показываем (2026-08-27)

Владелец: «вне зависимости от находки — мы не показываем галки по новой. Во-первых, юзеры видят
доки на логине, во-вторых, положишь в техдолг плашку, которая подскажет, что мы обновили доки».

### Что стояло за вопросом

Вместе с фичей «образ дня» в ветке ехал бамп `consent_version` 1.0 → 1.1 (решение 25.08: испросить
согласие заново из-за нового срока хранения фото модели). Разбор перед выкатом показал, что это не
«лишний экран», а **запертый вход у 100% базы**:

- сравнение строгое (`api/users.py`), поэтому `consent_required` встаёт у всех;
- пройти экран нельзя: клиент не хранит версию в сборке, а берёт её у ПЕРВОГО документа выдачи
  `GET /legal/documents` (`mobile/src/store/consent.ts:pickVersion`). Порядок алфавитный, первый —
  `community-rules.md`, оставшийся на «1.0». Сервер отвечает 422 «Обновите приложение»;
- обновление приложения не помогает: версия читается из документов, а не из сборки;
- новые регистрации тоже мертвы — телефон принимается, токен выдаётся, за гейт человек не проходит.

Ни один тест этой пары не касался: соседний `test_consent_version_mismatch_422` подставляет в
запрос серверную версию и по построению слеп.

### Решение

`consent_version` возвращён на «1.0» и помечен в конфиге предупреждением. Версии в шапках самих
документов (`pd-consent` 1.1, `oferta` 1.2) оставлены как есть — их не сравнивает никакой код, они
метка редакции для читалки.

Обоснование владельца: новые пользователи читают актуальную редакцию на входе, а тем, кто
соглашался под прежней, сообщит плашка «документы обновились» (техдолг), а не обязательный экран.
Формально это допустимо и по нашему же §12.2 `pd-consent.md`: состав целей, категории ПД и
получатель не изменились — изменился срок хранения.

**Честная оговорка, записанная как есть:** у части базы согласие дано под текстом, который больше
не публикуется. Плашка — не косметика, а закрытие этого разрыва, и в техдолге она сформулирована
именно так.

### Что заперто, чтобы не повторилось

- тест `test_the_version_the_client_will_send_matches_the_one_the_server_expects` сверяет версию,
  которую УВИДИТ клиент, с серверной настройкой — падает на любом одностороннем бампе;
- сноска §12.1 в `pd-consent.md` больше не обещает повторный экран (обещала — а его не будет);
- комментарий в `consent.ts` больше не утверждает, что версии документов одинаковы (не одинаковы
  с 25.08).

Правильное решение связки — отдавать `settings.consent_version` отдельным полем, а не угадывать по
первому документу. В техдолге.


---

## D-125 — полноэкранный анонс образа дня тем, у кого шкаф пустой (2026-08-27)

**Решение владельца, принятое ПРОТИВ рекомендации обоих гейтов.** Записано так, чтобы через месяц
было видно и что решили, и от чего отказались.

Владелец: «а что будем делать с теми, кто не имеет вещей? Они не узнают про новую фичу. Сможешь
задизайнить экран анонса, который покажется 1 раз на аккаунт? (и не покажется, если есть из
чего)». Увидев вердикты: «лучше полноэкранный — но он должен быть красивый».

### Почему вопрос вообще встал

Образ дня (§3.3, D-118…D-124) включается только когда из шкафа собираются хотя бы два разных
образа (`MIN_VARIETY = 2`, на практике 3-4 вещи в разных группах). Замер первой недели: вход в
гардероб находят 21% сессий, шкаф завели 6 человек из 74, медиана наполнения — две вещи. То есть
большинство про фичу не узнает никогда, и не потому, что фича плохая.

### Оба гейта сказали revise

`product-manager` и `ux-researcher` независимо рекомендовали НЕ строить полноэкранный экран; UX-линия
предлагала неблокирующий баннер по образцу `FavoriteHintBanner`. Доводы, каждый из которых остаётся
верным и после решения:

1. **Узкое место не осведомлённость, а труд.** Самый дешёвый контекстный призыв — кнопка «Добавить»
   в одном тапе от места действия — дал 8% конверсии. Экран, объясняющий про фичу, лечит незнание;
   а человек не заводит вещи не потому, что не знает, а потому что это работа.
2. **Показать нечего.** Адресат по определению с пустым шкафом. Чужая красивая раскладка тому, у
   кого ноль вещей, читается как реклама чужой жизни.
3. **Цена промаха несимметрична.** Полноэкранный экран перехватывает человека, пришедшего свайпать.
   При неудаче это не нейтральный ноль, а раздражение в начале воронки.

**Владелец принял риск на себя** — по практике проекта это его право (см. «owner legal/риск
posture»). Спецификацию ниже дал UX-гейт на случай именно такого решения, и она сузила поверхность
до минимума.

### На каких условиях экран строится

- **Кому:** только тем, у кого в гардеробе **НОЛЬ** вещей. Порог именно ноль, а не `MIN_VARIETY`:
  у кого лежит хоть одна вещь, тот гардероб уже **начал**, и полноэкранное «в гардеробе можно
  собирать образ» приходит к нему с опозданием. Замок на порог — тест
  `test_one_item_is_enough_to_suppress_the_promo`.
  *Поправка 27.08:* исходная формулировка обосновывала порог тем, что владелец вещи «гардероб уже
  открывал и приглашение в ленте „Сегодня“ уже видел». Это неверно — вещь заводится и из
  «Избранного», и из шторки вещи, вкладку с лентой при этом можно не открыть ни разу. Порог
  остаётся (владелец: «сойдёт, что он хотя бы добавил»), но держится он на «уже начал», а не на
  «уже видел приглашение».
- **Когда:** аккаунту больше суток (сервер, `PROMO_MIN_ACCOUNT_AGE`) — плюс приложение на переднем
  плане, тот же примитив, что у `EventAnnouncementHost`, а не открытие конкретного экрана. Никогда
  в ту же сессию, где уже показан `SignatureMomentHost` или `ItemSentHost`: модалка-реклама сразу за
  модалкой-наградой эмоционально неверна.
  *Поправка 27.08 (owner: «старым показываем анонс сразу, новым — на 2 день юзания апки»):* раньше
  здесь стоял КЛИЕНТСКИЙ счётчик холодных стартов («второй запуск»), и он решал не ту задачу.
  Во-первых, без условия на возраст аккаунта анонс в установившемся режиме получала бы каждая новая
  регистрация на второй сессии — то есть построен был бы не разовый анонс новой фичи, а постоянный
  экран онбординга. Во-вторых, счётчик считал загрузки JS-бандла, а не сессии: бросил регистрацию на
  вводе телефона, вернулся назавтра — «второй запуск» засчитан, хотя ленту человек не видел; и
  умирал при переустановке, потому что жил в AsyncStorage. Условие переехало на сервер, счётчик
  из мобилки удалён (не оставлен вторым порогом).
- **Сколько раз:** один раз за жизнь аккаунта. Состояние серверное (`users.daily_look_promo_seen_at`),
  чтобы «один раз» пережило переустановку и второй телефон — тот же довод, что у
  `favorite_hint_seen_at`.
- **Одна кнопка:** ~~«Добавить вещь» → сразу в существующий флоу добавления~~ → **«Попробовать» →
  на таб «Гардероб»** (поправка 27.08, ниже). Плюс крестик. Второй содержательной кнопки нет: у
  всей семьи полноэкранных моментов ровно одна.
- **Тексты:** ~~заголовок «В гардеробе можно собирать образ на день», подзаголовок «Добавь
  несколько вещей — дальше мы сами будем подбирать и показывать образ»~~ → **заменены 27.08, см.
  поправку**. Чисел НЕ обещаем: `MIN_VARIETY = 2` на практике 3-4 вещи, и точное число зависит от
  распределения по группам.

  > **Поправка 27.08 (кнопка и тексты).** Гейт нашёл блокер: кнопка «Добавить вещь» вела в форму
  > добавления, минуя выбор фигуры, — а человеку с пустым шкафом сначала показывают именно выбор
  > «на ком показываем». Владелец: «измени текст в кнопке на Попробовать и это решит проблему».
  > Итог в коде (`DailyLookPromoHost.tsx`): кнопка **«Попробовать»** ведёт на таб «Гардероб»,
  > заголовок — **«Покажем, что надеть сегодня»**. Записано отдельным абзацем, а не правкой строк
  > выше, нарочно: 2026-08-21 устаревшая редакция спеки увела в неверную сторону целый гейт, и
  > видимый след «было → стало» дешевле молчаливой перезаписи.
- **`haptics.moment()` нельзя** — он закреплён за двумя социальными пиками воронки
  (`lib/haptics.ts`), третий повод обесценит оба.

### Серверная половина

- `users.daily_look_promo_seen_at` (timestamptz, nullable) — миграция `c4a91f2b7de3`, без бэкфилла:
  признак показа считается ВМЕСТЕ с «шкаф пуст», поэтому проставлять колонку задним числом нечему.
- `GET /users/me` → `daily_look_promo_due: bool` (`daily_look_service.promo_due`). Истина = гардероб
  включён мастер-флагом И отметка не стоит И образ дня ни разу не показывали И в шкафу ноль вещей.
- `POST /users/me/daily-look-promo-seen` → 204, идемпотентно (`WHERE ... IS NULL`). Шлёт клиент в
  момент ПОКАЗА: на выдаче `/users/me` ставить нельзя — профиль читается на каждом старте, и
  единственный за жизнь показ сгорал бы, ни разу не показавшись.
- Условие про «образ дня уже видели» (`daily_look_revealed_on`) — про человека, который собрал шкаф,
  посмотрел образ и всё раздал. Шкаф снова пуст, но фичу он видел своими глазами.
- `GET /users/me` → `daily_look_promo_due` истинен только для аккаунта старше `PROMO_MIN_ACCOUNT_AGE`
  (сутки). Существующая база проходит условие сама собой — залп на выкате идёт как решено.
- Аналитика: `daily_look_promo_shown` пишется только на реальный флип — это знаменатель показов.

### Замер конверсии — поправка 27.08

Исходная редакция считала числителем «`wardrobe_add_open` / `wardrobe_add_photo` после показа». Так
посчитать нельзя, и это выяснилось на проверке: `wardrobe_add_open` шлёт ЛЮБОЙ вход в добавление
вещи (таб гардероба, «Избранное», шторка вещи), поэтому нажатие кнопки анонса в нём растворялось;
а сшить показ с добавлением по людям в потоке событий невозможно в принципе — `user_id` в клиентских
событиях запрещён политикой ПД, `session_id` живёт вместе с access-токеном (около получаса), между
показом и вещью — неделя. Обещание «спор решают эти числа» было необеспеченным.

Починено двумя разными инструментами, потому что вопроса тоже два:

1. **Кнопка стала отличима.** Свой таргет `daily_look_promo_add` в `CLIENT_TAP_TARGETS` — числитель
   к `daily_look_promo_shown` в АГРЕГАТЕ (не по людям). Общий `wardrobe_add_open` из этого же пути
   продолжает уходить: он остаётся знаменателем воронки заведения вещи.
2. **Недельная когорта считается по боевым таблицам** — `analytics.daily_look_promo_cohort_sql`, тем
   же приёмом, что метрика №1 (`liquidity_cohort_sql`): там связь по человеку законна. Знаменатель —
   `users.daily_look_promo_seen_at`, числитель — первая вещь в шкафу в течение 7 дней после показа
   («любая» и «первая» здесь одно и то же: анонс выпадает только на пустой шкаф). Отдельной колонкой
   `added_24h` — те, кого экрану ещё правдоподобно приписать. Когорты с незакрытым окном из выдачи
   исключены, иначе свежая неделя выглядит не плохой, а недосозревшей.

Чего это по-прежнему не доказывает: контрольной группы нет (анонс видят все подходящие), так что
«завёл бы и без экрана» отсюда не вычитается, а «контекстные 8%» — другой замер (тап по кнопке в
ленте против недели жизни аккаунта). Смотреть рядом, не вычитать одно из другого.

### Залп на выкате — принято владельцем (2026-08-27)

На момент выката отметка показа пуста у ВСЕХ живых пользователей, а шкаф пуст у большинства (замер
первой недели: 68 из 74 гардероб не заводили). Значит анонс всплывёт не постепенно, а разом — у
всей подходящей базы на втором запуске после обновления.

Вопрос был вынесен владельцу отдельно, до выката, именно как выбор: раскатывать залпом или
растянуть переменной. Ответ — «мне окей, что поедет залпом всем».

Что это значит на практике: обратной связи по анонсу мы получим много и сразу, но и ошибку, если
она есть, увидит вся база одновременно, а второго показа у человека не будет — отметка разовая и
серверная. Поэтому цена ошибки в предикате показа здесь выше обычной, и проверка перед выкатом
смотрит на него отдельно.

## D-126 — существующие OWN-вещи через нейронку НЕ перегоняем (2026-08-28)

B-77 этап 2 научил vision-детект отдавать атомарную категорию (`category_key`), и с ней для
OWN-вещей заработали штраф открытости и дефолтное утепление. Естественный следующий шаг — батч,
который прогоняет уже заведённые OWN-вещи через детект и дозаполняет им атомик.

**Решено: батча не будет. `category_key` у существующих OWN-вещей остаётся NULL.** Это решение,
а не забытый долг — записано ровно затем, чтобы через два месяца NULL-ы в колонке не приняли за
недоделку и не запустили дорогой прогон.

Почему:

1. **Деньги за задний план.** Каждый прогон — платный vision-вызов по фото, которое человек уже
   разложил по группам сам. Платить за уточнение атрибута, которого никто не просил, на шкафах,
   где медиана — две вещи (замер первой недели), нечем оправдать.
2. **NULL — рабочее значение, а не дырка** (тот же принцип, что у `warmth` в D-118): вещь без
   атомика не получает штрафа открытости и считается по кривой группы — как считалась всегда.
   Ошибки нет, есть отсутствие уточнения.
3. **Трансграничная передача задним числом.** Прогон означает отправку старых фото зарубежному
   провайдеру БЕЗ действия пользователя, которое её оправдывает. При живом добавлении передача
   привязана к согласию в моменте; батч по архиву — отдельный разговор со 152-ФЗ, в который не
   стоит входить ради атрибута сортировки.

Новые OWN-вещи получают атомик из живого детекта; старые дозаполняются естественно — когда
человек перефотографирует или заведёт вещь заново. Если телеметрия когда-нибудь покажет, что
NULL-хвост реально портит подбор, решение пересматривается здесь, с этими тремя пунктами перед
глазами.

**Отменено (2026-08-29).** Владелец (дословно): «напиши скрипт который полностью забекфилит все
вещи в бд». Ровно тот пересмотр, который предпоследний абзац и обещал: телеметрия пришла раньше
двух месяцев. Прод-диагностика показала, что реальные шкафы живых юзеров состоят из camera-OWN
вещей без атомика и утепления (`category_key=None`, `warmth=None`) — оси открытости B-77 им не
за что зацепиться, и «шорты при +5 = в этом норм» воспроизводится на проде, то есть п.2
(«NULL — рабочее значение») на практике не выдержал: без уточнения подбор слеп ровно там, ради
чего строился. Исполнение — единый скрипт `backend/app/scripts/backfill_neuro.py` (4 фазы:
атрибуты ленты, полный детект OWN, SQL-снапшот FEED-копий, SQL-дефолты утепления). Пункт 3
исходного решения (трансграничка задним числом) смягчён гейтом: OWN-вещи юзеров без
`trans_border_consent` (Цель 4) скрипт не отправляет — то же правило, что у живого
/vision/detect; остальной правовой риск — на владельце (риск-позиция D-05-класса).

## D-127 — профиль вкуса всем: договорное основание вместо opt-in Цели 11 (2026-08-28)

Владелец (дословно): «Opt-in экран вкуса — пихай в одну из существующих политик, та что
обязательна к соглашению сразу — дека после теневых тестов будет включена у всех без
возможности отказа».

Решение: пер-юзерное сырьё (`item_interactions`) и агрегат вкуса (`user_category_taste`)
пишутся ВСЕМ юзерам (за мастер-флагом `feed_signals_enabled`); отдельного экрана согласия нет.
Юридическая конструкция — ДОГОВОРНОЕ ОСНОВАНИЕ, не «согласие» внутри обязательной политики:
принудительное согласие ничтожно (ст. 9 152-ФЗ — добровольность), а «персонализация ленты —
функция сервиса» в оферте/пользовательском соглашении такой уязвимости не имеет. Черновик
строки для политики: «Лента подбирается персонально: сервис учитывает действия в приложении
(свайпы, просмотры карточек), чтобы показывать более подходящие вещи. Это часть работы сервиса».
Вставка текста — за владельцем (legal целиком его, риск-позиция D-05-класса зафиксирована).

Код: гейты opt-in сняты из записи сигнала, UNFAVORITE и крона агрегата; поле
`users.taste_profile_opt_in` МЕРТВО, но колонка не дропнута (миграция a3c9e5f17b42 могла уже
уехать на прод) — снести отдельной уборочной миграцией. Пункт «переключатель ленты без
персонализации» из §6-чеклиста остаётся open как гигиена ст. 16 — решить при росте базы.

**Правка 2026-08-30 (прогон гейтов, B-91): мастер-флаг теперь держит ОБЕ половины петли.** До неё
`feed_signals_enabled` гейтил только ЗАПИСЬ сырья, а ночной крон `recompute_taste_profiles` был
зарегистрирован безусловно и слова `feed_signals_enabled` не знал вовсе. Дырявило это ровно в
юридически значимую сторону: пересчёт берёт исходники не из сырья, а из `favorites`, `deals` и
`wardrobe_items`, которые наполняются продуктом ВСЕГДА. То есть предохранитель, объявленный здесь
единственным до появления текста в политике, половину петли не держал — при выключенном флаге
сервис всё равно строил пер-юзерный профиль вкуса каждому. Теперь у крона ранний выход по флагу.

**Хвост, зафиксированный явно:** ретеншн сырья живёт в той же джобе, поэтому при выключении
флага останавливается вместе с агрегацией. Если сбор когда-то включали, остаток сносить разово
руками (`purge_item_interactions(days=0)`). Ставить ретеншн выше самого гейта нельзя: пересчёт из
внешних источников — это и есть то, что флаг обязан останавливать.

**Второй половиной той же находки — охват.** `_opted_users_subq()` был голым `select(User.id)` и
обосновывался тем, что «удаление аккаунта чистит и так, CASCADE». Это неверно: удаление у нас
МЯГКОЕ (D-33), строка `users` остаётся, и `ondelete="CASCADE"` на `item_interactions` /
`user_category_taste` / `favorites` не срабатывает НИКОГДА. Профиль ушедшего не только переживал
удаление, но и обновлялся каждую ночь. Теперь охват — только живые (профиль удалившегося умирает
на первом же ночном прогоне, первым шагом `recompute_taste`), а сырьё, агрегат и закладки уносит
новый проход `retention.purge_deleted_user_signals` с тем же grace, что у псевдонимизации
телефона.


## D-128 — ответы на обращения «Написать нам»: один раунд, читает автор (2026-08-30)

**Статус:** `decided`. **Гейты:** `product-manager` + `business-analyst` (форма и модель),
`ux-researcher` (флоу прочтения). Реализация — бэкенд: `models/feedback_reply.py`,
`services/feedback_service.py`, `api/feedback.py`, `api/admin.py`, миграция `d1f4a8c2e9b7`.

**Проблема.** Канал D-72 был глухим: человек писал в «Написать нам», строка падала в CRM, и
дальше — тишина. Модератор физически не мог ответить, а отправитель не мог узнать, прочитали ли
его вообще. Для альфы, где половина обращений — это баг-репорты, которые мы чиним за день, это
худший из возможных сигналов: люди перестают писать после первого молчания.

**Форма: один раунд, N ответов команды, юзер отвечать не может.** Обращение остаётся тем, чем
было, — заявкой, а не тредом. Команда может ответить несколько раз (сначала «уточните, на каком
экране», потом «починили»), автор их читает, но написать в ответ не может: чтобы продолжить, он
создаёт новое обращение.

Почему не полноценная переписка. Во-первых, мы не строим второй мессенджер: он у нас уже есть —
чат сделки, со своими ретеншном, жалобами на сообщение и модерацией фото; клонировать этот
аппарат ради багрепортов значит удвоить поверхность на ровном месте. Во-вторых, отвечающий
ровно один — владелец, и двусторонний тред с ним превращается в обязательство отвечать в темпе
мессенджера, которого никто не брал. В-третьих, пушей у нас нет (D-10 отложен в самый конец): о
реплике человек узнаёт, только открыв приложение, — а значит «живой диалог» всё равно бы не
получился, вышла бы переписка с задержкой в сутки, но с интерфейсом, который обещает минуты.

**Курсор прочтения — серверный.** `Feedback.user_read_up_to` — id последней прочитанной реплики
(прецедент D-110, `Deal.giver_read_up_to`): не timestamp (два `id` не совпадут, а два
`created_at` — могут) и не FK (знак не должен ехать назад из-за удаления строки). Двигается
только вперёд, через `GREATEST` — повторный вызов `/feedback/{id}/read` не 500-ит и не сбрасывает
знак. Не AsyncStorage: у обращения ровно один читатель, и «прочитал на телефоне — точка погасла
на планшете» здесь ожидаемое поведение; локальный флаг ещё и терялся бы при переустановке, то
есть точка «есть ответ» загоралась бы заново на давно прочитанном.

**Личность модератора наружу не отдаётся никогда.** В пользовательской схеме реплики ровно три
поля: `id`, `text`, `created_at`. Отвечает «команда SWAP», а не конкретный человек — иначе
недовольный автор получает имя, на которое можно пойти адресно, а у нас отвечающий один и он же
владелец. В CRM автор есть (`author_id`/`author_name`) — это аудит «кто ответил», по образцу
`UserReport.resolved_by`; FK — `ON DELETE SET NULL`, осиротевший ответ рисуется автором «—».
Отсутствие ключей автора в пользовательской схеме закреплено контрактным тестом, а не
договорённостью.

**Ответ на закрытое (DONE) разрешён; ретеншн от этого НЕ сдвигается.** «Дошли руки через неделю
после закрытия» — нормальный сценарий, и запрещать его значит плодить фиктивные переоткрытия.
Но статус ответ не двигает: forward-only (D-72) остаётся, `resolved_at` — якорь плановой чистки
`purge_feedback` — не переставляется. **Принятый риск:** ответ на 179-й день после закрытия
оставляет автору сутки на прочтение, потом строка уходит вместе с ответом. Альтернатива —
двигать `resolved_at` ответом — хуже: она даёт способ бесконечно продлевать хранение свободного
UGC-текста про человека простым «допишем ещё строчку», а это прямо против минимизации. Ответ на
NEW при этом переводит его в SEEN и штампует `seen_at`: ответ И ЕСТЬ просмотр, требовать до него
отдельный клик — гарантированно получить очередь, где статус врёт.

**Каскад ретеншна.** `feedback_replies.feedback_id` — `ON DELETE CASCADE`: `purge_feedback`
удаляет строку обращения, и ответы обязаны уходить вместе с ней. Иначе они пережили бы своё
обращение и остались свободным текстом модератора про человека, которого в журнале уже нет, —
класс дефекта, на котором проект уже получал HIGH. Покрыто тестом (`ни одной сироты`), а не
только объявлением в модели.

**Квота — только на отправке.** `enforce_feedback_quota` остаётся исключительно на
`POST /feedback`. Чтение списка и отметка прочтения ею не гейтятся: человек, упершийся в дневной
лимит, обязан дочитать ответ — иначе наказание за флуд превращается в блокировку входящей почты.
Приёмочный критерий, покрыт тестом.

**Правка 2026-08-30 (прогон гейтов, B-91): ответ пишется в админский журнал.** Изначально
`POST /admin/feedback/{id}/reply` не писал `AdminAuditLog` — очевидно по букве правила D-113
(«только НЕОБРАТИМОЕ или ДЕНЕЖНОЕ»), где ответ выглядит обратимым: строку в БД удалить можно.
Но удалить можно только строку — **доставленное человеку сообщение не отзывается**, и это тот же
случай, что выключение passkey и снятие бана: формально обратимо, а вопрос «кто это сделал»
встаёт всерьёз. Тем более что здесь модератор ГОВОРИТ ОТ ЛИЦА СЕРВИСА постороннему человеку.

Единственным следом до правки было авторство `FeedbackReply.author_id` — а оно обнуляется
(`ON DELETE SET NULL`, решение выше в этой же записи) при удалении учётки модератора, то есть
исчезает ровно в том случае, ради которого журнал и заводился.

Реализация: значение enum `FEEDBACK_REPLIED` + миграция `f3c8b1d27a54`. Запись делает сам
`feedback_service.add_reply`, а не роутер: там открыта транзакция вставки, а инвариант
`audit_service` требует того же коммита (журнал, который может разъехаться с реальностью, хуже
отсутствующего). Роутер передаёт только IP — единственное, что различает операторов при общем
пароле CRM (D-49). `reason` пустой намеренно: текст ответа живёт в `feedback_replies` со своим
окном (180 дней), а журнал — три года; копия молча удлинила бы хранение того же UGC.

**Открытый хвост (существующее поведение, не эта фича): обращение удалившегося человека.**
На гейтах всплыл факт, который стоит зафиксировать явно. Удаление аккаунта у нас **мягкое**
(D-33, `account_service`: ставится `User.deleted_at`, строка `users` остаётся) — значит
`ON DELETE CASCADE` на `feedback.user_id` **не срабатывает никогда**, и текст обращения переживает
удаление аккаунта. Единственный, кто его уносит, — плановая чистка, а она берёт **только
закрытые** (`status = DONE AND resolved_at < cutoff`). Следствие: **необработанное** обращение
человека, который удалил аккаунт, лежит бессрочно — свободный текст без срока хранения. Пока
объём альфы это терпит, но это дыра в минимизации, а не фича.

Здесь же — единственный пользовательский эффект, который эта фича добавляет: отвечать такому
человеку бессмысленно, вход ему закрыт (403 везде) и реплику он не прочитает. Поэтому в CRM
добавлен флаг `user_deleted` (`User.deleted_at IS NOT NULL`, тем же джойном, что даёт имя):
модератор видит это до того, как напишет, и не тратит время.

Что делать с хвостом — решать отдельно (кандидаты: абсолютный потолок по `created_at` для
необработанных, как в `purge_pickup_requests`, либо авто-закрытие обращений удалившихся). Статус
пункта — `open`.
### Мобильная половина

Экран ветвится на входе ЧЕТЫРЬМЯ исходами (`screens/feedback/feedbackThread.feedbackScreenState`):
грузим (три скелетон-карточки) → ошибка («Не удалось загрузить. Повторить») → обращений нет
(экран = прежняя форма целиком) → список («Твои обращения»). Формы «пока грузим» нет намеренно: у
вернувшегося она мелькнула бы неверным экраном, а если он успел печатать — текст пришлось бы
выдёргивать из-под пальцев. Отдельно: **404/405 от `GET /feedback` трактуется как «истории нет»** и
показывает форму — OTA доезжает до людей раньше деплоя бэка, и стена ошибки на ровном месте была бы
поломкой (тот же перекос уже ловили на `/wardrobe/model`).

«Написать ещё» — иконка в шапке, не плавающая кнопка и не полоса внизу: полоса читается как поле
чата, а FAB над списком из трёх карточек навязывает «пиши ещё». Форма — один компонент на оба входа.

Пока ответа нет, карточка говорит словами: «Отправлено. Скоро прочитаем.» → «Прочитали — ответим,
как разберёмся.» (по `seen_at`, который в модели уже был) → «Учли, спасибо.» для закрытого без
ответа. Есть ответ — свёрнутая карточка говорит «Команда SWAP ответила», развёрнутая показывает
врезку и молчит; разметка и озвучка берут эту строку из ОДНОГО правила, иначе незрячий получил бы
другой экран, чем зрячий.

Ответ команды — не чат-пузырь (грамматика живого диалога задала бы неверное ожидание) и **не
боковая полоса**: side-stripe запрещён и в DESIGN.md, и дизайн-гейтом. Итог — утопленная плашка
внутри карточки с уменьшенной маркой бренда и шапкой «Команда SWAP · дата». Имя именно такое, не
«Поддержка»: второе обещает SLA и смены операторов, которых физически нет.

Непрочитанное — точка 8×8 в пункте «Написать нам» (тот же приём, что для непрочитанных сделок), без
счётчика; гасится на РАЗВОРАЧИВАНИИ карточки с ответом, не на открытии списка. Непрочитанные наверх
не поднимаются: перестановка ломает память о том, где что лежало.

### Админская половина

Очередь стала карточками: поле ответа обязано стоять вплотную к тому, на что отвечаешь. Видна ветка
ответов с автором и временем — чтобы второй модератор не ответил вторым (внутри CRM автор виден,
наружу не отдаётся никогда). Ответ на закрытое обращение разрешён, статус не двигается.

Пометка **«Аккаунт удалён»** — красным в шапке и плашкой над полем ввода: после мягкого удаления
вход закрыт, ответ человек не прочитает никогда, и модератор должен это видеть ДО того, как
потратит время. Ввод при этом не блокируется — ответ может быть нужен для истории.

Закрытие обращения без единого ответа спрашивает подтверждение («человек увидит только „Учли,
спасибо“»). У удалённого аккаунта этот вопрос НЕ задаётся: он не увидит и этой фразы, а лишний
диалог на каждой мёртвой строке обесценил бы тот, который важен.

Статус после ответа берётся из ответа сервера, а не угадывается локально: бэк сам двигает
NEW → SEEN, и повторять его логику на клиенте — способ однажды с ней разойтись.



### D-129 · Пуши: скоуп, каналы и рамки — `decided` (owner + ресёрч 12 агентов, 2026-08-31)

**Решение владельца, три пункта:**

1. **RuStore из скоупа исключён** («не факт что мы будем туда публиковаться»). Каналы доставки —
   **FCM** (Android, раз мы уже в Google Play) + **APNs** (iOS). `mobile/plugins/withRustorePush.js`
   остаётся унаследованным артефактом. Это отменяет транспортную часть D-10 (RuStore primary +
   FCM data-only fallback), но не отменяет причину, по которой D-10 так решал, — см. п. 2.
2. **Уведомление в РКН о трансграничной передаче — не подаём, риск принят владельцем**
   (дословно: «ркн скип на мой риск»). Это осознанное исключение того же рода, что D-05
   (зарубежный LLM-модератор). Что остаётся работающей митигацией и обязано быть сохранено при
   любых правках: payload `{event_type, entity_id}` с `extra="forbid"`
   (`backend/app/services/push.py`) — за границу физически не уходит ни имя, ни текст, ни название
   вещи, человекочитаемое содержимое клиент забирает с РФ-бэкенда по `entity_id`. Ломать этот
   инвариант ради «красивого текста в пуше» нельзя: это последняя оставшаяся защита.
3. **Тихие часы 22:00–09:00** — пуши в это окно не доставляются.
   ⚠️ Открыто: замораживать ли на те же часы 6-часовое окно ответа на заявку
   (`deal_request_timeout_hours`). Ресёрч рекомендует замораживать; без этого получается худшая
   комбинация — ночью мы намеренно молчим, а заявка в это время тихо сгорает.

4. **Текст в конверте: `PUSH_COPY_MODE=alert`** (владелец, 2026-08-31). В payload кладётся
   КОНСТАНТНАЯ строка из `backend/app/services/push_copy.py`, выбранная по `event_type`,
   одинаковая для всех и без единой подстановки («Хотят твою вещь» / «Кто-то рядом хочет её
   забрать»). Персональных данных не прибавляется: `event_type` уезжает в обоих режимах, в
   `alert` он просто читаем человеком.
   **Почему не «строгий» `data`:** в нём человек не видит НИ ОДНОГО уведомления ни на одной
   платформе, а доставка рапортует `sent`. Проверено по исходнику установленного SDK, не
   рассуждением: Android в фоне не будит JS и рисует баннер только при непустом `title`/`text`
   (`expo-notifications`, `ExpoHandlingDelegate.handleNotification` + `shouldPresent`), iOS
   отдаёт пустой конверт фоновой задаче `expo-task-manager`, которой у нас нет.
   Дефолт в `config.py` переставлен на `alert` намеренно — дефолт обязан совпадать с тем, как
   система работает на самом деле, иначе забытая переменная в Coolify даёт тихий отказ фичи с
   зелёными метриками (тот же класс, что `WEATHER_ONECALL_VERSION`, см. releasing.md).
   Заперто тестом `test_default_copy_mode_is_alert_so_a_push_is_actually_visible`.
   Следствие для юр-текстов: галка согласия 11.1а обязана упоминать типовую строку — правка
   проведена через `legal-advisor` (2026-08-31). Его же вердикт по двум смежным вопросам:
   `CONSENT_VERSION` **не поднимаем** (согласие на пуши живёт отдельным полем
   `User.push_transborder_consent` с собственными ручками и к версионированному согласию входа
   не привязано — бамп ударил бы по всем, включая тех, кто пушей не касается), и
   **«без подстановок» — юридический инвариант, а не копирайтерское правило**: пока строка
   выбирается только по `event_type` и одинакова для всех получателей этого типа, она для
   перевозчика равна коду события, набранному словами. Появится подстановка (имя, название вещи,
   отрывок сообщения, сумма) — это уже «содержание сообщения», юр-тексты становятся неточными, а
   принятый риск за неподанное ст.12-уведомление опирается на ложную посылку. Записано там, где
   на это наткнётся тот, кто соберётся «персонализировать ради вовлечения» — в шапке
   `services/push_copy.py`.

**Таксономия (фиксируется ДО первой пуш-сборки — набор Android-каналов после создания неизменяем):**
пять категорий — «Сделки» (тумблера нет), «Сообщения», «Моя одежда», «Примерка» (на iOS только
факты о состоянии, без цен — Apple 3.1.1(a)), «Подборки» (**по умолчанию выкл**, отдельное
согласие: реклама по ст. 18 ФЗ-38).

**Каталог пушей:** 10 в первой волне, 8 во второй, 4 условно в третьей, 11 отвергнуто с причинами —
[docs/architecture/push-notifications-research.md](architecture/push-notifications-research.md),
сводка по группам — §3.0.

**Состояние кода на момент решения:** доставки нет и не было — токен не запрашивается
(`mobile/src/lib/registerForPush.ts:56`, заглушка `null`), провайдер всегда `NoopPushProvider`
(`backend/app/services/push.py:46-51`), `POST_NOTIFICATIONS` вырезан из манифеста
(`mobile/app.json`, `blockedPermissions`). Отсюда же следствие для D-10a: праймер не выдал ни
одного гранта, а флаг `push_primer_shown` ставится ДО показа и независимо от исхода
(`mobile/src/screens/favorites/FavoritesScreen.tsx:160`) — вся текущая база помечена «показан» при
нулевом эффекте, **старый ключ переиспользовать нельзя**.

**Gate:** ресёрч прогнан через `voltagent-biz:product-manager` (таксономия и каталог) +
`voltagent-biz:legal-advisor` (переклассификация категорий, юр-минимум) +
`voltagent-biz:ux-researcher` (частота, момент запроса разрешения, копирайт). Владелец —
по п. 1–3.


### D-130 · Нативные зависимости «впрок» в сборке 0.1.1: камера — да, share-sheet — нет — `decided` (owner + `license-engineer`, 2026-08-31)

**Контекст.** Сборка 0.1.1 всё равно едет ради пушей (D-129), а ревью магазинов платится один раз.
Владелец решил положить в неё нативные зависимости будущих фич гардероба, чтобы сами фичи потом
доехали по OTA без второй сборки. Гейт развёл эти два случая: они только выглядят одинаково.

**`expo-camera ~56.0.8` (MIT) — КЛАДЁМ.** Это тот редкий случай, когда «впрок» действительно
бесплатно: ноль новых разрешений (и `NSCameraUsageDescription`, и `android.permission.CAMERA` уже
объявлены `expo-image-picker` и уже используются живым кодом — `shootItemPhoto`, D-115/А), ноль
новых видимых поверхностей, deployment target не двигается (16.4 требует и picker). Под пункт
2.3.1 Apple про «dormant features» не подпадает: обнаруживать нечего, это слинкованная библиотека,
а не спящая функция. Сама фича «серия» сверху — чистый JS, доедет по OTA целиком.

**Два условия обязательны, без них зависимость вредна:**

1. **`barcodeScannerEnabled: false` + `"expo": {"autolinking": {"buildFromSource": ["expo-camera"]}}`
   в `package.json`.** По умолчанию `expo-camera` тянет `com.google.mlkit:barcode-scanning` и
   `play-services-code-scanner` — проприетарный код Google, который ходит в сеть через Play
   Services. Сканера штрихкодов у нас нет и не планируется. Флаг действует ТОЛЬКО при сборке из
   исходников: у prebuilt-модуля ML Kit уже внутри AAR. Цена — Gradle собирает камеру из
   исходников, локальная сборка дольше на несколько минут. Мы уже писали `withPushNativeGuards.js`
   ровно из-за такой же болезни (Firebase успевал отправить FID до согласия) — тащить ещё один
   ненужный компонент Google в проект с политикой «no trans-border» против собственного прецедента.
   Проверка после `expo prebuild`: в `android/gradle.properties` обязано появиться
   `expo.camera.barcode-scanner-enabled=false`.
2. **`cameraPermission` посимвольно совпадает со строкой в блоке `expo-image-picker`.** Оба плагина
   пишут один ключ `NSCameraUsageDescription`, выигрывает последний — расхождение молча заменило бы
   нашу русскую строку английским дефолтом Expo, и в App Store уехал бы англоязычный диалог.

**`expo-share-intent` — НЕ КЛАДЁМ, фича отложена до сборки, в которой поедет сама.** Замысел
«зависимость сейчас, фича потом» здесь неисполним, и это не осторожность, а устройство платформы:

- **На iOS нативная часть И ЕСТЬ видимая функция.** Расширение с `NSExtensionActivationRule`
  впекается в бандл, рантайм-выключателя у Apple нет. Значит SWAP появляется в системном меню
  «Поделиться» с первого дня 0.1.1, а обработчика нет: человек выбирает нас, видит вспышку UI,
  попадает в ленту, фото никуда не уходит. Это читается как поломка, а рискуем мы при этом не
  шерингом, а релизом пушей, который едет тем же билдом (Apple 2.1 + 2.3.1, где слово «dormant»
  названо буквально).
- **Экономия наполовину фиктивна:** набор поддерживаемых типов контента заморожен на сборке.
  Ошиблись в правилах активации — новая сборка всё равно.
- **Продуктовая посылка не проверена:** Wildberries и Пинтерест в шеринг чаще кладут ССЫЛКУ, а не
  картинку. Пока не замерено, что они отдают на самом деле, мы платим за нативную часть под
  неподтверждённый сценарий.
- **Пин без ветки исправлений:** `7.0.0` — единственный и последний релиз линии SDK 56, поддержка
  ушла в 8.x/SDK 57, мейнтейнер один.
- **Скрытая цена credentials:** новый bundle ID расширения + App Group + provisioning на
  индивидуальном аккаунте (Team `4SD7ASZ9R8`) — ещё один интерактивный раунд.

**Когда вернёмся:** честная форма не «нативка сейчас, фича потом», а «минимально полная фича
сразу» — расширение с настоящими правилами плюс JS-обработчик, отдающий фото в существующий флоу
заведения вещи. Тогда ревью проходит рабочая функция, а богатая версия доезжает по OTA. Плюс
отдельный проход `legal-advisor`: контейнер App Group — новое место хранения фото пользователя,
его надо внести в инвентарь ПД и в политику.

**Gate:** `voltagent-biz:license-engineer` (полный разбор лицензий, транзитивных зависимостей,
разрешений и правил магазинов) + решение владельца по скоупу.


### D-131 · Согласие на пуши слито с трансграничным — `decided` (owner, риск принят явно, 2026-08-31)

**Решение владельца, дословно:** «мне не нравится куча галок. объединяем все в одну галку которая
trans_border и проставляем true всем у кого trans_border true. доку правим под это. **на мой страх
и риск**».

**Что было.** D-129 завёл ОТДЕЛЬНОЕ согласие на доставку уведомлений
(`User.push_transborder_consent`, галка в шторке праймера, ручки `POST/DELETE
/users/me/push-consent`). Так требовал гейт `legal-advisor`: у согласий разный предмет
(фотографии против идентификатора устройства) и разные получатели, поэтому одно не заменяет
другое.

**Что стало.** Гейт доставки читает `User.trans_border_consent` — то же согласие, что гейтит
нейромодерацию фото (Цель 4) и примерку (Цель 7). Отдельная галка, обе ручки и очередь досыла
согласия удалены. Миграция `b8e4f1a37c29` проставила `push_transborder_consent = true` всем, у
кого есть трансграничное согласие (идемпотентно; на дев-базе 10 строк). Колонка оставлена мёртвой
и не читается — снос отдельной уборочной вместе с `taste_profile_opt_in` (прецедент D-127:
дропнутая колонка ломает откат образа, который в Coolify делается одной кнопкой).

**Чем именно рискуем — записано, чтобы не выглядело недосмотром.** В журнале согласий теперь
зафиксировано, что человек согласился на передачу идентификатора устройства Google и Apple, тогда
как спрашивали его про фотографии. Позиция `legal-advisor` (разделять) не изменилась — она
перекрыта решением владельца, в одном ряду с D-05 (зарубежный LLM) и D-129 п. 2 (неподанное
ст.12-уведомление). Смягчение: пока у человека нет разрешения ОС и токена, наружу не уходит
ничего.

**Что обязано было измениться вместе с этим, иначе объединение ломает соседнюю функцию:**
выключение уведомлений в системных настройках **больше не отзывает согласие** — оно теперь общее,
и отзыв молча выключил бы человеку обработку фотографий. Модуль переименован в
`lib/pushTokenSync.ts`: снимает только токен устройства. Заперто тестом «выключили уведомления →
токен снят, согласие НЕ отозвано».

**Открытые хвосты (за владельцем и `legal-advisor`):**
- `CONSENT_VERSION` не поднят по прямому указанию (расхождение версии закрывает вход ВСЕМ,
  releasing.md). Но §12.2 нашего же `pd-consent.md` называет изменение состава получателей
  основанием повторно показать экран согласий — по букве документа бамп показан.
- Человек, снявший галку трансграничной передачи при регистрации, пушей не получит, **и плашка над
  лентой ему об этом не скажет**: после упрощения она смотрит только на разрешение ОС. Путь
  починки у него прежний — 403 при публикации или примерке.
- Метрика `push_send:no_consent` сменила смысл: теперь это «нет трансграничного согласия».
- Юр-тексты (`pd-consent.md`, `privacy.md`) переписаны под объединение — 13 и 7 правок
  соответственно, перечень в отчёте прогона. Их должен прочитать `legal-advisor`.

---

### D-132 · Реферальная регистрация: привязка по HMAC номера, без SMS с лендинга — `decided` (owner + 5 гейтов, 2026-09-02)

**Задача владельца.** Друг получает ссылку, открывает с телефона, ставит приложение — и приложение
САМО знает, кто его привёл. Ручной ввод кода в приложении отвергнут владельцем явно.

**Почему нельзя «как у всех».** Детерминированной атрибуции установки на iOS не существует:
Apple запрещает фингерпринтинг безусловно, независимо от согласия ATT («Fingerprinting is never
allowed» — Developer Program License Agreement), а вероятностный матч, на котором живут Branch,
AppsFlyer и Adjust, это ровно он. Плюс любой из этих SDK — новая трансграничная передача для ВСЕХ
пользователей, а не только для приглашённых. Firebase Dynamic Links, к которому отсылает половина
гайдов, закрыт 25.08.2025.

**Решение.** Привязку ведём не к устройству после установки, а к НОМЕРУ до неё — телефон в этом
продукте и так является личностью (вход по SMS, номер уникален, стартовый бонус один раз на номер).

```
swapswap.ru/i/<токен>                     токен — случайная непрозрачная строка, lookup по таблице
   ├─ Android → «оставь номер» → Google Play
   └─ iOS     → «оставь номер» → App Store
                     │
                     └─ в БД: HMAC-SHA256(номер, серверный ключ) → id ссылки, TTL 30 дней
                        сырой номер НЕ сохраняется нигде; SMS с лендинга НЕ отправляется
                     │
   первый вход в приложении обычным путём (наш SMS-код)
                     │
                     └─ HMAC подтверждённого номера → поиск заявки → «Тебя пригласила Аня»
                        [Да, всё верно] → Referral(CREDITED), +7 баллов пригласившей
                        [Это не я]      → заявка гасится, начисления нет
```

**Ключевой ход — почему подтверждение переехало в приложение.** Гейты разошлись во мнениях, и
разошлись по существу. `legal-advisor` требовал подтверждать номер SMS-кодом на лендинге: согласие
на обработку своих ПД может дать только сам субъект, поэтому галочка, поставленная тем, кто вбил
ЧУЖОЙ номер, юридически ничтожна. `business-analyst` требовал обратного: публичная неавторизованная
форма, отправляющая SMS на произвольный номер, — это готовый инструмент SMS-бомбардировки.

Оба правы про свой риск. Развязка: **мы не действуем на основании непроверенного ввода вообще.**
Лендинг только запоминает производную от строки и молчит. Владельца номера мы узнаём тогда и
только тогда, когда он приходит сам и подтверждает владение нашим же обычным входом. Отправки
третьему лицу нет — значит нет и вектора бомбардировки; действия на основании чужого согласия
нет — значит нет и ничтожного согласия.

**HMAC, а не голый хэш** (owner, 2026-09-02). Российских мобильных номеров меньше миллиарда,
`sha256` перебирается на видеокарте за секунды — голый хэш не защищает ни от чего. Ключ живёт в
переменной окружения и в базу не попадает, поэтому украденный дамп не восстанавливает ни одного
номера. ⚠️ Это НЕ анонимизация: оператор сопоставить может, значит это по-прежнему ПД со всеми
обязанностями.

**Экономика** (owner, 2026-09-02): **7 баллов** пригласившей за подтверждённого друга, **лимит 5 в
сутки**. Приглашённый получает обычные 9 стартовых и ничего сверх — две цифры сразу не плодим.
Ориентир: вещь в состоянии GOOD стоит 3, 7 или 10 баллов, то есть приведённый друг ≈ одна вещь
среднего тира. Ниже стартовых 9 намеренно: приглашать не должно быть выгоднее, чем прийти самому.
~~Выкатываем с `REFERRAL_REWARD_POINTS=0`~~ — **отменено в тот же день.** Владелец велел назвать
обмен прямо в карточке («ей расхламление, тебе баллы»), и при нуле этот текст врёт. **Выкатываем
сразу с семёркой.** Ноль остаётся дефолтом кода как выключатель, но не значением выката. Задним
числом не пересчитываем.

⚠️ Security-следствие (гейт 2026-09-02): при нуле ветка суточного капа не исполняется вовсе, то
есть найденная гонка в капе проявилась бы ровно в момент включения денег. Тестировать её надо на
семёрке, а не на дефолте.

**Что НЕ строим на первой итерации.** Play Install Referrer API. С привязкой по HMAC он перестал
быть фундаментом и стал улучшением: механика платформенно-независима и на Android работает так же.
Первая версия целиком уезжает по OTA плюс деплой бэка и лендинга — **нативной сборки и ревью
магазинов не требуется вовсе**. Install Referrer прицепим к любой следующей нативной сборке, чтобы
убрать у Android шаг с вводом номера.

**Место в приложении** (`ux-researcher` + `impeccable`): единственная точка входа — карточка внизу
профиля. Отвергнуты: шапка ленты и плашка над ней (там уже четыре жильца, и в `PushBanner` прямым
текстом «три плашки разом это переходное состояние ЭТОГО релиза»), пустое состояние ленты (человек
в роли берущей, просить рекомендовать продукт, который только что показал пустоту, — худший
момент), церемония после передачи вещи (мандат «два пика и не обрастает видами» + прецедент D-125:
промо сразу за наградой обесценивает награду), момент нехватки баллов (обещание по срокам нечестно
— вещь ждёт 6 часов, реферальный балл придёт через дни).

**Согласие на лендинге — подписью под кнопкой** (owner, 2026-09-02, риск принят явно).
`legal-advisor` рекомендовал отдельный активный чекбокс. Владелец выбрал более лёгкий вариант:
«Нажимая кнопку, соглашаюсь с политикой обработки персональных данных» под кнопкой отправки.
Это осознанное отступление от рекомендации гейта, зафиксированное здесь как решение владельца по
прецеденту D-05 и памятке `owner-legal-risk-posture`.

**Открытые хвосты:**
- `legal-advisor` перечитывает схему заново — его первый вердикт писался под подтверждение SMS на
  лендинге, которого больше нет, и половина его условий теперь звучит иначе.
- Правки `pd-consent.md` (новая цель), `privacy.md`, `tos.md` (правила начисления и аннулирования
  реферальных баллов). **`CONSENT_VERSION` не бампаем**: согласие даёт человек без учётной записи,
  оно физически не проходит через гейт входа, а расхождение версии однажды заперло вход всем.
- `product-manager` дал REVISE по срокам, а не по конструкции: терминальный шаг воронки молчит с
  26.08 (ноль подтверждений передачи при живых принятых заявках), и он считает, что заливать людей
  в воронку с неработающим концом преждевременно. Владелец решил строить — риск принят.
- Остаточный фрод, не закрываемый логикой: человек с двумя SIM-картами регистрирует второй аккаунт
  по своей же ссылке. Разные номера = разные личности с точки зрения системы; лечится только капом.

---

### D-133 · «Корешок»: заявка «Хочу забрать» прямо из ленты после свайпа вправо — `decided` (owner + PM/BA/impeccable, 2026-09-03)

**Проблема.** D-89 (2026-08-12) замерил 39 сердечек → 1 заявка; баннер «сердечко ≠ заявка»
объяснил людям двухшаговость, но путь не укоротил. PM-гейт на данных 14 дней: 2.5% правых
свайпов доходят до заявки (39 из ~1560), 2.8 заявки в день. До «Хочу забрать» четыре шага: свайп
вправо → таб «Избранное» → открыть вещь → кнопка. Каждый шаг — выход из скан-режима, на каждом
отваливаются.

**Решение.** После ack свайпа вправо в ленте, внутри рамки карточки, появляется **корешок** —
бумажный талон с фото только что сохранённой вещи, наклон −1.5°, цена против свободного остатка
и CTA «Хочу забрать». Не блокирует колоду, живёт 6 с (первая заявка 8 с), уходит сам, по крестику
или со следующим свайпом; правый свайп заменяет вещь на месте. По тапу выпрямляется и становится
«Заявка отправлена · Отменить» на 3 с. Путь: свайп → тап. Спека —
[architecture/claim-prompt-spec.md](architecture/claim-prompt-spec.md).

**Экономика не меняется.** Тот же `POST /items/{id}/request` (D-18: `Deal(REQUESTED)` +
`PENDING_ACCEPTANCE`, холда нет, овер-коммит-гард D-97), тот же `withdraw` (D-97, без последствий).
Новых правил экономики нет: потолок живых заявок из условий PM/BA был реализован и **отклонён
владельцем после реализации** (п. 8 ниже). Единственное новшество в `request()` — advisory-лок
получателя под гардом D-97 (закрыл TOCTOU гарда) и структурные `details` в ошибках, по которым
клиент рисует состояние корешка, а не тост.

**Что решил владелец 2026-09-03 по развилкам гейтов и плана:**

1. Концепт корешка принят; **полноэкранный «матч»** (название чужого паттерна) отвергнут: это не
   матч, никто никого не выбрал, вещь может уйти другому; 15–30 прерываний скан-режима за
   сессию; `moment` занят двумя пиками (D-47); `<Modal>` останавливает ленту.
2. **Компактный вид удалён**: полоса 52 pt не закрывает инфо-блок следующей карточки (его высота
   плавает) и режет либо название, либо чипы. Вместо деградации — после трёх **явных отказов** за
   сессию (крестик, «Оставить в избранном», полный таймаут — и только от живого предложения, на
   которое хватало баллов) корешок не показывается до следующего холодного старта; уход по
   свайпу, подмена следующим правым свайпом, навигация и сброс колоды отказом не считаются
   (иначе три сохранённые подряд вещи выключали бы корешок); успешная заявка **из корешка**
   сбрасывает счётчик. В узком окне — полный вид без вторичного действия.
3. **Крестик** справа сверху во всех состояниях: в предложении = «Оставить в избранном», после
   отправки только прячет (заявку не отзывает), пока запрос в полёте — неактивен.
4. **Таймеры** (`CLAIM_MS`): обычный 6, первая заявка 8, отправлена **3** (было 5: «ждёт слишком
   долго»; то же для «уже отправлена»), отменена 2.5, уже забрали 3 (то же для «хозяйка ушла» и
   «хозяйка уже приняла»), нехватка баллов постфактум 6, ошибка 8, скринридер 15; «сначала имя» и
   запрос в полёте — без таймера.
5. **«Отменить» после отправки** = `withdraw` (D-97), затем клиент **повторно ставит favorite**
   (`swipeRight` без сигналов, идемпотентно): `request()` удаляет `Favorite`, `withdraw()` не
   восстанавливает, а копия обещает «Баллы при тебе, вещь в избранном». Вариант BA «вещь снова в
   ленте» перекрыт. Ленту после отмены не бампать.
6. **`FavoriteHintBanner` снят с клиента**: корешок в состоянии «первая заявка» его заменяет (строка
   «Хозяйка увидит твой профиль. На ответ у неё 6 часов.»). Пульс сердца на табе (D-89) остаётся.
   `favorite_hint_seen_at` и его ручка на бэке остаются без миграции — их зовут старые APK.
7. **Флаг первой заявки — серверный** `users.request_hint_seen_at` (зеркало D-89), ставится
   сервером в транзакции первой успешной заявки, бэкфилл всем, кто уже был receiver'ом. BA FR-6.4
   («флаг не нужен») перекрыт: строка про профиль и 6 часов нужна ровно один раз.
8. **Бэк реализует из условий PM/BA**: `details: {mine}` в 409 `already_requested`
   (BA FR-4.6, вариант a: повтор своей же заявки после потерянного ответа неотличим от «опередил
   другой», а реакция противоположная; `mine` = «сделка-блокер моя» независимо от её статуса;
   чужая живая сделка раскрывается как `mine: false` только пока вещь в `PENDING_ACCEPTANCE`,
   иначе `item_not_available` без `details` — security-ревью, оракул);
   структурные `details: {need, free, committed}` в 422 `insufficient_points`; конверт ошибок
   получает необязательный `details`; таймаут ответа хозяйки **остаётся 6 ч** (амендмент D-174: 12 ч)
   (`DEAL_REQUEST_TIMEOUT_HOURS`, T1c в силе; PM: снижать до 2–3 ч только при DAU ≥ 50 или доле
   таймаутов < 30%); `client:claim_stub` в allowlist аналитики (`event/first/shown_ms/reason`);
   `profile_name_required` остаётся 403 (роутер, до сервиса), клиент ловит по коду, не по статусу.
   **Отклонённые условия PM:**
   - **«Отмена только в течение 5 минут после подачи» — ОТКЛОНЕНО**: противоречит D-97
     (отзыв `REQUESTED` без последствий и без окна, кнопка в «Мои заявки» бессрочна); окно на
     корешке при бессрочной кнопке в «Мои заявки» было бы фикцией.
   - **Потолок 3 живых `REQUESTED` на получателя (`DEAL_MAX_LIVE_REQUESTS`, 422
     `request_limit`) — ОТКЛОНЁН владельцем 2026-09-03 после реализации, код удалён.**
     Формулировка владельца: «замок — это баллы, которых у человека просто нет, потому что цена
     каждой живой заявки уже зарезервирована гардом D-97 (balance − Σ живых REQUESTED ≥ price),
     что из ленты, что из избранного; стартовых 9 баллов на «слишком много» не хватит, потолок
     сверху дублирует деньги». Обоснование PM (гард контролирует баланс, не количество; кап режет
     «запер пять вещей двумя тапами») не принято: при зарезервированной цене каждой заявки «пять
     вещей» стоят пять цен. От условия остался advisory-лок под гардом (ниже) и метрика
     наблюдения «live REQUESTED в районе, пик» в guardrails.
9. **Пуш-праймер** после первой заявки (D-129) поднимается после ухода корешка, не поверх листания.
10. **Dwell следующей карточки на паузе** всё время показа (feed-signals §4.2, как у tg-нуджа):
    корешок закрывает её инфо-блок и часть фото.

**Альтернативы, отвергнутые ещё на плане:** пятая плашка в верхнем слоте (растворяется в
«сообщениях от системы», плюс требование владельца), action-toast (нет цены против остатка),
bottom sheet (модальность, B-13/B-55, тот же третий шаг раньше), карточка в колоде как
`TgNudgeCard` (блокирует поток, резерв баллов жестом), кнопка на каждой карточке до свайпа (меняет
контракт колоды; кандидат на A/B), долгое нажатие на ♥ (скрытый жест), тёмный/розовый drench
(материал тоста и церемонии), полоса-таймер (давление без причины).

**Метрики и откат** (PM-гейт, дословно в спеке §1): заявок на 100 правых свайпов (база 1 на 39) и
медианное время свайп → заявка; guardrails еженедельно — % HANDED_OVER за 72 ч (красный < 20%),
заявки → AGREED (красный < 35%, база 49%), live REQUESTED в пике (красный > 10, база ~2), среднее
время в PENDING_ACCEPTANCE (красный > 6 ч), конверсия свайпа в REQUESTED (красный > 6%). Откат:
«если 72h-метрика < 20% И одновременно REQUESTED в пике > 10 → откатить в течение суток»;
«если упадёт ≥ 12%, вернуть всё как было». Ожидание PM: заявки ×2–2.5 полезны, ×3+ вредны
(каждая вынимает вещь из ленты на время ответа). Откат — чистый JS, едет OTA.

**Последствия для кода.** Mobile: `components/feed/ClaimStub.tsx` + редьюсер `lib/claimStub.ts`,
стейт в `FeedScreen`, рендер в `cardArea` деки, `dwellPaused` += `claimStubUp`, снятие
`FavoriteHintBanner`, `usePoints.refresh()` на маунте/форграунде ленты. Backend: миграция
`d3f7a1c95b28` (`request_hint_seen_at` + бэкфилл всем, кто был receiver'ом любой сделки),
`request_hint_seen` в `/users/me`, `details` в `AppError`/конверте (ключ только когда не None —
форма прочих ошибок не меняется), `mine` в 409, структурные числа в `InsufficientPoints`
(только request-time; ledger-level путь из `apply_ledger_entry` — `with_details=False`, там
`have` — баланс пользователя леджера, а не вызывающего), allowlist. **Advisory-лок получателя в
`request()`** — до этого гард D-97 шёл без лока, и два параллельных запроса одного человека при
балансе на одну вещь проскакивали оба (TOCTOU); теперь порядок `SELECT items FOR UPDATE` →
`pg_advisory_xact_lock(receiver_id)` → гард → `INSERT deals` в SAVEPOINT → flip вещи → отметка
`request_hint_seen_at`, и пара параллельных даёт ровно `[200, 422 insufficient_points]`
(`test_overcommit_guard_holds_under_concurrency`). Проверка живой сделки стоит **до** проверки
статуса вещи — иначе автор на повторный тап получал бы `item_not_available` про свою заявку.
**Гейты 2026-09-03: `tester` APPROVE, `security-reviewer` approve.** По MEDIUM security
(`withdraw()` не откатывал `request_count`, а healer `_HEAL_REQUEST_SQL` считал отозванные
сделки — накрутка ранжирования своей вещи циклом «забрать → отменить», из корешка это два тапа)
правка внесена в этот же выкат: декремент в `withdraw()` и исключение `RECEIVER_WITHDRAW` из
`_HEAL_REQUEST_SQL`; плюс сужение оракула (`already_requested{mine:false}` только при
`PENDING_ACCEPTANCE`, иначе `item_not_available`) и ledger-level `InsufficientPoints` без
`details`. Две LOW отложены сознательно — T-12.

**Открытые хвосты:** Android и узкое окно глазами не проверены; тестов компонента нет (jest без
`jest-expo`, та же развилка, что T-6; T-12); разрез метрик по входу (`Deal.source` PM / `source`
BA) в набор не вошёл — целевая метрика по всем входам; `already_sent` без «Отменить» (409 не
несёт `deal_id`); две LOW security, отложенные сознательно (T-12): `already_sent` показывается
и для уже принятой моей сделки (`mine: true` при `AGREED`), свободные строки `event`/`reason` без
серверного enum'а.

### D-134 · Разбор образов дня в CRM: подпись хранится снимком, а не пересчитывается — `decided` (owner, 2026-09-04, без гейтов по его решению)

**Контекст.** Владелец разбирает выдачу «Образа дня» по кадрам: смотрит картинку и говорит «тут не
по погоде». Ответить было нечем — в БД лежал только результат (`looks` + `look_items`), а входы
подбора (баллы вещей, пороги, утепление) считались на лету и умирали вместе с запросом. Сначала это
закрыли терминальным скриптом (`backend/scripts/daily_looks_dump.py`), но по нему видно только
«сейчас», а разбор идёт спустя дни.

**Решение.**

1. **Подпись под кадром сохраняется в момент показа** — `looks.shown_at` + `looks.shown_as` (JSONB,
   миграция `a5c9e2b74f10`). Внутри: сырые величины погоды, `t_ref`, тон и текст баджа, ГОТОВАЯ
   фраза чипа, вторая строка off-weather и баллы участников на тот момент. Пишется **ровно один
   раз**, на первой выдаче слейта с погодой (`api/wardrobe._remember_shown`).
   Почему один раз: вопрос «что показали в то утро» имеет один ответ; перезапись превратила бы его
   в «что показали в последний раз».
   Почему нельзя пересчитать потом: снимок погоды живёт в Валки час и в БД не попадает.
   Почему баллы снимком: у вещи могут переопределить утепление или атомик, и пересчёт задним числом
   описывал бы решение, которого подбор не принимал.
2. **Фразу собирает сервер** — `services/look_caption.py`, зеркало `mobile/src/lib/weather.ts`.
   Слова «Сейчас» и «облачно» живут только на клиенте, а в CRM нужна ровно та строка, что была на
   экране. Копия помечена как копия и заперта `tests/test_look_caption.py` с примерами из
   клиентского теста.
   Отдельная ловушка внутри: округление половины. Питон округляет к чётному (`round(16.5) == 16`),
   `Math.round` — вверх (17). Первый же прогон на живых данных дал ощущаемую 16.5, то есть со
   встроенным `round` в CRM стояла бы подпись, которой на экране не было. Формула — `floor(x + 0.5)`.
3. **Экран** — `/analytics/looks` в CRM (`AnalyticsLooksPage.vue`), ручка
   `GET /admin/analytics/daily-looks`. Ничего не пересчитывает: снимка нет — карточка честно
   говорит «подписи не было», а не подставляет правдоподобную.

**Что этот разбор уже нашёл на проде (2026-09-04, 9 образов за неделю, 2 аккаунта).**

- **Плоский аксессуар съедает полосу комфорта.** `outfit_service.comfort_band` считает по всем
  вещам, включая сумку; у сумки кривая ровные 60 при пороге комфорта 62 — значит окна нет ни при
  какой температуре. У всех шести образов с розовой сумкой полоса пустая, у трёх без сумки —
  нормальная. Бадж от этой же беды защищён списком `_BADGE_GROUPS`, полоса — нет.
- **Тот же аксессуар искажает ранжирование.** Образы сортируются по СРЕДНЕМУ баллу участников, и
  сумка с её 60 ниже любой шмотки: каждая добавленная вещь тянет среднее вверх. Из-за этого
  трёхслойный скелет (платье + верх + низ), объявленный последним по предпочтению, выигрывал у
  обычного «верх + низ» — 74.75 против 74.00 на реальном образе `look 26`.
- **Ни одного сохранения в лукбук за неделю** при ежедневном платном рендере; один образ скрыт.
- **Верхней одежды нет ни у одного из двух шкафов**, поэтому при дожде бадж говорит «промокнешь», а
  предложить в ответ нечего.

Правки подбора по этим находкам НЕ делались: это экономика выдачи, отдельный заход.

### D-135 · Гардероб: fashn `packshot` перед вырезкой фона, с фолбэком на починенную локальную маску — `decided` (owner, 2026-09-04, без гейтов по его решению)

**Контекст.** Вырез вещи в гардеробе делала самописная маска (u2netp, `services/bg_removal.py`).
Владелец на живом кадре: «шакалит по качеству и накладывает тени по контуру», плюс вешалка
остаётся частью вещи — маска не знает, что это не одежда. Замер на его фото (рубашка на
вешалке, тёмная дверь) показал, что большая часть потерь — наша, а не модельная.

**Решение, три части.**

1. **Локальная маска починена** (бесплатно, без новой модели). `bg_removal_input_px` был 512 и
   ужимал исходник ДО склейки — при том, что сеть смотрит на фиксированные 320×320 и точности
   ужимание не добавляло, только резало выход (960×1280 → 384×512). Теперь потолок 1600, маска
   считается на 320 и накладывается на полный кадр. Кайма: кривая по альфе (90…170) + сжатие на
   2 px (`finish_mask`). Замер: полупрозрачных пикселей 3.1% → 0.7%, остаток на треть светлее.
   Полностью тёмный контур так не снять — краевые пиксели смешаны с фоном самой камерой.
2. **Перед маской — fashn `packshot`** (`services/packshot.py`, воркер `workers/wardrobe.py`):
   убирает вешалку и комнату, выпрямляет вещь; прозрачности не отдаёт (только белый фон), поэтому
   альфу режет следующий шаг — наша маска, которой на белом работать проще всего. Сетевой шаг
   идёт ВНЕ семафора CPU: партия из пяти не выстраивается в очередь по 20 с. **Любой отказ или
   таймаут → маска по оригиналу, как раньше**; в аналитике две линии `wardrobe_bg_packshot` /
   `wardrobe_bg_packshot_fallback` — вторая и есть сторож недокументированной модели.
   Kill-switch `BG_REMOVAL_PACKSHOT_ENABLED` (по умолчанию выключен; флаг — в окружении ВОРКЕРА).
3. **Лоадер** (мобилка, OTA): подпись прелоадера партии по фазе — «Разглаживаем, подожди
   чуть-чуть» (формулировка owner'а), когда вещи уже на месте; тост с тем же словом после
   одиночного добавления. Плитка и так «дышит» оригиналом, не хватало своей подписи на эти
   полминуты (owner: «17 секунд это много»).

**Что известно про модель (важно для будущего).** `packshot` живая, но в публичной документации
fashn её нет (`docs.fashn.ai/api-reference/packshot` → 404); схема входа снята опросом API
2026-09-01 (`product_image`, `prompt`, `image_context`, `resolution`, `generation_mode`,
`output_format`, `num_images`, `seed`, `return_base64`; ни `background`, ни `category`). Цена
замерена балансом 2026-09-04: **1 кредит ≈ 6 ₽ на fast/1k, ~17 с** (`background-remove` стоит
столько же, но вешалку оставляет). Дефект: модель перерисовывает, а не вырезает — на тестовом
кадре пропал нагрудный карман. В ЛЕНТУ пэкшот не идёт: там картинка обещает состояние, от
которого считается цена.

**Трансграница (уточнено security-ревью 2026-09-04).** За границу уезжает ОРИГИНАЛ кадра, в
котором у домашней вещи бывает квартира, и уезжает автоматически на каждой добавленной вещи. Это
НЕ то же, что цепочка примерки: та шлёт вырез (`wardrobe_service.display_key`) и только по явному
запросу. Поэтому шаг гейтится `User.trans_border_consent` — единым трансграничным согласием
(pd-consent.md, Цель 4 «включая трансграничную передачу», охватывает и Цель 7) — ровно как детект
в `api/vision.py` на том же активе; без галочки внешнего вызова нет, режем локально.
**Вопрос к тексту согласия — закрыт решением владельца 2026-09-07.** Расхождение остаётся
фактом: текст Цели 4 перечисляет действия закрытым списком («для проверки категории и
состояния»), Цели 7 — примерку; косметическая перерисовка кадра гардероба ни там, ни там не
названа, и «Отзыв и последствия» про гардероб молчит. Владелец включил пэкшот на проде, риск
принял на себя явно («риски на меня»), гейт `legal-advisor` снят им. Код-гейт по флагу
`trans_border_consent` при этом стоит: без галочки внешнего вызова нет. Правка текста согласия —
по желанию владельца, не блокер (в русле D-05 и общей позиции по legal-рискам альфы).
Первая редакция этого пункта ссылалась на решение 2026-08-26 про «снимок вещи» и была неточна
по объёму. Докстринг `bg_removal.py` про «ZERO trans-border» переписан.

**CRM и кадр примерки (security-ревью 2026-09-04, HIGH-2).** pd-consent.md Цель 7 обещает, что
результат примерки «доступен только самому пользователю». Поэтому `/admin/analytics/daily-looks`
отдаёт кадр ТОЛЬКО когда он нарисован на готовой фигуре (наш сток из публичного бакета); на своём
фото человека кадр скрыт (`frame_hidden`), разбор держится на подписи, баллах и составе. Источник
рендера пишется на строку образа в момент рендера (`looks.rendered_on_preset`, миграция
`b6d1f3a28c47`, `workers/look_tryon.py`): судить по текущей фигуре нельзя — опасен дрейф «рендер
на своём фото → переход на сток», при котором кадр на теле человека показался бы как стоковый.
Для легаси-строк без записи угадывать по текущей фигуре нельзя по той же причине (ревью, N8):
такой кадр отдаётся только тому, кто фигуру никогда не выбирал (ключа нет — рендер шёл на
пресете по умолчанию), остальные легаси-кадры скрыты; окно ≤ 14 дней, дальше отметка есть у всех.
Если
владельцу нужны и кадры на своём фото, это карв-аут в тексте согласия по образцу privacy.md §3.3
(основание, границы, журнал), гейт `legal-advisor`.

**Выкат.** Бэк (миграция `b6d1f3a28c47` применяется на старте API), затем воркер — именно в этом
порядке: воркер, поднятый раньше миграции, не запишет результат рендера, пока API не догонит.
Потом `BG_REMOVAL_PACKSHOT_ENABLED=1` в окружении воркера — **включён владельцем 2026-09-07**,
вопрос по тексту согласия закрыт его решением (см. выше);
мобилка — OTA. **OTA опубликован 2026-09-07** с коммита 04cc034 (префлайт полный + `--ota` зелёные):
линия 0.1.1 — group `2208999f`, линия 0.1.0 — group `011baa04`, ветка `production`, обе платформы.
мобилка — OTA. Кадры сравнения — `tmp-packshot/RESULT.png` (не в git).

**Ревью 2026-09-04 (три линии: бэк-корректность, security, мобилка) — что починено и что принято.**
Починено в тот же день: гейт согласия на пэкшот (HIGH-1) и скрытие кадра на своём фото в CRM
(HIGH-2) — см. выше; выход пэкшота проверяется как картинка и при провале маски на нём идёт
вторая попытка по оригиналу (F1); mime data-URL по расширению оригинала (F2); бюджет провайдера
на 5 с меньше бюджета воркера, чтобы в лог доезжала причина, а не общий TimeoutError (F3);
сжатие маски масштабируется от размера кадра (F5); потолок выреза 1024 вместо 1600 (F6);
пустая маска → «выреза нет», оригинал, а не прозрачный DONE (F10); потолок 12 МБ на скачивание
результата (F11); `days` в ручке CRM зажат (LOW-1); SSRF-гард бросает PackshotError (LOW-2);
лишний commit на `/wardrobe/daily` убран (F13); знак в подписи полосы как у клиентского
`bandLabel` (F15). Мобилка: церемония из скелетона без кадра-вспышки (`useLayoutEffect`, рамка
полароида рендерится только у не-выреза), reduce-motion в `Skeleton`, холостое дыхание под
скелетоном снято, `accessible` у прелоадера партии.

Принято как есть, с записью: (F4) реплей ARQ после пэкшота и ручной «Повторить» стоят по
кредиту — кэш выхода пэкшота в S3 под ключ вещи не делали, объём альфы этого не оправдывает;
(F6) тумбнейлы для сетки гардероба — отдельный заход, пока вырез едет полноразмерным PNG до 1024;
(F14) снимок подписи снимается на ПЕРВОЙ выдаче слейта за день, а не в момент, когда человек
открыл карточку, — «что показали утром» и есть вопрос CRM; (мобилка) проп `overrideUri` и
обвязка локального кадра в экране стали мёртвыми — кандидат на снос отдельно, комментарии
приведены к фактическому положению.


### D-136 · Себестоимость пользователя в CRM: обязательное, переменное и уже потраченное — `decided` (owner, 2026-09-07, без гейтов по его решению)

**Задача владельца:** «в админку нужна аналитика денег: сколько мы тратим на юзера обязательно +
зависит от юзера, цены в рублях, плюс сколько уже потратили на каждого и overall».

**Три слоя, которые нельзя складывать в одну колонку.**

| Слой | Что это | Где показано |
| --- | --- | --- |
| Постоянные | Timeweb целиком 2200 ₽/мес + VDS в Казахстане 600 ₽/мес | отдельной карточкой + «доля на активного за 30 дней» |
| Обязательные на человека | код входа, 1.89 ₽ за штуку (Sigma берёт одинаково за флэш-звонок и SMS) | колонка «Обязат.» |
| Переменные | нейромодерация вещей + вызовы fashn (примерка, шаг образа, пэкшот) | колонки «Нейро» и «fashn» |

Постоянные НЕ размазаны по людям намеренно: 2800 ₽ платятся и при нуле пользователей, а колонка
в таблице создавала бы ложную линейность — пришёл ещё один человек, «расходы выросли», хотя не
выросло ничего. Замок на это в `test_money_report.py`.

**Цены (владелец 2026-09-07).** fashn — $0.075 за кредит; SMS/звонок — 1.89 ₽; инфраструктура —
2200 + 600 ₽/мес (домены, EAS, магазины считать не просил, поэтому их в модели нет — это решение,
а не пропуск); OpenWeather — бесплатный тариф, ноль; хранение и трафик S3 сидят внутри 2200
отдельной строкой не идут. Anthropic — публичный прайс: модерация на `claude-sonnet-5` ($2/$10 за
1M), текстовый прескрин и детект на `claude-haiku-4-5` ($1/$5). Все ставки живут в окружении
(`COST_*`), потому что меняются именно они.

**Курс — рыночный, не ЦБ.** Владелец забраковал ЦБ РФ прямо: «там врут». Формально курс ЦБ верен,
но купить по нему доллар нельзя, а платим мы по рыночному. Источник — `open.er-api.com` (без
ключа, без регистрации), сверху две ручки: `FX_USD_RUB_MARKUP_PCT` (насколько покупка дороже
котировки) и `FX_USD_RUB_OVERRIDE` (поставить своё число). Лестница надёжности — свежий кэш,
`stale:`-кэш, константа; санитарный коридор 10–1000 ₽ отбивает мусор вроде «курс к самому себе»,
который умножил бы весь отчёт на 86. Курс, его источник и время всегда напечатаны на странице:
отчёт о деньгах, в котором нельзя проверить, по какому курсу он собран, бесполезен.

**Три дырки в учёте, которые пришлось закрыть.** Считать «сколько потратили на этого человека»
было нечем сразу в трёх местах, и все три чинятся одним приёмом — писать факт в момент события,
а не выводить его задним числом (урок `rendered_on_preset`, D-135):

1. `users.sms_sent` — отправки кода жили только в rate-limit'е Valkey и в анонимном потоке
   аналитики, где `user_id` нет by design (D-60). Считаем по номеру в `POST /auth/request-code`.
   Осознанный недосчёт: коды ДО первой верификации не попадают (строки юзера ещё нет), поэтому
   отчёт берёт минимум 1 на существующий аккаунт — за первый код мы заплатили заведомо. Заводить
   юзера раньше верификации ради счётчика нельзя: это аккаунт по чужому номеру.
2. `wardrobe_items.bg_packshot` — «на кого потрачены кредиты пэкшота» из анонимной аналитики не
   достаётся в принципе. Важная тонкость: кредит списан, когда провайдер ВЕРНУЛ кадр, а не когда
   кадр пригодился, — поэтому флаг ставится по отдельной переменной, а не по `shot is not None` на
   коммите (там `shot` уже обнулён случаем «маска не взяла выход», за который мы заплатили).
3. `moderation_meta.usage` — ответ Anthropic расход токенов содержит, мы его выбрасывали.
   Накапливается по вещи, как `attempts`: переотправка — ещё один оплаченный проход. Копится за
   ВЕСЬ проход лестницы (до 6 вызовов) и включает ретраи: за них тоже заплачено.

**Точное и оценочное разведены.** Вызовы fashn считаются по строкам — это факт. Нейромодерация до
07.09 фактического usage не писала, за прошлое идёт оценка по числу проходов и кадров
(~(ш×в)/750 у Anthropic, кадр режется до 1200 → ~1400 токенов). Ручка возвращает
`neuro_exact_share`, страница печатает «N% посчитано оценкой» и помечает точные строки. Смешивать
молча нельзя: решения принимают по цифре, а доверие к ней разное.

**Ручка:** `GET /admin/analytics/money?page&limit&seed`. Суммы и медиана считаются по ВСЕЙ базе,
пагинация режет только таблицу; иначе «overall» на второй странице означал бы не то же, что на
первой. Сортировка — по убыванию потраченного: вопрос «на кого уходят деньги» читается с первой
строки. Страница — `frontend-admin/src/pages/AnalyticsMoneyPage.vue`, вход из «Аналитики».

**Гейты:** нет — владелец 2026-09-04 уже снял их для аналитики в админке («мне не нужны гейты,
просто добавь это в админку»), и это то же самое. Новый внешний источник (курсовой API) ключа не
требует, ПД не отправляет, платным не является.

**Амендмент того же дня — сделки и фильтр по своим номерам** (владелец: «добавить кол-во сделок
за период; фильтрами по номеру телефона убрать юзеров которые мы и считать без нашего учёта»):

- **Сделки за период.** Колонка на человека + карточка в шапке, плюс производная, ради которой
  всё и просили, — **себестоимость одной состоявшейся передачи**. Считается `DealStatus.COMPLETED`
  (в CLAUDE.md на этом месте стоит устаревший `HANDED_OVER` — источник правды `models/enums.py`),
  момент — `coalesce(settled_at, receiver_confirmed_at, giver_confirmed_at, accepted_at,
  created_at)`. Человеку сделка засчитывается с ЛЮБОЙ стороны (отдал или забрал — стоила она нам
  одинаково), но в итог идёт `DISTINCT`: сумма по людям посчитала бы каждую передачу дважды и
  занизила бы себестоимость вдвое.
- **Окно управляет ТОЛЬКО сделками.** Деньги остаются накопительными, и себестоимость передачи
  считается на всё время с обеих сторон дроби. Делить накопленный расход на сделки одного месяца
  значило бы получить красивое число, не означающее ничего.
- **Фильтр по номерам.** Префиксы (`+7999` режет весь тестовый диапазон), исключение происходит
  ДО любых сумм: смысл в том, чтобы итог был «без нашего учёта», а не чтобы спрятать строки,
  оставив их в общей цифре. Страница печатает, сколько аккаунтов убрано. Список переживает
  перезагрузку (localStorage): фильтр, который надо перенабирать каждый раз, не используют.
- **Приводка ввода щедрая и под тестом.** Первая версия рвала `+7 (999) 000-11-22` по пробелам на
  три записи, первой из которых оказывался префикс `+7` — то есть фильтр вырезал бы из отчёта всю
  страну, а итог выглядел бы правдоподобно. Поймано тестом до выката; разделители теперь запятая,
  перенос строки и собственный `+`, а пробел разделяет записи только там, где плюсов нет вовсе.

**Второй амендмент того же дня — прайс-лист фич и доход** (владелец: «не хватает таблицы, какие
фичи платные и сколько стоит 1 раз воспользоваться + сколько бесплатных раз мы даём + сводка
максимум трат по 1 юзеру»; «в аналитику не нужно включать оплаченные фичи — либо показывать
расход/доход, чтобы мы понимали, где минуса»):

- **Прайс-лист наших расходов.** Семь строк: цена за одно использование, бесплатная квота, замок,
  потолок. Считается из тех же ставок, что и весь отчёт, — цифры в таблице и в строках людей
  обязаны сходиться, иначе одна из них врёт (замок тестом).
- **Два потолка, а не один.** Пожизненная квота (примерки) ограничивает человека навсегда;
  суточный лимит (гардероб, образ дня) не ограничивает в сумме ничего — он ограничивает
  СКОРОСТЬ, и потолок набегает каждые сутки заново. При курсе 86 ₽ выходит **45 ₽ разово + 929 ₽
  в сутки** на человека, из которых 775 ₽ — гардероб (120 загрузок × пэкшот). Настоящий риск —
  второе число, и до этой таблицы его никто не видел.
- **Доход и «чисто».** Примерки сверх квоты человек оплачивает сам (D-55), значит их вызовы fashn
  — не наш чистый расход. Считаем успешные платежи минус возвраты (частичный возврат оставляет
  платёж `SUCCEEDED` и копится в `refunded_kop` — не вычесть его значило бы записать в доход уже
  возвращённые деньги), добавляем колонки «Заплатил» и «Чисто», сортируем таблицу по ЧИСТОМУ
  расходу. Вопрос «где минуса» — именно про него, а не про валовое потребление.
- **Сокращения из отчёта убраны.** Строка «28 вещ. / 29 прох.» владельцу не читалась; теперь
  «28 вещей в ленте, 29 проверок нейросетью» с русским склонением.

**Прод:** бэкенд (миграция `c7e4a91b60d3`) + воркер + пересборка админки. Мобилки не касается.

### D-137 · Главный экран гардероба = «Витрина»: сетка всех вещей, материал на пустом шкафу, разбор свайпом как мост в ленту — `spec → сборка для примерки` (owner, 2026-09-07)

**Продиктовано owner'ом:** «нужно ещё 2 варианта главного экрана гардероба с механикой самого
гардероба; то, что есть сейчас, не устраивает по разным причинам; важно найти новые удобные
механики или переиспользовать то, что работает у других». После двух кругов гейтов и макета:
«первый вариант выглядит окей, может доп ресёрч и примерить на эмуляторе». Полная спека —
[wardrobe-home-variants.md](architecture/wardrobe-home-variants.md), отчёты семи агентских
прогонов — `docs/research/wardrobe-home-2026-09-07/`.

**Диагноз (три линии сошлись).** Вход найден (21% сессий), шкаф не наполняется (медиана 2), полки
и комод не используются (0 вещей), экран не работает на главную метрику. Новое к D-108: **39%
шкафа — чужие снимки из «Сохранённого»**, отдать их нельзя; пустой экран обещал «Добавь 3 вещи», а
образ дня включается позже — обещание ломало доверие на второй день. Семь амендментов D-95 решали
вёрстку; job'ы экрана зафиксированы впервые: J1 наполнить, J2 мост «не ношу → отдаю» (единственный
без порога наполненности и единственный, двигающий ликвидность), J3 возврат.

**Что выбрано — вариант A «Витрина», экран-инвентарь.** Одна сетка всех вещей, категория — фильтр-
чип, а не ящик (схождение Whering + Indyx; контрпример Combyne «не вижу своих вещей»). На пустом
шкафу — материал, не текст: галерея партией, камера, миниатюры из «Избранного» с одним тапом
«В шкаф» (у Whering до пикера три тапа). «Сегодня» появляется только по ответу сервера `ready` или
при своих образах (D-121 в силе). От 4 своих вещей — тихая ссылка «Разобрать»: колода свайпов
(влево «Отдаю даром» в зелёном, вправо «Оставляю себе», вниз «Потом», тап — шторка), кап 8,
итог-расписка «Заполнить и отдать» → предзаполненные черновики публикации по одной. Вариант B
«Разбор» (колода как главный экран) — REVISE, вторым окном, наследует компоненты A.

**Что снято с главного экрана и почему.** Комод-ящики, полки-контейнеры, расцветки, edit-mode и
drag между ящиками (D-95/D-99…D-101): ящик оказался фильтром, нарисованным мебелью — 0 вещей на
полках из 23 при медиане 2, комод осмыслен от полутора десятков. Полки остаются данными и чипами
от 12 вещей, цвет полки переезжает на чип. Герой-число (счётчик не job). Ручки комода на бэке
**консервируются, не сносятся**: старые бандлы их зовут.

**Контракт бэка (BA-гейт, построен 2026-09-07, миграция `a1f7c4e02b95`).** У клиента нет
оригинала фото (выдача шкафа — вырезка с альфой), поэтому `POST /items` принимает
`wardrobe_item_id` и сервер сам копирует `original_photo_key` штатным пайплайном; provenance в
отдельной колонке `published_item_id` (`item_id` занят обратной ссылкой FEED_ITEM) в той же
транзакции, партиал-уник на OWN, повтор после терминального статуса разрешён (409 при живой
публикации); `POST /wardrobe/items/{id}/review {keep|later|reset}` с серверным предикатом
`review_pending` (KEEP — 14 дней, LATER — 12 часов, созревание 3 дня; `ge=1`, env-overridable,
в Coolify ничего заводить не надо); `WardrobeItemRead` + `item_status`, `original_photo_url`;
`item_uploaded` несёт `from_wardrobe`; аналитика — `client:wardrobe_home {state, items_bucket,
own_bucket, variant}` и таргеты `wardrobe_item_open` / `wardrobe_sort_open` / `wardrobe_sort_give`.
Экономика баллов и модерация не задеты.

**Деньги (PM-гейт).** Вещь в шкафу 6,8 ₽ (пэкшот 6,45 + детект 0,35), заход из 10 фото 68 ₽,
шкаф до порога 6 — 41 ₽, образ дня у перешедшего порог до 26 ₽ в день захода. Переменная
себестоимость на вещь не растёт — тот же путь, что партия. Капы рассогласованы (загрузок 120,
детекта 60): с 61-го фото вещь падает в «Другое» без названия — правка 120 → 60 отдельным PR,
**решение owner'а**.

**Пороги.** Клиентского порога нет и не рисуется: композер от 3, образ дня решает сервер. Цель
активации — 6 вещей в трёх группах, из них ≥4 своих (CSM, посчитано из механик). Вход в разбор —
4 своих вещи. Первичный критерий окна — доля новых аккаунтов с таким шкафом на 7-й день, ориентир
15%; базовый замер (`wardrobe_baseline.py`, `funnel_dump.py`) — **до 2026-09-10, дата за
owner'ом**. A/B нет (глобальный флаг, `user_id` в props запрещён) — последовательные окна по
4 недели.

**Открыто за owner'ом:** снимать ли «Собрать самой» из полосы «Сегодня» ради двух намерений выше
сгиба (это D-121, в сборке оставлено как есть); кап 120 → 60; дата базового замера; бэкфилл
`sort_order = NULL` для тех, кто пользовался перетаскиванием (иначе их сетка отсортируется не
«новые первыми»).

**Амендмент D-137 — сборка и примерка на симуляторе (2026-09-07, тот же день).** Бэк: миграция
`a1f7c4e02b95`, `POST /wardrobe/items/{id}/review`, `wardrobe_item_id` в `POST /items` с серверной
копией оригинала, `published_item_id`/`item_status`/`review_pending`/`original_photo_url` в выдаче,
аналитика; 1730 тестов, ruff и mypy зелёные. Мобилка: `WardrobeScreen` переработан в «Витрину»
(seed-блок с двумя источниками в один тап и полосой избранного с Undo, `TodayStrip` только при
контенте, строка нехватки категории при ≥3 своих, чипы от 12, лупа от 12 и поле поиска от 30,
«Вещи · N» с тихой ссылкой «Разобрать» от 4 своих, одна сетка, пилюля), новый `SortSession`
экраном стека (колода OWN с капом 8, влево «Отдаю даром» заливкой give, вправо «Оставляю себе»
контуром, вниз «Потом», тап — шторка, Undo 5 с, «3 из 8» внутри сессии, расписка «Разобрали»),
роут `WardrobeGive` (черновик из вещи: оригинал фото, категория пустая, «Отдать даром»,
очередь стопки через `replace`), строка «Отдать даром» в шторке вещи и примечание для чужой,
чистая логика в `lib/wardrobeHome.ts` (24 теста); tsc, eslint, 760 jest, `expo export` зелёные.
Доп-ресёрч применён целиком (один текстовый слой на плитке, seed сворачивается по первой готовой
вещи, подпись прелоадера «около полминуты на вещь», тост «Пусть послужит ещё»). Комод и его ручки
законсервированы. **На симуляторе проверено:** наполненный шкаф (13 вещей, чипы, «Разобрать»),
шторка своей и чужой вещи, разбор до расписки, черновик «Отдать вещь» с фото из шкафа, пустой шкаф
с материалом, «В шкаф» из избранного, состояние «Продолжим» на трёх вещах. Найден и починен
дефект: карточка, побывавшая «следующей», не сбрасывала opacity 0.9 и просвечивала название
следующей. Не проверено автоматикой: тапы внутри gorhom-шторки (идб их не доставляет) — строку
«Отдать даром» из шторки владелец проверяет пальцем. Данные dev-базы после съёмки возвращены.
### D-138 · Раздел «Деньги» в CRM вместо Excel-таблицы «Деньги SWAP» — `decided` (PM/BA/legal/UX APPROVE_WITH_CHANGES, security-design REVISE → учтено, 2026-09-07)

**Задача владельца:** ТЗ «таблица „Деньги SWAP“» (PDF + `swap_dengi.xlsx`, пять листов: Реклама и
офлайн / Постоянные / Фичи / Часы / Сводка) — «срастить с тем, что уже есть в админке», красиво и
читаемо для не-разработчика. Главная цифра ТЗ — **часов на одну переданную вещь** по месяцам:
падает — машина заводится, стоит — лента живёт с толкача.

**Что построено.** Отдельный пункт сайдбара «Деньги» (`/money`, второй сверху — владелец вписывает
строку с телефона сразу после ивента) с пятью вкладками ровно по листам. Ввод — только там, где в
Excel синие ячейки: три таблицы (`acquisition_spend`, `fixed_costs`, `founder_hours_log`) и одна
ячейка «готовы вложить всего» (`money_settings`). Всё, что в Excel было формулой, считает бэк
(`services/money_tables.py`, `services/money_monthly.py`), и под каждой цифрой печатает формулу
словами (`explain`) — серые комментарии Excel переехали в интерфейс, не в тултип. Материалы
эпика: `docs/research/admin-money-invites-2026-09-07/` (00 бриф → 07 сводные решения → 08–11
отчёты → 12–16 вердикты → 17 фикс-план).

**Три отступления от ТЗ, все одобрены гейтами.**

1. **Лист «Фичи» считается, а не вводится.** В ТЗ «раз в месяц переносится восемь чисел» — потому
   что Excel не умеет ходить в БД. У нас умеет: календарные месяцы по Москве, источники по фичам
   (`items.moderation_meta.attempts[].at`, `wardrobe_items.bg_packshot`, `tryon_results`, `looks`,
   `analytics_events.sms_sent`/`vision_detect`) плюс append-only журнал `feature_usage`.
2. **Цена за вызов — из бэка, не из CRM.** Она долларовая и плавает с курсом (D-136); ручная цифра в
   таблице дрейфовала бы от факта. На странице всегда курс, источник и время. Если владелец захочет
   править цену руками — таблица `unit_price_overrides`, пока не нужна.
3. **«Деньги» — отдельный раздел, не вкладка «Аналитики».** Аналитика — грамматика «читаю отчёт»,
   Деньги — «вписываю строку». Старая страница `/analytics/money` (D-136) переименована в
   **«Себестоимость»** (путь не менялся) — иначе два разных набора цифр под одной этикеткой.

**Определения, которые пришлось прибить, чтобы цифры не расходились (BA).**

- **«Последний месяц» = последний завершённый календарный месяц МСК.** Иначе каждое 1–5 число
  дашборд выглядел бы как обвал. Текущий месяц — только по явному выбору, с пометкой «идёт».
- **Активные за месяц** — новая `_active_in_month` (календарь), а не скользящие 30 дней из D-136;
  в Excel C4 «за 30 дней», но по месяцам нужен календарь. Обе цифры живут рядом и подписаны.
- **Учётка CRM исключается из всех отчётов по префиксу `admin:` в телефоне, а НЕ по флагу
  `is_moderator`.** Первая редакция фильтровала по флагу — и вычёркивала из себестоимости,
  «активных», когорт ликвидности (главная метрика MVP) и из публичного профиля в мобилке личный
  аккаунт владельца, у которого `is_moderator=true` и вещи в ленте (поймано тремя независимыми
  линиями: прод-разбор, adversarial-ревью, security). Критерий «оператор» — строка `admin:{login}`
  (D-139), критерий «владелец как даритель» — обычный телефон; флаг их не различает.
- **«Постоянные» = Σ `fixed_costs`**; env `COST_INFRA_MONTHLY_RUB` — только фолбэк на пустую
  таблицу. Миграция сеет две строки из D-136 (Timeweb 2200, KZ VDS 600), чтобы цифра не прыгнула.
  Следствие: правка env перестала на что-либо влиять — править строки в CRM.
- **«Образ дня впустую»** считается по журналу `feature_usage` (`daily_look` при рендере,
  `daily_look_revealed` при показе), а не по `looks.revealed_at`: строки `looks` чистятся через
  14 дней, история по месяцам из них не собирается.
- **«Упёрлись в лимит (человек)»** — таблица `feature_quota_hits (user_id, feature, hit_on)`,
  пишется протоколом `QuotaHit` из обработчика ошибок (`BackgroundTask`, своя сессия) на любой
  429/402 с известным человеком — включая кап образа дня, который до этого молча глотался. Для
  кода входа — прочерк по построению (квота живёт по номеру до входа). Ручная корректировка баланса
  модератором через тот же `NoCredits` «упёрлись» НЕ пишет.
- **Месяцы до инструментовки — `null` и подпись «нет данных до …» по каждой фиче отдельно**, не
  ноль: у разных фич разная дата включения счётчика (`USAGE_SINCE` — поправить в день выката).
- **Округление:** деньги — целые ₽ half-up, часы и «на активного» — 2 знака, проценты — 1 знак,
  деление на ноль — `null` (Excel `IF(x>0,…,"")`). Прогноз ×N считается на неокруглённом «на
  активного», как Excel C27–C30. Срок жизни = `capital / всего в месяц` дословно (Excel C43).
- **Часы** — `Numeric(6,2)` (шаг 0.25 ч), счётчики строк nullable («не заполнено» ≠ 0),
  «передано за 14 дней» — отложенная ячейка: строки, ждущие заполнения, закреплены сверху, плашка на
  Сводке и бейдж на пункте сайдбара (бейдж ходит в лёгкий `GET /admin/money/hours`, не в сводку).
- **CRUD денег в `admin_audit_log` не пишется** (D-113: только необратимое и денежное; это заметки
  владельца) — `created_by` в строке. CSV-экспорт с BOM/`;`/CRLF под русский Excel; ячейки,
  начинающиеся с `= + - @`, экранируются апострофом (CSV-инъекция, security M-1).

**Инструментовка, добавленная ради сетки:** `vision_detect` теперь пишется (раньше нигде);
`feature_usage` пишет воркер цепочки примерки (в `finally` — чтобы учёт не терялся именно на
дорогих сбоях), пэкшот и примерка из ленты; `POST /wardrobe/daily/revealed` — идемпотентно через
partial unique index.

**Гейты:** PM (01), BA (02), legal (03, часть A без замечаний), UX (04), security-design (05),
QA sign-off 1803 зелёных (12), security approve 0C/0H (13). Владельцу перед выкатом — чек-лист в
`16-prod-impact.md`: проверить `COST_INFRA_MONTHLY_RUB` в Coolify, `USAGE_SINCE`, бэкап, порядок
backend → worker → admin, и **перецепить миграцию D-137 (`a1f7c4e02b95`, ветка
`wardrobe-home-a`) на `c4d5e6f7a8b9`** — иначе две головы alembic и крэш-луп прода; в preflight
добавлена проверка `alembic heads` = 1.

**Прод:** бэкенд (миграция `a2b3c4d5e6f7`) + воркер + пересборка админки. Мобилки не касается.

**Амендмент (owner-directed, 2026-09-07): история до `USAGE_SINCE` считается оценкой из
существующих таблиц.** Владелец: «нет данных» в сетке «Фичи» за месяцы до инструментовки —
не ответ, когда данные восстановимы; считать на лету, без бэкфилла и без скриптов на проде
(после выката история появляется сама). Тот же приём, что у пэкшота/примерки из ленты (B10):
до границы — боевые таблицы, после — журнал, граница одна на оба источника, `note` на строке.

- **`detect` — оценка по добавленным вещам** (`_detect_by_month`). Мобилка зовёт
  `POST /vision/detect` ровно в двух местах: `AddWardrobeSheet.runDetect` (одиночный кадр своей
  вещи из галереи или с камеры) и `UploadItemScreen.runDetect` (первый кадр чистой формы выкладки,
  не в правке). Отсюда: вызовов за месяц ≈ `wardrobe_items(source_type = OWN)` + `items`, по
  `created_at` в MSK-месяце, без посевных и `admin:`-учёток, только строки не раньше
  `DETECT_SINCE = 2026-07-22` (бэк D-67; до него эндпоинта не было — ноль там честный). Рубли —
  вызовы × цена Haiku. Погрешность в обе стороны: партия из галереи (D-93) заводит вещи без
  детекта (завышает), брошенная после детекта форма строки не оставляет (занижает), удалённые
  строки выпадают. После `USAGE_SINCE` — по событиям `vision_detect`. `no_data_before` снят,
  вместо него `estimate_before = USAGE_SINCE`: фронт ставит «≈» перед числом и курсив
  (`MonthGrid.estimateBefore`), смешанный месяц границы тоже помечен.
- **`daily_look` — остаётся «нет данных», и вот почему.** События `look_tryon_started /
  succeeded / partial / failed` пишет общий `process_look_tryon` для обоих видов цепочки; `props`
  — только `steps_done / steps_total / duration_sec` (`started` — `steps_total / promo / paid`),
  признака «образ дня» в них нет (параметр `kind` появился вместе с журналом и в события не
  попадает). `started` шлёт только ручной `POST …/tryon`, поэтому вычесть «ручные» из
  «успешных» нельзя: провалы и частичные не разложить по видам. Второй источник — строки
  `looks(daily_on IS NOT NULL)` — чистится через 14 дней (`daily_look_service`, `LOOKBACK_DAYS`),
  история по месяцам из них не собирается. Считать «≈ по событиям» значило бы приписать образу
  дня ручные примерки. Та же причина закрывает и «рендеров впустую» до границы.
- **«Упёрлись в лимит» до журнала — событиями, отдельным рядом, не людьми.** С 2026-08-16 в
  `analytics_events` есть анонимные `tryon_no_credits` / `look_tryon_no_credits` (402 «кошелёк
  пуст», D-55); `user_id` в потоке нет by design (D-60), значит DISTINCT-людей не достать. Схема
  расширена аддитивно: `quota_hits_events` + `quota_hits_note` у `tryon_feed` / `tryon_look`,
  только в месяцы `2026-08 ≤ m < USAGE_SINCE`; фронт рисует второй ряд «— событий, не людей»
  с подписью. Дневной кап (429) событий не оставлял — по нему истории нет; `quota_hits_users` до
  границы по-прежнему `null`.
- **Что не трогали:** `wardrobe_add` / `tryon_feed` / `tryon_look` уже считались по таблицам (B10);
  `login_code` — по `sms_sent` без границы; `item_upload` — по `attempts[].at`.
- Тесты: `test_money_monthly.py::TestFeaturesGrid::test_детект_до_инструментовки_оценка_по_добавленным_вещам`,
  `::test_упёрлись_событиями_до_журнала`; `test_null_до_инструментовки` перепроверяет, что образ
  дня до границы — `null` с объяснением в `note`.

**Амендмент 2 (owner, 2026-09-08): «Образ дня» до `USAGE_SINCE` — из журнала, восстановленного
миграцией данных `d5e6f7a8b9c0`.** Скриншот прода после выката амендмента 1: «Образ дня» —
«нет данных с 08.09.2026» и ≈ 0 за сентябрь, а его семь рендеров 1–7 сентября (17 вызовов fashn,
≈ 110 ₽) сидят внутри «Примерки образа» — события прогона виды цепочки не различают. Различают их
только строки `looks(daily_on IS NOT NULL)`, и они живут 14 дней: окно точного раздельного счёта
закрывается само, день за днём. Отсюда исключение из правила амендмента 1 «на лету, без бэкфилла»:
расчёт на лету по этим строкам «худел» бы задним числом (ревью 14 W-4), а миграция ловит момент
один раз и кладёт результат в append-only журнал, откуда он уже не исчезает. Ручного шага на проде
нет — миграция едет обычным деплоем бэкенда.

- **Что делает миграция** (`app/services/feature_usage_backfill.py` — один SQL и для миграции, и
  для теста): для каждого живого образа дня с кадром (`daily_on IS NOT NULL AND tryon_result_key
  IS NOT NULL`), созданного до `USAGE_SINCE`, без строки `daily_look` на его `id`, — `INSERT …
  SELECT … WHERE NOT EXISTS` строки `feature_usage(daily_look, user_id, calls, ref_id = look.id,
  created_at = look.created_at)`. `calls` — ровно то, что делал воркер: надеваемые слоты образа в
  порядке цепочки (BOTTOM → TOP → DRESS → OUTERWEAR → FOOTWEAR), не больше капа 4; BAG/ACCESSORY
  в fashn не уходят (на деве образ 43 — 4 вещи, 3 вызова). Частичный кадр (`tryon_failed_slot`)
  — шаги до упавшего включительно (06 §2.6). Момент — `looks.created_at`: образ ставится на
  отрисовку в том же запросе, что его создал; `updated_at` двигают `shown_at`/`hidden_at`.
  Идемпотентно (`NOT EXISTS` по образу), на пустой базе — no-op. Откат удаляет только вставленное:
  строки `daily_look` до границы, у которых образа уже нет или `created_at` совпадает с
  `looks.created_at` (воркер пишет `now()` спустя секунды — совпасть не может). Параметры
  (`since`, кап) в миграции заморожены литералами: миграция — снимок момента.
- **Что теперь точно, что оценка.** «Образ дня»: с первой строки журнала — точно (по вызовам, а
  не по составу образа сегодня: удалённая позже вещь гардероба уносит `look_items` CASCADE'ом,
  но журнал уже записан); `no_data_before` = MSK-дата самой ранней строки `daily_look`, а не
  `USAGE_SINCE` (на проде станет ≈ 27.08.2026 — 14 дней до выката; на каждой базе своя), до неё
  — `null` с подписью «образы дня уже вычищены, их рендеры сидят в «Примерке образа»».
  «Примерка образа» до `USAGE_SINCE`: события прогона **минус** восстановленные строки
  `daily_look` того же месяца, не ниже нуля — вызов не лежит в обеих строках; вычет без фильтра
  по посеву/CRM, потому что события анонимны и включают всех. За дни, где образы дня уже
  вычищены (до 27.08 на проде), рендеры образа дня остаются в «Примерке образа» — оценка,
  `estimate_before` не снимается. **«Впустую» — только с `USAGE_SINCE`**: показы
  (`daily_look_revealed`) не восстанавливаются — `users.daily_look_revealed_on` держит один
  последний день, `looks.shown_at` — момент выдачи слейта, не полноэкранного показа; без этой
  границы каждый восстановленный рендер читался бы как рендер без показа.
- **Ожидание на проде** (по событиям 21-prod-crosscheck): «Образ дня» сен ≈ 17 вызовов ≈ 110 ₽
  (если состав живых образов дня сходится с `steps_done`), авг — Σ по живым образам 27–31.08;
  «Примерка образа» сен → ≈ 0, авг → 21 − Σ образов дня августа; итог по месяцам не меняется.
- Тесты: `test_money_monthly.py::TestDailyLookBackfill` (переезд вызовов между строками, повтор —
  ничего, откат щадит строку воркера, кап и частичный кадр, образы без кадра/ручные/после границы
  — мимо, пустая база); `test_рендер_впустую` — восстановленный рендер не «впустую»,
  `no_data_before` = первая строка журнала. Миграция прогнана `upgrade head → downgrade -1 →
  upgrade head` на пустой базе и `upgrade head` на деве.

### D-139 · Именные учётки операторов CRM по инвайту, пароль + обязательный passkey — `decided` (legal/UX APPROVE_WITH_CHANGES, security-design REVISE → учтено, 2026-09-07)

**Задача владельца:** «инвайты в админке — чтобы по ссылке новый админ мог придумать себе пароль и
добавить 2FA; супер-админ остаётся как был, по паролю из env бэка».

**Модель.** Супер-админ — без изменений: `ADMIN_PASSWORD` → `ADMIN_USER_ID`, правило D-87 «гейт
спит при нуле ключей» для него остаётся (PM предлагал принудить и супера — отклонено: это
решение владельца D-87). Приглашённый — строка `User(phone='admin:{login}', is_moderator=True,
public_hidden=True)` по прецеденту посевных `seed:` (D-86: буквы не проходят `normalize_phone`,
вход по SMS структурно недостижим) + `admin_accounts` (логин, scrypt-хеш, согласие, `disabled_at`)
+ `admin_invites` (только sha256 токена). Passkey (D-87) — второй фактор, **обязательный** для
приглашённых: без ключа сессия годна только для `GET /admin/me`, `POST /admin/logout`,
`GET /admin/passkeys`, `register/begin|finish` (точный allowlist `(method, path)`, не префикс);
`WEBAUTHN_REQUIRED` на приглашённых не влияет. TOTP не делаем: passkey уже есть, второй флоу ради
того же результата, а для нетехнического человека Face ID проще приложения-аутентификатора (UX).

**Безопасность (05-security-design, все MUST выполнены — 13-security-verdict).** Токен инвайта
256 бит, **только во фрагменте ссылки `/invite#<token>` и в теле POST** — в пути он попадал бы в
access-лог и в `/admin/logs/dump` (тот же канал, что M-1 в августе); один ответ `404
invite_invalid` на все невалидные состояния; одноразовость атомарно `UPDATE … WHERE used_at IS NULL
… RETURNING` в одной транзакции с созданием учётки (гонка проверена тестом). Пароль — stdlib
scrypt `n=2^15, r=8, p=3, maxmem=64MiB` в самоописывающем формате, считается в `to_thread` под
`Semaphore(4)` (иначе неаутентифицированная ручка блокирует event loop всего API), dummy-хеш на
неизвестном логине, один `401 invalid_credentials` на «нет логина / отключена / неверный пароль»,
окно на логин считается и для несуществующих. **`tv` теперь во всех админ-токенах** — отключение
учётки гасит живую сессию (раньше 12-часовой токен пережил бы что угодно). Первый ключ
приглашённого бампает `tv`: сессия «одного пароля» не должна заводить ключи ещё 12 часов. Токен
именной учётки вне `/admin/*` → 403: оператор — не пользователь, и `DELETE /users/me` своим
токеном намертво запирал бы учётку (`deleted_at` не снимается ни `enable`, ни `reset`).
Потеря единственного ключа — `POST /admin/accounts/{id}/reset` супером: ключи выкл, пароль null,
bump `tv`, инвайт на **ту же** учётку (один человек = один `user_id` в журнале). Смена пароля
самим админом не делается — путь = reset супером. Публичный профиль/вещи строки `admin:*` — 404.

**Амендмент D-113.** Список действий журнала расширен на шесть: `ADMIN_INVITE_CREATED`,
`ADMIN_INVITE_REVOKED`, `ADMIN_ACCOUNT_CREATED` (`moderator_id` = новая учётка, `reason=invite:{id}`),
`ADMIN_ACCOUNT_DISABLED`, `ADMIN_ACCOUNT_ENABLED` (в т.ч. re-enroll после reset), `ADMIN_ACCOUNT_RESET`.
Выдача привилегий — необратимое по определению D-113. Вход/выход по-прежнему не в журнале:
строка app-лога `admin login login=<sha256[:8]> … outcome=…` и `last_login_at/ip` в учётке. Побочно
закрыто «чего не чинит» из D-87: `admin_audit_log.moderator_id` и `events.created_by` теперь
различают людей.

**Legal (03).** Учётки операторов — новая категория ПД (сотрудники/подрядчики): на странице
принятия — обязательный не-преддефолтный чекбокс согласия с версией текста (`consent_version`,
`consent_at`), формулировка гендерно-нейтральная. Офлайн владельцу: приказ о допуске к ПД и
перечень лиц, NDA с каждым приглашённым, абзац в политику про ограниченный круг операторов.

**UX (04).** Логин — два таба «Общий пароль» (по умолчанию, мышечная память владельца) · «Логин и
пароль», режим запоминается. Перед формой инвайта — рамка «это админ-панель, вход отдельный от
приложения». Passkey: детект `isUserVerifyingPlatformAuthenticatorAvailable()` до церемонии,
разные тексты «устройство не умеет» / «отменили»; тупик на старом Android закрыт тем, что
войти логином+паролем с другого устройства и завести ключ там можно всегда (гейт пускает в
enrollment). В `/admins` видно «ключа нет, N дней» — владелец видит, что человек застрял.

**Открытые решения владельца.** (1) R-42: перевести `GET /admin/logs/dump` (логи чужих проектов
хоста, D-87), `DELETE seed-accounts`, `DELETE notify-targets`, `BILLING_ADJUST` на супер-only —
сейчас доступны любому оператору с ключом. (2) `password_hash` при `disable` не зануляется (иначе
`enable` требовал бы reset) — legal советовал минимизацию. (3) Техдолг R-60: CRM-токен по форме =
токен приложения; правильное закрытие — клейм `aud:"crm"`, записано в TECHDEBT.

**Перед первым инвайтом на проде:** `ADMIN_USER_ID > 0` и `WEBAUTHN_RP_ID`/`WEBAUTHN_ORIGINS` в
env бэкенда — иначе регистрация ключа падает немым `SecurityError` (прод-гард висит на
`WEBAUTHN_REQUIRED` и этого не ловит — прецедент крэш-лупа, не трогали).

**Прод:** бэкенд (миграция `c4d5e6f7a8b9`) + пересборка админки (в `nginx.conf` добавлены CSP,
`X-Frame-Options`, `nosniff`; после выката проверить консоль на CSP-блокировки). Мобилки не касается.

**Амендмент того же дня — R-42 принят владельцем:** открытое решение (1) закрыто. Пять ручек
переведены с `ModeratorUser` на `SuperAdminUser` (`get_superadmin`, = `ADMIN_USER_ID`): `GET
/admin/logs/dump` и `GET /admin/logs/services` (Loki отдаёт логи всех контейнеров хоста, D-87),
`DELETE /admin/seed-accounts/{id}` (необратимо), `DELETE /admin/notify-targets/{id}` (отказ
алертинга проявляется тишиной) и `POST /admin/billing/adjust` (`BILLING_ADJUST` — чужие деньги).
Приглашённый оператор с ключом получает на них 403 `forbidden`; выдача seed-токена
(`SEED_TOKEN_ISSUED`), пауза посевного и вкл/выкл адресата остаются у обычного оператора.
Контракты ответов не менялись. CRM прячет кнопки «Удалить аккаунт» и «Убрать» не-суперу
(`auth.isSuperadmin`) — удобство, не защита. Тест:
`test_admin_accounts.py::test_r42_super_only_routes_forbid_invited_with_passkey`.

### D-140 · Дизайн-слой админки: токены, общие компоненты, редизайн `/analytics/*` — `decided` (impeccable + UX, 2026-09-07)

**Задача владельца:** «вложенные страницы `/analytics` выглядят кривовато». Разведка нашла
причину: в `tokens.css` не было шкалы отступов и типографики, `--ok`/`--warn` использовались с
разными фолбэками, три страницы переопределяли `.card` по-своему, страница денег рендерила 9
заголовков на 8 ячеек (`fashn_rub` из D-136 не показывался), подстраницы не были видны в навигации.

**Решение.** Токены `--s-1…--s-8`, `--t-cap…--t-kpi-hero`, семантика `--ok/--warn/--bad` из
существующей палитры, серии графиков `--viz-*` (dataviz-валидированы), зеркально в лендинг.
Общие компоненты `components/ui/` (`PageHeader`, `SubNav`, `StatCard`, `Section`, `DataTable`,
`Pager`, `FilterBar`, `EmptyState`, `MonthGrid`, `AsyncBlock` + `useBlock`) — контракт в
`10-fe-d-report.md`. Четыре страницы аналитики и пять вкладок денег — на них; блоки грузятся
независимо (`Promise.allSettled`), один упавший эндпоинт больше не гасит дашборд. KPI-цифры —
Golos 700, не Unbounded (dataviz: display-шрифт не для крупных чисел). Сетка «фича × месяц» на
телефоне — карточки-по-фиче за выбранный месяц с итогом над списком, на десктопе — таблица с
липкой первой колонкой. Тач-таргеты в таблицах ≥44px на ≤720. Скриншоты:
`tmp-analytics-redesign-preview/`, `tmp-money-admin-preview/`.

### D-141 · Авто-отмена AGREED через 72ч (T5) снята — `decided` (owner-directed, 2026-09-08) · **амендирует D-20/D-22/D-26**

**Повод.** Живая сделка отменилась сама с текстом «время на встречу истекло», хотя обе стороны
переписывались и собирались встретиться. Владелец: «нужно убирать эту механику в целом — любая
из сторон может отменить сделку и так».

**Решение.** Воркер больше не закрывает AGREED по времени. Сделка после «Принять» живёт, пока
одна из сторон не нажмёт «Отменить» (T4a, штрафы по D-22/D-81 без изменений) или хозяйка не
нажмёт «Я отдала». Штраф −0.05 получательнице за обоюдное молчание исчез вместе с механикой.
T1c (окно ответа на заявку 6ч) и T6 (авто-зачёт после «Я отдала» 72ч) не тронуты: у них другая
природа — там молчит одна сторона после действия другой.

**Что осталось.** Напоминания по AGREED на 24 и 60 ч обеим сторонам (owner 2026-08-03) — теперь
единственный толчок к «Отменить»; текст 60 ч переписан без обещания «сделка закроется сама».

**Амендмент 2026-09-09 (owner-directed): после часовой лестницы — раз в сутки, бессрочно.** Гейт по
гардеробу нашёл, что дедуп напоминаний жил ключом с недельным сроком: пока сделка не могла прожить
дольше 72 часов, ключ переживал её целиком и напоминание срабатывало один раз. После снятия таймаута
ключ протухал, и напоминание возвращалось само собой раз в неделю — поведение, которого никто не
заказывал. Владелец: «оставить один раз по часам и затем раз в день до конца времён», пуш на телефон
тоже каждые сутки. Риск озвучен и принят: сделка, о которой обе стороны забыли, будет напоминать о
себе ежедневно, пока кто-нибудь не нажмёт «Отменить». Реализовано отдельным ключом на КАЖДЫЕ сутки
(`reminder:agreed:daily:{deal}:{day}`), фазы не пересекаются в день перехода, текст суточной фазы
говорит правду: сделка сама не закроется.
`DealCancelReason.AGREED_TIMEOUT` и ключ `release:deal:{id}:timeout` остаются в БД как история.
Аналитика `deal_cancelled {by: agreed_timeout}` больше не эмитится.

**Цена и риск.** Холд получательницы и вещь вне ленты могут висеть неограниченно, если обе
стороны молчат и никто не жмёт «Отменить». Раньше это разруливал воркер; теперь — только
напоминания. Метрика для пересмотра: медианный возраст живых AGREED и доля старше 7 дней
(`SELECT … FROM deals WHERE status='AGREED'`); если хвост растёт — вернуть мягкий вариант
(предупреждение с кнопкой «нам нужно ещё время» вместо тихой отмены), не старый T5.

**Убрано в коде.** `deal_service.sweep_agreed_timeouts` / `_timeout_agreed`, `_MSG_T5`,
`Settings.deal_agreed_timeout_hours`, `Settings.agreed_timeout_penalty`, ветка T5 в
`workers/deal_timeout.py`. Тесты: `test_agreed_never_auto_cancels` (30 дней AGREED → воркер
ничего не делает), сравнение честной отмены с молчанием переписано на отмену получательницей,
takedown-тест двойного RELEASE переведён на T6.

**Gate:** HARD RULE #1 (PM+BA — экономика баллов) **не прогонялся**: владелец дал прямое решение,
изменение снимает штраф и таймер, а не добавляет. Прогнать гейт постфактум — по желанию владельца.

### D-142 · Суточные квоты пополнения шкафа по источникам; потолков размера нет — `decided` (owner-directed, 2026-09-08) · **амендирует D-66 и D-106**

**Повод.** Гейт security по гардеробу нашёл, что `POST /wardrobe/items/from-feed` не метрировало
НИЧТО: ни квоты, ни проверки бана. Цикл «добавил вещь из избранного → удалил → добавил» гонял
платный пэкшот и ONNX-вырезку без границы, от лица кого угодно, включая забаненного по D-22.

**Решение владельца.** Потолка на РАЗМЕР шкафа быть не должно вовсе. Ограничен суточный ТЕМП
пополнения, раздельно по источникам: **30 своих кадров и 20 вещей из ленты в сутки**, итого 50 на
человека в день. Числа owner-locked.

**Что сделано.** Один общий дневной бакет на 120 (`wardrobe_uploads_max_per_day`) разбит на три:
`wardrobe_own_uploads_max_per_day = 30` (свои кадры), `wardrobe_feed_adds_max_per_day = 20` (импорт
из ленты, квоты не имел вовсе), `tryon_model_photo_max_per_day = 10` (смена фото фигуры примерки —
она делила бакет со шкафом только исторически и в очередь не ставит ничего). Старое имя настройки
НЕ переиспользовано намеренно: `WARDROBE_UPLOADS_MAX_PER_DAY=120`, оставшееся в Coolify, иначе
молча перекрыло бы новые 30.

**Идемпотентный повтор бюджета не тратит.** Квота импорта заряжается внутри сервиса, на СОЗДАНИИ
строки, а не на входе в ручку: повтор той же вещи возвращает существующую строку и ничего не ставит
в очередь. Списывать за ретрай на таймауте значило бы наказывать за нашу же сетевую ошибку.

**Коды ошибок.** У своих кадров код НЕ менялся (`wardrobe_upload_quota_exceeded`) — на него завязан
`BATCH_STOP_CODES` в мобилке, и переименование тихо сломало бы остановку партии на полпути. У
импорта новый `wardrobe_feed_quota_exceeded`, у фигуры `tryon_model_photo_quota_exceeded`. В сетке
«Фичи» строка «Вещь в гардероб» получила второй источник отказа `wardrobe_add_feed`, чтобы было
видно, какой из двух путей жжёт бюджет.

**Заодно закрыты две соседние дыры того же гейта.** `from-feed` и `retry-bg-removal` переведены с
`CurrentUser` на `ActiveUser` — обе существуют ради постановки платной фоновой задачи, и обе были
открыты забаненному (добор M-7 от 2026-08-19). Мост «шкаф → лента» (`POST /items` с
`wardrobe_item_id`) закрыт флагом `WARDROBE_ENABLED`: при выключенном гардеробе шкаф отвечал 404
везде, а отдать вещь ИЗ него всё ещё было можно. Ответ на свою, чужую и несуществующую вещь при
выключенном флаге одинаков — иначе флаг стал бы оракулом существования чужой вещи. Попутно
wardrobe-флоу распознавания фото перестал жечь платный вызов при выключенной фиче.

**Потолок ущерба.** Был 120 вызовов в сутки на человека по одному бакету плюс безлимитный импорт;
стал 50 суммарно, из них платный пэкшот только на новых строках.

**Амендмент того же дня — потолки размера сняты, список пагинируется.** Владелец: «как такового
потолка сколько я могу иметь шмоток в гардеробе быть не должно». Сняты оба: `wardrobe_max_own_items`
(50, продуктовый, D-66) и `wardrobe_max_items` (200, предохранитель полезной нагрузки, D-106). Код
ошибки `wardrobe_full` сервер больше не возвращает.

Предохранитель не исчез, он переехал с размера ШКАФА на размер ОТВЕТА. `GET /wardrobe/items`
принимает `limit` и `cursor`; ответ прежней формы (энвелоп D-106 уже имел поле `next_cursor`,
которое до сих пор всегда было пустым). Пагинация включается КЛИЕНТОМ через `limit`, а не выкатом
бэка: клиент без `limit` — то есть все живые сборки до OTA — получает весь шкаф, но не более
`wardrobe_list_hard_max = 200`, ровно прежний потолок, поэтому на момент выката ни один
существующий шкаф не меняется ни на строку.

Три следствия, каждое обязательное:
- **Счётчики стали SQL-агрегатом по всему шкафу.** Раньше они считались на питоне из уже
  загруженных строк, и это было верно ровно пока список отдавался целиком. На странице сведение из
  `items` показало бы человеку размер страницы вместо размера шкафа.
- **Колода разбора уехала на сервер** (`GET /wardrobe/review-deck`). Клиент собирал её из полного
  списка; с первой страницей он собирал бы её из начала шкафа. Предикат тот же, что `review_pending`,
  но в SQL. Порядок — по возрастанию id, от самого давнего.
- **Появилась `GET /wardrobe/items/{id}`.** Там, где клиент искал вещь в полном списке, со
  страницами он находил бы её через раз.

`limits.max_items` удалён из ответа: число, которое ничего не ограничивает, врёт клиенту. Advisory-лок
в `add_feed_item` брался ради снятого потолка и НЕ удалён, а поднят выше идемпотентной проверки —
иначе вместе с потолком ушла бы единственная защита от гонки двойного тапа, и второй запрос падал бы
в 500 на партиал-юнике вместо повторного 201.

**Индексы (миграция `b3c8d1e57a24`).** Снят мёртвый `ix_wardrobe_items_user_reviewed`: предикат
колоды считался на питоне, по `reviewed_at` не фильтровал никто, а платили за него на каждой отметке
разбора. Заведены партиал по своим вещам под новый SQL-предикат и составной под keyset-курсор.
Данных миграция не трогает, бэкфилла нет, откат безопасен.

**Что за владельцем.** Виртуализация грида: `wardrobe-core.md` §4.7 ставила условие «поднимаем 50 —
сначала виртуализация», и снятие потолка спускает это условие с предохранителя. Сейчас на экране
обычный ScrollView с собственным анимированным гридом; порог из комментария в коде — «как только
p90 перевалит за полсотни». Отдельная задача, гейт HARD RULE #3.

**Амендмент того же дня — очереди ARQ разнесены.** Вырезка фона делила единственную очередь с
нейромодерацией: пачка добавлений в шкаф задерживала публикацию вещей у ВСЕЙ платформы (вырезка
держит семафор и минуты CPU, модерация стоит за ней). Владелец выбрал одну команду воркера,
читающую обе очереди, а не второй ресурс в Coolify: второй ресурс означает второй набор переменных,
а они там уже разъезжались. Цена решения честная и записана в коде: изоляция логическая, не
процессная — вырезка по-прежнему отнимает CPU у того же контейнера, но больше не блокирует очередь
модерации. Команда меняется на `python -m app.workers.run`; `remove_background` намеренно оставлен
и в основном воркере на переходное окно, чтобы задачи, поставленные старым бэкендом в общую
очередь, не осиротели.

Команда воркера живёт в `backend/Dockerfile.worker` (CMD), а НЕ в UI Coolify: ресурс `worker`
собирается из этого файла (Build strategy = Dockerfile, Base directory = `/backend`, Dockerfile
location = `/Dockerfile.worker`), поле «Custom Start Command» у него пустое. Проверено владельцем
2026-09-09. Значит ручных шагов на выкате нет — команда уезжает вместе с образом; забытая правка
CMD, наоборот, тихо оставила бы воркер на старой команде.

**Амендмент того же дня — аналитика разбора.** Владелец: «на разбор надо навесить аналитику».
Воронка строится на двух слоях. Клиент шлёт один тип `client:wardrobe_sort` с `props.event` из
opened / give / ended — только он знает, сколько карточек показали, что человек решил «отдаю»
(стопка локальная и до публикации на сервер не уходит) и чем кончилась сессия. Сервер добирает то,
что нельзя доверять батчу: `wardrobe_reviewed {decision}` пишется прямо в `set_review` и переживает
потерю телеметрии (на убитом приложении батч не долетает вовсе), а `give_source` в `item_uploaded`
отличает конец воронки разбора от публикации из шторки вещи — без него оба выглядели одинаково.
Первичный критерий выката из §9 спеки («на 7-й день ≥6 вещей в ≥3 группах, из них ≥4 своих») до
этого не считал никто; теперь его печатает `scripts/wardrobe_baseline.py` двумя счётами сразу,
мягким и строгим, потому что формулировка читается двояко и выбор за владельцем.

**Амендмент того же дня — ПД: копии в чужих шкафах.** Удаление аккаунта чистило только строки
удаляющегося, а снимок из «Избранного» лежит под ЧУЖИМ `user_id` — фото человека жило в чужих
шкафах бессрочно, вопреки обещанию «файл не живёт дольше своей ссылки» (та же дыра, что закрывали
для собственного шкафа ревью 2026-08-19). Теперь копии удаляются вместе с объектами хранилища.
Исключение — тот, кто вещь реально ПОЛУЧИЛ (сделка COMPLETED): она у него на руках и больше не
чужая, гасить ей фото значило бы стереть человеку его же гардероб за поступок постороннего.

**Амендмент того же дня — состояния вещи на плитке шкафа.** До этого плитка знала два состояния:
обычная и отданная. Забронированная под чужую сделку, на модерации, отклонённая и снятая выглядели
как свободная вещь. Владелец утвердил раскладку из трёх весовых уровней по тому, насколько
состояние окончательно: свободна — ничего; занята, но вернётся — тихая метка и, где человек сейчас
ничего сделать не может, лёгкое приглушение; кончилась — серый wash и диагональная плашка,
приём, уже занятый «Отданой».

Два решения приняты при реализации и не совпадают с первым эскизом.

**Цвет несёт слово, а не плашка.** Сетка трёхколоночная, плитка около 115pt. Залитая цветом пилюля
на такой площади читается пятном, а сетка из семи разноцветных пятен превращается в ёлку — ровно то,
что владелец просил проверить. Поэтому заливка у всех состояний одна, светлая, а цвет живёт в
тексте: графит, зелёный «В ленте» (единственное место на плитке, где зелёный законен, он значит
ровно «отдаю»), роза там, где вещь тянет к себе другой человек. Контраст худшего случая 5.9:1 при
нужных 4.5.

**Чужой вещи не сообщают, что она в ленте.** Первая версия показывала статус вещи-источника, и
снимок из «Избранного» получал метку «в ленте» вместо пилюли «Избранное» — то есть терял
единственный признак, отличающий чужую вещь от своей, ради сообщения, которое ничего не сообщает
(человек её оттуда и сохранил). Поймано на симуляторе. Теперь у чужой вещи метку получают только
состояния, которые меняют её доступность: забронирована, просят, ушла, недоступна.

Метка на плитке ОДНА, приоритет прежний: состояние важнее происхождения. Правило отбора живёт
отдельной функцией `tileMarker` с тестами, а не в разметке: плитка и шторка обязаны говорить одно и
то же. Состояние озвучивается скринридером вместе с названием — метка нарисована на снимке и для
него невидима.

**Прод:** бэкенд + воркер (обоим ресурсам нужны новые переменные, старую
`WARDROBE_UPLOADS_MAX_PER_DAY` проверить и убрать руками; команда воркера едет сама, CMD в
`Dockerfile.worker`, порядок — сначала воркер, потом бэкенд) + миграция `b3c8d1e57a24`. Мобильная
половина (пагинация по скроллу, серверная колода, вещь по id) едет отдельной OTA вместе с остальными
мобильными правками партии — четыре плана в один бандл, чтобы не гонять релизный цикл четырежды.

**Gate:** HARD RULE #1 (PM+BA — темп наполнения продукта) **не прогонялся**: числа продиктованы
владельцем прямо, изменение сужает расход, а не расширяет.


---

### D-143 · Своя камера съёмки вещи вместо системной — `decided` (owner-directed, 2026-09-11)

**Повод.** Владелец на Xiaomi: тап по «Снять фото» в шкафу → окно камеры → «Can't connect to the
camera» от прошивки → пустые руки. Отдельно поймано, что системного запроса доступа он при этом не
видел, и возникла версия «дело в разрешении».

**Разбор.** Разрешение ни при чём, и это проверено, а не предположено. `CAMERA` лежит в манифесте
из двух источников сразу (собственный манифест `expo-image-picker` и плагин `expo-camera`),
`requestCameraPermissionsAsync` просит именно `Manifest.permission.CAMERA` (Kotlin модуля, строка
62), запрос идёт ДО запуска, а на отказ у нас свои диалоги — их владелец увидел бы вместо
сообщения прошивки. Отсутствие окна объясняется проще: гранты переживают обновление приложения
(тот же пакет, та же подпись), так что доступ был выдан ещё на 0.1.0.

Настоящая причина в том, что `IMAGE_CAPTURE` открывает ЧУЖОЕ приложение камеры со своим доступом к
железу. Его авария закрывает окно штатным `RESULT_CANCELED` — из JS неотличимо от «человек нажал
назад». Отсюда и молчание на экране: различить было нечем.

**Решение владельца.** На сборке, где есть нативная часть, снимаем сами; серийную съёмку не
делаем — один кадр, прежний контракт.

**Что сделано.**
- `ItemCamera` (`mobile/src/components/wardrobe/`) — полноэкранная камера на `expo-camera`
  поверх шторки. Отвечает ТЕМ ЖЕ `CameraShot`, что и системная: вызывающий разбирает один набор
  веток и не знает, чья камера снимала. Ключевое приобретение — `onMountError`: «превью не
  поднялось» стало событием, которое можно показать, а не тишиной.
- `nativeCamera.ts` — guard-загрузчик по образцу `pushNative.ts`. `expo-camera` дёргает нативный
  модуль В МОМЕНТ ИМПОРТА, а его нативная часть есть только в **0.1.1** (проверено разбором
  `swap-0.1.1.apk`: 274 символа `expo/modules/camera` в `classes3.dex` плюс стек CameraX) и
  отсутствует в 0.1.0. OTA идёт обеим линиям из одного бандла, поэтому прямой импорт означал бы
  не «камера выключена», а мёртвое приложение на старте у всей старой линии.
- Ветка ровно одна на сборку: есть модуль — своя камера, нет — системная, как раньше. Два
  одновременно доступных пути съёмки — это два набора текстов и состояний, которые разъедутся.
- Падение запуска системной камеры (раньше — необработанный reject, на экране ничего) стало
  отдельным исходом `failed` с диалогом и галереей одним тапом.
- Перед тем как сказать «камера занята», состояние доступа перечитывается (`cameraAccess`):
  разрешение живёт своей жизнью между нашим запросом и запуском — его отзывают руками, Android
  снимает его сам у давно не открывавшихся приложений. Если доступа нет, человек идёт в
  настройки, а не перезагружает телефон, который ни при чём.
- Исход камеры пишется в `client:wardrobe_add_camera` c признаком `own`: без него нельзя сказать,
  стало ли на своей камере лучше, чем на системной.

**Чего это НЕ чинит.** Железо не гарантировано: если сенсор реально держит другой процесс, CameraX
тоже не откроется. Разница в том, что ошибка приходит нам, а не в чужой тост. И линия 0.1.0
остаётся на системной камере — там починки нет и быть не может, нативной части просто нет. Остаток
живёт в T-15 и умрёт вместе с линией.

**За владельцем.** APK на лендинге — **0.1.0** (проверено: `frontend-landing/public/swap.apk`,
versionName 0.1.0, вхождений камеры ноль). Пока он не заменён на 0.1.1, установки с сайта
пополняют старую линию, а совет «обнови приложение» приводит человека ровно туда, откуда он ушёл.

**Gate:** HARD RULE #3 — `impeccable craft`, регистр product (утилитарная поверхность: чёрная
подложка `photoBackdrop` как у кроппера аватара, бренд-цвета не участвуют). HARD RULE #1 не
прогонялся: это починка сломанного пути, а не новая фича — механика съёмки и её контракт не
меняются.

### D-144 · Карточка ленты «Полароид» и демо жеста вместо кнопок ✕/♥ — `decided` (owner-directed, 2026-09-14)

**Повод.** Диагноз «приложение читается как ИИ» (`.impeccable/critique/2026-09-12T00-45-00Z__mobile-ai-tell-diagnosis.md`):
единственный экран, на который падает первый взгляд, собран из чужих грамматик (сегмент-бар
кадров, пилюли, круги ✕/♥ внахлёст на кромке, зелёный диск между ними, искры на «Примерить»).
Владелец принёс референс SOMI (карточка-полароид) и попросил показать его на нашей палитре, потом
принимал по пунктам.

**Решение владельца (по пунктам).** Полароид принят: фото, под ним белая бумажная полоса с
названием, фактами и одной пилюлей «Подробнее ›»; пагинация кадров маленькими чёрточками, а не
длинными полосами. Пилюля баллов остаётся на своём месте (сверху слева). Кнопка примерки остаётся
на своём месте (сверху справа), кнопки лайка НЕТ вообще: решение по вещи это только жест.
Тап-зона «Подробнее» это только сама пилюля, не вся полоса (первая итерация ловила тап по всей
полосе). Заголовок до двух строк, остальное в одну с многоточием, полоса не растёт.

**Жест без кнопок.** Раз ✕/♥ нет, зрячему человеку нечем понять, что карточку решают жестом. Пока
колоду не трогали, карточка сама показывает жест: уходит чуть влево до чипа «Мимо», держит,
возвращается, потом так же вправо до «Хочу» (штамп переименован из «Сохранить»), и повторяет раз
в несколько секунд. Гаснет первым касанием до перезапуска и навсегда после того, как человек
сделал И лайк, И дизлайк (`lib/swipeDemo.ts`, кэш приложения, не бэк: это знание установки о самой
себе). Идея показывать следующие карточки стопкой сверху пробовалась и снята владельцем («было
лучше без этой идеи»).

**Кнопка примерки.** Искры как знак «здесь ИИ» сняты везде (`body-outline` вместо `sparkles`),
кроме самой кнопки, где по референсу владельца стоит контурная искра. Итог после четырёх итераций
(шар, жирная градиентная пилюля, тонкая): белая полупрозрачная пилюля «Try on» (по-английски,
решение владельца) в волосяном градиентном кольце 1pt; кольцо это три растровых куска
(`assets/tryon-ring-{l,m,r}.png`), потому что ни svg, ни linear-gradient в сборке нет. Стекло
без блюра: `expo-blur` не в бинарниках, см. T-17.

**Как включено.** Флаг `FEED_CARD_POLAROID` в `lib/feedCard.ts`; классический `CardChrome` и
круги ✕/♥ в `SwipeDeck` остались за флагом на первую OTA как путь отката (снятие в T-18).
Шапка ленты осталась «Лента ⌄» + шторка (D-83): свайпаемый переключатель «Конвейер» построен,
прошёл гейты и откачен до появления третьей ленты, разбор и патч в
`docs/research/feed-switcher-2026-09-14/`.

**Gate:** HARD RULE #3 `impeccable` (регистр product; концепт-арты и итерации с владельцем на
симуляторе). HARD RULE #1 не прогонялся отдельно: механика ленты (свайп → Favorite, корешок
заявки D-133) не менялась, менялся хром карточки.

### D-145 · Плавающий таб-бар без подписей и иконки одной коллекции (Phosphor) — `decided` (owner-directed, 2026-09-14)

**Повод.** Тот же диагноз: диск «Отдать» физически вставал третьим кругом между ✕ и ♥, а иконки
бара из двух коллекций Expo узнаются вайбкодером как дефолт стартер-кита. Владелец принёс референс
(белая пилюля с четырьмя иконками, активная на круге, отдельный круг «+» справа) и попросил
сделать так же, без подписей, с иконками из одной коллекции.

**Решение.** Свой `tabBar` (`navigation/FloatingTabBar.tsx`) вместо стандартного:
- пилюля 58pt с четырьмя иконками 22pt без подписей (имена остались скринридеру), активный слот на
  круге 44pt цвета `primaryDeep` (не чернила референса: графит в системе это действие, а это
  состояние «ты здесь»; выбор владельца по замечанию ux-гейта); круг стартует прямо из нажатия и
  едет 320 мс на системной кривой вместе со сдвигом сцен, иконки меняют цвет кроссфейдом двух
  слоёв по его положению;
- диск «Отдать» это отдельный круг 58pt справа от пилюли: зелёный плюс, на табе «Отдать» круг
  заливается зелёным; на табе гардероба второе лицо «в шкаф» (футболка с плюсом), смена лиц
  кроссфейдом с усадкой и нахлёстом (оборот rotateY над статичным стеклом пустел на 90° и моргал).
  Это пересмотр раскладки D-92 (диск в центре пяти слотов) и хореографии парения над кромкой:
  впадина, подъём и заплыв сняты целиком. Осознанно: реклама с 09.09 целится в отдающих, диск
  остался крупнее активного круга и остался зелёным, а не нейтральным «+» из референса;
- «мутное зеркало» (владелец): бар лежит ПОВЕРХ экранов, списки уезжают под него, полотно пилюли и
  диска белое на 90 %; экраны читают высоту бара через `useTabBarInset()` и паддят списки, лента
  паддит корень и держит под баром бумагу. Стекло с тенью вынесено в отдельный пустой слой: iOS
  пересчитывал тень всей пилюли на каждом кадре движения круга;
- иконки Phosphor regular (cards, heart, coat-hanger, user, plus, t-shirt): сабсет TTF на 71 глиф
  (22 КБ, ещё ~65 глифов в запасе под миграцию остальных Ionicons), `lib/phosphor.ts` через
  `createIconSet`, грузится в `App.tsx` с текстовыми шрифтами; воспроизводимая сборка
  `scripts/phosphor-subset.py` с пином 2.1.2 и sha256;
- узкое окно M-04: пять слотов в одной пилюле без отдельного круга;
- высота: iPhone 90 против прежних 78, Android без инсета 76 против 62. Владелец пробовал −20 %,
  вернул, оставил −10 % от референса.

**Лицензия.** Phosphor Icons, MIT, Copyright (c) 2020-2021 Phosphor Icons. Гейт
`license-engineer` approve с условиями, все выполнены: уведомление в name-таблице самого TTF
(ID 0/13/14), сайдкар `src/assets/Phosphor.LICENSE.txt`, реестр `mobile/THIRD_PARTY_NOTICES.md`,
шапка в модуле. Имя «Phosphor» в маркетинге и сторах не использовать. In-app экран лицензий в T-16.

**Gate ux-researcher: 5.5, revise.** Решения владельца по замечаниям: круг активного слота в
`primaryDeep` (принято); иконка `cards` для ленты оставлена (гейт предлагал `squares-four` или
`house` из-за возможного чтения «карты/дейтинг»); коуч-марки при первом запуске без подписей не
делаются пока; проверка на iPhone SE и маленьком Android за владельцем.

**Что снято.** `TabLabel`, `tabLabelsVisible` в баре (функция осталась в `lib/narrowLayout.ts`
только под тестами), `GiveDisc`/впадина/`tuck` из `TabNavigator`, `floating`-логика диска на
ленте, `FEED_CARD_POLAROID` в навигаторе.

### D-146 · Прежняя карточка и прежний бар возвращены, новые остаются под флипом — `decided` (owner-directed, 2026-09-15)

**Повод.** Владелец посмотрел полароид (D-144) и плавающую пилюлю (D-145) на устройствах и
попросил вернуть прежний вид: «флипаем карточку и меняем навбар, но текущий навбар сохраним на
всякий и засунем под флип».

**Решение.** Обе раскладки живут в коде параллельно, выбор делают константы, которые едут по OTA:
- `mobile/src/lib/feedCard.ts`: `FEED_CARD_POLAROID = false`. Одежда карточки снова `CardChrome`
  (фото во всю карточку, круги ✕/♥, «Подробнее» поверх фото), полароид `CardChromePolaroid` за
  флагом, как и был задуман (T-18).
- `mobile/src/lib/tabBar.ts` (новый): `TAB_BAR_FLOATING = false`. Классический бар восстановлен из
  истории (e35a7d3) как `navigation/TabNavigatorClassic.tsx` без правок по существу (подписи,
  диск «Отдать» в центре, парение на ленте и в гардеробе, `animation: 'shift'`); пилюля D-145
  переименована в `TabNavigatorFloating.tsx`; `TabNavigator.tsx` это переключатель. `useTabBarInset`
  под классикой отдаёт 0: бар стоит в потоке, экраны не трогать.
- Из полароида в прежнюю карточку переехали две вещи по слову владельца: короткие чёрточки
  пагинации 16×3 по центру верха вместо длинных полос (общий `feed/PhotoDashes.tsx`; `SegmentBar`
  остался только в шторках вещи). Стекло под инфо-полосой (размытая копия кадра через
  `Img.blurRadius`) пробовалось в тот же день и снято по слову владельца («получилось очень
  плохо»).
- Читаемость инфо-полосы на любом кадре: в тот же день пробовались стекло из размытого кадра и
  стикеры (название в белом ярлыке, чипы и ручка матовым белым), оба сняты владельцем («точно
  нет»). Примеряется **виньетка**: `src/assets/card-vignette.png` (2×128, генератор
  `scripts/card-vignette.py`: плато 0,66 чёрного на нижних 120 pt, выше спад к нулю по степени
  1,4), растянутая `Image`-ом на нижние 290 pt карточки. Под ней полоса всегда в тёмной теме
  (`BAND.dark` и для пилюли), светлая строка таблицы остаётся на случай снятия виньетки.
  Ловушка: `Image` с `left/right: 0` без `width` берёт свой размер 2 px, нужен `width: '100%'`.
  Владелец посмотрел на симуляторе: «нравится».

**Что не отменяется.** D-144 и D-145 остаются описанием второй раскладки и её причин; снятие
полароида это откат по вкусу владельца после живого просмотра, не диагноз. Решение владельца
2026-07-15 «скрима-градиента под полосой нет» держится: стекло это не градиент.

**Последствия.** Двойной код держится до выбора одной раскладки (T-18 переписан под обе пары).
Тесты-замки: `swipeCard.test.ts` принимает оба значения флага и требует `PhotoDashes` в обеих
одеждах. Иконки Phosphor и шрифт остаются в сборке (грузятся в `App.tsx`), их снимать не надо.

### D-147 · Экран «Избранное»: лоток «Свопы», карточка ленты в списке, полка «Мимо», новые имена статусов — `decided` (owner-directed, 2026-09-16)

**Повод.** Владелец 2026-09-15: «экран избранного выглядит слишком топорно, нужны варианты через
гейты и impeccable». Панель из пяти концептов, синтез «Путь вещи», версия 2 по правкам владельца и
её перерисовка под классическую карточку после D-146 лежат в
`docs/research/favorites-2026-09-15/` (README §4б/§4в, гейты раундов 1–3). 2026-09-16 владелец:
«давай примерять это на эмулятор», дальше правил вживую.

**Решение.** Новая раскладка за константой `FAVORITES_TRAY = true` (`mobile/src/lib/favoritesLayout.ts`,
едет по OTA); прежний экран целиком в `screens/favorites/FavoritesScreenClassic.tsx` за `false`.
- **Один скролл без сегментов и без свайпа B-48** (`FavoritesTray.tsx`). Сверху лоток «Свопы»
  (утопленная панель `surfaceSunk`): подпись «N в работе · 1 ответить · 2 новых сообщения · спор»,
  пилюля = ходы за тобой (входящие заявки + «подтверди получение»); при ходе лоток раскрыт сам и
  показывает самую срочную строку. Тап → стек-экран «Свопы» (`SwapsScreen.tsx`, роут `Swaps`:
  прежняя вкладка «Сделки» с группами «Отдаю / Забираю / SWAP Kids / Завершённые», группировка
  вынесена в `lib/dealGroups.ts`). Переходы, которые ставили `favTab = 'deals'` (тосты, пуши,
  сигнатурный момент), под флагом уводят на «Свопы».
- **Сохранённая вещь = карточка ленты 4:3** (`FavoriteFeedCard.tsx`): та же фурнитура, что в
  ленте (`chromeStyles`, `BAND.dark`, виньетка на нижние 150), пилюля баллов слева сверху, вместо
  контурной «Подробнее» залитая ручка «Хочу забрать» (13/40), потому что тап занимает баллы.
  После заявки карточка на месте сжимается в корешок «Заявка отправлена · Ждём ответа хозяйки» с
  «Отменить» на 3 с (отзыв + повторный favorite, как у корешка ленты D-133), потом уходит;
  соседи подъезжают. Владелец: «нормальная анимация изменения списка, а не моргание».
  **Амендмент того же дня (второй OTA):** первая редакция вела `height` строки руками через
  reanimated, на Android каждый кадр это полный layout FlatList, удаление шло рывками
  («дёргано»). RN `LayoutAnimation` не помог: на новой архитектуре reanimated подменяет её
  драйвер (`setAnimationDelegate`), `configureNext` молча ничего не делает. `exiting`
  reanimated тоже нет: снимок с тенью давал серый след, а ячейка со снимком держала зазор до
  конца анимации (сосед доезжал вторым прыжком); два такта «гаснет, потом уходит» оставляли
  пустое место. Итог: список это `Animated.FlatList` с `itemLayoutAnimation` (LinearTransition
  260 мс), уходящая строка сразу покидает данные и гаснет ПРИЗРАКОМ поверх списка на своём месте
  (`GhostRow` в `SavedRow.tsx`: замер `measureInWindow`, растеризация, 300 мс), корешок
  проявляется `entering`; всё в UI-потоке reanimated.
- **Недоступная вещь**: карточка затемнена скримом 50 % и по диагонали штамп в грамматике колоды
  («ХОЧУ» / «МИМО»: Unbounded 26, контур 4, −11°): **ЗАНЯТО** (заявка на рассмотрении и бронь),
  **ОБНОВЛЯЕТСЯ**, **ОТДАНО**, **ТЫ ПРОСИШЬ**. В слоте ручки пусто. Владелец отверг по пути: белый
  чип в форме кнопки на месте ручки («либо кнопка, либо нет кнопки») и чип состояния в ряду
  фактов («так себе») → «затемнять карточку и по диагонали писать, что с ней».
- **Мусорка** 32 в правом верхнем углу КАЖДОЙ карточки (32 % чёрного, иконка `trash-outline`):
  убрать из сохранённых одним тапом, без подтверждения, как «Убрать» в шторке. Сначала была только
  на недоступных и справа снизу; владелец: «иначе из избранного никак нельзя что-то удалить».
- **Полка «Мимо»** в конце: снимки 88×110 в горизонтальном ряду, гаснет только фото (пол 60 % к
  концу 72 ч), под снимком только название в две строки. Ярлык «Вернуть · N ч» под каждой плиткой
  снят по слову владельца, о действии говорит подпись в заголовке полки «тап вернёт вещь в ленту».
  Ссылка «Мимо K ↓» в заголовке сохранённых розовеет при вещи < 12 ч.
- **Имена статусов** (`lib/deal.ts`, без флага, читает и шапка чата): AGREED «Договариваетесь» для
  обеих ролей, у отдающей через сутки после принятия чип primary-deep «Отметь передачу» + «договорились
  N дн. назад»; GIVER_CONFIRMED: получательнице «Подтверди получение» (primary-deep), отдающей «Ждём
  подтверждения»; COMPLETED «Отдала» / «Забрала» (у получательницы accent-тинт), без роли «Передано»;
  «Ждём ответа хозяйки» (было «хозяина»); «Твой ход» больше не существует. Регресс:
  `lib/__tests__/deal.test.ts`.
- **Слой Shop** за `SHOP_PREVIEW = false`: превью с вымышленными магазинами
  (`components/favorites/ShopPreview.tsx`): «Избранное ⌄» переключает слой той же шторкой, что
  лента (D-58), лоток становится «Корзиной», свопы тихой строкой, пилюля цены и ручка графитом,
  магазин на месте чипа владелицы, «Выбрать размер» при диапазоне, «В корзине · 38 ✓» кнопкой,
  распроданное штампом. Владелец посмотрел и выключил («выключай shop вид»); снять с фикстурами,
  когда слой построят.

**Попутно по слову владельца (не за флагом).** Чипы карточки ленты: поля несимметричные
(пилюля 5,5/8,5, чипы 3,5/6,5, изъяны 3/5; `includeFontPadding: false`), потому что у Golos подъём
строки больше спуска и строчный текст сидел на ~1,5 pt ниже центра («текст не по центру чипа»).
Длинные полосы пагинации `SegmentBar` в трёх шторках вещи заменены чёрточками `PhotoDashes`, файл
удалён («в шторке остались старые полосы»). Глифы «‹» и «✕» в шапке `Screen` (и в юр-документе)
прижаты к полю контента, а не к центру коробки («хедер не в линию по контейнеру»).

**Открыто.** Слово «Свопы» (совпадает с именем приложения, проверить на людях); формат оплаты в
Shop (дек магазинам против концепта 10.09, см. README §4б); свёртка завершённых на «Свопах» не
построена; поле «кто просит» в `GET /deals` (сегодня строка заявки берёт факты из
`getIncomingRequests`); телеметрия экрана (`favorites:view`, тапы по лотку, возврат из «Мимо»)
ждёт серверного allowlist; WITHDRAWN и REJECTED в избранном оба «Отдано» (`favorite_service`
сливает их в `gone`), честное «Снята» это отдельное состояние; «р. 42» ux-гейт читал как район.

**Последствия.** Две раскладки избранного и фикстуры Shop живут за флагами (T-19). Прежний экран
не трогать, кроме общего `groupDeals`. Чип изъянов 32 % чёрного на плато виньетки 66 % проверить
на устройстве (та же пара в ленте с 15.09).

### D-148 · Нативная сборка 0.1.2: свежий встроенный JS, ожидание OTA на старте, подпись OTA, expo-blur, сплэш в палитре — `decided` (owner-directed, 2026-09-17)

**Повод.** Разбор прод-логов и аналитики за 03–17.09 (`docs/research/logs-review-2026-09-17/`)
по жалобе «пуши не доходят». Сервер доставляет (95 `push_send:sent`, 0 `provider_error`, 0
мёртвых токенов), теряются токены на клиенте: 37 % попыток — `no_token`. Причина не в JS, который
можно поправить по OTA, а в устройстве доставки JS. Магазинные сборки 0.1.1 (App Store —
коммит `420f66e`, 31.08; Play/APK тогда же) несут встроенный бандл от 31.08, а
`fallbackToCacheTimeout: 0` означал «стартуй сразу, не жди скачивания»: первая сессия каждой
новой установки шла на встроенном JS, OTA применялось только следующим холодным стартом, а
`OtaReloadHost` (02.09) во встроенном бандле отсутствовал. В том бандле праймер уведомлений
рисовал `LegalLink` с `useNavigation` внутри шторки вне `NavigationContainer` (инцидент 02.09,
починен 03.09): краш дерева на первой публикации (user 250, 12.09 16:21, два `RENDER Error … at
LegalLink`), а счётчик показов праймера пишется ДО рендера, так что единственный авто-показ
сгорал навсегда. Отсюда 27 `no_token` на `item:moderated:active`, ни одного iOS-пуша этого типа за
две недели и `client:app_open` = 0 (публичный канал аналитики 07.09 в старом бандле тоже не
существовал). Через неделю после OTA 8–20 % сессий всё ещё шли на старом JS. Владелец: «тогда
готовь + добавь expo-blur тоже и посмотри что еще можно засунуть в новую сборку … чтобы мы потом
еще одну сборку не катили».

**Решение.** Собираем 0.1.2 со всем, что копилось «до следующей нативной сборки»:

1. **Версия 0.1.2** (`app.json`), третья живая линия рядом с 0.1.1 и 0.1.0. Встроенный JS —
   текущий `main` со всеми правками после 31.08.
2. **`fallbackToCacheTimeout: 3000`** (было 0). Холодный старт ждёт скачивание до трёх секунд и,
   успев, стартует на новом JS: первая сессия новой установки перестаёт быть заложницей бандла,
   зашитого в сборку. Три секунды, не больше: при обрывах мобильного интернета это удлиняет
   каждый холодный старт, и порог надо мерить, а не угадывать. Не успело — прежние два пути
   (следующий холодный старт, `OtaReloadHost`).
3. **Подпись OTA** (D-16, решение владельца 2026-07-30, ждало сборки). Сертификат
   `mobile/certs/certificate.pem` (в git, вшивается в сборку, 10 лет), приватный ключ
   `mobile/credentials/ota-signing/private-key.pem` (gitignored и в `.easignore`, класс keystore).
   Каждый `eas update` с `--private-key-path`, иначе сборки 0.1.2+ обновление скачают и не
   применят. Линии 0.1.0/0.1.1 сертификата не несут: `expo-updates` проверяет подпись только при
   `codeSigningConfiguration != null` (`FileDownloader.kt`), значит одна подписанная публикация
   закрывает все линии. Ротация ключа = новый runtimeVersion.
4. **`expo-blur` 56.0.4** (T-17: «мутное зеркало» бара D-145 и «стеклянный фон» пилюли D-144).
   Гейт `license-engineer` 2026-09-17: approve; MIT, на Android транзитивно
   `com.github.Dimezis:BlurView` 3.1.0 (Apache-2.0, с JitPack при сборке), сети и ПД нет;
   атрибуция внесена в `THIRD_PARTY_NOTICES.md` + сайдкары в `mobile/licenses/`. Guard-загрузчик
   `lib/nativeBlur.ts`: в отличие от камеры и пушей `expo-blur` при импорте не бросает,
   падение случается при рендере `<BlurView>`, поэтому наличие модуля спрашивается у ядра
   (`requireOptionalNativeModule('ExpoBlur')`). Сам `BlurView` под бар и пилюлю едет позже по OTA,
   когда сборка будет в сторах и его можно проверить на настоящем устройстве.
5. **Фон нативного сплэша `#F7E0DE` → `#f4ebef` (= `color.bg`)**: цепочка «нативный сплэш →
   оверлей OTA → JS-сплэш» становится одноцветной (второй шов из шапки `OtaReloadHost`). Токен
   `splashBg` = новому цвету, `splashBgLegacy` = прежнему, оверлей выбирает по
   `Updates.runtimeVersion` (линии ≤ 0.1.1 получают прежний кадр), потому что OTA один на всех.
6. `.easignore` синхронизирован с `.gitignore` (пять `tmp-*` папок, ключ подписи).

**Что НЕ вошло и почему.**

- Play Install Referrer (D-о реферальных инвайтах: «прицепим к любой следующей нативной
  сборке») — новая нативная зависимость с отдельным гейтом лицензии и бэковой частью; владелец
  не решал. Открыто: если да, то модуль в сборку сейчас (через guard-загрузчик), логика позже по OTA.
- iOS Time Sensitive (снят при 0.1.1): capability включается только руками в Developer-портале,
  без этого сборка падает на подписи, как 31.08. Вернуть, когда владелец включит в портале.
- `@react-native-community/netinfo`, `react-native-keyboard-controller`, сохранение фото из
  чата: отвергнуты по существу раньше (`store/connectivity.ts`, `DealChatScreen`,
  `ChatPhotoViewer`), сборка их не оживляет.
- Патч-версии пакетов SDK 56 (`expo install --check` показывает ~10 отставаний): не бампаем в
  этой сборке — на `expo-modules-core`/`expo-modules-jsi` лежат Swift-6 патчи в `patches/`, и
  бамп ядра под сборку без отдельной проверки дороже, чем отставание на патч-версии.
- Self-hosted RF-OTA (`expo-open-ota`) — не планируется.
- **Hermes V1 memory regression** (`expo doctor` при сборке 0.1.2, 2026-09-17): Hermes
  250829098.0.10 из RN 0.85.3 «резко поднимает потребление памяти у приложений с
  react-native-reanimated / worklets»; починено только в RN 0.86.2 = Expo SDK 57 (`expo@57.0.9`),
  для SDK 56 фикса нет, worklets bundle mode Expo не рекомендует в прод. Живая 0.1.1 несёт то
  же самое, 0.1.2 ничего не ухудшает. Переезд на SDK 57 — отдельная задача (Swift-6 патчи в
  `patches/` под ядро 56, полный прогон гейтов), не в этой сборке.

**Последствия.** Публикация OTA теперь под три линии и только с ключом (процедура в
`releasing.md`). Бэкап приватного ключа рядом с `swap-signing-key.zip`: потеря = сборки 0.1.2+
не обновить. После выхода в сторы: `APP_UPDATE_ANDROID_VERSION` / `APP_UPDATE_IOS_VERSION` =
`0.1.2` в Coolify, APK на лендинге (сейчас 0.1.0 от 29.07) заменить. На первой живой сборке
проверить руками: праймер уведомлений на чистой установке (iOS и Android 13+), тап по пушу на
iOS (`client:push_opened` с iOS за две недели = 0), FID-снифер (нет трафика на
`firebaseinstallations.googleapis.com` до праймера), холодный старт ≤ 3 с при живом обновлении.
Полный чеклист — `docs/operations/build-0.1.2.md`.

**Gate:** `voltagent-biz:license-engineer` (expo-blur + BlurView) — approve с атрибуцией. Сборка,
preflight и публикация — за владельцем (HARD RULE #4).

### D-149 · Эпик Shop-first через Admitad: рамка, навигация без «Отдать» на магазинах, три ленты — `decided` (owner-directed, 2026-09-18)

**Повод.** Владелец 18.09: «переходим к эпику shop ленты», «пока будем пробовать интеграцию через
Admitad, не знаю, в каком виде попадёт фид магазинов, которые ушли на модерацию». Три задачи:
убрать дарение с первого экрана, переориентировать лендинг на призму «Тиндер для твоего
гардероба», проработать UI под магазины. Первые три концепт-артефакта того же дня владелец
остановил («ты как-то разогнался»): в них зелёный диск «Отдать» оставался в баре на Shop-ленте,
и он «выглядит как main action, а его там не должно быть вообще».

**Решения (живой документ эпика:
[shop-transition-2026-09-18/00-roadmap.md](research/shop-transition-2026-09-18/00-roadmap.md)):**

1. Магазины через партнёрскую сеть Admitad, только путь А: товар → экран товара → уход на сайт
   магазина по диплинку с `subid` = псевдоним сессии. Заказа, оплаты, корзины внутри нет. Путь Б
   концепта 10.09 (заказ, самовывоз, карта точек) снят.
2. Навигация, вариант А: кнопка «Отдать» в баре есть только в ленте Даром. На Основной и Kids её
   нет. Это отменяет §7 концепта 10.09 и снимает D-92 («отдать в один тап отовсюду») как инвариант
   для магазинных лент.
3. Три ленты: «Основная» (магазины), «SWAP Kids» (детские магазины), «SWAP Даром» (вещи от
   людей). Дефолт после переворота — Основная, флип по порогу товаров (открыто).
4. Порядок работы: гейты ux-researcher + impeccable до мокапов; приложение раньше лендинга;
   переделывать можно всё, нативная сборка допустима.
5. Ключи Admitad в `backend/.env.admitad` (gitignored), в прод через Coolify. Разведка по ключам
   18.09: площадка `2995110` активна, пять программ (Befree, Finn Flare, SELA, Love Republic,
   Ostin) на модерации, комиссии 3–12 % с холдом 23–51 день и выплатой ещё 37–66 дней, фиды по
   ссылке из карточки программы (Admitad XML/CSV, до подключения HTTP 400), scope товаров не
   выдан, диплинк работает после подключения. «Мотивированный трафик» запрещён у четырёх из
   пяти: покупка не даёт ни баллов, ни бонусов ещё и по правилам сети.

**Не решено (вопросы Q1–Q8 в роадмапе):** маркировка партнёрских ссылок и фраза о комиссии
(legal), Kids при нуле детских программ, заголовок Основной, порядок колоды товаров, фото и
примерка по фиду, товары без размера, порог флипа, куда вести рекламу отдающих.

**Gate:** фаза 1 (ux-researcher, product-manager, legal-advisor, business-analyst) запущена
18.09, результаты файлами `01-…` в папке эпика; impeccable `shape` на их основе. Код до
брифа не пишется.

## D-150 — Отдающий снижает цену своей вещи числом (2026-09-24)

**Статус:** `decided` (владелец), код в этом же изменении. Гейты 24.09: UX approve; PM revise
(гипотеза «вещи не забирают из-за цены» не проверена, предлагал legal по ст. 572 ГК), BA revise
(два решения владельцу) — владелец решил, legal-гейт и проверку гипотезы не запрашивал.

**Запрос:** обратная связь пользователей — «хочу уменьшать количество баллов за вещь, которую
отдаю».

**Решение владельца:**
- только ВНИЗ от цены по шкале D-02, **минимум 1 балл** («ноль нельзя» — нулевые HOLD/CREDIT
  ломают инвариант знаков журнала);
- **числом**: человек вводит итоговую цену от 1 до шкалы, а не проценты и не ступени;
- **только пока вещь в ленте и на неё нет заявок** (`ACTIVE`). С «Хочу забрать» вещь уходит в
  `PENDING_ACCEPTANCE`, после принятия HOLD получателя и CREDIT отдающему читают `price_points`
  живьём — смена цены посреди сделки развела бы их;
- **получателю никаких пометок** («цена снижена», зачёркнутая цена и т. п.) — только цена.

**Модель:** `items.price_points` — итоговая цена, её по-прежнему читают сделки, лента, D-97 и
журнал; рядом `system_price_points` (снимок шкалы D-02 из модерации, бэкфилл = price_points) и
`owner_price_points` (выбор отдающего, NULL = не снижал). Итог = min(шкала, выбор) —
`pricing.apply_prices`, единственное место после модерации. Ре-модерация сохраняет выбор, пока он
ниже новой шкалы; если шкала упала ниже выбора — действует шкала, выбор забывается. Прислать
шкалу = вернуть шкалу.

**Экономика:** баллы не создаются и не сгорают — сколько заморозит получатель, столько получит
отдающий; снижение уменьшает только доход самого отдающего. Инварианты журнала не меняются.

**API:** `PATCH /items/{id}/price {price_points}` — владелец, лок строки вещи (Item-first, как
`deal_service.request`), 404 чужая, 409 `price_locked` не ACTIVE, 422 `price_out_of_range`.
`ItemRead.system_price_points` — потолок для клиента. Событие `item_price_changed` {price_before,
price_after, system} с `item_id`, без user_id (D-60). Миграция `9f31f11b8c42`.

**Мобилка:** «Мои вещи» → «•••» → «Снизить баллы» (только ACTIVE и цена > 1) → шторка с полем
числа, «Сохранить», тост «Цена обновлена.».

**Мерить через 2 недели:** доля вещей со сниженной ценой, медиана снижения (price_after/system),
время до HANDED_OVER у сниженных против обычных, меняется ли доля отдающих.

## D-151 — Промокоды на баллы (2026-09-24)

**Статус:** `decided` (владелец), бэкенд в этом же изменении (мобилка и CRM — параллельно, по тому
же контракту). Гейты 24.09: PM approve, BA approve, security approve.

**Решение владельца:** одноразовые промокоды, которые выпускает супер-админ в CRM и гасит
пользователь в приложении. **Один код — одно погашение.** Новый источник баллов `PROMO` (> 0) —
по образцу реферальной награды D-132: ровно одна строка журнала на код, ключ идемпотентности
`promo:{promo_code_id}`. Баланс по-прежнему только Σ журнала.

**Числа (конфиг, env-overridable):**
- номинал кода 1…`PROMO_CODE_MAX_POINTS` = **20**; срок жизни `PROMO_CODE_TTL_DAYS` = **30** дней;
- гасить может аккаунт старше `PROMO_MIN_ACCOUNT_AGE_HOURS` = **1 ч**;
- пожизненно на человека `PROMO_USER_LIFETIME_MAX_POINTS` = **100** баллов (Σ PROMO в журнале);
- суточная эмиссия `PROMO_DAILY_EMISSION_MAX_POINTS` = **100** — сумма ВСЕХ погашений за
  московские сутки;
- попытки: на человека **5/час** и **20/сутки**, на подсеть (/24, /64 — `ip_bucket`) **20/час**;
  после **10 неудач за сутки** — блок погашения на **24 ч**;
- выключатель `PROMO_ENABLED` = **false** по умолчанию; секрет `PROMO_CODE_HMAC_KEY` (свой, не
  JWT). В проде `PROMO_ENABLED=true` с пустым ключом — ошибка конфига (выключенные промокоды
  контейнер не роняют).

**Модель:** `promo_codes` — `code_hash` (HMAC-SHA256 под `PROMO_CODE_HMAC_KEY`, UNIQUE),
`code_last4`, `points` (CHECK > 0), `expires_at` NOT NULL, `created_by_id`, `revoked_at`/
`revoked_by_id`, `redeemed_by_id`/`redeemed_at`. Статус вычисляемый: redeemed → revoked →
expired → active. Сам код в БД не хранится. Генерация — `secrets.choice`, 12 символов Crockford
base32 без 0/O/1/I/L (~59 бит), показ `XXXX-XXXX-XXXX`; ввод нормализуется (верхний регистр, без
пробелов и дефисов) до HMAC. Миграция `43432f3470ca`: таблица + `points_tx_type += PROMO` +
`admin_audit_action += PROMO_CODE_CREATED, PROMO_CODE_REVOKED`.

**API:**
- `POST /promo/redeem {code}` (≤ 32 символа, `ActiveUser`) → 200 `{points, balance}`. ВСЕ
  содержательные отказы — один ответ 400 `promo_invalid` «Промокод недействителен.»: нет кода,
  истёк, отозван, уже погашен (кем угодно), модератор/супер-админ/учётка CRM/посевной, аккаунт
  моложе часа, пожизненный лимит, суточная эмиссия. 429 `rate_limit_exceeded` «Слишком много
  попыток. Попробуй позже.». Выключено — 503 `promo_disabled`.
- CRM, только `SuperAdminUser` (второй фактор — как у `/admin/billing/adjust`, через D-87):
  `POST /admin/promo-codes {points}` → 201 с ПОЛНЫМ кодом (единственное место);
  `GET /admin/promo-codes?status=all|active|redeemed|revoked|expired&page&limit` → строки с
  `last4`, `total`, `today_emitted`, `daily_cap`, `enabled`;
  `POST /admin/promo-codes/{id}/revoke` → строка; 409 для погашенного, повтор — тихий.
  Аудит `PROMO_CODE_CREATED` / `PROMO_CODE_REVOKED`: `amount` = номинал, в `reason` только last4, IP.

**Защита:**
- атомарность — одна транзакция `points_service.atomic`: строка кода `FOR UPDATE` →
  `pg_advisory_xact_lock(user_id)` → глобальный advisory-лок промо (класс 0x151) → все проверки под
  локами → `apply_ledger_entry(PROMO)` → отметка погашения. Порядок локов один, встречного пути нет;
  гонка двух погашений одного кода даёт ровно одну строку журнала, параллельные погашения разными
  людьми не проскакивают суточный потолок (тесты);
- единый 400 не даёт оракула «код существует / уже погашен»; любая такая неудача +1 к счётчику
  неудач;
- код не попадает в логи, аналитику, журнал аудита и тексты ошибок (обработчики ошибок пишут только
  путь и код ошибки, у 422 — только `loc`/`type`). Аналитика `promo_redeemed` {points} без user_id
  (D-60).

**Мерить:** сколько кодов выпущено/погашено/сгорело, доля погасивших, которые затем отдали вещь
(`HANDED_OVER` отдающим) — промокод должен приводить отдающих, а не только берущих.

## D-152 — Ночной вкус: ретеншн в `finally`, вкус долей вместо суммы, сезоны по заходам (2026-09-25)

**Статус:** `decided`, пакет «ночной вкус» плана ленты
([feed-algorithm-plan-2026-09-25.md](feed-algorithm-plan-2026-09-25.md): M16, L30, H5, SEAS,
вкусовая часть M14). Гейты PM, BA и legal на план пройдены 25.09 (approve-with-changes). Перед
выкатом нужны `./scripts/preflight.sh --backend` (запускает владелец) и tester.

**M16. Ретеншн позиций и сырья больше не зависит от пересчёта вкуса.** Ночная джоба
`recompute_taste_profiles` (03:20) сначала пересчитывала вкус, потом обнуляла позиции (14 дней) и
чистила сырьё `item_interactions` (90 дней). Апсерт шёл одним INSERT, и на 2048+ срезах asyncpg
упирался в 32 767 параметров. Тогда джоба падала, и оба срока хранения, одобренные legal (§12.7),
не выполнялись. Теперь вставки идут батчами по 1000 строк, а ретеншн стоит в `finally`: при падении
пересчёта джоба всё равно красная в логах, но ПД к этому моменту уже вычищены.

**Ретеншн не держится флагом (ревью пакета 25.09).** `FEED_SIGNALS_ENABLED` останавливает только
пересчёт вкуса. Обнуление позиций и чистка сырья идут при любом значении флага: это удаление ПД в
одобренные сроки, и забытая у воркера переменная (L30) не повод держать сырьё дольше.

**Фактический срок хранения позиций (заполняет владелец по проду).** Перед чисткой джоба пишет
WARNING `feed-signals: позиции хранились дольше 14 дней: самая старая строка от …, просрочка N дн.`
(и такую же строку про сырьё и 90 дней), если просрочка больше двух суток. Первая ночь после
выката вычистит просроченное, поэтому факт брать из этого лога, а не из базы. Если лог воркера за
первую ночь недоступен, считать по шагам ниже ДО выката:
1. Найти первый прогон `recompute_taste_profiles`, упавший с `the number of query arguments cannot
   exceed 32767`, либо первый прогон, где `FEED_SIGNALS_ENABLED` у ресурса worker не был задан.
2. Взять `SELECT min(created_at) FROM item_interactions WHERE position IS NOT NULL OR
   session_seq IS NOT NULL OR explore IS NOT NULL OR deck_position IS NOT NULL` на момент
   ручного прогона `null_stale_positions`.
3. Просрочка по позициям = (дата ручного прогона − этот min) − 14 дней. По сырью так же, с 90
   днями и `min(created_at)` всей таблицы.
Если просрочка была, уведомить legal-advisor (условие плана Ф0-сегодня) и вписать сюда даты и
число строк. Если джоба не падала и флаг был задан, вписать «просрочки не было, count(*)
user_category_taste = N на дату».

**L30.** Если в процессе воркера `FEED_SIGNALS_ENABLED` не задан вовсе (Coolify настраивает backend
и worker раздельно), джоба пишет в лог ERROR `FEED_SIGNALS_ENABLED не задан в окружении ВОРКЕРА`:
ночной вкус в этом случае не строится (ретеншн идёт, см. выше).
Явно выключенный флаг ошибкой не считается. Саму переменную у ресурса worker сверяет владелец.

**H5. Вкус — доля «наблюдалось/ожидалось», а не сумма.** Сумма «сердце +1 / скип −0,5»
переворачивала вкус: 6 сердец из 30 показов давали −6, а ни разу не показанная категория стояла на
нуле. Определение теперь одно на обе ленты. Каждая пара (человек, вещь или товар) даёт одно решение
с весом важности w и исходом y ∈ {0, 1}:
- Даром: лайк 1, заявка 3, передача 6, шкаф после передачи 8 (y = 1); отказ получательницы после
  AGREED — y = 0 с весом 2; спор и отмена дарителем решения не дают; пары без стадии лесенки
  берутся последним решением из `item_interactions`, и скип там — y = 0 с весом 1.
- Shop: сердце 1, шкаф 2, уход 4 (y = 1), скип — y = 0 с весом 1.

В срезе хранятся `p` = Σ w·y, `e` = Σ w, `e_hat` = Σ w·r_u (ожидание) и `n` (число решений), все
с затуханием 2^(−дни/30). r_u — личная база по источнику (Даром и Shop отдельно) и линии,
сглаженная к популяционной с весом 10 решений. Лента Shop считает
`вес · T(n) · clip(log2((p + 5)/(ê + 5)), ±1)`, где T(n) = n/(n + 5); `soft_k` удалены. Вкус по
магазину (`user_store_taste`) считается так же. Колонки `taste_score` и `ladder_*` пишутся
по-прежнему, но ранжирование их больше не читает.
- `shop_w_taste` поднят с 12 до 28 (стартовые веса плана: группа 8 + атомик 20). Иначе при клипе
  ±1 и доверии T(n) не выполнялась приёмка «6 сердец в категории перевешивают скидку −30 %»:
  максимум был 5,4 против 12. На проде ничего не меняется, пока выключен `SHOP_FEED_ENABLED`.
- Колонка `lane` (ADULT / KIDS_DAROM / KIDS_SHOP, выбирается по вещи) заведена сразу, по K-LEAK.
  Детская лента Shop читает KIDS_SHOP, основная — ADULT.

**SEAS. Сезоны по заходам.** В ключ среза добавлен год захода сезона (`season_year`: зима 2026 —
это 01.12.2026–28.02.2027). До правки было три проблемы:
- первые дни новой зимы затирали прошлогоднюю зимнюю память;
- срез прошедшего сезона подъедался ретеншном сырья примерно до 0,125 своей величины;
- 1 декабря осенний вкус падал скачком до ×0,3.

Теперь так:
- текущий заход и только что закончившийся (ещё `taste_season_freeze_days` = 7 дней)
  пересчитываются целиком: DELETE и INSERT. Срез без сигнала исчезает, так что снятое сердце
  больше не оставляет плюс навсегда;
- закончившийся заход после этого замораживается. Затухание считается от конца захода;
- свой сезон читается с весом 1: и текущий заход, и прошлогодний;
- только что закончившийся заход гаснет до `shop_taste_offseason_w` линейно за
  `shop_taste_season_blend_days` = 30 дней;
- заходы старше прошлогоднего того же сезона удаляются как мёртвые.

Известное ограничение (ревью 25.09). Решение пары ставится в сезон своей последней стадии. Если
заявка ушла в осень, а передача случилась в декабре уже после заморозки осени, осенний срез
сохранит заявку (вес 3), а зимний получит передачу (вес 6): пара посчитана дважды. Таких пар
единицы, а в user_feature_taste (Ф2) срезы переходят на подложку с водяным знаком, так что
отдельно это не чиним.

Повторный скип в Shop обновляет `created_at`. Миграция `a2cff75a5b55` сносит обе таблицы вкуса,
потому что это производные агрегаты: первая же ночь собирает их заново. Сбор включён 28.08, так
что память прошлого захода на момент миграции — последние дни лета.

**Порядок выката (ревью 25.09).** Backend и worker в Coolify — разные ресурсы, а миграция едет с
backend. Воркер на старом коде против новой схемы в 03:20 упадёт: его апсерт ищет уникальный ключ
(user, category, season), которого больше нет, и пишет срез без `season_year`. В старом коде ретеншн
стоит после пересчёта, так что в такую ночь не выполнится и он. Поэтому worker выкатывается тем же
заходом, что и backend, до 03:20. До первой ночи лента Shop идёт без вкуса (таблицы пусты); если
`SHOP_FEED_ENABLED` поднимается в день выката, `recompute_taste_profiles` стоит разово запустить
руками сразу после деплоя воркера.

**Миграция не аддитивная: окно выката и откат (гейт 25.09).** `a2cff75a5b55` меняет PK обеих таблиц
вкуса и добавляет `season_year NOT NULL` без дефолта. Комментарий D-142 в `start-api.sh` («схема-
надмножество рабочая») для неё неверен: старый образ на новой схеме стартует, но его ночной
апсерт падает на ON CONFLICT, и ретеншн (в старом коде он после апсерта) не выполняется. Поэтому:
(1) backend и worker выкатываются в одном окне и не рядом с 03:20 по часам воркера; (2) откат ниже
`60e6fa623779` делается только через `alembic downgrade 43432f3470ca` до отката образов, а не одним
откатом образа. Downgrade очищает таблицы вкуса и удаляет `shop_interactions` — это производные
данные и журнал, которого до волны не было. Процедура — `docs/operations/releasing.md`, раздел
«Неаддитивные миграции». Комментарий в `start-api.sh` поправлен.

**M14, вкусовая часть.** В `shop_swipes_left.filtered` пишется, был ли скип сделан под активным
фильтром ленты. Такой скип идёт во вкус с весом `taste_filtered_skip_w` = 0,5. Ручка
`POST /shop/products/{id}/skip` принимает необязательное тело `{"filtered": true|false}`; голый
POST старых линий OTA по-прежнему валиден и даёт NULL, то есть полный вес. Клиент флаг пока не шлёт:
это делается в ветке мобилки вместе с телом скипа из S-LOG (поле `filtered` там сохранить). В
Даром флага фильтра на свайпе нет, и колода вкус из этой таблицы пока не читает (Ф2).

**Гейт 25.09, класс M-1/D-60: джойн псевдонима с человеком по общим значениям.** Три канала,
найденные на ревью волны:
- `dwell_ms` скипа Shop уходил одним и тем же целым и в `shop_interactions` (с `user_id`), и в
  событие `client:shop_swipe_left` (с `session_id` = `subid`). Мобилка его больше не шлёт, а ingest
  `/analytics/batch` вырезает поле у этого события при любом клиенте (старые линии OTA);
- эфемерный счётчик уходов `feed:shop:out:{uid}` писался без читателя (он нужен только Ф2b), а TTL,
  продлеваемый на каждом уходе, отдавал время ухода до миллисекунды. Запись выключена флагом
  `SHOP_OUT_COUNTER_ENABLED` (по умолчанию false), срок жизни теперь по сетке окна (EXPIREAT, 30–60
  мин), ключ снимается при удалении аккаунта. Из pd-consent и privacy счётчик убран: включать
  только вместе с возвращённым текстом через legal-гейт, и в тексте учесть AOF Valkey;
- лимитер `rl:shop:*:{uid}` и `rl:analytics:{uid}` был скользящим окном: ZSET с временем каждого
  действия до микросекунды. Рядом с `shop_out_clicks.created_at` (subid) и
  `analytics_events.created_at` (session_id) он давал пару псевдоним → человек за последние сутки,
  а по AOF и глубже. Теперь это фиксированные окна (`ratelimit.enforce_fixed`): в Valkey только
  счётчик под ключом `{key}:{номер окна}` со сроком до границы окна. Цена — до 2× лимита на стыке
  окон, для анти-DoS потолка это допустимо.

Остаточный риск. Счётчик фиксированного окна всё ещё говорит «у этого человека в эту минуту был
уход» (ключ `rl:shop:out:min:{uid}:{номер минуты}` существует 60 с после минуты действия). В
живом Valkey это минута, а не микросекунда, и при нескольких уходах в минуту по разным людям пару
не восстановить. AOF хранит историю команд `INCR` до плановой перезаписи, и их порядок сопоставим
с порядком строк `shop_out_clicks`. Снимается только агрегированием на стороне кэша или отказом
от поминутного окна для ухода. Остальные скользящие окна под `user_id` (заявки, свайпы Даром)
оставлены: серверные события с `session_id` у заявок и чата и без лимитера сопоставимы по времени
со строками `deals` / `chat_messages` в той же базе. Это общий предел псевдонима аналитики
(`session_id` не секрет от читателя базы), а не канал `subid` к партнёрской сети, который и
закрывает D-60.


## D-153 — Живой профиль ленты, внимание в награде, серверный лог выдачи (2026-09-25)

**Статус:** `decided`, волна C плана ленты, пакет C1 «движок живого профиля»
([feed-algorithm-plan-2026-09-25.md](feed-algorithm-plan-2026-09-25.md): Ф2 «подложка» и
«двухшкальная свёртка», «внимание юзера в награде», из Ф1 — серверный лог выдачи и холдаут).
Гейты PM, BA, legal, ux, license — approve-with-changes 25.09. Перед выкатом:
`./scripts/preflight.sh --backend` (владелец), tester и security-reviewer.

**Что построено.** `services/feed_profile.py`: на каждый запрос страницы — живой профиль линии
(ADULT / KIDS_DAROM / KIDS_SHOP по вещи) = ночная подложка `user_feature_taste` с затуханием +
дельта решений после её водяного знака + эфемерные уходы в магазин + сессионный остаток (λ 0,75).
Решение пары — максимальная стадия, «наблюдалось/ожидалось» с базой источника r_u и COEC,
иерархия группа → атомик → атрибуты (Ф4), T(n), итог 40·tanh(x/40), Thompson по атомику с
потолком 0,25·w. Ожидание в подложке хранится БЕЗ базы r_u (база умножается при чтении из живых
сумм), поэтому ночной пересчёт посреди сессии профиль не меняет (тест (3)). Ночь
(`recompute_feature_taste`, в той же джобе 03:20) — инкрементально по людям с событиями после
прошлого водяного знака, по понедельникам полностью. Скор наружу не отдаётся, ничего не
скрывается — профиль только переставляет (§12.6).

**Внимание.** a = 0,4·перцентиль dwell (её собственное распределение в линии: последние 200
решений, до 30 — линейно с популяцией, клип 20 с) + 0,25·[фото ≥ 2] + 0,2·[зум] + 0,15·[второй
экран]; зум и второй экран при dwell < 200 / 400 мс не считаются (тап-бот). Быстрый скип —
конъюнкция a < 0,2 И dwell < 1,2 с, вес ×1,5; остальной скип y = 0,25·a; позитив ×(1 + 0,3·a).
Усталость — через ту же COEC-кривую в ожидании. Новое поле `info_opened` (второй экран) в теле
свайпа Даром и решений Shop, необязательное.

**Флаги по умолчанию (решение владельца 25.09).** Даром живой — выключено: `FEED_PROFILE_V2=off`,
`FEED_ATTENTION=false`. Shop выкатывается уже с новым алгоритмом и закрыт `SHOP_FEED_ENABLED`:
`SHOP_PROFILE_V2=on`, `SHOP_ATTENTION=true`, `SHOP_OUT_COUNTER_ENABLED=true` (у счётчика теперь
есть читатель). `FEED_HOLDOUT_PCT=0` — маршрутизация плеча по hash(uid) построена, эксперимент
стартует в волне B. `FEED_ATTR_FEATURES=false` до Ф3/Ф4.

**Гейт выката (проверяемый, а не по памяти).** Ни один из флагов ниже не переводится в состояние,
влияющее хотя бы на часть трафика (holdout-сплит или on), пока в `/legal/` не опубликованы
обновлённые тексты:
- `FEED_PROFILE_V2` shadow → holdout/on и `FEED_ATTENTION=true` — Цель 13 «Персонализация ленты
  Даром» в pd-consent.md и переписанный §2.1 recsys.md (сессионный отклик — свёртка того же
  журнала; часть пользователей может видеть базовый вариант, доля по флагу); плюс офлайн-ΔAUC на
  прод-журнале и починка часов dwell (I1) — до внимания;
- подъём `SHOP_FEED_ENABLED` с новыми дефолтами — дополнение Цели 12 категорией «открытие
  описания» (info_opened), возвращённый в pd-consent/privacy текст про эфемерный счётчик уходов
  (с учётом AOF Valkey, см. D-152) и §2.2 recsys.md про живой профиль Shop.

**Серверный лог выдачи.** Отдача страницы пишет в Valkey `feed:log:meta:{uid}:{поток}` (TTL 2 ч):
номер страницы, позиция, ε, пропенсити, плечо, формула. Решение читает свою карточку и пишет в
строку журнала `page_seq`, `explore_propensity`, `lane`, `variant`, `policy_version`,
`client_version` (по последнему устройству), `cold_start_variant`; у Shop ещё `deck_position`
(сквозной номер среди отданного; у Даром остаётся LPOS в колоде). В `analytics_events` ничего из
этого не пишется. Все технические поля NULL-яются через 14 дней вместе с позицией
(`POSITION_COLUMNS` на моделях); `lane` журнала Shop — ключ линии профиля, живёт со строкой 90
дней.

**Порядок выката.** Миграция `c70f5045ac00` аддитивная (новая таблица и nullable-колонки), синхронный
выкат backend + worker не нужен: сначала миграция, потом оба ресурса в любом порядке. После
первой ночи с новым кодом подложка строится полностью (знака прошлого прогона нет).

**Ревью 25.09 (правки к пакету C1).**
- Сторно пары (вес 2, исход 0) — только отказ получательницы ПОСЛЕ AGREED, как в ночной лесенке
  H5. Отзыв заявки на REQUESTED (и «Отменить» на корешке, D-133) не метка: пара остаётся на
  стадии заявки. До правки отмена опечатки на корешке становилась сильным минусом категории.
- Решение пары идёт в профиль только своей линии и в живой дельте (по последнему снимку пары, как у
  ночи): категорию вещи могут сменить между свайпом и заявкой (D-107).
- Пока подложки нет (первый день после выката, новичок), личная норма dwell считается по
  загруженной истории линии, а не берётся чистой популяцией.
- Пропенсити ε в логе Shop — n_pins / размер пула ε-выборки (`_explore_rows`, окно по тому же
  запросу), а не пула ранжированной страницы; окно `count() over()` убрано из запроса страницы.
- Кэш подложки в процессе — до 2 000 человек (было 20 000: сотни строк на активную юзерку
  давали гигабайтный потолок на воркер).
- Норма dwell линии ADULT общая для Даром и Shop (обе поверхности пишут в одну линию профиля);
  разнести по поверхностям — вопрос калибровки Ф7.

**Пакет C3 «Shop читает живой профиль» (Ф2b, 25.09).**
- Скор страницы Shop при `SHOP_PROFILE_V2=on` (и мастер-флаге, и не холдауте) = скидка + свежесть
  + персональная часть живого профиля линии позиции (основная → ADULT, детская → KIDS_SHOP) +
  слагаемые `shop_profile` (размер, коридор цены, цвет гардероба, комплементарность, город).
  Вкус волны A (`user_category_taste`, `user_store_taste`) в этом режиме в скор не входит: атомик,
  группа и магазин уже в профиле, дважды их считать — двойной вес. `off`, `shadow`, холдаут `v1`
  и выключенный мастер-флаг — прежняя формула волны A, в логе выдачи `shop-v1`.
- Персональная часть считается в SQL теми же числами, что `feed_profile.score_many` (тест на
  совпадение по каждому товару): словари «значение → вклад» параметрами jsonb (атомик вместе с
  группой и Thompson, магазин, цвет по словарю семей), ценовая полоса — CASE по `price`. Джойн с
  таблицами из массивов отвергнут: без статистики планировщик уходил во вложенные циклы
  (+80 мс на каталоге 10 тыс.).
- Страница N+1 собирается с профилем на момент запроса — учится на свайпах страницы N без ночи
  (приёмка: сердца в X → доля X ×1,5 и выше). Keyset-фолбэк (Valkey лёг): профиль заморожен на
  якорь курсора (события до него, сид Thompson на сессию) — скор одинаков на всех страницах.
- Сессионный буст Shop удалён: сердце и скип товара больше не пишут `feed:sess:{uid}`,
  `shop_w_sess` снят с конфига. `feed:sess` и `session_bump_*` у колоды Даром остаются до её
  пересортировки (пакет C2).
- ε на КАЖДОЙ странице режима множества (L12), в фолбэке — только на первой (исключать
  подмешанное keyset умеет лишь списком id в курсоре). Выбор равномерен по магазинам: случайный
  магазин, затем случайный его товар; пропенсити у каждого подмешанного своя, 1/S·1/N_s
  (`feed_log.record_page(explore_propensity_by_id=…)`).
- Страница Shop режется сервером до `SHOP_LIVE_PAGE_SIZE=10`: клиент Shop заканчивает ленту только
  по `next_cursor = null`, старые линии, просящие 20, листают дальше.
- §2.2 recsys.md поправлен под это поведение (профиль уточняется на каждой странице, ε на каждой
  странице равномерно по магазинам). Внимание (dwell, фото, зум, второй экран) в §2.2/§3 не
  названо — это текст пакета legal (Цель 12 + recsys §3) до подъёма `SHOP_FEED_ENABLED`.
- Замер на ноутбуке разработчика (каталог 10 тыс., 400 решений, прогоны вперемешку): прибавка
  страницы p50 ≈ +15 мс, из них SQL +4–5 мс, сборка живого профиля ≈ 8–11 мс (движок C1: сборка
  UNION-запроса SQLAlchemy ~1,5 мс, чтение и свёртка). p95 на загруженной машине шумный (+39 мс),
  бюджет плана 15 мс p95 этим замером НЕ подтверждён; перед подъёмом Shop — замер на стенде.
- Ревью C3 (25.09): (1) замороженный профиль keyset-фолбэка считается на ДЕФОЛТНЫХ нормах, а не
  на 5-минутном кэше процесса — иначе страницы одной сессии в разных процессах или по разные
  стороны TTL получали разные r_pop/dwell/COEC, скор плыл и граница курсора теряла карточки
  (тест `test_frozen_profile_does_not_depend_on_the_process_norms_cache`); заодно фолбэк не ждёт
  таймаута лежащего Valkey. (2) ε-выборка равномерно по магазинам — `GROUP BY` магазинов пула +
  случайный магазин в Python + `ORDER BY random() LIMIT 1` в нём вместо окна по всему пулу:
  окно сортировало каталог целиком на КАЖДОЙ странице (~15 мс на 40 тыс. против ~8 мс).
  (3) Страница 10 и в shadow/холдауте проверена тестом (условие BA).
- Остаётся за мобильным пакетом (условие ux MUST-FIX): «ещё грузится» против «лента кончилась»
  в `ShopSwipeDeck`/`SwipeDeck` при странице 10 и PREFETCH_AT=3.

**Пакет C4 «Признаки вещей Даром в `item_features` и ось `kids_gender` в модерации» (Ф3, 25.09).**
План ленты 25.09, Ф3 (волна C, пакет C4). Ранжирование пока признаки НЕ читает (это Ф4/Ф6),
здесь только данные.

- **Одна точка записи.** `services/item_features.write_item_features` пересчитывает строку из
  итоговой `moderation_meta` (`visual_attrs` §12.2 + `kids_gender`) и `items.size`. Зовут её три
  писателя вердикта в `moderation_service` (`_apply_verdict`, быстрый текстовый проход, ручное
  одобрение) в той же транзакции, что мету, и `backfill_neuro` (фаза 1 и бесплатная фаза 5 —
  синхронизация, `--resync-features` пересчитывает всё). Категория и группа в таблицу не
  копируются (D-107: категорию ACTIVE-вещи можно менять) — джойн.
- **Мусор и уверенность.** Значение вне словаря → NULL только по своей оси; стиль-теги ≤ 2 без
  повторов; уверенность — только JSON-число, зажатое в 0..1 (строка «0.8» и `true` не числа).
  Строки с уверенностью < 0,5 или без неё хранятся с `low_confidence = true` (чтобы мерить,
  как часто модель себе не верит), в ранжирование не идут. Цвет наследует оценку блока, если
  своей нет. Порог впечатан в строку, поэтому это константа контракта, а не env-ручка.
- **Миграция `76484a1dc387` аддитивная** (новая таблица + nullable `item_interactions.color_family`):
  синхронный выкат backend+worker не нужен. Бэкфилл тем же правилом в SQL (тест держит SQL и Python
  в согласии построчно), сверка независимыми запросами валит миграцию при расхождении, покрытие
  «ACTIVE взрослая одежда с цветом ≥ 0,5» пишется в лог, ниже 95% — предупреждение и команда добора.
  ALTER `item_interactions` стоит последним шагом, чтобы не держать лок таблицы свайпов на время
  бэкфилла. Обратный порядок выката (воркер на новом коде раньше, чем API накатил миграцию: миграции
  катит только `start-api.sh`) закрыт в писателе: запись признаков идёт в savepoint и переживает
  ровно «таблицы нет» (42P01) — вердикт записывается, пропуски добирает бесплатная фаза 5.
- **Пол вещи — по текущей категории.** `kids_gender` попадает в строку только у детской одежды и
  обуви по ТЕКУЩЕМУ атомику: ключ в мете переживает проходы, и без этой проверки пол детского
  платья, перенесённого правкой во взрослые «Платья», утёк бы во взрослую линию (ревью пакета).
- **backfill_neuro** пишет мету и признаки под локом строки (фаза 1 — `FOR UPDATE`, фаза 5 — пачками
  по 500 с `SKIP LOCKED`): иначе вердикт, закоммиченный между чтением и записью, затирался бы
  старой метой.
- **`item_interactions.color_family`** — снимок семьи цвета (16 семей `_COLORS_PRIMARY`) на момент
  решения, только уверенный цвет; неуверенный — NULL. Атрибут вещи, не человека; 90 дней со строкой.
- **`kids_gender` (GIRL/BOY/UNISEX/UNCLEAR)** за флагом `MODERATION_KIDS_GENDER` (по умолчанию
  выключен). Спрашивается только у детской одежды и обуви (6 атомиков KIDS без игрушек, книг и
  аксессуаров) вариантом взрослого промпта с довеском в конце; взрослый промпт, схема и тул для
  всего остального потока байт в байт прежние (тест). Ось про вещь, а не ребёнка: ребёнок в кадре не
  признак, по одному цвету не решаем. Ключ `kids_gender` в мете стоит только когда ось спрашивали.
  До включения: vision-регресс `backend/scripts/vision_regress.py` (сухой режим на моках по
  умолчанию, `--live` платный, запускает владелец) на 50–100 фото без деградации вердикта, цены и
  состояния и с заполнением ≥ 80%, плюс гейты PM/BA/legal. Использование пола в скоре (Ф6) —
  отдельный legal-гейт, этот флаг его не покрывает.

## D-154 — Колода Даром учится на каждом курсоре, страница 10 (2026-09-25)

**Статус:** `decided`, волна C плана ленты, пакет C2 (план, Ф2 «Пересортировка хвоста колоды
Даром на каждом курсоре» и Даром-часть «Страница 10»). Строится поверх движка D-153. Перед
выкатом: `./scripts/preflight.sh --backend` (владелец), tester и security-reviewer.

**Что построено (`services/feed_deck.py`).**
- Колода по линии: `feed:deck:{uid}:{darom|kids}` и так же ε-набор, `built_at`, подпись скоупа,
  лок, tmp. Детский режим учится в KIDS_DAROM, взрослый — в ADULT, колоды друг друга не
  затирают. Старые ключи `feed:deck:{uid}` доживают TTL 30 мин: на деплое у всех одна
  пересборка, это принято планом. `swipe_deck_marks` ищет колоду по линии вещи, потом по второй.
- Политика запроса (`deck_policy`): холдаут (v1) и все при `FEED_PROFILE_V2≠on` — формула v1
  (`deck_score_v1` = intrinsic + 12·аффинность группы, без сессионного буста §12.4). v2 —
  intrinsic + 40·tanh(x/40) из `feed_profile.score_many`: сборка, вливание, пересортировка.
- Сборка v2: квоты окна (в любых 10 подряд ≤ 3 одного атомика, ≤ 4 одного цвета — цвет
  подключится в Ф4), у новичка (< 10 решений) первая страница — ≥ 8 разных атомиков, дальше MMR
  со штрафом 20 за повтор атомика (штраф больше разброса Thompson ±5 — бедный пул даёт ровную
  страницу, а не перекос в «везучий» атомик). Пул больше кэпа 300 → срез до 100 вещей атомиков,
  которые профиль ставит в плюс (кэп по intrinsic не меняется, срез только добавляет).
- На каждом запросе по курсору под локом линии (ждём до 100 мс; не взяли — страница без
  вливания и пересортировки, строка `feed-deck lock: … deck_merge_lock_wait=100 taken=0`):
  вливание новых вещей + пересортировка всего непоказанного хвоста по живому профилю на этот
  момент (окно 40 с квотами, ε-пины на своих абсолютных позициях). Запись — одним Lua-скриптом
  «CAS по built_at и длине колоды»: пересборка второго устройства между чтением и записью не
  затирается (`cas=conflict`, курсор ищется в новой колоде).
- Лог `feed-deck rerank: user lane mode(on|shadow) tail kendall_tau top10_changed staleness
  rank_ms ms lock_wait_ms seed`. staleness — решений журнала этой линии с прошлого ранжирования
  (прошлой страницы). seed — сид Thompson, выборка восстанавливается офлайн.
- Кэш процесса «id → intrinsic, группа, атомик» (TTL 60 с): соседние страницы делят хвост, запроса
  за признаками на странице обычно нет. Статус вещи кэш не решает — его проверяет гидрация.
- Сессионный буст §12.4 из Даром-пути снят (свайпы, заявка, чтение в колоде): сессию учит
  сессионный остаток живого профиля по журналу. Писатель ленты магазинов и сам hash остаются до
  пакета C3. Удаление аккаунта сносит колоды обеих линий, отданное и кэш аффинности сразу.

**Страница 10.** `GET /items/feed` режет `limit` до `FEED_LIVE_PAGE_SIZE=10` (0 — без обрезки),
и в колоде, и в legacy. Проверено по мобилке: все линии 0.1.x считают ленту законченной только
на пустой странице (`exhausted = more.length === 0` в FeedScreen с июня, до сборки 0.1.0).
Догрузка на старых линиях — как и раньше при 5 оставшихся, окно, в котором быстрая юзерка может
обогнать сеть, не меняется (меняется только частота запросов). PREFETCH_AT=3 и честное «грузится»
вместо «ты всё посмотрела» (MUST-FIX ux-гейта) — мобильная часть, в этот пакет не входит.

**Флаги по умолчанию.** `FEED_PROFILE_V2=off` (из C1), `FEED_RERANK_ON_PAGE=false`: Даром живой,
владелец включает env. Пересортировка работает при `FEED_PROFILE_V2=on` (выдача) или `shadow`
(только строка лога, выдача не меняется), и никогда у холдаута. Остальные ручки:
`FEED_RERANK_WINDOW=40`, `FEED_QUOTA_BLOCK=10`, `FEED_QUOTA_ATOM=3`, `FEED_QUOTA_COLOR=4`,
`FEED_COLD_DISTINCT_ATOMS=8`, `FEED_COLD_MMR_PENALTY=20`, `FEED_DECK_PROFILE_SLICE=100`,
`FEED_DECK_LOCK_WAIT_MS=100`. Гейт выката из D-153 (Цель 13, recsys.md §2.1 до влияния на трафик)
действует и здесь: `FEED_RERANK_ON_PAGE` без `FEED_PROFILE_V2=on` выдачу не меняет.

**Квота в бедном пуле.** Когда квоту не выполнить (в районе два атомика), ячейка не пустеет: при
нарушении у всех идёт лучшая вещь, а пока хоть одна вещь квоту держит — встаёт она. Поэтому
отвергнутый атомик сохраняет до 3 показов из 10 («не скрывать — сортировать»), тест эффекта (2):
доля платьев 0,5 → 0,3 после пяти скипов.

**Замеры (локально, одна машина).** Микробенчмарк персональная часть + сортировка + квоты на
хвосте 300 — ≈ 0,9 мс. Страница по курсору последовательно: медиана +5 мс, p95 +6,7 мс
(живой профиль ≈ 3,8 мс — движок C1, пересортировка с CAS ≈ 1,8 мс). Нагрузочный тест (20
одновременных юзеров в одной локации, `FEED_BENCH=1`) в тестовом харнессе шумит: клиент,
свайпы и сервер делят один event loop, прогоны дают прибавку p95 от −1 до +42 мс. Честный
замер прибавки p95 — на стенде с отдельным uvicorn, до перевода флага в on.

**Порядок выката.** Миграций нет. Backend и worker в любом порядке (воркер колоду не трогает).

**Ревью пакета (25.09).**
- Боевой путь по умолчанию (v1, флаги Ф2 выключены) снова не читает колоду целиком на каждой
  странице: без свежих вещей и без пересортировки граница страницы — GET метки, запрос свежих,
  EXISTS и SET метки, как до волны C. LRANGE всей колоды — только когда есть что вливать или
  включена пересортировка.
- Сбой движка живого профиля (`live_profile`) больше не роняет ленту 500-й: страница уходит по
  v1 без пересортировки, и лог выдачи пишет `darom-v1` — строки решений не числятся за формулой,
  которая страницу не собирала.
- Shadow-сборка legacy-ветки (`FEED_DECK_SHADOW`) пишет колоду своей линии (детский режим —
  детскую), а не всегда взрослую.
- Добавлены тесты: CAS отклоняет запись, если колоду укоротил LREM мимо лока (вынутая карточка
  не воскресает); обрезка страницы до 10 у холдаута; сбой профиля → v1 и метка v1; граница
  страницы v1 без свежих вещей колоду не трогает и сдвигает метку.

## D-155 — Фото товаров партнёрских фидов в Anthropic: основание и границы (2026-09-25)

**Статус:** `decided` по коду, `pending` по проверке условий сетей (п. «Проверка программ» ниже,
за владельцем). Волна C плана ленты
([feed-algorithm-plan-2026-09-25.md](feed-algorithm-plan-2026-09-25.md), Ф3 «Shop: запрос
атрибутов a{pid}»). Гейт license-engineer 25.09 — approve-with-changes, условия 1–10 ниже; гейт
legal 25.09 — фото товаров не ПД, это вопрос лицензий, а не 152-ФЗ. Связано: D-0.46 (порядок кадров
и рамка), D-0.47 (кроп в шкаф, пэкшот, примерка), D-0.44 (Zarina), D-05 (зарубежный провайдер).

**Три вида запросов в одной партии `shop_frames` (Message Batches, `services/shop_frames.py`).**

| Вид | С какого дня | Что уходит | Зачем |
| --- | --- | --- | --- |
| `p{id}` — порядок кадров | 22.09 (D-0.46) | название, ключ категории, имя магазина, до 8 кадров + «вид на карточке» | какой кадр первым в ленте |
| `b{id}` — рамка вещи | 23.09 (D-0.46) | название, ключ категории, размер кадра, один кадр | кадр для шкафа |
| `a{id}` — атрибуты | 25.09, волна C | название, ключ категории, один кадр своего цвета | цвет, принт, силуэт, стиль, тепло, пол детской вещи для ленты |

**Что уходит и что не уходит (факт реализации, license п. 1, legal п. 4).** Кадр — наш JPEG,
пережатый Pillow до `SHOP_FRAMES_IMAGE_WIDTH`, без EXIF/XMP, в base64 (`prepare_image`). В
атрибутный запрос (`build_attr_request`, `attr_user_text`) уходят ТОЛЬКО название товара (ссылки
из него вырезаются), `category_key` и один кадр; имени магазина нет. Не уходят: URL кадра и
партнёрская ссылка (ни `erid`, ни `subid`), id магазина, `user_id` и любые поведенческие данные
людей (сердца, показы, уходы, популярность), `metadata.user_id`. Единственный идентификатор —
`custom_id`. Держится тестами `tests/test_shop_attrs.py::test_attr_request_carries_only_title_
category_and_one_frame` и `::test_rank_and_box_requests_carry_no_links` (то же для p и b).

**Схема ответа описывает только вещь (license п. 2).** `ATTR_TOOL` — оси нейромодерации Даром
(`moderation.attr_props_anthropic`, один словарь на три ленты) + `color_confidence`, `warmth`,
`kids_gender`; только enum'ы и числа, свободного текста нет, полей о человеке на фото нет
(`::test_attr_tool_describes_only_the_item`). `kids_gender` — «на кого рассчитана ВЕЩЬ» по крою,
цвету и названию; если на пол указывает только ребёнок-модель — `UNCLEAR`; у взрослых категорий
код его выбрасывает. `note` рамки по-прежнему не сохраняется.

**Охват и выключатели (license п. 3).** Все три отбора (`pick_candidates`, `pick_box_candidates`,
`pick_attr_candidates`) исключают коннекторы из `SHOP_DISABLED_CONNECTORS` (строка магазина могла
остаться `enabled`) и магазины с `shop_stores.ai_processing_disabled`. Атрибуты дополнительно
выключаются по магазину (`SHOP_ATTRS_DISABLED_STORES`) и целиком (`SHOP_ATTRS_ENABLED`, по
умолчанию off с гейта 25.09 — см. D-156) и отправляются только при бюджете CRM > 0; бюджет 0
останавливает все три вида.
Очередь атрибутов: SELA, Love Republic, Ostin, потом остальные (`SHOP_ATTRS_STORE_PRIORITY`);
Zarina в первую волну не входит, пока действует D-0.44.

**Основание.** Фото получены по лицензии вебмастера на показ материалов рекламодателя ради
продвижения его программы. Порядок кадров, рамка и атрибуты служат только показу и ранжированию
товаров того же магазина в SWAP — той же цели. Anthropic — обработчик по Commercial Terms: не
обучается на входах, выходы принадлежат нам, хранение до 30 дней, результаты Batch до 29 дней, а
собранная партия удаляется сразу (`BatchesClient.delete` в `collect_batches`, license п. 5;
неудача удаления — только warning). Атрибуты — факты о товаре (цвет, принт, силуэт), авторским
правом не охраняются (ст. 1259 п. 5 ГК). Картинка не меняется, только пережимается, как для превью.
Фото моделей, в том числе детей, не биометрические ПД (ст. 11 152-ФЗ): по ним не устанавливают
личность; модели позировали за плату (ст. 152.1 п. 1 пп. 3 ГК).

**Границы использования (license п. 7).** Фото мерчантов и ответы Sonnet по ним не идут в обучение
или дообучение любых моделей и не собираются в датасет. За периметр SWAP не уходят: не передаются
в Admitad, GdeSlon, `subid` или аналитику. Используются только для показа и ранжирования товаров
этого же магазина внутри SWAP и как признак вещи во вкусе пользовательницы. Кроп пикселей для
ленты запрещён (D-0.46).

**Процедура остановки по претензии (license п. 4), срок — сутки.**
`python -m app.scripts.shop_features purge-store <connector_key>` (`shop_features.
purge_store_derived`): стирает `frame_analysis` (порядок, флаги, рамки), Sonnet-часть
`shop_product_features` (строки остаются на фиде), убирает магазин из происхождения записей кэша
`shop_attr_cache` и удаляет записи без других магазинов, ставит `ai_processing_disabled` — ни один
из трёх видов запросов этот магазин больше не берёт. Партия, отправленная до сноса и собранная
после, данные этого магазина обратно не пишет (`collect_batches` отбрасывает его строки как
`discarded`, токены идут в расход). Снять флаг — только SQL руками. Кэш хранит `store_ids` всех
магазинов, откуда пришла картинка; записи, на которые 30 дней (`SHOP_ATTR_CACHE_TTL_DAYS`) не
ссылается ни одна ACTIVE/SOLD_OUT позиция, удаляются в проходе уборки сирот S3
(`shop_media_orphans_sweep`); срок считается с последнего прохода, заставшего ссылку.
Снимки уже заведённых в шкаф вещей (D-0.47) снос не трогает: это вещи пользовательниц; при
претензии решает владелец.

**Shop не зависит от Anthropic (license п. 6).** Запасной путь цвета из слова фида
(`SHOP_COLOR_FEED_FALLBACK`, on) остаётся включённым и после покрытия Sonnet > 90 %; без атрибутов
и без цвета лента ранжирует без цветового слагаемого и не теряет карточек
(`::test_feed_ranks_without_any_colour_and_loses_nothing`).

**Проверка программ (license п. 8) — за владельцем, до разового бэкфилла ($50–65).** Пилот на
≤ 200 позиций допустим раньше. В кабинете Admitad — оферта вебмастера и правила каждой программы,
в кабинете GdeSlon — оферта ООО «Рафинад» к возврату Zarina. Искать: (a) запрет изменять или
перерабатывать материалы; (b) запрет передавать материалы третьим лицам, автоматической обработки
или ИИ; (c) обязанность удалить материалы при отключении. Нашёлся запрет — у магазина выключаются
a/p/b и выполняется `purge-store`. Это же закрывает SHOULD п. 6 юр-гейта 03-legal-gate.md от 18.09.

| Программа | Дата проверки | Пункт | Вывод |
| --- | --- | --- | --- |
| Admitad, оферта вебмастера | — | — | не проверено |
| Finn Flare | — | — | не проверено |
| O'STIN | — | — | не проверено |
| Love Republic | — | — | не проверено |
| Спортмастер | — | — | не проверено |
| SELA | — | — | не проверено |
| The Cultt | — | — | не проверено |
| GdeSlon / ООО «Рафинад» (Zarina) | — | — | не проверено, Zarina вне волны (D-0.44) |

**Остаточный риск D-0.47 (license п. 10), не расширяется.** Кроп кадра в шкаф по рамке, пэкшот и
примерка fashn по фото мерчанта — уже переработка (ст. 1270 п. 2 пп. 9 ГК) через второго
зарубежного провайдера. Эти картинки видит только их владелица; в рекламные креативы, лендинг,
деки и публичные образы они не попадают. Вопрос (a) выше владелец задаёт и про это. Волну C не
блокирует.

**Оценка риска.** p/b/a — низкий; производные картинки D-0.47 — низкий-средний, вне волны C.
Новой трансграничной передачи ПД нет (фото товаров — не ПД), уведомление РКН не нужно (legal
25.09). Принятие владельцем — по его позиции «риск принимаю с документированием»; строка
подтверждения: *(владелец, дата)*.

**Пилот 25.09 (98 позиций дев-каталога, только чтение базы, партия удалена у Anthropic).**
`scripts/shop_frames_pilot.py --attrs 100`; выборка по четвертям: склейки Ostin, модельные кадры
(по разбору кадров), магазины без цвета в фиде (SELA, Love Republic), прочие. Ответ с цветом у
98 из 98. Сверка с фидом (диагностика): 61 точно + 2 соседние семьи из 70 сравнимых (склейки
Ostin 22/25, модельные 19/21, прочие 22/24). Из 7 расхождений глазами: Sonnet прав или спорно
в 5 (пальто бордо — RED против «plum» фида, сумка бежевая против «серый» фида, футболка синяя
против «голубой»), ошибся в 2 (тёмно-синий джемпер → BLACK, голубой козырёк → WHITE с
LIGHT_BLUE вторым) — оценка точности семьи ≈ 97 %. Слепая разметка 20 кадров до ответа (по 5 из
каждой группы) — 20 из 20 в допустимых семьях, 18 из 20 с первым выбором. Пол вещи у всех 37
детских позиций, по названию («для мальчиков»). Расход $0,26 ($0,0027 за позицию), кэш промпта
сработал у 97 из 98 (242 тыс. токенов чтения, 5 тыс. записи); оценка `estimate_attr_usd`
поднята по этому usage до верхней без кэша (≈ $0,005). Приёмка плана — 200 позиций с ручной
разметкой 100–150; этот пилот её не заменяет, а подтверждает, что пора.

**Реализация и выкат.** Миграция `1cd84811b91a` аддитивная (`shop_product_features`,
`shop_attr_cache`, `shop_stores.ai_processing_disabled`), порядок выката backend/worker любой.
Признаки фида кладёт ночное снятие (или сразу `python -m app.scripts.shop_features
backfill-feed`); доля каталога с цветом — `… coverage`. Атрибуты Sonnet пойдут только когда
владелец поставит бюджет в CRM > 0 И запишет вывод проверки программ выше (license п. 8, legal
п. 7). С гейта 25.09 env-дефолт `SHOP_ATTRS_ENABLED=false`, так что ручного выключения больше не
нужно: после sign-off владелец ставит `SHOP_ATTRS_ENABLED=true` у ресурса worker.

## D-156 — Волна C плана ленты: состав, флаги, порядок выката (2026-09-25)

**Статус:** `decided`, собрано в ветке `feed-v2c` (слияние пакетов C1–C6), не выкачено. Перед
выкатом: `./scripts/preflight.sh --backend` и `--ota` (владелец), tester и security-reviewer.
Подробности по пакетам: D-153 (движок C1, Shop C3, признаки Даром C4), D-154 (колода Даром C2),
D-155 (фото фидов в Anthropic, атрибуты Shop C5). План:
[feed-algorithm-plan-2026-09-25.md](feed-algorithm-plan-2026-09-25.md), волны A → **C** → D → E → B.

**Что включено.**
- Ф1: серверный лог выдачи (page_seq, deck_position, explore, explore_propensity, lane, variant,
  policy_version, client_version, cold_start_variant) в `item_interactions` и `shop_interactions`;
  маршрутизация холдаута по hash(uid) построена, доля 0 (эксперимент — в волне B, после E).
- Ф2: живой профиль (`feed_profile`) — ночная подложка `user_feature_taste` + свёртка решений после
  её водяного знака + сессионный остаток; внимание (dwell, фото, зум, второй экран) в награде;
  колода Даром переранжирует непоказанный хвост на каждом курсоре (C2); Shop читает живой профиль в
  SQL-странице (C3); страница 10 на сервере (обе ленты), PREFETCH_AT=3 и честный хвост колоды
  («грузится» / «Повторить» / «конец») на мобилке (C6); `info_opened` в теле решений.
- Ф3: `item_features` Даром из нейромодерации + снимок `item_interactions.color_family` (C4); ось
  `kids_gender` в модерации за флагом; атрибуты Shop запросом `a{pid}` в партии `shop_frames`
  (Sonnet, та же партия, что порядок кадров и рамка) + `shop_product_features` с запасным путём
  цвета из фида (C5).
- Сессионный буст §12.4 (`feed:sess`) снят с обеих лент: писателей и читателей нет, `FEED_W_SESS` и
  `SHOP_W_SESS` удалены из конфига (env с ними игнорируется), `FEED_SESS_ENABLED` оставлен
  мёртвым до уборки.
- Не входит (следующие волны): Ф4 — цвет и атрибуты в скоре (`FEED_ATTR_FEATURES=false`, сценарий
  (1) в `test_feed_learning_effect.py` — strict xfail с причиной «Ф4»); Ф5 (intrinsic Shop); Ф6
  (Kids-признаки, отдельный legal-гейт); измерение (панель CRM, пульс, go/no-go) — после волны E.

**Решения владельца (25.09), зашитые в дефолты.** Лента «как в TikTok»: страница N+1 учится на
странице N, ночь — подложка. Внимание входит в награду. Цвет Даром — из нейромодерации, Shop —
тем же Sonnet, что порядок кадров; фид — запасной путь. Детские линии KIDS_DAROM и KIDS_SHOP
раздельные и изолированы от ADULT. Shop выкатывается сразу с новым алгоритмом: новые флаги Shop
по умолчанию ВКЛЮЧЕНЫ (Shop закрыт `SHOP_FEED_ENABLED`); новые флаги Даром — ВЫКЛЮЧЕНЫ, включает
владелец env. Дефолты открытых вопросов: `shop_action_scale=0,5`, быстрый скип ×1,5, страница 10,
вес цвета 12, персональная часть ±40, подсказки роста в UI нет.

**Флаги и дефолты.**

| Env | Дефолт | Что делает |
| --- | --- | --- |
| `FEED_PROFILE_V2` | `off` | Даром: `off` — формула v1; `shadow` — считает и пишет лог, выдачу не меняет; `on` — живой профиль |
| `FEED_RERANK_ON_PAGE` | `false` | Даром: пересортировка хвоста колоды на каждом курсоре (при v2 on/shadow) |
| `FEED_ATTENTION` | `false` | Даром: внимание в награде |
| `FEED_HOLDOUT_PCT` | `0` | Доля базового плеча (v1) по hash(uid), 0..50, обе ленты |
| `FEED_ATTR_FEATURES` | `false` | Ф4: цвет/атрибуты в скоре (до Ф4 не включать) |
| `FEED_LIVE_PAGE_SIZE` | `10` | Потолок страницы Даром (0 — не резать) |
| `SHOP_PROFILE_V2` | `on` | Shop: живой профиль в SQL-странице |
| `SHOP_ATTENTION` | `true` | Shop: внимание в награде |
| `SHOP_OUT_COUNTER_ENABLED` | `true` | Эфемерный счётчик уходов в магазин (читатель — профиль); legal approve 25.09, тексты внесены (Цель 12, privacy §3.12/§6.7б/§6.8, recsys §2.2/§5/§6) |
| `SHOP_LIVE_PAGE_SIZE` | `10` | Потолок страницы Shop |
| `SHOP_ATTRS_ENABLED` | `false` | Атрибуты Sonnet `a{pid}` (тратит бюджет CRM; включать после sign-off license в D-155) |
| `SHOP_COLOR_FEED_FALLBACK` | `true` | Цвет из слова фида, пока нет Sonnet |
| `MODERATION_KIDS_GENDER` | `false` | Ось пола детской вещи в модерации Даром |
| `FEED_READ_RATE_PER_MIN` / `_PER_DAY` | `120` / `5000` | Анти-DoS-потолок `GET /items/feed` (как у `/shop/feed`) |

Прочие ручки (веса профиля `PROFILE_W_*`, `ATTENTION_*`, квоты колоды `FEED_QUOTA_*`,
`FEED_COLD_*`, `SHOP_ATTRS_*`, `SHOP_COLOR_FEED_*`, `SHOP_ATTR_CACHE_TTL_DAYS`,
`FEED_LOG_META_TTL_SEC` (не больше 7200), `FEED_POLICY_REV`) — калибровка, на проде по умолчанию.

**Условия legal-гейта 25.09 и как они закрыты.**
- Цель 13 «Персонализация ленты «Даром»» в pd-consent.md и privacy.md, Цель 12 дополнена открытием
  описания и служебными полями лога выдачи, recsys.md §2.1/§2.2/§3/§5/§6 — редакция от 26.09
  (свёртка того же журнала, внимание, цвет по источникам, раздельные детские линии, базовый вариант
  с долей 0%). Основание договорное, `consent_version` не поднимается. Тексты едут тем же деплоем,
  что код, и держатся тестом `test_darom_personalisation_is_described_before_live_profile_flags`.
  Чистая правка текста юр-доков сама по себе не требует preflight (HARD RULE #4), но в этой ветке
  она едет вместе с кодом бэка, поэтому preflight обязателен.
- M16 (ретеншн ночной джобы в `finally`, батчи апсерта) починен в волне A (D-152) до записи новых
  полей; ретеншн новых полей идёт через `POSITION_COLUMNS` (14 дней).
- **Чек выката (не по памяти):** `FEED_PROFILE_V2` не переводится из `off`/`shadow`, а
  `FEED_ATTENTION` и `FEED_HOLDOUT_PCT > 0` не включаются, пока этот деплой не выкачен и
  `/legal/pd-consent` не показывает «Цель 13». `SHOP_ATTRS_ENABLED` не включать, пока в D-155 не
  заполнены «Проверка программ» и строка sign-off license-engineer (дефолт уже false).
  `SHOP_OUT_COUNTER_ENABLED` не включать, пока Цель 12 (pd-consent, privacy, recsys) утверждает,
  что отдельного хранилища для уточнения профиля нет: нужна фраза legal про кратковременный
  счётчик переходов без указания товара (до 1 ч). **Условие выполнено:** legal approve 25.09,
  текст про эфемерный счётчик переходов (линия, категория, магазин, семья цвета, без товара,
  30–60 мин, удаление вместе с учётной записью) внесён в pd-consent Цель 12, privacy §3.12,
  §6.7б, §6.8 и recsys §2.2, §5, §6 (редакция от 26.09); дефолт флага — `true`. Замок «флаг
  включён ⇒ текст есть» — `test_out_counter_on_by_default_is_described_in_goal_12`.
- Ф6 (пол и рост ребёнка в скоре) этим гейтом НЕ покрыт.

**Повторный гейт 25.09 (tester + security по ветке) и что исправлено.**
- Shop: скип после экрана товара считался быстрым (×1,5). Описание — отдельный экран, дека на
  паузе, dwell чтения не видит; `info_opened` ставится после 1 с на экране товара. Теперь в Shop
  описание засчитывается без порога dwell, а засчитанные зум или описание снимают «быстрый скип»
  в обеих лентах.
- Цвет Shop в скоре читал слово фида, профиль учился на Sonnet. SQL-слагаемое и
  `feed_profile.shop_features` идут через `shop_features.score_color`: Sonnet вытесняет фид, порог
  доверия 0,5, фид с множителем 0,6 и выключателем. Спит до Ф4 (`FEED_ATTR_FEATURES=false`).
- `SHOP_ATTRS_ENABLED` и `SHOP_OUT_COUNTER_ENABLED` — дефолт false (см. выше); счётчик затем
  включён по умолчанию вместе с текстом Цели 12 (legal approve 25.09).
- Мета лога выдачи: срок от первой страницы (EXPIRE NX), потолок env 7200, полей карточек не
  больше `SHOP_FEED_SERVED_MAX`.
- `GET /items/feed` получил потолок чтения (`FEED_READ_RATE_*`).
- recsys.md §2.2: спор по передаче в оценку интереса не входит (код его исключает), текст больше
  не говорит обратного.
- Бюджет задержки не закрыт кодом: локальный `FEED_BENCH=1 … test_load_20_users_same_location_
  p95_increment` 25.09 — p95 v1 19,5 мс, v2 + пересортировка 40,9 мс (+21 мс при бюджете 10); у
  Shop раньше мерили +39 мс p95 (бюджет 15). Харнесс делит один event loop с клиентами, это не
  стенд, но и подтверждения нет. Поэтому: замер на стенде с отдельным uvicorn до подъёма
  `SHOP_FEED_ENABLED` и до `FEED_PROFILE_V2=on`; если Shop выше бюджета — поднимать его с
  `SHOP_PROFILE_V2=shadow`.

**Открыто на решение (из отчётов пакетов).** `lane` в `shop_interactions` живёт 90 дней (ключ
линии профиля), а legal перечислил lane среди 14-дневных полей — тексты описывают код как есть
(у Даром lane 14 дней, у Shop «раздел ленты» со строкой), нужно подтверждение legal. В Цели 12
кроме `info_opened` названы ценовой диапазон товара и признак «решение под фильтром» — эти поля
пишет код (C1), без них текст был бы неполным. Сессионный остаток не иерархический; магазин и
ценовая полоса — относительно r_u; зум/второй экран засчитываются при dwell=None; быстрый скип
×1,5 в Shop до Цели 13 — калибровка PM/BA. Прибавка p95 страницы (Даром ≤ 10 мс, Shop ≤ 15 мс) не
подтверждена на стенде — замер до `FEED_PROFILE_V2=on` и до подъёма `SHOP_FEED_ENABLED`.

**Порядок выката.** Миграции одной цепочкой `60e6fa623779 → c70f5045ac00 → 76484a1dc387 →
1cd84811b91a`, все аддитивные: backend (катит миграции в `start-api.sh`) и worker — в любом
порядке; воркер раньше миграции пропускает запись `item_features` с warning (добор —
`backfill_neuro`). После деплоя: `python -m app.scripts.backfill_neuro --estimate` (если в логе
воркера было «таблицы ещё нет»), `python -m app.scripts.shop_features backfill-feed` (цвет Shop из
фида сразу). Первая ночь строит подложку полностью. Если Shop включается в тот же день — после
деплоя вручную `recompute_taste_profiles` (миграция вкуса волны A очищает таблицы вкуса). Бюджет
Sonnet — в CRM (`frames_budget_cents`), 0 останавливает все три вида запросов. Мобилка — OTA после
`preflight.sh --ota` и releasing.md; старые линии с новым бэком работают (поле `info_opened`
необязательное, страница 10 не даёт ложного конца ленты).

## D-157 — Скидка магазина вне ленты Shop: ни в скоре, ни в фильтрах (2026-09-25)

**Решение владельца 25.09:** «хочу выкинуть скидку магазина из наших метрик и из фильтров — мы
просто показываем последнюю цену и всё, на скидки нам наплевать».

- **Скор.** Слагаемое скидки (`shop_w_discount = 20`, доля уценки с потолком 50 %) удалено из
  `shop_service._score_expr`. Скор Shop теперь: свежесть + вкус (или живой профиль). Аудит 25.09
  (M8) отмечал, что скидка перевешивала вкус и поднимала распродажи; вопрос закрыт удалением.
- **Фильтр.** «Только → Со скидкой» убран: параметр `discount` у `GET /shop/feed` удалён (старый
  клиент его шлёт — FastAPI игнорирует незнакомый параметр), `ShopFilterOnly.discount` удалён из
  `/shop/filters`, в мобилке — чип, состояние фильтра, полоса активного фильтра, телеметрия
  `client:shop_filter_applied` (поле `discount`).
- **Цена на экране** не меняется: и так только финальная (D-0.25).
- **Данные.** `shop_products.old_price` по-прежнему пишется из фида как есть — ни в скор, ни на
  экран, ни в фильтры не идёт. Чип «Дешевле на N ₽» у сохранённого — это падение цены с момента
  сохранения (`saved_price − price`), к скидке магазина отношения не имеет и остаётся.
- **Env.** `SHOP_W_DISCOUNT` удалён; если задан в Coolify — игнорируется (`extra="ignore"`).
- **План ленты, Ф5.** Пункт «скидка относительно медианы магазина» снят вместе со скидкой.

## D-158 — Волна D плана ленты: задержка, цвет в скоре, мягкая квота Shop, Kids (2026-09-25)

Писалась в основной сессии (владелец 25.09: «через агентов сильно долго»), агентами — только
гейты. Коммиты: b7c2693, d70fd04, 52c779d (D-157), 41b9149, 83fbd6c, 9ee0a5d (тексты), 88cc95d и
e937def (правки гейтов), 9bbb16d.

- **Задержка.** Запрос событий живого профиля собирается один раз на форму (`live_events_query`,
  bindparam), лог пересортировки и Kendall τ — после снятия лока, `staleness` без COUNT в базу,
  подложка без id прогона кэшируется на минуту.
- **Ф4 — цвет и атрибуты в скоре.** Профиль учит основной и второй цвет, принт, стиль и силуэт
  остатком к атомику (цвет Даром — снимок журнала, остальное — `item_features` / ответ Sonnet с
  уверенностью ≥ 0,5); соседние семьи цвета — 0,4 решения. `SHOP_ATTR_FEATURES=true`,
  `FEED_ATTR_FEATURES=false`. Палитра шкафа в Shop — только холодный старт цвета.
- **D-157.** Скидка магазина вне ленты Shop.
- **Ф5 — мягкая квота Shop** (`SHOP_SOFT_QUOTA=true`): без ярусов и оконной функции, штраф 2 за
  повтор магазина, не больше 40 % страницы, свежесть 20.
- **Ф6 — Kids** (`FEED_KIDS_PROFILE=false` до текстов legal, черновик в docs/legal-drafts): пол
  ребёнка и размер, лифт на каждое значение, доля на размер вверх только от лайков; при
  выключенном флаге ночь удаляет детские признаки. Сезон `KIDS_OUTERWEAR` — всегда.
- **Гейты.** tester: approve-with-changes → находки 1–5 исправлены, 6–8 задокументированы;
  security: approve-with-changes → M-1…M-3, L-1, L-3 исправлены; legal: approve (тексты
  recsys/pd-consent/privacy); **задержка** (новый финальный гейт): Даром медиана +8,5 мс (бюджет
  +10), Shop быстрее прежней формулы на 15–31 мс p95. Полный pytest 2649, мобилка 1481.
- **Не сделано в D** (осознанно): события «свои вещи шкафа → цвет» (палитра шкафа — холодный
  старт), размер ребёнка из действий в Shop (у сердца нет размера), интерливинг и калибровка весов
  (волна B после E).

## D-159 — Волна E плана ленты: курсор решения, «Похожие», атрибуты в колоде Даром (2026-09-25)

Писалась в основной сессии, агентами — только гейты. Коммиты: 8fee51f, 1f15b8b, b85c436 и
388f58a (правки гейтов), f887a40 (последний LOW tester'а, быстрый `score_many`).

- **Исправление волны D.** Кандидаты колоды Даром несли только группу и атомик: профиль учил цвет
  (Ф4) и пол/размер детской вещи (Ф6), а сортировка Даром их не видела — D-158 это утверждал
  неверно. Теперь `DeckCandidate.attrs` из `item_features`; `FEED_ATTR_FEATURES` и
  `FEED_KIDS_PROFILE` (true с 1db131e) реально двигают Даром при `FEED_PROFILE_V2=on`.
- **Курсор решения** (`FEED_DECISION_CURSOR`, off): клиент каждые два свайпа шлёт `keep` (две
  карточки на экране), сервер перекладывает колоду «решённое после сборки → keep →
  пересортированное остальное» и отдаёт замену буфера (`X-Feed-Replace`); `X-Feed-Decision`
  говорит, можно ли. Граница — по журналу решений и метке сборки `feed:deck:born`, не по
  позиции (порядок на клиенте может разойтись с колодой). `keep` — только отданные карточки.
  Показ — один раз за сессию колоды (`feed:deck:shown`). Позиции лога — от границы замены.
- **«Похожие»** (`FEED_SIMILAR`, off; `FEED_SIMILAR_N=2`): после лайка/заявки ближайшие вещи того же
  атомика (пол и размер детской вещи, цвет, стиль, принт) — в начало следующей пересортировки,
  квоты окна действуют, метка `policy_version=…+sim` для приёмки M17.
- **Отложено осознанно.** Калибровка весов (реплей + IPS) — после волны B, нужны две недели
  логов и холдаут. Эмбеддинги изображений — только при AUC на ε < 0,70 две недели после
  включения атрибутов.
- **Гейты.** legal: revise → 2.2 recsys согласован с 2.1, approve. security: approve, 3 LOW
  (закрыты: keep только отданный и до SQL, один лок; принят риск: `X-Feed-Decision` раскрывает
  плечо холдаута — решить до `FEED_HOLDOUT_PCT` > 0). tester: revise (HIGH: вещь, вернувшаяся из
  «Мимо»/снятая с лайка, пряталась заменой; задержка) → исправлено, повторный revise (MEDIUM:
  двойной счёт показов после перезаписи отданного) → исправлено, **approve**; последний LOW
  (флаг включили посреди сессии) закрыт. **Задержка:** бенч шумный (клиент и сервер в одном
  event loop, фоновая нагрузка машины): после правок гейтов 8 прогонов дали медиану около +12 мс
  при разбросе −2…+35. Причина найдена в профиле: скор всего хвоста (~300) на каждой замене
  буфера. Сняты кэш кандидатов с атрибутами и их признаков и быстрый цикл `score_many` без
  словаря на кандидата (тест на равенство с `_feature_parts`). Итог: +6,2 мс p95 против v1
  (медиана трёх прогонов: +6,2 / +5,1 / +12,0; бюджет +10).
- **Выкат.** Бэк, затем OTA мобилки (JS), затем `FEED_DECISION_CURSOR=true`, затем
  `FEED_SIMILAR=true`; всё при `FEED_PROFILE_V2=on` + `FEED_RERANK_ON_PAGE=true`. Порядок и env —
  `docs/operations/feed-v2-rollout.md`, раздел «Волна E».

## D-160 — Раздел CRM «Платные функции» и `client:paywall` (амендмент D-60) (2026-09-26)

Владелец: блок «Бот · просьбы оплатить» в «Обзоре» показывал нули при 216 юзерах, нужна одна
страница, по которой видно, куда двигать платное. Гейты PM/BA/legal владелец снял («не надо
гейтов»), решение за ним.

- **Почему были нули.** На Android при нулевом балансе приложение само показывает кассу при
  открытии шторки и серверу ничего не шлёт: ни `bot_nudge:*`, ни `tryon_no_credits` не пишутся.
  «Попытку» писал только iOS (там кассы нет, приложение будит бота). Блок был не сломан, а слеп
  к Android.
- **Страница** `/analytics/paid` (`GET /admin/analytics/paid`, `services/paid_analytics.py`), по
  кошелькам «Примерка вещи» и «Примерка образа»: люди за всё время (журнал `tryon_credits`,
  платежи, бесплатный лук — `users.wardrobe_tryon_used`; разрез по `last_platform`), путь до оплаты
  за 7 / 30 дней / всё (примерки, экран «закончились», пакеты, «Оплатить» по каналам, платежи,
  выручка за вычетом возвратов, средний чек), пакеты за всё время, нуджи бота (только iOS —
  переехали из «Обзора», там остались подключения и коды входа). Посев и учётки CRM (`admin:*`)
  исключены. Люди и события — разные знаменатели, пометка едет в ответе.
- **Амендмент D-60.** D-60 исключил платёжные CTA из `client:tap` («trust-рамка», решение до
  кассы D-55). Владелец снял исключение для кассы: новое событие `client:paywall` с
  `props.event` ∈ shown | pack_selected | closed, `wallet` ∈ tryon | look, `trigger` ∈ open_zero |
  after_last | api_402, `cassa` (были ли пакеты: при выключенной кассе Android видит «появятся
  позже»), `pack`. Список `client:tap` не менялся: жалобы, блокировки, чужие профили и нажатие
  «Оплатить» (его пишет сервер) по-прежнему не шлются. ПД нет. Мобилка:
  `lib/paywallTelemetry.ts` (одно «показан» на открытие шторки, «закрыли» — только при кассе с
  пакетами и без нажатого «Оплатить»), обе шторки примерки.
- **Прогоны образа.** Воркер образов обслуживает и кнопку «Примерить образ», и «образ дня»;
  события `look_tryon_succeeded/partial/failed` теперь несут `source` ∈ paid | free | daily
  (по токену списания), и «готово/ошибка» образа на странице — только paid и free. Прежние
  события метки не несут и в эти строки не попадают.
- **Выкат.** Бэк и CRM — сразу, серверная часть страницы считает всё с первого дня. Клиентские
  строки (экран, пакеты, закрытие) появляются с OTA, где едет `client:paywall`.

## D-161 — Версия сборки и OTA у пользователя (2026-09-26)

Владелец: «а мы знаем, кто на какой версии апки сидит?». Не знали: платформу писали
(`users.last_platform`), версию нет. Сборок в обороте четыре линии (0.1.0–0.1.3), OTA едет на
несколько сразу, и без этого не понять, до кого долетела правка и кого держит старая сборка.

- **Мобилка.** Авторизованный батч `/analytics/batch` рядом с `platform` несёт `app_version`
  (`Updates.runtimeVersion`), `update_id` и `update_created_at` (только при настоящем OTA; у
  встроенного бандла `update_id: null`). Дев-клиент и Expo Go полей не шлют. В публичный pre-auth
  канал версия не едет. Старый бэк лишние поля игнорирует, порядок выката не важен.
- **Бэк.** Колонки `users.last_app_version`, `last_update_id`, `last_update_created_at`
  (дата публикации OTA, свойство бандла) и `last_app_seen_on` (день МСК последнего батча).
  Версия пишется только при смене, день — не чаще раза в сутки. Форма проверяется мягко: кривое
  значение значит «не пишем», а не 422 (смена политики runtimeVersion иначе погасила бы всю
  аналитику). В props событий версия не кладётся: сборка × OTA при 200 людях сужает анонимный
  поток D-60 до единиц.
- **Почему дата, а не время.** Точное время батча рядом с `user.id` сджойнилось бы с
  `analytics_events.created_at` и раскрыло `session_id` (D-60, та же причина, что у
  фиксированного окна rate-limit).
- **CRM.** «Обзор» → «Версии приложения»: платформа × сборка × OTA, людей всего и заходивших за
  7 дней (отделяет «сидит на старой сборке» от «перестал заходить»). `device_tokens.app_version`
  сознательно не используется: по его же комментарию он для разбора пушей и в аналитику не идёт.
- **Выкат.** Бэк с миграцией `e3a7c5d19b42`, потом OTA. До OTA таблица показывает «нет данных»
  у всех; заполняется по мере того, как люди открывают приложение на новом бандле.

## D-162 — Фильтр размера в Shop прячет только точный промах (2026-09-28)

Владелец: «если магазин не отдаёт размеры и мы их не знаем — по умолчанию считаем, что они есть
у магазина». Повод: офлайн-симуляция ленты на прод-каталоге 28.09 (`backend/scripts/feed_sim`).
Размеров в фиде нет у Love Republic, SELA и Ostin (около 40 % взрослой ленты и вся детская), а
фильтр «Мой размер» (`&&` по `sizes_in_stock`) прятал всё без пересечения. Кто выбирал размер
одежды 54 и обувь 39, получал 54 карточки Эконики из 60, почти одну обувь; кто выбирал только
размер одежды, терял всю обувь.

- **Правило** (`shop_service._size_filter`): `sizes_in_stock IS NULL` (данных нет) — проходит;
  `[]` (размеры есть, в наличии ни одного, SZ-NULL) — не проходит; по каждой шкале, где выбран
  размер, товар с размерами этой шкалы обязан иметь выбранный, а товар без размеров этой шкалы
  шкалой не затрагивается. Так же шкалы разводит `shop_profile.terms`, и оно же поднимает
  подтверждённый размер выше непроверенного — отдельной сортировки не нужно.
- **Шторка без подписи.** Гейт ux-researcher 28.09 ставил условием подпись под чипами
  («… не публикуют размеры, размер проверь на сайте магазина»); владелец её снял: «юзеру ни к
  чему это знать». Принцип остаётся: вещь без данных о размере проходит любой размер. Только бэк,
  OTA не нужна.
- **Задержка.** Страница с фильтром теперь скорит почти весь каталог, как страница без фильтра:
  на прод-каталоге +6 мс к странице без фильтра (медиана трёх прогонов, бюджет Shop +15).
- **Цена решения.** Для трёх магазинов без размеров фильтр по факту не фильтрует: они проходят
  при любом размере, включая редкие. Лечится только данными из фида (T-shop-sizes-1).

## D-163 — В ленте Shop нет бонуса свежести, от магазина до 5 карточек из 10 (2026-09-28)

Владелец, по офлайн-симуляции ленты на 50 синтетических людях (прод-каталог 28.09): «бонус
свежим товарам надо убрать и сделать не больше 5 карточек от одного магазина».

- **Свежесть.** `shop_w_fresh` и `shop_live_w_fresh` = 0 во всех режимах ленты (живой профиль,
  keyset-фолбэк, формула волны A). Персональная часть (до ±40, с доверием T(n)) набирается
  медленно, и вес свежести 20–35 в первые дни перекрикивал вкус: лента новичка становилась
  витриной последнего снятого магазина. Механика в `_score_expr` осталась, вернуть — это число.
- **Квота на магазин.** `shop_store_page_share` = 0,5: не больше 5 карточек из 10 (было 4). Кто
  любит один магазин или чья категория почти целиком в одном магазине (платья — Love Republic),
  упирался в квоту раньше, чем во вкус. Штраф за повтор магазина (`shop_store_repeat_penalty` 2)
  не менялся.
- **Следствие.** Без свежести при равном скоре порядок — по id товара (свежевставленные выше),
  поэтому у новичка без профиля порядок похож на прежний, но без перевеса в 20–35 очков: первые
  же сердца его перебивают. Разведка (ε 0,15) не менялась.
- **Выкат.** Только бэк (дефолты в `core/config.py`); в Coolify не должно быть переменных
  `SHOP_W_FRESH`, `SHOP_LIVE_W_FRESH`, `SHOP_STORE_PAGE_SHARE` — иначе они перекроют дефолт.

## D-164 — Умная разведка в ленте Shop: в коде за флагом, выключена (2026-09-28)

Владелец: «давай попробуем умную разведку вместо случайной». Повод — офлайн-симуляция ленты:
та же модель на 50 случайных карточках понимает человека лучше, чем лента на 174 своих, потому
что лента показывает то, в чём уже уверена.

- **Что делает** (`SHOP_SMART_EXPLORE`, `shop_service.smart_explore_slots` /
  `_smart_explore_rows`, только живой профиль в режиме множества): доля разведочных слотов
  падает с числом решений человека, ε = min + (max − min)·k/(k + n) (0,5 → 0,1, k = 40);
  разведочная карточка — самая непоказанная по категории, магазину, цене, цвету, стилю, принту из
  случайной выборки пула (300), с поправкой на персональный скор; выбор жадный, чтобы карточки
  расходились. Пропенсити нет — в лог выдачи идёт 0, ε-метрики по таким карточкам не считаются.
- **Результат симуляции** (товары с признаками Sonnet, 3 сида): учёба после первой сессии
  1,6 → 1,8 из 10 (разброс не перекрывается), «отдаёт» и «понимает» к пятому дню — в пределах
  шума. Настройки (ближе к вкусу, дольше, больше) — тоже в шуме.
- **Почему выключена.** Эффект маленький и подтверждён только по одному числу; перед включением —
  6–10 сидов и гейт PM + BA. Главный предел — объём информации о человеке (~200 карточек и ~30
  сердец за 5 дней), а не выбор карточек: рычаги — признаки Sonnet на все магазины, вопрос о вкусе
  на старте, учёба на других людях.

## D-165 — Яндекс.AppMetrica для атрибуции рекламных установок, дополняет D-34 (2026-09-29)

Владелец: кампании SWAP Shop ведём сразу на установку в Директе и VK
(`marketing/ads/2026-09-29-shop-launch/README.md`), для этого в приложении нужен трекер; «давай
гейты и ставить ее». Гейты: `license-engineer` и `legal-advisor` (оба «revise», условия ниже
выполнены или вынесены владельцу).

- **Что.** `@appmetrica/react-native-analytics` 4.2.0 ровно (MIT), нативные SDK Android 8.4.1 и
  iOS 6.7.0 (MIT). Единственная точка входа — `mobile/src/lib/appMetrica.ts`. Нативная часть
  появляется со сборки 0.1.4; OTA-бандл едет и на 0.1.3/0.1.1/0.1.0, а пакет зовёт `getEnforcing`
  при импорте, поэтому наличие модуля спрашиваем `TurboModuleRegistry.get`, пакет грузим ленивым
  `require`. Мажорный бамп SDK (например, iOS 7.x) — повторный гейт.
- **Отступление от D-34, узко.** Сторонний SaaS и идентификаторы устройства только для атрибуции
  установок и закрытого списка событий без параметров: `registration_completed`, `shop_opened`,
  `shop_out`, `item_uploaded`. Источник правды по воронкам остаётся своя аналитика. Любой другой
  трекер (AppsFlyer, MyTracker, Firebase Analytics и т. д.) — только через новый гейт.
- **Урезано до ядра.** iOS: патч podspec плагина (`mobile/patches/@appmetrica+react-native-analytics+4.2.0.patch`)
  на AppMetricaCore + AppMetricaCrashes. Зонтичный pod тянул AppMetricaAdSupport с
  `NSPrivacyTracking = true`: без запроса ATT это отказ Apple по 5.1.2. IDFA нет, атрибуция iOS идёт
  через SKAdNetwork (он в ядре). Android: `plugins/withAppMetricaAndroidModules.js` исключает
  id-sync, screenshot, location, billing, ad-revenue; рекламный идентификатор Google и install
  referrer остаются. Флаги: геолокация, крэши, учёт покупок, app-open выключены;
  `setUserProfileID`, профили, revenue и ecommerce не вызываются никогда.
- **Когда включается** (решение владельца): нажатие «Получить код» на экране входа, под кнопкой
  ссылки на соглашение, правила и политику ПД. Дальше на каждом холодном старте (флаг
  `swap.appmetrica.consent`). Человек со старой сессией включается на холодном старте, первая
  активация засчитывается как обновление (`firstActivationAsUpdate`), чтобы старые пользователи не
  записались рекламе новыми установками.
- **Выключатель без сборки.** Ключ `EXPO_PUBLIC_APPMETRICA_API_KEY` впекается в JS: OTA без ключа
  выключает AppMetrica на всех сборках. Обратное следствие: ключ обязан стоять в каждом экспорте OTA
  (`docs/operations/releasing.md`).
- **Тексты.** `privacy.md` п. 3.14 (новая Цель 14), п. 3.6, п. 7.1 (10); `pd-consent.md` Цель 14,
  §3, §5.1; ссылка на политику ПД под «Получить код».
- **Открыто за владельцем.**
  1. По документации AppMetrica данные хранятся «на серверах Яндекса в ЕС и РФ», а по условиям
     сервиса (ред. 07.08.2026, п. 2.6, 5.3) Яндекс сам использует агрегаты. `legal-advisor` при
     перепроверке: это трансграничная передача с неподтверждённой защитой, для неё нужно согласие
     на трансграничную передачу (галочка экрана согласий) и бамп `consent_version`; включение на
     «Получить код» до этой галочки — принятие риска, а не соответствие ст. 12. Варианты: спросить
     поддержку Яндекса, где физически хранятся данные; включать SDK после галочки «Передача за
     пределы РФ» с бампом версии согласия; оставить «Получить код» и записать принятие риска.
     Политика сейчас честно пишет про ЕС, но основание передачи и §4 ждут этого решения.
     **Решено 2026-09-29: владелец принимает риск** («по легалу принимаю риски»). SDK остаётся на
     «Получить код», согласие на трансграничную передачу и бамп `consent_version` не вводятся;
     политика описывает передачу фактами (п. 3.14, 4.1б, раздел 5), без утверждения, что она
     соответствует ст. 12. Пересмотреть, если Яндекс подтвердит хранение только в РФ (тогда риск
     снимается) или если РКН/Apple предъявят претензию.
  2. Уведомления в Роскомнадзор: о новой категории данных и о трансграничной передаче.
  3. Вероятностную (fingerprint) атрибуцию для iOS в настройках AppMetrica выключить, если она там
     есть (Apple 5.1.2).
  4. Play Console: декларация Advertising ID и Data safety. App Store: «Конфиденциальность» (Device
     ID и Usage Data для аналитики, без связи с пользователем, без отслеживания).
  5. Экрана «Лицензии» в приложении нет ни для одной MIT-зависимости: долг старше этого решения.

## D-166 — Промокоды для листовок: один код на многих, каждому один раз (2026-09-29)

**Статус:** `decided` (владелец), дополняет D-151. Гейты 29.09: PM revise, BA revise, security
revise; правки всех трёх внесены сюда, security: «внести в DECISIONS — approve без повторного
прогона».

**Решение владельца:** «нужен долгий промокод, который работает после использования, его можно
использовать 1 раз одному юзеру (будем пихать его в листовки); выпуск и обозначение баллов через
админку». Уточнение: место ввода и длина как у текущих, меняется только бэк и появляется новый
экран CRM, отдельной веткой от одноразовых. Цель — привлечение: листовку видит человек без
приложения, ставит его и сразу вводит код. Гасить может любой пользователь, каждый один раз.

**Модель — отдельная сущность рядом с D-151**, одноразовые коды не меняются:
- `promo_campaigns`: `label` (≤ 80), `code_hash` (HMAC под тем же `PROMO_CODE_HMAC_KEY`, UNIQUE),
  `code_last4`, `code_cipher` (сам код, AES-GCM ключом HKDF от `PROMO_CODE_HMAC_KEY`: бэкап БД не
  отдаёт ещё не напечатанные коды), `points` (1…`PROMO_CODE_MAX_POINTS` = 20), `expires_at`
  (1…365 дней, по умолчанию 90), `max_redemptions` (1…1000, NOT NULL), `daily_max_redemptions`
  (1…`max_redemptions`, по умолчанию 30, но не больше потолка кода), `redemptions_count`, `created_by_id`, `revoked_*`.
  Статус вычисляемый: revoked → expired → exhausted → active.
- `promo_campaign_redemptions`: `campaign_id`, `user_id` (SET NULL), `points`, `created_at`,
  UNIQUE(`campaign_id`, `user_id`).
- Код генерируется как у одноразовых (12 символов Crockford без 0/O/1/I/L, `XXXX-XXXX-XXXX`),
  задать его вручную нельзя (`extra="forbid"`); уникальность хеша при выпуске — по обеим таблицам.
- Журнал: тот же тип `PROMO` (новый тип потребовал бы OTA из-за подписи в истории баллов), ключ
  `promo_campaign:{campaign_id}:{user_id}`.

**Погашение** — та же ручка `POST /promo/redeem`, те же лимиты попыток и тот же единый 400
`promo_invalid` на все содержательные отказы (включая «уже гасил»); мобилка не меняется. HMAC
ищется среди одноразовых, иначе среди кампаний. Транзакция кампании: `pg_advisory_xact_lock(user)`
→ «уже гасил?» → `SET LOCAL lock_timeout = '3s'` → строка кампании `FOR UPDATE` → глобальный лок
эмиссии кампаний `(0x151, 1)` → `now()` транзакции → проверки → `apply_ledger_entry` → строка
погашения → счётчик. Ожидание лока дольше 3 с — 503 `promo_busy` (не неудача, счётчик неудач не
растёт). Порядок одноразового пути прежний (строка кода → user → `(0x151, 0)`): встречного ожидания
у двух путей нет. Отзыв кампании берёт ту же строку `FOR UPDATE`: параллельное погашение либо
успевает до отзыва, либо видит его.

**Проверки кампании:** не отозвана, не истекла, `redemptions_count < max_redemptions`, погашений за
московские сутки `< daily_max_redemptions`, пользователь не модератор / супер-админ / учётка CRM /
посевной / удалён, возраст аккаунта ≥ `PROMO_CAMPAIGN_MIN_ACCOUNT_AGE_HOURS` (**0**), ещё не гасил,
Σ PROMO человека + номинал ≤ `PROMO_USER_LIFETIME_MAX_POINTS` (100, общий с одноразовыми), Σ
погашений всех кампаний за сутки + номинал ≤ `PROMO_CAMPAIGN_DAILY_EMISSION_MAX_POINTS` (**500**).

**Два суточных бюджета, явно** (правка BA и security H-1): суточный потолок D-151 (100) теперь
считается только по одноразовым (`idempotency_key LIKE 'promo:%'`), иначе пять погашений листовки
закрывали бы до полуночи все одноразовые коды; у кампаний свой общий потолок 500 и потолок на код
в сутки. Возраст аккаунта 0 ч — осознанно (PM, security; BA предлагал 1 ч): с часом не работает
главный сценарий «увидел, поставил, ввёл». Узкое место фарма — SMS-номер, потолки кода и суток;
переключается env без сборки.

**CRM** (только `SuperAdminUser`, второй фактор D-87), экран «Промокоды для листовок»:
- `POST /admin/promo-campaigns` {label, points, expires_in_days, max_redemptions,
  daily_max_redemptions} → 201 с полным кодом, `no-store`;
- `GET /admin/promo-campaigns?status=all|active|exhausted|expired|revoked` — только `last4`,
  погашено из потолка, за сегодня, выдано баллов, суточная эмиссия кампаний и её потолок;
- `POST /admin/promo-campaigns/{id}/reveal-code` → полный код, `no-store`, аудит
  `PROMO_CAMPAIGN_CODE_REVEALED` (код нужен владельцу для допечатки, но в списке и на скриншотах
  его нет);
- `POST /admin/promo-campaigns/{id}/revoke` — в любой момент, прошлые погашения остаются, повтор
  тихий;
- `GET /admin/promo-campaigns/{id}/redemptions` — кто и когда погасил (след для расследования
  утечки кода).
- Аудит `PROMO_CAMPAIGN_CREATED` / `REVOKED` / `CODE_REVEALED`: `amount` = номинал, в `reason`
  только last4 (ни кода, ни `label`).

**Мерить:** погашения по кампании в день и в час (всплеск — сигнал утечки кода на агрегатор),
доля погасивших, которые потом отдали вещь (`HANDED_OVER`) или вернулись через 7/30 дней, суммарная
эмиссия кампаний. Аналитика `promo_campaign_redeemed` {points, campaign_id} без user_id (D-60).

**Известно и принято:** общий Wi-Fi на мероприятии упирается в лимит попыток подсети (20 в час,
D-151) — ослаблять не стали; аккаунт, заведённый заново после псевдонимизации, может погасить
кампанию ещё раз.

## D-167 — GdeSlon и Zarina выпилены из кода; флаг `title_first` у коннекторов (2026-09-29)

**Решение владельца:** «gdeslon и зарину можно полностью выпилить: зарина никогда не включалась на
проде и не попадала в ленту». Удалены коннектор `gdeslon_zarina`, адаптер `networks/gdeslon.py`,
настройка `GDESLON_API_TOKEN`, их тесты и фикстуры; сеть в коде одна — Admitad. Значение
`ShopNetwork.GDESLON` осталось: из enum Postgres его не удалить, а строка магазина от старой
попытки снятия без него не загрузится. Маскировка ключей в query (`networks/base`) оставлена как
защита для любой следующей сети. Юр-тексты (`privacy.md`, `pd-consent.md`) GdeSlon ещё упоминают —
правка за владельцем.

Порядок «слово названия сильнее узла, узел `None` сильнее слова», который был у Zarina, стал общим
флагом `StoreConnector.title_first`: им пользуются Gate31 и befree (разборы 25-feed-gate31.md,
26-feed-befree.md).

## D-168 — Фиксы по сверке спеки: Telegram после удаления и отказа шлюза, WS-токен, /docs, WS-шина (2026-09-30)

**Решение владельца:** «фиксим 1-4 и 8» по списку дефектов, найденных пересборкой
`SWAP_project_spec.md` из кода. Security-review диффа — approve, в той же партии закрыт остаток
H-1, который он нашёл.

1. **Удаление аккаунта гасит Telegram-привязку** (защитная мера D-55, которая не была сделана):
   `telegram_links.chat_id → NULL`, `DISABLED`, `users.telegram_consent = false`; строка
   остаётся для аудита. Бот удалённым не отвечает и не пишет (`_user_by_chat`,
   `_chat_or_absence`), ссылка привязки, выданная до удаления, устаревает. Бэклог — миграция
   `c7d4a9e1f2b3`.
2. **Telegram-фолбэк кода работает при явном отказе шлюза** (амендмент D-73 это и обещал). При
   `SmsSendFailed(maybe_delivered=False)` ставится метка `sms:pending:{phone}` (TTL кода): тикет
   выдаётся по коду или метке, новый код по метке выпускает только бот после сверки контакта
   (`sms_service.code_for_verified_telegram`), метка сгорает GETDEL, под локаутом кода нет.
   `verify_code` метку не читает.
   **Остаток H-1:** код теперь пишется в Valkey только после ответа шлюза, а не до вызова вместе
   со сбросом попыток: иначе он жил, пока запрос в полёте, и отказ с откатом кулдауна и капа
   давал цикл перебора, ограниченный только пер-IP окном.
3. **WS-рукопожатие = REST:** проверяет `tv` против `token_version` и посевной токен D-86
   (`deps.check_seed_token_state`). Уже открытый сокет по-прежнему не перепроверяется — это
   отдельная задача (kick по бампу `token_version` и удалению).
4. **`/docs`, `/redoc`, `/openapi.json` выключены в проде** (`main.docs_routes`).
8. **Публикация WS в Valkey — best effort:** сбой пишется в лог `swap.ws` (тип события и тип
   ошибки) и не превращает закоммиченное действие в 500.

**Известно и принято (унаследовано от D-73):** Telegram не переподтверждает номер, поэтому
прежний владелец переданной оператором SIM-карты проходит сверку контакта. Фикс 2 распространил
это доверие на период отказов шлюза; отдельной защиты не добавляли.

## D-169 — Своп в шапке: имена трёх лент в строке заголовка ленты (2026-09-30)

**Контекст.** Владелец 30.09: «люди не понимают, что переключение лент из того места, где оно
сейчас». Вход был тапом по заголовку «SWAP [Shop] ⌄» и шторкой D-83 (после D-0.26 на три строки).
Гейты ux-researcher и impeccable, независимо друг от друга:
- заголовок читается как логотип;
- на Shop нет ни одного следа Kids и Даром;
- разовая указка ломалась своим устройством: 600 мс, флаг «видела» в момент показа, носик в
  «SWAP», поверх плашки пушей.

Разбор, девять вариантов и холст: `docs/research/feed-switcher-2026-09-30/`.

**Решение** (владелец выбрал «своп» на холсте).
1. В строке заголовка ленты видны все три имени:
   - активное стоит за «SWAP» в своём материале, оно и есть заголовок;
   - две другие идут вторым словом: Unbounded 14 pt `muted`, через точку.

   Ни плашек, ни подчёркиваний, ни трека: D-58 не отменяется.
2. Тап по неактивному имени меняет его местами с активным, третье стоит на месте. Это не кольцо
   «Конвейера» 14.09. Переезд 320 мс ease-out, материал кроссфейдом, хаптика `tick`.
3. Тап по активному имени открывает прежнюю шторку D-83 с подписями. Шеврона нет.
4. Если строка не влезает (решение по худшей из трёх лент): 13 pt с меньшими зазорами. Дальше
   запасная шапка: прежний заголовок с рисованной кареткой 2,5 pt и шторкой. Обрезов и многоточий
   нет.
5. На фоне Kids неактивные имена `ink`: у паттерна серые и пастельные пятна, `muted` на них
   даёт 1,9:1.
6. Разовая указка:
   - показывается после 3-го свайпа и не поверх плашки пушей;
   - носик смотрит на имя другой ленты, в тексте есть глагол;
   - «видела» ставится по закрытию или после 8 с показа.
7. Амендмент D-0.26 для шапки: неактивные имена без «SWAP». В шторке и остальных местах имена
   прежние.
8. Без живого Shop (клиентский флаг или сервер, REL) лент две, и шапка прежняя.

**Анимация** (правка после записи 30.09: первая версия на layout-анимациях Reanimated мигала).
- Своп ведёт один прогресс 0→1: у каждого имени поза «откуда → куда».
  - Сдвиг, масштаб от замеренной базовой линии, материал перетекает в простое слово без провала.
  - Повышаемое имя идёт по дуге вверх, понижаемое вниз. Понижаемое сжимается раньше, повышаемое
    растёт позже.
  - Кривая in-out, 440 мс: с ease-out-expo слова, проходя друг сквозь друга, слипались.
- Переход на ленту другого экрана (Shop или Kids ↔ Даром) идёт в два такта:
  - своп доигрывает в шапке текущего экрана, лента уезжает влево, паттерн Kids гаснет;
  - только потом меняется экран, и новая лента въезжает справа.

  Монтаж экрана держит UI-поток: своп, начатый на новом экране, пропускал кусок.
- Новая колода показывается после конца свопа (`feedSwitchSettled`). Скелетон к этому времени
  уже въехал, смена состояния внутри ленты — кроссфейд (`FeedStage`).
- Коробка имени строится по замеру с запасом 3 pt, замер округляется вверх. Вровень с замером на
  Android текст упирался в край на долю пикселя и резался многоточием: «Даро…», «Sh…» (живой
  Android после первой OTA 30.09).

**Замер.** Базу снять до выката по событиям, которые уже есть:
- `client:shop_view {source: 'switcher'}`;
- `client:kids_mode_toggled`;
- `client:tap {target: 'kids_layer_open'}`;
- серверная позиция ленты.

Метрика: доля новых, открывших вторую ленту за первые 3 сессии. Отдельно переходы Shop → Даром к
7-му дню.

Guard: уходы в магазин на просмотр товара, свайпы на сессию.

Отдельного события «переключила именем» нет: новая tap-цель требует серверного allowlist
(`CLIENT_TAP_TARGETS`), это правка бэка, отдельной задачей.

**Открыто.** ux-гейт ставил условием проверку на 5–8 живых женщинах («открой детское», первый
тап), это за владельцем. Свайп по строке шапки не делали.

Код: `mobile/src/components/feed/FeedSwitcher.tsx`, `FeedStage.tsx`, `mobile/src/lib/feedSwitcher.ts`.

## D-170 — Гардероб: сегменты «Образы · Вещи», образы крупной сеткой (2026-09-30)

**Контекст.** Владелец 30.09 прислал референс чужого приложения («My Outfits»: сетка образов-коллажей
в две колонки) и предложил сделать образы первым экраном гардероба, а все вещи убрать в другое
место. Лукбук с коллажами у нас был (`LooksScreen`), но прятался за ссылкой «Все образы · N», а на
главном образы шли лентой по 106 pt.

Гейты ux-researcher и impeccable (разбор, холст с макетами: `docs/research/wardrobe-looks-first-2026-09-30/`):
- «образы первыми» для всех — нет: по замеру 19.08 образы у 2 из 74, медиана шкафа 2 вещи, первый
  экран медианного человека стал бы пустым;
- сошлись на сегменте «Образы · Вещи» под заголовком и крупной сетке образов;
- разошлись в пяти местах, решил владелец по холсту.

**Решение.**
1. Под заголовком «Гардероб» сегмент `ui/Segmented`: «Образы N · Вещи N» (тихие счётчики, не бейдж).
2. Какой открыть: выбор человека, запомненный между запусками. Пока не выбирал — «Образы», если
   там есть свой образ или готовый образ дня, иначе «Вещи». Шкаф из 0–2 своих вещей
   (`SEED_OWN_MAX`) открывается на «Вещах» всегда, там стартовый блок. Решение ждёт ответа
   образов и слейта (слейт не дольше 1,5 с), чтобы сегмент не сменился под пальцем.
3. «Образы»: карточка «На сегодня» над сеткой (вариант ux: полосой, а не первой плиткой), под
   ней свои образы в две колонки. Нет своих образов — «Собери вокруг своей вещи»: лента вещей
   шкафа, тап открывает конструктор с этой вещью. Меньше двух вещей в шкафу (любого происхождения) и своих образов нет — шаги «1 из 2», «Ещё одна вещь, и можно собирать образы» и «Добавить вещь»: пустое место под сегментом читалось как недогруженный экран (владелец 30.09: «кажется, что приложение лагает»). От двух вещей карточка «На сегодня» есть и в маленьком шкафу: без образа дня она называет, каких вещей не хватает.
4. Карточка образа по референсу (владелец: первая версия «скучновато»): коллаж `LookStage` и
   подпись одним предметом, подпись на белой плашке внутри карточки; число вещей значком с
   футболкой в ЛЕВОМ нижнем углу коллажа (правый занят обувью). Название из двух главных вещей по
   порядку надевания, во второй строке остальные; своё название — первой строкой, состав второй.
   «Без названия» больше нет. Меток повода нет (поля нет); вместо них ярлык Shop, если в образе
   есть товар магазина.
5. «Собрать образ» — кнопкой в шапке справа, на обоих сегментах. Не карточкой в сетке («не
   очень») и не диском: диск на табе гардероба по-прежнему добавляет вещь (правило 22.09).
   Узкое окно или крупный шрифт — одна иконка. Кнопка видна, когда в шкафу от двух вещей любого
   происхождения (своих, из Shop, из ленты). Первая версия (OTA `e77a4f4`) прятала её при 0–2
   СВОИХ вещах, и у человека с двумя вещами её не было (владелец 30.09); поправлено тем же днём.
   Образ, собранный в таком шкафу, показывается в «Образах» сеткой, а не текстом «образы
   соберутся».
6. «Вещи» — прежняя «Витрина» (D-137) без полосы образов и без подписи-счётчика: число в сегменте.
   Добавление вещи с диска переключает на «Вещи», иначе добавленное было бы не видно.
7. Отдельный экран `Looks` остаётся маршрутом, но входов из гардероба больше нет.

**Замер.** `client:wardrobe_home` — `variant: 'b'`, `segment`, `looks_bucket`. Новый таргет
`client:tap` `wardrobe_segment` (`from`, `to`, `looks`) — вписан в allowlist бэка
(`CLIENT_TAP_TARGETS`) и в тест-зеркало. Остальные входы шлют известные таргеты с `source`:
`daily_compose`/header, `daily_own_open`/looks_grid, `look_build_from_item`/looks_empty.
Главный вопрос: как часто уходят с сегмента, открытого по умолчанию.

**Открыто.** Свежий замер шкафов (`wardrobe_baseline.py`) за владельцем. Импорт из избранного в
пустых «Образах» (макет impeccable) не построен.

Код: `mobile/src/screens/wardrobe/WardrobeScreen.tsx`, `components/wardrobe/LookCard.tsx`,
`components/wardrobe/TodayStrip.tsx` (вид `card`), `lib/wardrobeLooks.ts`,
`components/ui/Segmented.tsx` (`count`), `backend/app/services/analytics.py`.

## D-171 — Telegram-бот на Android: ни напоминаний, ни бонуса (2026-10-01)

**Контекст.** Бот появился как платёжный контур (D-55): ссылки на оплату примерок вне сторов и
уведомления о пополнении. Подключение подогревали везде: карточка в ленте Даром каждые 10 свайпов,
шторка в профиле (1, 11, 21-й заход), бейдж «+2 примерки» в строке профиля, обещание бонуса в
диалоге согласия, и сам бонус `BOT_BONUS` на сервере. На Android касса есть в самом приложении,
и бот там ничего не добавляет. Владелец 01.10: «убрать +2 примерки на подключении бота для
андроидов как и все напоминалки что его стоит подключить», затем «на сервере начисление для
андроида тоже надо убирать».

**Решение.**
1. Мобилка: флаг `TG_NUDGES = Platform.OS !== 'android'` (`lib/tgNudge.ts`). На Android нет
   карточки в ленте, шторки в профиле, бейджа и строки про бонус в диалогах `lib/telegram.ts`.
   Строка «Уведомления в Telegram» в профиле остаётся на обеих платформах: это настройка и точка
   отвязки (FR-7), а не напоминание.
2. Сервер: `tg_bot_service.bot_bonus_allowed(platform)` — бонуса нет, если платформа `android`.
   Платформа: при привязке через `/start link_` — `users.last_platform`; при согласии после
   автопривязки — явное `platform` из тела `POST /users/me/telegram-consent`, иначе колонка.
   Неизвестная платформа (NULL) бонус не отнимает: iOS его обещает, а Android без единого пакета
   аналитики на деле не встречается.
3. Чат в `tg_bonus_chats` на Android не жжётся: перепривяжет тот же чат с iOS, бонус там положен.
4. iOS не меняется: кассы в приложении нет (Apple 3.1.1), бот единственный канал пополнения.

**Последствия.** Бэк-правка едет после `./scripts/preflight.sh --backend` и деплоя; до деплоя
Android-пользователь, подключивший бота сам, ещё получит бонус без обещания в приложении. CRM
«Платные функции» пишет правило как «… + 2 за бота (кроме Android)».

Код: `mobile/src/lib/tgNudge.ts`, `lib/telegram.ts`, `screens/feed/FeedScreen.tsx`,
`screens/profile/ProfileScreen.tsx`, `backend/app/services/tg_bot_service.py`,
`backend/app/api/users.py`, `backend/app/services/paid_analytics.py`.

## D-172 — Плашки над лентой въезжают после ~10 с листания и стали компактнее (2026-10-01)

**Контекст.** Плашки «Вышла новая версия» и «Уведомления выключены» висели над колодой с первого
кадра, закрыть их нельзя (31.08). Владелец 01.10: «людям ок, что они там всегда, и они не тыкают
— пусть вылезают с анимацией спустя скажем 10 секунд листания, так хотя бы будут привлекать
внимание». Плюс скрин с Android: плашка уведомлений «какая-то широкая» — заголовок и вторая строка
рвались на две строки каждая.

Гейты ux-researcher и impeccable (01.10).

**Решение.**
1. Часы (`lib/bannerReveal.ts`, стор `store/bannerReveal.ts`): копят время ленты в фокусе при
   активном приложении и без шторок поверх; одни на Shop и Даром. Первая плашка через 10 с после
   первого свайпа сессии, без свайпов через 20 с ленты; вторая ещё через 10 с. Порядок:
   уведомления, затем обновление; одна плашка — всегда первая.
2. Въезд только в покое колоды: палец не на карточке, 400 мс после отпускания или свайпа. Обе
   колоды шлют `bannerTouch`, обе ленты `bannerSwipe` и `bannerFeedFocus`.
3. Движение (`ui/BannerSlot`): раздвижка слота 0 → H за 320 мс `easeOut`, содержимое opacity и
   −8 → 0 pt за 240 мс с задержкой 80; уход 180/260. Въехала — висит до конца сессии (холодный
   старт или фон 30 мин и дольше). На второй ленте и при возврате на таб стоит без въезда.
   Reduced motion — без задержки и движения. Без хаптики и пульса.
4. Компактная оболочка `ui/FeedBanner` (общая): край 12 по кромке карточки, поля 8/12/8,
   minHeight 48, заголовок до двух строк, потолки шрифта 1.3 / 1.2, на Android без
   `includeFontPadding`. У уведомлений вторая строка снята (повторяла кнопку), живёт в
   accessibilityLabel; заголовок «primer» — «Уведомления не включены». Обновление нажимается
   целиком, как уведомления. `accessibilityLiveRegion="polite"` вместо `alert`.
5. Телеметрия: `client:banner_shown {banner, action?}` (знаменатель) и тап `update_banner` —
   добавлены в allowlist бэка. Мерить долю тапов до и после.

6. Найдено на симуляторе: после ресайза уже показанной карточки фото «по верху» съезжало вниз,
   сверху полоса фона. `expo-image` держит `contentPosition: 'top'` сдвигом слоя и компенсирует его
   на маске скругления, а React Native на каждом обновлении раскладки пересоздаёт маску с нулевым
   смещением (`RCTViewComponentView.invalidateLayer`). Лечение в `SwipeCard`: когда размер
   устоялся, один раз отдать равнозначную позицию `{ top: 0 }`, чтобы `expo-image` пересчитал
   сдвиг без смены раскладки. Касается любого ресайза карточки, не только плашек.

**Не сделано.** EventBanner остался на старой геометрии (край 20). Если плашки и анонс окажутся
рядом, края разойдутся на 8 pt.

## D-173 — Закрытая сделка: исход назван один раз (2026-10-01)

**Контекст.** Владелец, скрин чата отменённой сделки: «три раза написано, что сделка отменена или
закрыта — надо, чтобы было только один раз». Подряд стояли системная пилюля «Сделка отменена.»,
полоса DealActionBar с тем же текстом и футер «Сделка закрыта. Чат сохранён.».

**Решение** (гейты ux + impeccable): исход называет одно место, правило — `lib/deal.ts:closedChatLine`.
1. Последнее сообщение чата системное (отмена любой стороной, снятие модератором, автозачёт) —
   оно и есть исход; футер: «Чат сохранён как история.».
2. Обычное завершение системного сообщения не пишет — футер несёт тёплую строку, которая жила в
   полосе: отдающей всегда, цветом `giveDeep`; получательнице только после её «Я забрала»,
   цветом `accentDeep` (при автозачёте и решении модератора «Спасибо!» спорило бы с «Вещь не
   получена?» и с вердиктом).
3. Исход без системного сообщения — футер называет его сам («Сделка отменена/завершена. Чат
   сохранён.»). Заявка в REQUESTED строки не получает.
4. DealActionBar для COMPLETED и CANCELLED молчит. DISPUTED (чат открыт) — «Спор на рассмотрении у
   модератора.» без «Чат сохранён как история».
5. Длинные тире сняты из системных текстов отмены (`deal_service._MSG_CANCEL_*`, правка только
   текста) и из строки итога спора. Старые сообщения в базе остаются как были.

## D-174 — Окно ответа на заявку 12 ч и галки прочтения в чате (2026-10-01)

**Контекст.** Два пожелания одной пользовательницы из CRM (Android, 30.09): «было бы удобно
понимать, прочитал собеседник сообщение или нет, галочками (как в вк/вацап)» и «если отдающий не
успел принять предложение, это сильно огорчает… сохраняются пустые чаты». Владелец: окно ответа
на заявку увеличить до 12 часов, галки — «как у телеги». Гейты PM, BA, ux-researcher, legal-advisor
и impeccable — approve с правками, правки внесены.

**1. Окно ответа (T1c): 6 → 12 ч.** `deal_request_timeout_hours = 12` (`core/config.py`), клиент
зеркалит `DEAL_REQUEST_TIMEOUT_HOURS` (`mobile/src/lib/deal.ts`) и строку первой заявки «На ответ у
неё 12 часов.» Это расширение, а D-133 допускал только сокращение окна (2–3 ч при DAU ≥ 50) —
решение владельца по отзыву, D-133 в этой части амендируется. Последствия: цена получателя держится
гардом D-97 до 12 ч (замок отзываемый, `withdraw`); вещь по неотвеченной заявке вне ленты вдвое
дольше; пуш `deal:request_expiring` за час до сгорания не меняется. Порог «среднее время в
PENDING_ACCEPTANCE красный > 6 ч» из D-133 пересматривается вместе с окном: теперь красный > 12 ч.
**Откат:** еженедельно смотреть долю `REQUEST_TIMEOUT` среди закрытых заявок и p90 времени ответа
отдающей. Если 72h-метрика упадёт ниже 20 % и одновременно p90 ответа уйдёт за 6 ч, вернуть 6 ч
(один env `DEAL_REQUEST_TIMEOUT_HOURS` у backend И worker + OTA константы).
Порядок выката: сначала бэк, потом OTA. Наоборот подпись пообещала бы 12 ч при сгорании на 6-м.
Старый бандл до OTA показывает «время истекло» на 6–12 ч при живой заявке, но принять её можно.
Пустые чаты после сгорания это не закрывает: заявка без ответа сгорает и через 12 ч.

**2. Галки прочтения.** Отменяет запрет D-110 «знак прочтения никогда не отдаётся контрагенту»
(опасение «видела и молчишь»). Решение владельца, принято с ограничениями, их не снимать молча:
- только булево «прочитано»: без времени прочтения и без «в сети»;
- без пуша, тоста и вибрации о прочтении — галка меняется тихо (WS `deal:read`, только второй
  стороне и только при реальном сдвиге знака);
- галки только в статусах с видимым партнёром (`_PARTNER_VISIBLE_STATUSES`: AGREED,
  GIVER_CONFIRMED, DISPUTED, COMPLETED); после отмены их нет (legal);
- знак ставится по ОТРИСОВАННОМУ сообщению: `POST /deals/{id}/chat/read?up_to=<id>`, сервер
  берёт последнее сообщение не новее `up_to` (блокер BA — иначе «прочитано» про сообщение, которого
  не было на экране). Без `up_to` (старые клиенты) — прежнее поведение;
- знак по-прежнему не читают таймеры, рейтинг и напоминания (`models/deal.py`).
Контракт: `ChatMessageRead.read_by_partner` (только в истории), событие `deal:read {deal_id,
read_up_to}`. Клиент: одна галка `checkmark` (`muted`) — на сервере, две `checkmark-done`
(`accentDeep`, ≈4.5:1 на `accentTint`) — прочитано; на фото без подписи обе белые в плашке времени;
открытый чат двигает знак и на входящее сообщение, при возврате из фона догоняет первую страницу.
Миграции нет: водяные знаки D-110 уже хранятся.
Тексты: privacy.md (п. 3.3 и 7.2) и pd-consent.md (п. 5.2) называют отметку «прочитано»; версия
документов не поднимается (уточнение, не новая цель — legal). Выключателя «не показывать прочтение»
нет; если после ~1000 пользователей будут жалобы — это первая мера.

## D-175 — Образ дня в Telegram-канале: без маркировки, один пост на три города (2026-10-07)

**Контекст.** Владелец: автопостинг образа дня в канал с диплинком в приложение. Гейты PM,
BA, legal-advisor, ux-researcher, content-marketer пройдены 07.10; спек —
`docs/research/tg-autopost-2026-10-07/README.md`. tester и security — approve.

**Решения владельца.**
- Образ собирается из товаров магазинов без пользователя (гардероб людей приватен и в посты не
  идёт). В посте **нет названий магазинов, цен, ссылок в магазин, erid и слова «Реклама»** —
  только фото вещей. Legal-гейт считал пост с товарами рекламой магазинов (38-ФЗ, ОРД, erid);
  **риск штрафа по ст. 14.3 КоАП владелец принял.** Если появится ОРД — erid добавляется полем
  очереди без смены архитектуры.
- Один пост на Москву, Казань и Питер: образ под средние условия, в тексте три температуры
  («Питер», не «Санкт-Петербург»). Генерация 07:09 МСК, публикация только после одобрения в CRM,
  окно 09:00–21:00 МСК, между автопостами не меньше 2 ч, образ дня первым в своём дне.
- Строка «Погода: OpenWeather» на креативе (ODbL).
- Диплинк: кнопка → `/open?look=<id>` → `swap://look/<id>`; без приложения — сторы через трекеры
  AppMetrica с `deeplink`; после регистрации Android получает точный образ отложенным диплинком,
  iOS и сбои — последний опубликованный образ (не старше 3 дней) один раз новой пользовательнице.
  IP-сопоставление отвергнуто (ПД, неточность).

## D-176 — Посты о сделках Даром в канале и лицензия на фото вещей (2026-10-07)

**Решения владельца.**
- Публикуются любые подходящие сделки, включая посевные аккаунты, **без новых галок**. Основание —
  новый абзац ToS §5.3 «Лицензия на фотографии вещей» и Цель 15 privacy.md (§3.15, §6.4), редакции
  от 07.10.2026. `consent_version` не поднимается; 30-дневного уведомления о существенном
  изменении (ToS §9.1, privacy §11) нет — **риск владельца.**
- В посте только фото вещи, город, категория, срок «за N дней»; имени, ника, названия вещи, района
  и места передачи нет (тест белого списка, как D-88).
- Допуск: сделка закрыта получательницей — сразу; автозачётом — после окна пост-спора 72 ч без
  спора; закрытая админом или со спором — нет; бан или удаление любой стороны — нет; фото ещё на
  месте (≤ 6 дней от передачи, копия в приватный `autopost-src/deals/`); не чаще поста в 7 дней на
  отдающую; не больше 3 черновиков за проход, проверка раз в сутки 07:19 МСК.
- Удаление аккаунта: неопубликованные посты её сделок отклоняются, копии удаляются; опубликованные
  остаются, в CRM — отметка и кнопка «Снять из канала». Черновики сделок сгорают через 7 дней
  вместе с копией фото.

## D-177 — Стилист Opus для образа дня в канале (2026-10-07)

**Контекст.** Владелец: «может через Opus спрашивать, что сейчас модно при сборке», и строка
настроения в подписи («Сегодня чувствуем себя раскрепощённо»). Гейты PM и license-engineer —
approve с условиями; спек §13 `docs/research/tg-autopost-2026-10-07/README.md`.

**Решения владельца.** Claude Opus 5.5, только текст, один запрос на образ; настроение только в
подписи (плейсхолтер `{{mood}}`), не на креативе. Цена ≈ $0,02 за образ, потолок
`AUTOPOST_STYLIST_PER_DAY` = 10, в отчёте денег строка «Стилист автопостинга».

**Условия гейтов, принятые как правила.**
- Во вход модели идут только поля товара (категория, название без бренда и магазина, цвет,
  материалы, принт, силуэт, длина) и погода; магазины — анонимными номерами групп; ни
  пользователей, ни модераторов, ни полей, заполняемых покупателями. Юнит-тест держит закрытый
  список полей. ПД нет, D-05/D-131 не меняются.
- Промпт написан с чистого листа; чужие скиллы не копируются и не упоминаются.
- Текст модели принадлежит нам по условиям API Anthropic, атрибуция не нужна; авторской охраны у
  фразы почти нет, защищаем бренд, не подпись.
- Товары магазинов, у которых в программе Admitad запрещён трафик из мессенджеров, в канал не
  берутся (`AUTOPOST_EXCLUDED_CONNECTORS`; на 07.10 — Gloria Jeans).
- Ответ модели проверяется сервером: вещи из пула, слоты, сезон (`season_ok`), разные магазины;
  фраза — тот же линт, что у подписи, плюс только кириллица, ≤ 8 слов, без «!». Любой сбой —
  образ по правилам без настроения; пост собирается всегда.
- Первую неделю владелец читает фразы в CRM до одобрения; замер — открытия образов из канала и
  установки с меткой канала до/после. Выключатель `AUTOPOST_STYLIST_ENABLED`.

«Что модно сейчас» модель не знает: даёт связность образа и тон; живой сигнал моды — сохранения в
ленте за 30 дней, он уже в подборе.

## D-178 — Креатив образа дня: коллаж вещей на одном холсте, раскладку собирает модератор (2026-10-08)

**Контекст.** Вариант «образ на нашей стоковой фигуре L через цепочку примерки fashn» (утро 08.10)
владелец отклонил после спека; выбран коллаж «вещи на столе» по референсу: пэкшоты внахлёст на
одном вертикальном холсте. Спек §14 `docs/research/tg-autopost-2026-10-07/README.md`; tester и
security approve.

**Решения.**
- Один шаблон образа `look-scene` с холстом 600×900 (2:3) по центру; шаблоны с квадратами под
  отдельные вещи (`look-2/3/4`) сняты. Шаблон сделки не меняется.
- Пэкшоты как в §12 (fashn, 1 кредит ≈ 6 ₽ за вещь) плюс бесплатная локальная вырезка с альфой
  тем же путём, что у шкафа; не вышла — пэкшот на белом.
- Автораскладка по правилам сцены гардероба (`LookStage.tsx`), сдвиги модератора хранятся как у
  `LookItem.layout_*` (дельты `dx/dy/scale/deg/z` долями холста). Редактор «Разложить» в CRM
  открыт только после пэкшотов; «Опубликовать» ждёт `layout_ready` и блокируется при
  несохранённых правках. Та же собранная сцена уходит в приложение (`PostLook.scene_url`).
- Деньги не меняются. Выкат: после деплоя в контейнере бэка `upload_autopost_creatives.py` залить
  `look-scene` и выключить `look-2/3/4` (`--deactivate`), иначе генератор продолжит брать шаблон
  с квадратами и редактор не появится.

## D-179 — Своя картинка у поста автопостинга вместо собранного креатива (2026-10-08)

**Контекст.** Шаблон креатива образа дня владелец назвал «детским» и вместо очередной
перерисовки шаблона попросил другое: собирать картинку для канала в любом редакторе и ставить её
в пост прямо из CRM, а фото вещей для этого скачивать с того же экрана. Спек §15
`docs/research/tg-autopost-2026-10-07/README.md`.

**Решения.**
- В карточке поста (черновик и запланированный, образ и сделка) «Своя картинка»: JPEG или PNG до
  8 МБ, после обработки (EXIF снят, альфа на белое, ≤ 2560 по длинной стороне, JPEG) уходит в канал
  вместо собранного креатива. Подпись, кнопка и диплинк не меняются.
- Своя картинка кладётся поверх собранного креатива (`custom_image_key` рядом с `image_key`), а
  не вместо него: «Вернуть собранный» снимает её без перерисовки, пайплайн пэкшотов и раскладки
  не трогается.
- Пока стоит своя картинка, требования к образу (пэкшоты §12, раскладка §14) не действуют; CRM
  прячет эти блоки. Приложение своей картинки не видит: экран образа показывает сцену и пэкшоты.
- У сделки своя картинка живёт и умирает вместе с креативом (отказ, снятие, удаление аккаунта,
  ретеншн); у образа хранится.
- «Скачать фото»: ZIP с фото вещей образа как они идут в рендер плюс готовые пэкшоты с альфой; у
  сделки одно фото. Шаблоны креативов и генератор не меняются.

## D-180 — Картинка образа дня рисуется GPT по паку владельца (2026-10-08)

**Контекст.** Шаблоны креативов владельца не устроили; картинку, собранную в чате GPT по его паку
`SWAP_DAILY_LOOK_API_PACK` (референс + system/style), он принял. Спек §16
`docs/research/tg-autopost-2026-10-07/README.md`.

**Решения.**
- OpenAI `gpt-image-1` (`images/edits`): на входе референс пака и фото вещей образа, в промпте
  тексты пака и payload из данных поста (день, погода, вещи, фраза стилиста); магазин, цена и erid
  в картинку не идут. Качество `high` (≈ $0.25 за картинку), потолок 5 в сутки, строка «Картинки
  GPT автопостинга» в «Деньгах» по факту `usage`.
- Результат живёт как «своя картинка» поста (§15, D-179): собранный креатив остаётся под низом,
  модератор видит картинку до публикации, брак перерисовывает кнопкой или заменяет своей.
- Автозапуск только кроном образа дня под флагом `AUTOPOST_GPT_IMAGE_AUTO`; внеочередной образ и
  повтор — кнопкой «Нарисовать GPT».
- Новый зарубежный провайдер (OpenAI): ПД не уходит (фото и названия товаров магазинов), риск по
  D-05 владелец принял, как с Anthropic и fashn; маркировки «сгенерировано» в канале нет.
- Тексты и референсы пака лежат в `backend/assets/autopost/gpt/` и правятся только вместе с паком.

## D-181 — Мода в образе дня: справочник, сезонный гайд и тренды недели (2026-10-09)

**Контекст.** У стилиста образа дня шесть строк общих правил и ни слова о сезоне, а пул вещей
отбирается только по сохранениям. Владелец 09.10 решил дать стилисту «понятие моды». Спек §17
`docs/research/tg-autopost-2026-10-07/README.md`, ресёрч `fashion-sources-research.md`, тексты
`stylist-handbook-draft.md`. Гейты 09.10: license-engineer APPROVE с условиями, product-manager
APPROVE.

**Решения.**
- Стилисту: справочник (константа в коде) и сезонный гайд (строка БД, правит владелец в CRM
  «Мода», одна активная версия, прошлые в истории); у вещей посадка, стили, вид материала и тепло.
  Действует всегда, без флага.
- Тренды недели по осям наших словарей (цвет, принт, посадка, силуэт, длина, вид материала,
  стиль): Wordstat РФ (Россия, Москва, Питер, Казань), DataForSEO Google Trends по пяти странам
  Европы, наши сердечки и новинки каталога. Итог `0,55·ru + 0,25·global + 0,10·audience +
  0,10·supply`, пропавший источник отдаёт вес остальным. В payload стилиста блок `trends` (до 6
  растущих значений с вещами в каталоге по погоде, до 3 уходящих) и `recent_accents`; стилист
  возвращает `accents`, сервер оставляет только значения тренда, которые есть у вещей образа.
  Добор до 4 трендовых вещей на группу в пул. Всё за `FASHION_TRENDS_ENABLED` (выкл по умолчанию).
- Выключатель владельца на значение: «не брать» / «брать всегда», живёт между неделями.
- Юр (license-гейт): ПД наружу не уходят, трансграничной передачи нет — за рубеж (DataForSEO)
  уходят только фразы словаря, никогда не поиск пользователей. Wordstat — результат внутри
  продукта: сырые частотности не публикуются и не показываются даже в CRM (только классы и итог).
  DataForSEO ушёл из РФ: риск блокировки учётки (общая с другими проектами владельца) принят,
  совет гейта — отдельный логин и лимит расходов в кабинете; отказ сервиса = штатная деградация.
  Гайд — только выжимка фактов по осям, без цитат, брендов и фото; утверждает владелец. Сторона
  договора с Яндексом и DataForSEO — владелец.
- Эффект смотрим без A/B: акценты на странице «Мода» и метрики канала за 4 недели до и после.

## D-182 — Анкета «Твой мудборд» на лендинге: только собираем и храним (2026-10-10)

**Контекст.** Владелец проверяет механизм «библии персонажа» на первых людях: анкета на лендинге
(`/mood`, для человека «Твой мудборд»), по ответам оператор потом руками собирает коллаж. Это
разовый тест: по нему решаем, переносить ли фичу в приложение. Спека и контракт
`docs/research/mood-2026-10-10/` (`README.md`, `contract.md`), исходное ТЗ там же. Гейты 10.10:
legal-advisor APPROVE с условиями, product-manager и ux-researcher REVISE, учтено.

**Решения владельца.**
- Только собираем и храним: ни генерации, ни моста на бэке, ни полей и статусов оператора, ни
  выдачи результата, ни сигнала оператору. Лимита на число анкет нет.
- Контакт: Telegram-ник и e-mail, оба обязательные; имя; рост; три фото (лицо, профиль, полный
  рост) и одно-два любимых; ответы по ранбуку (направления, драпинг, животные, растения, вопросы,
  среда).
- Дубли не склеиваются: повтор с тем же ником или почтой создаёт новую заявку, CRM помечает её
  «дубль №N». Чужую или отправленную анкету открыть нельзя никак.
- Черновик держится HttpOnly-кукой `swap_mb` (в БД только sha256), без ссылок с токеном и без
  токена в `localStorage`; черновик без сохранений удаляется через 3 дня.
- Срок хранения: фото, контакты и IP согласия — 30 дней с отправки, дальше анкета обезличивается,
  ответы остаются.
- Капча и на создании заявки, и на отправке. CRM: страница «Мудборд» → «Анкеты», только чтение.
- Env только `MOODBOARD_ENABLED` и `MOODBOARD_COOKIE_SECURE`; сроки, версия текста согласия и
  лимиты — константы в коде.

**Юр-условия (legal-advisor 10.10).**
- Фото лица здесь не биометрия, пока их смотрит человек, без распознавания и сверки лиц.
- Согласие — отдельной галкой с «мне есть 18»; хранится время, версия текста и IP согласия.
- Каждый просмотр фото в CRM пишется в журнал (`MOODBOARD_PHOTO_VIEW`); фото видит только
  супер-админ, модератор видит анкету без ника, почты, имени и фото.
- Риск владельца, работу не блокирует: уведомление РКН об изменении сведений (новая цель и
  категория), абзац в политике, канал отзыва согласия (e-mail в тексте галки) и удаление из
  бэкапов.

**Амендмент 14.10 (владелец): новый набор направлений.** Новые доски и паспорта
(`passports-14-styles.pdf`): шесть направлений ранбука сняты, шесть добавлены. Номер направления =
номер паспорта 1–14 = порядок показа. Анкета пока тестовая, живых пользователей нет, поэтому
старые номера не сохраняем. Голоса мирам у новых направлений — черновик, ждёт редактора. Подробно —
спека §3в.

**Амендмент 14.10 (владелец): пакет для генерации в ChatGPT.** Мудборд генерирует ChatGPT, пока
руками в чате, API потом. Решение «ни моста на бэке» от 10.10 отменено: CRM отдаёт супер-админу zip
с текстом для чата (промпт, ответы с текстами вопросов, расчёт моста, паспорта, три мира-кандидата),
анфасом и карточками выбранных животных и растений. Мир выбирает ChatGPT из трёх лучших по ответам,
глядя на анфас; анфас вклеивается в пустую ячейку руками. Промпт прошёл гейт промпт-инженера.
Подробно — спека §10.

**Амендмент 15.10 (владелец): анкета v2.4, миров и весов нет.** Редактор прислал анкету v2.4,
ТЗ интерпретации v1.1, модуль внешности v2.3 и генератор v1.0. Решения: девушку не относим к
мирам, мост и голоса удалены (амендмент 14.10 в части моста и трёх миров отменён); `/mood`
переделан целиком под v2.4 (пять реакций на направление, S1–S7, места со своей атмосферой,
любимые цвета и сравнения у лица вместо драпинга, фото по желанию, главная ассоциация), любой
вопрос можно пропустить; у анкеты есть версия, старые остаются `2.2` и в CRM видны как есть.
Интерпретацию (паспорт из утверждений со ссылками на ответы) делает оператор в ChatGPT по пакету,
девушка видит только «Спасибо». Генерация пока одним коллажем. Её фото в ChatGPT не уходит: портрет
лежит в пакете отдельно, только с её разрешения, и вклеивается руками. Анализ внешности и генерация
по фрагментам — позже. Подробно — `research/mood-2026-10-10/v2-4/README.md`.

## D-183 — Аналитика v2: события привязаны к человеку псевдонимом (амендмент D-34, D-60, D-125) (2026-10-12)

**Контекст.** Внешний аналитик не смог разобрать «что делает ядро»: события приложения по D-34 /
D-60 / D-125 шли без человека, `session_id` = sha256(access-токена)[:16] живёт полчаса, и путь
одного человека из потока не собирался. Спека и гейты — `docs/research/analytics-v2-2026-10-12/`
(legal approve с условиями, security revise → учтено целиком, PM revise, BA approve с условиями).
Это волна 1, бэкенд; клиент (заходы, новые события) едет OTA после.

**Решения владельца 12.10.** События привязываются к человеку псевдонимом. Юр-тексты (Цель 6
согласия, политика) НЕ правятся — риск владельца; письмо в РКН об изменении сведений и
информационное уведомление за ним. Ключи `ANALYTICS_ACTOR_KEY` и `SUBID_KEY` владелец кладёт в env
backend И worker сам.

**Что меняется (амендмент).**
- D-34 / D-60 «поток анонимен, user_id в событиях нет»: в строке может быть `actor_id` =
  HMAC-SHA256(`ANALYTICS_ACTOR_KEY`, "actor:v1:" + user_id)[:24] и `actor_kv` (версия ключа,
  сейчас 1). Считает только сервер (`analytics.emit(actor=…)`, батч — из JWT); от клиента не
  принимается, наружу не уходит (ответы API, JWT, логи, CRM, AppMetrica, Метрика, Admitad).
- Новые колонки `analytics_events`: `actor_id`, `actor_kv`, `episode_id` (заход), `launch_id`
  (холодный старт), `schema_version` (контракт батча), `client_at` (время устройства, только в
  окне [now − 48 ч, now + 5 мин]); частичный индекс (`actor_id`, `created_at`). Миграция
  `7b3e9c1d5a24`.
- Строка с человеком: `session_id` NULL, из props вырезаются `product_id` и `store_id`,
  запуск — в колонке `launch_id`, и не сам он, а ссылка `launch_ref` = HMAC-SHA256(
  `ANALYTICS_ACTOR_KEY`, "launch:v1:" + launch_id)[:16] (правка 12.10 по ревью, security H-1 /
  tester №4: открытый запуск лежит в props строк без ключей рядом с `session_id` = sha256(токена)
  = прежний `subid`, и тот же запуск открытым в строке человека давал цепочку «метка магазина →
  человек»). Без обоих ключей поведение ровно прежнее.
- Партнёрская метка Admitad `subid` = HMAC(`SUBID_KEY`, "subid:" + токен)[:16] — отдельный от
  сессии псевдоним (без ключа — прежний хэш сессии). Событие `shop_out` в `analytics_events`
  больше не пишется: все уходы — `shop_out_clicks` (время до часа, середина часа; id случайный),
  люди — `shop_out_intents`. Сверка с кабинетом по дням не меняется.
- Серверные события с человеком там, где он известен (справочник `SERVER_ACTOR_EVENTS`, тест
  сверяет его с кодом): свайпы Даром (`swipe_right` и новое `swipe_left` — история смахиваний,
  которую таблица `swipe_lefts` держит 3 дня), шаги сделки, загрузка и снятие вещи, примерки и
  покупка, примерки образа (кроме образа дня), гардероб, сердечки и поиск Shop, ленты,
  онбординг, фото в чате. Без человека остаются: SMS и вход, атрибуция, `shop_out_context`,
  `push_send:*`, `tg_*` / `bot_*`, согласия, всё из CRM и учётки `admin:%`.
- Клиентский батч: `episode_id` у события, `schema_version` (1..9) у батча, формат
  `launch_id` / `episode_id` — `^[A-Za-z0-9_-]{8,64}$`. Старые клиенты без них принимаются.
  Новые события `client:episode_start`, `client:feed_switch` (via ∈ header | sheet | chip | cta),
  `client:deck_end`; у них и у `client:ota_update` схема props закрытая.
- D-125 и CRM: активные — ОДНО определение в `backend/app/services/activity.py` (правка 12.10,
  tester HIGH №1), его берут CRM (главная, «Окупаемость») и `liveness_dump.py` /
  `core_users_dump.py`; тест сверки в `tests/test_analytics_v2.py`. Действия: решения Shop
  (`shop_interactions`: сердечко, пропуск, снятие, в шкаф, поиск), уходы (`shop_out_intents`),
  решения Даром из `item_interactions` (90 дней; не `favorites` и не `swipe_lefts`), вещи,
  заявки и принятия, чат, гардероб, свои образы (`daily_on IS NULL`), примерки. Без посевных,
  учёток CRM (`admin:%`) и номеров команды (`activity.TEAM_PHONES`, единственная копия). День по
  Москве; «за 7 / 30 дней» — скользящие 7 и 30 московских дней, включая сегодня. На «Окупаемости»
  `mau` остаётся прежним числом «открывали приложение» (его читает калькулятор), рядом —
  `app_openers` (то же под честным именем) и `active_users` (действиями). «Образов собрано» и
  примерки образа — только `daily_on IS NULL`; смахивания за 7 дней — по событию `swipe_left`.
  Воронка входа считает запуски по `coalesce(session_id, launch_id)`.

**Требования security (12.10), все в коде.**
- Ключи: не короче 32, не равны друг другу и другим секретам; в проде нарушение — громкий
  error и ключ считается не заданным, старт не падает (прецедент крэш-лупа биллинга 02–09.08).
  Привязка включена только при обоих ключах. Отпечатки ключей (первые 8 hex sha256) и флаг
  `actor_enabled` — в строке `swap.startup` у backend и worker.
- Строка без человека не делит с его строками ни session, ни launch, ни episode: открытого
  запуска в строке человека нет (только `launch_ref`), pre-auth строки публичного канала при
  включённой привязке несут тот же `launch_ref` в `session_id`, а не sha256, и без запуска в
  props. Единственное намеренное совпадение — `launch_ref` у несвязанных pre-auth строк и у строк
  человека ТОГО ЖЕ запуска (правка 12.10, tester №8): иначе воронка входа считала запуск, у
  которого часть строк связалась, а часть доехала позже, дважды. С обеих сторон только экраны
  входа и ссылка, посчитать которую без ключа нельзя; токена и метки магазина там нет.
- Props строки с человеком — плоские скаляры (строки ≤ 64, числа по модулю ≤ 10^7, bool), не
  больше 12 ключей, имена ключей только `[a-z_]{1,40}` (правка 12.10, security M-1: иначе данные
  уезжали бы в самом имени); служебные имена (`actor_id`, `episode_id`, `launch_id`, …) в props
  клиента роняют событие. Потолки на человека в сутки (Valkey, фиксированное окно): 300 заходов,
  5000 событий.
- Pre-auth связывание: один раз на запуск, только если в нём был `screen_view` экрана `Code`,
  строки не старше 30 минут и не больше 10; идемпотентно. Ключ «связали» в Valkey ставится после
  коммита успешной привязки или когда у запуска вышло окно (30 минут с первого авторизованного
  батча), а не на первом батче (правка 12.10, tester №3: pre-auth события, доехавшие позже
  первого батча, не связывались никогда).
- Учётка CRM (`admin:%`) человеком не становится ни в батче, ни в серверных `emit(actor=…)`:
  структурно её не пускает `get_current_user` (403 вне `/admin`), вторым эшелоном `emit` смотрит
  уже загруженный в сессию `User` без запроса в базу (правка 12.10, security L-3).
- `/admin/analytics/events` и экспорты не отдают `actor_id`, `episode_id`, `client_at`. Путь
  человека — только ручка супер-админа с причиной и аудитом (волна 3).

**Сроки хранения.** Через 180 дней (`ANALYTICS_ACTOR_RETENTION_DAYS`) со строки снимается
привязка: `actor_id`, `episode_id`, `launch_id` и `client_at` обнуляются (последние два — правка
12.10, security L-1: по ссылке на запуск и точному времени устройства отвязанные строки снова
собирались бы в путь), `actor_kv` = 0 («была привязана»); набор полей один —
`analytics.DETACH_VALUES`. Строки с человеком (в том числе отвязанные) и строки с `session_id`
удаляются через 365 дней (`ANALYTICS_SESSION_RETENTION_DAYS`). Удаление аккаунта в той же
транзакции отвязывает все строки человека (`actor_kv` = 0, строка дожидается годовой чистки).

**Смена ключа `ANALYTICS_ACTOR_KEY`** (правка 12.10, security M-2). Под новым ключом старые
строки человека не находятся ни путём человека, ни удалением аккаунта, поэтому их отвязывают:
ночной ретеншн снимает привязку со строк ЛЮБОГО возраста, у которых `actor_kv` не 0 и не текущая
версия. Процедура: (1) поднять `analytics.ACTOR_KV` в коде на единицу; (2) выпустить бэк и в тот
же выкат положить новый ключ (`openssl rand -hex 32`) в env backend И worker; (3) сверить в
строке `swap.startup` обоих новый отпечаток ключа и новый `actor_kv`; (4) ближайшая ночь
ретеншна отвязывает строки прежней версии. Между выкатом и этой ночью удаление аккаунта не
находит строки человека под старым ключом — окно не больше суток. Ссылки на запуск
(`launch_ref`) и `session_id` pre-auth строк тоже считаются от ключа: запуски, начатые до смены,
в воронке входа могут посчитаться дважды — один раз, на день смены.

**Выкат.** Бэк с миграцией → владелец кладёт `ANALYTICS_ACTOR_KEY` и `SUBID_KEY` (по
`openssl rand -hex 32`, разные) в backend и worker и сверяет отпечатки в `swap.startup` → OTA
клиента волны 1. До ключей всё работает как раньше; смена `ANALYTICS_ACTOR_KEY` потом рвёт
связь со старыми строками — менять вместе с `analytics.ACTOR_KV`, по процедуре выше.

**Волна 2 (12.10, бэкенд; клиент — следующей OTA).**
- Новые события, схемы закрытые: `client:product_open {source}` (заменяет `shop_card_tap`; старые
  бандлы шлют прежнее, отчёты считают объединение — одно открытие даёт ровно одно из двух),
  `client:tryon_photo_picked {source, subject}`, `client:look_tryon_result_viewed {partial}`,
  `client:chat_open {role}`; таргет `kids_chip` у `client:tap`; `sw_shop` / `sw_kids` / `sw_free` в
  `client:session_end`. Id товара, магазина, вещи и сделки — ни в одном.
- Схема props у каждого клиентского типа (`analytics.CLIENT_PROP_SCHEMAS`, follow-up security
  M-1). Строка с человеком: незнакомый ключ вырезается со счётом в drop-логе (новое поле в бандле
  не теряет событие и не попадает в строку), неверный тип или значение вне перечисления роняют
  событие, ПД-ключ — тоже, до схемы. Для типов волны 1 это смягчение: лишний ключ раньше ронял
  событие, теперь вырезается. Без ключей схема действует только у типов с D-183.
- Pre-auth связывание идёт в базу только при отметке публичного канала «у запуска есть строка
  экрана `Code`» (Valkey, ключ по `launch_ref`, 30 минут; tester LOW).
- Платёжные события несут человека с волны 1 (`tryon_purchase_initiated`,
  `tryon_purchase_completed`), props — канал и ключ пакета, без сумм.
- `core_users_dump.py` с ключом считает `actor_id` тем же кодом, что бэк, и заполняет поля из
  событий приложения; сам псевдоним в выгрузку не уходит. Раньше выката D-183 строк с человеком
  нет — это сказано в `meta.no_data`.

## D-184 — Образы по знакам зодиака: рубрика канала рядом с образом дня (2026-10-16)

**Контекст.** Роадмап владельца от 12.10 («SWAP: образы по знакам зодиака»): четыре этапа с
гейтами по метрикам, первый публичный — рубрика в Telegram-канале со старта сезона Скорпиона
23 октября. Это первая «призма» нового акцента продукта (шкаф, мудборд, звёзды, стилист).
Спека — `docs/research/tg-autopost-2026-10-07/README.md` §18; гейты 16.10: PM revise (учтено),
BA и UX approve с условиями (учтено).

**Решения.**
- Новый вид поста `zodiac_look`: тот же путь, что у образа дня (стилист Opus, пэкшоты, GPT-картинка,
  одобрение в CRM, диплинк), общая очередь канала (окно 09–21 МСК, пауза 2 ч, после образа дня
  своего дня), один автоматический пост в день, один живой пост на знак. Сезонный пост сгорает в
  конце своего дня, остальные через 2 дня.
- Профили 12 знаков — JSON в репозитории (палитра, материалы, стили, формы, исключения, правило
  hero-вещи, архетип своими словами), правка через PR, линт при загрузке. Скор вещи под знак по
  весам роадмапа (стиль 0.5, материал 0.3, цвет 0.2) на существующей разметке Sonnet; доразметка
  каталога через Gemini из этапа 0 не делается. Исключения знака — жёсткий фильтр, скор — бонус.
  Без hero-вещи (скор ≥ 0.5) пост рубрики не собирается.
- Расписание: сезонный пост в день смены знака плюс «знак дня» по дням недели из env
  (`AUTOPOST_ZODIAC_WEEKDAYS`, по умолчанию пятница) по ротации знаков; крон за
  `AUTOPOST_ZODIAC_ENABLED` (владелец 16.10: **включён по умолчанию**, крон делает только
  черновики) и общим `AUTOPOST_ENABLED`; ручная кнопка в CRM работает всегда.
- Владелец 16.10: пост рубрики, собранный кнопкой, уходит в канал сразу после одобрения (как
  внеочередной образ; его путь: собрать → проверить → картинка GPT → тест в служебный чат →
  опубликовать); посты крона идут общей очередью с окном и паузой. Потолков на ручную сборку нет
  (security M-1 отклонён, риск владельца).
- Знак — от календарной даты поста, не от даты рождения: ПД нет, юр-текстов не касается.
- ФЗ-38: пост рубрики того же класса, что образ дня по D-175 (без магазинов, цен, маркировки),
  риск владельца, D-175 распространяется на `zodiac_look`.
- Шрифт глифов знаков — подмножество Noto Sans Symbols (OFL), лицензия рядом с файлом.
- Вне скоупа навсегда: гороскопы и прогнозы (линт слов в архетипах, шаблонах и mood), асцендент,
  откровенные образы, бренды и цены. Этапы 2–3 роадмапа (знак в приложении, Венера) — отдельными
  решениями после гейта 1→2 (медиана пересылок рубрики против образа дня, ≥ 8 постов, 4–6 недель;
  пересылки владелец вносит руками).

**Открытое за владельцем.** Дни недели автопоста (один или два в неделю), выборочная проверка
разметки перед стартом, пороги гейта 0 после первого замера покрытия в CRM.
- Владелец 16.10 (вечер), по первому живому посту: подпись называет фирменные цвета знака, поэтому
  главная вещь образа обязана быть в одном из них (`colors`), база (`neutrals`) в подпись не идёт;
  пост без вещей в цветах знака не собирается. У рубрики свой промпт и референс картинки GPT в
  ночном тоне, отличный от образа дня.

## D-185 — Прогон HARD RULE #5 от 2026-10-19: решения по находкам (2026-10-19)

Прогон по всему `main` @ `0de79ea` (первый после 24.09): 0 CRITICAL, 1 HIGH, 20 MEDIUM, tester
BLOCK. Отчёт — `docs/security-review-2026-10-19.md`. Владелец решил:

- **HIGH H-1 (перебор кода входа пачкой запросов)** закрыт: бюджет попыток списывается атомарным
  `INCR` до сравнения, окно по адресу на `/auth/verify`, окно по подсети на `/auth/request-code`;
  вместе с `ActiveUser` на `POST /items` и `/resubmit` (забаненный не гоняет платную модерацию).
  Правка в `feat/new-accent`: **всё делается только в этой ветке, в `main` вливает владелец сам,
  когда закончим**, отдельных fix-веток не заводить.
- **Платные кнопки автопостинга в CRM без потолка** (`autopost_*_per_day = 0`, любой
  `ModeratorUser`) — оставить как есть, принятый риск; подтверждает решение 08.10.
- **`/auth/request-code` без капчи и глобального дневного потолка** — оставить: окна по адресу и
  подсети плюс суточный потолок на номер достаточны.
- **Переписка и фото чата удалившегося** хранятся 90 / 30 дней после сделки (ретеншн чата, D-80),
  а privacy обещает удаление «вместе с учётной записью» — правим **текст под код**, вместе с
  остальными юр-доками в конце 2.0.
- Два падающих теста «Звёзд» на `main` — чинятся после вливания `feat/new-accent`.
- Остальные MEDIUM (автопостинг: удаление чужого сообщения канала через `mark-published`;
  регэксп 2MOOD; отзыв трансграничного согласия и модерация Даром; фото снятых вещей в публичном
  бакете; чат без рейт-лимита; аудит просмотра ПД в CRM; анкета мудборда без часового потолка
  патчей; `transaction_per_migration` и дрейф схемы) — отдельный поток правок в DoD волны 0
  (`docs/research/new-accent-2026-10-13/07-wave0-spec.md`).

## D-186 — Гейт закрытия SWAP 2.0: решения владельца (2026-10-26)

Сверка 2.0 с планом и гейт по всей версии (tester + четыре линии security) — `docs/security-review-2026-10-26.md`,
`docs/research/new-accent-2026-10-13/30-v2-build-audit.md`. Владелец решил:

- **Версия 2.0.0**; ревью сторов — силами сторов; OTA со стеной на 0.1.x публикуется до релиза (из `cde83d8`
  плюс патч, `releasing.md`); пуш дня релиза — делать (адресаты пишет m20).
- **Деньги и доступ.** Образ дня у Basic и Pro тратит бюджет тарифа, сверх недельной части — «Из любимых»;
  субботний образ Pro берёт бюджет всего срока (последние субботы у ежедневной могут остаться без видео —
  принято); очередь Pro и примерка целого образа сняты с тарифа; видео недели — только Pro.
- **«В шкаф» = «эта вещь у меня есть»**: вещь уходит в «Мои», сердце снимается; `in_wardrobe` у товара — только
  её вещи (`OWN`). Вещь, которую «Сегодня» само кладёт в Шкаф, получает сердце с признаком системного
  (m21, `shop_favorites.by_system`): видно в «Из магазинов», лента на нём не учится.
- **Выход на сервере** и «Выйти на всех устройствах» (`POST /auth/logout`).
- **Маркировка рекламы на шторке перехода** может не успеть отрисоваться до догрузки — риск владельца.
- **Юр-тексты 2.0** — в существующих документах, версия согласий `1.0` (повторно галки не показываем, D 27.08);
  оферта 2.0 вступает с публикации; одна галка на входе = ПД + геолокация + передача за рубеж (13–14.10).
- Удаление даты рождения — только в «Что учитываю в образах».

## D-187 — Видео образа: сжатие ffmpeg на воркере и предзагрузка на входе (2026-11-03)

Вход 30.10 (iPhone): видео образа было готово и дошло до раскрытия (`reveal_shown kind=video`), но не
заиграло — fashn отдаёт 5 с 720p на ~18 Мбит/с (11,5 МБ), на мобильной сети ролик не успевал начаться.
Кодек обычный (H.264 Main), отдача `uploads.` по `Range` — 206. Владелец решил:

- **Сжатие на воркере** (`services/video_compress.py`): H.264 CRF 26, `faststart`, без звука и метаданных —
  1,1 МБ при SSIM 0,97. Не вышло (нет бинаря, сбой, дольше 60 с, не меньше исходника) — льём исходник.
- **ffmpeg из Debian в `Dockerfile.worker`** (гейт license 03.11 — approve): сборка с libx264, бинарь
  под GPL-2.0+, вызывается отдельным процессом без shell, только `file` на входе. Обязательств нет,
  пока образ не распространяется: **образ воркера — только в приватном контуре Coolify**, не в публичный
  registry и не подрядчикам; `/usr/share/doc/*/copyright` не вычищать. Пересобирать с обновлениями
  безопасности Debian. Патенты H.264 (Via LA): бесплатные ролики короче 12 мин — без роялти. 152-ФЗ:
  обработка локальная, новой передачи нет.
- **Предзагрузка на входе**: экран ожидания качает готовый ролик в кэш и раскрывает образ, когда файл
  на телефоне (не дольше 20 с, потом — по ссылке); раскрытие удаляет файл при уходе.
- **Лицо в ролике** («фильм ужасов», владелец 03.11; «побольше движений», 04.11): подсказка без шага и поворота
  головы — двигаются тело, руки и одежда, голова и лицо на месте; `end_image` = исходный кадр (лицо закреплено
  с двух концов, ролик — бесшовная петля). Живой генерацией не проверено — смотрим на первых входах.
- **«Сегодня»** (04.11): готовое видео играет всегда и по кругу у любого образа, без «один раз за образ».
- Открыто: ИИ-метка в самом ролике (как XMP у коллажа) — не ставится.

## D-188 — Обмен refresh-токена переживает перезапуск OTA (2026-11-04)

Прод 30.10, 03.11, 04.11 (три `token_reuse` на 79 успешных обменов): сервер обменял токен, JS тут же
перезапустился по OTA, новый токен не дожил до хранилища, и следующий запуск через секунду предъявил
старый. Это читалось как кража: все сессии человека закрывались. Прямого подтверждения телеметрией нет,
совпадают сценарий и задержка. Владелец решил:

- **Сервер** (`auth_service.rotate_refresh`): повтор токена в первые 30 с после обмена из той же подсети
  (`ip_bucket`) получает новую пару без отзыва. Окно считается от первого обмена, повторы его не продлевают.
  В Valkey лежит только хэш подсети и только 30 с, каждый такой повтор пишется в лог с id человека. «Выйти на
  всех устройствах», удалённый аккаунт и отозванная семья окно не обходят, «Выйти» гасит предъявленный токен.
- **Принятая цена** (гейт security 04.11, approve): вор с копией токена в той же подсети за те же 30 с получает
  свою ветку сессии. Детектор её позже не поймает, а живёт она, пока её обменивают, до «Выйти на всех устройствах».
  По той же причине обычный «Выйти» через токен-потомок не гасит родителя в оставшиеся секунды окна. В окне
  можно получить несколько пар (лимит обменов 30 за 5 минут на адрес): прав это не добавляет, а повтор,
  потерявший и свой ответ, не теряет сессию. Привязка к подсети держится на `TRUST_PROXY_HEADERS=true` в проде.
- **Клиент** (`holdRefreshForReload`, `OtaReloadHost`): перед `reloadAsync` новые обмены встают на паузу, а
  начатый дожидается записи, не дольше 3 с. Перезапуска не было — пауза снимается.
- **Порядок выката**: сначала бэк, потом OTA. Сама OTA с правкой применяется старым кодом, и от гонки в этот
  раз защищает только сервер.
- Смена сети в момент обмена (Wi-Fi на LTE, другая подсеть) по-прежнему закрывает сессию: не стали
  ослаблять детектор кражи.

## D-189 — Сквозной paywall и лимит бесплатного Шкафа (2026-11-04)

Владелец: на действии нигде не говорим, что надо платить или что кончилось, а сразу ведём на экран выбора. Гейты
PM, BA, ux: revise, правки внесены.

- **Точки**: примерка в ленте и на карте знака, мудборд (результат и экран сборки), Нить, Шкаф. Вход один, `lib/paywall.ts`.
  Не открывается: демо-логин и выключенная касса (`access_on=false`, вести некуда), сбой самой генерации, первые 2 минуты
  после ухода на оплату (короткое сообщение, иначе только что оплатившая увидит просьбу оплатить снова).
- **Экран**: новые поводы `mood`, `stylist`, `wardrobe` в трёх закрытых наборах. Заголовок про то, что откроется. Basic
  видит только Pro и пакеты. Pro на потолке мудборда и Нити: экран с датой или «Нить ответит завтра», без оплаты.
- **Кнопки**: без счётчиков и дат, всегда активны. После оплаты действие само не запускается.
- **iOS**: кассы нет, короткое «Открываю Telegram, там выберешь доступ» и сразу переход (уточняет решение 23.10).
- **Нить**: отказ кодом `stylist_limit` до записи вопроса и платного вызова, текст остаётся в поле. Кризисный текст проходит
  раньше лимита. Basic сверх 60 больше не получает короткий ответ (`short` остался у Pro сверх fair-use). Лимит 60 в день у Pro
  ведёт на экран «Нить ответит завтра».
- **Мудборд, бесплатный**: первый коллаж и 1 перерисовка за 90 дней (`mood_builds_per_window=2`, было 3). Кто уже потратил
  больше, сразу получает экран, без уведомления.
- **Шкаф, бесплатный**: до 5 своих вещей (`FREE_OWN_ITEMS_MAX`, «Мои»: снятые и «В шкаф»), для бесплатных это отменяет D-142.
  Сердечки, вещи внутри образов и сами образы не считаются. Кому больше 5, ничего не удаляем; удалила вещь — место освободилось;
  суточные квоты остаются у всех. Проверка без лока, до квоты и заливки: партия идёт по одному, лишняя вещь от параллельных
  запросов дешевле лока на время заливки.
- **Лента**: готовая примерка сама перелистывается, если вещь ещё на экране, нет касания, шторки и поиска. Иначе карточкой.
- **Выкат**: сначала бэк, потом OTA, иначе на iOS новый повод получит 422.
- **Примерка собранного образа в подписке** (владелец 04.11): одна фотография = одна примерка, сколько бы вещей и вызовов fashn
  ни было. Порядок: тариф, пакет примерок, старый остаток пакета образов, экран доступа. Отдельной бесплатной примерки образа и
  промо больше нет (`wardrobe_tryon_free_looks` в списании не участвует). Неполный успех бесплатен, как и был. Цена принята: один
  вызов ≈ 13 ₽, образ до 3 вызовов; в журнале расхода лишние вызовы идут с `funding='incl'`, бюджет их не считает, а отчёт о
  деньгах видит. Pro, потративший все 10 на образы из 3 вещей: +20 вызовов ≈ +260 ₽ при средней марже ≈ 108 ₽. Оферта: редакция 2.1 от 4.11 (1.5(в), 3.1, 3.4; гейт legal approve с
  правками), купившие пакет образа до этой даты могут по заявлению тратить его первым или вернуть деньги.
- **Открыто**: строка про Шкаф в `PLAN_INCLUDES` и оферте при следующем юр-проходе («без потолка» запрещено). «В шкаф» считается
  в лимит, но бонусов за вещь не даёт (как с 26.10).

## D-190 — Нить разговаривает, а не сразу собирает образы (2026-11-05)

Владелец: на «Привет» Нить лезла в Шкаф и показывала скелетоны разбора. Причины: статус «Смотрю Шкаф» и плитки появлялись до
разбора вопроса, а `task=chitchat` всё равно шёл в сборку образов и тратил живой ответ.

- **Приветствие и «спасибо» целой репликой** (`check.small_talk`): ответ сразу, без модели, без списания, и при нуле ответов тоже.
- **Прочая болтовня** (`chitchat` из разбора): только текст, без образов и без списания живого ответа.
- **Экран**: пока вопрос не разобран, «Думаю» без плиток. Плитки только когда образы правда собираются.
- Живой eval не гонялся (платный); текст ответа на болтовню от модели на проде не проверен.

## D-191 — Суточная Нить и мягкий лимит: говорим, когда вернётся, и даём открыть сейчас (2026-11-16)

Владелец после ресёрча спроса (`docs/research/audience-demand-2026-11-15`): не упираем человека в экран оплаты, а мягко
подводим; ограничение Нити суточное, а не на срок. Заменяет в D-189 пункт «Нить» и запрет говорить «закончилось» для Нити;
для образов и примерок D-189 действует до фазы 2 того же плана. Спека и ход работ: `SPEC-0-1.md` в папке ресёрча.

- **Счёт**: живые ответы Нити в сутки: бесплатно 5, Basic 15, Pro без потолка в интерфейсе (мягкий порог и технический
  потолок остались). Сутки местные, по городу из профиля; без города по Москве. Смена города не даёт больше двух суточных
  лимитов за 24 часа. Первый вопрос новичка считается как обычный.
- **Состояние вместо экрана оплаты**: поле закрыто, набранное остаётся, над ним «Нить снова ответит завтра» (или «через N ч»,
  если до полуночи меньше 6 часов) и кнопка «Открыть сейчас» на экран доступа с поводом `stylist` (на iPhone прежний переход
  в бот). Быстрые вопросы работают. У Pro на потолке и при выключенной кассе кнопки нет. Сам экран доступа не открывается.
- **Замер**: серверное `limit_hit` раз в сутки на человека, клиентские `client:limit_shown` и `client:limit_choice`; повод
  оплаты пишется в строку платежа (`payments.trigger`, m22) и доезжает до событий выдачи.
- **Вход «с чем носить»**: первая подсказка Нити открывает выбор вещи (снять, галерея, Шкаф, сохранённое в магазинах);
  вопрос про товар магазина идёт контекстом `product`; угаданное «С чем носить пальто» со входа снято. При пустом Шкафе
  свой набор подсказок и кнопка «Прислать фото вещи».
- **Оферта**: строка Basic в п. 2.2 уже «15 ответов Нити в день» (условия только улучшились, 10 дней ждать не нужно);
  подтверждается редакцией 2.2 в фазе 2.
- **Выкат**: всей переделкой сразу, совместимость со старым клиентом не держим (владелец 16.11).

## D-192 — Мягкий экран исчерпания для примерки и образа на фото (2026-11-16)

Владелец (SPEC-2, шаг 6, макеты Д13–Д15 на холсте v119): не прыгаем на экран оплаты, а говорим, когда вернётся, и
даём открыть сейчас. Заменяет D-189 для примерки вещи и образа на фото; для образа под знак, мудборда, Шкафа и
примерок Basic и Pro внутри срока D-189 остаётся. Продолжает D-191 (Нить).

- **Шторка поверх экрана, где кончилось** (`LimitSheetHost`, вход `openLimit` в `lib/paywall.ts`): заголовок с датой
  («Примерки снова будут 3 декабря», «Новый образ на тебе в понедельник», у Basic и Pro «Новые образы на тебе будут
  …»), тёмная «Хорошо» первой, контурная «Открыть сейчас · от N ₽» второй на прежний экран доступа с поводом
  `tryon_out`. Цена «от» из каталога кассы: примерку открывают пакет и срок, образ на фото только срок.
- **iPhone**: без цены, под кнопкой «Откроется Telegram», дальше прежний переход в бот. **Pro** на бюджете образа и
  выключенная касса: только «Хорошо».
- **Даты** с сервера: `features.tryon_next_at` (конец 30-дневного окна бесплатной), `look_on_me_next_at`,
  `look_next_at`. Даты нет — прежний экран доступа.
- **Третий выход** (владелец: оставляем): у бесплатной, пока награда недели не взята (`features.look_bonus_open`),
  на шторке образа «Снять вещь ›» в Шкаф.
- **Где**: лента, карточка знака (примерка вещи магазина), конструктор образа и его шторка примерки, Нить «На мне».
- **Замер**: `client:limit_shown` и `client:limit_choice` с частью `tryon` или `look`; отказ сервера пишет прежний
  журнал ошибок (`tryon_no_credits`, `stylist_on_me_limit`).

## D-193 — Оферта 2.2: объём образов по новой цене, автообраз Pro не трогает утра (2026-11-16)

Владелец (SPEC-2, шаг 7): «до 20 / до 32», строка про Шкаф, автообразы Pro с объёма. Юр-гейт legal-advisor: revise,
правки внесены.

- **Состав**: Basic до 20 новых образов на фото, Pro до 32 (образ из 2+ вещей одна единица, из одной две); в оба
  тарифа «Шкаф без ограничения числа вещей (с суточным лимитом добавления)». Строки одинаковые в `PLAN_INCLUDES`
  (экран, сайт, бот) и п. 2.2 оферты; `scripts/check_prices.py` сверяет их, расхождение роняет preflight.
- **Автообраз Pro в чате** с объёма, но не рисуется, если после него не останется по единице на каждое утро до
  конца недельной части (`on_me._morning_reserve`), и только пока включено «Образ на мне каждое утро». Так 2.2 не
  ухудшает условия и вступает с публикации (п. 9.1).
- **9.2**: улучшения новой редакции применяются к уже оплаченным срокам, если редакция это прямо говорит; 2.2 говорит
  про объём образов и видео.
- **Риск, принятый владельцем**: при откате на цепочку (`TRYON_LOOK_MODE=chain`) образ снова дороже, и «до 20 / до
  32» без компенсации станет неправдой. На откат платящим образ считаем по одной единице за наш счёт или выпускаем
  новую редакцию (гейт предлагал «от 10 до 20», владелец оставил «до»).

## D-194 — Предохранитель бесплатных, примерки по номеру, стоп-правило (2026-11-16)

Владелец (SPEC-2, шаг 8): «1 — ок, 2 — ок, 3 — ок».

- **Предохранитель** (`services/free_guard`): общий счётчик кредитов fashn на бесплатных за московские сутки в
  Valkey, потолок 200 (≈ 1 200 ₽). Считает воркер по строке журнала расхода; вход (свой журнал), платных и пакеты
  D-55 не считает. На потолке бесплатные примерки, знак, «На мне» и образ на фото стоят до полуночи (образ дня
  вещами), шторка шага 6 «На сегодня примерки закончились у всех. Завтра снова будут»; владельцу одно сообщение в
  Telegram. Valkey недоступен — не паузим.
- **Выключатель** `FREE_FASHN_ENABLED` (env backend и worker): `false` = потолок ноль.
- **Примерки по номеру**: окно и расход в `free_grants` (`tryon_anchor`, `tryon_window`, `tryon_spent`), решает
  больший расход из аккаунта и номера; возврат при сбое вычитает.
- **Стоп-правило**: крон 10:25 МСК, вчерашний расход на бесплатного активного выше 10 ₽ — сообщение владельцу;
  выключает он сам. Опознание устройства не строим (новый идентификатор, политика, юр-гейт).

## D-195 — Пуши «снова доступно» и молчащим, без тишины (2026-11-16)

Владелец (SPEC-2, шаг 9): тексты и получатели «ок»; «тишина никогда, всегда пытаемся заманить обратно».

- **Окно** 10:00–10:59 по городу, не больше одного такого пуша в сутки и не в день утреннего; всем с разрешением на
  пуши и общим согласием (не только включившим утренний). Крон `workers/nudge_push` каждые 15 минут.
- **«Снова доступно»** (G2): Нить — утро после «на сегодня всё» («Нить снова отвечает»); примерки — день, когда
  вернулись («Примерки снова есть»). Не чаще раза в 3 дня. Метки в Valkey (`nudge:back:*`).
- **Молчащим** (G3): активировалась (вопрос Нити, реакция на образ, вещь в Шкафу или действие в ленте) и не
  открывала приложение: 2-й день «Что надеть сегодня?», 7-й «С чем носить на этой неделе?», дальше каждые 7 дней по
  кругу, третий текст «С чем носить новую вещь?». Тишины нет.
- Политика, Цель 11: дописаны напоминания о возвращённом и приглашения вернуться.

## D-196 — Страница эксперимента в CRM: определения семи чисел (2026-11-17)

Владелец (SPEC-2, шаг 10): первая ценность — «любое»; макет не рисуем, «сразу»; платящих показываем и за 14, и за
30 дней (вопрос «не понял» снят двумя колонками).

- **Где**: CRM «Аналитика → Эксперимент» (`/analytics/experiment`), ручка `GET /admin/analytics/experiment`
  (модератор, только агрегаты), расчёт `services/experiment_analytics.py` поверх `cohort_analytics.load` (правила
  D-191: кого считаем, неделя регистрации по Москве, местные дни, только созревшее, «k из n», Уилсон, «мало» < 50).
- **Определения**: ценность — в первые 24 часа образ на себе, ответ Нити или готовый коллаж; активация — сообщение
  Нити в дни 0–2 (быстрые вопросы сервер от своих не отличает); возврат D1, D7, окно 6–8 и «с пуша» — как D-191;
  привычка — действия в 3+ разных дня из дней 1–7; лимит — из упёршихся (`limit_hit`, любая часть) возврат назавтра
  и оплата в 7 суток, только у кого 7 дней после упора прошли; платящие — до конца 14-го и 30-го дня; расход и
  выручка на человека за первые 7 суток, платная — заплатила в эти сутки.
- **`limit_hit` образа и примерки** (`services/limit_hits`): пишется в отказах «На мне» и примерки, раз в местные
  сутки на часть, своей сессией (отказ откатывает запрос).

## D-197 — Мудборд v4: тест 4 как анкета, OpenAI вместо Higgsfield, тройка (2026-11-20)

Владелец, `docs/research/moodboard-v4-2026-11-18/SPEC.md` шаги 1–9, согласовано по шагам 18–20.11.

- **Анкета и вход**: тест 4 (28 стилей, «о себе», границы) — анкета мудборда и вход `flow=4`; фото в конце,
  три слота (лицо прямо, лицо в повороте, в рост), всё пропускаемо. Вход 3 и колода убраны.
- **Рисование**: OpenAI (Responses API, `store=false`), одна беседа: замысел функцией `save_plan`, затем три
  картинки. Higgsfield и разбор коллажа в Anthropic больше не вызываются. Мостик к вещам — по замыслу (шаг 3).
- **Деньги (шаг 5)**: единица — тройка (засчитана при 2–3 из 3); бесплатно тройка входа и пересборка раз в 90 дней —
  на номер; Basic 2 тройки за 30 дней, Pro 2 в неделю; на человека 2 тройки и $1.5 в сутки; сервис $30 в сутки
  (с 80 % бесплатные ждут, сигнал владельцу на 70 и 100 %). Оферта 2.3.
- **Согласие (шаг 6)**: одна галка ПД входа ставит и «Примерку на моём фото», и «Моё фото в мудбордах» (`mf-3`,
  получатель OpenAI) — одной строкой журнала. `CONSENT_VERSION` 1.0 → 2.0 вместе с шапкой `community-rules.md`:
  прежние пользователи один раз видят «Мы обновили приложение»; явного прежнего «без моего фото» эта галка не
  перебивает, форма 0.1.x новых целей не трогает. Отзыв «Моё фото в мудбордах» удаляет её фото мудбордов (копия
  фото в рост для примерки живёт по цели примерки). Документы: согласие, политика, ToS и правила рекомендаций 2.1,
  правила сообщества 2.0, оферта 2.3.
- **Принятые владельцем риски** (legal 18.11 советовал иначе): одна галка вместо отдельной отметки на фото лица;
  хранение у OpenAI до 30 дней для контроля злоупотреблений без досрочного удаления; рост и ответы анкеты — без
  отдельной отметки; фото в рост — сразу и фото для примерки. Higgsfield остаётся в текстах, пока у него лежат
  прежние изображения; убирается следующим юр-проходом.
