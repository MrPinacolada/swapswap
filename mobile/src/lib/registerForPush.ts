/**
 * Получение токена устройства и его регистрация на бэке (D-129, релиз 1).
 *
 * ЧТО ЗДЕСЬ ИЗМЕНИЛОСЬ ПО СРАВНЕНИЮ С ПРЕДЫДУЩЕЙ РЕДАКЦИЕЙ. Раньше в этом файле стояла заглушка
 * `const deviceToken: string | null = null; if (!deviceToken) return;` — то есть таблица
 * `device_tokens` в проде была ПУСТА, а весь фанаут на бэке работал вхолостую. Теперь токен
 * берётся по-настоящему.
 *
 * ⚠️ ТОЛЬКО `getDevicePushTokenAsync`, НИКОГДА `getExpoPushTokenAsync`. Второй делает HTTP-запрос
 * С ТЕЛЕФОНА ПОЛЬЗОВАТЕЛЯ на `https://exp.host/--/api/v2/`, и если он не прошёл — токена просто
 * нет, а мы об этом не узнаем (здесь всё завёрнуто в catch по дизайну). В РФ регулярно отключают
 * мобильный интернет с белыми списками, и регистрация токена — ровно тот момент, когда сеть хуже
 * всего. Плюс Expo хранит токены на GCP/США: третий зарубежный процессор поверх двух неизбежных,
 * при том что доставку он нам не даёт (шлём мы напрямую в FCM и APNs). Это блокирующее условие
 * лицензионного вердикта, а не стилистика.
 *
 * ВСЁ BEST-EFFORT. Ни одна ошибка отсюда не имеет права всплыть в UI или остановить флоу: пуш —
 * дублёр, а не единственный канал (WS, серверные счётчики непрочитанного и Telegram-бот работают
 * независимо). Зато каждая ветка возвращает свой исход — иначе «почему у меня не приходит» нечем
 * отвечать, кроме догадок.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Updates from 'expo-updates';
import { Platform } from 'react-native';

import { registerPushToken, unregisterPushToken, type PushPlatform } from '../api/push';
import { ensurePushChannels } from './pushChannels';
import { pushNative } from './pushNative';
import { track } from './telemetry';

/** Последний токен, который мы отдали бэку. Нужен, чтобы (а) не слать одно и то же на каждый
 *  старт, (б) знать, ЧТО отвязывать на выходе: DELETE адресуется значением токена, а после
 *  разлогина взять его из ОС уже нельзя (разрешение осталось, но аккаунта нет). Не секрет —
 *  обычный AsyncStorage, как у pending-телеметрии; SecureStore здесь ничего не защитил бы. */
const LAST_TOKEN_KEY = 'push:last_token';

export type PushPermission = 'granted' | 'denied' | 'undetermined';

/**
 * Исход попытки регистрации. Разделены намеренно: «нет разрешения» — нормальная жизнь, «нет
 * токена» — сломанный Firebase-проект или устройство без GMS, «ошибка» — сеть или бэк.
 * `unsupported` — платформа, на которую мы не шлём (web), ИЛИ сборка без нативного модуля.
 */
export type RegisterOutcome =
  | 'registered'
  | 'unchanged'
  | 'no_permission'
  | 'no_token'
  | 'unsupported'
  | 'error';

/** Платформа регистрации по рантайму. `null` — платформа, на которую мы не шлём (web). */
export function pushPlatform(os: string = Platform.OS): PushPlatform | null {
  if (os === 'ios') return 'ios';
  if (os === 'android') return 'fcm'; // D-129 п.1: RuStore из скоупа исключён
  return null;
}

/**
 * Регистрировать ли токен прямо сейчас. Вынесено отдельной чистой функцией, потому что это
 * единственное место, где решение принимается, и его дешевле держать под тестом, чем разбирать
 * потом по логам живого телефона.
 *
 * Согласия здесь НЕТ намеренно: трансграничное согласие проверяет сервер В МОМЕНТ ОТПРАВКИ
 * (прецедент D-122 — согласие перечитывается перед каждым шагом), а не клиент в момент
 * регистрации. Иначе отозванное согласие оставило бы живой токен, по которому уже уехал бы
 * отложенный пуш.
 */
export function shouldRegister(input: {
  permission: PushPermission;
  platform: PushPlatform | null;
  signedIn: boolean;
}): boolean {
  return input.signedIn && input.platform !== null && input.permission === 'granted';
}

function toPermission(status: { granted: boolean; canAskAgain: boolean }): PushPermission {
  if (status.granted) return 'granted';
  // Android 13+: два отказа — и система больше не показывает диалог. Различать «ещё не спрашивали»
  // и «отказано» обязательно: во втором случае праймер бесполезен, помочь может только переход в
  // системные настройки.
  return status.canAskAgain ? 'undetermined' : 'denied';
}

/** Текущее разрешение ОС. Ничего не спрашивает у человека. */
export async function getPushPermission(): Promise<PushPermission> {
  // Нативной части нет (Expo Go, дев-клиент до релиза пушей) — спрашивать не у кого. «Ещё не
  // спрашивали» здесь честнее, чем «отказано»: отказа не было, есть сборка без модуля.
  if (!pushNative) return 'undetermined';
  try {
    return toPermission(await pushNative.getPermissionsAsync());
  } catch {
    return 'undetermined';
  }
}

/**
 * Показать системный диалог. На Android 13+ это POST_NOTIFICATIONS (на более старых — грант
 * выдаётся сразу), на iOS — UNUserNotificationCenter.
 *
 * ⚠️ Спрашивать можно фактически ОДИН раз: iOS показывает диалог ровно однажды за установку,
 * Android перестаёт после двух отказов. Поэтому вызов идёт только из праймера, который сначала
 * объясняет, зачем.
 *
 * `provisional` НЕ используем: тихая доставка без баннера убивает смысл «не пропусти ответ» при
 * шестичасовом окне на заявку, а от требований Apple 4.5.4 к промо она всё равно не освобождает.
 */
export async function requestPushPermission(): Promise<PushPermission> {
  // Без нативной части системный диалог показать нечем. Возвращаем «ещё не спрашивали» — праймер
  // на это просто ничего не сделает, а его собственный флоу не сломается.
  if (!pushNative) return 'undetermined';
  try {
    return toPermission(
      await pushNative.requestPermissionsAsync({
        ios: { allowAlert: true, allowBadge: true, allowSound: true },
      }),
    );
  } catch {
    return 'undetermined';
  }
}

async function readLastToken(): Promise<string | null> {
  try {
    return await AsyncStorage.getItem(LAST_TOKEN_KEY);
  } catch {
    return null;
  }
}

async function writeLastToken(token: string | null): Promise<void> {
  try {
    if (token) await AsyncStorage.setItem(LAST_TOKEN_KEY, token);
    else await AsyncStorage.removeItem(LAST_TOKEN_KEY);
  } catch {
    // хранилище недоступно — переживём: следующая регистрация просто отправит токен заново
  }
}

/**
 * Взять токен у ОС и отдать бэку.
 *
 * Порядок шагов не случаен: каналы создаются ДО запроса токена, потому что пуш с несуществующим
 * `channelId` уходит в безымянный fallback-канал, и вся категоризация в системных настройках
 * разваливается — а первый пуш вполне может прилететь раньше, чем приложение откроют второй раз.
 *
 * @param opts.force — отправить, даже если токен не менялся (после логина: строка на сервере могла
 *   принадлежать другому аккаунту с этого же телефона).
 */
export async function registerForPush(opts: { force?: boolean } = {}): Promise<RegisterOutcome> {
  try {
    // Нативной части нет — брать токен неоткуда. Проверка стоит ПЕРВОЙ и до разрешения намеренно:
    // иначе `getPushPermission()` вернул бы `undetermined`, мы приняли бы это за «разрешение
    // отозвали» и сняли бы с сервера живой токен настоящей сборки — из-за того, что человек
    // один раз запустил дев-клиент.
    if (!pushNative) return 'unsupported';

    const platform = pushPlatform();
    if (platform === null) return 'unsupported';

    const permission = await getPushPermission();
    if (permission !== 'granted') {
      // Разрешение ОТОЗВАЛИ в системных настройках — а строка на сервере адресуется по
      // `user_id` и живёт независимо от неё. Пока она там, бэк продолжает слать в Google/Apple:
      // FCM отвечает 200 (токен валиден, приложение стоит), Android уведомление молча
      // выбрасывает, в метрике — `push_send:sent`. Ни `UNREGISTERED`, ни `410` не придут,
      // значит и серверная чистка не сработает: токен-зомби навсегда. Плюс это продолжающаяся
      // трансграничная передача для человека, который уведомления выключил.
      await unregisterForPush();
      return 'no_permission';
    }

    await ensurePushChannels();

    const token = await pushNative.getDevicePushTokenAsync();
    // На нативных платформах `data` — строка (FCM registration token / APNs hex). Объект приходит
    // только в web-ветке, которой у нас нет; страхуемся, чтобы в бэк не уехал «[object Object]».
    const value = typeof token?.data === 'string' ? token.data.trim() : '';
    if (!value) return 'no_token';

    if (!opts.force && (await readLastToken()) === value) return 'unchanged';

    // runtimeVersion при политике appVersion равен версии установленной сборки. Берём её, а не
    // expo-constants: модуль уже в бандле (lib/appUpdate), новой зависимости не нужно.
    await registerPushToken(value, platform, Updates.runtimeVersion ?? undefined);
    await writeLastToken(value);
    track('client:push_registered', { platform });
    return 'registered';
  } catch {
    return 'error';
  }
}

/**
 * Отвязать токен от аккаунта. Зовётся на выходе из аккаунта и при снятом разрешении ОС
 * (`pushTokenSync.ts`). Согласие при этом НЕ трогается — оно одно на все трансграничные цели.
 *
 * Запрос уходит ДО того, как сессия умрёт (иначе он получит 401 и строка на сервере переживёт
 * выход) — поэтому вызывающий обязан звать это перед `signOut`, а не после.
 */
export async function unregisterForPush(): Promise<void> {
  try {
    const token = await readLastToken();
    if (!token) return;
    await unregisterPushToken(token);
    await writeLastToken(null);
  } catch {
    // сеть/401 — токен останется на сервере до следующей регистрации с этого устройства, которая
    // его переставит на нового владельца (UNIQUE по токену). Ронять выход из аккаунта нельзя.
  }
}

/**
 * Подписка на ротацию токена. FCM и APNs меняют токен сами — при переустановке, очистке данных,
 * восстановлении из бэкапа. Старый после этого мёртв, и без этой подписки человек тихо перестаёт
 * получать уведомления, а мы продолжаем слать в никуда и жечь квоту провайдера.
 *
 * Внутри слушателя НЕЛЬЗЯ звать `getDevicePushTokenAsync` (он сам дёргает слушателя — бесконечный
 * цикл), поэтому регистрируем пришедшее значение напрямую.
 */
export function installPushTokenListener(): () => void {
  // Подписываться не на что: без нативной части ротации токена не бывает, как и самого токена.
  // Возвращаем рабочую отписку-пустышку, чтобы вызывающий не разбирался, живой у него слушатель
  // или нет.
  if (!pushNative) return () => undefined;
  try {
    const sub = pushNative.addPushTokenListener((token) => {
      const value = typeof token?.data === 'string' ? token.data.trim() : '';
      const platform = pushPlatform();
      if (!value || platform === null) return;
      void (async () => {
        try {
          await registerPushToken(value, platform, Updates.runtimeVersion ?? undefined);
          await writeLastToken(value);
        } catch {
          // ротация токена — редкое событие; следующий холодный старт переотправит его сам
        }
      })();
    });
    return () => sub.remove();
  } catch {
    return () => undefined;
  }
}
