/**
 * Навигатор вкладок SWAP 2.0 (`08-wave1-spec.md` §6): Сегодня · Шкаф · [+ Вещь] · Стиль · Магазины.
 * «Шкаф» — нынешний `WardrobeScreen` (полоса образа дня под `NEW_ACCENT` выключена, §5.1),
 * «Магазины» — нынешняя лента Shop, «Стиль» — заглушка. Профиль открывается аватаром «Сегодня».
 *
 * «+» ведёт в Шкаф параметром `addSeq` (тот же канал, что у диска классического бара): шторка
 * добавления живёт в экране Шкафа, потому что вещи из неё приземляются в его сетку.
 */
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import type { BottomTabBarProps } from '@react-navigation/bottom-tabs';
import { useEffect, useState } from 'react';
import { Keyboard, Platform, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ShopFeedScreen } from '../screens/shop/ShopFeedScreen';
import { StylePlaceholderScreen } from '../screens/style/StylePlaceholderScreen';
import { TodayScreen } from '../screens/today/TodayScreen';
import { WardrobeScreen } from '../screens/wardrobe/WardrobeScreen';
import { useProfile } from '../store/profile';
import { useTab2 } from '../store/tab2';
import { useRealtime } from '../ws/useRealtime';
import { navigationRef } from './ref';
import { AddDisc, DISC_BELOW_TOP, TAB2_ROW, TabBar2, tab2BottomPad } from './TabBar2';
import type { Tab2Name } from './TabBar2';
import type { TabParamList } from './types';

const Tab = createBottomTabNavigator<TabParamList>();

function EmptyAdd() {
  return null;
}

function useKeyboardUp(): boolean {
  const [up, setUp] = useState(false);
  useEffect(() => {
    // iOS клавиатура перекрывает бар сама; Android с adjustResize поднял бы его над клавиатурой.
    if (Platform.OS !== 'android') return;
    const show = Keyboard.addListener('keyboardDidShow', () => setUp(true));
    const hide = Keyboard.addListener('keyboardDidHide', () => setUp(false));
    return () => {
      show.remove();
      hide.remove();
    };
  }, []);
  return up;
}

export function TabNavigator2() {
  useRealtime({ connect: false }); // сокетом владеет корень (`useWsConnection`)
  const insets = useSafeAreaInsets();
  const keyboardUp = useKeyboardUp();
  const wardrobeBadge = useTab2((s) => s.wardrobeBadge);
  const barHeight = TAB2_ROW + tab2BottomPad(insets.bottom) + 1; // +1 — кромка бара

  useEffect(() => {
    void useProfile.getState().refresh();
  }, []);

  const renderBar = ({ state, navigation }: BottomTabBarProps) => {
    if (keyboardUp) return null;
    const active = state.routes[state.index]?.name as Tab2Name;
    const onPress = (name: Tab2Name) => {
      if (name === 'Add') {
        // `wardrobe_add_open` шлёт сама шторка: здесь второго события нет.
        navigation.navigate('Wardrobe', { addSeq: Date.now() });
        return;
      }
      const route = state.routes.find((r) => r.name === name);
      if (route == null) return;
      const event = navigation.emit({ type: 'tabPress', target: route.key, canPreventDefault: true });
      if (name === 'Wardrobe') useTab2.getState().clearWardrobe();
      if (active !== name && !event.defaultPrevented) navigation.navigate(name);
    };
    return <TabBar2 active={active} onPress={onPress} wardrobeBadge={wardrobeBadge} />;
  };

  return (
    <View style={{ flex: 1 }}>
      <Tab.Navigator
        initialRouteName="Today"
        tabBar={renderBar}
        screenOptions={{ headerShown: false, lazy: true }}
      >
        <Tab.Screen name="Today" component={TodayScreen} options={{ title: 'Сегодня' }} />
        <Tab.Screen name="Wardrobe" component={WardrobeScreen} options={{ title: 'Шкаф' }} />
        <Tab.Screen name="Add" component={EmptyAdd} options={{ title: 'Добавить вещь' }} />
        <Tab.Screen name="Style" component={StylePlaceholderScreen} options={{ title: 'Стиль' }} />
        <Tab.Screen name="Shops" component={ShopFeedScreen} options={{ title: 'Магазины' }} />
      </Tab.Navigator>
      {keyboardUp ? null : (
        <AddDisc
          bottom={barHeight - DISC_BELOW_TOP}
          onPress={navigateAdd}
        />
      )}
    </View>
  );
}

/** Диск живёт вне навигатора вкладок, поэтому шлёт через корневой реф тем же путём, что и слот. */
function navigateAdd(): void {
  if (!navigationRef.isReady()) return;
  navigationRef.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } });
}
