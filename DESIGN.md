---
name: SWAP
description: Гардеробный своп по-соседски — отдай лишнее даром, забери нужное рядом.
register: brand
# Source of truth for tokens: frontend-landing/src/styles/tokens.css. The mobile app
# (React Native + Expo) MIRRORS these values manually — no shared package (см. CLAUDE.md).
# Colors are sRGB hex here; OKLCH lives in prose/tokens.css when needed.
colors:
  bg: "#f4ebef"            # пудрово-розовая бумага (НЕ крем)
  surface: "#fdf7f9"       # карточки, розово-белый
  surface-sunk: "#ece0e5"  # утопленные банды/инпуты/skip-чип
  ink: "#272128"           # почти-чёрный со сливовым, body, AAA
  muted: "#6b5e64"         # вторичный текст, ~5.3:1 AA
  primary: "#a84563"       # роза-бренд (mid, текст ~5:1)
  primary-deep: "#9b3a57"  # глубокая роза — drenched-блок «Баллы», лого
  primary-soft: "#d29bab"  # пыльная роза, hero-radial / highlight
  give: "#4a6b54"          # зелёный — ТОЛЬКО семантика «отдаю»
  give-deep: "#2f5e4e"     # глубокий зелёный для текста give
  accent: "#d2718e"        # роза «беру» — заливка, ink-текст ≥4.5:1
  accent-deep: "#a8425f"   # глубокая роза для крупного текста (≥5:1 на бумаге)
  on-accent: "#272128"     # текст на розе = ink
  line: "#e6d6dc"          # бордеры/разделители на бумаге
  on-deep: "#f4efe4"       # текст на глубокой розе (drenched-блок)
  on-deep-muted: "#d6b9c4" # приглушённый светлый на розе
  on-deep-accent: "#f5c6a6"# персиковый акцент на розе — крупный/bold
  btn-bg: "#232323"        # primary-кнопка — графит/чёрный
  btn-bg-hover: "#383838"  # ховер кнопки
typography:
  display:                 # Unbounded — ТОЛЬКО wordmark, мега-слова, крупные числа
    fontFamily: "Unbounded, Golos Text, system-ui, sans-serif"
    fontWeight: 800
    lineHeight: 0.84
    letterSpacing: "-0.045em"
  heading:                 # Golos bold — заголовки секций (h2/h3)
    fontFamily: "Golos Text, system-ui, sans-serif"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: "-0.015em"
  body:
    fontFamily: "Golos Text, system-ui, sans-serif"
    fontWeight: 400
    fontSize: "clamp(1rem, 0.96rem + 0.2vw, 1.125rem)"
    lineHeight: 1.6
    letterSpacing: "normal"
  label:                   # eyebrow / pill / micro
    fontFamily: "Golos Text, system-ui, sans-serif"
    fontWeight: 600
    fontSize: "clamp(0.83rem, 0.8rem + 0.15vw, 0.92rem)"
    lineHeight: 1
    letterSpacing: "0.01em"
rounded:
  sm: "12px"
  md: "16px"
  lg: "20px"
  xl: "24px"
  btn: "13px"              # кнопка — скруглённый прямоугольник, НЕ таблетка
  pill: "999px"
  block: "clamp(24px, 4vw, 40px)" # контейнерные «банды» (Points/Safety)
spacing:
  gutter: "clamp(20px, 5vw, 64px)"
  section-y: "clamp(64px, 10vw, 128px)"
  band-max: "1120px"       # обычный контент-бэнд (hero/footer = 1320)
shadow:
  card: "0 1px 2px rgba(44,42,38,.04), 0 10px 30px -12px rgba(44,42,38,.18)"
  float: "0 2px 6px rgba(44,42,38,.06), 0 24px 50px -20px rgba(124,51,80,.28)"
  accent: "0 10px 26px -10px rgba(168,66,95,.45)"
motion:
  ease-out: "cubic-bezier(0.16, 1, 0.3, 1)"   # ease-out-expo, без bounce
  dur-1: "180ms"   # hover/tap
  dur-2: "320ms"   # state change
  dur-3: "520ms"   # reveal / splash split
z:
  sticky: 100
  header: 200
  modal: 400
  toast: 600
  splash: 900
components:
  button-primary:
    backgroundColor: "{colors.btn-bg}"
    textColor: "#ffffff"
    rounded: "{rounded.btn}"
    padding: "0 1.6rem"
    height: "56px"
  button-primary-hover:
    backgroundColor: "{colors.btn-bg-hover}"
    textColor: "#ffffff"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.primary-deep}"
    rounded: "{rounded.btn}"
    height: "48px"
  pill-take:               # «беру» / стоимость в баллах
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.pill}"
    padding: "0.32em 0.72em"
  pill-give:               # «отдаю» (фон — 15% тинт give, см. прозу)
    backgroundColor: "{colors.give}"
    textColor: "{colors.give-deep}"
    rounded: "{rounded.pill}"
  card:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.xl}"
    padding: "1.3rem"
  card-deep:               # drenched-блок «Баллы»
    backgroundColor: "{colors.primary-deep}"
    textColor: "{colors.on-deep}"
    rounded: "{rounded.block}"
---

# SWAP — Design System

> Источник правды по токенам — `frontend-landing/src/styles/tokens.css` + `base.css`.
> Этот файл — **душа дизайна**, по нему строим и лендинг (Vue), и приложение (React Native + Expo).
> Шаред-пакета нет: мобилка зеркалит токены вручную (см. RN-блоки ниже и `CLAUDE.md`).

## Overview

**Creative North Star — «Соседский своп» (The Neighbourly Swap).**
Тепло несут люди и вещи, а не бежевый фон. Пудрово-розовая бумага + уверенный почти-чёрный + одна роза-акцент. Характер — женский, тёплый, но без сахара: разговорный, прямой, чуть ироничный. Главный жест бренда — **swap**: тяжёлый wordmark, где два слова меняются местами (как вещь меняет хозяина).

**Mood:** тёплая бумага, мягкая роза, чёрная типографика-кость, плавная экспонента в движении. Уютно и по-соседски, но собранно и современно — не «крафтовый маркетплейс», не «корпоративное приложение банка», не «детский гивэвей со скруглениями и эмодзи».

**Anti-references (чем НЕ должно быть):**
- НЕ крем/беж/песок как фон — это AI-дефолт 2026. Тепло идёт от акцента и фото одежды, фон — пудровая роза (см. Don'ts).
- НЕ зелёный как бренд-цвет. Зелёный здесь — строго семантика «отдаю».
- НЕ маркетплейс-эстетика (сетки одинаковых карточек, ценники, CTA-градиенты). «Это не маркетплейс, это гардероб».
- НЕ саккариновый «женский» розовый. Роза глубокая и графичная, рядом с чёрным.

**Color strategy — Committed.** Одна насыщенная роза несёт идентичность (drenched-блок «Баллы» целиком в `primary-deep`), бумага тёплая-розовая, акцент — одна роза «беру», зелёный — единственная вторая семантика. Без полной палитры ролей.

### Layout

- **Контент-бэнд:** обычные секции — `band-max` 1120px; hero и футер — 1320px; внутри drenched-блоков до 1360px. По бокам — `gutter` (20→64px fluid).
- **Ритм «контейнерных банд»:** ключевые блоки (Баллы, Безопасность) — это **вложенные скруглённые плиты**: `margin-inline: clamp(8px,2vw,16px)`, `border-radius: block (24→40px)`, `overflow: clip`. Стоят стопкой и читаются как осознанная последовательность, а не full-bleed-каша. Бумага видна сверху/снизу между ними.
- **Вертикальный ритм секции:** `section-y` (64→128px).
- **Карточки — не дефолт.** Используем, когда это реально лучший аффорданс (свайп-карточка, кошелёк, FAQ). Вложенных карточек не бывает.

### Motion (часть системы, не пост-эффект)

- Кривая одна: `ease-out` = `cubic-bezier(0.16,1,0.3,1)` (экспонента). **Без bounce/elastic.**
- Длительности: `dur-1` 180 (tap/hover), `dur-2` 320 (смена состояния), `dur-3` 520 (reveal, разъезд сплэша).
- Анимируем только `transform`/`opacity` (+ изредка `clip-path`/`box-shadow`/glow как премиум-материал). Layout-свойства не анимируем.
- **Reveal-on-scroll** усиливает уже видимый дефолт (контент виден без JS; скрытый старт — только под `html.js`). На каждый список — лёгкий stagger, но без одинакового рефлекса на всю страницу.
- **Сигнатурный жест — swap-гэг** (см. Components → Wordmark): два слова меняются местами, 1-1-пауза.
- `prefers-reduced-motion` обязателен везде: гэг/разъезд → кроссфейд или мгновенно.

### Перенос на мобилку (RN + Expo) — принцип
В RN нет CSS-переменных, `clamp()`, `color-mix()`. Токены превращаются в **JS-тему** (зеркалим руками). Базовый размер шрифта берём фиксированной шкалой (не `clamp`), либо масштабируем от `useWindowDimensions`. `color-mix(...)` — предвычисляем в готовый hex/rgba. Ховеры → `Pressable` `pressed`-состояние + `expo-haptics`. Движение — `react-native-reanimated` с той же `ease-out`-экспонентой. Шрифты — `expo-font` (`useFonts`) + статичные `.ttf/.otf` в `assets/` (тот же 152-ФЗ self-host, без CDN).

```ts
// mobile/src/theme.ts — РУЧНОЕ зеркало DESIGN.md (правим вместе с tokens.css в одном PR)
export const color = {
  bg: '#f4ebef', surface: '#fdf7f9', surfaceSunk: '#ece0e5',
  ink: '#272128', muted: '#6b5e64',
  primary: '#a84563', primaryDeep: '#9b3a57', primarySoft: '#d29bab',
  give: '#4a6b54', giveDeep: '#2f5e4e',
  accent: '#d2718e', accentDeep: '#a8425f', onAccent: '#272128',
  line: '#e6d6dc', onDeep: '#f4efe4', onDeepMuted: '#d6b9c4', onDeepAccent: '#f5c6a6',
  btnBg: '#232323', btnBgHover: '#383838',
} as const
export const radius = { sm: 12, md: 16, lg: 20, xl: 24, btn: 13, pill: 999, block: 32 } as const
export const dur = { d1: 180, d2: 320, d3: 520 } as const
export const easeOut = Easing.bezier(0.16, 1, 0.3, 1) // reanimated
```

## Colors

Бумага холодно-розовая, тепло — в акценте и фото. Роли:

| Токен | Hex | Роль |
|---|---|---|
| `bg` | `#f4ebef` | фон-бумага всего продукта |
| `surface` | `#fdf7f9` | карточки/плиты на бумаге |
| `surface-sunk` | `#ece0e5` | утопленные банды, инпуты, skip-чип, бейджи |
| `ink` | `#272128` | основной текст (AAA на бумаге), wordmark-верх |
| `muted` | `#6b5e64` | вторичный текст (~5.3:1 AA) |
| `primary` / `primary-deep` | `#a84563` / `#9b3a57` | бренд-роза: лого, ссылки; `deep` — drenched-блок «Баллы» |
| `primary-soft` | `#d29bab` | hero-radial, highlight-маркер «green»-тон |
| `accent` / `accent-deep` | `#d2718e` / `#a8425f` | **роза «беру»**: заливка чипов/маркера; `deep` — крупный текст, нижний SWAP, cut-линия |
| `give` / `give-deep` | `#4a6b54` / `#2f5e4e` | **зелёный «отдаю»** — единственная роль зелёного |
| `line` | `#e6d6dc` | бордеры/разделители |
| `on-deep*` | `#f4efe4` / `#d6b9c4` / `#f5c6a6` | текст на drenched-розе (обычный / приглушённый / персиковый-акцент) |
| `btn-bg` / `-hover` | `#232323` / `#383838` | primary-кнопка (намеренно расцеплена с брендом — графит) |

**Семантика цвета — это закон бренда:**
- **Зелёный = ТОЛЬКО «отдаю»** (give-чипы, плюс к балансу, «+ баллы»). Нигде больше зелёного нет.
- **Роза-accent = «беру»** (стоимость вещи, take-чип, списание, маркер-выделение).
- **Чёрный/графит** = действие (кнопки), не бренд-цвет.
- Глубокая роза `primary-deep` = «drenched» поверхность блока «Баллы» (фон целиком), текст на ней — `on-deep*`.

**Контраст (проверять всегда):** body ≥4.5:1, крупный/bold ≥3:1. `accent` как fill — текст поверх берём `ink` (не белый). `muted` на бумаге — ~5.3:1, на тинтах не уводить светлее. Серый текст на цветном фоне не использовать — брать затемнённый оттенок самого фона (`give-deep` на тинте give, `accent-deep` на тинте accent).

**RN:** тинты вида `color-mix(in srgb, give 15%, transparent)` предвычислить в hex и положить в тему (напр. `giveTint: '#e3e9e3'`), а не считать на лету.

## Typography

Две гарнитуры, контраст по оси «геометрический гротеск × гуманист».

- **Unbounded** (display, 700/800) — **только** wordmark, мега-слова-утверждения и крупные числа (баланс, «9 дарим»). Никогда не для body. `letter-spacing -0.045em…-0.03em`, `line-height` 0.84 (wordmark) … 0.98 (`.display`), `text-transform: uppercase` для wordmark/маркизы.
- **Golos Text** (body/UI, 400/500/600/700) — всё остальное: заголовки секций (h2 700 / h3 600), body 400, лейблы 600.

**Шкала (fluid, `clamp`):**
`--step--1` 0.83→0.92 · `--step-0` 1→1.125 · `--step-1` 1.2→1.45 · `--step-2` 1.5→2 · `--step-3` 1.95→2.85 · `--step-4` 2.6→5 (hero) · `--step-5` 3.4→7 (мега-слова). Контраст между ступенями ≥1.25.

**Правила:**
- h1 — Unbounded 800; h2 — Golos 700; h3 — Golos 600. Body 1.6 line-height, заголовки `text-wrap: balance`, проза `text-wrap: pretty`.
- Заголовок слайда онбординга — h1 своего экрана: Unbounded 26/30 (мега-утверждение, одно на слайд), абзац Golos 15/21 `muted`. Так живёт и прежний онбординг, и v2 (D-0.29); это не h2 секции.
- Длина строки ≤ 65–75ch (`lead` — 36ch, body-блоки 44–60ch).
- Никакого ALL-CAPS в body. Uppercase — короткие лейблы, wordmark, маркиза.
- Eyebrow (`label`, `primary`, 600) — **дозированно**, не над каждой секцией (см. Don'ts).

**RN:** `expo-font` грузит `Unbounded-ExtraBold`, `GolosText-Regular/Medium/SemiBold/Bold`. Утилита `.display` → стиль `text.display`. `clamp` заменить на 2-3 фиксированные ступени под мобильный вьюпорт.

## Elevation

Плоско-тёплая система: тени мягкие, «парящие», розово-подкрашенные (не серые).

| Токен | Назначение |
|---|---|
| `shadow-card` | карточки в покое — почти ambient, лёгкий лифт |
| `shadow-float` | поднятые/ключевые поверхности (кошелёк, primary-кнопка, фото-плита) — большой мягкий розовый drop |
| `shadow-accent` | роза-чипы/бейджи — цветной glow `rgba(168,66,95,.45)` |

- Тени розово-подкрашены (`rgba(124,51,80,…)` / `rgba(168,66,95,…)`), не нейтрально-серые — это часть тепла.
- **Тональная глубина важнее теней:** `surface` поверх `bg`, `surface-sunk` как утопленность, `primary-deep` как drenched-слой. Иерархия строится цветом/слоем, потом тенью.
- Focus-ring: `2px solid primary`, `outline-offset 3px` — обязателен, не убирать.

**RN:** iOS — `shadowColor/Opacity/Radius/Offset` из значений выше; Android — `elevation` (card ≈ 3, float ≈ 12) + при нужде подложка. Розовый оттенок тени на Android задаём `shadowColor` (API 28+).

## Components

### Buttons
- **`.btn--primary`** — графит `btn-bg`, белый текст, `rounded btn` (13px, скруглённый прямоугольник — **не таблетка**), `min-height 56`, `shadow-float`. Hover: `translateY(-2px)` + `btn-bg-hover`. Active: `translateY(0)`. На мобилке hover→`pressed` + haptic `selection`.
- **`.btn--ghost`** — прозрачный, текст `primary-deep`, inset-кольцо `1.5px`, `min-height 48`.
- Лейбл — **глагол + объект** («Скачать приложение», «Забрать APK»), не «ОК».
- Sticky-док на мобиле (≤520px): один primary `min-height 52`, full-width.

### Pills / chips / tags (семантика цветом)
- **take** (`беру`/стоимость): `accent` fill, `on-accent` (ink) текст.
- **give** (`отдаю`): фон = 15% тинт `give`, текст `give-deep`.
- **skip** (`мимо`): `surface-sunk` fon, `muted` текст.
- **geo/points (`.pill`)**: `pill--points` = accent/on-accent + `shadow-accent`; `pill--geo` = surface-sunk/ink.
- Форма — `pill` (999px), `weight 600`, `step--1`, без переноса.

### Cards
- База: `surface`, `rounded lg/xl`, `shadow-card`, внутр. паддинг `clamp(1.3rem,…,1.7rem)`.
- **Шаг-карточки (Steps):** лёгкий наклон `rotate(±1–1.6deg)`, на hover/focus выпрямляются + `translateY(-6px)` + `shadow-float`. Призрак-номер — за контентом, угол. На мобилке наклон оставить, hover→press.

### SwipeCard (ядро приложения)
Карточка вещи в ленте. Фото (4:3+), `+N балла`-pill (accent) сверху-слева, мета (title `step-0` 600 + гео `step--1` muted) снизу. На мобилке — **drag like/skip**, `expo-haptics` на коммит свайпа, undo-жест, плавная пружина возврата на той же `ease-out`. Это ключевой UX-узел: визуал и микро-взаимодействия (drag, undo, haptics) — обязательно через `impeccable` + `mobile-design`.

**Полароид (D-144, 2026-09-14; с 2026-09-15 за флагом `FEED_CARD_POLAROID`, выключен по D-146).**
Действующая карточка это прежняя: фото во всю карточку, инфо-полоса поверх фото на виньетке
(затемнение к низу кадра, полоса всегда тёмная: белый заголовок с тенью, чипы 22 % белого;
принято 2026-09-15), круги ✕/♥ под кромкой, короткие чёрточки
пагинации 16×3 по центру верха (общие с полароидом). Полароид: в ленте карточка это снимок: фото сверху, под ним
полоса бумаги чистого белого (`white`, не `surface`: рядом с розовой бумагой surface читается
тёплым), в полосе название до двух строк, факты одной строкой и одна пилюля «Подробнее ›», она
же единственная тап-зона полосы. На фото только чёрточки-пагинация 16×3 по центру сверху, пилюля
баллов (`primaryDeep`, белый текст) слева и пилюля примерки справа. Кнопок ✕/♥ нет: решение это
жест, и пока колоду не трогали, карточка показывает его сама (демо до первого касания и до
первого лайка И дизлайка). Штампы на драге: «ХОЧУ» заливкой `primaryDeep`, «МИМО» контуром.
Пилюля примерки «Try on»: белая на 62 %, волосяное кольцо 1pt градиентом бирюза → зелёный →
фиолет → маджента (растр), контурная искра 14 и `font.medium` 14. Искры где-либо ещё запрещены
(знак «здесь ИИ»), силуэт фигуры `body-outline` вместо них.

### Favorites (D-147, 2026-09-16; за флагом `FAVORITES_TRAY`)
Один скролл: лоток «Свопы» (утопленная панель `surface-sunk`, radius md, иконка в белом квадрате
32, подпись muted, пилюля `primary-deep` = ходы за тобой), строка-заголовок «Сохранённые N» со
ссылкой «Мимо K ↓», карточки ленты 4:3 (та же фурнитура, что SwipeCard: пилюля баллов, виньетка на
нижние 150, тёмная полоса, чипы) с залитой ручкой «Хочу забрать» (13/40) вместо контурной
«Подробнее»; мусорка 32 в правом верхнем углу каждой карточки (32 % чёрного). Недоступная вещь:
скрим 50 % и штамп по диагонали в грамматике колоды (Unbounded 26, контур 4 белым, −11°):
«ЗАНЯТО / ОБНОВЛЯЕТСЯ / ОТДАНО»; чипов состояния и кнопок-плашек нет («либо кнопка, либо нет
кнопки»). Полка «Мимо»: снимки 88×110, гаснет только фото (пол 60 %), под снимком только
название, о действии говорит подпись заголовка «тап вернёт вещь в ленту». Изменения списка
анимируются высотой (сжатие 260 мс ease-out-expo, угасание 180), соседи подъезжают. Чипы
карточки везде с несимметричными полями (Golos сидит низко): пилюля 5,5/8,5, чипы 3,5/6,5.
Пагинация фото везде одна: чёрточки `PhotoDashes`, длинных полос нет.

### Wallet card (фигура блока «Баллы»)
`surface` поверх drenched-розы, `rounded xl`, `shadow-float`. Баланс — Unbounded крупно `primary-deep`, единицы `muted`. Ledger-строки: дебет/кредит цветными amount-чипами (give-deep / accent-deep тинты), count-up 0→N на reveal. Демонстрирует механику give⇄take.

### Accordion (FAQ), Marquee, MarkerText
- **FAQ**: `surface`, `line`-бордер, `rounded md`, плюс-маркер схлопывается; первый открыт; лёгкий шахматный сдвиг строк.
- **Marquee**: `accent` fill, `on-accent`, Unbounded uppercase, бесконечная прокрутка 42s; `reduced-motion` → стоп.
- **MarkerText**: подсветка слова растущей полосой (`background-size 0%→100% 40%`, позиция `0 88%`), tone `accent`/`green`. `background-color: transparent` (сброс UA-жёлтого `<mark>`).

### Tab bar (D-145, 2026-09-14; с 2026-09-15 за флагом `TAB_BAR_FLOATING`, выключен по D-146)
Действующий бар классический: подписи под иконками, зелёный диск «Отдать» в центре, парит над
кромкой на ленте и в гардеробе. Пилюля D-145: плавающая пилюля высотой 58 с четырьмя иконками 22 без подписей и отдельный круг 58 справа:
«Отдать». Пилюля и круг это стекло: белое на 90 % (`rgba(255,255,255,0.9)`) с `shadow-float`,
поверх экранов; списки уезжают под бар, на ленте под баром бумага. Активный слот: круг 44
`primary-deep`, иконка на нём `surface`; неактивные `muted`. Круг едет между слотами 320 мс на
системной кривой вместе со сдвигом сцен, стартуя из нажатия. Круг «Отдать»: зелёный плюс
(единственная роль зелёного), на табе «Отдать» заливка `give`; на гардеробе второе лицо «в шкаф»
(футболка контуром с плюсом), смена лиц кроссфейдом с усадкой, без оборота. Иконки одной
коллекции: Phosphor regular (`lib/phosphor.ts`, сабсет TTF): cards, heart, coat-hanger, user,
plus, t-shirt; остальные глифы приложения (Ionicons) мигрируют туда же по мере правок, новые
Ionicons не заводить. Имена вкладок живут в `accessibilityLabel`. Узкое окно M-04: пять слотов в
одной пилюле.

### Brand mark (хедер)
Иконка 34px, `rounded 11`, фон `primary-deep`, белый swap-глиф (две встречные стрелки) + слово `swap` (Golos 600, lowercase). Это не wordmark — это компактный логотип навигации.

### Wordmark + swap-гэг (сигнатура бренда)
Два слова `SWAP` стопкой: верхний — `ink`, нижний — `accent-deep` (+`margin-left .16em`). Unbounded 800, `line-height .84`, `letter-spacing -.045em`. **Гэг:** верхнее уезжает вниз на 100%, нижнее вверх на 100% — меняются местами, 1-1-пауза, `ease-out`, возврат в исходное (`@keyframes wm-a/wm-b`). Это живой смысл «свопа». Wordmark всегда читаем спереди (на лендинге он перед WebGL-полем карточек; WebGL-морф силуэтов одежды — **лендинг-специфика**, на мобилку не тащим).

### Splash / Loading screen ⭐ (мобилка = как на лендинге)
Эталон — `frontend-landing/src/components/SplashScreen.vue`. **На мобилке повторяем 1:1.**

Концепт: **две «двери»-панели** (верх/низ) на фоне hero (`bg` + radial `primary-soft 18%`), стыкуются по центру = шов. Поверх — слой со стопкой `SWAP/SWAP` (тот же wordmark), он **над** панелями, поэтому swap-гэг не клипается о шов. Линия разреза — тонкая `accent-deep` с glow, рисуется по шву. Затем верхняя половина (панель + верхний SWAP) уезжает вверх, нижняя — вниз → открывается контент. Фон сплэша = фон первого экрана → раскрытие бесшовно.

**Таймлайн (константы вверху компонента, tunable):**

| фаза | t (мс) | что |
|---|---|---|
| hold | `DELAY_MS` (≈1000) | статичный wordmark держится (задержка перед анимацией) |
| swap | +`SWAP_MS` 900 | swap-гэг один раз |
| settle | +`SETTLE_MS` 120 | добор |
| cut | +`CUT_MS` 220 | линия разреза `scaleX 0→1` + glow по шву |
| exit | +`EXIT_MS` 560 | половины разъезжаются (`±101%` панели, `±54vh` слова), контент открыт |

**Анти-FOUT (обязательно):** wordmark скрыт (`opacity 0`) пока шрифт не загружен — `document.fonts.load('800 1em "Unbounded"','SWAP')` → `is-ready` → fade-in. Плюс **hard-preload** нужного начертания (`<link rel=preload as=font crossorigin>` для `unbounded-latin-800`). Без этого слово скачет с фолбэка на Unbounded.

**Доступность:** `prefers-reduced-motion` → без гэга/разъезда, просто кроссфейд; скролл залочен на время сплэша; `role="status"`, `aria-label="Загрузка SWAP"`.

**RN/Expo реализация:**
- Нативный `expo-splash-screen` держим минимальным (фон `bg` + статичный wordmark), `preventAutoHideAsync()` пока грузятся шрифты (`useFonts`), затем `hideAsync()`.
- JS-сплэш-компонент (зеркало `SplashScreen.vue`) на `react-native-reanimated`: две `Animated.View`-двери, тонкая `Animated.View`-линия разреза, слой wordmark поверх. Те же константы таймлайна и `ease-out`.
- `expo-haptics`: лёгкий `impactAsync(Light)` в момент cut и/или `notificationAsync(Success)` на разъезде — тактильно «режем».
- Шрифт гарантированно готов через `useFonts` до показа гэга (аналог `is-ready`).

## Do's and Don'ts

**Do**
- Фон — пудрово-розовая бумага `#f4ebef`. Тепло несут акцент + фото одежды.
- Зелёный — **только** «отдаю». Роза-accent — «беру». Графит — действие (кнопки).
- Wordmark — тяжёлый Unbounded, два SWAP меняются местами. Это лицо бренда.
- Голос: неформальное «ты», женская персона, частицы (вот, ведь, да и), разговорное (стрёмно, фишки). Конкретика вместо штампов.
- «Баллы активности — это твоя очередь, а не деньги» — формулировка обязательна по смыслу (ст. 572 ГК / ToS). Баллы и цены — целые числа.
- Тач-таргеты ≥44px, haptics на ключевых жестах (свайп, cut сплэша, tap кнопки).
- `prefers-reduced-motion` и focus-ring — всегда.
- Контраст body ≥4.5:1; на цветном фоне — затемнённый оттенок самого фона, не серый.

**Don't**
- ❌ Крем/беж/песок/слоновую кость как фон — это сахарный AI-дефолт 2026 (имена `--cream/--sand/--paper` — сами по себе tell).
- ❌ Длинное тире «—» в копирайте. Замена: запятая / двоеточие / точка / `·` / перестройка (детекторы считают частоту em-dash; см. humanizer-ru-проход).
- ❌ Зелёный где-либо, кроме «отдаю». ❌ Роза-accent для «отдаю».
- ❌ Unbounded для body. ❌ ALL-CAPS предложения. ❌ Letter-spacing туже -0.045em.
- ❌ Gradient-text (`background-clip:text`), глассморфизм по умолчанию, side-stripe бордеры, hero-metric-шаблон, одинаковые сетки карточек.
- ❌ Tiny-uppercase-eyebrow и нумерация `01/02/03` над **каждой** секцией (один осознанный numbered-флоу — ок; рефлекс на всё — AI-грамматика).
- ❌ Канцелярит, «является», «данный», пустые открытия, чатбот-артефакты, эмодзи-декор в каждом пункте.
- ❌ Баланс баллов «голым числом» в UI как истину — он всегда `Σ` транзакций (бэкенд-инвариант), UI лишь отражает.
- ❌ Float-числа для баллов/цен. ❌ Bounce/elastic в движении.
