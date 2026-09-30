# Sprint 3 — UX Spec: Swipe · Balance Header · Interest Notification

> **Сверено с кодом 2026-09-29.** Исторический документ: схема «свайп вправо = Interest + HOLD»
> снесена пивотом D-18 в Sprint 4. Потоки баллов — [CLAUDE.md](../../CLAUDE.md) §Экономика п.3 и
> `backend/app/services/deal_service.py`; расхождения с приложением ниже.
>
> **Gate:** `voltagent-biz:ux-researcher` (HARD RULE #1). Verdict: **APPROVED TO BUILD**.
> Covers `FeedScreen` swipe interaction (right «беру» / left «мимо»), balance header (available / held split + tooltip), insufficient-balance bottom sheet, giver-side `interest:created` WS notification + MyItems badge, and carried-over Sprint 2 UX debts: skeleton loading, geo-denied banner + district picker, client-side file-validation copy.
> Out of scope: giver chooses receiver (Sprint 4), deal chat (Sprint 5).
> `impeccable` plugin MUST run before finalising the balance header visual, the insufficient-balance bottom sheet, and any new overlay layer on `SwipeDeck`. Tester uses §10 acceptance criteria verbatim.
>
> **OWNER AMENDMENT (2026-06-26):** the balance is **NOT shown on the Feed** — it reads as visual noise on the swipe surface. The available/held balance lives **only in Profile (ЛК)** (available as the hero number + a «N заморожено в активных заявках» line when held > 0). **§2 «Balance header» and its `B-NN` criteria are superseded** (no header on the Feed; the `BalanceHeader` component is removed). The swipe loop still reads the balance silently to gate «беру» and feed the insufficient-balance sheet, so §1.3 and the `S-` criteria are unchanged.

## Что в приложении сейчас иначе

- **Свайп вправо = `Favorite`**, без заявки и без холда (D-18, `POST /swipes/right` в
  `backend/app/api/swipes.py`). Модели `Interest` нет. Заявка — «Хочу забрать» (`Deal(REQUESTED)`)
  из избранного или корешком прямо из ленты (D-133, `mobile/src/components/feed/ClaimStub.tsx`).
  Холд ставится только когда отдающая приняла заявку.
- **Шторки «Нужно N баллов» (§3) нет.** Нехватку ловит гард D-97 на «Хочу забрать»: 422
  `insufficient_points` с `need/free/committed`, клиент — `mobile/src/lib/claimStub.ts`. `BalanceRead`
  теперь `{balance, available, held, committed}`, где `balance` = `available`
  (`backend/app/schemas/points.py`). Баланс и резерв показаны в профиле, блок «Баллы активности»
  (`mobile/src/screens/profile/ProfileScreen.tsx`).
- **`interest:created` не существует.** Отдающей приходит `deal:requested`
  (`mobile/src/ws/useRealtime.ts`) и карточка принятия (`mobile/src/components/deals/AcceptCard.tsx`).
  Бейджа и строки «N человек хотят» на «Мои вещи» нет, «Мои вещи» — не вкладка
  (`mobile/src/screens/items/MyItemsScreen.tsx`, вход из профиля). `ChooseReceiverScreen` снесён.
- **Свайп влево** пишет `SwipeLeft`; вернуть вещь можно с полки «Мимо» в избранном (D-147,
  `mobile/src/components/favorites/MissedShelf.tsx`, `POST /swipes/missed/{id}/reclaim`).
- **Ошибки свайпа.** Тоста «Что-то пошло не так. Вещь вернётся в ленту.» нет: решение уходит в
  очередь ретраев (`mobile/src/lib/retryQueue.ts`, T-20). На 429 — «Слишком быстро. Секунду и
  продолжай.», без сети — «Нет связи. Отправим, как только она появится.»
  (`mobile/src/screens/feed/FeedScreen.tsx`); блокировки ✓ на 30 с нет.
- **Гео по городу (D-17).** Предзапрос — «Вещи рядом с тобой», «Разрешить геолокацию» / «Выбрать район
  вручную» (`mobile/src/components/feed/GeoPrePrompt.tsx`); вместо баннера пустое состояние «Не вижу
  твой город» с «Выбрать город»; пикер — города из топ-30 РФ (`mobile/src/components/feed/GeoPicker.tsx`),
  не районы трёх городов.
- **Загрузка фото:** HEIC конвертируется в JPEG (`mobile/src/lib/pickItemPhotos.ts`), тяжелее 8 МБ —
  тост «Каждое фото — до 8 МБ, крупные пропущены.» (`UploadItemScreen.tsx`).
- **Лента** с 28.09 по умолчанию открывает SWAP Shop (`mobile/src/screens/shop/ShopFeedScreen.tsx`,
  свои свайпы `/shop/products/*`); описанное здесь относится к ленте SWAP Даром.

## 1. Right-swipe «беру» — the main journey

### 1.1 Pre-swipe state

The feed opens. The balance header component (§2) renders directly beneath the screen title «Рядом». The swipe deck occupies the remaining space. `SwipeDeck` drag mechanics and ✕/✓ buttons already exist; Sprint 3 wires `POST /swipes/right` and `POST /swipes/left` on commit.

### 1.2 Swipe right / tap ✓ — sufficient balance

1. User drags card past threshold (28% screen width) rightward, or taps ✓.
2. `fling('take')` fires: haptic `Medium`, card exits right in 220ms ease-out.
3. While the animation plays, the app posts `POST /swipes/right` in the background. Do not block the animation on the API response.
4. On API success: balance header updates without a toast. No celebration overlay. The deck advancing IS the confirmation — an additional toast would interrupt the browsing rhythm.

### 1.3 Swipe right / tap ✓ — insufficient balance (highest-friction moment)

1. Before firing the API call, the client checks `balanceStore.available < item.price_points`.
2. If true: suppress `fling`, spring card back to center (existing spring at `friction 6`), haptic `ImpactFeedbackStyle.Light` (softer than success — not a buzz, not a celebration).
3. Show the insufficient-balance bottom sheet (§3) immediately.
4. Do NOT call `POST /swipes/right`. The server's 422 guard remains the authoritative check; client pre-check is UX only.

### 1.4 API error recovery

If `POST /swipes/right` fails after optimistic advance (network error, 5xx, or unexpected 422):

Soft toast (bottom, `surface` bg, `color.ink` text, rose left-accent stripe 4px, auto-dismiss 4s): «Что-то пошло не так. Вещь вернётся в ленту.»

Do NOT re-insert the card into the current session deck. The item reappears on the next feed load (pull-to-refresh). No further UX action needed.

### 1.5 Rate-limit hit (server 429)

Card springs back. Haptic `Light`. Soft toast: «Ты смотришь очень активно. Сделай паузу — ничего не пропустишь.»

✓ button disabled for 30 seconds (`opacity 0.4`). Client adds a 30-second guard before permitting another right-swipe API call for this user session.

### 1.6 In-flight guard

If a `POST /swipes/right` request is already in-flight for the current card, do not fire a second request. The deck advances; the in-flight request resolves against the already-recorded item.

## 2. Balance header — «N доступно / M заморожено»

### 2.1 Layout

Rendered between screen title «Рядом» and the swipe deck. A single horizontal row, `paddingHorizontal: 20` (gutter), `paddingVertical: 8`.

Left segment: available balance. Number `font.bold` 16px `color.ink`. Label «баллов доступно» `font.regular` 13px `color.muted`. Right of a `·` separator: held segment. If held = 0, the held segment and separator are unmounted entirely.

When held > 0: number `font.semibold` 15px `color.accentDeep`. Label «заморожено» `font.regular` 13px `color.muted`. The held segment is tappable (touch target ≥44px, whole segment).

`accessibilityLabel` on the row: «Баллов доступно: N, заморожено: M» (or «Баллов доступно: N» when held = 0).

Numbers use `pointsLabel()` for correct plural inflection.

Color rationale: `ink` for available (yours, normal, neutral). `accentDeep` for held (rose — semantically «беру», taker side). Green (`give`/`giveDeep`) is NOT used anywhere in this component. Green = «отдаю» only (DESIGN.md brand law).

### 2.2 Balance store

A zustand store (`useBalanceStore`) holds `{ available: number, held: number }`. Population:

1. Initial load and pull-to-refresh: `GET /points/balance` returns `{ balance, held, available }` (see §9 API contract).
2. Optimistic update on right-swipe success: `available -= item.price_points; held += item.price_points` immediately, before server response.
3. Full reconciliation on pull-to-refresh or screen focus (React Navigation `useFocusEffect`).

### 2.3 Balance tooltip

Triggered by tapping the held segment. Shown as a bottom-anchored callout (not a modal). Height ~160px. `surface` bg, `radius xl`, `shadow.float`. Dismisses on tap-outside or swipe-down. No close button needed.

When `available > 0` and `held > 0` (partial freeze):
```
[M] баллов ждут на [N] вещах. Если тебя не выберут, баллы вернутся автоматически.
```

When `available = 0` and `held > 0`:
```
Ты откликнулась на [N] вещей прямо сейчас. Как только одна из них
освободится, баллы вернутся. Пока жди — или отдай что-нибудь своё,
чтобы пополнить запас.
```

In the zero-available variant, «отдай что-нибудь своё» is a tappable inline link (`color.primary`, `font.semibold`) that navigates to the Upload tab and dismisses the tooltip.

`reduced-motion`: tooltip appears and disappears instantly without slide animation.

### 2.4 Tooltip vs insufficient-balance sheet

The tooltip is informational («I wonder what this number means»). The insufficient-balance bottom sheet (§3) is the blocked-action path («I tried to take something and was stopped»). They are two separate triggers with different presentations.

## 3. Insufficient-balance bottom sheet

### 3.1 Presentation

Bottom sheet slides up from screen edge. Content-height + safe-area bottom + 24px. Drag handle at top. `surface` bg, `radius xl` top corners, `shadow.float`. Backdrop `rgba(39,33,40,0.32)`. Dismiss: swipe-down past 40% height, or tap backdrop.

### 3.2 Content

**Header number:**

«Нужно» in Golos SemiBold 18px `color.muted`, then the number in Unbounded 36px `color.ink`, then «баллов» in Golos SemiBold 18px `color.muted` — all on one line. N = `item.price_points` from the API error response or local store.

**Subline (always present):**

«У тебя сейчас [M] доступно.» Golos Regular 15px `color.muted`. M from `BalanceRead.available`.

**Held-context line (shown only when held > 0):**

«[K] заморожено в активных заявках. Если тебя не выберут, баллы вернутся.» Golos Regular 14px `color.muted`. K = `BalanceRead.held`.

**Primary button (full-width, graphite):** «Отдать что-нибудь» — navigates to Upload tab, dismisses sheet.

**Ghost button (full-width):** «Посмотреть другие вещи» — dismisses sheet, returns to feed.

**Footnote (below buttons, always present):**

«Баллы — не деньги. Зарабатываются отдачей, тратятся на заявки.» Golos Regular 12px `color.muted`. This is the D-14 non-monetary framing. It must be visible without scrolling at 375px screen width.

### 3.3 Tone rationale

The hold-on-like mechanic feels opaque on first encounter. Three design decisions keep it safe for the persona:

The balance header passively teaches «available / held» BEFORE any block occurs. The mechanic is legible before it becomes a barrier.

The sheet uses factual numbers (N needed, M available, K held), not emotional openers. «К сожалению» and «Недостаточно» are banned. Numbers are not shameful.

The primary CTA points to giving, which closes the loop. The sheet is a funnel entry to the Upload tab, not a dead end.

Copy words to avoid: «Недостаточно баллов» (transactional app-speak), «К сожалению» (apology opener, Sprint 2 banned), «Пополни баллы» (implies purchase, D-14 violation), «Твои баллы заморожены» («заморожены» alone sounds punishing).

## 4. Left-swipe «мимо»

### 4.1 Interaction

`fling('skip')`: haptic `Light`, card flies left in 220ms. `POST /swipes/left` fires optimistically (fire-and-forget, silent failure).

### 4.2 Feed filter

On success, the backend permanently excludes this item from `GET /items/feed` for this user. The permanence is NOT communicated to the user at swipe time — announcing it adds weight to a casual gesture. Sprint 8 «Пропущенные» recovery tab is out of scope here.

### 4.3 End-of-deck

Existing copy «Пока всё» / «Новые вещи появляются каждый день. Загляни позже.» is on-brand. No change.

## 5. Giver-side interest notification

### 5.1 WS event

`interest:created` fires to the item owner's room `user:{id}`. Payload:
```json
{ "type": "interest:created", "item_id": 42, "item_title": "Куртка Zara, размер M", "interest_count": 3 }
```
`interest_count` = total ACTIVE+CHOSEN interests on that item at the moment of emission.

### 5.2 In-app toast

Shown when app is in foreground (any screen):

«[N] [человек/человека/человек] хотят «[title]»»

N in `font.bold`. Title truncated at 28 chars with ellipsis. Toast style: `surface` bg, rose left-accent stripe 4px (`color.accent`), `radius md`, `shadow.card`. Auto-dismiss 4s. Tap navigates to MyItems tab.

Suppress toast if the user is already on MyItems (update the badge directly instead).

Debounce: at most 1 toast per item per 5-second window. If 3 interests arrive in 2 seconds for the same item, fire one toast with the final `interest_count`.

### 5.3 MyItems tab badge

A numeric badge on the «Мои вещи» tab icon when total unread interest count across all items > 0. `color.accent` fill, white number, `radius pill`, top-right of tab icon. Clears on opening MyItemsScreen (client-side only, no server read-receipt in Sprint 3).

### 5.4 MyItemCard interest count line

For ACTIVE items with `interest_count >= 1`: a secondary line below the status chip.

«[N] [человек/человека/человек] хотят эту вещь.» Golos Medium 13px `color.muted`.

Tapping this line in Sprint 3: soft toast «Выбор получателя появится в следующем обновлении.» No navigation, no dead CTA. Sprint 4 replaces this behavior with navigation to `ChooseReceiverScreen`.

Interest count line is NOT shown on RESERVED, HANDED_OVER, REJECTED, or PENDING cards.

### 5.5 Offline / backgrounded giver

No push until Sprint 8 (D-10). If the app is backgrounded, WS notifications are missed. On next foreground open, `GET /items/mine` returns the current `interest_count` per item; the badge and card lines reflect the correct state. No catch-up notification banner.

### 5.6 WS connection lifecycle

The WS connection must be open whenever the app is in foreground, across all tabs. It opens on successful auth and persists. On background, it may disconnect; on foreground return it reconnects (auto-reconnect required). `socket.ts` must be implemented in Sprint 3 (it is stubbed / absent from Sprint 2). Connection failure is silent from the user's perspective in Sprint 3 — the REST fallback (MyItems reload) covers the data.

## 6. Carried-over Sprint 2 UX debts

### 6.1 Skeleton loading (F-09 / F-12)

**FeedScreen:** Replace `ActivityIndicator` with exactly 3 skeleton cards. Each skeleton: same dimensions as `SwipeCard` in the deck (full-width, 4:3 aspect ratio, `radius xl`, `surfaceSunk` fill). Shimmer: horizontal sweep left-to-right, `dur-2` 320ms per cycle, `ease-out`, looping. The ✕/✓ control buttons render at `opacity 0.3` beneath the skeletons (present but clearly inactive).

**MyItemsScreen:** Replace `ActivityIndicator` with exactly 3 skeleton rows. Each row matches `MyItemCard` height (~94px). Left: 72×72 `surfaceSunk` placeholder `radius md`. Right column: two `surfaceSunk` rectangles (60% width and 40% width), 8px gap. Same shimmer animation.

`accessibilityInfo.isReduceMotionEnabled()` = true: static `surfaceSunk` fill, no shimmer on both screens.

### 6.2 Geo-denied banner + manual district picker (F-07 / F-08)

**One-time pre-prompt sheet** (shown once per install before the OS geo permission dialog):

Bottom sheet ~250px height. Copy: «SWAP показывает вещи рядом с тобой. Геолокация нужна только для этого.» Primary button «Разрешить» (triggers OS prompt). Ghost button «Выбрать район вручную» (skips OS prompt, opens district picker directly).

**Geo-denied banner** (shown after permission is denied or on returning sessions with denied permission):

Sticky bar beneath screen title «Рядом», above deck / skeleton. `surfaceSunk` bg, `radius md`, `paddingVertical 12`, `paddingHorizontal 20`. Copy: «Включи геолокацию — увидишь вещи рядом.» Right side: ghost link «Выбрать район» `color.primary` `font.semibold` 14px (touch target ≥44px). Banner persists until permission is granted or district is manually set.

**District picker sheet:**

Full-height scrollable bottom sheet. Title «Выбери район» (Golos Bold 18px). City section headers (non-tappable): «Москва», «Санкт-Петербург», «Казань». Districts listed alphabetically under each city. Tap saves district: `PATCH /users/me { "district": "<name>" }`. On success: sheet closes, banner dismisses, feed reloads with new district. Currently selected district shows a checkmark glyph right-aligned, `color.primary`.

Server validates district against allowed-set; returns 422 on unknown value.

### 6.3 Client-side file validation copy (U-02 / U-03)

**Photo >8 MB:** When `file.size > 8 * 1024 * 1024`, show inline error beneath thumbnail strip:

«Это фото слишком большое (максимум 8 МБ). Попробуй другое.»

`color.accentDeep` text, Golos Regular 13px. Affected thumbnail shows `surfaceSunk` placeholder with thin `color.accentDeep` border. Submit CTA disabled until all photos pass.

**Unsupported format** (not JPEG/PNG/HEIC):

«Этот формат не подходит. Выбери фото в формате JPG или PNG.»

Same styling.

**HEIC handling:** Attempt `expo-image-manipulator` conversion to JPEG before validation. Show unsupported-format error only if conversion fails.

## 7. Microcopy register (RU, informal «ты», no em-dash, no канцелярит)

| Context | String |
|---|---|
| Balance header available | «[N] доступно» |
| Balance header held | «[M] заморожено» |
| Balance tooltip partial | «[M] баллов ждут на [N] вещах. Если тебя не выберут, баллы вернутся автоматически.» |
| Balance tooltip zero-available | «Ты откликнулась на [N] вещей прямо сейчас. Как только одна из них освободится, баллы вернутся. Пока жди — или отдай что-нибудь своё, чтобы пополнить запас.» |
| Balance tooltip inline link | «отдай что-нибудь своё» |
| Sheet header | «Нужно [N] баллов» |
| Sheet subline | «У тебя сейчас [M] доступно.» |
| Sheet held-context | «[K] заморожено в активных заявках. Если тебя не выберут, баллы вернутся.» |
| Sheet primary CTA | «Отдать что-нибудь» |
| Sheet ghost CTA | «Посмотреть другие вещи» |
| Sheet footnote | «Баллы — не деньги. Зарабатываются отдачей, тратятся на заявки.» |
| Right-swipe error toast | «Что-то пошло не так. Вещь вернётся в ленту.» |
| Rate-limit toast | «Ты смотришь очень активно. Сделай паузу — ничего не пропустишь.» |
| Interest toast for giver | «[N] [человек/человека/человек] хотят «[title]»» |
| MyItemCard interest count | «[N] [человек/человека/человек] хотят эту вещь.» |
| Interest count tap placeholder | «Выбор получателя появится в следующем обновлении.» |
| Geo banner | «Включи геолокацию — увидишь вещи рядом.» |
| Geo banner link | «Выбрать район» |
| Geo pre-prompt copy | «SWAP показывает вещи рядом с тобой. Геолокация нужна только для этого.» |
| Geo pre-prompt primary | «Разрешить» |
| Geo pre-prompt ghost | «Выбрать район вручную» |
| Photo >8 MB | «Это фото слишком большое (максимум 8 МБ). Попробуй другое.» |
| Wrong format | «Этот формат не подходит. Выбери фото в формате JPG или PNG.» |

## 8. Persona-fit friction matrix (Маша, 32, Москва)

| Risk | Mitigation |
|---|---|
| «Почему мои баллы уменьшились?» | Balance header always visible; «доступно / заморожено» split teaches the mechanic passively before any block occurs |
| «Заморозка — меня обманывают?» | Tooltip copy «Если тебя не выберут, баллы вернутся» + `accentDeep` (not red, not alarm) for held |
| «Не хватает баллов — это тупик» | Sheet primary CTA «Отдать что-нибудь» gives immediate agency; ghost CTA keeps browsing open |
| «Зачем баллы?» | Sheet footnote lands at the moment of maximum motivation (she wants the item); short and factual |
| «Конкурентов много?» | Interest count shown only to giver side; NOT shown on feed card to taker (would add competitive anxiety without benefit) |
| «Я свайпнула влево случайно» | Sprint 8 «Пропущенные» recovery; in Sprint 3 no recovery UX, permanence not announced |
| «Геолокация зачем?» | One-time rationale sheet before OS prompt; explicit district fallback preserves functionality without location |
| «Слишком много баллов заморожено» | Tooltip shows count of active applications, not a vague warning; expiry mechanism (Sprint 6) will release them |

## 9. API contract additions (backend mirror requirement)

### `GET /points/balance` — augmented response

```python
class BalanceRead(BaseModel):
    balance: int    # Σ all PointsTransaction.amount for this user
    held: int       # abs(Σ HOLD amounts where Interest.status IN ('ACTIVE','CHOSEN'))
    available: int  # balance - held
```

All three values must be integers (D-07). Computed in a single query, not two separate calls. Mobile `Balance` type in `mobile/src/types/points.ts` mirrors: `{ balance: number; held: number; available: number }`.

### `POST /swipes/right` — 422 error body

```python
class InsufficientPointsError(BaseModel):
    error: str = "insufficient_points"
    message: str    # «Нужно N баллов, у тебя M.» (already in InsufficientPoints in points_service.py)
    needed: int     # item.price_points
    available: int  # current available balance at time of check
    status_code: int = 422
```

Mobile uses `needed` for the sheet header number and `available` for the subline (authoritative server values, not stale local store).

### WS `interest:created` payload

```json
{
  "type": "interest:created",
  "item_id": 42,
  "item_title": "Куртка Zara, размер M",
  "interest_count": 3
}
```

### `GET /items/mine` — add `interest_count` field

`ItemRead` (or a new `MyItemRead` schema) must include `interest_count: int` — total ACTIVE+CHOSEN interests on this item. Used by `MyItemCard` to show the interest line (§5.4). If `interest_count = 0`, the field is present but the UI hides the line.

### `PATCH /users/me`

Accepts `{ "district": string }`. Validates against allowed-set. Returns full `UserRead`. Used by district picker (§6.2).

## 10. Acceptance criteria (tester uses verbatim)

### Swipe (S-)

S-01 Right-swipe drag past threshold: `POST /swipes/right` fires, card exits screen, balance header `available` decreases and `held` increases by `item.price_points`. No toast on success path.

S-02 ✓ button tap: identical behavior to S-01 (same API call, haptic `Medium`, card flings right).

S-03 Right-swipe when `available < item.price_points`: card springs back to center (no fling), haptic `Light`, insufficient-balance bottom sheet appears. `POST /swipes/right` is NOT called.

S-04 Insufficient-balance sheet header shows the exact integer `price_points` of the item. Subline shows the exact integer `available` from the server `BalanceRead` response.

S-05 Sheet primary CTA «Отдать что-нибудь»: sheet dismisses, app navigates to Upload tab.

S-06 Sheet ghost CTA «Посмотреть другие вещи»: sheet dismisses, feed deck unchanged.

S-07 Sheet footnote «Баллы — не деньги...» is visible without scrolling at 375px screen width.

S-08 Right-swipe when `held > 0` and `available = 0`: sheet shows the held-context line «[K] заморожено в активных заявках...».

S-09 Left-swipe drag: `POST /swipes/left` fires, card exits left. Item does NOT reappear in the current session deck.

S-10 ✕ button tap: identical to S-09.

S-11 After left-swipe: a fresh `GET /items/feed` load does NOT return the skipped item for the same user.

S-12 Rate-limit (server 429): card springs back, toast «Ты смотришь очень активно...» appears within 500ms, ✓ button `opacity 0.4` for 30 seconds.

S-13 Two parallel right-swipes with `available = item.price_points` (balance covers exactly one): exactly 1 succeeds (201), 1 fails (422 or blocked client-side). Backend `PointsTransaction` shows exactly one HOLD row. Balance never negative.

S-14 Server 422 `insufficient_points` received despite client allowing (stale balance): shows error toast «Что-то пошло не так...», NOT the balance sheet.

S-15 Optimistic swipe + network failure: error toast appears, item reappears on next pull-to-refresh, does not re-insert mid-session.

S-16 Successful `POST /swipes/right`: database has `Interest` with status `ACTIVE` and `PointsTransaction` with type `HOLD`, `amount = -item.price_points`, linked to the interest.

### Balance header (B-)

B-01 Balance header row is present on FeedScreen between title «Рядом» and swipe deck on every load.

B-02 When `held = 0`: only «[N] доступно» segment visible; held segment and separator `·` are absent.

B-03 When `held > 0`: both segments and `·` visible.

B-04 Available number uses correct plural: 1 «балл», 2/3/4 «балла», 5/11/21 «баллов». Verified at values 1, 2, 5, 11, 21.

B-05 After successful right-swipe (S-01): `available` decreases and `held` increases by `price_points` without a page reload.

B-06 Tap on held segment when `available > 0`: partial tooltip appears with «ждут на [N] вещах» copy.

B-07 Tap on held segment when `available = 0`: zero-available tooltip appears with inline link «отдай что-нибудь своё». Tapping link navigates to Upload tab and dismisses tooltip.

B-08 Tooltip dismisses on tap-outside. Tap-outside immediately after open does not crash.

B-09 `GET /points/balance` response contains integer fields `balance`, `held`, `available`. `available = balance - held`.

B-10 Row `accessibilityLabel` = «Баллов доступно: N, заморожено: M» (or «Баллов доступно: N» when held = 0).

### Interest / giver notification (I-)

I-01 Right-swipe by user B on item owned by user A: WS message `interest:created` received in user A's authenticated room with fields `type`, `item_id`, `item_title`, `interest_count`.

I-02 `interest_count` in WS payload equals total ACTIVE+CHOSEN interests on that item at time of send (verified by direct DB count).

I-03 User A (giver, app in foreground) receives in-app toast with correct count and title truncated to ≤28 chars.

I-04 Toast auto-dismisses after 4 seconds.

I-05 Tapping toast navigates to MyItems tab.

I-06 Three `interest:created` events for the same item within 2 seconds: at most 1 toast shown. Toast `interest_count` reflects the final count.

I-07 «Мои вещи» tab badge shows the sum of `interest_count` across all giver's ACTIVE items when any item has `interest_count > 0`.

I-08 Badge clears on opening MyItemsScreen.

I-09 MyItemCard for ACTIVE item with `interest_count >= 1`: interest count line present below status chip.

I-10 MyItemCard for RESERVED / HANDED_OVER / REJECTED / PENDING: no interest count line.

I-11 Tapping interest count line in Sprint 3: soft toast «Выбор получателя появится в следующем обновлении.» No navigation crash.

### Skeleton loading (F-09 / F-12 — carried over)

F-09 FeedScreen loading state: exactly 3 skeleton cards visible, no `ActivityIndicator`. Cards are full-width 4:3 `radius xl` `surfaceSunk`.

F-09a Skeleton cards show shimmer animation (horizontal sweep, ~320ms loop). ✕/✓ buttons visible at `opacity 0.3`.

F-09b MyItemsScreen loading state: exactly 3 skeleton rows, no `ActivityIndicator`. Each row ~94px with thumb placeholder and two text-line placeholders.

F-12 `accessibilityInfo.isReduceMotionEnabled()` = true: all skeletons static `surfaceSunk`, no shimmer animation.

### Geo-denied banner and picker (F-07 / F-08 — carried over)

F-07 After geo permission denied: sticky geo-denied banner appears below title «Рядом». Copy exactly «Включи геолокацию — увидишь вещи рядом.» plus link «Выбрать район».

F-07a One-time pre-prompt sheet shown before OS geo dialog on first permission request. Contains copy «SWAP показывает вещи рядом с тобой. Геолокация нужна только для этого.» Primary «Разрешить» triggers OS prompt; ghost «Выбрать район вручную» opens picker without triggering OS prompt.

F-08 District picker opens as bottom sheet on tapping «Выбрать район». Districts grouped by city. Tap selection calls `PATCH /users/me { district }`, closes sheet, dismisses banner, reloads feed with new district.

F-08a Currently selected district shows checkmark in picker.

F-08b `PATCH /users/me` with invalid district string returns 422.

### File validation copy (U-02 / U-03 — carried over)

U-02 Selecting photo >8 MB: inline error «Это фото слишком большое (максимум 8 МБ). Попробуй другое.» appears beneath thumbnail strip. Submit CTA disabled.

U-03 Selecting unsupported format (not JPEG/PNG/HEIC): inline error «Этот формат не подходит. Выбери фото в формате JPG или PNG.» Submit CTA disabled.

U-03a HEIC photo: conversion to JPEG attempted first. U-03 error only shown if conversion fails.

## 11. Open questions (resolve before screens; backend can proceed)

1. `PATCH /users/me` district writability: confirm the endpoint accepts `{ district }` and validates against the city/district seed. If not yet implemented, add in Sprint 3 (required for geo picker).

2. District allowed-set data: confirm the district name list for Москва / СПб / Казань exists in backend seed or config. Recommend a static embedded list in mobile for Sprint 3 (small, infrequently changed). A `GET /districts` endpoint is a Sprint 8 quality-of-life improvement, not a Sprint 3 requirement.

3. `interest_count` on `GET /items/mine`: confirm the field is added to the response schema for item owners. If a separate endpoint (`GET /items/{id}/interest-count`) is preferred, note that the MyItemsScreen would require N+1 calls — the inline field on `GET /items/mine` is strongly preferred.

4. WS client `socket.ts`: the file does not exist in the current codebase. It must be implemented in Sprint 3 as `mobile/src/ws/socket.ts` — opening on auth, persisting across tabs, auto-reconnecting on foreground return. The `interest:created` event handler wires to the zustand store and triggers the toast + badge.

---

Gate verdict: **approve_with_changes**

The Sprint 3 flow is structurally sound and female-persona-fit. The hold-on-like mechanic is legible because the balance header teaches «available / held» passively before any block is encountered. The insufficient-balance bottom sheet is encouraging rather than punishing: it names the exact number, explains the freeze, and offers a concrete forward action (Upload tab). The giver-side notification is appropriately low-pressure.

The following must be addressed by implementers before the screen-level build begins:

1. `socket.ts` does not exist. The WS client must be implemented as part of Sprint 3 scope. Without it, the `interest:created` notification path (I-01 through I-11) cannot be tested. This is the highest-priority pre-build item.

2. The `BalanceRead` schema currently returns only `balance: int`. The `held` and `available` fields must be added to the backend before the balance header component can be built. This is a backend-first dependency for the entire §2 UX.

3. The `GET /items/mine` response must include `interest_count` per item. The MyItemCard interest line (§5.4) depends on it.

4. `impeccable` plugin must run specifically on: the balance header row layout, the insufficient-balance bottom sheet, and the geo-denied banner — before those components are merged. The existing `SwipeDeck` visual (drag overlays, ✕/✓ buttons) does not require an `impeccable` re-run unless its layout is changed.

5. The «заморожено» tooltip uses a bottom-anchored callout pattern that does not yet exist in the component library. This is a new UI primitive — it needs `impeccable` review for the `shadow.float` treatment and dismiss gesture.
