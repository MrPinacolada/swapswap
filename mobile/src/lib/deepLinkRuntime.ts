/**
 * Диплинки из Telegram-канала: исполнитель (D-175, спек
 * `docs/research/tg-autopost-2026-10-07/README.md` §6.2, §6.4). Решения — в чистом
 * `lib/deepLink.ts`, здесь только ввод-вывод: `Linking`, AsyncStorage, навигатор, сеть.
 *
 * Четыре случая §6.2:
 * 1. Вошла — `swap://look/<id>` сразу открывает `ShopLook {publicId}`.
 * 2. Не вошла (или висит гейт согласия, онбординг, сплэш) — ссылка ложится на диск на 3 дня и
 *    открывается сама, как только человек дойдёт до приложения. В отличие от тапа по пушу,
 *    который до входа просто теряется (`pushRuntime.handleTap`).
 * 3. Android, приложения не было — после регистрации один раз спрашиваем отложенный диплинк
 *    AppMetrica (`appMetrica.requestDeferredDeeplinkOnce`); пришла ссылка — она становится
 *    отложенной ссылкой п. 2 с источником `deferred`.
 * 4. Остальное (iOS, сбой п. 3) — новой (аккаунт моложе суток) один раз на устройстве показываем
 *    последний опубликованный образ (`GET /post-looks/latest`), если он есть.
 *
 * Почему `linking` у `NavigationContainer` не разбирает путь сам: его разбор строит состояние
 * корня без оглядки на гейты — экран образа встал бы поверх согласия или онбординга, а у
 * вышедшей пользовательницы маршрута нет вовсе. Поэтому `getInitialURL` и `subscribe` ведут
 * ссылку сюда, а `config` остаётся описанием тех же двух путей.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { StackActions, type LinkingOptions } from '@react-navigation/native';
import { Linking, Platform } from 'react-native';

import { getLatestPostLook } from '../api/shop';
import { navigationRef } from '../navigation/ref';
import type { RootStackParamList } from '../navigation/types';
import { useAuth } from '../store/auth';
import { useDeepLinkHold } from '../store/deepLinkHold';
import { useFeedMode } from '../store/feedMode';
import { useProfile } from '../store/profile';
import type { PostLookSource } from '../types/shopApi';
import { deferredDeeplinkResult, requestDeferredDeeplinkOnce } from './appMetrica';
import {
  ARRIVAL_DONE_KEY,
  PENDING_LINK_KEY,
  canRouteNow,
  decideArrival,
  deepLinkLookOnTop,
  decodePendingLink,
  encodePendingLink,
  parseDeepLink,
  replayHoldsFullScreen,
  type DeepLink,
  type PendingLink,
  type PendingSource,
} from './deepLink';
import { SHOP_FEED } from './shopFeed';

let pending: PendingLink | null = null;
let arrivalDone = false;
let hydration: Promise<void> | null = null;

function hydrate(): Promise<void> {
  hydration ??= (async () => {
    try {
      const [raw, done] = await Promise.all([
        AsyncStorage.getItem(PENDING_LINK_KEY),
        AsyncStorage.getItem(ARRIVAL_DONE_KEY),
      ]);
      arrivalDone = arrivalDone || done === '1';
      const fromDisk = decodePendingLink(raw, Date.now());
      // Свежая ссылка из этого процесса важнее записи с диска.
      if (pending == null) pending = fromDisk;
      // Протухшая или битая запись: не тащим её до следующего старта.
      if (raw != null && fromDisk == null) await AsyncStorage.removeItem(PENDING_LINK_KEY);
    } catch {
      // Хранилище недоступно: живём памятью этого процесса.
    }
  })();
  return hydration;
}

function savePending(link: DeepLink, source: PendingSource): void {
  const now = Date.now();
  pending = { link, source, savedAt: now };
  void AsyncStorage.setItem(PENDING_LINK_KEY, encodePendingLink(link, source, now)).catch(
    () => undefined,
  );
}

function clearPending(): void {
  pending = null;
  void AsyncStorage.removeItem(PENDING_LINK_KEY).catch(() => undefined);
}

function markArrivalDone(): void {
  if (arrivalDone) return;
  arrivalDone = true;
  void AsyncStorage.setItem(ARRIVAL_DONE_KEY, '1').catch(() => undefined);
}

let lastUrl: { url: string; at: number } | null = null;

/** Ссылка снаружи. Всегда сначала на диск, потом попытка открыть: так у п. 1 и п. 2 один путь. */
function receiveUrl(url: string | null | undefined): void {
  const link = parseDeepLink(url);
  if (!link || !url) return;
  // На части Android холодный старт по ссылке отдаёт её и `getInitialURL`, и событием `url`.
  const now = Date.now();
  if (lastUrl && lastUrl.url === url && now - lastUrl.at < 2000) return;
  lastUrl = { url, at: now };
  savePending(link, 'link');
  scheduleDeepLinkReplay();
}

function gateOpen(): boolean {
  const auth = useAuth.getState();
  const ready = navigationRef.isReady();
  const root = ready ? navigationRef.getRootState() : undefined;
  return canRouteNow({
    navigatorReady: ready,
    signedIn: auth.signedIn,
    hydrated: auth.hydrated,
    consentRequired: auth.consentRequired,
    rootRoute: root?.routes[root.index]?.name,
  });
}

function route(link: DeepLink, source: PostLookSource): void {
  try {
    if (link.kind === 'darom') {
      useFeedMode.getState().setFeedPosition('free');
      navigationRef.navigate('Tabs', { screen: 'Feed' });
      return;
    }
    if (!SHOP_FEED) {
      // Экранов Shop в этой сборке нет (`RootNavigator`): ведём в ленту, а не в никуда.
      navigationRef.navigate('Tabs', { screen: 'Feed' });
      return;
    }
    // push, а не navigate: `ShopLook` из пуша «Новый образ» мог уже лежать в стеке, и navigate
    // вернул бы к нему с подменёнными параметрами вместо нового экрана.
    navigationRef.dispatch(
      StackActions.push('ShopLook', { publicId: link.publicId, source }),
    );
    // Сразу, не дожидаясь смены навигации: проход повтора снимет `replaying` раньше, чем придёт
    // `onStateChange`, и в этот зазор ждущая шторка успела бы лечь поверх. Дальше флаг ведёт
    // `syncDeepLinkLookHold` по фактическому верхнему маршруту.
    useDeepLinkHold.setState({ lookOnTop: true });
  } catch {
    // Навигация из ссылки не должна ронять приложение.
  }
}

function arrivalDecision(): 'skip' | 'wait' | 'run' {
  const auth = useAuth.getState();
  const profile = useProfile.getState();
  return decideArrival({
    deviceDone: arrivalDone,
    hasPending: pending != null,
    isNewUser: auth.signedIn && auth.isNewUser,
    profileLoaded: profile.loaded,
    accountNew: profile.accountNew,
  });
}

async function arrival(): Promise<void> {
  if (arrivalDecision() !== 'run') return;
  // Флаг до сети: два прохода подряд не должны показать образ дважды, а сбой сети не повод
  // спрашивать снова на каждом старте (показ — подарок, а не обязательство).
  markArrivalDone();

  const deferred = parseDeepLink(await (deferredDeeplinkResult() ?? Promise.resolve(null)));
  if (deferred) {
    clearPending(); // ту же ссылку мог положить и обработчик регистрации ниже
    if (gateOpen()) route(deferred, 'deferred');
    else savePending(deferred, 'deferred');
    return;
  }
  if (!SHOP_FEED) return;
  try {
    const look = await getLatestPostLook();
    if (look && gateOpen()) route({ kind: 'look', publicId: look.public_id }, 'latest');
  } catch {
    // 404 (бэк без ручки), сеть: молча, это запасной путь.
  }
}

async function step(): Promise<void> {
  await hydrate();
  const open = gateOpen();
  // Пока проход вот-вот откроет образ, чужие всплывашки «после регистрации» ждут (`fullScreen`).
  if (!replayHoldsFullScreen({ gateOpen: open, hasPending: pending != null, arrival: arrivalDecision() })) {
    return;
  }
  useDeepLinkHold.setState({ replaying: true });
  try {
    await routeOnce();
  } finally {
    useDeepLinkHold.setState({ replaying: false });
  }
}

async function routeOnce(): Promise<void> {
  if (pending) {
    const p = pending;
    clearPending();
    if (p.link.kind === 'look') markArrivalDone(); // образ пришёл точно, догадка п. 4 не нужна
    route(p.link, p.source);
    return;
  }
  await arrival();
}

/** Экран образа из ссылки наверху корневого стека? Из `onStateChange` в App.tsx: ушла с образа
 *  (назад, в товар) — место освобождается и ждущие хосты показываются; вернулась — снова занято. */
export function syncDeepLinkLookHold(): void {
  let onTop = false;
  try {
    if (navigationRef.isReady()) {
      const root = navigationRef.getRootState();
      onTop = deepLinkLookOnTop(root?.routes[root.index]);
    }
  } catch {
    onTop = false;
  }
  if (useDeepLinkHold.getState().lookOnTop !== onTop) useDeepLinkHold.setState({ lookOnTop: onTop });
}

let busy = false;
let again = false;

/** Попробовать открыть отложенную ссылку или запасной образ. Безопасно звать сколько угодно:
 *  App.tsx зовёт на каждую смену навигации (вход, конец онбординга, гейт согласия). */
export function scheduleDeepLinkReplay(): void {
  if (busy) {
    again = true;
    return;
  }
  busy = true;
  void (async () => {
    try {
      do {
        again = false;
        await step();
      } while (again);
    } catch {
      // ничего: следующая смена навигации попробует снова
    } finally {
      busy = false;
    }
  })();
}

/** Для `NavigationContainer linking`: вход ссылок, разбор и гейт — здесь (см. шапку). */
export const deepLinking: LinkingOptions<RootStackParamList> = {
  prefixes: ['swap://'],
  config: {
    screens: {
      ShopLook: 'look/:publicId',
      Tabs: { screens: { Feed: 'darom' } },
    },
  },
  getInitialURL() {
    // Не ждём: промис здесь задержал бы первый кадр навигатора.
    void Linking.getInitialURL()
      .then(receiveUrl)
      .catch(() => undefined);
    return null;
  },
  subscribe() {
    const sub = Linking.addEventListener('url', ({ url }) => receiveUrl(url));
    return () => sub.remove();
  },
};

let installed = false;

/** Из App.tsx, один раз на модульном уровне (как `installPushRuntime`). */
export function installDeepLinks(): void {
  if (installed) return;
  installed = true;
  void hydrate().then(scheduleDeepLinkReplay);

  useAuth.subscribe((s, prev) => {
    // §6.2 п. 3: регистрация нового номера — единственный момент, когда спрашиваем AppMetrica.
    // Ответ кладём отложенной ссылкой: если приложение убьют на онбординге, она переживёт
    // перезапуск и откроется после него.
    if (s.signedIn && s.isNewUser && !(prev.signedIn && prev.isNewUser)) {
      void requestDeferredDeeplinkOnce(Platform.OS).then((url) => {
        const link = parseDeepLink(url);
        if (link) {
          savePending(link, 'deferred');
          scheduleDeepLinkReplay();
        }
      });
    }
    if (s.signedIn !== prev.signedIn || s.consentRequired !== prev.consentRequired) {
      scheduleDeepLinkReplay();
    }
  });
  useProfile.subscribe((s, prev) => {
    if (s.loaded !== prev.loaded || s.accountNew !== prev.accountNew) scheduleDeepLinkReplay();
  });
}
