# App Store — листинг SWAP (подготовка к ревью)

> Статус 2026-07-24: билд 16 (0.1.0) VALID в TestFlight · демо-логин построен (ждёт деплоя
> прод-бэка) · permission-строки уже русские · скриншоты 6.9" сняты (`~/Desktop/swap-appstore-shots/`).
> Тексты ниже — ДРАФТЫ: маркетинговые формулировки финалит owner.

## Скриншоты (RU, 1320×2868, порядок загрузки)

1. `01-feed.png` — свайп-лента (карточка вещи, баллы, «Примерить»)
2. `04-wardrobe.png` — гардероб (вырезы, бакеты, «Образы»)
3. `05-composer.png` — конструктор образа (сцена + рулетки + «Примерить»)
4. `02-upload.png` — «Отдать вещь» (блок «Что можно отдавать»)
5. `03-profile.png` — профиль (баллы «не деньги» — полезно и для ревью)
6. `00-onboarding.png` — онбординг «Отдай, чтобы брать» (опц.)

## Тексты (драфты)

**Subtitle (≤30):** `Свайпай и забирай одежду даром`

**Promotional Text (≤170):**
`Одежда по соседству — даром. Свайпай ленту, забирай понравившееся при встрече, отдавай своё и копи баллы. Без денег и комиссий.`

**Description:**

```
SWAP — это обмен одеждой даром, по механике свайпов.

Листай ленту вещей рядом с тобой: нравится — свайп вправо, не твоё — дальше.
Договорись о встрече в чате и забери вещь бесплатно. Никаких денег, доставок
и комиссий — только самовывоз у соседей.

Как это работает:
• Свайпай ленту — вещи показываются по твоему району.
• Забирай при встрече — чат открывается, когда хозяйка выбрала тебя.
• Отдавай своё — сфотографируй вещь, автомодерация проверит фото, и она уйдёт в ленту.
• Копи баллы — они приходят, когда твои вещи забирают. Баллы нельзя купить
  или передать: это показатель активности, а не деньги.

А ещё в SWAP есть гардероб: добавляй свои вещи, собирай из них образы
и примеряй их на своё фото с помощью нейросети.

Вещи проходят проверку перед публикацией: рваное, грязное, бельё и носки
не пропускаются. У каждой вещи указано состояние — от «новое» до «с историей».

SWAP работает в России. Сейчас — Казань, дальше больше.
```

**Keywords (≤100, без пробелов после запятых):**
`одежда даром,отдам даром,обмен одеждой,своп,вещи бесплатно,секонд хенд,гардероб,расхламление`

**What's New (1.0):**
`Первый релиз SWAP: свайп-лента вещей рядом, обмен даром при встрече, баллы за отданное, гардероб и примерка образов.`

**Support URL:** `https://swapswap.ru` · **Marketing URL:** `https://swapswap.ru`
**Privacy Policy URL:** `https://swapswap.ru/legal/privacy`

## App Review Information

- Contact: имя/email/телефон owner'а.
- **Demo account:** phone `+7 999 007-77-77`, code `746310` (env `DEMO_LOGIN_PHONE`/`DEMO_LOGIN_CODE`
  на прод-бэке; код фиксированный, наружу не отправляется).
- **Notes (EN, драфт):**

```
SWAP is a Russia-only app where people give away clothes to each other for free
(gifting between individuals). Nothing is sold: there are no payments, no ads,
and no in-app purchases.

Sign-in is phone + one-time code delivered via voice call to Russian numbers.
Please use the demo account: enter phone +7 999 007-77-77, tap continue, then
enter code 746310.

"Баллы" (points) are an internal activity metric: they cannot be bought, sold,
withdrawn or transferred.

User-generated content safeguards (Guideline 1.2): every listing passes
AI moderation before publication (prohibited items, photo quality); users can
report listings and block users in-app; account deletion is available in
Profile → Settings. The app UI is in Russian; distribution is Russia-only.
```

## App Privacy (nutrition labels — шпаргалка ответов)

- **Data Used to Track You: НЕТ** (трекинга и рекламы нет — ATT не нужен).
- **Data Linked to You** (collected, linked to identity):
  - Contact Info → Phone Number (аккаунт/вход)
  - Name (профиль)
  - User Content → Photos or Videos (фото вещей/аватар/примерка), Other UGC (сообщения чата)
  - Location → Coarse + Precise (лента по району; precise — только если ставит пин; отдельное согласие)
  - Identifiers → User ID
  - Usage Data → Product Interaction (first-party аналитика)
- Purpose везде: App Functionality (+ Analytics для Usage Data). Third-party advertising: НЕТ.

## Анкета возрастного рейтинга (2026, шкала 4+/9+/13+/16+/18+)

- Насилие/медицина/азарт/алкоголь/наркотики/ужасы: НЕТ.
- Unrestricted web access: НЕТ.
- **UGC: ДА** + есть модерация, report, block (заполнить все три «safeguard»-галки).
- **Общение пользователей: ДА** (чат 1:1 внутри сделки).
- Соц-вопросы (с 2026): профили публичные — да; подписок/ленты друзей нет.
- Ожидаемый итог: **13+** (из-за UGC+чата) — нормально.

## Прочее в ASC

- Категория: primary **Shopping**, secondary Lifestyle.
- Pricing: Free · **Availability: ТОЛЬКО Россия** (обходит EU DSA trader-статус Вераники).
- Content Rights: не содержит стороннего контента.
- Release: **Manually release this version**.
- EULA: стандартный Apple.

## Оставшиеся шаги до Submit

1. [owner] Задеплоить прод-бэк (демо-логин уже в main; env добавлены).
2. [owner] Проверить демо-вход на проде: `+7 999 007-77-77` / `746310` (с любого устройства).
3. [owner] Залить скрины + тексты в ASC, заполнить privacy/rating по шпаргалкам выше.
4. [owner] Availability=Россия, категория, контакт ревью + демо-креды.
5. Submit for Review (билд 16 или свежее).
