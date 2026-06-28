import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { useEffect } from 'react';
import { Easing, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';

import { AcceptCard } from '../components/deals/AcceptCard';
import { AppToast } from '../components/ui/AppToast';
import { FavoritesIcon, FeedIcon, ProfileIcon, UploadIcon } from '../components/ui/icons';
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
  // Load the profile once so `userId` (giver/receiver role) is available app-wide.
  useEffect(() => {
    void useProfile.getState().refresh();
  }, []);

  return (
    <View style={{ flex: 1 }}>
      <Tab.Navigator
        initialRouteName={initialTab}
        screenOptions={{
          headerShown: false,
          tabBarActiveTintColor: color.primaryDeep,
          tabBarInactiveTintColor: color.muted,
          tabBarStyle: { backgroundColor: color.surface, borderTopColor: color.line },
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
          options={{ title: 'Рядом', tabBarIcon: ({ color: c }) => <FeedIcon color={c} /> }}
        />
        <Tab.Screen
          name="Favorites"
          component={FavoritesScreen}
          options={{ title: 'Избранное', tabBarIcon: ({ color: c }) => <FavoritesIcon color={c} /> }}
        />
        {/* B-12: «Отдать» — a normal tab (consistent with its siblings: instant switch, no slide,
            no back, the tab bar stays). Its content is the upload screen, and it's painted in the
            brand's give-green (DESIGN.md: green = «отдаю», both tints pinned) so it reads as the
            loop's primary action without breaking tab uniformity. */}
        <Tab.Screen
          name="Give"
          component={UploadItemScreen}
          options={{
            title: 'Отдать',
            tabBarIcon: ({ color: c }) => <UploadIcon color={c} />,
            tabBarActiveTintColor: color.give,
            tabBarInactiveTintColor: color.give,
          }}
        />
        <Tab.Screen
          name="Profile"
          component={ProfileScreen}
          options={{ title: 'Профиль', tabBarIcon: ({ color: c }) => <ProfileIcon color={c} /> }}
        />
      </Tab.Navigator>
      <AppToast />
      <AcceptCard />
    </View>
  );
}
