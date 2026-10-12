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
 * собой ни в одну сторону: гард в `flush()` ниже остаётся дословно, а `preQueue` не персистится.
 * В момент появления токена она либо уезжает публичным каналом (вход по коду — иначе экран кода
 * не доедет до сервера и привязка §4 п.6 не сработает), либо выбрасывается (сессия восстановилась
 * из хранилища — `client:app_open` меряет ВХОД, а не каждый холодный старт).
 *
 * Третья очередь — `held`: события авторизованного канала, случившиеся, пока сессия
 * восстанавливается (`authedEventFate` → `wait`). Ждут исхода в памяти: поднялся токен — уезжают
 * со своим заходом и временем, сессии нет — выбрасываются (tester №2, 12.10).
 *
 * Выход из аккаунта рвёт всё, что принадлежит прежнему человеку: новый `launch_id` и заход,
 * пустые очереди, стёртый отложенный `client:session_end` (security L-2, 12.10).
 *
 * Аналитика v2, волна 1 (`docs/research/analytics-v2-2026-10-12`, §3 и §4 п.8): у каждого
 * события авторизованного канала есть `episode_id` — заход, в котором оно СЛУЧИЛОСЬ (штамп в
 * момент постановки в очередь, а не отправки: батч уходит раз в 10 с и легко переживает границу
 * захода), и время устройства `at`. Батч несёт `schema_version: 2`. Человека (`actor_id`) клиент
 * не шлёт и не знает: его считает сервер из JWT. Публичный pre-auth канал не меняется вовсе:
 * строка без человека не должна делить заход с его строками (security-гейт 12.10).
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Updates from 'expo-updates';
import { AppState, Platform } from 'react-native';

import { api, postNoAuth } from '../api/client';
import { EPISODE_ID_RE, EpisodeBoundary, authedEventFate } from './appEpisode';
import type { FeedName } from './feedEvents';
import { resetFeedSessionSeq } from './feedSignals';
import { emptyFeedSwipes, feedSwipeProps } from './funnelEvents';
import { mediaCounters, resetMediaCounters } from './mediaErrors';
import { useAuth } from '../store/auth';
import { useFeedMode } from '../store/feedMode';

type Props = Record<string, string | number | boolean>;
interface ClientEvent {
  type: string;
  client_event_id: string;
  /** Время устройства, ISO. Бакеты сервер считает по своему `created_at`; это поле — порядок
   * действий внутри захода (§7 п.1: «упорядоченный список заходов и действий в них»): все
   * события одного батча приходят на сервер в одну и ту же секунду. */
  at?: string;
  props?: Props;
  /** Заход, в котором событие случилось (§3). Только в авторизованном канале. */
  episode_id?: string;
}

/** Версия формы батча (аналитика v2). Бэк принимает и старую форму — старые бандлы не ломаются. */
const SCHEMA_VERSION = 2;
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

/** Запуск. Новый на холодном старте и на выходе из аккаунта: строки следующего вошедшего не
 * должны делить запуск со строками прежнего (security L-2, 12.10). */
let launchId = uuid();
/** Текущий заход (§3): новый на холодном старте и на каждом возвращении из фона (`beginEpisode`).
 * uuid v4 укладывается в серверный формат `EPISODE_ID_RE`. */
let episodeId = uuid();
/** Был ли уже заход в этом запуске: первый — холодный (`cold: true` у `client:episode_start`). */
let episodeBegun = false;
/** Поколение входа: растёт на каждом выходе из аккаунта. Асинхронная цепочка, начатая при одном
 * человеке, сверяет его после каждого `await` и не шлёт его события под токеном следующего. */
let authGen = 0;
let episodeStartedAt = Date.now();
let swipesTake = 0;
let swipesSkip = 0;
/** Свайпы захода по лентам (аналитика v2, волна 2): `sw_shop`, `sw_kids`, `sw_free`. */
let feedSwipes = emptyFeedSwipes();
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
/** Публичный батч в полёте. Авторизованный ждёт его: сервер связывает pre-auth строки запуска с
 * человеком на ПЕРВОМ авторизованном батче (§4 п.6), и экран кода к этому моменту обязан уже
 * лежать в базе — иначе связывать нечего, а второго шанса у запуска нет. */
let preInflight: Promise<void> | null = null;

/** События авторизованного канала, пока сессия восстанавливается (`authedEventFate` → `wait`).
 * Уже со штампом захода и времени — того, в котором случились. Только память: персист отдал бы их
 * на следующем старте под токен того, кто войдёт тогда. */
const held: ClientEvent[] = [];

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
  if (preInflight) {
    const gen = authGen;
    await preInflight; // экран кода — раньше первого авторизованного батча (см. `preInflight`)
    if (gen !== authGen) return; // пока ждали, человек вышел: его события под чужим токеном не шлём
  }
  await api('/analytics/batch', {
    method: 'POST',
    body: JSON.stringify({
      events,
      launch_id: batchLaunchId,
      // v2 — только когда заход есть у КАЖДОГО события. Единственный батч без него — досылка
      // `client:session_end`, сохранённого бандлом до v2: он едет старой формой, а не v2 с дырой,
      // на которую строгая проверка ответила бы 422, и запись застряла бы в pending навсегда.
      ...(events.every((e) => e.episode_id != null) ? { schema_version: SCHEMA_VERSION } : {}),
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
  // Токен появился, пока копилось, и это НЕ вход по коду (тот досылает хвост сам, в момент входа,
  // `sendPre` из подписки ниже), а восстановление сессии на сплэше. Хвост выбрасываем целиком:
  // `client:app_open` меряет ВХОД (доля дошедших до экрана номера), и вернувшийся с живой сессией
  // в этот ряд попадать не должен — иначе первая ступень воронки входа раздуется всеми стартами.
  if (useAuth.getState().accessToken) {
    preQueue.length = 0;
    return;
  }
  sendPre();
}

/** Отправить накопленную pre-auth очередь публичным каналом, прямо сейчас. */
function sendPre(): void {
  if (preFlushTimer != null) clearTimeout(preFlushTimer);
  preFlushTimer = null;
  const events = preQueue.splice(0, PRE_MAX_BATCH);
  if (!events.length) return;
  const sent: Promise<void> = postNoAuth('/analytics/public-batch', {
    events,
    launch_id: launchId,
    platform: Platform.OS,
  }).then(
    () => undefined,
    () => undefined, // телеметрия не имеет права шуметь
  );
  preInflight = sent;
  void sent.then(() => {
    if (preInflight === sent) preInflight = null;
  });
}

/** Обычное событие: очередь → батч раз в ~10s. Fire-and-forget, потеря при офлайне допустима. */
export function track(type: string, props?: Props): void {
  trackWithId(type, props);
}

/**
 * То же, что `track`, но с известным id события — для события, которое, возможно, придётся
 * отправить ещё раз из СЛЕДУЮЩЕГО запуска (`client:ota_update {shown}`: успешный перезапуск
 * уносит очередь вместе с рантаймом, `OtaReloadHost`). Повтор с тем же id сервер гасит dedup'ом.
 * `clientEventId` не того формата — берётся новый: кривой id из хранилища не должен ронять батч.
 * Возвращает id события.
 */
export function trackWithId(type: string, props?: Props, clientEventId?: string): string {
  const id = clientEventId != null && EPISODE_ID_RE.test(clientEventId) ? clientEventId : uuid();
  const event: ClientEvent = { type, client_event_id: id, ...(props ? { props } : {}) };
  if (!useAuth.getState().accessToken && isPreAuthEvent(type, props)) {
    // До логина событие экранов входа едет публичным каналом. В `queue` оно не попадает даже на
    // время: логин в пределах окна флаша утащил бы его под чужой JWT. Захода и времени у него
    // нет: форма публичного канала прежняя (см. шапку).
    preQueue.push(event);
    if (preQueue.length > PRE_MAX_BATCH) preQueue.splice(0, preQueue.length - PRE_MAX_BATCH);
    preFlushTimer ??= setTimeout(flushPre, FLUSH_MS);
    return id;
  }
  route(event);
  return id;
}

/** Штамп захода `episode` и времени — СЕЙЧАС, в момент события, а не на флаше. */
function stamp(event: ClientEvent, episode: string): ClientEvent {
  return { ...event, at: new Date().toISOString(), episode_id: episode };
}

function sessionFate(): ReturnType<typeof authedEventFate> {
  const auth = useAuth.getState();
  return authedEventFate({
    token: auth.accessToken != null,
    hydrated: auth.hydrated,
    signedIn: auth.signedIn,
  });
}

/** Событие авторизованного канала текущего захода: в очередь, в ожидание сессии или никуда. */
function route(event: ClientEvent): void {
  const fate = sessionFate();
  if (fate === 'send') enqueue(stamp(event, episodeId));
  else if (fate === 'wait') hold(stamp(event, episodeId));
}

/** В авторизованную очередь; событие уже со штампом. */
function enqueue(event: ClientEvent): void {
  queue.push(event);
  if (queue.length > MAX_QUEUE) queue.splice(0, queue.length - MAX_QUEUE);
  flushTimer ??= setTimeout(flush, FLUSH_MS);
}

function hold(event: ClientEvent): void {
  held.push(event);
  if (held.length > MAX_QUEUE) held.splice(0, held.length - MAX_QUEUE);
}

/** Исход восстановления сессии для ждущих событий. Зовётся на каждой смене состояния входа. */
function settleHeld(): void {
  if (!held.length) return;
  const fate = sessionFate();
  if (fate === 'wait') return;
  const waiting = held.splice(0);
  if (fate === 'drop') return; // сессии нет: случившееся без человека к вошедшему потом не едет
  // В голову очереди: случились раньше всего, что встало туда после появления токена.
  queue.unshift(...waiting);
  if (queue.length > MAX_QUEUE) queue.splice(0, queue.length - MAX_QUEUE);
  flushTimer ??= setTimeout(flush, FLUSH_MS);
}

/** Выход из аккаунта: всё, что принадлежит прежнему человеку и ещё не уехало, — выбрасываем.
 * Дослать до сброса токена не выйдет: подписка видит состояние уже без него. */
function forgetSignedOut(): void {
  authGen += 1;
  launchId = uuid();
  queue.length = 0;
  held.length = 0;
  void AsyncStorage.removeItem(PENDING_KEY).catch(() => undefined);
  // Новый заход без `client:episode_start` — см. `beginEpisode`.
  beginEpisode({ announce: false, reset: true });
}

/**
 * Новый заход (§3): свежий `episode_id`. `reset` — обнулить счётчики `client:session_end` и
 * `session_seq` ленты (на холодном старте они и так с нуля). `announce` — поставить в очередь
 * `client:episode_start`; не ставится на смене аккаунта: там заход начался раньше, просто без
 * человека, и связывать его начало с вошедшим вправе только сервер.
 */
function beginEpisode({ announce, reset }: { announce: boolean; reset: boolean }): void {
  episodeId = uuid();
  if (reset) {
    // Счётчики per-foreground (owner: «сколько свайпнул до закрытия»).
    episodeStartedAt = Date.now();
    swipesTake = 0;
    swipesSkip = 0;
    feedSwipes = emptyFeedSwipes();
    screensVisited.clear();
    resetMediaCounters();
    // §12.1: session_seq сигналов ленты живёт на ТЕХ ЖЕ границах, что эпизод D-60 —
    // бакеты усталости обязаны совпадать с сессиями, которыми меряется всё остальное.
    resetFeedSessionSeq();
  }
  if (!announce) return;
  const cold = !episodeBegun;
  episodeBegun = true;
  // До восстановления сессии старт ждёт её в `held` вместе с остальными событиями захода.
  route({ type: 'client:episode_start', client_event_id: uuid(), props: { cold } });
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
 * (дешевле по трафику/rate-limit, чем событие на каждый свайп; PM-gate).
 *
 * Свайп колоды Даром (`FeedScreen`): прежние `swipes_take` / `swipes_skip` и счётчик его ленты.
 * `feed` — `funnelEvents.freeDeckFeed` от позиции. */
export function countSwipe(dir: 'take' | 'skip', feed: FeedName): void {
  if (dir === 'take') swipesTake += 1;
  else swipesSkip += 1;
  feedSwipes[feed] += 1;
}

/** Свайп колоды Shop / Kids (`ShopFeedScreen`, аналитика v2, волна 2): только счётчик ленты.
 * В `swipes_take` / `swipes_skip` не идёт: эти ряды отчётов всегда были рядами Даром, и выкат
 * не должен рывком менять их смысл. Свайпы всех лент — сумма `sw_*`. */
export function countShopSwipe(feed: FeedName): void {
  feedSwipes[feed] += 1;
}

/** Экран из навигации (route.name — совпадает с серверным enum'ом; чужое сервер дропнет). */
export function trackScreen(name: string): void {
  screensVisited.add(name);
  track('client:screen_view', { screen: name });
}

async function sendSessionEnd(): Promise<void> {
  // Собирается синхронно, до первого `await`: заход в штампе — тот, что кончается. Возврат на
  // передний план, пока пишется AsyncStorage, уже начнёт новый, и штамп обязан это пережить.
  const event: ClientEvent = {
    type: 'client:session_end',
    client_event_id: uuid(),
    at: new Date().toISOString(),
    episode_id: episodeId,
    props: {
      swipes_take: swipesTake,
      swipes_skip: swipesSkip,
      // Аналитика v2, волна 2: свайпы захода по каждой ленте, целыми.
      ...feedSwipeProps(feedSwipes),
      feed_mode: useFeedMode.getState().kids ? 'kids' : 'all',
      screens_visited_count: screensVisited.size,
      duration_sec: Math.round((Date.now() - episodeStartedAt) / 1000),
      // Кадры, которые не доехали до экрана. Поток анонимный → это единственный способ узнать
      // МАСШТАБ («один человек или каждый третий»), а не только факт из чьего-то обращения.
      // Про имена ключей — предупреждение в `mediaErrors.mediaCounters`, читать перед правкой.
      ...mediaCounters(),
    },
  };
  if (!useAuth.getState().accessToken) {
    // Сессия ещё восстанавливается — итог ждёт её в памяти, как прочие события захода (персист
    // тут нельзя: досылка на следующем старте ушла бы под токен того, кто войдёт тогда). Сессии
    // нет — pre-auth заход не шлём вовсе.
    if (sessionFate() === 'wait') hold(event);
    return;
  }
  const gen = authGen;
  // Персист ДО попытки отправки: если сеть/процесс умрут в фоне — доставим на следующем старте
  // (тот же client_event_id → серверный dedup гасит возможный дубль). Вместе с событием кладём
  // `launch_id` ТЕКУЩЕГО эпизода: досылка случается уже в другом запуске (P3, §3.4). Заход
  // (`episode_id`) едет внутри самого события.
  const pending: PendingSessionEnd = { launch_id: launchId, event };
  await AsyncStorage.setItem(PENDING_KEY, JSON.stringify(pending)).catch(() => undefined);
  if (gen !== authGen) {
    // Человек вышел, пока писалось: стирание на выходе могло прийти раньше этой записи.
    await AsyncStorage.removeItem(PENDING_KEY).catch(() => undefined);
    return;
  }
  try {
    await post([...queue.splice(0, MAX_BATCH - 1), event]);
    await AsyncStorage.removeItem(PENDING_KEY);
  } catch {
    // остаётся в pending — ретрай на следующем cold start / foreground
  }
}

async function retryPending(): Promise<void> {
  if (!useAuth.getState().accessToken) return; // дождёмся сессии — pending переживёт
  const gen = authGen;
  const raw = await AsyncStorage.getItem(PENDING_KEY).catch(() => null);
  if (!raw || gen !== authGen) return; // вышел, пока читали: запись уже стёрта на выходе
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
  // I2: граница — только настоящий фон; `inactive` → `active` на iOS эпизод не рвёт. Та же
  // граница режет заходы аналитики v2 (`awaySince ??=` в OtaReloadHost решает ту же задачу).
  const boundary = new EpisodeBoundary(AppState.currentState);
  // Холодный старт — первый заход. Процесс, поднятый в фоне, начнёт его на первом выходе на экран.
  if (!boundary.away) beginEpisode({ announce: true, reset: false });
  AppState.addEventListener('change', (state) => {
    const edge = boundary.onChange(state);
    if (edge === 'end') {
      // Заход, кончившийся до восстановления сессии, ждёт её целиком (`held`): и старт, и итог.
      void sendSessionEnd();
    } else if (edge === 'start') {
      beginEpisode({ announce: true, reset: true });
      void retryPending();
    }
  });
  useAuth.subscribe((state, prev) => {
    // Выход из аккаунта посреди захода: дальше заход идёт без человека, а следующий вошедший
    // не должен делить с прежним ни заход, ни запуск, ни очередь (на общем телефоне это склейка
    // двух людей). Новый заход без `client:episode_start` — см. `beginEpisode`.
    if (prev.accessToken != null && state.accessToken == null) forgetSignedOut();
    if (prev.accessToken == null && state.accessToken != null) {
      // Вход по коду (до него вход был выяснен и сессии не было): экраны входа — публичным каналом
      // СЕЙЧАС, раньше первого авторизованного батча, а не выбросом на флаше (tester №3, 12.10).
      // Иначе код, введённый быстрее 10 с, оставлял сервер без экрана кода, и привязка §4 п.6
      // не срабатывала. Восстановление сессии сюда не попадает — см. `flushPre`.
      if (prev.hydrated && !prev.signedIn) sendPre();
      void retryPending(); // итог прошлого запуска ждал сессии — она поднялась
    }
    settleHeld(); // исход восстановления: ждущие события уезжают или выбрасываются
    // Сессии нет (не восстановилась или её не было): отложенный итог прошлого запуска — того, чья
    // сессия кончилась. Следующий вошедший по коду не должен получить его под своим токеном.
    if (sessionFate() === 'drop') void AsyncStorage.removeItem(PENDING_KEY).catch(() => undefined);
  });
}
