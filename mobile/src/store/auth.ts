import * as SecureStore from 'expo-secure-store';
import { AppState } from 'react-native';
import { create } from 'zustand';

import { logout, refreshTokens } from '../api/auth';
import { swipeQueue } from '../api/swipeQueue';
import { isTokenExpiring } from '../lib/jwt';
import { onAppMetricaStoredSession, reportAppMetricaEvent } from '../lib/appMetrica';
import { getMe } from '../api/users';
import {
  ApiClientError,
  setAccessToken,
  setAccountDeletedHandler,
  setAuthExpiredHandler,
  setRefreshHandler,
} from '../api/client';
import type { TokenOut } from '../types/auth';
import { useConsent } from './consent';
import { useEntryConsent } from './entryConsent';
import { clearCachedToday } from '../lib/todayCache';
import { clearStyleTab } from './styleTab';
import { clearStylist } from './stylist';
import { forgetEntryNit } from '../lib/entryNit';

const RT_KEY = 'swap.refresh_token';
// License gate (B-07): THIS_DEVICE_ONLY disables iCloud Keychain sync, so a РФ user's session
// credential never replicates to Apple's servers (no trans-border leak); Android equivalent is
// excluded from auto-backup by the library default.
const RT_OPTS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};

function saveRefresh(rt: string): Promise<void> {
  return SecureStore.setItemAsync(RT_KEY, rt, RT_OPTS);
}
function clearRefresh(): Promise<void> {
  return SecureStore.deleteItemAsync(RT_KEY);
}
function loadRefresh(): Promise<string | null> {
  return SecureStore.getItemAsync(RT_KEY);
}

interface AuthState {
  accessToken: string | null;
  refreshToken: string | null; // in-memory mirror; SecureStore (Keychain/Keystore) is durable
  isNewUser: boolean;
  signedIn: boolean;
  hydrated: boolean; // false until the cold-start session-restore attempt finishes (B-07)
  // B-08: post-login consent gate. Set from TokenOut on login, re-synced from /users/me on every
  // start/reconnect (store/profile), cleared by the ConsentGate on a successful submit.
  consentRequired: boolean;
  setSession: (token: TokenOut) => void;
  signOut: () => void;
  setConsentRequired: (v: boolean) => void;
}

// Dev-only auto-login for the simulator loop: ONLY in dev builds (`__DEV__` is false in
// production) AND only if EXPO_PUBLIC_DEV_TOKEN is set (it isn't in any prod/CI build, and
// EXPO_PUBLIC_* are inlined at build time). No token in source; real auth is Phone/Code.
const devToken = __DEV__ ? (process.env.EXPO_PUBLIC_DEV_TOKEN ?? null) : null;
if (devToken) {
  setAccessToken(devToken);
}

/**
 * ТОЛЬКО ДЛЯ ДЕВА: подержать сплэш N миллисекунд, чтобы его можно было посмотреть на симуляторе.
 *
 * Зачем ручка вообще: при dev-автологине восстанавливать нечего, `hydrated` истинен с первого
 * кадра, и SplashScreen не рендерится НИКОГДА — то есть открывашку нельзя увидеть в деве без
 * правки кода (и её потом легко забыть откатить).
 *
 * Двойная защита от протечки в прод: `__DEV__` (в прод-сборке false) И отсутствие переменной в
 * прод-окружении (перед `eas update` .env подменяется прод-набором, см. releasing.md). Ноль или
 * пусто = ручка выключена, поведение ровно прежнее.
 *
 * Пользоваться: EXPO_PUBLIC_DEV_SPLASH_MS=4000 в mobile/.env + перезапуск Metro с `-c`
 * (EXPO_PUBLIC_* впекаются в бандл на сборке, без сброса кэша значение не подхватится).
 */
const devSplashMs = __DEV__ ? Number(process.env.EXPO_PUBLIC_DEV_SPLASH_MS ?? '') || 0 : 0;
const devSplashHold = devToken != null && devSplashMs > 0;

/**
 * Поколение сессии: растёт на каждом `signOut`. Рефреш, улетевший до выхода и вернувшийся после,
 * сверяет его и свежий токен не сохраняет, а гасит на сервере (перепроверка 26.10, L-a): иначе
 * выход во время рефреша клал на устройство живой токен, и холодный старт молча поднимал сессию.
 * Флаг `signedIn` для этого не годится — на холодном старте он ложен до конца оживления.
 */
let sessionGen = 0;

export const useAuth = create<AuthState>((set, get) => ({
  accessToken: devToken,
  refreshToken: null,
  isNewUser: false,
  signedIn: devToken != null,
  // dev auto-login is already a live session; nothing to restore — если только не держим сплэш
  // намеренно ради осмотра (devSplashHold, только __DEV__).
  hydrated: devToken != null && !devSplashHold,
  consentRequired: false, // dev auto-login bypasses consent; real value comes from TokenOut/users/me
  setSession: (token) => {
    setAccessToken(token.access_token);
    void saveRefresh(token.refresh_token);
    if (token.is_new_user) {
      reportAppMetricaEvent('registration_completed'); // D-165: номер подтверждён, аккаунт новый
    }
    set({
      accessToken: token.access_token,
      refreshToken: token.refresh_token,
      isNewUser: token.is_new_user,
      signedIn: true,
      hydrated: true,
      consentRequired: token.consent_required,
    });
  },
  signOut: () => {
    sessionGen += 1;
    const mirror = get().refreshToken;
    setAccessToken(null);
    // a dead refresh must not survive logout (license + security gate). И сервер его гасит (гейт
    // 26.10, security M-1): копия токена, утёкшая с устройства, больше не оживит сессию. Best
    // effort: без сети выходим всё равно, на устройстве токена уже нет.
    void (async () => {
      const rt = mirror ?? (await loadRefresh().catch(() => null));
      await clearRefresh();
      if (rt) await logout({ refresh_token: rt }).catch(() => undefined);
    })();
    // Флаг онбординга здесь НЕ трогаем (B-92, внешний QA M-03). Раньше выход его стирал, и
    // возврат тем же номером прогонял человека по четырём экранам заново — причём каждый раз, а
    // не только в сценарии лаборатории. Человека, который видит приложение впервые, ловит другая
    // проверка: регистрация нового номера сбрасывает флаг в `setSession` (`is_new_user`), то есть
    // ради чего сброс тут стоял — уже закрыто, а цена была на всех остальных.
    //
    // Остаётся узкий край: существующий аккаунт входит на устройстве, где онбординг прошёл кто-то
    // другой, и не увидит его. Но это не новичок — свой онбординг он видел там, где регистрировался.
    // И галки согласий: они живут в памяти приложения, а не в аккаунте. Без сброса гейт
    // открывался бы следующему уже отмеченным — согласие за него дал бы предыдущий владелец.
    useConsent.getState().reset();
    // Подсказка «Нить: 3 образа по мудборду» на «Сегодня» — чужому аккаунту на этом устройстве не
    // показываем (security 17.11, L-9).
    void forgetEntryNit();
    useEntryConsent.getState().reset();
    // L9: ждущие повторы свайпов — решения ЭТОГО человека; с токеном следующего им не место.
    swipeQueue.clear();
    // 2.0: офлайн-копия «Сегодня» — образ на ЭТОМ человеке; следующему на устройстве её не видеть.
    clearCachedToday();
    // 2.0: мудборд и карта знака ЭТОГО человека — следующему на устройстве их не видеть.
    clearStyleTab();
    // 2.0, волна 4: переписка с Нитью и очередь неотправленного — тоже его.
    clearStylist();
    set({
      accessToken: null,
      refreshToken: null,
      signedIn: false,
      hydrated: true,
      consentRequired: false, // reset so a stale `true` can't trap the next account on the gate
    });
  },
  setConsentRequired: (v) => set({ consentRequired: v }),
}));

/**
 * «Выйти на всех устройствах» (гейт 26.10, security M-1): сервер отзывает все сессии номера, потом
 * выходим здесь. В отличие от `signOut`, ждём ответа: человек нажал это, потому что боится за
 * аккаунт, и молча не дошедший запрос оставил бы чужую сессию живой. false → сеть, сессия цела.
 */
export async function signOutEverywhere(): Promise<boolean> {
  const rt = useAuth.getState().refreshToken ?? (await loadRefresh().catch(() => null));
  if (!rt) {
    useAuth.getState().signOut();
    return true;
  }
  try {
    await logout({ refresh_token: rt, all: true });
  } catch {
    return false;
  }
  useAuth.getState().signOut();
  return true;
}

// A 403 `account_deleted` from any authed call → force the session down (the deleted account can't
// recover). Registered once at module load to avoid a client ↔ store import cycle.
setAccountDeletedHandler(() => useAuth.getState().signOut());

// A 401 that even a refresh can't fix → the session is truly dead → drop to the phone flow, and
// useRealtime tears the WebSocket down (token → null), stopping the reconnect storm.
setAuthExpiredHandler(() => useAuth.getState().signOut());

// B-07 fix (owner-баг 2026-07-19): смерть сессии — ТОЛЬКО дефинитивный отказ бэка на
// /auth/refresh (401 invalid/expired/reuse, 403). Сеть/timeout/5xx — транзиент: refresh-токен
// НЕ стираем, иначе юзер под сломанным VPN разлогинивается навсегда при живом 30-дневном токене.
const isSessionDead = (e: unknown): boolean =>
  e instanceof ApiClientError && (e.status === 401 || e.status === 403);

/**
 * B-07: одиночный полёт рефреша. Параллельные 401 делят ОДИН запрос `/auth/refresh`; на успехе
 * ротированный refresh сохраняется, а новый access возвращается ждущим (они повторяют запрос).
 * null → сессия дефинитивно мертва; транзиентная ошибка летит наверх (client НЕ разлогинит).
 *
 * ⚠️ ЭТО ЕДИНСТВЕННЫЙ ПУТЬ К `/auth/refresh` В ПРИЛОЖЕНИИ. Любой второй вызов `refreshTokens`
 * мимо этой функции — баг, и дорогой (owner-баг 2026-08-24, «начало часто выкидывать на логин»).
 *
 * Как это выглядело. Оживление сессии при холодном старте ходило за токеном САМО, отдельным
 * вызовом. Сплэш при этом отпускает человека в приложение через `SPLASH_MAX_WAIT_MS`, не дождавшись
 * ответа: на медленной сети экраны монтируются без access-токена, ловят 401 и поднимают ВТОРОЙ
 * рефреш — с тем же самым refresh-токеном. Сервер считает повторное предъявление кражей и отзывает
 * ВСЮ семью токенов, включая пару, выданную десятки миллисекунд назад. Живая тридцатидневная
 * сессия превращалась в экран ввода телефона.
 *
 * В логах прода за 22-24 августа это 13 разлогинов на 100 успешных рефрешей: каждый девятый.
 * Медиана разрыва между успешным рефрешем и «кражей» — полсекунды.
 *
 * ⚠️ Одиночный полёт дедупит только ОДНОВРЕМЕННЫЕ вызовы, и этого мало. Запрос, улетевший ДО
 * рефреша, но получивший свой 401 ПОСЛЕ его завершения, видит `inflight === null` и честно
 * поднимает второй рефреш — в прод-логах 2026-08-29 это три открытия из двадцати (B-79). Вторая
 * половина гонки закрыта НЕ здесь, а поколением токена в `api/client.ts`: такой 401 туда просто
 * больше не доходит. Не «усиливайте» дедуп таймаутом — окно там не временное, а логическое.
 */
let inflight: Promise<string | null> | null = null;

/** Пока не `null`, новый рефреш ждёт: приложение вот-вот перезапустится (`holdRefreshForReload`). */
let reloadGate: Promise<void> | null = null;

/**
 * D-188: перезапуск OTA не должен рвать обмен токена. Сервер помечает старый refresh отработанным,
 * едва получив запрос, а новый попадает в хранилище только после ответа. Перезапуск между ними
 * оставляет на устройстве отработанный токен, и следующий запуск предъявляет его как кражу (прод:
 * 30.10, 03.11, 04.11, второй рефреш через секунду после первого).
 *
 * Новые рефреши встают на паузу, начатый дожидается записи, но не дольше `maxWaitMs`: дальше
 * перезапуск важнее, а повтор на сервере прикрывает окно. Возвращает снятие паузы на случай, если
 * перезапуск не состоялся.
 */
export async function holdRefreshForReload(maxWaitMs: number): Promise<() => void> {
  const started = inflight;
  let open: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    open = resolve;
  });
  reloadGate = gate;
  const release = (): void => {
    if (reloadGate === gate) reloadGate = null;
    open();
  };
  if (started != null) {
    let timer: ReturnType<typeof setTimeout> | undefined;
    await Promise.race([
      started.catch(() => null),
      new Promise((resolve) => {
        timer = setTimeout(resolve, maxWaitMs);
      }),
    ]);
    clearTimeout(timer);
  }
  return release;
}

function refreshOnce(): Promise<string | null> {
  inflight ??= (async (): Promise<string | null> => {
    if (reloadGate != null) await reloadGate;
    const gen = sessionGen;
    const rt = useAuth.getState().refreshToken ?? (await loadRefresh());
    if (!rt) return null;
    try {
      const out = await refreshTokens({ refresh_token: rt });
      const late = (): null => {
        void logout({ refresh_token: out.refresh_token }).catch(() => undefined);
        return null;
      };
      if (gen !== sessionGen) return late();
      await saveRefresh(out.refresh_token);
      if (gen !== sessionGen) {
        // Выход пришёлся на запись: `clearRefresh` из `signOut` мог отработать раньше неё.
        await clearRefresh();
        return late();
      }
      setAccessToken(out.access_token);
      useAuth.setState({ accessToken: out.access_token, refreshToken: out.refresh_token });
      return out.access_token;
    } catch (e) {
      if (isSessionDead(e)) {
        await clearRefresh();
        // И зеркало в памяти: `clearRefresh` чистит только SecureStore, а читаем мы СНАЧАЛА
        // зеркало. Без этой строки следующий `refreshOnce` — откуда бы он ни пришёл — снова унёс
        // бы в сеть уже отозванный токен, то есть предъявил бы его второй раз (детектор кражи).
        useAuth.setState({ refreshToken: null });
        return null;
      }
      throw e; // транзиент — наверх; экран покажет сетевую ошибку, сессия живёт
    }
  })().finally(() => {
    inflight = null;
  });
  return inflight;
}

setRefreshHandler(refreshOnce);

/**
 * B-79: «сначала рефреш, потом запросы». Обновляет access, если он протух или протухнет в
 * ближайшую минуту; на живом токене — две проверки и выход, сети не касается.
 *
 * Точка входа одна и та же для трёх мест: возврата приложения из фона (ниже), переподключения
 * сокета (`ws/socket.ts`) и опережающего рефреша в `api()`. Внутри — всё тот же `refreshOnce`,
 * то есть НЕ новый путь оживления сессии, а вход в существующий одиночный полёт: параллельные
 * вызовы делят один запрос `/auth/refresh` (иначе получаем ровно ту кражу, от которой чинились
 * в B-07 и B-08).
 *
 * Возвращает актуальный access (или null, если сессию оживить не удалось). Транзиент глотаем:
 * решение «сессия мертва» принимает только 401-путь клиента, у сокета и у фокуса такой власти нет.
 */
export async function ensureFreshAccess(): Promise<string | null> {
  const { signedIn, accessToken } = useAuth.getState();
  if (!signedIn) return null;
  if (accessToken != null && !isTokenExpiring(accessToken)) return accessToken;
  try {
    return await refreshOnce();
  } catch {
    return null; // сеть/5xx — сессия жива, просто сейчас не достучались
  }
}

/**
 * Возврат в приложение — момент, когда access чаще всего уже мёртв: живёт он тридцать минут
 * (`access_token_ttl_min`), а телефон убирают в карман на часы. Экраны на фокусе перезапрашивают
 * данные пакетом, и без этой строки пакет уходил протухшим токеном: в проде это 45 ответов 401 за
 * сутки восемью всплесками и 6 отбитых WS-рукопожатий (B-79).
 *
 * Слушатель здесь, а не в `App.tsx`: оживление сессии живёт в этом модуле (соседний
 * холодный-стартовый revive ниже), и разносить два его входа по разным файлам — верный способ
 * получить третий.
 */
AppState.addEventListener('change', (state) => {
  if (state === 'active') void ensureFreshAccess();
});

// B-08 fix (owner-баг 2026-07-27, consent-bypass): revive-путь несёт только токены (RefreshOut —
// «login-only facts»), consent_required терялся → после перезапуска гейт согласия пропадал и
// непринявший условия юзер попадал в приложение. Истина у сервера — досинхрон с /users/me.
// Сеть упала → молчим (не блокируем вход); гейт догонит при следующем успешном синке.
function syncConsentFromServer(): void {
  void getMe()
    .then((me) => useAuth.setState({ consentRequired: me.consent_required }))
    .catch(() => undefined);
}

/**
 * Сколько сплэш имеет право держать человека, пока оживает сессия (owner-баг 2026-08-21).
 *
 * `refreshTokens` ходит через `postNoAuth` с таймаутом 15с. На медленном интернете это значило
 * до пятнадцати секунд голого спиннера на розовом фоне — владелец описал это как «открываю,
 * вижу лоадер, закрываю, открываю — грузит норм»: приложение не висло, оно молчало так долго,
 * что его успевали убить. На втором запуске DNS и TLS уже прогреты, и оживление успевает.
 *
 * Полторы секунды с запасом покрывают нормальную сеть (обычный refresh — сотни миллисекунд),
 * а на плохой человек попадает в приложение и видит ленту, а не спиннер.
 */
const SPLASH_MAX_WAIT_MS = 1500;

// Dev-осмотр открывашки: отпускаем сплэш по таймеру. Ни одной строчки в прод-сборке (__DEV__).
if (devSplashHold) {
  setTimeout(() => useAuth.setState({ hydrated: true }), devSplashMs);
}

// Cold-start session restore (B-07): not a dev build → if a refresh token is stored, revive the
// session so a returning user lands straight in the app instead of the phone screen.
if (!devToken) {
  void (async () => {
    const rt = await loadRefresh();
    if (!rt) {
      useAuth.setState({ hydrated: true });
      return;
    }
    // D-165: сохранённая сессия = человек вошёл раньше и документы на экране входа принял.
    // До исхода рефреша: согласие от сети не зависит.
    onAppMetricaStoredSession();

    // Оживление НЕ отменяется по таймауту, а доводится в фоне — и это принципиально.
    // /auth/refresh РОТИРУЕТ refresh-токен: если оборвать запрос после того, как сервер уже
    // выдал новый, старый станет мёртвым, а нового мы не сохраним — и живая тридцатидневная
    // сессия превратится в разлогин. Поэтому ниже мы перестаём ЖДАТЬ, но не перестаём слушать.
    //
    // Идём через `refreshOnce`, а НЕ через собственный `refreshTokens` (owner-баг 2026-08-24).
    // Через полторы секунды сплэш впустит человека в приложение, экраны начнут стучаться в API
    // без токена и поймают 401 — и вот тогда их рефреш обязан переиспользовать ЭТОТ запрос, а не
    // начать свой с тем же токеном. Второй запрос сервер читает как кражу и гасит всю семью.
    const revive = (async () => {
      try {
        const access = await refreshOnce();
        if (access == null) {
          // Дефинитивный отказ — `refreshOnce` уже стёр refresh из хранилища. Личные кэши — как в
          // `signOut`: следующему на устройстве чужой мудборд, знак и «Сегодня» не видеть (гейт
          // tester 21.10, M-13).
          clearCachedToday();
          clearStyleTab();
          clearStylist();
          useAuth.setState({ hydrated: true, signedIn: false, accessToken: null, refreshToken: null });
          return;
        }
        // Токены уже разложены внутри `refreshOnce`; здесь только то, что знает про старт.
        useAuth.setState({ signedIn: true, hydrated: true });
        syncConsentFromServer(); // B-08 fix: гейт согласия обязан пережить перезапуск
      } catch {
        // Транзиент (нет сети / VPN-чёрная дыра / 5xx): сессия жива — входим в приложение без
        // access; первый же 401 поднимет refresh, когда сеть вернётся. Раньше тут стирался
        // refresh-токен и юзера выкидывало на логин навсегда (owner-баг 2026-07-19).
        useAuth.setState({ refreshToken: rt, signedIn: true, hydrated: true });
        syncConsentFromServer(); // сейчас, скорее всего, упадёт (сети нет) — не страшно
      }
    })();

    await Promise.race([
      revive,
      new Promise((resolve) => setTimeout(resolve, SPLASH_MAX_WAIT_MS)),
    ]);

    // Не дождались — впускаем с тем, что есть. Токен на руках, значит сессия по нашим сведениям
    // жива; если сервер решит иначе, первый же 401 отправит на телефонный экран штатным путём.
    if (!useAuth.getState().hydrated) {
      useAuth.setState({ refreshToken: rt, signedIn: true, hydrated: true });
    }
  })();
}
