# Нейромодерация — архитектура

> Как SWAP решает, попадёт ли загруженная вещь в ленту. Источник правды — код в
> [`backend/app/services/moderation.py`](../../backend/app/services/moderation.py) (провайдеры + промпт + схема),
> [`backend/app/services/moderation_service.py`](../../backend/app/services/moderation_service.py) (лестница решений),
> [`backend/app/workers/moderation.py`](../../backend/app/workers/moderation.py) (ARQ-задачи). Решения ТЗ — [DECISIONS.md](../DECISIONS.md)
> (D-05 провайдер/trans-border, D-27 порог, D-29 лестница, D-44 группы). Правки **поведения** модерации —
> HARD RULE #1 gate (`product-manager` + `business-analyst`/`license-engineer`); этот файл — документация текущего.

---

## TL;DR

1. Загрузка фото → `Item(PENDING)` → ARQ-задача `moderate_item`.
2. **Сначала** дешёвый текст-скрин заголовка/описания (Claude Haiku) — режет запрещёнку/контакты/продажу до дорогого vision-вызова.
3. **Vision-лестница** (Claude Sonnet 5, forced tool-call, ≤5 фото за раз): основное чтение → ретраи транзиентов → одно focused-перечтение при неуверенности.
4. **Оси решения по порядку**: запрещёнка/не-одежда → требование человека → мульти-айтем → мисматч группы (D-44) → оценка состояния.
5. Итог → `ACTIVE` (в ленте) / `REJECTED` (с причиной) / `NEEDS_REVIEW` (ручная очередь). Владельцу — WS `item:moderated`.
6. Исчерпание пайплайна → **человек**, никогда fail-open (junk не должен авто-проходить).

Баланс/приватность: **только байты фото + подсказка-ГРУППА** уходят за рубеж (D-05, ст.12 152-ФЗ); ни одного поля юзера, ни заявленного состояния. Egress — через KZ-прокси ([egress-proxy.md](../operations/egress-proxy.md)).

> **⚡ Фаза 1 rework (D-53, 2026-07-14, спек: [moderation-rework-spec.md](moderation-rework-spec.md)).** Поверх описанного ниже добавлены: **направленный вердикт** `declared_group_match` (main/other/no_match/unclear + своя уверенность) с анти-hedging калибровкой; **ось M0** (m==0 + no_match@≥0.70 → recoverable мисматч за 1 вызов, анти-петля `zero_match_repeat`→человек, KIDS-гард, Haiku-корроборация текстом `detect_group_in_text`, двойная подсказка группа+атомик); **кодовый атомарный пост-чек** (кейс Юбки↔Шорты: токен-лексикон + 12 пар из фактического прайса, `category_service.py`); **PHOTO_UNCLEAR** оживлён с гейтом серьёзности + `photo_issues[]`-подсказки на карточке; **пер-осевые пороги** (счёт 0.70, M0 0.70, показ подсказки 0.75; реджект-порог group-мисматча 0.80 не снижен); `needs_review` сужен до пограничной запрещёнки; остаток `count_uncertain` → чипы/named-re-assess (человек только при пустых лейблах), named-пасс проходит анти-inflation оси; все пути к человеку тегированы `fallback`; `item_max_resubmits` 2→3. Kill-switch'и: `MODERATION_ZERO_MATCH_ENABLED` / `_ATOMIC_CHECK_` / `_PHOTO_UNCLEAR_`. Порядок осей теперь: запрещёнка → человек(модель) → **M0** → мульти-айтем → мисматч группы → **атомик** → **PHOTO_UNCLEAR** → оценка состояния.

---

## Провайдеры и kill-switch

`make_moderation_provider(settings, storage)` — единственная точка выбора; `neuro_provider` — рубильник:

| `neuro_provider` | Провайдер | Роль |
|---|---|---|
| `stub` | `StubModerationProvider` | dev/test дефолт + прод-рубильник отката. **Аппрувит всё**, эхо заявленного состояния, никаких проверок. |
| `gemini` | Google Gemini Flash-Lite | альт-провайдер (responseSchema). FOREIGN/trans-border. |
| `anthropic` | **Claude Sonnet 5 vision** | боевой альфа-провайдер (forced tool-call). Текст-скрины — Claude Haiku. |

- Флип: env `NEURO_PROVIDER` + `NEURO_API_KEY` (+ `EGRESS_PROXY_URL` на РФ-хосте) → **redeploy backend И worker** (модерацию гоняет worker).
- Мисконфиг (нет ключа/storage) → **fallback на stub** с warning'ом, worker не падает. ⚠️ Тихий stub = всё проходит — проверяй `moderation_meta.provider`.

---

## Пайплайн (одна вещь)

`process_item_moderation` ([moderation_service.py:237](../../backend/app/services/moderation_service.py#L237)):

1. **Загрузка контекста** (item должен быть `PENDING`). Подсказка модели — `category.group_key` (ГРУППА, напр. `BOTTOMS`), не атомарная категория (D-44). Провайдер остаётся DB-free.
2. **Текст-скрин** `moderate_item_text` (B-40, Haiku): запрещённые товары, контакты «увести из приложения», продажа за деньги, токсичность → `REJECT(PROHIBITED)` **до** vision. Fail-open (текст-хиккап не блокирует загрузку — фото главный гейт). Текст юзера фенсится per-request nonce'ом как ДАННЫЕ.
3. **Vision-лестница** (см. ниже).
4. **`_apply_verdict`** — единственный путь записи: `FOR UPDATE`, **мёрджит** `moderation_meta` (append-only `attempts` + clarify-блок переживают перепроходы), ставит статус, консервативно оценивает цену при низкой уверенности, пишет `defect_flags`.

### Vision-лестница (B-53)

- **Tier 0** — основное чтение: `provider.moderate(photos, group_hint)`. ≤5 фото, `temperature` не шлётся (deprecated на sonnet-5+; форма пришпилена forced tool-call'ом).
- **Tier 1** — ретраи только **транзиентов** (`call_with_retries`): timeout/transport/408/429/5xx/malformed. 4xx и refusal (HTTP 200 + `stop_reason=refusal`) — **permanent**, не ретраятся (не жжём бюджет на детерминированных отказах).
- **Tier 2** — одно **focused-перечтение** при: неуверенном счёте вещей, названном юзером айтеме (clarify), или низкой уверенности осей.
- **Бюджет/дедлайн**: `MAX_VISION_CALLS_PER_PASS` + `_LADDER_DEADLINE_SEC` → исчерпание = **человек** (`NEEDS_REVIEW`), не авто-пас.

---

## Оси решения (порядок в `_ladder_tail`)

1. **Запрещёнка / не-одежда** (`prohibited` / `is_clothing=false`) → `REJECT` сразу (photo-only вердикт).
2. **Требование человека** (`needs_manual_review`) — модель сама попросила ревью на высокой уверенности (пограничная запрещёнка). **Монотонная safety-ось**: ни один тир не «отмывает» её.
3. **Мульти-айтем** (`_resolve_multiple_items` [:111](../../backend/app/services/moderation_service.py#L111)) — чисто кодовое решение по сигналам фото (не «голый LLM»):
   - `same_type_lot` / `multi_piece_set` (пакет детского, купальник верх+низ, пара обуви) → `single`.
   - `visible_item_count ≤ 1` → `single`.
   - **`items_matching_declared == 1`** → `single` (ровно одна видимая вещь попадает в заявленную группу — «категория называет вещь»: платье+туфли в кадре, заявлено DRESSES → это платье).
   - иначе: уверенность счёта ≥ порога → `ambiguous`; ниже → `uncertain` (перечтение → человек).
   - `ambiguous` → сперва проверяем, не называет ли **текст** объявления ровно одну видимую вещь (`match_item_in_text`, Haiku, nonce-fenced) → если да, focused-переоценка; если нет → `REJECT(AMBIGUOUS_MULTIPLE)` с tap-chip'ами.
4. **Мисматч группы** (`_category_mismatch` [:134](../../backend/app/services/moderation_service.py#L134), D-44) — уверенно определённая `detected_group` ≠ заявленной И уверенность ≥ порога → `REJECT(CATEGORY_MISMATCH)` + `suggested_group` (карточка даёт one-tap смену категории). **Судится на уровне 10 групп**, атомарная переклейка внутри группы (Брюки↔Джинсы) — не мисматч.
5. **Оценка состояния** — низкая уверенность condition/category или `unpriceable` → перечтение + `_combine_tier_verdicts` (focus авторитетен только по осям, что провалил main; расхождение ≥2 рангов состояния → человек). Низкая уверенность **не** уводит к человеку сама по себе — цена ставится **консервативно** (сомнение не может завысить).

---

## Статусы и причины реджекта

`ItemStatus`: `PENDING` → `ACTIVE` / `REJECTED` / `NEEDS_REVIEW`.

`RejectionReason` ([moderation.py:80](../../backend/app/services/moderation.py#L80)):

| Причина | Recoverable? | UX |
|---|---|---|
| `PHOTO_UNCLEAR` | нет (перезалить фото) | «Фото не показывает вещь…» |
| `WRONG_CATEGORY` | нет | «Это не похоже на одежду…» |
| `PROHIBITED` | нет | процессная формулировка + ссылка на Правила сообщества |
| `AMBIGUOUS_MULTIPLE` | **да, one-tap** | «Несколько вещей — подскажи, какую отдаёшь» + чипы-лейблы |
| `CATEGORY_MISMATCH` (D-44) | **да, one-tap** | «Похоже, категория не подходит — выбери заново» + `suggested_group` |

Recoverable-реджекты дают резубмит без нового фото (лимит `item_max_resubmits=3` — поднят с 2 в D-53; дневной кап загрузок `items_max_uploads_per_day=30`). Новые recoverable-коды D-53: `PHOTO_UNCLEAR` (пер-тегные подсказки + «Пересними») и разновидности мисматча `mismatch_kind` (zero_match / zero_match_text_backs_declared / atomic).

---

## Ручная очередь и пост-модерация

- **`NEEDS_REVIEW`** — ручная очередь модератора (CRM, `frontend-admin`). Куда попадает: `needs_manual_review` от модели, исчерпание лестницы, tier-расхождение, нечитаемые фото, дедлайн.
- **Report → recheck** (`process_report_recheck` [worker:27](../../backend/app/workers/moderation.py#L27), §6): при пороге жалоб (`report_remoderate_threshold=3` уникальных репортеров) — один vision-проход. **DEMOTE только на явном вердикте** (запрещёнка/не-одежда → `REJECTED`, пограничное → `NEEDS_REVIEW`); чистую вещь не трогает, цену не пересчитывает — необоснованная жалоба не может «снять» вещь (без драмы «смотрителя»).
- **Sweeper застрявших PENDING** (`sweep_stuck_pending` [worker:81](../../backend/app/workers/moderation.py#L81)): PENDING > 2ч (задача умерла) → `NEEDS_REVIEW` (fail-to-human; ключ — `meta.pending_since`, `FOR UPDATE skip_locked` от lost-update).

---

## Уверенность и цена

- Порог — `moderation_confidence_threshold` (D-27, дефолт **0.80**), тюнится без миграции.
- **Состояние двигает цену** (D-02: `price = round(base × condition_factor)`), поэтому низкая `confidence_condition` критична → консервативная оценка (`_conservative_condition`: худшее из заявленного/определённого).
- `presentation_quality` (0..1) — ортогональный сигнал для ранжирования ленты (Layer 2, [feed-algorithm.md](feed-algorithm.md)), не влияет на цену/состояние.

---

## Безопасность (senior-security)

- **Изоляция prompt-injection (архитектурная, B-53 CRITICAL)**: заголовок/описание юзера **никогда** не попадают в vision-вызов (там только байты фото + группа). Это не делимитер, а отсутствие канала.
- **Nonce-fencing текст-вызовов** (B-56): в Haiku-скринах текст юзера обёрнут per-request случайным nonce'ом и помечен как ДАННЫЕ; худший случай инъекции — самоподавление собственного текст-реджекта (фото остаётся главным монотонным гейтом).
- **Санитайзеры на границе доверия**: `sanitize_item_label` (NFKC, срез zero-width/bidi, charset-whitelist Кир+Лат+цифры, ≤3 цифр, бан контактов/URL) — ни одна сырая строка модели не доходит до UI/следующего промпта. `defect_flags` — enum-whitelist.
- **Монотонные safety-оси**: реджект/флаг от любого чтения только ужесточается, поздний тир не отменяет.
- **Data-minimization / 152-ФЗ (D-05)**: за рубеж — только фото + группа; НЕ id/телефон/гео/заявленное состояние (санитайзер независим → его вердикт — честная сверка). EXIF/GPS снят выше. Anthropic no-train by default. `trans_border:true` в meta — для аудита, какие фото ушли.

---

## `moderation_meta` (аудит)

Мёрджится, не перезаписывается. Ключевое: `provider`/`model`, `visible_summary` (что модель РЕАЛЬНО увидела — B-56 describe-first, только для дебага/аудита), `detected_group`, `category_consistent`, `confidence_category/condition`, `multiple_items{labels,visible_item_count,confidence_item_count}`, `attempts[]` (append-only история), `vision_calls`, `text{...}`, `condition_conflict`/`effective_condition`, `reason_code`, `pending_since`, `fallback`.

Быстрая диагностика провайдера:
```sql
SELECT id, status, moderation_meta->>'provider' AS provider FROM items ORDER BY id DESC LIMIT 5;
```

---

## Эксплуатация

- **Флип на живой AI**: `NEURO_PROVIDER=anthropic`, `NEURO_API_KEY=…`, `EGRESS_PROXY_URL=http://10.8.0.1:3128` → у backend **и** worker → redeploy. Откат — `NEURO_PROVIDER=stub` + restart worker.
- Модерация — **разовая** при загрузке: вещь, залитая на stub'е, останется stub-аппрувнутой (для теста нового провайдера — новая загрузка).
- Прод-гард (`config.py`) при `neuro_provider != stub` требует `NEURO_API_KEY` + endpoint; для trans-border — `NEURO_NO_TRAIN=true`. При `stub` в prod — warning (всё авто-аппрувится).

---

## Известные ограничения / open (сюда — правки владельца)

> Правки поведения ниже проходят **HARD RULE #1 gate**. Раздел — для фиксации решений.

- ~~**Мисматч — только на уровне ГРУПП (D-44)**: Юбки↔Шорты не ловится (кейс item id=2)~~ — **ЗАКРЫТО D-53**: кодовый атомарный пост-чек по курируемому лексикону (модель по-прежнему судит только группы). «Брюки↔Джинсы» намеренно НЕ мисматч (равноценные, «брюки» не в лексиконе).
- ~~**Кейс «заявлено BAGS, сумки в кадре нет» уходит к человеку**~~ — **ЗАКРЫТО D-53**: ось M0 (направленный `no_match` + m==0) → recoverable мисматч с двойной подсказкой за 1 вызов.
- **Зеркальные селфи принимаются намеренно** (норма аудитории) — не реджектятся сами по себе; держится по построению всех новых осей D-53 (одиночный мягкий photo-флаг — не триггер PHOTO_UNCLEAR).
- Escape `items_matching_declared == 1` → `single` остаётся (D-53 подтвердил: «категория называет вещь» — сумка на плече при главной куртке).
- **Не покрыто атомарной сверкой** (честно, телеметрия downstream): KIDS_ACCESSORIES↔KIDS_* (лексикон ненадёжен, дельта 3 балла); равноценные пары ACCESSORIES/TOPS.
- **Отложено до телеметрии** (гейт PM+BA): снижение реджект-порога group-мисматча 0.80→0.75; Фаза 2 (opus-эскалация, `neuro_escalation_model_id`).

<!-- TODO(owner): сюда — решения по правкам выше после прогона через gate -->

---

## Ссылки

- Код: [moderation.py](../../backend/app/services/moderation.py) · [moderation_service.py](../../backend/app/services/moderation_service.py) · [workers/moderation.py](../../backend/app/workers/moderation.py)
- Решения: D-05, D-27, D-29, D-44 в [DECISIONS.md](../DECISIONS.md) · баги B-40/B-53/B-56 в [BUGFIXES.md](../BUGFIXES.md)
- Смежное: [feed-algorithm.md](feed-algorithm.md) (presentation_quality, auto-hide, report→recheck) · [egress-proxy.md](../operations/egress-proxy.md) (KZ-канал к провайдерам)
