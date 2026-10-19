import { DefaultTheme, NavigationContainer } from '@react-navigation/native';
import {
  GolosText_400Regular,
  GolosText_500Medium,
  GolosText_600SemiBold,
  GolosText_700Bold,
} from '@expo-google-fonts/golos-text';
import { Unbounded_800ExtraBold, useFonts } from '@expo-google-fonts/unbounded';
import { BottomSheetModalProvider } from '@gorhom/bottom-sheet';
import { StatusBar } from 'expo-status-bar';
import { View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { TransBorderConsentHost } from './src/components/consent/TransBorderConsentHost';
import { PHOSPHOR_FONT } from './src/lib/phosphor';
import { EventAnnouncementHost } from './src/components/events/EventAnnouncementHost';
import { ItemSentHost } from './src/components/moment/ItemSentHost';
import { PushPrimerHost } from './src/components/push/PushPrimerHost';
import { ReferralConfirmHost } from './src/components/referral/ReferralConfirmHost';
import { DailyLookHost } from './src/components/wardrobe/DailyLookHost';
import { DailyLookPromoHost } from './src/components/wardrobe/DailyLookPromoHost';
import { SignatureMomentHost } from './src/components/moment/SignatureMomentHost';
import { OtaReloadHost } from './src/components/update/OtaReloadHost';
import { UpdateWallHost } from './src/components/update/UpdateWallHost';
import { AnchoredMenu } from './src/components/ui/AnchoredMenu';
import { AppDialog } from './src/components/ui/AppDialog';
import { AppToast } from './src/components/ui/AppToast';
import { OfflineChip } from './src/components/ui/OfflineChip';
import { ErrorBoundary } from './src/components/ui/ErrorBoundary';
import { installGlobalErrorReporter } from './src/lib/clientLog';
import { installPushTokenSync } from './src/lib/pushTokenSync';
import { installPushRuntime } from './src/lib/pushRuntime';
import { installFeedPositionSync } from './src/store/feedModeSync';
import { installOnboardingSync } from './src/store/onboardingSync';
import { installTelemetry, trackAppOpen, trackScreen } from './src/lib/telemetry';
import {
  AutumnLeavesOverlay,
  leafGestureMove,
  leafGestureStart,
} from './src/components/delight/AutumnLeaves';
import { navigationRef } from './src/navigation/ref';
import { NEW_ACCENT } from './src/lib/newAccent';
import { RootNavigator } from './src/navigation/RootNavigator';
import { color } from './src/theme';
import { initYandexMaps } from './src/lib/maps';
import { startAppMetricaOnLaunch } from './src/lib/appMetrica';
import {
  deepLinking,
  installDeepLinks,
  scheduleDeepLinkReplay,
  syncDeepLinkLookHold,
} from './src/lib/deepLinkRuntime';

// B-55: initialise the Yandex MapKit SDK once at startup, from the env key. No-op (safe) when the
// key is unset — e.g. Expo Go, where the native module is absent — so the rest of the app is
// unaffected until a dev-client/EAS build ships the key (EXPO_PUBLIC_YANDEX_MAPKIT_KEY).
initYandexMaps();

// D-165: AppMetrica (атрибуция рекламы). Включается только там, где согласие уже дано на этом
// устройстве; первое включение — на «Получить код» (PhoneScreen). Без ключа или без нативной
// части (линии до 0.1.4) ничего не делает.
void startAppMetricaOnLaunch();

// React Navigation's DefaultTheme background is near-white (rgb 242,242,242); our bg is pink. Theme
// the container to our bg so nothing white peeks through where a screen doesn't cover.
const navTheme = {
  ...DefaultTheme,
  colors: { ...DefaultTheme.colors, background: color.bg },
};

// NOTE (B-23): the Android system nav bar is hidden via the `expo-navigation-bar` config plugin
// (`{ hidden: true }` in app.json), NOT at runtime. That sets an app-theme style applied only in a
// real build — Expo Go ignores it, so dev keeps its normal bar with no white strip. Edge-to-edge is
// mandatory in SDK 56, so the freed area is painted by the app (no strip) once built.
// D-64 perf: preconnect к фото-хосту на холодном старте — TLS-рукопожатие (на VPN-пути через
// релей это 200–400мс) происходит параллельно загрузке ленты, а не перед первой картинкой.
// HEAD на корень: тело не качаем, соединение в пуле остаётся тёплым. Пусто в dev — no-op.
const mediaOrigin = process.env.EXPO_PUBLIC_MEDIA_ORIGIN;
if (mediaOrigin) void fetch(mediaOrigin, { method: 'HEAD' }).catch(() => undefined);

// Bug #1: фатальные JS-ошибки улетают на бэк (POST /client-logs) — прод-APK иначе нем.
installGlobalErrorReporter();
// D-60: клиентская телеметрия — AppState-граница эпизода (client:session_end) + ретрай pending.
installTelemetry();
// P3 (code-fixes.md §3.3): факт запуска. Один раз на холодный старт и до логина, поэтому уезжает
// публичным каналом /analytics/public-batch - им меряется отвал «поставила, открыла, номер не
// ввела», который сегодня не измеряется ничем. За DAU это событие не считать: у вернувшегося
// пользователя сессия восстанавливается раньше флаша, и оно выбрасывается вместе с pre-auth
// очередью (см. telemetry.ts).
trackAppOpen();
// D-129: приём пушей — обработчик показа (в форграунде молчим), маршрутизация тапа, холодный
// старт по тапу, ротация токена. На модульном уровне, а НЕ хуком: тап поднимает приложение с нуля,
// и слушатель обязан существовать раньше первого смонтированного экрана.
installPushRuntime();
// D-129: выключили уведомления в настройках телефона — снимаем токен с сервера, иначе бэк считает
// человека достижимым и продолжает слать в Google/Apple в никуда (FCM отвечает 200, система пуш
// выбрасывает, метрика зелёная). СОГЛАСИЕ при этом не трогаем: после объединения галок (владелец,
// 31.08) на нём держатся ещё модерация фото и примерка, и молчаливый отзыв отнял бы у человека
// публикацию вещей за выключенный тумблер уведомлений.
installPushTokenSync();
// D-0.36 (SWAP Shop): серверная позиция ленты ⇄ стор `feedMode`. Под флагом `SHOP_FEED`; без
// него функция выходит сразу и стор живёт диском, как раньше.
installFeedPositionSync();
// D-0.29 (онбординг v2): `POST /users/me/onboarding/complete` и его повтор после сетевой ошибки.
// Под флагом `SHOP_FEED`; без него порт не ставится, завершение живёт на диске, как раньше.
installOnboardingSync();
// D-175: ссылки из Telegram-канала (`swap://look/<id>`, `swap://darom`), отложенная ссылка до
// входа и запасной показ образа новой (tg-autopost §6.2). На модульном уровне по той же причине,
// что и пуши: ссылка поднимает приложение с нуля раньше любого экрана.
installDeepLinks();

// D-60: screen_view по фактической смене роута (дедуп подряд идущих одинаковых имён — onStateChange
// стреляет и на параметры). Имена — из RootNavigator/TabNavigator, зеркалятся серверным enum'ом.
let lastTrackedRoute: string | undefined;
function onNavStateChange(): void {
  // Вход, конец онбординга, снятый гейт согласия — всё это смена навигации: ждущая ссылка
  // открывается здесь (дешёво: без ссылки и с поднятым флагом это пара сравнений).
  scheduleDeepLinkReplay();
  // Образ из ссылки наверху держит место полноэкранных хостов (D-175); ушла с него — отпускаем.
  syncDeepLinkLookHold();
  const name = navigationRef.getCurrentRoute()?.name;
  if (!name || name === lastTrackedRoute) return;
  lastTrackedRoute = name;
  trackScreen(name);
}

export default function App() {
  const [fontsLoaded, fontError] = useFonts({
    Unbounded_800ExtraBold,
    GolosText_400Regular,
    GolosText_500Medium,
    GolosText_600SemiBold,
    GolosText_700Bold,
    // Иконки таб-бара (Phosphor, сабсет 22 КБ): вместе с текстовыми, чтобы бар не мигал квадратами.
    Phosphor: PHOSPHOR_FONT,
  });

  // Не удалось загрузить какой-то шрифт: идём дальше на системном фолбэке (иконки покажут
  // квадраты, текст останется), а не держим пустой экран навсегда. До 2026-09-14 ошибка
  // молча оставляла приложение на этой заглушке.
  if (!fontsLoaded && !fontError) {
    return <View style={{ flex: 1, backgroundColor: color.bg }} />;
  }

  return (
    <GestureHandlerRootView
      style={{ flex: 1 }}
      // Сезонный листопад (owner 2026-08-27): живёт один день — 1 сентября, каждый второй
      // жест. Предок ВИДИТ каждый touch, не отбирая его у детей — RN доставляет события и
      // сюда. Start = всплеск, move = «кисточка». Вне сезона оба вызова — пара сравнений.
      onTouchStart={(e) => leafGestureStart(e.nativeEvent.pageX, e.nativeEvent.pageY)}
      onTouchMove={(e) => leafGestureMove(e.nativeEvent.pageX, e.nativeEvent.pageY)}
    >
      {/* QS-L18 (B-65): catch any uncaught render throw so it can't blank the whole app. */}
      <ErrorBoundary>
        <SafeAreaProvider>
          <BottomSheetModalProvider>
            <NavigationContainer
              ref={navigationRef}
              theme={navTheme}
              linking={deepLinking}
              onReady={scheduleDeepLinkReplay}
              onStateChange={onNavStateChange}
            >
              <RootNavigator />
              {/* #37/#13 signature ceremony — sibling of the navigator so its native <Modal> floats
                  above the tab bar and any bottom sheet; navigates via navigationRef. */}
              <SignatureMomentHost />
              {/* D-49: first-time offline-swap announcement overlay — separate from the ceremony host
                  (ux-gate), same sibling mount so its <Modal> floats above the tabs. */}
              <EventAnnouncementHost />
              {/* Благодарность за отданную вещь — сосед церемонии, а не её третий вид: та
                  заведена под два пика воронки и по мандату ux-гейта видами не обрастает. */}
              <ItemSentHost />

              {/* D-120: «собрали образ на сегодня». Сосед церемонии, не её вид: бумага вместо
                  заливки, картинка вместо Lottie, `arrive` вместо `moment`. */}
              {/* 2.0: образ дня живёт на «Сегодня» (§5.1) — старые анонсы не всплывают. */}
              {NEW_ACCENT ? null : <DailyLookHost />}
              {/* D-125: анонс образа дня тем, у кого гардероба нет. Пустая версия сцены D-120 —
                  тот же графит и та же плита, но вместо чужого образа лекало с выносками «верх ·
                  низ · обувь». Один раз за жизнь аккаунта, момент решает store/dailyLookPromo. */}
              {NEW_ACCENT ? null : <DailyLookPromoHost />}
              {/* Возврат согласия Цели 4 по 403/422 с любого экрана: сосед навигатора, чтобы
                  форма отдачи под ним оставалась живой (иначе фото и текст пропадают). */}
              <TransBorderConsentHost />
              {/* D-129: праймер уведомлений. Сосед навигатора, потому что триггеров два и они на
                  разных экранах: публикация первой вещи уводит в «Мои вещи», первая заявка живёт в
                  «Избранном». Внутри экрана его было не достать из чужого флоу. */}
              <PushPrimerHost />
              {/* D-132: «Тебя пригласила N» при первом запуске после верификации. Сосед
                  навигатора по той же причине, что и праймер: вопрос догоняет человека там, где
                  он оказался после входа. Молчание ответом не считается — см. сам хост. */}
              <ReferralConfirmHost />
              {/* Toast-хост — сосед НАВИГАТОРА, не табов: тосты с рут-стековых экранов
                  (PublicProfile «Жалоба отправлена», DealChat…) раньше рисовались ПОД ними. */}
              <AppToast />
              {/* Статус связи. Сосед тоста, а не житель `Screen`: экраны без `Screen`
                  (чат сделки, онбординг, согласие) — ровно те, где на плохой сети человек
                  застревает дольше всего, и объяснение нужно им в первую очередь. */}
              <OfflineChip />
              {/* Единственный диалог подтверждения (замена системного Alert.alert). Монтируется
                  ПОСЛЕ тоста: если диалог спрашивает «удалить?», а сверху прилетает тост, вопрос
                  должен остаться читаемым. */}
              <AppDialog />
              {/* Автоприменение скачанного OTA. Сосед навигатора по той же причине, что и
                  церемония: собственная нативная модалка обязана лечь поверх табов и любой
                  шторки. Ниже всех прочих хостов сознательно — за место он с ними не спорит, а
                  спрашивает реестр занятости (store/fullScreen.ts) и молчит, пока чужой
                  полноэкранный на экране. */}
              <OtaReloadHost />
              {/* SWAP 2.0 (волна 0, §1.3): стена «обнови приложение» для сборок ниже
                  `min_supported`. После OTA-хоста намеренно: её модалка обязана лечь поверх всего,
                  включая экран применения OTA. Молчит, пока сервер не выставил стену. */}
              <UpdateWallHost />
              {/* Листопад рисуется поверх всего и никогда не ловит касания. */}
              <AutumnLeavesOverlay />
              {/* Меню у кнопки «•••» (D-107). Ниже диалога: из меню выбирают действие, а
                  подтверждение этого действия обязано лечь ПОВЕРХ него. */}
              <AnchoredMenu />
              <StatusBar style="dark" />
            </NavigationContainer>
          </BottomSheetModalProvider>
        </SafeAreaProvider>
      </ErrorBoundary>
    </GestureHandlerRootView>
  );
}
