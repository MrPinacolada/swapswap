/**
 * Приём пуша: показывать или молчать, что нарисовать, куда вести по тапу (D-129, релиз 1).
 *
 * Монтируется один раз из `App.tsx` рядом с `installTelemetry()` — не хуком и не эффектом экрана:
 * тап по уведомлению может прийти на ХОЛОДНОМ СТАРТЕ, когда ни один экран ещё не смонтирован, и
 * слушатель обязан существовать раньше навигатора.
 *
 * Три правила, каждое со своей причиной:
 *
 * 1. **Форграунд — молчим.** `AppState === 'active'` → уведомление не показываем. У каждого
 *    события релиза 1 уже есть in-app сигнал: тост, счётчик, бейдж (`ws/useRealtime.ts`),
 *    церемонии #37/#13. Пуш поверх них — это второй сигнал об одном и том же в одну секунду.
 *    Исключений нет, включая «Сообщения» (там WS показывает тост и растит счётчик непрочитанного).
 *
 * 2. **Склейка по сделке.** Одна сделка — одна карточка в шторке: более позднее состояние ЗАМЕНЯЕТ
 *    более раннее, а не ложится сверху. Иначе к утру у человека четыре карточки об одной сделке, а
 *    Android 16 включил cooldown и глушит подряд идущие уведомления от одного приложения по
 *    громкости. На сервере за это отвечает `collapse_key`/`apns-collapse-id`, здесь — общий
 *    идентификатор локального показа и снятие карточки, когда человек по ней пришёл.
 *
 * 3. **Текст берётся локально.** Payload обезличен (`{event_type, entity_id}`), человекочитаемое
 *    рисуется из `pushCopy.ts`. Если сервер всё-таки прислал title/body (константы из той же
 *    таблицы), показываем их — переспрашивать нечего, это то же самое.
 *
 * ⚠️ ГРАНИЦА ЛОКАЛЬНОГО РЕНДЕРА — ЖЁСТЧЕ, ЧЕМ КАЖЕТСЯ, И ПРОВЕРЕНА ПО ИСХОДНИКУ SDK.
 * Ветка `render_locally` работает ТОЛЬКО пока JS жив и на переднем плане, то есть практически
 * никогда: в форграунде первое же правило возвращает `suppress`.
 *
 * · Android, фон: `ExpoHandlingDelegate.handleNotification` (expo-notifications 56) зовёт
 *   JS-слушателей ТОЛЬКО при `isAppInForeground()`. В фоне JS не информируется вообще, а
 *   `shouldPresent()` = false, если в data нет `title`/`message` — уведомление молча
 *   выбрасывается.
 * · iOS, фон: `content-available` без `UIBackgroundModes: remote-notification` система
 *   приложению не отдаёт; даже с ним она разбудила бы фоновую задачу expo-task-manager, которой
 *   у нас нет, а не этот обработчик.
 *
 * Практический вывод, который нельзя забывать при правках: при `PUSH_COPY_MODE=data` на бэке
 * человек НЕ УВИДИТ НИ ОДНОГО уведомления ни на одной платформе — доставка идёт, метрика
 * зелёная, шторка пустая. Чтобы уведомление рисовала СИСТЕМА, текст обязан приехать в самом
 * пуше (`PUSH_COPY_MODE=alert`, константы из `services/push_copy.py`, зеркало `pushCopy.ts`).
 * Ветка локального рендера оставлена как безвредный фолбэк, а не как рабочий механизм.
 */
import type { NotificationBehavior } from 'expo-notifications';
import { AppState } from 'react-native';

import { navigationRef } from '../navigation/ref';
import { useAuth } from '../store/auth';
import { useDeals } from '../store/deals';
import { pushCopyFor } from './pushCopy';
import { pushNative } from './pushNative';
import { pushEnvelopeFrom, type PushEnvelope } from './pushPayload';
import { NEW_ACCENT } from './newAccent';
import { routeForPush, type PushRoute } from './pushRouting';
import { installPushTokenListener, registerForPush } from './registerForPush';
import { track } from './telemetry';
import { SHOP_FEED } from './shopFeed';
import { WARDROBE_ENABLED } from './wardrobe';

/** Не показывать (форграунд или мы сами сейчас нарисуем замену). */
const SUPPRESS: NotificationBehavior = {
  shouldShowBanner: false,
  shouldShowList: false,
  shouldPlaySound: false,
  shouldSetBadge: false,
};

/** Показать как есть — текст уже в уведомлении. */
const SHOW: NotificationBehavior = {
  shouldShowBanner: true,
  shouldShowList: true,
  shouldPlaySound: true,
  shouldSetBadge: true,
};

/**
 * Ключ склейки. Все события ОДНОЙ сделки делят одну карточку — это и есть правило §6.3; остальное
 * склеивается по своей сущности (одна вещь — одна карточка о её модерации).
 */
export function collapseKeyFor({ eventType, entityId }: PushEnvelope): string {
  if (eventType.startsWith('deal:')) return `deal:${entityId ?? 0}`;
  const domain = eventType.split(':')[0] ?? 'push';
  return `${domain}:${entityId ?? 0}`;
}

/** Решение о показе — чистое, чтобы правило «в форграунде молчим» можно было проверить тестом. */
export function decidePresentation(input: {
  appState: string;
  hasCopy: boolean;
  known: boolean;
}): 'suppress' | 'show' | 'render_locally' {
  if (input.appState === 'active') return 'suppress';
  if (input.hasCopy) return 'show';
  return input.known ? 'render_locally' : 'show';
}

async function renderLocally(envelope: PushEnvelope): Promise<void> {
  if (!pushNative) return; // без нативной части рисовать нечем и не на чем
  const copy = pushCopyFor(envelope.eventType);
  await pushNative.scheduleNotificationAsync({
    identifier: collapseKeyFor(envelope),
    content: {
      title: copy.title,
      body: copy.body,
      data: { event_type: envelope.eventType, entity_id: envelope.entityId ?? 0 },
    },
    // Немедленно, в свой канал: канал в этом объекте — единственный способ не уронить показ в
    // безымянный fallback (`BaseNotificationBuilder.kt`), а вместе с ним и всю категоризацию.
    trigger: { channelId: copy.channel },
  });
}

/** Снять карточку из шторки — зовём, когда человек по ней пришёл (тап) и она уже отработала. */
async function dismiss(envelope: PushEnvelope): Promise<void> {
  if (!pushNative) return; // карточки нет, потому что её некому было показать
  try {
    await pushNative.dismissNotificationAsync(collapseKeyFor(envelope));
  } catch {
    // карточки уже нет / идентификатор чужой — ровно то, чего мы и хотели
  }
}

/** Дождаться навигатора: тап на холодном старте прилетает раньше, чем смонтирован контейнер. */
function whenNavigatorReady(): Promise<boolean> {
  if (navigationRef.isReady()) return Promise.resolve(true);
  return new Promise((resolve) => {
    let waited = 0;
    const step = 100;
    const timer = setInterval(() => {
      waited += step;
      if (navigationRef.isReady()) {
        clearInterval(timer);
        resolve(true);
      } else if (waited >= 10_000) {
        // Десять секунд — заведомо больше холодного старта даже на слабом телефоне. Дальше ждать
        // бессмысленно: значит навигатор не смонтируется вовсе (краш, гейт согласий, экран входа),
        // и увести человека всё равно некуда.
        clearInterval(timer);
        resolve(false);
      }
    }, step);
  });
}

function applyRoute(route: PushRoute): void {
  switch (route.kind) {
    case 'deals':
      if (NEW_ACCENT) {
        // 2.0: вкладки «Избранное» нет, сделки живут отдельным экраном до выпила Даром.
        navigationRef.navigate('Swaps');
        break;
      }
      // Сегмент выставляем ДО навигации: экран читает его из стора на монтировании.
      useDeals.getState().setFavTab('deals');
      navigationRef.navigate('Tabs', { screen: 'Favorites' });
      break;
    case 'myItems':
      navigationRef.navigate('MyItems');
      break;
    case 'wardrobe':
      navigationRef.navigate('Tabs', { screen: 'Wardrobe' });
      break;
    case 'feedback':
      navigationRef.navigate('Feedback');
      break;
    case 'event':
      navigationRef.navigate('EventDetail', { eventId: route.eventId });
      break;
    case 'shopLook':
      // Отдельный экран образа (владелец 07.10): карточка в колоде вставала через несколько
      // свайпов, и после тапа по пушу образа было не видно.
      navigationRef.navigate('ShopLook');
      break;
    case 'shopProduct':
      // `source` — для `client:product_open`, его шлёт сам экран товара (аналитика v2, волна 2).
      navigationRef.navigate('ShopProduct', {
        id: route.productId,
        source: 'push',
        ...(route.taste ? { outEntry: 'push_taste' as const } : {}),
      });
      break;
    case 'shops':
      navigationRef.navigate('Tabs', { screen: 'Shops' });
      break;
    case 'shopsStyle':
      navigationRef.navigate('Tabs', { screen: 'Shops', params: { style: { seq: Date.now() } } });
      break;
    case 'today':
      navigationRef.navigate('Tabs', { screen: 'Today' });
      break;
    case 'stylist':
      navigationRef.navigate('Stylist', { entry: 'push' });
      break;
    case 'mood':
      navigationRef.navigate('MoodResult');
      break;
    case 'feed':
      // 2.0: ленты Даром нет, домашний экран для незнакомого — «Сегодня».
      navigationRef.navigate('Tabs', { screen: NEW_ACCENT ? 'Today' : 'Feed' });
      break;
  }
}

/**
 * Данные пуша. На iOS `expo-notifications` кладёт в `content.data` только ключ `body` из payload
 * удалённого пуша, а наш APNs-конверт до 07.10 нёс `event_type` на верхнем уровне: `data` был
 * `null`, и тап по любому пушу на iPhone просто открывал приложение. Запасной путь — полный
 * payload из `trigger.payload` (там весь `userInfo`); бэк с 07.10 дублирует конверт и в `body`.
 */
export function pushDataOf(request: { content: { data?: unknown }; trigger?: unknown }): unknown {
  const data = request.content.data;
  if (data != null) return data;
  const trigger = request.trigger as { payload?: unknown } | null | undefined;
  return trigger?.payload ?? null;
}

async function handleTap(data: unknown): Promise<void> {
  const envelope = pushEnvelopeFrom(data);
  if (!envelope) return; // не наш конверт — молча не трогаем навигацию
  track('client:push_opened', { event_type: envelope.eventType });
  void dismiss(envelope);
  if (!(await whenNavigatorReady())) return;
  // До логина вести некуда: табов ещё нет, а `navigate` в несмонтированный навигатор — это
  // предупреждение в консоль и ничего больше. Человек и так попадёт куда надо после входа.
  if (!useAuth.getState().signedIn) return;
  // 2.0: вход ещё идёт — вкладки под ним, уводить туда нельзя; экраны входа сами ловят готовность
  // примерки по сокету и опросу.
  if (NEW_ACCENT && navigationRef.getRootState()?.routes.some((r) => r.name === 'Onboarding2')) return;
  try {
    applyRoute(routeForPush(envelope.eventType, envelope.entityId, {
      wardrobeEnabled: WARDROBE_ENABLED,
      shopEnabled: SHOP_FEED,
      newAccent: NEW_ACCENT,
    }));
  } catch {
    // навигация не должна валить приложение из-за уведомления
  }
}

let installed = false;

/**
 * Поднять приём пушей. Идемпотентно; безопасно там, где нативного модуля нет (Expo Go) — тогда
 * просто ничего не происходит.
 */
export function installPushRuntime(): void {
  if (installed) return;
  installed = true;
  const native = pushNative;
  // Нативной части нет — подписываться не на что, и это не повод падать: приложение обязано
  // работать ровно так же, только без уведомлений. Предупреждение уже написано один раз на
  // загрузке `pushNative`, дублировать его здесь не нужно.
  if (!native) return;
  try {
    // Блокирующее условие лицензионного вердикта: авто-регистрация токена на серверах Expo
    // выключена явно. Она и так спит, пока никто не звал `getExpoPushTokenAsync` (мы не зовём и не
    // будем), но состояние персистится нативно и переживает переустановку кода — гасим руками,
    // чтобы включить её можно было только осознанной правкой этой строки.
    void native.setAutoServerRegistrationEnabledAsync(false).catch(() => undefined);

    native.setNotificationHandler({
      handleNotification: async (notification) => {
        try {
          const content = notification.request.content;
          const envelope = pushEnvelopeFrom(pushDataOf(notification.request));
          const decision = decidePresentation({
            appState: AppState.currentState,
            hasCopy: Boolean(content.title ?? content.body),
            known: envelope !== null,
          });
          if (decision === 'render_locally' && envelope) {
            void renderLocally(envelope).catch(() => undefined);
            return SUPPRESS;
          }
          return decision === 'suppress' ? SUPPRESS : SHOW;
        } catch {
          return SHOW; // сомневаешься — покажи: молчание дороже лишнего уведомления
        }
      },
    });

    native.addNotificationResponseReceivedListener((response) => {
      void handleTap(pushDataOf(response.notification.request));
    });

    // Холодный старт: приложение подняли ТАПОМ по уведомлению. Ответ забираем синхронно и сразу
    // чистим — иначе он переживёт обработку и уведёт человека повторно при следующем монтировании.
    const last = native.getLastNotificationResponse();
    if (last) {
      native.clearLastNotificationResponse();
      void handleTap(pushDataOf(last.notification.request));
    }

    installPushTokenListener();

    // Перерегистрация при входе. Подписка, а не вызов из `store/auth`: тот импорт завёл бы цикл
    // (auth → registerForPush → telemetry → auth), а цикл в Metro — это не абстрактная опасность,
    // а `undefined` вместо функции на старте.
    //
    // `force`, потому что на общем телефоне строка с этим токеном могла принадлежать предыдущему
    // владельцу: без принудительной отправки токен не изменился бы, мы бы промолчали, и человек
    // получал бы уведомления о ЧУЖИХ сделках, пока сервер не узнает правду.
    let wasSignedIn = useAuth.getState().signedIn;
    if (wasSignedIn) void registerForPush();
    useAuth.subscribe((state) => {
      const signedIn = state.signedIn;
      if (signedIn && !wasSignedIn) void registerForPush({ force: true });
      wasSignedIn = signedIn;
    });
  } catch {
    // нативного модуля нет — приложение обязано работать ровно так же, только без пушей
  }
}
