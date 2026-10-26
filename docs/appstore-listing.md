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

## Тексты

**Актуальные тексты (SWAP 2.0, 2026-10-26): `marketing/stores/2026-10-26-v2/final.md`** — название
(не меняется), подзаголовок, рекламный текст, описание (с отдельной строкой условий для iOS без слов
об оплате, Apple 3.1.1), ключевые слова, «Что нового» для 2.0.0; там же в `draft.md` — правки анкет
App Privacy / Data safety и рейтинга по legal-гейту 26.10 (чата между людьми и UGC в 2.0 нет; фото тела
и лица, переписка с ИИ-стилистом — Shared со сторонними ИИ). Скриншоты 2.0 — `marketing/store/appstore/`
(7 × 1320×2868). Прежние тексты Shop-first (`2026-09-29-shop/final.md`) сняты вместе с Даром. Прежние тексты
(«Свайпай и забирай одежду даром», «из своего района», «по районам», ключ «обмен одеждой») сняты:
позиционирование сменилось (`docs/positioning.md`), а часть формулировок запрещена брендом.
Описание и ключевые слова в App Store меняются только вместе с версией — вписывать при отправке 0.1.4.

**Support URL:** `https://swapswap.ru` · **Marketing URL:** `https://swapswap.ru`
**Privacy Policy URL:** `https://swapswap.ru/legal/privacy`

## App Review Information

- Contact: имя/email/телефон owner'а.
- **Demo account:** телефон и код — в env `DEMO_LOGIN_PHONE`/`DEMO_LOGIN_CODE` на прод-бэке (Coolify UI,
  не в git). Код фиксированный, наружу не отправляется — именно поэтому не хранить его значение
  здесь: он не ротируется как обычный OTP, и утечка репозитория/истории даёт постоянный вход в
  прод. Вставлять реальное значение только в поле контакта ревью в App Store Connect / Play
  Console — не в этот файл. **Ротировать** после того, как оба ревью (Apple/Google) пройдены.
- **Notes (EN, драфт):**

```
SWAP is a Russia-only clothing app with three feeds. SWAP Shop and SWAP Kids show
clothes from third-party online stores via affiliate links: tapping «В магазин»
opens the store's own website in the browser; nothing is sold or paid inside the
app. SWAP Даром is gifting between individuals (clothes given away for free).
There are no in-app purchases on iOS.

Sign-in is phone + one-time code delivered via voice call to Russian numbers.
Please use the demo account provided in the App Review contact notes below
(phone + fixed code, filled in directly at submission — see the note above).

"Баллы" (points) are an internal activity metric: they cannot be bought, sold,
withdrawn or transferred.

User-generated content safeguards (Guideline 1.2): every listing passes
AI moderation before publication (prohibited items, photo quality); users can
report listings and block users in-app; account deletion is available in
Profile → Settings. The app UI is in Russian; distribution is Russia-only.
```

## App Privacy (nutrition labels — шпаргалка ответов)

- **Data Used to Track You: НЕТ.** С 0.1.4 в сборке AppMetrica (D-165), но без AdSupport/IDFA и без
  запроса ATT; атрибуция iOS только через SKAdNetwork.
- **Data Linked to You** (collected, linked to identity):
  - Contact Info → Phone Number (аккаунт/вход)
  - Name (профиль)
  - User Content → Photos or Videos (фото вещей/аватар/примерка), Other UGC (сообщения чата)
  - Location → Coarse + Precise (лента по городу; precise — только если ставит пин; отдельное согласие)
  - Identifiers → User ID
  - Usage Data → Product Interaction (first-party аналитика)
- **Data Not Linked to You** (AppMetrica, с 0.1.4): Identifiers → Device ID; Usage Data → Product
  Interaction; Location → Coarse Location (по IP). Цель — Analytics (+ Developer's Advertising or
  Marketing для Device ID: измерение своей рекламы).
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
2. [owner] Проверить демо-вход на проде (значение — из Coolify env, см. § App Review Information
   выше) с любого устройства.
3. [owner] Залить скрины + тексты в ASC, заполнить privacy/rating по шпаргалкам выше.
4. [owner] Availability=Россия, категория, контакт ревью + демо-креды.
5. Submit for Review (билд 16 или свежее).
