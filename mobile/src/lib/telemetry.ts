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
 *
 * P3 (code-fixes.md §3.3, гейт business-analyst FR-A3): до логина работает ВТОРАЯ, отдельная
 * очередь `preQueue` → POST /analytics/public-batch без JWT. Две очереди не сообщаются между
 * собой ни в одну сторону: гард в `flush()` ниже остаётся дословно, а `preQueue` очищается в
 * момент появления токена и не персистится.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Updates from 'expo-updates';
import { AppState, Platform } from 'react-native';

import { api, postNoAuth } from '../api/client';
import { EpisodeBoundary } from './appEpisode';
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
/** Персистируемый `client:session_end`: событие + `launch_id` эпизода, в котором оно родилось.
 * Досылка происходит на СЛЕДУЮЩЕМ холодном старте, где `launchId` уже другой (P3, §3.4). */
interface PendingSessionEnd {
  launch_id: string;
  event: ClientEvent;
}

const PENDING_KEY = 'telemetry:pending_session_end';
const FLUSH_MS = 10_000;
const MAX_QUEUE = 60;
const MAX_BATCH = 50;
/** P3, code-fixes.md §3.2: публичный канал принимает не больше 10 событий в батче (больше - 422).
 * Потолок очереди тот же: на pre-auth пути три экрана, копить больше неоткуда. */
const PRE_MAX_BATCH = 10;

/** Экраны, которые человек видит ДО логина (серверный `CLIENT_PREAUTH_EVENT_ALLOWLIST` - тот же
 * набор, чужое сервер тихо дропнет). Подмножество `CLIENT_SCREENS`, не весь список. */
const PREAUTH_SCREENS = new Set(['Splash', 'Phone', 'Code']);

/** Что вообще разрешено копить до логина (P3, code-fixes.md §3.3). Список закрытый и совпадает с
 * серверным: `client:session_end` сюда не попадает никогда - это единственное событие, кормящее
 * KPI, и публичная ручка для его записи была бы ручкой для подделки KPI. */
function isPreAuthEvent(type: string, props?: Props): boolean {
  if (type === 'client:app_open') return true;
  if (type !== 'client:screen_view') return false;
  const screen = props?.screen;
  return typeof screen === 'string' && PREAUTH_SCREENS.has(screen);
}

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

/** P3, code-fixes.md §3.3: очередь ДО логина. Живёт отдельно от `queue` и уезжает только в
 * публичный канал; в авторизованную очередь не перекладывается никогда и в AsyncStorage не
 * персистится (переживший перезапуск pre-auth хвост - ровно та протечка в чужую сессию, от
 * которой стоит гард в `flush()`). Потери при офлайне допустимы: канал нужен для доли отвала на
 * трёх экранах входа, а не для точного счёта. */
const preQueue: ClientEvent[] = [];
let preFlushTimer: ReturnType<typeof setTimeout> | null = null;

/** D-161: на какой сборке и каком OTA сидит человек. Едет рядом с `platform` в каждом
 * авторизованном батче, бэк пишет в `users` только при смене. В дев-клиенте и Expo Go
 * expo-updates выключен (`runtimeVersion` пуст) — тогда полей нет вовсе. `update_id` только у
 * настоящего OTA: встроенный бандл тоже несёт UUID, но в отчёте он должен читаться как «сборка
 * без OTA». В pre-auth канал версия не едет: там нет юзера, писать её некому. Старый бэк лишние
 * поля молча игнорирует, так что порядок выката бэка и OTA не важен. */
interface BuildFields {
  app_version?: string;
  update_id?: string | null;
  update_created_at?: string | null;
}
let buildFields: BuildFields | null = null;

function readBuild(): BuildFields {
  try {
    const runtime = Updates.runtimeVersion;
    if (!runtime) return {};
    const ota = !Updates.isEmbeddedLaunch;
    return {
      app_version: runtime,
      update_id: ota ? Updates.updateId : null,
      update_created_at: ota ? (Updates.createdAt?.toISOString() ?? null) : null,
    };
  } catch {
    return {}; // телеметрия не имеет права падать на чтении собственной подписи
  }
}

/** `batchLaunchId` переопределяется только для досылки персистированного `client:session_end`:
 * он мог быть записан в ПРОШЛОМ запуске, и штамповать его сегодняшним `launchId` значит смешать
 * два эпизода (P3, code-fixes.md §3.4). */
async function post(events: ClientEvent[], batchLaunchId: string = launchId): Promise<void> {
  if (!events.length) return;
  await api('/analytics/batch', {
    method: 'POST',
    body: JSON.stringify({
      events,
      launch_id: batchLaunchId,
      platform: Platform.OS,
      ...(buildFields ??= readBuild()),
    }),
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

/** P3, code-fixes.md §3.2-3.3: pre-auth батч → POST /analytics/public-batch, БЕЗ JWT (`postNoAuth`,
 * та же обёртка, что у /auth/refresh: без Authorization и без рефреш-ретрая). Идентификация -
 * только `launch_id`, сервер считает из него `session_id`; ни device id, ни IP в строку не идут.
 *
 * Это чистый JS, то есть правка едет `eas update` (OTA) - публикует ВЛАДЕЛЕЦ по
 * docs/operations/releasing.md, не агент. Серверная ручка должна быть на проде РАНЬШЕ бандла:
 * иначе батчи час-другой стучатся в 404 и молча теряются (потери допустимы, но знать про них надо).
 */
function flushPre(): void {
  preFlushTimer = null;
  // Токен появился, пока копилось (обычный случай: восстановление сессии на сплэше). Хвост
  // выбрасываем целиком, а не досылаем: под JWT серверный session_id = sha256(token) приписал бы
  // анонимный эпизод этому аккаунту - на общем телефоне это приписка чужого поведения.
  if (useAuth.getState().accessToken) {
    preQueue.length = 0;
    return;
  }
  const events = preQueue.splice(0, PRE_MAX_BATCH);
  if (!events.length) return;
  postNoAuth('/analytics/public-batch', {
    events,
    launch_id: launchId,
    platform: Platform.OS,
  }).catch(() => undefined); // телеметрия не имеет права шуметь
}

/** Обычное событие: очередь → батч раз в ~10s. Fire-and-forget, потеря при офлайне допустима. */
export function track(type: string, props?: Props): void {
  const event: ClientEvent = { type, client_event_id: uuid(), ...(props ? { props } : {}) };
  if (!useAuth.getState().accessToken) {
    // До логина событие либо едет публичным каналом, либо не едет вовсе. В `queue` оно не
    // попадает даже на время: логин в пределах окна флаша утащил бы его под чужой JWT.
    if (!isPreAuthEvent(type, props)) return;
    preQueue.push(event);
    if (preQueue.length > PRE_MAX_BATCH) preQueue.splice(0, preQueue.length - PRE_MAX_BATCH);
    preFlushTimer ??= setTimeout(flushPre, FLUSH_MS);
    return;
  }
  queue.push(event);
  if (queue.length > MAX_QUEUE) queue.splice(0, queue.length - MAX_QUEUE);
  flushTimer ??= setTimeout(flush, FLUSH_MS);
}

/** Факт запуска эпизода - один раз на холодный старт, из App.tsx рядом с `installTelemetry()`.
 * На холодном старте токена ещё нет, поэтому событие уходит публичным каналом; у вернувшегося
 * пользователя сессия восстановится раньше флаша и событие будет выброшено вместе с очередью.
 * Значит `app_open` меряет ВХОД (доля дошедших до экрана номера), а не DAU - в отчёте это два
 * разных ряда, складывать их нельзя. */
let appOpenSent = false;
export function trackAppOpen(): void {
  if (appOpenSent) return;
  appOpenSent = true;
  track('client:app_open');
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
  // (тот же client_event_id → серверный dedup гасит возможный дубль). Вместе с событием кладём
  // `launch_id` ТЕКУЩЕГО эпизода: досылка случается уже в другом запуске (P3, §3.4).
  const pending: PendingSessionEnd = { launch_id: launchId, event };
  await AsyncStorage.setItem(PENDING_KEY, JSON.stringify(pending)).catch(() => undefined);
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
    const parsed = JSON.parse(raw) as PendingSessionEnd | ClientEvent;
    // Старая запись (APK/бандл до P3) - голое событие без launch_id. Восстановить настоящий уже
    // нечем, штампуем текущим: один смешанный эпизод разово, дальше формат новый.
    const pending: PendingSessionEnd =
      'event' in parsed ? parsed : { launch_id: launchId, event: parsed };
    await post([pending.event], pending.launch_id);
    await AsyncStorage.removeItem(PENDING_KEY);
  } catch {
    // ещё раз в следующий раз
  }
}

/** Один раз из App.tsx (рядом с installGlobalErrorReporter). Вешает AppState-границу эпизода. */
export function installTelemetry(): void {
  void retryPending();
  // I2: граница — только настоящий фон; `inactive` → `active` на iOS эпизод не рвёт.
  const boundary = new EpisodeBoundary();
  AppState.addEventListener('change', (state) => {
    const edge = boundary.onChange(state);
    if (edge === 'end') {
      void sendSessionEnd();
    } else if (edge === 'start') {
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
