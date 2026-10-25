import { create } from 'zustand';

import {
  getMe,
  markDailyLookPromoSeen as postDailyLookPromoSeen,
  markFavoriteHintSeen as postFavoriteHintSeen,
  markHintSeen as postHintSeen,
} from '../api/users';
import type { UserHint } from '../types/shopApi';
import type { Fit } from '../types/onboarding';
import type { OnboardingFacts, User } from '../types/user';
import { useAuth } from './auth';

/** The signed-in user's profile. `district` drives the geo-fallback; `userId` tells whether the
 * current user is the giver or receiver of a deal. B-04 adds the public profile bits (name,
 * avatar, bio, rating, deals_done) the ProfileScreen renders + edits. `loaded` gates first paint
 * so nothing flashes before /users/me arrives. */
// Сессионная защёлка баннера «сердечко ≠ заявка»: после локального mark сервер может ещё
// отдавать false (POST в полёте или упал), и refresh() на фокусе воскресил бы показ в той же
// сессии. Привязана к userId, а не глобально — смена аккаунта на устройстве её не наследует.
let hintLatchUserId: number | null = null;
// То же для корешка «первая заявка»: флаг ставит СЕРВЕР на первой успешной заявке (ручки нет),
// и `refresh()` профиля, пришедший раньше, чем сервер записал, воскресил бы строку «первая
// заявка» на следующем корешке той же сессии. Привязана к userId по той же причине.
let requestLatchUserId: number | null = null;
// То же самое для анонса образа дня (D-125), и по той же причине: POST в полёте, а refresh() на
// фокусе успел перечитать профиль, где сервер всё ещё говорит «положен». Защёлка привязана к
// userId — смена аккаунта на устройстве её не наследует.
let promoLatchUserId: number | null = null;
// D-0.36: разовые подсказки Shop — та же защёлка на userId, что у сердечка: POST в полёте, а
// refresh() профиля уже перечитал «не видел».
const hintLatch: Record<UserHint, number | null> = { shop_switcher: null, free_disc: null };

interface ProfileState {
  userId: number | null;
  name: string | null;
  avatarUrl: string | null;
  bio: string | null;
  rating: number | null;
  dealsDone: number | null;
  /** Город из `/users/me` (B-46: при альфе в `district` лежит имя города, а здесь — он же полем
   *  контракта). Нужен копии, которая называет город словами: конец колоды Shop (спек §2.5).
   *  `null` — профиль не отвечал либо город не определён; строка тогда собирается без него. */
  city: string | null;
  district: string | null;
  /** B-13/D-37 (Цель 5): try-on body-photo consent on file. The try-on flow shows the consent
   * step first when this is false; the grant endpoint returns a fresh User that flips it. */
  tryonConsent: boolean;
  /** D-55 PR-B2 (Цель 9): согласие на Telegram-канал. false → connectTelegram показывает
   * consent-чекпойнт перед выдачей link-токена. */
  telegramConsent: boolean;
  // `pushConsent` УДАЛЁН 31.08.2026 (владелец, D-129): отдельного согласия на доставку пушей
  // больше нет, оно слито с трансграничным и берётся на регистрации. Плашка над лентой и праймер
  // теперь смотрят только на разрешение ОС, а сервер гейтит доставку `trans_border_consent`.
  /** #41: opted out of the public profile → the settings toggle reflects it. */
  publicHidden: boolean;
  /** Волна 5: её фото в коллаже мудборда. `null` — ещё не решала (или старый бэк). */
  moodFaceConsent: boolean | null;
  /** Волна 7: «Образ на мне каждое утро». */
  dailyOnMe: boolean;
  /** Волна 7: телефон для строки «Выйти» (маска) и мерки для сетки профиля 2.0. */
  phone: string | null;
  fit: Fit | null;
  setFit: (fit: Fit) => void;
  /** Баннер «сердечко ≠ заявка» (gates 2026-08-12). Default TRUE (fail-safe): пока /users/me
   * не ответил или бэк поля не шлёт, баннер не показываем — «не показать» дешевле, чем
   * показывать на каждом свайпе при рассинхроне. Сервер — единственный источник false. */
  favoriteHintSeen: boolean;
  /** Корешок «Хочу забрать»: человек уже подавал заявку. Default TRUE (fail-safe, как у
   * `favoriteHintSeen`): пока /users/me не ответил или бэк поля не шлёт, строку «первая заявка»
   * не показываем. Сервер — единственный источник false. */
  requestHintSeen: boolean;
  /** D-125: полноэкранный анонс образа дня человеку ещё положен. Default FALSE (fail-safe):
   *  пока /users/me не ответил или бэк поля не шлёт, анонс не показываем. Сервер — единственный
   *  источник true; все четыре условия он уже сложил в это поле сам. */
  dailyLookPromoDue: boolean;
  /** Сервер слушает `include_worn` → тумблер «вещи с историей» показываем. Default TRUE
   *  (fail-safe): пока /users/me не ответил или бэк поля не шлёт, ведём себя как раньше —
   *  спрятать рабочую ручку хуже, чем показать мёртвую. Разбор правила — в `lib/wornFilter`. */
  wornFilterSupported: boolean;
  /** D-0.36: серверная позиция ленты как приехала (`main | kids | free`), `null` пока профиль
   *  не отвечал или бэк поля не шлёт. В стор ленты её переносит `store/feedModeSync` — сюда
   *  `feedMode` импортировать нельзя (тянет AsyncStorage в тесты чистых функций). */
  serverFeedPosition: string | null;
  /** Разовые подсказки Shop (спек §2.1). Default TRUE (fail-safe, как `favoriteHintSeen`):
   *  пока /users/me не ответил или бэк поля не шлёт, тултип не показываем. */
  hintShopSwitcherSeen: boolean;
  hintFreeDiscSeen: boolean;
  /** Онбординг v2 (D-0.29): нужен ли проход — как сказал сервер. `null` = профиль не отвечал
   *  или бэк поля не шлёт; навигатор тогда падает на локальную страховку
   *  (`lib/onboardingV2.shouldShowOnboarding`). НЕ fail-safe-булево, как соседи: «не показать»
   *  здесь не дешевле, чем «показать» — существующим проход обязателен. */
  onboardingRequired: boolean | null;
  /** Вход 2.0 (`08-wave1-spec.md` §2.1): `features.onboarding2_required`. `null` — блока
   *  `features` нет (2.0 закрыт этому человеку или старый бэк). */
  onboarding2Required: boolean | null;
  /** Слайд-анонс первым (аккаунт старше суток). Default false: без ответа новичковый набор. */
  onboardingExisting: boolean;
  /** Слайд «Твой город» последним (ни города, ни координат). Default false. */
  onboardingNeedsCity: boolean;
  /** Аккаунт моложе суток по серверу: только явный `onboarding_existing === false`. Default false
   *  (fail-safe): запасной показ образа из канала (tg-autopost §6.2 п. 4) без ответа не идёт. */
  accountNew: boolean;
  /** Три факта слайда-анонса; `null`, пока сервер не прислал. */
  onboardingFacts: OnboardingFacts | null;
  loaded: boolean;
  refresh: () => Promise<void>;
  setDistrict: (district: string) => void;
  /** Баннер показан: оптимистично гасим локально (single-flight на rapid-свайпах — set
   * синхронный) и репортим на бэк fire-and-forget. */
  markFavoriteHintSeen: () => void;
  /** Первая заявка ушла (любым путём: корешок, избранное, шторка). Только локально + защёлка
   * сессии: на бэк ничего не шлём, он ставит `request_hint_seen` сам на той же заявке. */
  markRequestHintSeen: () => void;
  /** D-125: анонс показан. Гасим локально (защёлка на эту сессию) и репортим на бэк
   *  fire-and-forget — экран уже на глазах, и от сети это не должно зависеть. */
  markDailyLookPromoSeen: () => void;
  /** D-0.36: подсказка показана. Гасим локально (защёлка на сессию) и репортим на бэк
   *  fire-and-forget в момент показа, а не закрытия: обучение не зависит от сети. */
  markHintSeen: (hint: UserHint) => void;
  /** Apply a fresh User after /users/me, a profile edit, or an avatar upload. */
  applyUser: (me: User) => void;
}

export const useProfile = create<ProfileState>((set, get) => ({
  userId: null,
  name: null,
  avatarUrl: null,
  bio: null,
  rating: null,
  dealsDone: null,
  city: null,
  district: null,
  tryonConsent: false,
  telegramConsent: false,
  publicHidden: false,
  moodFaceConsent: null,
  dailyOnMe: true,
  phone: null,
  fit: null,
  favoriteHintSeen: true,
  requestHintSeen: true,
  dailyLookPromoDue: false,
  wornFilterSupported: true,
  serverFeedPosition: null,
  hintShopSwitcherSeen: true,
  hintFreeDiscSeen: true,
  onboardingRequired: null,
  onboarding2Required: null,
  onboardingExisting: false,
  onboardingNeedsCity: false,
  accountNew: false,
  onboardingFacts: null,
  loaded: false,
  refresh: async () => {
    try {
      get().applyUser(await getMe());
    } catch {
      set({ loaded: true });
    }
  },
  setDistrict: (district) => set({ district }),
  setFit: (fit) => set({ fit }),
  markFavoriteHintSeen: () => {
    if (get().favoriteHintSeen) return;
    hintLatchUserId = get().userId;
    set({ favoriteHintSeen: true });
    // Фейл не откатываем: в этой сессии баннер уже показан, а на следующем старте сервер
    // (всё ещё false) даст показать снова — лучше редкий повтор, чем вечный незамеченный флаг.
    void postFavoriteHintSeen().catch(() => undefined);
  },
  markRequestHintSeen: () => {
    if (get().requestHintSeen) return;
    requestLatchUserId = get().userId;
    set({ requestHintSeen: true });
  },
  markDailyLookPromoSeen: () => {
    if (!get().dailyLookPromoDue) return;
    promoLatchUserId = get().userId;
    set({ dailyLookPromoDue: false });
    // Фейл не откатываем. Отметку ставит сервер, и если POST не дошёл, на следующем старте он
    // снова скажет «положен» — один лишний показ дешевле, чем анонс, сгоревший в никуда.
    void postDailyLookPromoSeen().catch(() => undefined);
  },
  markHintSeen: (hint) => {
    const key = hint === 'shop_switcher' ? 'hintShopSwitcherSeen' : 'hintFreeDiscSeen';
    if (get()[key]) return;
    hintLatch[hint] = get().userId;
    set({ [key]: true });
    // Фейл не откатываем: в этой сессии подсказка уже показана, а на следующем старте сервер
    // (всё ещё false) даст показать снова — редкий повтор дешевле вечного флага.
    void postHintSeen(hint).catch(() => undefined);
  },
  applyUser: (me) => {
    set({
      userId: me.id,
      name: me.name,
      avatarUrl: me.avatar_url,
      bio: me.bio,
      rating: me.rating,
      dealsDone: me.deals_done,
      city: me.city,
      district: me.district,
      tryonConsent: me.tryon_consent,
      telegramConsent: me.telegram_consent,
      publicHidden: me.public_hidden,
      moodFaceConsent: me.mood_face_consent ?? null,
      dailyOnMe: me.daily_on_me_enabled ?? true,
      phone: me.phone ?? null,
      fit: me.fit ?? null,
      // Только явный false открывает показ; undefined (старый бэк) = «видел» (fail-safe);
      // локальная защёлка этой сессии бьёт отставший сервер.
      favoriteHintSeen: me.id === hintLatchUserId || me.favorite_hint_seen !== false,
      // Та же формула, что у сердечка: явный false открывает показ, undefined (старый бэк) =
      // «видел», защёлка сессии бьёт отставший сервер.
      requestHintSeen: me.id === requestLatchUserId || me.request_hint_seen !== false,
      // Зеркально сердечку, но знак другой: там «не показывать» — это `!== false`, здесь
      // `=== true`. Старый бэк поля не шлёт → анонса нет. Защёлка сессии бьёт отставший сервер.
      dailyLookPromoDue: me.id !== promoLatchUserId && me.daily_look_promo_due === true,
      // Только явный false прячет тумблер; старый бэк поля не шлёт → всё как было.
      wornFilterSupported: me.feed_worn_filter_supported !== false,
      // D-0.36: строка как есть; допустимость значения проверяет `feedMode` при переносе.
      serverFeedPosition: typeof me.feed_position === 'string' ? me.feed_position : null,
      // Та же формула, что у сердечка: явный false открывает показ, undefined = «видел»,
      // защёлка сессии бьёт отставший сервер.
      hintShopSwitcherSeen:
        me.id === hintLatch.shop_switcher || me.hint_shop_switcher_seen !== false,
      hintFreeDiscSeen: me.id === hintLatch.free_disc || me.hint_free_disc_seen !== false,
      // Онбординг v2: булево берём только явное, остальное — «сервер не сказал».
      onboardingRequired:
        typeof me.onboarding_required === 'boolean' ? me.onboarding_required : null,
      onboarding2Required:
        typeof me.features?.onboarding2_required === 'boolean'
          ? me.features.onboarding2_required
          : null,
      onboardingExisting: me.onboarding_existing === true,
      onboardingNeedsCity: me.onboarding_needs_city === true,
      accountNew: me.onboarding_existing === false,
      onboardingFacts: me.onboarding_facts ?? null,
      loaded: true,
    });
    // B-08: /users/me is the authoritative consent-gate source on every start/reconnect, so a
    // consent-version bump (or a returning session) re-shows or clears the gate reactively.
    useAuth.getState().setConsentRequired(me.consent_required);
  },
}));
