import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';

import { CodeScreen } from '../screens/auth/CodeScreen';
import { PhoneScreen } from '../screens/auth/PhoneScreen';
import { ConsentGate2Screen } from '../screens/consent/ConsentGate2Screen';
import { ConsentGate } from '../screens/consent/ConsentScreen';
import { DealChatScreen } from '../screens/deal/DealChatScreen';
import { EventDetailScreen } from '../screens/events/EventDetailScreen';
import { FeedbackComposeScreen } from '../screens/feedback/FeedbackComposeScreen';
import { FeedbackScreen } from '../screens/feedback/FeedbackScreen';
import { SwapsScreen } from '../screens/favorites/SwapsScreen';
import { MyItemsScreen } from '../screens/items/MyItemsScreen';
import { UploadItemScreen } from '../screens/upload/UploadItemScreen';
import { LegalDocScreen } from '../screens/legal/LegalDocScreen';
import { OnboardingScreen } from '../screens/onboarding/OnboardingScreen';
import { OnboardingV2Screen } from '../screens/onboarding/OnboardingV2Screen';
import { Onboarding2Navigator } from '../screens/onboarding2/Onboarding2Navigator';
import { BlockedUsersScreen } from '../screens/profile/BlockedUsersScreen';
import { Privacy2Screen } from '../screens/profile/Privacy2Screen';
import { Profile2Screen } from '../screens/profile/Profile2Screen';
import { ProfileDocsScreen } from '../screens/profile/ProfileDocsScreen';
import { PublicProfileScreen } from '../screens/profile/PublicProfileScreen';
import { ShopProductScreen } from '../screens/shop/ShopProductScreen';
import { ShopLookScreen } from '../screens/shop/ShopLookScreen';
import { ShopStoreScreen } from '../screens/shop/ShopStoreScreen';
import { SplashScreen } from '../screens/SplashScreen';
import { NEW_ACCENT } from '../lib/newAccent';
import { ONBOARDING_PROFILE_WAIT_MS, shouldShowOnboarding } from '../lib/onboardingV2';
import { SHOP_FEED } from '../lib/shopFeed';
import { SortSession } from '../components/wardrobe/SortSession';
import { LookComposerScreen } from '../screens/wardrobe/LookComposerScreen';
import { ShopProduct2Screen } from '../screens/shop2/ShopProduct2Screen';
import { AllLooks2Screen } from '../screens/wardrobe2/AllLooks2Screen';
import { LookCard2Screen } from '../screens/wardrobe2/LookCard2Screen';
import { MoodResultScreen } from '../screens/style/MoodResultScreen';
import { MoodBuildScreen } from '../screens/style/MoodBuildScreen';
import { MoodConsentScreen } from '../screens/style/MoodConsentScreen';
import { AccessScreen } from '../screens/access/AccessScreen';
import { MoodShareScreen } from '../screens/style/MoodShareScreen';
import { MoodScreen } from '../screens/style/MoodScreen';
import { StarsBoundaryScreen } from '../screens/style/StarsBoundaryScreen';
import { StarsCardScreen } from '../screens/style/StarsCardScreen';
import { StarsDateScreen } from '../screens/style/StarsDateScreen';
import { StyleExplainScreen } from '../screens/style/StyleExplainScreen';
import { StylistLookScreen } from '../screens/stylist/StylistLookScreen';
import { StylistScreen } from '../screens/stylist/StylistScreen';
import { LooksScreen } from '../screens/wardrobe/LooksScreen';
import { useAuth } from '../store/auth';
import { useOnboarding } from '../store/onboarding';
import { useProfile } from '../store/profile';
import { navigationRef } from './ref';
import { useWsConnection } from '../ws/useWsConnection';
import { TabNavigator } from './TabNavigator';
import { TabNavigator2 } from './TabNavigator2';
import type { RootStackParamList } from './types';

const Stack = createNativeStackNavigator<RootStackParamList>();

export function RootNavigator() {
  const signedIn = useAuth((s) => s.signedIn);
  const authHydrated = useAuth((s) => s.hydrated);
  const consentRequired = useAuth((s) => s.consentRequired);
  const onboardingSeen = useOnboarding((s) => s.seen);
  const onboardingHydrated = useOnboarding((s) => s.hydrated);
  const v2DoneUserId = useOnboarding((s) => s.v2DoneUserId);
  const v2Confirmed = useOnboarding((s) => s.v2Confirmed);
  const profileLoaded = useProfile((s) => s.loaded);
  const profileUserId = useProfile((s) => s.userId);
  const onboardingRequired = useProfile((s) => s.onboardingRequired);
  const onboarding2Required = useProfile((s) => s.onboarding2Required);
  // SWAP 2.0 (`08-wave1-spec.md` §2.4): сокет на всю залогиненную ветку — вход ждёт готовность
  // примерки ещё до вкладок. Без 2.0 сокетом по-прежнему владеют вкладки (`useRealtime`).
  useWsConnection(NEW_ACCENT && signedIn);
  // Вход 2.0 решает только сервер (`features.onboarding2_required`); локальных отметок нет:
  // незавершённый вход возобновляется на своём шаге с любого устройства.
  const showOnboarding2 = NEW_ACCENT && onboarding2Required === true;
  // B-10: show onboarding only once the persisted flag is read AND it's unseen — a returning user
  // (seen persisted) goes straight to Tabs with no interstitial flash on cold start.
  // D-0.29 (за `SHOP_FEED`): показ решает сервер (`onboarding_required` из `/users/me`), чтобы
  // существующие увидели единый проход после обновления; локальные отметки — страховка.
  // 2.0 ведёт свой вход (`Onboarding2`), прежний онбординг v2 под ним не показывается.
  const showOnboarding = !NEW_ACCENT && shouldShowOnboarding({
    shopFeed: SHOP_FEED,
    hydrated: onboardingHydrated,
    seen: onboardingSeen,
    onboardingRequired,
    userId: profileUserId,
    v2DoneUserId,
  });

  // D-0.29: пока `/users/me` не ответил, держим сплэш — иначе существующая увидела бы ленту, а
  // анонс «Теперь в SWAP есть магазины» прыгнул бы поверх неё через полсекунды. Ограничено по
  // времени: медленная сеть впускает по локальной страховке, поздний ответ поднимет онбординг
  // сам (эффект ниже). После первого подтверждённого прохода на установке не держим вовсе:
  // лишний круг до сервера на каждом холодном старте не нужен, а редкий случай (другой аккаунт
  // на том же устройстве, сброс версии в базе) ловит тот же эффект — с мелькнувшей лентой.
  const [profileWaitOver, setProfileWaitOver] = useState(false);
  const holdForProfile =
    SHOP_FEED &&
    signedIn &&
    !consentRequired &&
    !profileLoaded &&
    !profileWaitOver &&
    !v2Confirmed &&
    v2DoneUserId == null;
  // 2.0: вход решает только сервер, поэтому сплэш ждёт профиль на каждом холодном старте (не
  // дольше того же таймера) — иначе вошедшая мелькнула бы «Сегодня» до подъёма входа.
  const holdForProfile2 =
    NEW_ACCENT && signedIn && !consentRequired && !profileLoaded && !profileWaitOver;
  const holding = holdForProfile || holdForProfile2;
  useEffect(() => {
    if (!holding) return;
    void useProfile.getState().refresh();
    const t = setTimeout(() => setProfileWaitOver(true), ONBOARDING_PROFILE_WAIT_MS);
    return () => clearTimeout(t);
  }, [holding]);

  // D-0.29: ответ сервера пришёл, когда табы уже стоят (истёк таймер выше, или другой аккаунт
  // вошёл на этой установке). Стек при добавлении экрана в список СВОИ маршруты не меняет
  // (`StackRouter.getStateForRouteNamesChange`), поэтому гейт поднимаем сами.
  useEffect(() => {
    if (!SHOP_FEED || !showOnboarding || !navigationRef.isReady()) return;
    if (navigationRef.getCurrentRoute()?.name !== 'Onboarding') {
      navigationRef.resetRoot({ index: 0, routes: [{ name: 'Onboarding' }] });
    }
  }, [showOnboarding]);

  // То же для входа 2.0: сервер сказал «нужен», когда вкладки уже стоят (поздний ответ профиля).
  useEffect(() => {
    if (!showOnboarding2 || !navigationRef.isReady()) return;
    const current = navigationRef.getCurrentRoute()?.name;
    if (current !== 'ConsentGate' && navigationRef.getRootState()?.routes[0]?.name !== 'Onboarding2') {
      navigationRef.resetRoot({ index: 0, routes: [{ name: 'Onboarding2' }] });
    }
  }, [showOnboarding2]);

  return (
    <Stack.Navigator screenOptions={{ headerShown: false }}>
      {!authHydrated || holdForProfile || holdForProfile2 ? (
        // B-07: hold on the splash while the persisted refresh token revives the session, so we
        // don't flash the phone screen before a returning user is restored into the app.
        <Stack.Screen name="Splash" component={SplashScreen} />
      ) : signedIn ? (
        // B-08: authenticated. The 152-ФЗ ConsentGate comes FIRST while consent_required (it
        // survives reloads via /users/me until consent is recorded), then the once-per-install
        // onboarding interstitial, then Tabs. Both gates disable the back gesture.
        <>
          {consentRequired ? (
            <Stack.Screen
              name="ConsentGate"
              component={NEW_ACCENT ? ConsentGate2Screen : ConsentGate}
              options={{ gestureEnabled: false }}
            />
          ) : NEW_ACCENT ? (
            showOnboarding2 ? (
              <Stack.Screen
                name="Onboarding2"
                component={Onboarding2Navigator}
                options={{ gestureEnabled: false }}
              />
            ) : null
          ) : showOnboarding ? (
            // D-0.29: под флагом единый проход v2 (магазины, примерка, даром, баллы, город);
            // без него прежние четыре слайда. Жест назад выключен в обоих: уйти в середине нельзя.
            <Stack.Screen
              name="Onboarding"
              component={SHOP_FEED ? OnboardingV2Screen : OnboardingScreen}
              options={{ gestureEnabled: false }}
            />
          ) : null}
          <Stack.Screen name="Tabs" component={NEW_ACCENT ? TabNavigator2 : TabNavigator} />
          {NEW_ACCENT ? (
            <>
              <Stack.Screen name="Me" component={Profile2Screen} />
              <Stack.Screen name="Privacy2" component={Privacy2Screen} />
              <Stack.Screen name="ProfileDocs" component={ProfileDocsScreen} />
            </>
          ) : null}
          <Stack.Screen name="DealChat" component={DealChatScreen} />
          {/* Примерка favorites-2026-09-15 §4в: список сделок своим экраном, из лотка «Свопы». */}
          <Stack.Screen name="Swaps" component={SwapsScreen} />
          {/* B-12: «Загрузить» merged into the «Отдать» tab; «Мои вещи» is a drill-in pushed from
              Профиль (and from the upload done-state) with a ‹ back. */}
          <Stack.Screen name="MyItems" component={MyItemsScreen} />
        <Stack.Screen name="EditItem" component={UploadItemScreen} />
          {/* «Витрина» FR-1: черновик отдачи из гардероба — тот же экран загрузки, свой роут
              (параметр таба «Отдать» затёр бы недописанную вещь). */}
          <Stack.Screen name="WardrobeGive" component={UploadItemScreen} />
          {/* «Витрина» §5: сессия разбора. Стековый экран, не Modal — иначе шторка вещи, которую
              открывает тап по карточке, окажется под ним (портал gorhom рисуется у навигатора). */}
          {/* D-142: краевой свайп выключен. Стопка «отдаю» живёт только на экране, и уход с
              непустой стопкой обязан спросить — а жест отменить нечем, он завершается раньше,
              чем можно показать диалог. Аппаратную стрелку Android перехватывает сам экран. */}
          <Stack.Screen
            name="WardrobeSort"
            component={SortSession}
            options={{ gestureEnabled: false }}
          />
          {/* #41: another participant's public profile — pushed from the accept-card / partner sheet. */}
          <Stack.Screen name="PublicProfile" component={PublicProfileScreen} />
          {/* Play-P0 (D-63): список блокировок — drill-in из Профиля. */}
          <Stack.Screen name="BlockedUsers" component={BlockedUsersScreen} />
          {/* D-72: «Написать нам» — история обращений (drill-in из Профиля); пока обращений
              нет, этот же экран показывает форму. «Написать ещё» — она же отдельным пушем. */}
          <Stack.Screen name="Feedback" component={FeedbackScreen} />
          <Stack.Screen name="FeedbackCompose" component={FeedbackComposeScreen} />
          {/* D-92-амендмент: гардероб переехал отсюда в нижний бар (`TabNavigator`). Здесь его
              больше нет — корень таба не может лежать в стеке над табами. */}
          {/* D-66 слайс-2: образы — список (drill-in из гардероба) + конструктор. */}
          <Stack.Screen name="Looks" component={LooksScreen} />
          <Stack.Screen name="LookComposer" component={LookComposerScreen} />
          {/* SWAP 2.0, волна 2: карточка образа и «Все образы» Шкафа 2.0. */}
          {NEW_ACCENT ? (
            <>
              <Stack.Screen name="LookCard2" component={LookCard2Screen} />
              <Stack.Screen name="AllLooks2" component={AllLooks2Screen} />
              {/* Волна 3: звёзды — дата или знак, граница Венеры, карта знака. */}
              <Stack.Screen name="StarsDate" component={StarsDateScreen} />
              <Stack.Screen name="StarsBoundary" component={StarsBoundaryScreen} />
              <Stack.Screen name="StarsCard" component={StarsCardScreen} />
              <Stack.Screen name="StyleExplain" component={StyleExplainScreen} />
              {/* Волна 4: Нить — переписка и образ крупно. */}
              <Stack.Screen name="Stylist" component={StylistScreen} />
              <Stack.Screen name="StylistLook" component={StylistLookScreen} />
              {/* Мудборд: колода и вопросы (жест назад выключен — свайп по колоде), результат. */}
              <Stack.Screen name="Mood" component={MoodScreen} options={{ gestureEnabled: false }} />
              <Stack.Screen name="MoodResult" component={MoodResultScreen} />
              {/* Волна 5: коллаж — согласие на её фото, сборка, картинка для сторис. Жест назад
                  у сборки выключен: «Потом» объясняет, что сборка идёт дальше. */}
              <Stack.Screen name="MoodConsent" component={MoodConsentScreen} />
              <Stack.Screen name="MoodBuild" component={MoodBuildScreen} options={{ gestureEnabled: false }} />
              <Stack.Screen name="MoodShare" component={MoodShareScreen} />
              {/* Волна 6: доступ на 30 дней. Один маршрут, два файла: на iOS Metro берёт
                  `AccessScreen.ios.tsx` (бот), касса в iOS-бандл не попадает. */}
              <Stack.Screen name="Access" component={AccessScreen} />
            </>
          ) : null}
          {/* D-49: offline-swap announcement detail — pushed from the overlay / Feed banner. */}
          <Stack.Screen name="EventDetail" component={EventDetailScreen} />
          {/* D-0.36 (SWAP Shop): товар и магазин. Роуты есть только под флагом: без него
              `navigate('ShopProduct')` невозможен, и ни один экран Shop не монтируется. */}
          {SHOP_FEED ? (
            <>
              <Stack.Screen
                name="ShopProduct"
                component={NEW_ACCENT ? ShopProduct2Screen : ShopProductScreen}
              />
              <Stack.Screen name="ShopStore" component={ShopStoreScreen} />
              <Stack.Screen name="ShopLook" component={ShopLookScreen} />
            </>
          ) : null}
          {/* G1.2-фикс: LegalDoc обязан жить и в залогиненной ветке — ссылки с ConsentGate
              (и из профиля) иначе navigate'ят в незарегистрированный маршрут = «тапы в никуда». */}
          <Stack.Screen name="LegalDoc" component={LegalDocScreen} />
        </>
      ) : (
        // Phone → Code → Tabs. Consent moved post-login (B-08). LegalDoc stays public (no auth).
        <>
          <Stack.Screen name="Phone" component={PhoneScreen} />
          <Stack.Screen name="Code" component={CodeScreen} />
          <Stack.Screen name="LegalDoc" component={LegalDocScreen} />
        </>
      )}
    </Stack.Navigator>
  );
}
