import { Ionicons } from '@expo/vector-icons';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { useEffect, useState } from 'react';
import { Animated, Easing, StyleSheet, Text, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { FavoritesScreen } from '../screens/favorites/FavoritesScreen';
import { FeedScreen } from '../screens/feed/FeedScreen';
import { ProfileScreen } from '../screens/profile/ProfileScreen';
import { UploadItemScreen } from '../screens/upload/UploadItemScreen';
import { useFavoritesSignal } from '../store/favorites';
import { useProfile } from '../store/profile';
import { color, dur, easeOut, font } from '../theme';
import { useRealtime } from '../ws/useRealtime';
import type { TabParamList } from './types';

const Tab = createBottomTabNavigator<TabParamList>();

/** D-89 (owner 2026-08-12): сердце на табе бьётся, пока юзер после баннера «сердечко ≠ заявка»
 * не зашёл в «Избранное» — дисмисс баннера пульс не гасит, это второй слой сигнала. Ритм
 * сердцебиения (быстрое сжатие → мягкий спад → пауза), роза «беру» вместо muted, чтобы глаз
 * зацепился. Гаснет фокусом таба (FavoritesScreen стопает флаг). Reduce-motion → без анимации,
 * вместо неё статичная accent-точка (сигнал не теряется). */
function FavoritesTabIcon({ color: c, focused }: { color: string; focused: boolean }) {
  const pulse = useFavoritesSignal((s) => s.hintPulse);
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
      {/* Пока бьётся — ЗАЛИТОЕ сердце цветом активного таба (tabBarActiveTintColor), как будто
          раздел уже «зовёт»: свой accent тут давал радугу в таб-баре (owner). */}
      <Ionicons
        name={beating || focused ? 'heart' : 'heart-outline'}
        size={24}
        color={beating ? color.primaryDeep : c}
      />
      {beating && reduceMotion ? <View style={styles.pulseDot} /> : null}
    </Animated.View>
  );
}

// Dev-only initial tab for the simulator loop. Guard against a stale env value (e.g. a removed
// «Upload»/«MyItems» tab) — an unknown initialRouteName would crash the navigator.
const VALID_TABS: readonly string[] = ['Feed', 'Favorites', 'Give', 'Profile'];
const envTab = __DEV__ ? process.env.EXPO_PUBLIC_DEV_TAB : undefined;
const initialTab: keyof TabParamList =
  envTab != null && VALID_TABS.includes(envTab) ? (envTab as keyof TabParamList) : 'Feed';

export function TabNavigator() {
  useRealtime(); // connect WS + route deal events into the stores
  // Respect the OS "reduce motion" setting: a gentle cross-fade instead of the lateral shift.
  const reduceMotion = useReducedMotion();
  // B-27: lift the tab bar off the physical bottom edge. Under Android edge-to-edge (B-23, hidden
  // system nav bar) `insets.bottom` is ~0, so a floor keeps the bar from gluing to the screen edge;
  // on iOS/gesture-nav the floor yields to the real home-indicator inset.
  const insets = useSafeAreaInsets();
  const tabBottomPad = Math.max(insets.bottom, 12);
  // Load the profile once so `userId` (giver/receiver role) is available app-wide.
  useEffect(() => {
    void useProfile.getState().refresh();
  }, []);

  return (
    <View style={{ flex: 1 }}>
      <Tab.Navigator
        initialRouteName={initialTab}
        // iOS: таб-`animation` + отсоединение неактивных сцен даёт СЛУЧАЙНУЮ пустую сцену при
        // возврате на таб (react-native-screens#3550, react-navigation#12755 — «пустой профиль»).
        // Держим сцены прикреплёнными: 5 табов в памяти — приемлемая цена, анимация остаётся.
        detachInactiveScreens={false}
        screenOptions={{
          headerShown: false,
          tabBarActiveTintColor: color.primaryDeep,
          tabBarInactiveTintColor: color.muted,
          tabBarStyle: {
            backgroundColor: color.surface,
            borderTopColor: color.line,
            height: 54 + tabBottomPad,
            paddingBottom: tabBottomPad,
            paddingTop: 6,
          },
          tabBarLabelStyle: { fontFamily: font.medium, fontSize: 11 },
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
            tabBarIcon: ({ color: c, focused }) => (
              <Ionicons name={focused ? 'albums' : 'albums-outline'} size={24} color={c} />
            ),
          }}
        />
        <Tab.Screen
          name="Favorites"
          component={FavoritesScreen}
          options={{
            title: 'Избранное',
            tabBarIcon: ({ color: c, focused }) => <FavoritesTabIcon color={c} focused={focused} />,
          }}
        />
        {/* B-12: «Отдать» — a normal tab (consistent with its siblings: instant switch, no slide,
            no back, the tab bar stays). Its content is the upload screen, and it's PERMANENTLY
            painted in the brand's give-green (DESIGN.md: green = «отдаю») so it reads as the loop's
            primary action. The green is pinned directly on this tab's icon + label — NOT via
            tabBarActiveTintColor/InactiveTintColor, because RN reads those from the *focused*
            screen and applies them to the WHOLE bar, which turned every tab green while on «Отдать». */}
        <Tab.Screen
          name="Give"
          component={UploadItemScreen}
          options={{
            title: 'Отдать',
            // Always give-green + a touch larger (primary action of the loop), NOT toggled by focus.
            tabBarIcon: () => <Ionicons name="add-circle" size={27} color={color.give} />,
            tabBarLabel: ({ children }) => <Text style={styles.giveLabel}>{children}</Text>,
          }}
        />
        <Tab.Screen
          name="Profile"
          component={ProfileScreen}
          options={{
            title: 'Профиль',
            tabBarIcon: ({ color: c, focused }) => (
              <Ionicons name={focused ? 'person-circle' : 'person-circle-outline'} size={26} color={c} />
            ),
          }}
        />
      </Tab.Navigator>
    </View>
  );
}

const styles = StyleSheet.create({
  // «Отдать» label — pinned give-green, matching the global tabBarLabelStyle metrics.
  giveLabel: { fontFamily: font.medium, fontSize: 11, color: color.give, textAlign: 'center' },
  // D-89 reduce-motion фолбэк: статичная точка вместо пульса (паттерн triggerDot из FeedScreen).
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
