/**
 * Онбординг v2 (D-0.29, D-0.30; спек `docs/research/shop-transition-2026-09-18/08-ui-final.md`
 * §2.4, макет `15-onboarding.html`, разбор критики `16-onboarding-critique.md`).
 *
 * Здесь всё, что решается без экрана: набор слайдов по двум серверным признакам, копия слайдов
 * (одним словарём, чтобы тест проверял запрещённые слова по одному месту) и гейт навигатора.
 * Живёт в `lib`, а не рядом с экраном, потому что jest проекта компонентов не рендерит: чистые
 * функции читаются тестами без RN.
 *
 * Рамка владельца (не обсуждается): единый обязательный проход для всех, включая существующих;
 * «Далее» главная на каждом слайде; закрыть или уйти в середине нельзя (жест назад между слайдами
 * допустим); существующим первым идёт анонс; «Твой город» только тем, у кого гео нет в базе, и
 * это единственный слайд с крестиком; после последнего слайда человек приземляется в ленту
 * SWAP Shop.
 */

export type OnboardingSlideKey = 'announce' | 'swipe' | 'tryon' | 'free' | 'points' | 'city';

/** Общая часть для всех: магазины → примерка → даром → баллы. Порядок = порядок знакомства. */
const CORE_SLIDES: readonly OnboardingSlideKey[] = ['swipe', 'tryon', 'free', 'points'];

export interface OnboardingShape {
  /** `onboarding_existing` с сервера: аккаунт старше суток → слайд 0 «Теперь в SWAP есть магазины». */
  existing: boolean;
  /** `onboarding_needs_city` с сервера: ни города, ни координат → слайд «Твой город» последним. */
  needsCity: boolean;
}

/** Набор слайдов: 4 (новичок с гео) · 5 (новичок без гео) · 5 (существующий с гео) · 6. */
export function onboardingSlides({ existing, needsCity }: OnboardingShape): OnboardingSlideKey[] {
  return [
    ...(existing ? (['announce'] as const) : []),
    ...CORE_SLIDES,
    ...(needsCity ? (['city'] as const) : []),
  ];
}

// ── Копия (дословно из макета; без длинного тире, без «сосед», «рядом», «в твоём районе», «матч») ──

/** Стартовый бонус (D-01, амендмент 2). ⚠️ ЗАХАРДКОЖЕН и обязан совпадать с `signup_bonus_points`
 * в backend/app/core/config.py: число уже разъезжалось (30 в приложении при 20 на бэке, owner
 * заметил 2026-07-31). Меняя бонус, пройти по всем поверхностям: этот экран, лендинг, ToS. */
export const SIGNUP_BONUS_POINTS = 20;
/** Пример начисления за отданную вещь на слайде «Баллы активности» (макет: «+9»). Иллюстрация
 * механики, не реальная цена категории. */
export const GIVE_EXAMPLE_POINTS = 9;

export const ONBOARDING_COPY = {
  announce: {
    title: 'Теперь в SWAP есть магазины',
    body: 'Лента открывается на SWAP Shop: одежда из магазинов. Всё твоё на месте в SWAP Даром, там же кнопка «Отдать».',
    facts: { items: 'Твои вещи', points: 'Баллы активности', deals: 'Сделки в работе' },
  },
  swipe: {
    title: 'Свайпай одежду из магазинов',
    body: 'Влево мимо, вправо в сохранённые. Понравилось: посмотри размеры и переходи на сайт магазина.',
    hintLeft: '← мимо',
    hintRight: 'в сохранённые →',
    cards: {
      coat: { title: 'Пальто шерстяное', price: '2 490 ₽', store: 'магазин' },
      dress: { title: 'Платье миди', price: '7 999 ₽', store: 'магазин' },
      sweater: { title: 'Свитер крупной вязки', price: '1 790 ₽', store: 'магазин' },
    },
  },
  tryon: {
    title: 'Примеряй, не выходя из ленты',
    body: 'Сфотографируйся один раз. Дальше любая вещь примеряется на тебя, цену примерки видно заранее.',
    cardTitle: 'На тебе',
    cardSub: 'за пару секунд',
  },
  free: {
    title: 'А ещё тут отдают бесплатно',
    body: 'В SWAP Даром вещи отдают бесплатно. Отдай своё, забери то, что нравится.',
    theirs: { title: 'Джинсы прямые', tag: 'Даром', who: 'Лена' },
    mine: { title: 'Твоё пальто', chip: 'Отдаю', sub: 'бесплатно' },
  },
  points: {
    title: 'Баллы активности',
    body: 'Это не деньги. Баллы решают, кто заберёт вещь первым, когда хотят несколько человек.',
    big: `+${GIVE_EXAMPLE_POINTS}`,
    bigSub: 'баллов за каждую отданную вещь',
    giveRow: 'Отдашь пальто: баллы твои',
    giveChip: `+${GIVE_EXAMPLE_POINTS} баллов`,
    startRow: 'На старте у тебя уже есть',
    startChip: `${SIGNUP_BONUS_POINTS} баллов`,
  },
  city: {
    title: 'Твой город',
    body: 'Последний шаг. Магазины и вещи там, где ты сможешь их забрать.',
    geo: 'Определить по геолокации',
    or: 'или выбери из списка',
    close: 'Закрыть',
    loadFailed: 'Не удалось загрузить города',
    loadFailedBody: 'Проверь связь и попробуй ещё раз.',
    retry: 'Повторить',
    geoNoCity: 'По геолокации город не определился. Выбери из списка.',
    geoFailed: 'Не получилось определить город. Выбери из списка.',
    saveFailed: 'Не получилось сохранить город. Попробуй ещё раз.',
    saveOffline: 'Не получилось сохранить город: нет связи. Попробуй ещё раз.',
  },
  next: 'Далее',
} as const;

/** Все строки копии плоским списком — для проверки запрещённых слов одним прогоном. */
export function onboardingCopyStrings(node: unknown = ONBOARDING_COPY): string[] {
  if (typeof node === 'string') return [node];
  if (node != null && typeof node === 'object') {
    return Object.values(node).flatMap((v) => onboardingCopyStrings(v));
  }
  return [];
}

/**
 * Подпись главной кнопки: «Далее» на КАЖДОМ слайде (D-0.29, спек §2.4). На последнем стояло
 * «Начать» — смена слова на финише читается как новое действие, которого нет: кнопка та же и
 * ведёт туда же, в ленту. На слайде «Твой город» кнопки нет вовсе: он завершается выбором.
 */
export function ctaLabel(slides: readonly OnboardingSlideKey[], page: number): string | null {
  const key = slides[page];
  if (key == null || key === 'city') return null;
  return ONBOARDING_COPY.next;
}

// ── Гейт навигатора ──────────────────────────────────────────────────────────────────────────────

export interface OnboardingGateInput {
  /** `SHOP_FEED` из `lib/shopFeed`. Без флага гейт ровно прежний: локальный `seen`. */
  shopFeed: boolean;
  /** Локальный флаг прочитан с диска (`store/onboarding.hydrated`). */
  hydrated: boolean;
  /** Локальный флаг установки «онбординг видели» (прежний гейт; с флагом — страховка офлайна). */
  seen: boolean;
  /** `onboarding_required` из `/users/me`; `null` = профиль ещё не ответил или бэк поля не шлёт. */
  onboardingRequired: boolean | null;
  /** id текущего аккаунта из профиля (`null` до ответа). */
  userId: number | null;
  /** Аккаунт, который прошёл v2 на этой установке (локальная отметка завершения). Бьёт отставший
   * сервер: `POST …/complete` мог не дойти, а человека запирать заново нельзя. */
  v2DoneUserId: number | null;
}

/**
 * Показывать ли онбординг. С флагом решает сервер (`onboarding_required`), а не локальный `seen`:
 * иначе существующие после обновления его бы не увидели. Локальные отметки остаются страховкой:
 * `v2DoneUserId` закрывает отставший сервер, `seen` — отсутствие ответа вовсе.
 */
export function shouldShowOnboarding(i: OnboardingGateInput): boolean {
  if (!i.shopFeed) return i.hydrated && !i.seen;
  if (!i.hydrated) return false;
  if (i.onboardingRequired != null) {
    if (!i.onboardingRequired) return false;
    return i.userId == null || i.userId !== i.v2DoneUserId;
  }
  return !i.seen;
}

/** Сколько сплэш держит человека, пока `/users/me` не скажет, нужен ли онбординг. Дольше — и
 * человек попадает в приложение по локальной страховке; ответ, пришедший позже, поднимет
 * онбординг сам (см. `RootNavigator`). */
export const ONBOARDING_PROFILE_WAIT_MS = 2500;
