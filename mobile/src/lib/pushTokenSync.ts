/**
 * Выключил уведомления в настройках телефона — снимаем ТОКЕН. Согласие не трогаем (D-129, owner
 * 31.08.2026).
 *
 * ⚠️ ЭТОТ ФАЙЛ РАНЬШЕ ОТЗЫВАЛ СОГЛАСИЕ, И ВОЗВРАЩАТЬ ЭТО НЕЛЬЗЯ. Он назывался
 * `pushConsentSync.ts` и по системному переключателю уведомлений дёргал
 * `DELETE /users/me/push-consent`. Тогда это было верно: согласие на доставку было ОТДЕЛЬНОЕ, у
 * него не было своего тумблера в приложении, и системная настройка работала его единственным
 * выключателем — иначе юр-текст, обещавший «выключить можно в любой момент», оставался бы
 * необеспеченным.
 *
 * 31.08 владелец свёл все трансграничные согласия в одно («мне не нравится куча галок… на мой
 * страх и риск»). На этом же согласии теперь держатся нейромодерация фото и примерка. Значит
 * прежний автоотзыв стал прямым вредительством: человек выключает уведомления, а молча теряет
 * возможность публиковать вещи и примерять их. Он даже не узнает, за что — связи между
 * переключателем уведомлений и отказом на загрузке нет никакой.
 *
 * Поэтому здесь остался ровно один эффект — снять токен устройства. Тест
 * `__tests__/pushTokenSync.test.ts` запирает и его, и отсутствие второго: «выключили уведомления
 * → токен снят → согласие НЕ отозвано».
 *
 * ЗАЧЕМ ВООБЩЕ СНИМАТЬ ТОКЕН. Строка живёт на СЕРВЕРЕ и адресуется по `user_id`, а не по
 * состоянию разрешения на телефоне. Пока она там, бэк считает человека достижимым и продолжает
 * слать в Google/Apple: FCM отвечает 200 (токен валиден, приложение стоит), система уведомление
 * молча выбрасывает, в метрике — `push_send:sent`. Ни `UNREGISTERED`, ни `410` не придут, значит
 * и серверная чистка мёртвых токенов не сработает. Плюс это продолжающаяся трансграничная
 * передача ради человека, который уведомления выключил.
 *
 * ЧЕГО ЗДЕСЬ СОЗНАТЕЛЬНО НЕТ: походов в сеть «на всякий случай». `unregisterForPush` без
 * сохранённого токена не делает ни одного запроса — то есть у того, кто уведомления не включал
 * никогда, эта сверка стоит одно чтение AsyncStorage за фореграунд.
 */
import { AppState } from 'react-native';

import { useAuth } from '../store/auth';
import { usePushPrimer } from '../store/push';
import { pushNativeAvailable } from './pushNative';
import { getPushPermission, unregisterForPush, type PushPermission } from './registerForPush';

/**
 * Пора ли снимать токен. Чистая функция — под тестом, потому что каждое условие закрывает свой
 * способ ошибиться:
 * · `supported` — на сборке без нативного модуля разрешение ЧИТАЕТСЯ как `undetermined` всегда
 *   (`getPushPermission` возвращает его при `pushNative === null`). Без этой проверки один запуск
 *   дев-клиента снял бы токен настоящей сборки.
 * · `signedIn` — DELETE требует авторизации; без сессии он получит 401 и токен останется висеть.
 * · `permission !== 'granted'` — включая `undetermined`, а не только `denied`: доставки нет в
 *   обоих случаях.
 *
 * Согласия среди условий НЕТ и быть не должно: сверка про токен, а не про согласие.
 */
export function shouldDropPushToken(input: {
  supported: boolean;
  signedIn: boolean;
  permission: PushPermission;
}): boolean {
  return input.supported && input.signedIn && input.permission !== 'granted';
}

/** Сверка уже в полёте. Слушателей два (старт и каждый фореграунд), и без защёлки один и тот же
 *  DELETE ушёл бы дважды. */
let syncing = false;

export type TokenSyncOutcome = 'dropped' | 'kept' | 'skip';

/**
 * Сверить токен с системными настройками и, если уведомления выключены, снять его.
 *
 * Best-effort целиком: ни одна ошибка отсюда не всплывает в UI. Не вышло сейчас — выйдет на
 * следующем возвращении из фона, а доставку всё это время всё равно гейтит сервер.
 */
export async function syncPushTokenWithOs(): Promise<TokenSyncOutcome> {
  if (syncing) return 'skip';
  // Открыта шторка праймера — человек прямо сейчас уведомления ВКЛЮЧАЕТ, и системный диалог
  // может быть ещё не отвечен. Снимать токен в этот момент значит гоняться с регистрацией,
  // которая случится через секунду.
  if (usePushPrimer.getState().pending) return 'skip';
  const { signedIn } = useAuth.getState();
  if (!pushNativeAvailable || !signedIn) return 'skip';

  syncing = true;
  try {
    const permission = await getPushPermission();
    if (!shouldDropPushToken({ supported: pushNativeAvailable, signedIn, permission })) {
      return 'kept';
    }
    await unregisterForPush();
    return 'dropped';
  } catch {
    return 'skip'; // сеть или 401 — повторим на следующем фореграунде
  } finally {
    syncing = false;
  }
}

let installed = false;

/** Поднять сверку: на старте и при каждом возвращении из фона. Профиль здесь больше не нужен —
 *  решение зависит только от разрешения ОС, а оно читается с устройства и известно сразу. */
export function installPushTokenSync(): void {
  if (installed) return;
  installed = true;
  // Нативной части нет — разрешение читается как `undetermined` всегда, и любая сверка отсюда
  // сняла бы живой токен. Не подписываемся вовсе.
  if (!pushNativeAvailable) return;

  void syncPushTokenWithOs();

  AppState.addEventListener('change', (state) => {
    if (state === 'active') void syncPushTokenWithOs();
  });
}
