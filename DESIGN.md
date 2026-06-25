# Design

> Visual system for SWAP. Born on the landing ([PRODUCT.md](PRODUCT.md) register: brand), propagates to the mobile app. Strategy: **Committed** — зелёный несёт бренд (30–60% поверхностей через drenched-секции), крем — спокойная «бумага», терракота — тёплый акцент «беру». Источник палитры: владелец (A+C), переведено в OKLCH + проверено на WCAG.

## Color

OKLCH-токены. Контрастные пары проверены (WCAG): значения в скобках — против `--bg` если не указано иное.

| Token              | HEX        | OKLCH                     | Роль |
| ------------------ | ---------- | ------------------------- | ---- |
| `--bg`             | `#F6F1E7`  | `oklch(0.959 0.014 84.6)` | Тёплый кремовый фон (бумага) |
| `--surface`        | `#FFFCF5`  | `oklch(0.990 0.006 85)`   | Карточки (тёплый белый), приподнятые поверхности |
| `--surface-sunk`   | `#EFE4D6`  | `oklch(0.924 0.022 74.1)` | Утопленные банды/инпуты на креме |
| `--ink`            | `#2C2A26`  | `oklch(0.286 0.008 84.6)` | Body-текст — **12.7:1 AAA** |
| `--muted`          | `#6B6760`  | `oklch(0.500 0.008 80)`   | Вторичный текст — **5.0:1 AA** |
| `--primary`        | `#4A6B54`  | `oklch(0.495 0.053 153.7)`| Зелёный бренд — текст/ссылки на креме **5.3 AA**, fill (white **5.96 AA**) |
| `--primary-deep`   | `#2F5E4E`  | `oklch(0.443 0.059 169.3)`| Глубокий зелёный — drenched-секции + главная CTA-заливка (white **7.42 AAA**) |
| `--primary-soft`   | `#5C8A6E`  | `oklch(0.592 0.066 157)`  | Sage — мягкие зелёные акценты, иллюстрации |
| `--accent`         | `#D17A52`  | `oklch(0.666 0.122 44.8)` | Терракота «беру» — **FILL ONLY** (ink-текст **4.51 AA**); НЕ текст на креме (2.82 ✗) |
| `--accent-deep`    | `#B5613B`  | `oklch(0.577 0.118 45)`   | Глубокая терракота — для белого текста на акценте при необходимости |
| `--on-accent`      | `#2C2A26`  | —                         | Текст на терракоте = ink (тёплый «стикерный» контраст) |
| `--line`           | `#E3D9C8`  | `oklch(0.88 0.018 80)`    | Бордеры/разделители на креме (1px, full borders — НЕ side-stripe) |

**Семантика свайпа:** «беру» (right) = терракота `--accent`; «пропустить» (left) = нейтральный `--muted`/outline. «отдаю/отдал» = зелёный `--primary`.
**Запрещено (бренд-баны):** градиент-текст, side-stripe-бордеры, glassmorphism-по-умолчанию, терракота как body-текст на креме, чистый `#000`/`#fff` (всё тёплое).

## Typography

Self-host через `@fontsource/*` (НЕ Google CDN — 152-ФЗ + скорость). Пара на контраст-оси serif×sans, обе Cyrillic-native, ни одна не из reflex-reject-списка.

- **Display: `Spectral`** (тёплый contemporary serif, Cyrillic) — большие тёплые заголовки H1–H2, «curated/lifestyle»-нота. Вес 500/600, НЕ italic-drop-cap-журнал.
- **Body / UI: `Golos Text`** (гуманистический Cyrillic-sans, ParaType) — body, кнопки, FAQ, инструкции. Тёплый, максимально читаемый, «надёжный».
- Fallback: `Spectral` → `Georgia, 'Times New Roman', serif`; `Golos Text` → `system-ui, -apple-system, Segoe UI, Roboto, sans-serif`.

Шкала — fluid `clamp()`, ratio ≥1.25. Ceiling display `clamp()` max ≈ `4.5rem` (~72px, не кричим). `text-wrap: balance` на h1–h3, `pretty` на прозе. Body 16–18px. Line-length 60–70ch. Letter-spacing display ≥ −0.02em. Без all-caps body; uppercase только для коротких лейблов/бейджей (использовать **редко**, не eyebrow над каждой секцией).

## Components

- **Кнопки.** Pill (`border-radius: 999px`) — дружелюбная «свайп»-форма. Primary CTA = `--primary-deep` fill + white, min-height 56px. Secondary = outline `--primary` на креме. «Беру»-pill = `--accent` fill + ink. Hover: `translateY(-1px)` + тень-glow тёплая; focus-visible: 2px ring `--primary`.
- **Свайп-карточка (hero/preview).** Радиус 24px, `--surface`, мягкая тёплая тень. Содержит: фото-зону (в превью — тёплый duotone-плейсхолдер с подписью вещи; в проде — реал-фото вещи), бейдж баллов (терракота pill сверху), название + район + расстояние внизу, две круглые кнопки (× пропустить / ♥ беру). Лёгкий tilt в стопке.
- **Карточки контента.** `--surface`, full 1px `--line` border ИЛИ тень (не оба), радиус 20px. Никаких вложенных карточек, никаких side-stripe.
- **FAQ.** Аккордеон (`<details>`/native), радиус 16px, разделители `--line`.
- **Шаги / инструкция установки.** Горизонтальный/вертикальный степпер с числами **только потому что это реальная последовательность** (1→4), не декоративные «01/02/03»-eyebrow.
- **Бейджи/пиллы.** Район («Войковская»), расстояние («2 км»), баллы, статус — pill, тёплые тона.

## Layout

- Container max ~1120px, gutters `clamp(20px, 5vw, 64px)`. Mobile-first.
- Fluid spacing `clamp()`, варьируем ритм (щедрые отбивки между секциями, плотные группировки внутри). Секционный вертикальный ритм `clamp(64px, 10vw, 128px)`.
- **Committed-зелёный:** минимум одна-две **drenched** `--primary-deep` секции (напр. «Как это работает» / «Баллы») — зелёный несёт бренд, не жмёмся к нейтралям по краям.
- Грид карточек: `repeat(auto-fit, minmax(260px,1fr))` где карточки — верная аффорданс.
- Sticky mobile CTA-бар «Скачать» в зоне видимости на всём скролле.
- z-scale семантический: dropdown < sticky < modal-backdrop < modal < toast < tooltip.

## Motion

- Свайп как метафора: hero-карточка с лёгким tilt/стопкой; «беру»-кнопка — тёплый pulse-glow. Reveal секций — staggered, fade+rise, заточенный под контент (не один рефлекс на всё).
- Easing: ease-out-expo / quint (`cubic-bezier(0.16,1,0.3,1)`). Без bounce/elastic. Длительности 180–520ms.
- Reveal только поверх уже видимого дефолта (не гейтим контент классом). 
- `@media (prefers-reduced-motion: reduce)` — обязательно: tilt off, reveals → мгновенно/кроссфейд.

## Imagery

- Hero = **app-preview** свайп-ленты (продукт-скриншот как imagery): крафтовые карточки вещей с chrome (бейдж баллов, район, кнопки). В проде фото-зона = реал-фото вещей на креме (одежда/детское/быт), `auto=format&fit=crop&q=80`, WebP, lazy ниже fold, alt — голосом бренда («Джинсовая куртка, almost new, Войковская»).
- OG-превью (критично, рост сарафанный): коллаж 3–4 вещей + «Отдай ненужное. Забери что-то классное. Бесплатно.», 1200×630.
- Иконки — line, тёплые, ≤24px, не «большие rounded иконки над каждым заголовком».
