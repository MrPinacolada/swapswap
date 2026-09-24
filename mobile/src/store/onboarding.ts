import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

const KEY = 'swap.onboarding.seen';
/** Онбординг v2 (D-0.29): id аккаунта, который прошёл единый проход на этой установке, пока
 * сервер этого не подтвердил (`POST /users/me/onboarding/complete` не дошёл или ещё летит). */
const V2_DONE_KEY = 'swap.onboarding.v2.doneFor';
/** На этой установке v2 хоть раз подтверждён сервером: сплэш больше не ждёт `/users/me`. */
const V2_CONFIRMED_KEY = 'swap.onboarding.v2.confirmed';

/**
 * One-time post-auth interstitial gate. `seen` flips when the user finishes (or skips) the
 * onboarding slides. Persisted to AsyncStorage (B-10) so a returning user never re-sees it on a
 * cold start. `hydrated` gates the navigator until the persisted flag is read: onboarding shows
 * only when `hydrated && !seen`, so a returning user doesn't flash it while the read resolves.
 * The flag is a non-sensitive boolean → AsyncStorage (not SecureStore) is the right store
 * (license gate). No PII.
 *
 * ⚠️ Флаг привязан к УСТАНОВКЕ, а не к аккаунту — своего ключа у пользователя нет (id известен
 * только после логина, а решение нужно до первого кадра). Поэтому его сбрасывает auth-стор —
 * РОВНО в одном месте: при регистрации нового номера (`is_new_user`). Без этого первый прошедший
 * онбординг человек сжигал его для всех следующих на том же устройстве — новый юзер попадал
 * сразу в ленту и не узнавал ни про баллы, ни про слои (owner заметил на симуляторе 2026-08-06).
 *
 * На ВЫХОДЕ из сессии флаг не трогается (B-92, внешний QA M-03): выход — это не «пришёл новый
 * человек», а чаще всего тот же самый, и сброс здесь гнал его по онбордингу заново при каждом
 * возврате. Новичка ловит `is_new_user` выше — та же защита, но без ложных срабатываний.
 *
 * Онбординг v2 (D-0.29, за `SHOP_FEED`): показ решает сервер (`onboarding_required` из
 * `/users/me`), а не `seen` — иначе существующие после обновления его бы не увидели. Локально
 * остаётся отметка ПО АККАУНТУ (id к этому моменту известен): `v2DoneUserId` — кто прошёл на
 * этой установке, пока сервер не подтвердил. Она закрывает гейт на время между завершением и
 * ответом сервера (POST мог не дойти, а запирать человека заново нельзя) и снимается, как только
 * сервер сказал `onboarding_required = false`: дальше источник правды один — сервер (в частности,
 * сброс `onboarding_version` в базе снова покажет проход). Сам POST уходит через порт
 * `installOnboardingCompleter`: `api/users` сюда не импортируем (стор читают тесты без RN, а
 * API-клиент тянет AppState), мостик ставит `store/onboardingSync` из App.tsx только под флагом.
 */
interface OnboardingState {
  seen: boolean;
  hydrated: boolean;
  /** Прошёл v2 локально, сервер ещё не подтвердил (см. докстринг). `null` — нечего ждать. */
  v2DoneUserId: number | null;
  /** На этой установке сервер хоть раз подтвердил v2: навигатор больше не держит сплэш до
   * ответа профиля (поздний ответ и так поднимет онбординг сам). */
  v2Confirmed: boolean;
  markSeen: () => void;
  /** Забыть, что онбординг видели: следующий вход на этом устройстве покажет его снова. */
  reset: () => void;
  /** Онбординг v2 пройден этим аккаунтом: локальная отметка сразу, сервер — через порт. Сетевая
   * ошибка человека не запирает: отметка остаётся, запрос повторится позже. */
  completeV2: (userId: number | null) => void;
  /** Повторить неподтверждённый POST (зовёт `onboardingSync`, когда профиль перечитан). */
  retryPendingV2: () => void;
  /** Сервер подтвердил (`onboarding_required = false` или ответ POST): отметка снимается. */
  confirmV2: (userId: number) => void;
}

/** Порт записи на сервер. Пока не стоит (флаг выключен, тесты) — завершение живёт только на
 * диске, как прежний `markSeen`. */
let completer: (() => Promise<void>) | null = null;
/** Один POST в полёте: повтор с перечитанного профиля не должен плодить второй. */
let inflight: Promise<void> | null = null;

function persistId(key: string, value: number | null): void {
  if (value == null) void AsyncStorage.removeItem(key).catch(() => undefined);
  else void AsyncStorage.setItem(key, String(value)).catch(() => undefined);
}

function readId(raw: string | null): number | null {
  if (raw == null) return null;
  const n = Number(raw);
  return Number.isInteger(n) ? n : null;
}

export const useOnboarding = create<OnboardingState>((set, get) => ({
  seen: false,
  hydrated: false,
  v2DoneUserId: null,
  v2Confirmed: false,
  markSeen: () => {
    set({ seen: true });
    void AsyncStorage.setItem(KEY, '1');
  },
  reset: () => {
    // hydrated остаётся true: чтение уже состоялось, и обнулять его нельзя — навигатор на
    // !hydrated показывает сплэш, то есть экран моргнул бы на ровном месте.
    // Отметки v2 не трогаем: они привязаны к id аккаунта, у нового номера id свой.
    set({ seen: false });
    void AsyncStorage.removeItem(KEY);
  },
  completeV2: (userId) => {
    get().markSeen(); // страховка офлайна для гейта без ответа сервера — та же, что и раньше
    set({ v2DoneUserId: userId });
    persistId(V2_DONE_KEY, userId);
    if (userId == null) {
      // Профиль так и не ответил (офлайн): id, за кем повторять, нет — один выстрел без ожидания.
      void completer?.().catch(() => undefined);
      return;
    }
    get().retryPendingV2();
  },
  retryPendingV2: () => {
    const pending = get().v2DoneUserId;
    if (pending == null || completer == null || inflight != null) return;
    inflight = completer()
      .then(() => get().confirmV2(pending))
      .catch(() => undefined) // повтор — на следующем чтении профиля (`onboardingSync`)
      .finally(() => {
        inflight = null;
      });
  },
  confirmV2: (userId) => {
    // Пока летел запрос, аккаунт мог смениться: снимаем отметку только у того, за кого ждали.
    if (get().v2DoneUserId !== userId) return;
    set({ v2DoneUserId: null, v2Confirmed: true });
    persistId(V2_DONE_KEY, null);
    void AsyncStorage.setItem(V2_CONFIRMED_KEY, '1').catch(() => undefined);
  },
}));

export function installOnboardingCompleter(fn: (() => Promise<void>) | null): void {
  completer = fn;
}

// Hydrate once at module load.
void Promise.all([
  AsyncStorage.getItem(KEY),
  AsyncStorage.getItem(V2_DONE_KEY),
  AsyncStorage.getItem(V2_CONFIRMED_KEY),
])
  .then(([seen, done, confirmed]) =>
    useOnboarding.setState({
      seen: seen === '1',
      v2DoneUserId: readId(done),
      v2Confirmed: confirmed === '1',
      hydrated: true,
    }),
  )
  .catch(() => useOnboarding.setState({ hydrated: true }));
