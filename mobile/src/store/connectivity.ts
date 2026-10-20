import { AppState } from 'react-native';
import { create } from 'zustand';

/**
 * «Связь есть / связи нет» — выведенное из НАШИХ ЖЕ запросов, а не из системного API.
 *
 * Почему не NetInfo (owner-фидбэк 2026-08-22, «повесить плашку, что нет инета»). Во-первых,
 * `@react-native-community/netinfo` — нативный модуль: он потребовал бы новой сборки и ревью в
 * сторе, а эта правка обязана уехать по `eas update`. Во-вторых — и это важнее — NetInfo отвечает
 * на вопрос «есть ли Wi-Fi», а человеку на экране важен другой: «доходят ли мои запросы».
 * Кафейный captive portal и VPN-чёрная дыра для NetInfo выглядят как честный онлайн, а приложение
 * при этом мертво. Исход собственного запроса — единственный сигнал, который не врёт.
 *
 * Асимметрия показа сознательная: ПОКАЗЫВАЕМ с задержкой, ПРЯЧЕМ мгновенно. Один неудачный
 * запрос в лифте не должен мигать плашкой; зато вернувшаяся связь обязана убрать её сразу, иначе
 * плашка сама становится враньём.
 */

/** Задержка перед показом. Гасится любым успехом, случившимся за это время. */
const SHOW_DELAY_MS = 800;
/** Пробник, пока плашка висит: без него связь может вернуться, а плашка — остаться, потому что
 * на сломанном экране больше некому сходить в сеть. Шаги растут, потолок — минута. */
const PROBE_STEPS_MS = [5_000, 10_000, 20_000, 30_000, 60_000];

interface ConnectivityState {
  /** true = последние запросы не доходят. Единственное, что читает интерфейс. */
  offline: boolean;
  /** Транспорт только что вернулся — плашка доигрывает «Связь вернулась» и уходит. */
  recovered: boolean;
  /** Экран сам говорит про связь своей плашкой («Сегодня», холст `TodayOffline`) — общий чип
   *  «Нет связи» молчит, иначе две плашки и чип наезжает на дату (20.10). Ставит и снимает экран. */
  chipMuted: boolean;
}

export const useConnectivity = create<ConnectivityState>(() => ({
  offline: false,
  recovered: false,
  chipMuted: false,
}));

let showTimer: ReturnType<typeof setTimeout> | null = null;
let probeTimer: ReturnType<typeof setTimeout> | null = null;
let recoveredTimer: ReturnType<typeof setTimeout> | null = null;
let probeStep = 0;
let probing = false;
/** Ставится api-клиентом (`client.ts`), чтобы стор не импортировал его в обратную сторону. */
let probe: (() => Promise<boolean>) | null = null;

export function setConnectivityProbe(fn: (() => Promise<boolean>) | null): void {
  probe = fn;
}

function clearTimer(t: ReturnType<typeof setTimeout> | null): null {
  if (t) clearTimeout(t);
  return null;
}

function scheduleProbe(): void {
  if (probe == null) return;
  probeTimer = clearTimer(probeTimer);
  const delay = PROBE_STEPS_MS[Math.min(probeStep, PROBE_STEPS_MS.length - 1)];
  probeStep += 1;
  probeTimer = setTimeout(runProbe, delay);
}

async function runProbe(): Promise<void> {
  // Один пробник за раз: иначе на мёртвой сети 5-секундный шаг и 15-секундный таймаут наложатся
  // друг на друга и мы начнём долбить сервер стопкой висящих запросов.
  if (probing || probe == null || !useConnectivity.getState().offline) return;
  probing = true;
  try {
    if (await probe()) {
      reportTransport(true);
      return;
    }
  } catch {
    // пробник молчит — он и есть проверка, ошибка тут ожидаема
  } finally {
    probing = false;
  }
  if (useConnectivity.getState().offline) scheduleProbe();
}

/**
 * Единственная точка входа. `ok = true` — мы получили и разобрали ответ (ЛЮБОЙ, включая 500:
 * сервер отвечает, значит канал жив). `ok = false` — запрос не дошёл, оборвался по таймауту или
 * вернул нечто неразбираемое (тот самый captive portal, отдающий HTML вместо JSON).
 */
export function reportTransport(ok: boolean): void {
  const { offline } = useConnectivity.getState();
  if (ok) {
    showTimer = clearTimer(showTimer);
    probeTimer = clearTimer(probeTimer);
    probeStep = 0;
    if (!offline) return;
    // «Связь вернулась» — короткий такт, чтобы уход плашки был замечен, а не просто «мигнуло».
    useConnectivity.setState({ offline: false, recovered: true });
    recoveredTimer = clearTimer(recoveredTimer);
    recoveredTimer = setTimeout(() => useConnectivity.setState({ recovered: false }), 1600);
    return;
  }
  if (offline || showTimer != null) return;
  showTimer = setTimeout(() => {
    showTimer = null;
    useConnectivity.setState({ offline: true, recovered: false });
    probeStep = 0;
    scheduleProbe();
  }, SHOW_DELAY_MS);
}

/** Телефон достали из кармана — самый дешёвый момент проверить связь, не дожидаясь backoff'а. */
AppState.addEventListener('change', (s) => {
  if (s === 'active' && useConnectivity.getState().offline) void runProbe();
});
