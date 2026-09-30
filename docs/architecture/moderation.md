# Нейромодерация — архитектура

> **Сверено с кодом 2026-09-29.** Построено целиком: описание работающей модерации вещей линии «Даром». Не построена только Фаза 2 из [moderation-rework-spec.md](moderation-rework-spec.md) (opus-эскалация). Товары SWAP Shop эту модерацию не проходят.
>
> Как SWAP решает, попадёт ли загруженная вещь в ленту. Источник правды — код в
> [`backend/app/services/moderation.py`](../../backend/app/services/moderation.py) (провайдеры + промпт + схема),
> [`backend/app/services/moderation_service.py`](../../backend/app/services/moderation_service.py) (лестница решений),
> [`backend/app/workers/moderation.py`](../../backend/app/workers/moderation.py) (ARQ-задачи). Решения ТЗ — [DECISIONS.md](../DECISIONS.md)
> (D-05 провайдер/trans-border, D-27 порог, D-29 провайдер альфы, D-44 группы, D-53 «сопоставлять, а не угадывать», D-56/D-71 бельё/носки/купальники, D-70 качество кадра, D-83 детская ветка, D-104 мужское, D-105 порванное, D-114 правка текста). Лестница — B-53. Правки **поведения** модерации —
> HARD RULE #1 gate (`product-manager` + `business-analyst`/`license-engineer`); этот файл — документация текущего.

---

## TL;DR

1. Загрузка фото → `Item(PENDING)` → ARQ-задача `moderate_item`.
2. **Сначала** дешёвый текст-скрин (Claude Haiku, `_TEXT_MODEL`): название, описание, заметка о состоянии + имя атомарной категории как подсказка. Режет запрещёнку (в т.ч. бельё/носки/купальники по однозначным словам, 18+), контакты, продажу до дорогого vision-вызова. Если правили только текст живой вещи (фото и категория те же) — на этом всё, vision не зовётся (D-114).
3. **Vision-лестница** (Claude Sonnet 5, forced tool-call, ≤5 фото за раз): основное чтение → ретраи транзиентов → одно focused-перечтение при неуверенности. Игрушки и книги идут детским промптом (D-83).
4. **Оси решения по порядку**: запрещёнка/не-предмет → требование человека → M0 (вещи заявленной группы нет) → мульти-айтем → мужская вещь (D-104) → порванная (D-105) → мисматч группы (D-44) → атомарная сверка (D-53) → качество кадра PHOTO_UNCLEAR (D-70) → оценка состояния.
5. Итог → `ACTIVE` (в ленте) / `REJECTED` (с причиной) / `NEEDS_REVIEW` (ручная очередь). Владельцу — WS `item:moderated` и пуш `item:moderated:{active|rejected|needs_review}` (D-129).
6. Исчерпание пайплайна → **человек**, никогда fail-open (junk не должен авто-проходить).

Баланс/приватность: в **vision-вызов** за рубеж уходят только байты фото + подсказка-ГРУППА (на focus-пассе ещё санитизированный лейбл вещи) — ни одного поля юзера, ни заявленного состояния (D-05, ст.12 152-ФЗ). **Текстовые Haiku-вызовы** уносят название, описание, заметку о состоянии и имя категории из справочника (амендменты D-05 в D-53 и по обращению #150); owner-action по `privacy.md`/`pd-consent.md` («передаётся только изображение») в D-53 записан открытым. Egress — через KZ-прокси ([egress-proxy.md](../operations/egress-proxy.md)).

> **⚡ Фаза 1 rework (D-53, 2026-07-14, спек: [moderation-rework-spec.md](moderation-rework-spec.md)).** Поверх описанного ниже добавлены: **направленный вердикт** `declared_group_match` (main/other/no_match/unclear + своя уверенность) с анти-hedging калибровкой; **ось M0** (m==0 + no_match@≥0.70 → recoverable мисматч за 1 вызов, анти-петля `zero_match_repeat`→человек, KIDS-гард, Haiku-корроборация текстом `detect_group_in_text`, двойная подсказка группа+атомик); **кодовый атомарный пост-чек** (кейс Юбки↔Шорты: токен-лексикон + 12 пар из фактического прайса, `category_service.py`; сейчас пар 30, см. ось 8); **PHOTO_UNCLEAR** оживлён + `photo_issues[]`-подсказки на карточке (гейт серьёзности и «один раз за жизнь вещи» из спека сняты хард-баром D-70, см. ось 9 ниже); **пер-осевые пороги** (счёт 0.70, M0 0.70, показ подсказки 0.75; реджект-порог group-мисматча 0.80 не снижен); `needs_review` сужен до пограничной запрещёнки; остаток `count_uncertain` → чипы/named-re-assess (человек только при пустых лейблах), named-пасс проходит анти-inflation оси; все пути к человеку тегированы `fallback`; `item_max_resubmits` 2→3. Kill-switch'и: `MODERATION_ZERO_MATCH_ENABLED` / `_ATOMIC_CHECK_` / `_PHOTO_UNCLEAR_`. Позже между мульти-айтемом и мисматчем группы встали оси D-104 (мужское) и D-105 (порванное); актуальный порядок — раздел «Оси решения».

---

## Провайдеры и kill-switch

`make_moderation_provider(settings, storage)` — единственная точка выбора; `neuro_provider` — рубильник:

| `neuro_provider` | Провайдер | Роль |
|---|---|---|
| `stub` | `StubModerationProvider` | dev/test дефолт + прод-рубильник отката. **Аппрувит всё**, эхо заявленного состояния, никаких проверок. |
| `gemini` | Google Gemini Flash-Lite | альт-провайдер (responseSchema). FOREIGN/trans-border. |
| `anthropic` | **Claude Sonnet 5 vision** | боевой альфа-провайдер (forced tool-call). Текст-скрины — Claude Haiku. |

- Флип: env `NEURO_PROVIDER` + `NEURO_API_KEY` (+ `EGRESS_PROXY_URL` на РФ-хосте) → **redeploy backend И worker** (модерацию гоняет worker).
- Модель vision: `NEURO_MODEL_ID`; если он оставлен гемини-дефолтом, для `anthropic` подставляется `claude-sonnet-5` (`make_moderation_provider`). Текстовые вызовы — всегда `claude-haiku-4-5-20251001` (`_TEXT_MODEL`), только при `neuro_provider=anthropic`; на stub/gemini текст не проверяется.
- Мисконфиг (нет ключа/storage) → **fallback на stub** с warning'ом, worker не падает. ⚠️ Тихий stub = всё проходит — проверяй `moderation_meta.provider`.

---

## Пайплайн (одна вещь)

`process_item_moderation` (`moderation_service.py`):

1. **Загрузка контекста** (item должен быть `PENDING`). Подсказка модели — `category.group_key` (ГРУППА, напр. `BOTTOMS`), не атомарная категория (D-44). Атомик (`category.key`) передаётся провайдеру отдельно и выбирает **ветку промпта** (`moderation.branch_for`, D-83): `KIDS_TOYS` / `KIDS_TOYS_SETS` / `KIDS_BOOKS` → детский промпт с осью `is_valid_item` вместо `is_clothing` и своим списком запрещённого; всё остальное, включая детскую одежду, — взрослый. С флагом `MODERATION_KIDS_GENDER` (дефолт `false`) детская одежда и обувь получают взрослый промпт с довеском «на кого рассчитана вещь». Провайдер остаётся DB-free.
2. **Текст-скрин** `moderate_item_text` (B-40, Haiku): название + описание + заметка о состоянии (с 2026-08-03) и имя категории вне ограждения (#150). Запрещённые товары, бельё/носки/купальники по однозначным словам (спорное вроде топов и боди решают фото), 18+, контакты «увести из приложения», продажа за деньги, токсичность → `REJECT(PROHIBITED)` **до** vision. Fail-open (текст-хиккап не блокирует загрузку — фото главный гейт). Текст юзера фенсится per-request nonce'ом как ДАННЫЕ. Регресс-набор — `backend/scripts/text_screen_eval.py`.
   - **Проход только по тексту (D-114).** Если на вход в PENDING проставлен `pass_kind=text` (правка живой вещи, где фото и категория не менялись, `item_service`), после скрина вещь сразу возвращается в `ACTIVE` (`_apply_text_only_approval`): ноль vision-вызовов, состояние и цена не пересчитываются.
3. **Vision-лестница** (см. ниже).
4. **`_apply_verdict`** — единственный путь записи: `FOR UPDATE` + сверка `moderation_epoch` (вердикт по старым фото, если владелица успела переотправить, отбрасывается), **мёрджит** `moderation_meta` (append-only `attempts` + clarify-блок переживают перепроходы), ставит статус, консервативно оценивает цену при низкой уверенности, пишет `defect_flags`, копит `usage` токенов по вещи (D-136), пересчитывает строку `item_features` (план ленты 25.09, Ф3). Вещь, которую раньше снял модератор (`manual_takedown`, D-103), даже при чистом вердикте уходит в `NEEDS_REVIEW` (`fallback=after_takedown`).

### Vision-лестница (B-53)

- **Tier 0** — основное чтение: `provider.moderate(photos, group_hint)`. ≤5 фото, `temperature` не шлётся (deprecated на sonnet-5+; форма пришпилена forced tool-call'ом).
- **Tier 1** — ретраи только **транзиентов** (`call_with_retries`): timeout/transport/408/429/5xx/malformed. 4xx и refusal (HTTP 200 + `stop_reason=refusal`) — **permanent**, не ретраятся (не жжём бюджет на детерминированных отказах).
- **Tier 2** — одно **focused-перечтение** при: неуверенном счёте вещей, названном юзером айтеме (clarify), или низкой уверенности осей.
- **Бюджет/дедлайн**: `MAX_VISION_CALLS_PER_PASS = 6` + `_LADDER_DEADLINE_SEC = 150` → исчерпание = **человек** (`NEEDS_REVIEW`), не авто-пас. Ретраев у основного чтения 2, у перечтения 1. Haiku-вызовов в хвосте лестницы не больше `_MAX_TEXT_CALLS_PER_PASS = 2`, перед каждым проверяется дедлайн. `job_timeout` воркера = 2 × (1 + 6) × `neuro_timeout_sec` (`workers/worker.py`).

---

## Оси решения (порядок в `_ladder_tail`)

1. **Запрещёнка / не-предмет** (`prohibited` / `is_clothing=false`, в детской ветке `is_valid_item=false`) → `REJECT(PROHIBITED)` / `REJECT(WRONG_CATEGORY)` сразу (photo-only вердикт). Промпт шага 5 запрещает нижнее бельё, носки и купальники даже новыми (D-56, D-71); детская ветка — свой список (гигиена и кормление б/у, автокресла и шлемы, 18+ и т.д.).
2. **Требование человека** (`needs_manual_review`) — модель сама попросила ревью (пограничная запрещёнка), тег `fallback=model_flagged`. **Монотонная safety-ось**: ни один тир не «отмывает» её.
3. **M0: вещи заявленной группы в кадре нет** (D-53). Нужны оба сигнала: `items_matching_declared == 0` и `declared_group_match == "no_match"` с уверенностью ≥ `moderation_no_match_confidence_threshold` (0.70); `unclear`/None молчат. → `REJECT(CATEGORY_MISMATCH)`, `mismatch_kind=zero_match`, подсказка группы при `confidence_category ≥ 0.75`, иначе Haiku-корроборация текстом (`detect_group_in_text`; текст за заявленную группу → `zero_match_text_backs_declared`, карточка «пересними»). Плюс атомик первого лейбла внутри подсказанной группы (`suggested_category_key`). KIDS в паре заявлено/подсказано → чипа нет. Повтор с той же категорией → человек (`zero_match_repeat`). На clarify-пассе не судится.
4. **Мульти-айтем** (`_resolve_multiple_items`) — чисто кодовое решение по сигналам фото (не «голый LLM»), порог счёта свой: `moderation_count_confidence_threshold` = 0.70:
   - `same_type_lot` / `multi_piece_set` (пакет детского, костюм, пара обуви) → `single`.
   - `visible_item_count ≤ 1` → `single`.
   - **`items_matching_declared == 1`** → `single` (ровно одна видимая вещь попадает в заявленную группу — «категория называет вещь»: платье+туфли в кадре, заявлено DRESSES → это платье).
   - иначе: уверенность счёта ≥ порога → `ambiguous`; ниже → `uncertain` → одно перечтение; всё ещё `uncertain` → текст называет вещь (`match_item_in_text`) → focused-переоценка, не называет → `REJECT(AMBIGUOUS_MULTIPLE)` с чипами; человек (`count_uncertain`) только при пустых лейблах.
   - `ambiguous` → сперва проверяем, не называет ли **текст** объявления ровно одну видимую вещь (`match_item_in_text`, Haiku, nonce-fenced) → если да, focused-переоценка; если нет → `REJECT(AMBIGUOUS_MULTIPLE)` с tap-chip'ами.
5. **Мужская вещь** (D-104): `target_gender == "MEN"` с уверенностью ≥ `moderation_menswear_threshold` (0.85), и ни заявленная, ни увиденная группа не KIDS → `REJECT(MENSWEAR)`. Повтор → человек (`menswear_repeat`). Судится по вещи после мульти-оси и до мисматча группы.
6. **Порванная вещь** (D-105): `tear_kind == "damage"` с уверенностью ≥ `moderation_damaged_threshold` (0.85) и кадр читаемый (иначе сначала PHOTO_UNCLEAR) → `REJECT(DAMAGED)`. `by_design` (рваные джинсы, прорези) не реджектится. Повтор → человек (`damaged_repeat`).
7. **Мисматч группы** (`_category_mismatch`, D-44) — уверенно определённая `detected_group` ≠ заявленной И уверенность ≥ 0.80 → `REJECT(CATEGORY_MISMATCH)` + `suggested_group` (карточка даёт one-tap смену категории). Глушится при `items_matching_declared == 1` или `declared_group_match ∈ {main_match, other_match}` (сумка на плече при главной куртке). KIDS↔взрослая группа → реджект без чипа, `mismatch_kind=wrong_layer` (D-83). **Судится на уровне 10 групп**, Брюки↔Джинсы — не мисматч.
8. **Атомарная сверка** (`_atomic_mismatch`, D-53) — целиком кодовая: первый лейбл модели по токен-лексикону `category_service.ATOMIC_LABEL_LEXICON` → атомик; пара «увиденный ↔ заявленный» ∈ `DISTINCT_ATOMIC_PAIRS` и `confidence_category ≥ 0.75` → `REJECT(CATEGORY_MISMATCH)`, `mismatch_kind=atomic`, `suggested_category_key`. Сейчас 30 пар: юбки↔шорты/джинсы, домашняя обувь, жилеты и жакеты (D-0.17) против курток/пальто, клатчи, игрушки и книги против шестибалльных детских атомиков (D-83). Осознанно не покрыто — `UNCOVERED_CHEAP_ATOMICS`.
9. **Качество кадра, PHOTO_UNCLEAR** (хард-бар D-70, `_photo_unreadable`): `item_not_visible` ИЛИ `presentation_quality ≤ moderation_min_presentation_quality` (0.35) ИЛИ (≥ 2 `photo_issues` и pq ≤ 0.3) → `REJECT(PHOTO_UNCLEAR)` с `photo_issues` для подсказок на карточке. На каждой попытке, цикл ограничивает кап пересдач. Одиночный мягкий флаг (glare/cluttered) при читаемом кадре — не триггер.
10. **Оценка состояния** — низкая уверенность condition/category или `unpriceable` → перечтение + `_combine_tier_verdicts` (focus авторитетен только по осям, что провалил main; расхождение ≥2 рангов состояния → человек). Низкая уверенность **не** уводит к человеку сама по себе — цена ставится **консервативно** (сомнение не может завысить). Вещь, выбранная текстом (named-пасс), перед аппрувом ещё раз проходит оси 7 и 8.

---

## Статусы и причины реджекта

`ItemStatus`: `PENDING` → `ACTIVE` / `REJECTED` / `NEEDS_REVIEW`. Из `ACTIVE` вещь уводят ещё report-recheck (→ `REJECTED`/`NEEDS_REVIEW`) и снятие модератором (→ `REJECTED` с `manual_takedown`, D-103).

`RejectionReason` (`moderation.py`, тексты — `REASON_TEXT`):

| Причина | Recoverable? | UX |
|---|---|---|
| `PHOTO_UNCLEAR` | да, пересъёмка | «По фото не получилось разглядеть вещь — посмотри подсказки…» + пер-тегные подсказки из `photo_issues` |
| `WRONG_CATEGORY` | нет | «Это не похоже на вещь из наших категорий. Проверь фото и категорию.» (D-83) |
| `PROHIBITED` | нет | процессная формулировка + ссылка на Правила сообщества |
| `AMBIGUOUS_MULTIPLE` | **да, one-tap** | «Несколько вещей — подскажи, какую отдаёшь» + чипы-лейблы |
| `CATEGORY_MISMATCH` (D-44/D-53) | **да, one-tap** | «Похоже, категория не подходит — выбери заново» + `suggested_group` / `suggested_category_key`; копия ветвится по `mismatch_kind` |
| `MENSWEAR` (D-104) | пересдача, повтор → человек | «SWAP пока про женский и детский гардероб…» |
| `DAMAGED` (D-105) | пересдача, повтор → человек | «Кажется, на вещи сквозная дырка…» |

Пересдача — `item_max_resubmits=3` (поднят с 2 в D-53; счётчик заодно анти-инъекционный лимит B-53); дневной кап загрузок `items_max_uploads_per_day=30`. `mismatch_kind`: `zero_match` / `zero_match_text_backs_declared` / `atomic` / `wrong_layer`; у group-мисматча без KIDS ключа нет. В WS/REST наружу уходят `reason_code`, `clarify_options`, `suggested_group`, `suggested_category_key`, `mismatch_kind`, `photo_issues` (`_moderated_payload`). Ручное снятие пишет строковый код `moderator_takedown`, не член enum. ⚠️ Мобильный union `rejected_reason_code` (`mobile/src/types/item.ts`) кодов `menswear`/`damaged` не знает: такие карточки рисуются дефолтной веткой с серверным текстом `rejected_reason`.

---

## Ручная очередь и пост-модерация

- **`NEEDS_REVIEW`** — ручная очередь модератора (CRM, `frontend-admin`). Куда попадает: `needs_manual_review` от модели, исчерпание лестницы, tier-расхождение, нечитаемые фото, дедлайн, повторы `zero_match_repeat`/`menswear_repeat`/`damaged_repeat`, пересдача после снятия (`after_takedown`). Каждый путь несёт тег `moderation_meta.fallback`.
- **CRM** (`backend/app/api/admin.py`, страницы `ModerationPage.vue` / `NeuroAuditPage.vue`): `GET /admin/moderation/queue` + `POST …/items/{id}/approve|reject` — очередь `NEEDS_REVIEW` (approve считает цену тем же `compute_price_points` и обнуляет толпу ленты); `GET /admin/moderation/audit` — разбор уже вынесенных вердиктов с фото, ценой и fallback-тегом (D-85); `GET /admin/moderation/live` + `POST …/takedown` / `…/restore` — снятие живой вещи с причиной и возврат (D-103, каскад по сделкам — в `deal_service.moderator_takedown_item`).
- **Report → recheck** (`process_report_recheck`, §6): `POST /items/{id}/report` копит уникальных репортеров в Valkey; при `report_remoderate_threshold=3` задача `remoderate_item` ставится один раз за окно `report_dedup_ttl_sec` (7 дней); у одного человека не больше `report_max_per_user_per_day=20` жалоб в сутки. Один vision-проход. **DEMOTE только на явном вердикте** (запрещёнка/не-предмет → `REJECTED`, пограничное → `NEEDS_REVIEW`); чистую вещь не трогает, цену не пересчитывает — необоснованная жалоба не может «снять» вещь (без драмы «смотрителя»). Оси M0, мужского, порванного и качества кадра здесь не применяются.
- **Sweeper застрявших PENDING** (`sweep_stuck_pending`, крон каждые 30 минут): PENDING > 2ч (задача умерла) → `NEEDS_REVIEW` (`fallback=stuck_pending_swept`; ключ — `meta.pending_since`, `FOR UPDATE skip_locked` от lost-update).

---

## Уверенность и цена

- Порог — `moderation_confidence_threshold` (D-27, дефолт **0.80**), тюнится без миграции. Это порог condition-оси и реджекта group-мисматча; у остальных осей свои ручки: счёт 0.70, M0 0.70, показ подсказки 0.75, мужское и порванное 0.85, качество кадра 0.35 (`config.py`).
- **Состояние двигает цену** (D-02: `price = round(base × condition_factor)`), поэтому низкая `confidence_condition` критична → консервативная оценка (`_conservative_condition`: худшее из заявленного/определённого). При уверенной оценке заявленное состояние сохраняется, если оно выше увиденного не больше чем на один ранг; на два и больше — цена по нейро (`_resolve_effective_condition`, B-05). Итог пишется через `pricing.apply_prices` (D-150: владелица потом может только снизить).
- `presentation_quality` (0..1) — ортогональный сигнал для ранжирования ленты (Layer 2, [feed-algorithm.md](feed-algorithm.md)), не влияет на цену/состояние.

---

## Безопасность (senior-security)

- **Изоляция prompt-injection (архитектурная, B-53 CRITICAL)**: заголовок/описание юзера **никогда** не попадают в vision-вызов (там только байты фото + группа). Это не делимитер, а отсутствие канала.
- **Nonce-fencing текст-вызовов** (B-56): в Haiku-скринах текст юзера обёрнут per-request случайным nonce'ом и помечен как ДАННЫЕ; худший случай инъекции — самоподавление собственного текст-реджекта (фото остаётся главным монотонным гейтом). Имя категории в текст-скрине стоит вне ограждения: это значение из нашего справочника, не ввод пользователя.
- **Санитайзеры на границе доверия**: `sanitize_item_label` (NFKC, срез zero-width/bidi, charset-whitelist Кир+Лат+цифры, ≤3 цифр, бан контактов/URL) — ни одна сырая строка модели не доходит до UI/следующего промпта. `defect_flags` — enum-whitelist.
- **Монотонные safety-оси**: реджект/флаг от любого чтения только ужесточается, поздний тир не отменяет.
- **Data-minimization / 152-ФЗ (D-05)**: vision-вызов уносит за рубеж только фото + группу, текстовые — только текст объявления и имя категории; НЕ id/телефон/гео/заявленное состояние (санитайзер независим → его вердикт — честная сверка). EXIF/GPS снят выше. Anthropic no-train by default. `trans_border:true` в meta — для аудита, какие фото ушли.

---

## `moderation_meta` (аудит)

Мёрджится, не перезаписывается. Ключевое: `provider`/`model`/`branch` (adult/kids, D-83), `visible_summary` (что модель РЕАЛЬНО увидела — B-56 describe-first, только для дебага/аудита), `detected_group`, `category_consistent`, `declared_group_match`/`declared_match_confidence`, `photo_issues`, `target_gender`/`gender_confidence` (D-104, пишется всегда), `tear_kind`/`tear_confidence` (D-105), `visual_attrs` (§12.2 feed-signals, отсюда их читает `item_features`), `kids_gender` (только под флагом), `confidence_category/condition`, `multiple_items{labels,visible_item_count,confidence_item_count,user_selected_item}`, `suggested_group`/`suggested_category_key`/`mismatch_kind` (только от текущего вердикта), `zero_match_category_id` (переживает проходы, анти-петля M0), `attempts[]` (append-only история), `vision_calls`, `usage{in,out,calls}` (D-136), `text{...}`, `condition_conflict`/`effective_condition`, `reason_code`, `pending_since`, `pass_kind` (D-114), `fallback`, `manual_takedown`/`takedown_reason` (D-103), `reported_recheck`, `manual_approve`/`manual_reject`/`moderator_id`.

Быстрая диагностика провайдера:
```sql
SELECT id, status, moderation_meta->>'provider' AS provider FROM items ORDER BY id DESC LIMIT 5;
```

---

## Эксплуатация

- **Флип на живой AI**: `NEURO_PROVIDER=anthropic`, `NEURO_API_KEY=…`, `EGRESS_PROXY_URL=http://10.8.0.1:3128` → у backend **и** worker → redeploy. Откат — `NEURO_PROVIDER=stub` + restart worker.
- Модерация — **разовая** при загрузке: вещь, залитая на stub'е, останется stub-аппрувнутой (для теста нового провайдера — новая загрузка).
- Прод-гард (`config.py`) при `neuro_provider != stub` требует `NEURO_API_KEY` + endpoint; для trans-border — `NEURO_NO_TRAIN=true`. При `stub` в prod — warning (всё авто-аппрувится).
- Точечные рубильники осей (env, дефолты из `config.py`; прод-значения в коде не видны): `MODERATION_ZERO_MATCH_ENABLED`, `MODERATION_ATOMIC_CHECK_ENABLED`, `MODERATION_PHOTO_UNCLEAR_ENABLED`, `MODERATION_MENSWEAR_ENABLED`, `MODERATION_DAMAGED_ENABLED` — `true`; `MODERATION_KIDS_GENDER` — `false` (включение после vision-регресса `scripts/vision_regress.py` и гейтов, см. план ленты 25.09).

---

## Известные ограничения / open (сюда — правки владельца)

> Правки поведения ниже проходят **HARD RULE #1 gate**. Раздел — для фиксации решений.

- ~~**Мисматч — только на уровне ГРУПП (D-44)**: Юбки↔Шорты не ловится (кейс item id=2)~~ — **ЗАКРЫТО D-53**: кодовый атомарный пост-чек по курируемому лексикону (модель по-прежнему судит только группы). «Брюки↔Джинсы» намеренно НЕ мисматч (равноценные, «брюки» не в лексиконе).
- ~~**Кейс «заявлено BAGS, сумки в кадре нет» уходит к человеку**~~ — **ЗАКРЫТО D-53**: ось M0 (направленный `no_match` + m==0) → recoverable мисматч с двойной подсказкой за 1 вызов.
- **Зеркальные селфи принимаются намеренно** (норма аудитории) — не реджектятся сами по себе; держится по построению всех новых осей D-53 (одиночный мягкий photo-флаг — не триггер PHOTO_UNCLEAR).
- Escape `items_matching_declared == 1` → `single` остаётся (D-53 подтвердил: «категория называет вещь» — сумка на плече при главной куртке).
- **Не покрыто атомарной сверкой** (честно, телеметрия downstream): KIDS_ACCESSORIES↔KIDS_* (лексикон ненадёжен, дельта 3 балла); равноценные пары ACCESSORIES/TOPS.
- **Отложено до телеметрии** (гейт PM+BA): снижение реджект-порога group-мисматча 0.80→0.75; Фаза 2 (opus-эскалация, `neuro_escalation_model_id`) — в `config.py` этих ручек нет, не построено.
- **Report-recheck судит по-старому** (`workers/moderation.py::process_report_recheck`): зовёт провайдера с атомарным `Category.key` вместо группы и без `declared_atomic`, то есть всегда взрослой веткой. Игрушку или книгу, набравшую три жалобы, взрослый промпт с большой вероятностью прочитает как `is_clothing=false`, и вещь уйдёт в `REJECTED`. Нужна правка кода (решение владельца), в доке зафиксировано как есть.
- **Мобилка не знает `menswear` и `damaged`** — см. «Статусы и причины реджекта».

<!-- TODO(owner): сюда — решения по правкам выше после прогона через gate -->

---

## Ссылки

- Код: [moderation.py](../../backend/app/services/moderation.py) · [moderation_service.py](../../backend/app/services/moderation_service.py) · [workers/moderation.py](../../backend/app/workers/moderation.py)
- Решения: D-05, D-27, D-29, D-44, D-53, D-56, D-70, D-71, D-85, D-103, D-104, D-105, D-114, D-129, D-136 в [DECISIONS.md](../DECISIONS.md); D-83 — [kids-layer-spec.md](kids-layer-spec.md) · баги B-40/B-53/B-56 в [BUGFIXES.md](../BUGFIXES.md)
- Смежное: [moderation-rework-spec.md](moderation-rework-spec.md) (спек D-53, исторический) · [feed-algorithm.md](feed-algorithm.md) (presentation_quality, auto-hide, report→recheck) · [egress-proxy.md](../operations/egress-proxy.md) (KZ-канал к провайдерам) · `services/vision_detect.py` (авто-детект категории и названия по фото, D-67: тот же блок визуальных осей)
