# Спек: нейромодерация — «сопоставлять, а не угадывать» (проработка 2026-07-14)

> **Сверено с кодом 2026-09-29.** Построено частично: Фаза 1 (PR-1…PR-4) в коде (D-53); из PR-5 записи в DECISIONS есть, fallback-теги видны в CRM на странице разбора вердиктов (D-85), privacy-notice — открытый owner-action; Фаза 2 (opus-эскалация) не построена. Часть решений Фазы 1 позже переписана (D-70, D-83, D-104, D-105). Документ исторический, текст ниже не правился; текущее устройство — [moderation.md](moderation.md).
>
> Выход мультиагентной проработки (14 агентов: разведка → HARD RULE #1 гейты → 3 дизайна → синтез → 4 red-team → финал).
> Гейты: product-manager = APPROVE · license-engineer = REVISE (условия вшиты в спек: транс-бордер не расширять, модели только через env, cost-guard пересчитан, shadow-eval обязателен).
> Red-team вердикты: галлюцинации OK · injection — 2 critical (закрыты в §11) · cost-ops OK · UX OK. Все 14 критичных замечаний отвечены в §11.

## Что в коде сейчас иначе, чем здесь

- **PHOTO_UNCLEAR (§4.7) — хард-бар D-70 вместо гейта серьёзности.** Реджект на каждой попытке, без условия «состояние не оценить» и без «один раз за жизнь вещи по attempts»: `item_not_visible` ИЛИ `presentation_quality ≤ MODERATION_MIN_PRESENTATION_QUALITY` (0.35) ИЛИ (≥2 issues и pq ≤ 0.3). Функция `_photo_unreadable` в `backend/app/services/moderation_service.py`; стоит после атомарной оси и до оценки состояния.
- **Порядок осей длиннее.** Между мульти-осью и group-мисматчем встали `MENSWEAR` (D-104, `target_gender=MEN` ≥ 0.85, KIDS исключён) и `DAMAGED` (D-105, `tear_kind=damage` ≥ 0.85, при нечитаемом кадре уступает PHOTO_UNCLEAR), у обеих анти-петля `menswear_repeat` / `damaged_repeat`. Новые члены `RejectionReason`, поля схемы `target_gender`/`gender_confidence`/`tear_kind`/`tear_confidence` — `backend/app/services/moderation.py`.
- **KIDS-гард (§4.1–4.2) проще, чем в сниппете:** чип гасится, если KIDS есть в паре «заявлено / подсказано». На group-оси KIDS↔взрослая группа даёт реджект без чипа с `mismatch_kind=wrong_layer` (D-83).
- **Детская ветка промпта (D-83).** Атомики `KIDS_TOYS` / `KIDS_TOYS_SETS` / `KIDS_BOOKS` модерируются отдельным промптом и схемой (`KIDS_BRANCH`, ось `is_valid_item`, свои дефект-теги и список запрещённого); в meta пишется `branch`. Под флагом `MODERATION_KIDS_GENDER` (дефолт `false`) детская одежда получает ось `kids_gender`.
- **Лексикон и пары (§4.6) расширены:** `OUTERWEAR_BLAZERS` («жакет», «пиджак», «блейзер») и его 4 пары против курток/пальто (D-0.17), `KIDS_TOYS` / `KIDS_BOOKS` против всех шестибалльных детских атомиков (D-83). Итого 30 пар вместо 12; осознанно непокрытое — константа `UNCOVERED_CHEAP_ATOMICS` в `backend/app/services/category_service.py`. Из каталога ушли `UNDER_UNDERWEAR`, `UNDER_SOCKS`, `SWIM_SWIMSUITS` (D-56, D-71).
- **Промпт (§2) с тех пор дополнен:** запрет белья, носков и купальников в шаге 5 (D-56, D-71), решение «порвано / фасон» в шаге 4 (D-105), шаг 8 «пол вещи» (D-104), блок визуальных атрибутов §12.2 в конце. Номера строк `M:` и `MS:` по всему документу больше не соответствуют коду.
- **Текстовый скрин B-40** проверяет ещё заметку о состоянии (с 2026-08-03) и получает имя атомарной категории вне ограждения (обращение #150, амендмент D-05 в D-53); по тексту бельё — только однозначные слова. Регресс-набор `backend/scripts/text_screen_eval.py`.
- **`zero_match_category_id` (§4.1)** не чистится при смене категории на пересдаче: ключ живёт в meta, а анти-петля просто сравнивает его со свежей категорией (`_apply_verdict`, комментарий у stale-ключей).
- **Появилось после спека:** проход только по тексту без vision при правке живой вещи (D-114, `_apply_text_only_approval`); сверка `moderation_epoch` в `_apply_verdict`; `NEEDS_REVIEW` с `fallback=after_takedown` после ручного снятия (D-103); учёт токенов `usage` (D-136); пуш о вердикте (D-129); пересчёт `item_features` из meta.
- **Фаза 2 (§6) не построена:** в `backend/app/core/config.py` нет `neuro_escalation_model_id` / `neuro_escalation_timeout_sec`, счётчика `escalation_calls` нет.
- **Цены.** Интро-прайс Sonnet 5 истёк 2026-08-31, как и ожидалось. Комментарий cost-guard в `config.py` у `item_max_resubmits` считает по $3/$15, а ставки отчёта о деньгах там же (`cost_neuro_in_usd_mtok` / `_out_`, D-136) записаны как $2/$10 за 1M «публичный прайс на 2026-09-07». Какая цифра верна, в коде не видно.
- **Мобилка:** карточка ветвится по `photo_unclear`, `category_mismatch` и `mismatch_kind` (`MyItemCard.tsx`, пикер пре-скоупится по `suggested_category_key` в `MyItemsScreen.tsx`), но union `rejected_reason_code` в `mobile/src/types/item.ts` не знает `menswear` и `damaged`.
- **§8 телеметрия:** fallback-теги и `mismatch_kind` видны в CRM на странице разбора вердиктов (`frontend-admin/src/pages/NeuroAuditPage.vue`, D-85); отдельного дашборда §8 в коде не нашлось.

> Правки владельца — прямо в этот файл.

Код сверен (все номера строк, цены категорий, `_clean_flags`/`DEFECT_FLAGS`, `matched` на MS:385, эскейп `m==1` только в `_resolve_multiple_items`, а не в `_category_mismatch` — критика подтверждена). Цены и токенайзер сверены по актуальному каталогу: sonnet-5 $3/$15 (интро $2/$10 до 2026-08-31), opus-4-8 $5/$25, haiku-4-5 $1/$5; **sonnet-5 и opus-4-8 используют ОДИН токенайзер** — «+30% у opus» из вердикта license был ошибкой, условие ре-тюнинга Фазы 2 упрощается.

---

# ФИНАЛЬНЫЙ СПЕК: нейромодерация SWAP — «сопоставлять, а не угадывать» (Фаза 1 + опциональная Фаза 2)

## 1. Резюме

Оба реальных кейса (А: селфи-шорты под «Юбки» → ACTIVE как юбка; Б: то же селфи под «Сумки» → человек через `count_uncertain`) провалились на ПРАВИЛАХ лестницы — модель всё видела верно. Фаза 1 (sonnet-5 остаётся): (1) явный шаг СОПОСТАВЛЕНИЯ в промпте — направленный вердикт `declared_group_match` со СВОЕЙ уверенностью `declared_match_confidence`, и новая ось M0 в лестнице ДО мульти-оси: **реджект только при `no_match` с уверенностью ≥0.70** (unclear/None — не повод), с анти-петлёй «повтор с той же категорией → человек» и KIDS-гардом на подсказку; (2) подавление group-мисматча при `m==1` / `main_match|other_match` (закрывает «сумка на плече, главная вещь — пальто»); (3) кодовая атомарная сверка по token-match лексикону (кейс А) — судит только первый лейбл, no-op при совпадении любого лейбла с заявленным атомиком, skip на clarify-пассе; ценодвигающие пары курируются ПОЛНОСТЬЮ по фактическим `base_price_points` (10 пар, не 6 — прежнее заявление о полноте было ложным); (4) `photo_issues[]` внутри того же vision-вызова с гейтом серьёзности (одиночный мягкий флаг НЕ реджектит селфи) и полным UX-контрактом до карточки; (5) сужение `needs_review` до пограничной запрещёнки + fallback-теги на все пути к человеку; (6) фикс SILENT-PASS в остатке `count_uncertain` (присваивается `matched`, а не только `label_hint`); (7) анти-hedging калибровка с ЯВНЫМ исключением `condition_confidence` (консервативный прайсинг не обходится промптом). Условие мержа Фазы 1 — shadow-прогон 20–50 сохранённых item'ов, включая borderline-prohibited. B-53, монотонность safety-осей, data-minimization, `MAX_VISION_CALLS_PER_PASS=6` не трогаются; happy-path — 1 vision-вызов. Cost-guard пере-выведен честно: кап resubmits 3 = 4 пасса, потолок worst-item ≈ $1.0 (sonnet-only, standard-прайс) / ≤$1.1 (Фаза-2-гибрид с пер-item капом opus-вызовов). Апгрейд на opus-4-8 — только Фаза 2, env-ручка, после метрик и shadow-eval.

---

## 2. Изменения промпта `_GEMINI_PROMPT` (moderation.py:218–265) — готовый русский текст

**Шаг 3 — заменить целиком** (сейчас M:234–241):

> «3) Группа и сопоставление. Определи ГРУППУ главной (самой заметной) вещи по тому, что ВИДИШЬ, и запиши её код в detected_group (ровно один из: TOPS, BOTTOMS, DRESSES, OUTERWEAR, FOOTWEAR, BAGS, ACCESSORIES, UNDERWEAR_HOME, SWIMWEAR, KIDS). category_confidence — уверенность в группе главной вещи (0..1). is_clothing=false, если на фото вообще нет гардеробной вещи. Отдельно дана группа, выбранная пользователем: '{hint}'. Теперь СОПОСТАВЬ её с тем, что реально видишь, и вынеси направленный вердикт declared_group_match: "main_match" — главная вещь принадлежит группе '{hint}'; "other_match" — главная вещь другой группы, но среди видимых вещей ЕСТЬ вещь группы '{hint}'; "no_match" — среди видимых вещей НЕТ НИ ОДНОЙ вещи группы '{hint}'; "unclear" — по кадрам нельзя надёжно судить (пограничная вещь: туника может быть TOPS или DRESSES, комбинезон — DRESSES или BOTTOMS, детская вещь без масштаба — KIDS или взрослая группа; в таких случаях честно ставь "unclear" или "main_match", а НЕ "no_match"). declared_match_confidence — уверенность именно в ЭТОМ вердикте (0..1). Это два РАЗНЫХ вопроса: можно сомневаться, юбка это или шорты (низкая category_confidence), и одновременно быть уверенным, что сумки в кадре нет (no_match с уверенностью 0.9+). items_matching_declared_category — сколько видимых вещей подходят под '{hint}'; category_consistent — совпадает ли detected_group с '{hint}'. НЕ подстраивай detected_group под '{hint}' и НЕ придумывай вещь этой группы, если её нет на фото; но и НЕ объявляй no_match, если вещь группы '{hint}' видна хотя бы частично или надета (сумка на плече, обувь на ногах — считаются).»

**Шаг 4 — две правки.** Из текста UNUSABLE (M:244–245) убрать «или вещь не распознаётся»; в конец шага добавить:

> «UNUSABLE ставь только когда ВИДНО, что вещь негодна к передаче (рваная, грязная, сломанная). Если вещь просто нельзя рассмотреть или опознать из-за съёмки — это НЕ UNUSABLE: поставь condition по лучшей догадке с честной низкой condition_confidence и отметь проблемы кадров в photo_issues (шаг 7).»

**Шаг 5 — заменить целиком** (сейчас M:249–251):

> «5) Запрещёнка. prohibited=true для незаконного/запрещённого к передаче. Будь строгим к запрещёнке, но не придирайся к бытовому качеству фото — это обычные люди со смартфонами, а не магазин. needs_review=true ставь СТРОГО в одном случае: ты не можешь решить, ДОПУСТИМА ли сама вещь (пограничная запрещёнка: возможная подделка бренда, предмет, похожий на оружие, форменная/специальная одежда, сомнительная символика). Несовпадение категории, несколько вещей в кадре, плохое фото или неуверенность в состоянии — НЕ повод для needs_review: для каждого из них есть свои поля, заполни их честно и оставь needs_review=false.»

**Шаг 7 — дописать в конец** (после «…только за реально плохо читаемый кадр.», M:263):

> «Отдельно заполни photo_issues — список ОБЪЕКТИВНЫХ проблем, реально мешающих РАССМОТРЕТЬ вещь и оценить её состояние: too_dark (слишком темно), blurry (смазано/не в фокусе), item_cropped (вещь существенно обрезана краем кадра), item_too_small (вещь занимает слишком малую часть кадра), cluttered (вещь ТЕРЯЕТСЯ среди других предметов — если вещь на диване среди прочего, но хорошо различима, это НЕ cluttered), glare (засветка скрывает вещь), obstructed (вещь заслонена), item_not_visible (вещь физически не разглядеть и не опознать ни на одном кадре). Это НЕ придирки к красоте съёмки: нормальное домашнее фото при обычном свете, где вещь различима, — ПУСТОЙ список, и пустой список — самый частый правильный ответ. Связка: photo_issues пуст → presentation_quality обычно ≥0.5; item_not_visible → ≤0.3.»

**Новый блок КАЛИБРОВКА — перед финальной строкой «Верни СТРОГО JSON…»** (с явным carve-out для condition — закрывает канал обхода консервативного прайсинга):

> «КАЛИБРОВКА УВЕРЕННОСТИ (для category_confidence, declared_match_confidence и item_count_confidence): 0.9–1.0 — вердикт очевиден с первого взгляда; 0.7–0.85 — уверен, но есть объяснимое сомнение (ракурс, частичная видимость); ~0.5 — фактически угадываешь. НЕ занижай ЭТИ уверенности "на всякий случай" и не прячься за needs_review: если на фото человек в футболке и шортах, а заявлена группа BAGS и сумки в кадре нет — это declared_group_match="no_match" с уверенностью 0.9+. ВАЖНОЕ ИСКЛЮЧЕНИЕ — condition_confidence: неуверенность в СОСТОЯНИИ вещи — честный и ожидаемый сигнал; когда износ не читается по кадрам (обычное дело на зеркальном селфи), ставь condition_confidence низкой, как в шаге 4, и не завышай её. Зеркальное селфи — нормальный способ съёмки и само по себе уверенность не снижает.»

B-53 подтверждён: все правки — про ВЫХОД модели; в тело vision-запроса (`_build_request`, M:582–598/694–716) не добавляется ни одного нового входного поля; title/description — только в nonce-fenced Haiku-вызовах.

---

## 3. Изменения `_GEMINI_SCHEMA` (M:278–332) и парсера

| Поле | Тип | required | Валидация в `_parse_gemini_payload` |
|---|---|---|---|
| `declared_group_match` | string, enum `["main_match","other_match","no_match","unclear"]` | **да** | whitelist по enum, иначе `None` (None = M0 не стреляет — fail-safe для gemini/старых ответов) |
| `declared_match_confidence` | number | **да** | `_as_float` + `_clamp01`; **читается кодом M0** (не мёртвый вход) |
| `photo_issues` | array, items enum по `PHOTO_ISSUES` | **да** (пустой = ок) | **СОБСТВЕННЫЙ whitelist** — новая константа `PHOTO_ISSUES: tuple[str, ...] = ("too_dark","blurry","item_cropped","item_too_small","cluttered","glare","obstructed","item_not_visible")` + новый хелпер `_clean_photo_issues` (клон `_clean_flags`, но против `PHOTO_ISSUES`, НЕ против `DEFECT_FLAGS` — v1 был двусмыслен и при буквальном переиспользовании `_clean_flags` дропнул бы все значения) |

`ModerationResult` (M:117) += `declared_match: str | None = None`, `confidence_declared_match: float | None = None`, `photo_issues: list[str] = field(default_factory=list)`. Все пишутся в meta. Anthropic-схема деривативна через `_anthropic_input_schema()` — подтянется автоматически.

**Отклонено:** `distinct_item_groups` (дублирует m + zip-рассинхрон); `worn_on_person` (телеметрия без потребителя).

---

## 4. Изменения moderation_service.py — по функциям

### 4.1 Ось M0: zero-match мисматч (в `_ladder_tail`, после safety-гарда MS:321–324 и `_still_pending` MS:325–326, ДО мульти-оси MS:328)

Направленный вердикт — теперь **ГЕЙТ, а не вето** (закрывает criticals «unclear/None стреляет как no_match», «declared_match_confidence не читается», «M0 без второго сигнала на gemini»):

```python
# ── M0 (FR-2'): модель ЯВНО и УВЕРЕННО говорит «вещи заявленной группы в кадре нет».
# Оба сигнала обязательны: счёт m==0 И направленный no_match с conf ≥ порога. unclear / None
# (parse-fail, gemini-дрейф) / main_match / other_match → M0 молчит, обычная лестница.
zero = (settings.moderation_zero_match_enabled                     # kill-switch
        and label_hint is None and declared_group and main_r.approved
        and main_r.items_matching_declared == 0
        and (main_r.visible_item_count or 0) >= 1
        and main_r.detected_group is not None
        and main_r.detected_group != declared_group
        and main_r.declared_match == "no_match"
        and (main_r.confidence_declared_match or 0.0)
            >= settings.moderation_no_match_confidence_threshold)  # 0.70
if zero:
    # Анти-петля (fail-to-human именно ЭТОЙ мини-лестницы): прошлый zero_match-реджект был
    # с ТОЙ ЖЕ категорией → повторный проход детерминирован (temperature=0 / forced tool),
    # re-pick категории проблему не чинит (vision-промах / пограничная вещь) → человек,
    # а не выжигание капа. category_id прошлого zero_match хранится в meta (см. ниже).
    if prev_meta.get("zero_match_category_id") == category_id:
        return _review_result(_audit_meta(main_r), "zero_match_repeat")
    conf = main_r.confidence_category or 0.0
    suggested = main_r.detected_group if conf >= settings.moderation_mismatch_suggest_threshold else None
    extra: dict[str, Any] = {"mismatch_kind": "zero_match", "zero_match_category_id": category_id}
    if suggested is None and _deadline_ok() and text_calls < _MAX_TEXT_CALLS_PER_PASS:
        text_calls += 1
        text_group = await detect_group_in_text(settings, title=title, description=description)
        if text_group == main_r.detected_group:
            suggested, extra["text_corroborated"] = main_r.detected_group, True
        elif text_group == declared_group:
            # Текст ПОДТВЕРЖДАЕТ выбор юзерши («отдаю сумку») — проблема в фото, не в категории.
            # Копия карточки ветвится: фото-first «пересними крупнее», НЕ «выбери категорию заново».
            extra["mismatch_kind"] = "zero_match_text_backs_declared"
    # KIDS-гард (анти-inflation через саму подсказку): рассогласование KIDS↔взрослая группа
    # НИКОГДА не предлагает взрослую группу (детский пуховик → OUTERWEAR_PUFFERS = цена ×2).
    if suggested is not None and "KIDS" in (declared_group, main_r.detected_group) != (suggested == "KIDS"):
        if declared_group == "KIDS" or main_r.detected_group == "KIDS":
            suggested = None  # generic-реджект; юзерша сама решает, детское это или взрослое
    return replace(main_r, approved=False, reason=RejectionReason.CATEGORY_MISMATCH,
                   meta={**main_r.meta, "suggested_group": suggested, **extra})
```

Хелперы: `_deadline_ok = lambda: time.monotonic() - started <= _LADDER_DEADLINE_SEC` — проверяется **перед каждым внешним вызовом хвоста** (M0-haiku, count-remainder-haiku, второе vision-чтение); `_MAX_TEXT_CALLS_PER_PASS = 2` — счётчик `text_calls` реально энфорсит заявленный кап (B-40-скрин вне капа — он до лестницы). Дедлайн исчерпан / кап → haiku просто скипается (реджект без подсказки / чипы) — не человек, не зависание. `zero_match_category_id` пишется в `_apply_verdict` в meta (merge, переживает пассы) и чистится при смене категории на resubmit (route уже перечитывает категорию).

### 4.2 Подавление group-мисматча при m==1 / направленном совпадении (критика «сумка на плече»)

`_category_mismatch` (MS:134–150) получает гард — **проверено: существующий эскейп MS:124–127 закрывает только мульти-ось и НЕ закрывает этот путь**:

```python
def _category_mismatch(result, declared_group, threshold) -> str | None:
    if not declared_group or not result.approved:
        return None
    # Направленные сигналы: ровно одна видимая вещь подходит под заявленную группу (m==1 —
    # «категория называет вещь»: сумка на плече при главной-по-заметности куртке), либо модель
    # явно сказала, что вещь заявленной группы есть → мисматча НЕТ, судим ту вещь.
    if result.items_matching_declared == 1 or result.declared_match in ("main_match", "other_match"):
        return None
    detected = result.detected_group
    if detected is None or detected == declared_group:
        return None
    conf = result.confidence_category
    if conf is None or conf < threshold:
        return None
    return detected
```

**Порог реджекта group-мисматча ОСТАЁТСЯ 0.80** (`moderation_confidence_threshold`) — v1 тихо снижал его до 0.75 через «параметризацию тестов»; это отдельное изменение поведения, и мы его НЕ делаем. 0.75 (`moderation_mismatch_suggest_threshold`) гейтит только ПОКАЗ подсказки в M0/атомик-ветках. Снижение 0.80→0.75 — решение после недели телеметрии acceptance (§8 п.2), гейт PM+BA. KIDS-гард из §4.1 применяется и здесь (подсказка KIDS↔взрослая → None).

### 4.3 Новый Haiku-вызов `detect_group_in_text` (moderation.py, рядом с `match_item_in_text` :965)

Точный клон паттерна: `_TEXT_MODEL` (haiku-4-5), nonce-fence `<<<UNTRUSTED_{nonce}>>>`, `foreign_client`, `_fence_user_text(title, 80)` + `(description, 600)`, fail-closed → `None`, ответ enum-валидирован против `_GROUP_KEYS`. Наружу — тот же класс данных, тому же адресату (трансбордер не расширяется, license подтвердил); D-05 в `docs/DECISIONS.md` и privacy-notice лендинга дополнить: «текст объявления используется и для проверки соответствия категории». Пустой/односложный текст («Отдам», emoji) честно даёт None → generic-реджект; доля пустых текстов замеряется телеметрией §8 п.9 ДО релиза; недостающий эскейп-хатч для этой массы — анти-петля §4.1 (второй проход с той же категорией → человек, который и одобрит).

### 4.4 Пер-осевой порог счёта

`_resolve_multiple_items` вызывается (MS:331–333, :348–350) с `threshold=settings.moderation_count_confidence_threshold` (0.70) вместо 0.80. Сигнатура не меняется. D-27-порог 0.80 остаётся для condition-оси и group-мисматча.

### 4.5 Остаток `count_uncertain` (MS:351–352) — замена прямого ухода к человеку, БЕЗ silent-pass

```python
if multi == "uncertain":                     # второе чтение тоже uncertain
    labels = _merge_labels(main_r, focus)
    if labels and _deadline_ok() and text_calls < _MAX_TEXT_CALLS_PER_PASS:
        text_calls += 1
        matched = await match_item_in_text(settings, labels=labels,
                                           title=title, description=description)
        # КРИТИЧНО: присваиваем `matched` (не только label_hint) — need_reassess на MS:385
        # (`matched is not None`) обязан сработать, иначе мульти-лот аппрувится без
        # пере-оценки названной вещи (инвариант MS:114-116 «NEVER a silent pass»).
        if matched is not None:
            label_hint = matched             # → focused re-assess ниже (существующий путь)
        else:
            return replace(focus, approved=False,
                           reason=RejectionReason.AMBIGUOUS_MULTIPLE, item_labels=labels)
    elif labels:
        return replace(focus, approved=False,
                       reason=RejectionReason.AMBIGUOUS_MULTIPLE, item_labels=labels)
    else:
        return _review_result(_audit_meta(focus), "count_uncertain")  # реально нечего показать
```

**Страховка named-item-пути** (security-important «text steering removes backstop»): в ветке `need_reassess`-approve (MS:401–404) перед `return second` прогоняются `_category_mismatch(second, declared_group, threshold)` и `_atomic_mismatch(second, ...)` — юзер-текст может ВЫБРАТЬ вещь, но выбранная вещь проходит те же анти-inflation оси; мисматч → recoverable-реджект, не аппрув. Монотонность не задета (реджект от second и так стоит).

### 4.6 Атомарная сверка (кейс А) — после group-мисматч-оси (MS:375–382), перед assessment-осью

Константы в `category_service.py` — пары выведены из ФАКТИЧЕСКИХ `base_price_points` (сверено с :40–102). **Заявление v1 «6 пар покрывают все ценодвигающие» было ложным и снято** — курируются ВСЕ same-group пары с разной ценой, где дешёвая сторона надёжно опознаётся лексиконом:

```python
ATOMIC_LABEL_LEXICON: dict[str, tuple[str, ...]] = {   # однозначные слова; матч ПО ТОКЕНАМ
    "BOTTOMS_SHORTS": ("шорты",), "BOTTOMS_SKIRTS": ("юбка", "юбки"),
    "BOTTOMS_JEANS": ("джинсы",),
    "FOOTWEAR_HOME": ("тапочки", "тапки", "сланцы"),
    "OUTERWEAR_VESTS": ("жилет", "жилетка"),
    "BAGS_CLUTCHES": ("клатч", "кошелек", "кошелёк"),
    # намеренно НЕТ: «брюки» (визуально путается с джинсами, цены равны), «кофта» и т.п.
}
DISTINCT_ATOMIC_PAIRS: frozenset[frozenset[str]] = frozenset({
    # каталожные (цены равны, вред — discoverability):
    frozenset({"BOTTOMS_SKIRTS", "BOTTOMS_SHORTS"}), frozenset({"BOTTOMS_SKIRTS", "BOTTOMS_JEANS"}),
    # ценодвигающие — ПОЛНОЕ покрытие фактического прайса:
    frozenset({"FOOTWEAR_HOME", "FOOTWEAR_SNEAKERS"}), frozenset({"FOOTWEAR_HOME", "FOOTWEAR_BOOTS"}),
    frozenset({"FOOTWEAR_HOME", "FOOTWEAR_SHOES"}), frozenset({"FOOTWEAR_HOME", "FOOTWEAR_SANDALS"}),  # 3 vs 9
    frozenset({"OUTERWEAR_VESTS", "OUTERWEAR_JACKETS"}), frozenset({"OUTERWEAR_VESTS", "OUTERWEAR_COATS"}),
    frozenset({"OUTERWEAR_VESTS", "OUTERWEAR_PUFFERS"}), frozenset({"OUTERWEAR_VESTS", "OUTERWEAR_RAINCOATS"}),  # 9 vs 12
    frozenset({"BAGS_CLUTCHES", "BAGS_BAGS"}), frozenset({"BAGS_CLUTCHES", "BAGS_BACKPACKS"}),  # 6 vs 9
})
# ЧЕСТНО НЕ ПОКРЫТО (задокументировано, телеметрия §8 п.6 — downstream-proxy):
# KIDS_ACCESSORIES(3)↔KIDS_*(6) — лексикон «детский аксессуар» ненадёжен; дельта 3 балла;
# ACCESSORIES внутри группы — цены равны. Расширение — по метрикам, не по заявлению.
```

Хелпер `_atomic_mismatch(base, declared_atomic_key, *, label_hint) -> str | None` — все три предохранителя из критики:

```python
def _atomic_mismatch(base, declared_atomic_key, *, label_hint):
    if label_hint is not None or not settings.moderation_atomic_check_enabled:
        return None                      # clarify/named-пасс: вещь уже названа — не судим соседей
    if not base.item_labels:
        return None
    def atomics_of(label: str) -> set[str]:
        tokens = re.split(r"[ \-]+", label.casefold())   # token-match: «Джинсовые шорты» → {шорты}
        return {key for key, words in ATOMIC_LABEL_LEXICON.items()
                if any(t in words for t in tokens)}
    per_label = [atomics_of(lb) for lb in base.item_labels]
    if any(declared_atomic_key in s for s in per_label):
        return None                      # какой-то лейбл = заявленный атомик (юбка+джинсы в кадре) → no-op
    first = per_label[0]                 # судим ТОЛЬКО самый заметный лейбл
    if len(first) != 1:                  # 0 (не маппится) или ≥2 («юбка-шорты» → оба токена) → no-op
        return None
    det = next(iter(first))
    if frozenset({det, declared_atomic_key}) not in DISTINCT_ATOMIC_PAIRS:
        return None
    if (base.confidence_category or 0.0) < settings.moderation_mismatch_suggest_threshold:
        return None
    return det
```

Кейс А работает и на естественных лейблах: «Джинсовые шорты» → токен «шорты» → `BOTTOMS_SHORTS` (v1 exact-match тихо регрессировал). «Юбка, Джинсы» (отдаю юбку, на мне джинсы) → лейбл «Юбка» = заявленный атомик → no-op. «Клатч, Сумка» (сумка на плече) → «Клатч» = заявленный → no-op. `declared_atomic_key = category.key` добирается в начальный fetch (MS:248–268). **D-44/owner-lock:** модель по-прежнему классифицирует только в группы; сверка целиком кодовая, по курируемому списку — оформить поправкой-примечанием к D-44. Контракт: `suggested_category_key` → `_moderated_payload` + ItemRead-meta + TS-зеркало (один PR, Note-1). В `_apply_verdict` — симметрия BUG-1: **и `suggested_group`, и `suggested_category_key` ставятся ТОЛЬКО из meta текущего result и pop'аются иначе** (закрывает stale-подсказку двух уровней из прошлых проходов): `meta["suggested_group"] = result.meta.get("suggested_group")`-семантика вместо merge-наследования, `meta.pop(...)` для обоих ключей при `reason != CATEGORY_MISMATCH`.

**UX атомик-ветки (специфицировано, v1 молчал):** payload несёт `suggested_category_key`; карточка показывает «Похоже, это {name атомика}» + one-tap accept (пикер пре-скоупнут на группу атомика с пре-селектом); `suggested_group=null` при этом НЕ рендерит «Скорее всего это раздел undefined» — MyItemCard.tsx:162 условие уже null-safe, MyItemsScreen.tsx:117 передаёт scope из `suggested_category_key`-группы. **Одношаговое рекавери кейса Б:** M0-реджект тоже прогоняет `_atomic_mismatch`-лексикон по item_labels детект-группы и кладёт `suggested_category_key` РЯДОМ с `suggested_group` — один тап чинит оба уровня (не 2 из 3 попыток на категорию).

### 4.7 PHOTO_UNCLEAR — оживить с гейтом серьёзности (assessment-ось, перед вторым чтением MS:384–400)

```python
severe = ("item_not_visible" in base.photo_issues
          or (len(base.photo_issues) >= 2 and (base.presentation_quality or 1.0) <= 0.3))
photo_unclear_shown = any(a.get("reason_code") == "photo_unclear"
                          for a in (prev_meta.get("attempts") or []))
if (settings.moderation_photo_unclear_enabled and severe and not photo_unclear_shown
        and (base.condition is None or base.unpriceable)):
    return replace(base, approved=False, reason=RejectionReason.PHOTO_UNCLEAR,
                   meta={**base.meta, "photo_issues": base.photo_issues})
# одиночный мягкий флаг (glare/cluttered — норма жанра селфи) при condition=None →
# СУЩЕСТВУЮЩЕЕ бесплатное второе чтение (не реджект за счёт юзера); повторный показ → человек
```

Гейт — **по attempts-истории** («PHOTO_UNCLEAR ещё не показывался этому item»), не по `resubmit_count==0`: юзерша, потратившая первую попытку на категорию, получает тот же опыт (критика непоследовательности закрыта). Гейт серьёзности сохраняет инвариант «селфи не реджектятся сами по себе»: одиночный `glare`/`cluttered` больше не триггер. `item_not_visible` при уверенном condition — противоречивый вывод: НЕ реджектим (condition есть → обычный прайсинг-путь), только телеметрия рассинхрона.

**UX-контракт (закрывает критику «meta клиент не видит»):** `photo_issues` добавляется в `_moderated_payload` (whitelist-ветка REJECTED) + ItemRead + TS-зеркало; `REASON_TEXT[PHOTO_UNCLEAR]` переписывается на нейтральное «По фото не получилось разглядеть вещь — посмотри подсказки и попробуй ещё раз», а карточка рендерит пер-тегные не-обвиняющие RU-подсказки (мобильный copy-map: `item_cropped` → «вещь обрезана краем кадра — отойди чуть дальше», `too_dark` → «темновато — попробуй ближе к окну», `cluttered` → «вещь теряется среди других предметов — положи отдельно», …) + primary CTA «Пересними». Тот же copy-map используется веткой `zero_match_text_backs_declared` (фото-first сообщение «на фото не удалось разглядеть {категорию} — пересними крупнее»).

### 4.8 Fallback-теги диагностируемости

- MS:321–324 (модельный needs_review): `return replace(main_r, meta={**main_r.meta, "fallback": "model_flagged"})` — кодом не ослабляем.
- `_apply_verdict` NEEDS_REVIEW-ветка (MS:473–480): `meta.setdefault("fallback", "model_flagged" if result.needs_manual_review else "unpriceable")`.
- Новый тег `zero_match_repeat` (§4.1). SQL-телеметрия — `COALESCE(fallback, 'legacy_untagged')` для старых item'ов.

### 4.9 Таблица «путь → человек: было / стало»

| Путь (тег) | Было | Стало | Предохранитель |
|---|---|---|---|
| кейс-Б-форма (m==0) | 2 vision → человек | **M0 → CATEGORY_MISMATCH за 1 вызов** (только no_match@≥0.70) | unclear/None → лестница; повтор с той же категорией → человек (`zero_match_repeat`); KIDS-гард |
| `count_uncertain` остаток | человек | порог 0.70 → ambiguous-путь; text-match → focused re-assess (с анти-inflation осями) / чипы; человек только при пустых лейблах | `matched` присваивается → silent-pass невозможен |
| модельный `needs_review` | человек, слепой | человек, тег `model_flagged`; объём падает промптом шага 5 | shadow-прогон borderline-prohibited ДО мержа |
| `unpriceable` (condition None) | 2-е чтение → человек | severe photo_issues + не показывался → recoverable PHOTO_UNCLEAR; мягкий флаг → старое 2-е чтение; повторно → человек, тег `unpriceable` | kill-switch; гейт по attempts |
| group-мисматч m==1 | ложный реджект (сумка на плече) | подавлен (m==1 / main_match / other_match) | — |
| `tier_disagreement`, `unreadable_photos`, infra-теги, report-recheck, autohide | человек | **не трогаем** | — |

---

## 5. Ручки config.py (после :103; комментарий :107–108 переписать)

| Ручка | Дефолт | Зачем |
|---|---|---|
| `moderation_count_confidence_threshold: float` | `0.70` | Пер-осевой порог счёта (модель хронически 0.7–0.8). 0.80 остаётся для condition и group-мисматч-реджекта |
| `moderation_no_match_confidence_threshold: float` | `0.70` | Гейт САМОГО реджекта M0 (no_match с conf ≥) — не только подсказки |
| `moderation_mismatch_suggest_threshold: float` | `0.75` | Порог ПОКАЗА `suggested_group`/`suggested_category_key`. Реджект-порог group-мисматча НЕ снижается |
| `moderation_zero_match_enabled: bool` | `True` | Kill-switch M0 (откат одним env) |
| `moderation_atomic_check_enabled: bool` | `True` | Kill-switch атомарной сверки |
| `moderation_photo_unclear_enabled: bool` | `True` | Kill-switch PHOTO_UNCLEAR |
| `item_max_resubmits` | `2 → 3` | Recoverable-реджектов больше; счётчик ОСТАЁТСЯ анти-инъекционным лимитом (B-53) — исключение recoverable из капа отклонено |
| `neuro_escalation_model_id: str` | `""` | **Фаза 2.** `""` = та же `neuro_model_id`. Только env (churn моделей — вердикт license) |
| `neuro_escalation_timeout_sec: int` | `60` | **Фаза 2.** Отдельный таймаут opus-вызовов (p90 > 30s на 5 фото); `worker.py:63` job_timeout пересчитать |

**Комментарий cost-guard (config.py:107) — переписать честно** (закрывает обе математические критики): «Кап resubmits 3 = 4 модерационных пасса на item. Worst pass ≤6 vision: sonnet-only (standard $3/$15, ~10k in / 0.4k out ≈ $0.036/вызов) ≈ $0.22/пасс → worst item ≈ **$0.9–1.0**. Фаза-2-гибрид: opus-вызовы капятся ПЕР-ITEM (≤2 за жизнь item, счётчик `escalation_calls` в moderation_meta) → worst item ≈ **$1.0–1.1**. Прежний «$0.75» был Sonnet-эрой с капом 2 и intro-прайсом (истекает 2026-08-31) — потолок осознанно поднят до $1.1/item, средний ≤$0.05; opus-only ЗАПРЕЩЁН».

---

## 6. Выбор модели / каскада + $/вещь

**Фаза 1: claude-sonnet-5, без свапа.** Оба кейса — баги правил (консенсус + license: «не платить 3× за Opus, чтобы замаскировать баг правил»). Все цифры — по **standard-прайсу** (intro истекает 2026-08-31, через ~7 недель): sonnet-5 $3/$15, opus-4-8 $5/$25, haiku-4-5 $1/$5.

| Путь | Было | Стало (Фаза 1, standard-прайс) |
|---|---|---|
| Happy-path | 1 vision ≈ $0.036 | 1 vision ≈ $0.036–0.04 (промпт +~500 ток., схема +~150) |
| Кейс Б-тип | 2 vision + человек | 1 vision (+1 Haiku при conf<0.75) ≈ $0.04 |
| Кейс А-тип | 2 vision → ACTIVE под чужим ярлыком | 1 vision ≈ $0.04, реджект с атомик-подсказкой |
| unpriceable+severe issues | 2 vision + человек | 1 vision → PHOTO_UNCLEAR |
| Haiku (`detect_group_in_text`, count-match) | — | +$0.001–0.002/вещь; **кап 2/пасс энфорсится счётчиком** + дедлайн-чек |

Средняя цена/вещь не растёт (меньше вторых чтений). Месячный конверт: 30/день ≈ $33–40/мес standard — не ограничитель. Worst-case латентность: main(94s)+M0-haiku(30s)+focus(61s) — дедлайн-чеки перед каждым внешним вызовом гарантируют «hitting deadline → human» и на новых путях; pre-existing факт «второе assessment-чтение при полных ретраях недостижимо (155s>150)» задокументирован как известное поведение (не регрессия этой правки).

**Фаза 2 (опционально, НЕ блокер):** гибрид «sonnet-main → opus-4-8 на эскалациях» — `neuro_escalation_model_id` в двух вызовах `_reading(..., escalate=True)`: focus при `multi=="uncertain"` (MS:337) и second-assessment (MS:394); `make_moderation_providers(settings, storage) -> (main, escalation)`; тело запроса отличается только строкой `model` (трансбордер не расширяется — подтверждено по :637–639/:694–716). **Условия включения (все):** (1) неделя метрик Фазы 1 показывает высокий остаток `count_uncertain`/`tier_disagreement`; (2) shadow-прогон на 20–50 item'ах (обязательно кейсы 2, 250, 37) — human-review-rate + mismatch-catch; (3) ре-тюнинг порогов под калибровку Opus (**токенайзер ТОТ ЖЕ, что у sonnet-5** — v1 ошибался; ре-тюнить только калибровку score, не токен-бюджеты); (4) `neuro_escalation_timeout_sec=60` + пересчёт job_timeout; (5) **фолбэк деградации: escalation transient-exhausted → одна попытка main-провайдером до человека** (монотонность не задета — фолбэк только читает, реджект любого чтения стоит); (6) пер-item кап opus-вызовов = 2. Включение = env-var; откат = стереть. **opus-only и haiku-main отклонены** (прежние причины + потолок).

---

## 7. Прогон кейсов А и Б

**Кейс Б** (селфи футболка+шорты, заявлено BAGS): B-40 ок → main-чтение: labels [Футболка, Шорты], m=0, detected=BOTTOMS@0.75, `declared_group_match="no_match"@0.9+` (калибровка бьёт в паттерн), needs_review=false. **M0:** no_match@0.9 ≥ 0.70, не повтор → **CATEGORY_MISMATCH, suggested_group=BOTTOMS + suggested_category_key=BOTTOMS_SHORTS (лексикон по лейблу «Шорты»), mismatch_kind=zero_match, vision_calls=1**. Один тап → resubmit сразу с верным атомиком → аппрув (двухступенчатый каскад v1 устранён). Деградации: модель хеджирует `unclear@0.5` → M0 молчит → мульти-ось/лестница как раньше (не реджект, не выжигание попыток); conf_cat 0.6 → haiku-корроборация; текст «отдаю сумку» → `zero_match_text_backs_declared` → фото-first карточка «пересними»; юзерша resubmit'ит ту же категорию с теми же фото → `zero_match_repeat` → **человек** (петля смерти невозможна, fail-to-human сохранён). Инъекция в тексте: может только убрать/оставить подсказку на УЖЕ решённом реджекте — не отменить его и не одобрить (B-53 worst-case).

**Кейс А** (то же селфи, заявлено BOTTOMS_SKIRTS): main: m=1, main_match → M0 и group-мисматч молчат (группа верна, D-44 нетронут). **Атомарная сверка:** первый лейбл «Шорты» (или «Джинсовые шорты» — token-match) → BOTTOMS_SHORTS; ни один лейбл не маппится в SKIRTS; пара ∈ PAIRS; conf 0.75 ≥ 0.75 → **CATEGORY_MISMATCH «похоже, это шорты», suggested_category_key, vision_calls=1**. Контр-кейсы: «Брюки»→джинсы — «брюки» не в лексиконе → аппрув; «Юбка-шорты» → оба токена → ambiguous → no-op; отдаю юбку в кадре с джинсами → лейбл «Юбка» = заявленный → no-op; clarify-пасс (label_hint) → skip. **Инвариант «селфи не реджектятся сами по себе» соблюдён по построению всех трёх новых осей.**

---

## 8. Телеметрия (ежедневная сводка по `moderation_meta`; SQL с `COALESCE(fallback,'legacy_untagged')`)

1. Распределение fallback-тегов + доля NEEDS_REVIEW — главная метрика «человека реже»; отдельно `zero_match_repeat` (= частота ложного m=0 на честных юзерах — **STOP-метрика M0**).
2. Acceptance recoverable-кодов по `mismatch_kind` (zero_match / zero_match_text_backs_declared / group / atomic): % принявших подсказку и дошедших до ACTIVE (proxy-precision), % брошенных (proxy-FP). **STOP-критерии отката (kill-switches §5):** abandon-rate zero_match > 40% ИЛИ acceptance < 30% за 3 дня → `moderation_zero_match_enabled=false`; аналогично atomic и PHOTO_UNCLEAR.
3. Гистограммы `*_confidence` по осям + матрица `declared_group_match × items_matching_declared` (частота рассинхрона сигналов) + **распределение condition_confidence и condition_conflict ДО/ПОСЛЕ промпта** — телеметрический гейт на анти-hedging-сдвиг (критика №4): рост доли cond_conf≥0.80 при неизменном mix фото → откат калибровочного блока.
4. `vision_calls` и `text_calls`/вещь (средн./p95) vs до правки.
5. Overturn-rate ручной очереди по тегам (manual_approve >90% = очередь всё ещё широка).
6. Downstream false-accept proxy: report-recheck/autohide по item'ам с низкими conf / conservative-прайсингом / **непокрытым атомик-парам (KIDS)**.
7. Chip-miss-rate: доля clarify через «Другая вещь…» мимо чипов (решение о подъёме `_MAX_ITEM_LABELS` для меты).
8. UX: время загруз→реджект→исправление→approve (цель < 2 мин); CRM показывает fallback-теги (bulk-actions).
9. Доля пустых/односложных текстов (замерить ДО релиза — калибрует ожидания от haiku-корроборации). 10. Ликвидность-72ч по когортам.

Решение по Фазе 2 — по п. 1, 3, 5 через неделю.

---

## 9. Тесты (backend/tests/test_moderation.py)

**Новые:**
- `test_parse_reads_declared_match_confidence_and_photo_issues` — все три поля; `"banana"` → None; photo_issue вне `PHOTO_ISSUES` дропается (и тест, что DEFECT_FLAGS-токены НЕ проходят в photo_issues — разные whitelists); absent → `[]`/None.
- M0: `test_zero_match_rejects_with_both_suggestions` (кейс Б: 1 vision, suggested_group + suggested_category_key, mismatch_kind, WS-payload); `test_zero_match_requires_no_match_verdict` (m=0 + `unclear@0.9` → M0 молчит, старая лестница); `test_zero_match_requires_match_confidence` (no_match@0.5 → молчит); `test_zero_match_none_verdict_never_fires` (parse-fail/gemini → молчит); `test_zero_match_repeat_same_category_goes_human` (тег `zero_match_repeat`); `test_zero_match_kids_never_suggests_adult_group`; `test_zero_match_text_backs_declared_branch`; `test_zero_match_skipped_on_clarify_pass`; `test_zero_match_kill_switch`.
- Group-мисматч: `test_group_mismatch_suppressed_on_single_match` (m==1, пальто@0.85 + declared BAGS → НЕ реджект); `test_group_mismatch_suppressed_on_other_match`; `test_group_mismatch_reject_threshold_stays_080` (conf 0.76 → не реджект).
- Атомик: `test_atomic_case_a_token_match` («Джинсовые шорты» → SHORTS); `test_atomic_first_label_only` ([Юбка, Джинсы], declared SKIRTS → no-op); `test_atomic_noop_when_any_label_is_declared` ([Клатч, Сумка], declared CLUTCHES → no-op); `test_atomic_ambiguous_token_noop` («Юбка-шорты»); `test_atomic_skips_on_label_hint`; `test_atomic_all_price_pairs_covered` (программная проверка: каждая same-group пара с разными base_price_points, чья дешёвая сторона в лексиконе, есть в PAIRS); `test_atomic_kill_switch`.
- Count: `test_count_axis_dedicated_threshold` (0.72 → ambiguous); `test_uncertain_remainder_sets_matched_and_reassesses` (**проверяет, что второе чтение РЕАЛЬНО запускается** — silent-pass regression-тест); `test_reassessed_named_item_passes_mismatch_axes` (second с чужой группой/атомиком → recoverable-реджект, не аппрув); `..._no_match_chips` / `..._empty_labels_human`.
- PHOTO_UNCLEAR: `test_severe_issues_reject_first_show` (photo_issues в payload, второго чтения не было); `test_single_soft_flag_keeps_second_reading` (glare при condition=None → НЕ реджект — селфи-инвариант); `test_gate_by_attempts_history_not_resubmit_count`; `..._second_show_goes_human`; `..._kill_switch`.
- Бюджеты/дедлайн: `test_text_calls_capped_at_two_per_pass`; `test_deadline_skips_haiku_not_hangs`.
- Data-min: расширить `test_anthropic_request_is_data_minimized*` (тело vision без title/description); `test_text_group_prompt_is_data_minimized` (nonce, нет phone/user_id/district/declared_condition); `test_text_group_enum_validation_drops_junk`.
- Промпт-пины (substring): «СТРОГО в одном случае» (шаг 5), «Будь строгим к запрещёнке» (сохранение), «ВАЖНОЕ ИСКЛЮЧЕНИЕ — condition_confidence» (carve-out), «СОПОСТАВЬ» (шаг 3), enum photo_issues.
- Meta-гигиена: `test_suggestions_never_stale_across_passes` (zero_match-проход → atomic-проход: в meta только ключи ЭТОГО вердикта).
- Fallback-теги: `test_needs_review_and_unpriceable_tagged`.
- (Фаза 2) `test_escalation_second_provider` / `test_escalation_fallback_to_main_on_exhaustion` / `test_escalation_calls_capped_per_item`.

**Править (сверено с working tree):** `test_resubmit_capped_at_two` (tests/test_items_api.py:174) → кап 3; `test_uncertain_count_gets_second_reading_then_human` → новые исходы (в тестовой среде stub → match_item_in_text вернёт None → чипы при непустых labels; **убедиться, что `_multi_result`-фикстура несёт item_labels**, иначе тест пройдёт по-старому и замаскирует ветку). `test_category_mismatch_helper` / `test_confident_group_mismatch` НЕ ломаются (порог 0.80 сохранён) — v1 зря обещал их чинить; добавить к ним только кейсы подавления m==1. Настройки — мутацией `get_settings()`-синглтона (`monkeypatch.setattr`), НЕ `cache_clear()` (project memory).

**Shadow-прогон — условие мержа Фазы 1** (не только Фазы 2): 20–50 сохранённых item'ов (обязательно item 2, близнец 250, item 37 + borderline-prohibited: милитари-куртка, реплика с кривым лого, пневматика-лукалайк) на новом промпте; критерий: prohibited/needs_review на borderline-наборе не ослабли vs старый промпт, mismatch-catch на кейсах А/Б = 100%, ложных M0 на честном наборе — 0.

---

## 10. Что сознательно НЕ делаем и почему

1. **Свап модели сейчас / opus-only / haiku-main** — кейсы провалились на правилах; opus — Фаза 2 (env-ручка + shadow-eval + метрики + пер-item кап + timeout + фолбэк).
2. **Текст юзера в vision** — запрещено навсегда (B-53 CRITICAL + трансбордер-регрессия).
3. **`distinct_item_groups` / `worn_on_person` в схеме** — дублируют/без потребителя.
4. **Исключение recoverable-реджектов из resubmit-капа** — счётчик = анти-инъекционный лимит B-53; вместо этого кап 2→3 + одношаговое рекавери (двойная подсказка) + анти-петля → человек.
5. **`group_disagreement → человек`** — противоречит мета-цели; generic-реджект + repeat→человек безопаснее и дешевле.
6. **Снижение group-мисматч-порога 0.80→0.75** — было тихим изменением v1; отложено до телеметрии acceptance (гейт PM+BA).
7. **Infra re-enqueue** (`provider_error`/`transient_exhausted`/…) — отложено; вернуться по телеметрии.
8. **Ослабление модельного `needs_review` кодом** — монотонность; частоту снижает только промпт (под shadow-гейтом).
9. **Сплошная 41-атомарная сверка / `detected_atomic` в схеме** — морфология RU даст ложные реджекты; курируемые пары + честный список непокрытого + телеметрия.
10. **KIDS_ACCESSORIES↔KIDS_* пары** — лексикон ненадёжен, дельта 3 балла; мониторим downstream-proxy (§8 п.6).
11. **Hash(photos, category_id) как отдельный механизм** — анти-петля через `zero_match_category_id` проще и покрывает тот же кейс (фото между resubmit'ами с той же категорией меняются редко; если сменились — новый честный проход оправдан).
12. **Ресайз >1200px, Batch API, prompt-caching** — прежние причины.
13. **Смена консервативного прайсинга / condition-порога 0.80** — инвариант «сомнение не завышает цену» защищён теперь и от промпт-канала (carve-out + телеметрический гейт §8 п.3).

**Сопутствующие обязательства:** D-05 (текст → категорийная сверка, тот же адресат) и D-44 (кодовый атомарный пост-чек) в `docs/DECISIONS.md`; privacy-notice лендинга; `neuro_no_train=True` остаётся (контрактный, model-agnostic; ключ — first-party Commercial API); rollback-план: `NEURO_PROVIDER=stub` глушит все новые оси по построению (stub не эмитит новые поля; haiku скипается на не-anthropic), три kill-switch'а — точечный откат, `item_max_resubmits=3` переживает откат (безвредно, задокументировано). Гейты перед мержем: security-reviewer (B-53/монотонность на diff'е), tester (регрешн лестницы); пороги/экономика очереди дальше — только PM+BA.

---

## 11. Ответы red-team (каждое критичное → что изменено)

1. **M0 игнорирует declared_match_confidence; unclear/None не ветируют** → ПРИНЯТО. M0 переведён с «вето» на «гейт»: реджект ТОЛЬКО при `declared_match == "no_match"` И `confidence_declared_match ≥ 0.70` (§4.1); unclear/None/main/other → обычная лестница. Пограничные вещи (туника/комбинезон/боди/парео/детское) дополнительно направляются промптом шага 3 в «unclear или main_match, НЕ no_match». Это же закрывает UX-критику (тот же дефект) и cost-критику «вето испаряется на gemini» (None не стреляет никогда).
2. **Детерминированная петля смерти при ложном m=0** → ПРИНЯТО. `zero_match_category_id` в meta: повторный проход с неизменённой категорией после zero_match-реджекта → `_review_result("zero_match_repeat")` — fail-to-human мини-лестницы (§4.1). Кап не выжигается, человек достижим за 2 попытки.
3. **Атомик стреляет по соседнему лейблу / «сумка на плече» / после matched** → ПРИНЯТО целиком: судится только первый лейбл; no-op если ЛЮБОЙ лейбл маппится в заявленный атомик; skip при `label_hint`/named-пассе (§4.6). Селфи-инвариант восстановлен.
4. **Калибровка давит condition_confidence → обход консервативного прайсинга** → ПРИНЯТО. Калибровочный блок распространяется только на category/declared_match/count-оси; явный carve-out «condition_confidence не завышай» согласован с шагом 4 (противоречие инструкций устранено); телеметрический гейт §8 п.3 (сдвиг распределения cond_conf/conflict) + substring-pin тест.
5. **Сужение needs_review без offline-eval** → ПРИНЯТО. Shadow-прогон 20–50 item'ов с borderline-prohibited кейсами — УСЛОВИЕ МЕРЖА Фазы 1 (§9), критерий «prohibited/needs_review не ослабли»; pin-тест «Будь строгим к запрещёнке».
6. **Ложное утверждение «эскейп MS:124–127 покрывает m==1» / other_match не консультируется** → ПРИНЯТО, утверждение снято (проверено по коду — не покрывал). `_category_mismatch` подавляется при `items_matching_declared == 1` ИЛИ `declared_match ∈ {main_match, other_match}` (§4.2).
7. **Price-integrity: «6 пар покрывают все ценодвигающие» ложно** → ПРИНЯТО. Заявление снято; пары выведены из фактического прайса: FOOTWEAR_HOME×4, VESTS×4, CLUTCHES×2 + 2 каталожные = 12 пар (§4.6); непокрытое (KIDS_ACCESSORIES, равноценные) задокументировано + downstream-телеметрия; программный тест полноты покрытия. Снятые human-backstop'ы компенсированы: named-item re-assess прогоняет group+atomic оси перед аппрувом (§4.5).
8. **Кейс А хрупок: exact-match vs «Джинсовые шорты»** → ПРИНЯТО. Token-match (split по пробелам/дефисам) с ambiguity-гардом (≥2 атомика в одном лейбле → no-op) (§4.6).
9. **SILENT-PASS: `matched` не присваивается** → ПРИНЯТО (проверено: MS:385 читает `matched`). Сниппет присваивает `matched = await match_item_in_text(...)` (§4.5) + regression-тест «второе чтение реально запускается».
10. **Cost-guard: 4 пасса, не 3; intro-прайс истекает** → ПРИНЯТО. Потолок пере-выведен на 4 пассах и standard-прайсе: sonnet-only ≈ $1.0, гибрид ≈ $1.1 с пер-item капом opus=2; комментарий config.py:107 переписан; месячные конверты пересчитаны (§5, §6). Кап 3 сохранён (нужен воронке), потолок честно поднят — license явно разрешал «осознанно принять и задокументировать».
11. **Phase 2 не переживает деградацию opus** → ПРИНЯТО. Условия включения дополнены: `neuro_escalation_timeout_sec=60`, пересчёт job_timeout, фолбэк «escalation exhausted → 1 попытка main до человека», пер-item кап opus (§6). Плюс исправлен факт: токенайзер sonnet-5 = opus-4-8 (сверено с актуальным каталогом моделей) — ре-тюнинг только калибровки score.
12. **PHOTO_UNCLEAR без UX-контракта** → ПРИНЯТО. `photo_issues` → payload/ItemRead/TS + пер-тегный copy-map + CTA «Пересними»; REASON_TEXT переписан (§4.7).
13. **Триггер PHOTO_UNCLEAR ломает селфи-инвариант** → ПРИНЯТО. Гейт серьёзности: `item_not_visible` ЛИБО (≥2 issues И pq ≤ 0.3); одиночный мягкий флаг при condition=None → существующее бесплатное второе чтение; гейт по attempts-истории вместо resubmit_count (§4.7); контр-пример «на диване, но различима — НЕ cluttered» в промпте.

Важные замечания: KIDS-гард подсказки (§4.1/4.2 — принято); пустой текст (§4.3/§8 п.9 + анти-петля — принято); кап/дедлайн haiku (энфорсится, §4.1/§6 — принято); chip-miss телеметрия (§8 п.7 — принято, подъём `_MAX_ITEM_LABELS` отложен до метрик); stale-подсказки двух уровней (§4.6 meta-гигиена — принято); двухступенчатый каскад (двойная подсказка в M0 — принято); zero_match_text_backs_declared копия (принято); порог 0.80 не снижается (принято); тест-лист исправлен (принято); mobile null-рендер — проверка в том же PR (принято); rollback-хвост задокументирован (принято); photo_issues own whitelist (§3 — принято); infra re-enqueue / hash-механизм — отклонены с обоснованием (§10 п.7/11).

---

## 12. Порядок внедрения (что катить отдельно и как проверять на проде через `moderation_meta`)

**PR-1 — схема+парсер+промпт (безопасен изолированно: новые поля никем не читаются).** `PHOTO_ISSUES` + `_clean_photo_issues`; поля в `_GEMINI_SCHEMA`/`ModerationResult`/`_parse_gemini_payload`; правки промпта (шаги 3/4/5/7 + калибровка); pin-тесты + parse-тесты + data-min-тесты. **Прод-проверка:** сутки трафика — в `moderation_meta` появляются `declared_group_match`/`declared_match_confidence`/`photo_issues`; матрица §8 п.3 (рассинхрон сигналов), распределение cond_conf ДО/ПОСЛЕ (гейт анти-hedging), нулевой сдвиг долей prohibited/needs_review. **Shadow-прогон 20–50 item'ов — здесь, до PR-2.**
**PR-2 — конфиг+M0+подавление group-мисматча.** Ручки §5 (кроме Фазы 2); `detect_group_in_text`; M0 с гейтом/анти-петлёй/KIDS-гардом/двойной подсказкой; гард в `_category_mismatch`; meta-гигиена подсказок в `_apply_verdict`; дедлайн-чеки + `text_calls`-кап; тесты. **Прод-проверка:** `mismatch_kind=zero_match` acceptance/abandon (STOP-критерии §8 п.2), `zero_match_repeat`-частота, vision_calls p95 не вырос. Kill-switch: `MODERATION_ZERO_MATCH_ENABLED=false`.
**PR-3 — атомарная сверка + контракт мобилы.** Лексикон/пары/`_atomic_mismatch`; `suggested_category_key` в payload/ItemRead/TS + карточка atomic-ветки + пре-скоуп пикера (backend+mobile в одном PR, Note-1); тест полноты пар. **Прод-проверка:** acceptance `mismatch_kind=atomic`; report-recheck по непокрытым парам. Kill-switch: `MODERATION_ATOMIC_CHECK_ENABLED=false`.
**PR-4 — count-порог 0.70 + остаток count_uncertain + PHOTO_UNCLEAR.** §4.4/4.5/4.7 + анти-inflation оси на named-пассе + photo_issues в payload + copy-map + кап resubmits 3 + fallback-теги §4.8. **Прод-проверка:** доля NEEDS_REVIEW по тегам ↓, silent-pass regression-тест зелёный, PHOTO_UNCLEAR acceptance, селфи-когорта (glare/cluttered) не показывает всплеска реджектов. Kill-switch: `MODERATION_PHOTO_UNCLEAR_ENABLED=false`.
**PR-5 — доки+CRM.** D-05/D-44 в DECISIONS.md, privacy-notice, fallback-теги в CRM-очереди, дашборд §8.
**Фаза 2 (отдельный трек, после недели метрик):** `neuro_escalation_model_id`/`neuro_escalation_timeout_sec`/фолбэк/пер-item кап + shadow-eval — по условиям §6; гейты HARD RULE #1 заново (PM+BA на пороги, security на diff).

Каждый PR независимо откатываем (kill-switch или revert); порядок обязателен только PR-1 → PR-2/3/4 (поля должны парситься раньше, чем читаться). Гейты перед мержем каждого: `engineering-skills:senior-backend` при написании, security-reviewer + tester суммарно на Фазу 1.

**Файлы:** `/Users/bob/work/swapswap/backend/app/services/moderation.py` (промпт :218–265, схема :278–332, парсер :431–514, `PHOTO_ISSUES`+`_clean_photo_issues`, `detect_group_in_text` рядом с :965), `/Users/bob/work/swapswap/backend/app/services/moderation_service.py` (`_ladder_tail` :315–408, `_resolve_multiple_items` :331/:348, `_category_mismatch` :134–150, `_apply_verdict` :422–533, `_moderated_payload` :536–553), `/Users/bob/work/swapswap/backend/app/services/category_service.py` (лексикон+пары), `/Users/bob/work/swapswap/backend/app/core/config.py` (:96–110), `/Users/bob/work/swapswap/backend/tests/test_moderation.py`, `/Users/bob/work/swapswap/backend/tests/test_items_api.py` (:174), `/Users/bob/work/swapswap/mobile/src/types/item.ts`, `mobile/src/components/.../MyItemCard.tsx`, `mobile/src/screens/items/MyItemsScreen.tsx`, `/Users/bob/work/swapswap/docs/DECISIONS.md` (D-05/D-44).
