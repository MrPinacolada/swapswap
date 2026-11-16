/**
 * Яндекс.AppMetrica: атрибуция установок из рекламы в Директе и VK (D-165, дополняет D-34).
 *
 * ⚠️ Пакет `@appmetrica/react-native-analytics` при ИМПОРТЕ зовёт
 * `TurboModuleRegistry.getEnforcing('AppMetrica')`. Нативная часть есть только со сборки 0.1.4,
 * а OTA-бандл один на все линии (0.1.3 / 0.1.1 / 0.1.0): статический импорт уронил бы их на
 * старте. Поэтому наличие модуля спрашиваем `TurboModuleRegistry.get` (он отдаёт null, а не
 * бросает), а сам пакет грузим ТОЛЬКО здесь и ТОЛЬКО через `require` внутри функции. Тот же приём,
 * что у карт (`maps.ts`).
 *
 * Что уходит в AppMetrica и когда, записано в политике ПД (п. 3.14). Отсюда правила:
 * - активация только после согласия (`grantAppMetricaConsent`), дальше при каждом запуске;
 * - геолокация, отчёты о сбоях и учёт покупок выключены флагами (а модули ещё и вырезаны
 *   сборкой: `plugins/withAppMetricaAndroidModules.js`, патч podspec);
 * - `setUserProfileID`, профили, revenue и ecommerce не вызываются НИКОГДА: телефон, имя и наш id
 *   пользователя в AppMetrica не уходят;
 * - события только из закрытого списка `AppMetricaEvent` и без параметров.
 *
 * Ключ клиентский (он всё равно зашит в приложение), поэтому, как ключ MapKit, лежит в `env`
 * профилей `eas.json` и в экспорте OTA (`docs/operations/releasing.md`). В дев-`.env` его нет:
 * дев-запуски не должны писать в боевую статистику. Выключатель без сборки: OTA без ключа.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { TurboModuleRegistry } from 'react-native';

export const APPMETRICA_API_KEY = process.env.EXPO_PUBLIC_APPMETRICA_API_KEY ?? '';

// `AppMetrica` — имя TurboModule в ядре (spec `NativeAppMetrica`), не имя npm-пакета. В try: модуль
// импортирует стор авторизации, а значит, грузится в любом окружении, в том числе без реестра.
function nativeAvailable(): boolean {
  try {
    return TurboModuleRegistry.get('AppMetrica') != null;
  } catch {
    return false;
  }
}
const NATIVE_AVAILABLE = nativeAvailable();

/** Есть ключ и нативная часть. Всё остальное в модуле без этого не делает ничего. */
export const APPMETRICA_ENABLED = APPMETRICA_API_KEY.length > 0 && NATIVE_AVAILABLE;

/** Закрытый список: новое событие = правка политики ПД (п. 3.14) и этого типа вместе. */
export type AppMetricaEvent =
  | 'registration_completed'
  | 'shop_out'
  // SPEC-0-1, 1.6: активация и оплата — чтобы трекеры видели не только регистрацию.
  | 'first_ask'
  | 'access_paid';

/** Согласие дано на этом устройстве: дальше SDK включается на каждом холодном старте. */
export const APPMETRICA_CONSENT_KEY = 'swap.appmetrica.consent';

type Sdk = {
  activate(config: Record<string, unknown>): void;
  reportEvent(name: string): void;
};

let sdk: Sdk | null = null;

function activate(firstActivationAsUpdate: boolean): void {
  if (sdk || !APPMETRICA_ENABLED) return;
  try {
    // Имя пакета обязано остаться строковым литералом: по нему матчится `jest.mock` в тестах.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const mod = require('@appmetrica/react-native-analytics').default as Sdk;
    mod.activate({
      apiKey: APPMETRICA_API_KEY,
      // Имеет силу только при самой первой активации на устройстве, дальше SDK его не читает.
      firstActivationAsUpdate,
      // Android: рекламный идентификатор Google нужен для атрибуции. На iOS модуля AdSupport в
      // сборке нет, IDFA не собирается, атрибуция идёт через SKAdNetwork.
      advIdentifiersTracking: true,
      locationTracking: false, // на iOS по умолчанию true и взял бы наше разрешение на гео
      crashReporting: false,
      nativeCrashReporting: false,
      revenueAutoTrackingEnabled: false,
      appOpenTrackingEnabled: false,
      logs: __DEV__, // в дев-сборке SDK пишет в системный лог активацию и события — так её проверяют
    });
    sdk = mod;
  } catch {
    // Модуль есть, но активация упала (битый ключ и т. п.): тихо живём без атрибуции.
    sdk = null;
  }
}

function rememberConsent(): void {
  void AsyncStorage.setItem(APPMETRICA_CONSENT_KEY, '1').catch(() => undefined);
}

/** Холодный старт: согласие на этом устройстве уже было — включаем сразу. */
export async function startAppMetricaOnLaunch(): Promise<void> {
  if (!APPMETRICA_ENABLED) return;
  try {
    if ((await AsyncStorage.getItem(APPMETRICA_CONSENT_KEY)) === '1') activate(false);
  } catch {
    // Хранилище недоступно: без флага ждём следующей точки согласия.
  }
}

/**
 * Точка согласия (D-165, владелец 2026-09-29): человек нажал «Получить код», приняв документы,
 * ссылки на которые стоят под кнопкой. С этого момента установка видна рекламе.
 */
export function grantAppMetricaConsent(): void {
  if (!APPMETRICA_ENABLED) return;
  rememberConsent();
  activate(false);
}

/**
 * Холодный старт с сохранённой сессией: человек вошёл раньше и документы на экране входа уже
 * принял. Первую активацию SDK у такого человека считаем ОБНОВЛЕНИЕМ, иначе каждый старый
 * пользователь, обновившийся до 0.1.4, записался бы рекламе как новая установка. Если SDK на
 * устройстве уже включался, флаг ни на что не влияет.
 */
export function onAppMetricaStoredSession(): void {
  if (!APPMETRICA_ENABLED) return;
  rememberConsent();
  activate(true);
}

/** Сколько ждём ответа SDK про отложенный диплинк. Install referrer Google Play отвечает за
 *  доли секунды; дольше — значит не ответит, и экран не должен ждать его вечно. */
export const DEFERRED_DEEPLINK_TIMEOUT_MS = 8000;

let deferredPromise: Promise<string | null> | null = null;

type DeferredSdk = Sdk & {
  requestDeferredDeeplink?: (listener: {
    onSuccess: (deeplink: string) => void;
    onFailure: (error: string, referrer?: string) => void;
  }) => void;
};

/**
 * Отложенный диплинк AppMetrica (D-175, спек tg-autopost §6.2 п. 3): ссылка, с которой человек
 * пришёл в Google Play (трекер с `deeplink=swap://look/<id>`), отдаётся приложению после установки.
 *
 * Зовём ОДИН раз за процесс, сразу после регистрации нового номера (`store/auth.setSession`):
 * SDK отдаёт ссылку только на первом запуске после установки (`NOT_A_FIRST_LAUNCH` дальше), а
 * регистрация как раз в нём. Только Android: на iOS у AppMetrica этого нет. Без нативной части
 * (линии до 0.1.4), без ключа или до активации SDK ничего не грузит и сразу отвечает `null`.
 * Никаких данных отсюда в AppMetrica не уходит: это чтение install referrer, не событие.
 */
export function requestDeferredDeeplinkOnce(os: string): Promise<string | null> {
  if (deferredPromise) return deferredPromise;
  const mod = sdk as DeferredSdk | null;
  if (!mod || os !== 'android' || typeof mod.requestDeferredDeeplink !== 'function') {
    deferredPromise = Promise.resolve(null);
    return deferredPromise;
  }
  deferredPromise = new Promise<string | null>((resolve) => {
    let settled = false;
    const done = (v: string | null) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(v);
    };
    const timer = setTimeout(() => done(null), DEFERRED_DEEPLINK_TIMEOUT_MS);
    try {
      mod.requestDeferredDeeplink!({
        onSuccess: (deeplink) => done(typeof deeplink === 'string' ? deeplink : null),
        onFailure: () => done(null),
      });
    } catch {
      done(null);
    }
  });
  return deferredPromise;
}

/** Результат запроса из этого процесса или `null`, если его не было (не регистрация). */
export function deferredDeeplinkResult(): Promise<string | null> | null {
  return deferredPromise;
}

const ONCE_KEY = 'swap.appmetrica.once.';

/** Событие, которое на этом устройстве уходит один раз (`first_ask`). Отметка ставится только
 *  когда SDK активен: до согласия событие не теряется навсегда. */
export function reportAppMetricaOnce(event: AppMetricaEvent): void {
  if (!sdk) return;
  void AsyncStorage.getItem(ONCE_KEY + event)
    .then((seen) => {
      if (seen) return;
      reportAppMetricaEvent(event);
      return AsyncStorage.setItem(ONCE_KEY + event, '1');
    })
    .catch(() => undefined);
}

/** Событие из закрытого списка. До активации ничего не копим: такие события просто теряются. */
export function reportAppMetricaEvent(event: AppMetricaEvent): void {
  if (!sdk) return;
  try {
    sdk.reportEvent(event);
  } catch {
    // Атрибуция не стоит падения экрана.
  }
}
