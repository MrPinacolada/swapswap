import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';

import { CodeScreen } from '../screens/auth/CodeScreen';
import { PhoneScreen } from '../screens/auth/PhoneScreen';
import { ConsentGate2Screen } from '../screens/consent/ConsentGate2Screen';
import { EventDetailScreen } from '../screens/events/EventDetailScreen';
import { FeedbackComposeScreen } from '../screens/feedback/FeedbackComposeScreen';
import { FeedbackScreen } from '../screens/feedback/FeedbackScreen';
import { LegalDocScreen } from '../screens/legal/LegalDocScreen';
import { Onboarding2Navigator } from '../screens/onboarding2/Onboarding2Navigator';
import { Privacy2Screen } from '../screens/profile/Privacy2Screen';
import { Profile2Screen } from '../screens/profile/Profile2Screen';
import { ProfileDocsScreen } from '../screens/profile/ProfileDocsScreen';
import { SplashScreen } from '../screens/SplashScreen';
import { ONBOARDING_PROFILE_WAIT_MS } from '../lib/onboardingWait';
import { LookComposerScreen } from '../screens/wardrobe/LookComposerScreen';
import { ShopLookScreen } from '../screens/shop/ShopLookScreen';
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
import { useAuth } from '../store/auth';
import { useProfile } from '../store/profile';
import { navigationRef } from './ref';
import { useWsConnection } from '../ws/useWsConnection';
import { TabNavigator2 } from './TabNavigator2';
import type { RootStackParamList } from './types';

const Stack = createNativeStackNavigator<RootStackParamList>();

export function RootNavigator() {
  const signedIn = useAuth((s) => s.signedIn);
  const authHydrated = useAuth((s) => s.hydrated);
  const consentRequired = useAuth((s) => s.consentRequired);
  const profileLoaded = useProfile((s) => s.loaded);
  const onboarding2Required = useProfile((s) => s.onboarding2Required);
  // `08-wave1-spec.md` §2.4: сокет на всю залогиненную ветку — вход ждёт готовность примерки ещё
  // до вкладок.
  useWsConnection(signedIn);
  // Вход решает только сервер (`features.onboarding2_required`); локальных отметок нет:
  // незавершённый вход возобновляется на своём шаге с любого устройства.
  const showOnboarding2 = onboarding2Required === true;

  // Вход решает только сервер, поэтому сплэш ждёт профиль на каждом холодном старте (не дольше
  // таймера) — иначе вошедшая мелькнула бы «Сегодня» до подъёма входа.
  const [profileWaitOver, setProfileWaitOver] = useState(false);
  const holding = signedIn && !consentRequired && !profileLoaded && !profileWaitOver;
  useEffect(() => {
    if (!holding) return;
    void useProfile.getState().refresh();
    const t = setTimeout(() => setProfileWaitOver(true), ONBOARDING_PROFILE_WAIT_MS);
    return () => clearTimeout(t);
  }, [holding]);

  // Сервер сказал «нужен вход», когда вкладки уже стоят (поздний ответ профиля): стек при
  // добавлении экрана свои маршруты не меняет, поэтому поднимаем вход сами.
  useEffect(() => {
    if (!showOnboarding2 || !navigationRef.isReady()) return;
    const current = navigationRef.getCurrentRoute()?.name;
    if (current !== 'ConsentGate' && navigationRef.getRootState()?.routes[0]?.name !== 'Onboarding2') {
      navigationRef.resetRoot({ index: 0, routes: [{ name: 'Onboarding2' }] });
    }
  }, [showOnboarding2]);

  return (
    <Stack.Navigator screenOptions={{ headerShown: false }}>
      {!authHydrated || holding ? (
        // B-07: сплэш, пока сохранённый refresh-токен поднимает сессию, — без мелькания экрана
        // номера у вернувшейся.
        <Stack.Screen name="Splash" component={SplashScreen} />
      ) : signedIn ? (
        // B-08: гейт согласия (152-ФЗ) первым, пока `consent_required`, потом вход 2.0, потом
        // вкладки. Жест назад у обоих гейтов выключен.
        <>
          {consentRequired ? (
            <Stack.Screen
              name="ConsentGate"
              component={ConsentGate2Screen}
              options={{ gestureEnabled: false }}
            />
          ) : showOnboarding2 ? (
            <Stack.Screen
              name="Onboarding2"
              component={Onboarding2Navigator}
              options={{ gestureEnabled: false }}
            />
          ) : null}
          <Stack.Screen name="Tabs" component={TabNavigator2} />
          <Stack.Screen name="Me" component={Profile2Screen} />
          <Stack.Screen name="Privacy2" component={Privacy2Screen} />
          <Stack.Screen name="ProfileDocs" component={ProfileDocsScreen} />
          {/* D-72: «Написать нам» — история обращений; пока их нет, экран показывает форму. */}
          <Stack.Screen name="Feedback" component={FeedbackScreen} />
          <Stack.Screen name="FeedbackCompose" component={FeedbackComposeScreen} />
          <Stack.Screen name="LookComposer" component={LookComposerScreen} />
          {/* Волна 2: карточка образа и «Все образы» Шкафа. */}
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
          {/* Волна 5: коллаж — согласие на её фото, сборка, картинка для сторис. Жест назад у сборки
              выключен: «Потом» объясняет, что сборка идёт дальше. */}
          <Stack.Screen name="MoodConsent" component={MoodConsentScreen} />
          <Stack.Screen name="MoodBuild" component={MoodBuildScreen} options={{ gestureEnabled: false }} />
          <Stack.Screen name="MoodShare" component={MoodShareScreen} />
          {/* Волна 6: доступ на 30 дней. На iOS Metro берёт `AccessScreen.ios.tsx` (бот), касса в
              iOS-бандл не попадает. */}
          <Stack.Screen name="Access" component={AccessScreen} />
          {/* D-49: событие — с объявления поверх приложения. */}
          <Stack.Screen name="EventDetail" component={EventDetailScreen} />
          <Stack.Screen name="ShopProduct" component={ShopProduct2Screen} />
          {/* Образ из поста канала (`swap://look/<id>`) и пуша «Новый образ» (07.10). */}
          <Stack.Screen name="ShopLook" component={ShopLookScreen} />
          {/* G1.2: LegalDoc живёт и в залогиненной ветке — ссылки с гейта согласия и из профиля. */}
          <Stack.Screen name="LegalDoc" component={LegalDocScreen} />
        </>
      ) : (
        // Номер → код → вкладки. Согласие — после входа (B-08). LegalDoc публичный.
        <>
          <Stack.Screen name="Phone" component={PhoneScreen} />
          <Stack.Screen name="Code" component={CodeScreen} />
          <Stack.Screen name="LegalDoc" component={LegalDocScreen} />
        </>
      )}
    </Stack.Navigator>
  );
}
