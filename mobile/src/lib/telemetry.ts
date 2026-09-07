/** D-60: клиентская телеметрия → POST /analytics/batch (first-party, никаких внешних SDK — D-34).
 *
 * Паттерн — clientLog.ts (батч + fire-and-forget), но с тремя отличиями (BA-gate):
 * 1) client_event_id на каждом событии + серверный dedup — ретрай не задваивает KPI;
 * 2) launch_id (uuid на cold start) — граница «эпизода приложения»; серверный session_id
 *    ротируется с 30-мин токеном и для этого НЕ годится;
 * 3) client:session_end персистится в AsyncStorage до подтверждённой доставки (эмитится в момент
 *    ухода в фон — самый ненадёжный сетевой момент; единственное событие, кормящее KPI).
 *
 * Что НИКОГДА не трекаем (legal-gate): координаты тапов, свободный текст, содержимое полей/чата,
 * гео. screen/target — только значения из серверных allowlist'ов (незнакомое сервер тихо дропнет).
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { AppState, Platform } from 'react-native';

import { api } from '../api/client';
import { resetFeedSessionSeq } from './feedSignals';
import { mediaCounters, resetMediaCounters } from './mediaErrors';
import { useAuth } from '../store/auth';
import { useFeedMode } from '../store/feedMode';

type Props = Record<string, string | number | boolean>;
interface ClientEvent {
  type: string;
  client_event_id: string;
  props?: Props;
}

const PENDING_KEY = 'telemetry:pending_session_end';
const FLUSH_MS = 10_000;
const MAX_QUEUE = 60;
const MAX_BATCH = 50;

function uuid(): string {
  // id событий/запуска — не секрет, Math.random достаточно (не crypto-контекст).
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

const launchId = uuid();
let episodeStartedAt = Date.now();
let swipesTake = 0;
let swipesSkip = 0;
const screensVisited = new Set<string>();

const queue: ClientEvent[] = [];
let flushTimer: ReturnType<typeof setTimeout> | null = null;

async function post(events: ClientEvent[]): Promise<void> {
  if (!events.length) return;
  await api('/analytics/batch', {
    method: 'POST',
    body: JSON.stringify({ events, launch_id: launchId, platform: Platform.OS }),
  });
}

function flush(): void {
  flushTimer = null;
  // До логина батч гарантированно упрётся в 401 (эндпоинт за JWT) — pre-auth события
  // (Phone/Code-экраны) сознательно выбрасываем, а не копим: они и не нужны (SMS-воронка
  // считается на сервере), а очередь не должна протекать в чужую следующую сессию.
  if (!useAuth.getState().accessToken) {
    queue.length = 0;
    return;
  }
  const events = queue.splice(0, MAX_BATCH);
  post(events).catch(() => undefined); // телеметрия не имеет права шуметь
}

/** Обычное событие: очередь → батч раз в ~10s. Fire-and-forget, потеря при офлайне допустима. */
export function track(type: string, props?: Props): void {
  queue.push({ type, client_event_id: uuid(), ...(props ? { props } : {}) });
  if (queue.length > MAX_QUEUE) queue.splice(0, queue.length - MAX_QUEUE);
  flushTimer ??= setTimeout(flush, FLUSH_MS);
}

/** Счётчики свайпов текущего эпизода — уезжают одним client:session_end при уходе в фон
 * (дешевле по трафику/rate-limit, чем событие на каждый свайп; PM-gate). */
export function countSwipe(dir: 'take' | 'skip'): void {
  if (dir === 'take') swipesTake += 1;
  else swipesSkip += 1;
}

/** Экран из навигации (route.name — совпадает с серверным enum'ом; чужое сервер дропнет). */
export function trackScreen(name: string): void {
  screensVisited.add(name);
  track('client:screen_view', { screen: name });
}

async function sendSessionEnd(): Promise<void> {
  if (!useAuth.getState().accessToken) return; // pre-auth эпизод — не персистим и не шлём
  const event: ClientEvent = {
    type: 'client:session_end',
    client_event_id: uuid(),
    props: {
      swipes_take: swipesTake,
      swipes_skip: swipesSkip,
      feed_mode: useFeedMode.getState().kids ? 'kids' : 'all',
      screens_visited_count: screensVisited.size,
      duration_sec: Math.round((Date.now() - episodeStartedAt) / 1000),
      // Кадры, которые не доехали до экрана. Поток анонимный → это единственный способ узнать
      // МАСШТАБ («один человек или каждый третий»), а не только факт из чьего-то обращения.
      // Про имена ключей — предупреждение в `mediaErrors.mediaCounters`, читать перед правкой.
      ...mediaCounters(),
    },
  };
  // Персист ДО попытки отправки: если сеть/процесс умрут в фоне — доставим на следующем старте
  // (тот же client_event_id → серверный dedup гасит возможный дубль).
  await AsyncStorage.setItem(PENDING_KEY, JSON.stringify(event)).catch(() => undefined);
  try {
    await post([...queue.splice(0, MAX_BATCH - 1), event]);
    await AsyncStorage.removeItem(PENDING_KEY);
  } catch {
    // остаётся в pending — ретрай на следующем cold start / foreground
  }
}

async function retryPending(): Promise<void> {
  if (!useAuth.getState().accessToken) return; // дождёмся сессии — pending переживёт
  const raw = await AsyncStorage.getItem(PENDING_KEY).catch(() => null);
  if (!raw) return;
  try {
    await post([JSON.parse(raw) as ClientEvent]);
    await AsyncStorage.removeItem(PENDING_KEY);
  } catch {
    // ещё раз в следующий раз
  }
}

/** Один раз из App.tsx (рядом с installGlobalErrorReporter). Вешает AppState-границу эпизода. */
export function installTelemetry(): void {
  void retryPending();
  AppState.addEventListener('change', (state) => {
    if (state === 'background') {
      void sendSessionEnd();
    } else if (state === 'active') {
      // Новый эпизод: счётчики per-foreground (owner: «сколько свайпнул до закрытия»).
      episodeStartedAt = Date.now();
      swipesTake = 0;
      swipesSkip = 0;
      screensVisited.clear();
      resetMediaCounters();
      // §12.1: session_seq сигналов ленты живёт на ТЕХ ЖЕ границах, что эпизод D-60 —
      // бакеты усталости обязаны совпадать с сессиями, которыми меряется всё остальное.
      resetFeedSessionSeq();
      void retryPending();
    }
  });
}
