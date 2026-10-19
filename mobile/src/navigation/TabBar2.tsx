/**
 * Нижний бар SWAP 2.0 (холст: `Today.dc.html`, `<nav>`; `08-wave1-spec.md` §6):
 * Сегодня · Шкаф · [+ Вещь] · Стиль · Магазины. Подписи 12, активная — `primaryDeep` жирным.
 *
 * Сам бар — только ряд слотов. Диск «+» рисует `AddDisc` абсолютом в обёртке навигатора (как
 * `GiveDisc` классического бара): его верхняя половина торчит над кромкой, а касание в часть вью за
 * границами родителя Android не доставляет. Слот под диском живой и ведёт туда же.
 */
import { Ionicons, MaterialCommunityIcons } from '@expo/vector-icons';
import { useState } from 'react';
import { Animated, Easing, Pressable, StyleSheet, Text, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../lib/haptics';
import { color, dur, easeOut, font } from '../theme';

export type Tab2Name = 'Today' | 'Wardrobe' | 'Add' | 'Style' | 'Shops';

/** Высота ряда без нижнего отступа: 6 сверху + слот 48. */
export const TAB2_ROW = 54;

/** Нижний отступ бара: на холсте 24 при «чёлке» 34; без неё — 10. */
export function tab2BottomPad(insetBottom: number): number {
  return Math.max(insetBottom - 10, 10);
}

const ICONS: Record<Exclude<Tab2Name, 'Add'>, { label: string; on: string; off: string }> = {
  Today: { label: 'Сегодня', on: 'sunny', off: 'sunny-outline' },
  Wardrobe: { label: 'Шкаф', on: 'hanger', off: 'hanger' },
  Style: { label: 'Стиль', on: 'prism', off: 'prism-outline' },
  Shops: { label: 'Магазины', on: 'bag', off: 'bag-outline' },
};

const ORDER: Tab2Name[] = ['Today', 'Wardrobe', 'Add', 'Style', 'Shops'];

function TabIcon({ name, focused, tint }: { name: Exclude<Tab2Name, 'Add'>; focused: boolean; tint: string }) {
  const icon = ICONS[name];
  if (name === 'Wardrobe') return <MaterialCommunityIcons name="hanger" size={24} color={tint} />;
  return (
    <Ionicons
      name={(focused ? icon.on : icon.off) as keyof typeof Ionicons.glyphMap}
      size={24}
      color={tint}
    />
  );
}

interface Props {
  active: Tab2Name;
  onPress: (name: Tab2Name) => void;
  wardrobeBadge?: number;
}

export function TabBar2({ active, onPress, wardrobeBadge = 0 }: Props) {
  const insets = useSafeAreaInsets();
  return (
    <View
      style={[styles.bar, { paddingBottom: tab2BottomPad(insets.bottom) }]}
      accessibilityRole="tablist"
    >
      {ORDER.map((name) => {
        if (name === 'Add') {
          return (
            <Pressable
              key={name}
              style={styles.slot}
              onPress={() => onPress('Add')}
              accessibilityRole="button"
              accessibilityLabel="Добавить вещь"
            />
          );
        }
        const focused = active === name;
        const tint = focused ? color.primaryDeep : color.muted;
        return (
          <Pressable
            key={name}
            style={styles.slot}
            onPress={() => onPress(name)}
            accessibilityRole="tab"
            accessibilityState={{ selected: focused }}
            accessibilityLabel={
              name === 'Wardrobe' && wardrobeBadge > 0
                ? `${ICONS[name].label}, новое: ${wardrobeBadge}`
                : ICONS[name].label
            }
          >
            <View>
              <TabIcon name={name} focused={focused} tint={tint} />
              {name === 'Wardrobe' && wardrobeBadge > 0 ? (
                <View style={styles.badge}>
                  <Text style={styles.badgeText} maxFontSizeMultiplier={1.2}>
                    {wardrobeBadge}
                  </Text>
                </View>
              ) : null}
            </View>
            <Text
              style={[styles.label, { color: tint }, focused && styles.labelOn]}
              numberOfLines={1}
              maxFontSizeMultiplier={1.2}
            >
              {ICONS[name].label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

/** Внешний диаметр кольца вокруг диска (цвет полотна экрана: на «Сегодня» — полосы вещей). */
export const DISC_RING = 58;
const DISC = 50;
/** Диск сидит на кромке: кольцо от −32 до +26 относительно верха бара (холст). */
export const DISC_BELOW_TOP = 26;

/**
 * Диск «+ Вещь»: графит, футболка с плюсом на груди (холст v50, «как в приложении»). Абсолютом
 * в обёртке навигатора; `bottom` считает `TabNavigator2` от высоты бара.
 */
export function AddDisc({ bottom, onPress }: { bottom: number; onPress: () => void }) {
  const reduceMotion = useReducedMotion();
  const [press] = useState(() => new Animated.Value(0));
  const animate = (to: number): void => {
    Animated.timing(press, {
      toValue: to,
      duration: dur.d1,
      easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
      useNativeDriver: true,
    }).start();
  };
  const pressStyle = reduceMotion
    ? { opacity: press.interpolate({ inputRange: [0, 1], outputRange: [1, 0.75] }) }
    : { transform: [{ scale: press.interpolate({ inputRange: [0, 1], outputRange: [1, 0.92] }) }] };
  return (
    <View pointerEvents="box-none" style={[styles.discHost, { bottom }]}>
      <View style={styles.ring} />
      <Pressable
        onPressIn={() => animate(1)}
        onPressOut={() => animate(0)}
        onPress={() => {
          haptics.tick();
          onPress();
        }}
        hitSlop={4}
        accessibilityRole="button"
        accessibilityLabel="Добавить вещь"
        accessibilityHint="Снять, из галереи или из сохранённого"
      >
        <Animated.View style={[styles.disc, pressStyle]}>
          <Ionicons name="shirt" size={26} color={color.surface} />
          <View style={styles.plusH} />
          <View style={styles.plusV} />
        </Animated.View>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    paddingTop: 6,
    paddingHorizontal: 8,
    backgroundColor: color.surface,
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
  slot: {
    flex: 1,
    minHeight: 48,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 3,
  },
  label: { fontFamily: font.medium, fontSize: 12, lineHeight: 14 },
  labelOn: { fontFamily: font.bold },
  badge: {
    position: 'absolute',
    top: -4,
    right: -9,
    minWidth: 18,
    height: 18,
    paddingHorizontal: 5,
    borderRadius: 9,
    backgroundColor: color.accentDeep,
    borderWidth: 1.5,
    borderColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgeText: { fontFamily: font.bold, fontSize: 11, lineHeight: 13, color: color.white },
  discHost: {
    position: 'absolute',
    left: '50%',
    width: DISC_RING,
    height: DISC_RING,
    marginLeft: -DISC_RING / 2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ring: {
    position: 'absolute',
    width: DISC_RING,
    height: DISC_RING,
    borderRadius: DISC_RING / 2,
    backgroundColor: color.bg,
  },
  disc: {
    width: DISC,
    height: DISC,
    borderRadius: DISC / 2,
    borderWidth: 3,
    borderColor: color.surface,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 0,
  },
  // Плюс на груди: центр тела футболки у глифа `shirt` чуть ниже центра диска.
  plusH: {
    position: 'absolute',
    width: 10,
    height: 2,
    borderRadius: 1,
    backgroundColor: color.btnBg,
    transform: [{ translateY: 3 }],
  },
  plusV: {
    position: 'absolute',
    width: 2,
    height: 10,
    borderRadius: 1,
    backgroundColor: color.btnBg,
    transform: [{ translateY: 3 }],
  },
});
