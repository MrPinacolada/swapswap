/**
 * Навигатор вкладок SWAP 2.0 (`08-wave1-spec.md` §6): Сегодня · Шкаф · [+ Вещь] · Стиль · Магазины.
 * «Шкаф» — `Wardrobe2Screen` (волна 2, `11-wave2-spec.md` шаг 2),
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

import { ShopFeed2Screen } from '../screens/shop2/ShopFeed2Screen';
import { StyleScreen } from '../screens/style/StyleScreen';
import { TodayScreen } from '../screens/today/TodayScreen';
import { Wardrobe2Screen } from '../screens/wardrobe2/Wardrobe2Screen';
import { useProfile } from '../store/profile';
import { warmStyleTab } from '../store/styleTab';
import { warmStylist } from '../store/stylist';
import { useTab2 } from '../store/tab2';
import { color } from '../theme';
import { useRealtime } from '../ws/useRealtime';
import { navigationRef } from './ref';
import { AddDisc, DISC_BELOW_TOP, NOTCH_R, TAB2_ROW, TabBar2, tab2BottomPad } from './TabBar2';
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
  // Бар лежит поверх экранов (выемка под диском, владелец 20.10): вкладка оставляет под него место
  // сама. Лента магазинов заходит под бар на глубину выемки — в зазоре вокруг диска видно фото;
  // у остальных вкладок в выемке их собственный фон.
  const under = keyboardUp ? 0 : barHeight;
  const sceneStyle = { paddingBottom: under, backgroundColor: color.bg };
  const feedSceneStyle = { paddingBottom: keyboardUp ? 0 : barHeight - NOTCH_R, backgroundColor: '#141113' };

  useEffect(() => {
    void useProfile.getState().refresh();
    // Вкладка «Стиль» открывается уже с данными, без смены «пусто» → «собран» (21.10).
    warmStyleTab();
    // Роза Нити на «Стиле» — последняя реплика и точка непрочитанного (волна 4, 6.4).
    warmStylist();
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
        screenOptions={{ headerShown: false, lazy: true, sceneStyle }}
      >
        <Tab.Screen name="Today" component={TodayScreen} options={{ title: 'Сегодня' }} />
        <Tab.Screen name="Wardrobe" component={Wardrobe2Screen} options={{ title: 'Шкаф' }} />
        <Tab.Screen name="Add" component={EmptyAdd} options={{ title: 'Добавить вещь' }} />
        <Tab.Screen name="Style" component={StyleScreen} options={{ title: 'Стиль' }} />
        <Tab.Screen
          name="Shops"
          component={ShopFeed2Screen}
          options={{ title: 'Магазины', sceneStyle: feedSceneStyle }}
        />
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
