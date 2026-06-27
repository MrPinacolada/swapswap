import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { View } from 'react-native';

import { AcceptCard } from '../components/deals/AcceptCard';
import { AppToast } from '../components/ui/AppToast';
import { InterestToast } from '../components/ui/Toast';
import { FavoritesIcon, FeedIcon, ItemsIcon, ProfileIcon, UploadIcon } from '../components/ui/icons';
import { FavoritesScreen } from '../screens/favorites/FavoritesScreen';
import { FeedScreen } from '../screens/feed/FeedScreen';
import { MyItemsScreen } from '../screens/items/MyItemsScreen';
import { ProfileScreen } from '../screens/profile/ProfileScreen';
import { UploadItemScreen } from '../screens/upload/UploadItemScreen';
import { useNotifications } from '../store/notifications';
import { color, font } from '../theme';
import { useRealtime } from '../ws/useRealtime';
import type { TabParamList } from './types';

const Tab = createBottomTabNavigator<TabParamList>();

// Dev-only initial tab for the simulator loop (prod always starts on Feed).
const initialTab: keyof TabParamList =
  (__DEV__ && (process.env.EXPO_PUBLIC_DEV_TAB as keyof TabParamList | undefined)) || 'Feed';

export function TabNavigator() {
  useRealtime(); // connect WS + route deal:requested into the accept-card queue
  const unseen = useNotifications((s) => s.unseenInterests);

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
        <Tab.Screen
          name="Upload"
          component={UploadItemScreen}
          options={{ title: 'Загрузить', tabBarIcon: ({ color: c }) => <UploadIcon color={c} /> }}
        />
        <Tab.Screen
          name="MyItems"
          component={MyItemsScreen}
          options={{
            title: 'Мои вещи',
            tabBarIcon: ({ color: c }) => <ItemsIcon color={c} />,
            tabBarBadge: unseen > 0 ? unseen : undefined,
            tabBarBadgeStyle: { backgroundColor: color.accent },
          }}
        />
        <Tab.Screen
          name="Profile"
          component={ProfileScreen}
          options={{ title: 'Профиль', tabBarIcon: ({ color: c }) => <ProfileIcon color={c} /> }}
        />
      </Tab.Navigator>
      <InterestToast />
      <AppToast />
      <AcceptCard />
    </View>
  );
}
