import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';

import { FeedIcon, ItemsIcon, ProfileIcon, UploadIcon } from '../components/ui/icons';
import { FeedScreen } from '../screens/feed/FeedScreen';
import { MyItemsScreen } from '../screens/items/MyItemsScreen';
import { ProfileScreen } from '../screens/profile/ProfileScreen';
import { UploadItemScreen } from '../screens/upload/UploadItemScreen';
import { DEV } from '../dev';
import { color, font } from '../theme';
import type { TabParamList } from './types';

const Tab = createBottomTabNavigator<TabParamList>();

export function TabNavigator() {
  return (
    <Tab.Navigator
      initialRouteName={DEV.initialTab}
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
        name="Upload"
        component={UploadItemScreen}
        options={{ title: 'Загрузить', tabBarIcon: ({ color: c }) => <UploadIcon color={c} /> }}
      />
      <Tab.Screen
        name="MyItems"
        component={MyItemsScreen}
        options={{ title: 'Мои вещи', tabBarIcon: ({ color: c }) => <ItemsIcon color={c} /> }}
      />
      <Tab.Screen
        name="Profile"
        component={ProfileScreen}
        options={{ title: 'Профиль', tabBarIcon: ({ color: c }) => <ProfileIcon color={c} /> }}
      />
    </Tab.Navigator>
  );
}
