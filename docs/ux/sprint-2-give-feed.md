# Sprint 2 — UX Spec: Give-an-item · MyItems · Feed scaffold

> **Сверено с кодом 2026-09-29.** Исторический документ: UX-спека Sprint 2 (июнь 2026). Экраны с тех
> пор переделаны (пивот D-18, атомарные категории, свайп-колода, гео по городу, Shop-first с
> 28.09 — [docs/positioning.md](../positioning.md)); источник правды — код, расхождения ниже.
>
> **Gate:** `voltagent-biz:ux-researcher` (HARD RULE #1). Verdict: **APPROVED TO BUILD**.
> Covers `UploadItemScreen`, `MyItemsScreen`, `FeedScreen` (card render only) + states.
> Out of scope: swipe gestures (Sprint 3), deal/chat (Sprint 5).
> The `impeccable` plugin MUST run before finalizing feed-card visuals, the points-reveal block, and the pending-state animation. Tester uses §7 acceptance criteria verbatim.

## Что в приложении сейчас иначе

- **Вход.** Вкладки «Загрузить» нет: центральная кнопка «Отдать» в баре (маршрут `Give` в
  `mobile/src/navigation/TabNavigatorClassic.tsx` → `mobile/src/screens/upload/UploadItemScreen.tsx`).
  С выкатом Shop она есть только в позиции SWAP Даром (`barLayout` в `mobile/src/lib/shopFeed.ts`,
  D-149); Даром теперь вторая линия продукта.
- **Форма.** Категорию (атомарный список, `mobile/src/components/category/CategoryPicker.tsx`, D-44),
  размер (D-52) и состояние человек выбирает сам, нейромодерация проверяет. Строки «Категорию и
  баллы определит приложение по фото» нет. Цену отдающая может снизить числом, пока вещь ACTIVE без
  заявок (D-150, `mobile/src/components/items/LowerPriceSheet.tsx`).
- **Состояний четыре:** NEW «новое», LIKE_NEW «почти новое», GOOD «хорошее», FAIR «с историей»
  (`conditionLabel` в `mobile/src/lib/itemText.ts`); «поношенное» не используется. Тексты раскрытия
  баллов — `pointsRevealCopy` / `revealLead` там же.
- **Статусы** (`statusChip` в `mobile/src/lib/itemText.ts`): PENDING «Проверяем», NEEDS_REVIEW «На
  проверке», PENDING_ACCEPTANCE «Хотят забрать», RESERVED «Зарезервирована», CHARITY_PENDING «В
  благотворительность». Чипов «Кто-то выбрана» и «Заблокирована» нет.
- **Отказ модерации.** Кодов семь (добавлены `ambiguous_multiple`, `category_mismatch`, `menswear`,
  `damaged`), тексты переписаны: `REASON_TEXT` в `backend/app/services/moderation.py`. Пересдач до
  трёх (`item_max_resubmits`), а не две. Модерация живая (LLM-vision за `ModerationProvider`), а не
  стаб; уведомление о прохождении — пуш/WS «Вещь уже в ленте» (`mobile/src/lib/pushCopy.ts`).
- **«Мои вещи»** — не вкладка, а экран стека из профиля (`mobile/src/screens/items/MyItemsScreen.tsx`,
  вход в `mobile/src/screens/profile/ProfileScreen.tsx`).
- **Лента** — не вертикальный список, а свайп-колода (`mobile/src/components/feed/SwipeDeck.tsx`,
  `SwipeCard.tsx`, `CardChrome.tsx`). Заголовок не «Рядом», а имя ленты «SWAP Даром»
  (`mobile/src/components/feed/LayerWordmark.tsx`). По умолчанию вкладка «Лента» открывает SWAP Shop
  (`mobile/src/screens/shop/ShopFeedScreen.tsx`), Даром — `FreeFeedScreen` в
  `mobile/src/screens/feed/FeedScreen.tsx`.
- **Гео по городу (D-17), а не по району.** Пустые и гео-состояния: «Не вижу твой город» / «Выбрать
  город» / «В твоём городе пока тихо» (`FeedScreen.tsx`), выбор города — `GeoPicker.tsx`. Пилюли
  «свой / соседний район» на карточке ленты нет; `distance_bucket` остался в API и на карточках
  избранного (`distanceLabel` в `lib/itemText.ts`).

## 1. Give-an-item journey (states + framing)

1. **Entry** (`Загрузить` tab) — big dashed photo-picker zone «Добавь фото вещи» / «до 5 фото, каждое до 8 МБ» / CTA «Выбрать фото». No category/title/points yet (the algorithm decides → showing fields now creates anxiety).
2. **Photo select (1–5)** — thumbnails strip (remove-X, counter «N из 5»), title field (placeholder «Например: джинсы Zara, тёмно-синие», max 60), optional description (max 200). **Pre-submit framing line (the most important copy): «Категорию и баллы определит приложение по фото. Обычно занимает меньше минуты.»** CTA «Отдать даром».
3. **Submit → PENDING** — upload (EXIF/GPS-strip + resize 1200px) → `POST /items` → confirmation card (NOT modal): photo + title + chip «На проверке» + «Обычно меньше минуты. Как только всё готово, напишем.» + ghost CTA «Посмотреть мои вещи». No give-green yet (item not ACTIVE). Network fail → keep title/desc, inline error.
4. **Moderation wait (async)** — `StubModerationProvider` auto-approves (+ format/size/aspect heuristics), assigns condition + price, sets ACTIVE, WS `item:moderated` → owner room. In-app toast «Вещь прошла проверку. Смотри в «Мои вещи».» (green left accent, auto-dismiss 4s, tap → MyItems). No push until Sprint 8 (D-10).
5. **Result reveal (ACTIVE)** — chip «Активна» (give tint bg / give-deep text). **Points-reveal block** (highest-friction moment — she didn't set the price): show the LOGIC, anchor to condition, use give-language:
   - NEW → «Вещь почти новая, поэтому +N баллов. Их ты получишь, как только вещь заберут.»
   - GOOD → «Вещь в хорошем состоянии, поэтому +N баллов. Их ты получишь, когда вещь заберут.»
   - FAIR → «Вещь поношенная, поэтому +N баллов. Всё равно отдашь с пользой.»
   - «+N» text in `give-deep` (give action; rose-accent is the taker's «беру», not used here).
6. **Result (REJECTED)** — chip «Не прошла проверку» + reason; CTA «Загрузить другое фото» → UploadItem with title pre-filled + banner «Попробуй сфотографировать иначе.» (`resubmit_count` ++, max 2). After 2 fails (3rd blocked): chip «Заблокирована» + «К сожалению, эта вещь не подходит для SWAP. Попробуй добавить другую.» + ghost «Добавить другую вещь». Tone stays warm, never «ты нарушила».

## 2. MyItems — states

- Header «Мои вещи» + PointsBadge (Sprint 2: single number + «баллов», accent pill).
- **Empty:** «Пока нет вещей» / «Добавь первую — это быстро. Кто-то рядом скажет спасибо.» / CTA «Добавить вещь». (Invitation, not failure.)
- **Cards** (`surface`, `radius xl`, `shadow-card`): photo + title + status chip + points line (ACTIVE).

| `ItemStatus` | Chip | Style | CTA |
|---|---|---|---|
| PENDING | «На проверке» | surface-sunk / muted | none + calm «brewing» anim (no spinner) |
| ACTIVE | «Активна» | give tint / give-deep | «Посмотреть» (ghost) |
| RESERVED | «Кто-то выбрана» (Sprint 4 refines) | surface-sunk / ink | «Открыть сделку» (Sprint 5 stub) |
| HANDED_OVER | «Отдана» | surface-sunk / muted | none, card 70% opacity |
| REJECTED | «Не прошла проверку» | surface-sunk / ink | «Загрузить другое фото» (if resubmit_count < 2) else «Заблокирована» |

Pending micro-interaction: subtle pulsing opacity on the photo (not whole card) or thin shimmer; **no spinning loaders** (calm, not urgent); reduced-motion → static.

## 3. Feed scaffold (no swipe — Sprint 3)

Vertical list of geo-filtered ACTIVE items, ~12px gaps. Card content:

| Field | Display |
|---|---|
| photo (photos[0]) | full-width 4:3, `radius xl` |
| title | Golos 600, 2 lines max (ellipsis) |
| price_points | `accent` pill top-left over photo (pill-take), dark scrim 0→30% behind pill |
| distance_bucket | «свой район» / «соседний район» pill (surface-sunk). **No km.** |
| condition | chip «почти новое»/«хорошее»/«поношенное» (surface-sunk / muted) |
| category | NOT on card (implicit) |

Card does NOT show profile/rating/interested-count (Sprint 3+).
- **Empty:** «В твоём районе пока тихо» / «Зато ты можешь первой добавить вещь. Кто-то рядом точно обрадуется.» / CTA «Добавить вещь».
- **Loading:** 3 skeleton cards (shimmer `dur-2`, reduced-motion static).
- **Geo denied (D-03 fallback):** top banner «Включи геолокацию, чтобы видеть вещи рядом.» + ghost «Выбрать район вручную» → district picker sheet (city → district text list, no map). Falls back to `User.district`.
- Screen title: «Рядом».

## 4. Persona-fit friction matrix (Маша, 32, Москва)

| Risk | Mitigation |
|---|---|
| «почему так мало баллов» | reveal copy ties points to condition; FAIR adds «всё равно с пользой» |
| «почему решает приложение» | pre-submit framing sets expectation before submit; reveal repeats logic |
| «подожду и ничего» | PENDING calm anim + WS toast + «обычно меньше минуты» |
| «отклонили, стыдно» | factual reason, not judgmental; re-submit is the next action |
| «заперта навсегда» | warm pivot «попробуй другую вещь», no shame |
| «нет ничего рядом» | empty state reframed as give-opportunity |
| «баллы это деньги?» | always «баллы активности», never «кошелёк/счёт/стоимость» (D-14) |
| «геолокация утечёт» | permission rationale «Чтобы показывать вещи рядом с тобой» |

## 5. Microcopy register (RU, informal «ты», **no em-dash**, no канцелярит)

Key strings are embedded in §1–§3 above. Rejection reason strings:

| code | display |
|---|---|
| `photo_unclear` | «Фото не показывает вещь. Попробуй снять при хорошем освещении.» |
| `wrong_category` | «Это не похоже на одежду. В SWAP только гардероб.» |
| `prohibited` | «Фотография нарушает правила.» |

Condition localization: NEW → «почти новое», GOOD → «хорошее», FAIR → «поношенное».

## 6. Feed API contract (backend mirror requirement)

`GET /items/feed` returns per item: `id`, `title`, `photos[]`, `price_points` (snapshot), `condition` (NEW|GOOD|FAIR), **`distance_bucket` ("own"|"neighbor") computed server-side from district binary (D-03)**, `category_name`, `status` (ACTIVE only). **Raw `lat`/`lon` MUST NOT appear in the feed response** (privacy, D-03 / 152-ФЗ). Cursor pagination `?cursor=...&limit=20`; a 0-item next page just stops (no «end of feed» message in Sprint 2).

## 7. Acceptance criteria (tester uses verbatim)

**UploadItemScreen** — U-01 JPEG+PNG accepted · U-02 >8MB rejected inline · U-03 unsupported format rejected · U-04 6th photo impossible · U-05 CTA disabled w/o photo · U-06 CTA disabled w/o title · U-07 submit → PENDING confirmation card · U-08 network fail keeps title/desc · U-09 «Посмотреть мои вещи» → MyItems shows new PENDING · U-10 framing copy visible w/o scroll @375px · U-11 EXIF/GPS stripped (exiftool on S3 object) · U-12 resized ≤1200px long side.

**MyItemsScreen** — M-01 empty state · M-02 PENDING calm anim (no spinner) · M-03 WS `item:moderated` → ACTIVE w/o manual refresh ≤2s · M-04 GOOD price_points=7 copy exact · M-05 REJECTED reason + re-submit CTA · M-06 re-submit pre-fills title + banner · M-07 after 2 fails 3rd blocked (no CTA) · M-08 backend rejects 3rd re-submit (422, no new Item) · M-09 HANDED_OVER dimmed 70% · M-10 toast on `item:moderated` from another screen.

**FeedScreen** — F-01 only ACTIVE own+neighbor districts · F-02 excludes viewer's own items · F-03 card has photo+title+points+condition+distance · F-04 points pill `accent` `#d2718e` · F-05 distance pill only «свой/соседний район» (no km) · F-06 empty state · F-07 geo-denied banner + manual picker · F-08 picker saves `User.district` + reloads · F-09 exactly 3 skeletons (no spinner) · F-10 cursor pagination loads page 2 on scroll · F-11 **no `lat`/`lon` in feed JSON** · F-12 reduced-motion skeleton static.

## 8. Open questions (resolve before screens; backend can proceed)

1. **District list** for Москва/СПб/Казань at launch (data question — backend seed + mobile picker). *Backend uses a placeholder adjacency until product confirms.*
2. **Title max length** — recommend **60** (confirm/override).
3. **Stub condition in Sprint 2** — recommend `StubModerationProvider` assigns **GOOD** for all valid uploads so the points-reveal copy is testable from the first upload. *Adopted.*
4. **PENDING «напишем» copy** — no push until Sprint 8 (D-10). If push won't arrive before then, change «Как только всё готово, напишем» → «Статус обновится в «Мои вещи»». *Adopt the no-push wording.*
