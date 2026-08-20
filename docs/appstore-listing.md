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

**Promotional Text (88/170, owner-финал 2026-07-24 — без каких-либо отсылок к соседям):**
`Тиндер для одежды: отдай скучную кофту, забери платье - даром. Твой шкаф скажет спасибо.`

**Description (982 симв., финал — content-marketer + humanizer-ru, 2026-07-24):**

```
Шкаф ломится, а надеть нечего? Знакомо. Отдай, что не носишь. Забери, что понравится.

SWAP - Тиндер для одежды. Свайпай карточки вещей из своего района: зацепило - жми
«Хочу забрать». Хозяйка сама решает, кому доверить вещь. Выбрала тебя - открывается
чат. Договорились, встретились, забрала. Никаких курьеров и доставки: из рук в руки.

Деньги тут не ходят. Ходят баллы. Цену считает приложение - по категории и состоянию,
торговаться не о чем. Баллы приходят, когда твою вещь забирают, и тратятся, когда
забираешь ты. На старте дарим приветственный бонус. Баллы - это показатель активности,
а не деньги: их нельзя купить или передать.

Каждую вещь проверяем до публикации. Рваное, грязное, бельё и носки не пройдут -
гигиена. Состояние честное: застиранная футболка «почти новой» не прикинется.

И да, примерка: примеряй вещи и целые образы на своё фото - нейросеть покажет,
как сядет. Ещё до встречи.

Сейчас работаем в Казани, по районам. Твой шкаф скажет спасибо.
```

**Keywords (≤100, без пробелов после запятых):**
`одежда даром,отдам даром,обмен одеждой,своп,вещи бесплатно,секонд хенд,гардероб,расхламление`

**What's New (1.0):**
`Первый релиз SWAP: свайп-лента вещей рядом, обмен даром при встрече, баллы за отданное, гардероб и примерка образов.`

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
SWAP is a Russia-only app where people give away clothes to each other for free
(gifting between individuals). Nothing is sold: there are no payments, no ads,
and no in-app purchases.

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
2. [owner] Проверить демо-вход на проде (значение — из Coolify env, см. § App Review Information
   выше) с любого устройства.
3. [owner] Залить скрины + тексты в ASC, заполнить privacy/rating по шпаргалкам выше.
4. [owner] Availability=Россия, категория, контакт ревью + демо-креды.
5. Submit for Review (билд 16 или свежее).
