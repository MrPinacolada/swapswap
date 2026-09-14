import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useState } from 'react';
import { Animated, Easing, StyleSheet, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';

import { Phosphor } from '../lib/phosphor';
import { track } from '../lib/telemetry';
import { WARDROBE_ENABLED } from '../lib/wardrobe';
import { FavoritesScreen } from '../screens/favorites/FavoritesScreen';
import { FeedScreen } from '../screens/feed/FeedScreen';
import { ProfileScreen } from '../screens/profile/ProfileScreen';
import { UploadItemScreen } from '../screens/upload/UploadItemScreen';
import { WardrobeScreen } from '../screens/wardrobe/WardrobeScreen';
import { useDeals } from '../store/deals';
import { useFavoritesSignal } from '../store/favorites';
import { useProfile } from '../store/profile';
import { color, dur, easeOut } from '../theme';
import { useRealtime } from '../ws/useRealtime';
import { FloatingTabBar } from './FloatingTabBar';
import type { DiscMode } from './FloatingTabBar';
import type { RootStackParamList, TabParamList } from './types';

const Tab = createBottomTabNavigator<TabParamList>();

/** D-89 (owner 2026-08-12): сердце на табе бьётся, пока юзер после баннера «сердечко ≠ заявка»
 * не зашёл в «Избранное» — дисмисс баннера пульс не гасит, это второй слой сигнала. Ритм
 * сердцебиения (быстрое сжатие → мягкий спад → пауза), роза «беру» вместо muted, чтобы глаз
 * зацепился. Гаснет фокусом таба (FavoritesScreen стопает флаг). Reduce-motion → без анимации,
 * вместо неё статичная accent-точка (сигнал не теряется). */
function FavoritesTabIcon({ color: c, focused, size }: { color: string; focused: boolean; size: number }) {
  const pulse = useFavoritesSignal((s) => s.hintPulse);
  // D-110: ТОЧКА, а не число. Число здесь было бы вторым счётчиком рядом с пилюлей «Сделки N»
  // (та про входящие заявки, это про сообщения) — два разных смысла цифрами в одном месте
  // нечитаемы. Точка отвечает на «загляни», а сколько именно и куда — говорит строка сделки.
  const hasUnread = useDeals((s) => Object.keys(s.unread).length > 0);
  const reduceMotion = useReducedMotion();
  const [scale] = useState(() => new Animated.Value(1));
  const beating = pulse && !focused;

  useEffect(() => {
    if (!beating || reduceMotion) {
      scale.setValue(1);
      return;
    }
    // Кардио-ритм «тук-тук»: два быстрых удара (второй сильнее) + диастола. Цикл ~1с ≈ 60 bpm —
    // читается именно как сердцебиение, а не как generic-пульс (owner 2026-08-12).
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(scale, { toValue: 1.14, duration: 100, useNativeDriver: true }), // тук
        Animated.timing(scale, { toValue: 1, duration: 90, useNativeDriver: true }),
        Animated.timing(scale, { toValue: 1.26, duration: 110, useNativeDriver: true }), // ТУК
        Animated.timing(scale, {
          toValue: 1,
          duration: 180,
          easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
          useNativeDriver: true,
        }),
        Animated.delay(520),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [beating, reduceMotion, scale]);

  return (
    <Animated.View style={{ transform: [{ scale }] }}>
      {/* Пока бьётся — сердце цветом активного таба, как будто раздел уже «зовёт»: свой accent
          тут давал радугу в таб-баре (owner). Заливки у Phosphor regular нет, зовёт цвет и ритм. */}
      <Phosphor name="heart" size={size} color={beating ? color.primaryDeep : c} />
      {beating && reduceMotion ? <View style={styles.pulseDot} /> : null}
      {/* Непрочитанное. Не гасится фокусом таба (в отличие от D-89-пульса): сообщение остаётся
          непрочитанным, пока человек не откроет сам чат, а не список. Геометрия — та же, что у
          pulseDot; цвет accent, чтобы отличаться от «зовущего» primaryDeep онбординг-сигнала. */}
      {hasUnread && !beating ? <View style={styles.unreadDot} /> : null}
    </Animated.View>
  );
}

// Dev-only initial tab for the simulator loop. Guard against a stale env value (e.g. a removed
// «Upload»/«MyItems» tab): неизвестное значение навигатор не роняет, но и не откроет — гард молча
// откатывает на «Ленту», поэтому список надо держать в актуальном состоянии руками.
const VALID_TABS: readonly string[] = ['Feed', 'Favorites', 'Give', 'Wardrobe', 'Profile'];
const envTab = __DEV__ ? process.env.EXPO_PUBLIC_DEV_TAB : undefined;
const initialTab: keyof TabParamList =
  envTab != null && VALID_TABS.includes(envTab) ? (envTab as keyof TabParamList) : 'Feed';

/**
 * Бар — свой, плавающий (FloatingTabBar, owner 2026-09-14 по референсу): пилюля с иконками без
 * подписей и отдельный круг «Отдать» справа. Прежняя раскладка (диск в центре пяти слотов, парит
 * над кромкой на ленте и гардеробе, впадина в кромке, заплыв внутрь на остальных табах) снята
 * целиком вместе с её хореографией; оборот лица диска на гардеробе (owner 2026-09-08) остался и
 * живёт в баре.
 */
export function TabNavigator() {
  useRealtime(); // connect WS + route deal events into the stores
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  // Owner 2026-09-08: на табе гардероба диск переиспользуется как «добавить вещь в шкаф» —
  // плавающая пилюля «+ Добавить вещь» закрывала грид, а второй «＋» на одном экране путал.
  // Стартовое значение — от стартового таба: `state`-слушатель стреляет только на переключении.
  const [onWardrobe, setOnWardrobe] = useState(initialTab === 'Wardrobe');
  const discMode: DiscMode = onWardrobe ? 'wardrobe' : 'give';
  const onDiscPress = useCallback(
    (mode: DiscMode) =>
      mode === 'wardrobe'
        ? nav.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } })
        : nav.navigate('Tabs', { screen: 'Give' }),
    [nav],
  );
  // Respect the OS "reduce motion" setting: a gentle cross-fade instead of the lateral shift.
  const reduceMotion = useReducedMotion();
  // Load the profile once so `userId` (giver/receiver role) is available app-wide.
  useEffect(() => {
    void useProfile.getState().refresh();
  }, []);

  return (
    <Tab.Navigator
      initialRouteName={initialTab}
      // iOS: таб-`animation` + отсоединение неактивных сцен даёт СЛУЧАЙНУЮ пустую сцену при
      // возврате на таб (react-native-screens#3550, react-navigation#12755 — «пустой профиль»).
      // Держим сцены прикреплёнными: 5 табов в памяти — приемлемая цена, анимация остаётся.
      detachInactiveScreens={false}
      tabBar={(props) => <FloatingTabBar {...props} discMode={discMode} onDiscPress={onDiscPress} />}
      screenListeners={{
        // «Мы на гардеробе» для лица диска: бар получает режим пропом, а не вычисляет сам, чтобы
        // тот же режим знал и навигатор (куда вести по нажатию).
        state: (e) => {
          const s = e.data?.state;
          if (!s) return;
          setOnWardrobe(s.routes[s.index]?.name === 'Wardrobe');
        },
      }}
      screenOptions={{
        headerShown: false,
        // Tab switches animate so a screen doesn't just pop in: a small lateral shift + cross-fade
        // (directional, matches tab order), on our ease-out-expo curve. Reduced-motion → plain fade.
        animation: reduceMotion ? 'fade' : 'shift',
        transitionSpec: {
          animation: 'timing',
          config: {
            duration: reduceMotion ? dur.d1 : dur.d2,
            easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
          },
        },
      }}
    >
      <Tab.Screen
        name="Feed"
        component={FeedScreen}
        options={{
          title: 'Лента',
          // Колода: две карточки внахлёст. Читается как свайп-лента, а не как «стопка чего-то».
          tabBarIcon: ({ color: c, size }) => <Phosphor name="cards" size={size} color={c} />,
        }}
      />
      <Tab.Screen
        name="Favorites"
        component={FavoritesScreen}
        options={{
          title: 'Избранное',
          tabBarIcon: ({ color: c, focused, size }) => (
            <FavoritesTabIcon color={c} focused={focused} size={size} />
          ),
        }}
      />
      {/* B-12: «Отдать» — обычный таб, как соседи: мгновенное переключение, без «назад», бар на
          месте. Контент — экран загрузки. В баре у него нет слота: его несёт круг справа от
          пилюли (FloatingTabBar), в узком окне он встаёт пятым слотом. */}
      <Tab.Screen
        name="Give"
        component={UploadItemScreen}
        options={{ title: 'Отдать' }}
        listeners={{
          // Вход в публикацию не измерялся ниоткуда: таргет `upload_start` лежал в серверном
          // allowlist и не эмитился ни одной строкой мобилки (находка гейтов D-92).
          tabPress: () => track('client:tap', { target: 'upload_start' }),
        }}
      />
      {/* D-92-амендмент: гардероб в баре. Условный рендер — при выключенном флаге пилюля просто
          трёхслотовая, без дырки. Иконка — ВЕШАЛКА (owner 2026-08-14): стопка сливалась с
          лентой, обе читались как «стопка чего-то». */}
      {WARDROBE_ENABLED ? (
        <Tab.Screen
          name="Wardrobe"
          component={WardrobeScreen}
          options={{
            title: 'Гардероб',
            tabBarIcon: ({ color: c, size }) => <Phosphor name="coat-hanger" size={size} color={c} />,
          }}
        />
      ) : null}
      <Tab.Screen
        name="Profile"
        component={ProfileScreen}
        options={{
          title: 'Профиль',
          tabBarIcon: ({ color: c, size }) => <Phosphor name="user" size={size} color={c} />,
        }}
      />
    </Tab.Navigator>
  );
}

const styles = StyleSheet.create({
  // D-89 reduce-motion фолбэк: статичная точка вместо пульса (паттерн triggerDot из FeedScreen).
  unreadDot: {
    position: 'absolute',
    top: -1,
    right: -3,
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: color.accent,
    borderWidth: 1.5,
    borderColor: color.surface, // окантовка полотном — точка читается поверх любой иконки
  },
  pulseDot: {
    position: 'absolute',
    top: -1,
    right: -3,
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: color.primaryDeep, // в тон активного таба, не радужный accent
    borderWidth: 1.5,
    borderColor: color.surface,
  },
});
