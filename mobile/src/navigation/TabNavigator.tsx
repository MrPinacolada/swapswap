import { Ionicons } from '@expo/vector-icons';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { useEffect } from 'react';
import { Easing, StyleSheet, Text, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { AppToast } from '../components/ui/AppToast';
import { FavoritesScreen } from '../screens/favorites/FavoritesScreen';
import { FeedScreen } from '../screens/feed/FeedScreen';
import { ProfileScreen } from '../screens/profile/ProfileScreen';
import { UploadItemScreen } from '../screens/upload/UploadItemScreen';
import { useProfile } from '../store/profile';
import { color, dur, easeOut, font } from '../theme';
import { useRealtime } from '../ws/useRealtime';
import type { TabParamList } from './types';

const Tab = createBottomTabNavigator<TabParamList>();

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
            title: 'Рядом',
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
            tabBarIcon: ({ color: c, focused }) => (
              <Ionicons name={focused ? 'heart' : 'heart-outline'} size={24} color={c} />
            ),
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
      <AppToast />
    </View>
  );
}

const styles = StyleSheet.create({
  // «Отдать» label — pinned give-green, matching the global tabBarLabelStyle metrics.
  giveLabel: { fontFamily: font.medium, fontSize: 11, color: color.give, textAlign: 'center' },
});
