/**
 * Нижний бар SWAP 2.0 (холст: `Today.dc.html`, `<nav>`; `08-wave1-spec.md` §6):
 * Сегодня · Шкаф · [+ Вещь] · Стиль · Магазины. Подписи 12, активная — `primaryDeep` жирным.
 *
 * Сам бар — ряд слотов на полотне с вырезом. Диск «+» рисует `AddDisc` абсолютом в обёртке
 * навигатора (как `GiveDisc` классического бара): его верхняя половина торчит над кромкой, а касание
 * в часть вью за границами родителя Android не доставляет. Слот под диском живой и ведёт туда же.
 *
 * Вырез (владелец 20.10: «в самом прямоугольнике навбара выемка под кнопку, в которой она парит»):
 * бар лежит поверх экранов, в кромке полукруглая выемка радиусом `NOTCH_R`, диск висит в ней с
 * зазором, сквозь зазор видно экран. Полотно собрано из вью (без SVG): слева и справа от выреза,
 * под ним и «плечи» над дугой — кольцо, срезанное квадратом.
 */
import { Ionicons, MaterialCommunityIcons } from '@expo/vector-icons';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Animated, Easing, Pressable, StyleSheet, View, type StyleProp, type ViewStyle } from 'react-native';
import Reanimated, {
  Easing as REasing,
  interpolateColor,
  makeMutable,
  useAnimatedStyle,
  useReducedMotion,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../lib/haptics';

import { StyleTabIcon } from './StyleTabIcon';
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

/** Диск «+» и выемка под ним: диск 50, зазор 4 по кругу (владелец 20.10: «слишком много
 *  воздуха» при 6). Центр диска — на кромке бара. */
const DISC = 50;
const NOTCH_GAP = 4;
export const NOTCH_R = DISC / 2 + NOTCH_GAP;
/**
 * Плечи выемки: кромка уходит в вырез дугой радиуса FILLET, касательной и к кромке, и к окружности
 * выреза (центр плеча на расстоянии R + f от центра выреза). `SHOULDER_X` — где плечо касается
 * кромки, `TOUCH_Y` — высота точки касания с вырезом: в ней одна дуга переходит в другую без
 * ступеньки.
 */
const FILLET = 10;
const SHOULDER_X = Math.sqrt((NOTCH_R + FILLET) ** 2 - FILLET ** 2);
const TOUCH_Y = (FILLET * NOTCH_R) / (NOTCH_R + FILLET);
/** Кольцо закрашивает всё вне выреза в полосе под плечами: внешний радиус до её дальних углов. */
const SHOULDER_W = Math.ceil(Math.hypot(SHOULDER_X, NOTCH_R) - NOTCH_R) + 2;

/**
 * Тон бара по вкладке, как на холсте: на ленте магазинов бар тёмный и сливается с её сценой
 * (`Feed.dc.html`: `#141113`, кромка белая .08, подписи белые .62, активная белая жирная, диск
 * светлый); на остальных — светлый с графитовым диском.
 */
export type BarTone = 'light' | 'dark';
const TONE: Record<BarTone, { bg: string; edge: string; off: string; on: string }> = {
  light: { bg: color.surface, edge: color.line, off: color.muted, on: color.primaryDeep },
  dark: { bg: '#141113', edge: 'rgba(255,255,255,0.08)', off: 'rgba(255,255,255,0.62)', on: color.white },
};

export function barToneOf(tab: Tab2Name): BarTone {
  return tab === 'Shops' ? 'dark' : 'light';
}

/**
 * Тон бара: 0 — светлый, 1 — тёмный. Одна величина на бар и диск (владелец 20.10: «смена цветов
 * плавная и не моргает»): заливка, кромка, подписи, иконки и диск перетекают синхронно, на
 * UI-потоке. Меняет её только `TabBar2` по активной вкладке.
 */
const toneP = makeMutable(0);
const TONE_MS = 240;
const TONE_EASE = REasing.bezier(...easeOut);
const L = TONE.light;
const D = TONE.dark;

type Paint = 'bg' | 'border' | 'line';

/** Кусок полотна, цвет которого перетекает с тоном. */
function Tinted({ paint, style, children }: { paint: Paint; style: StyleProp<ViewStyle>; children?: ReactNode }) {
  const tinted = useAnimatedStyle(() => {
    const p = toneP.get();
    if (paint === 'bg') return { backgroundColor: interpolateColor(p, [0, 1], [L.bg, D.bg]) };
    if (paint === 'border') return { borderColor: interpolateColor(p, [0, 1], [L.bg, D.bg]) };
    return { borderColor: interpolateColor(p, [0, 1], [L.edge, D.edge]) };
  });
  return <Reanimated.View style={[style, tinted]}>{children}</Reanimated.View>;
}

/** Кромка-прямая: заливка цветом кромки. */
function EdgeLine({ style }: { style: StyleProp<ViewStyle> }) {
  const tinted = useAnimatedStyle(() => ({
    backgroundColor: interpolateColor(toneP.get(), [0, 1], [L.edge, D.edge]),
  }));
  return <Reanimated.View style={[style, tinted]} />;
}

/**
 * Полотно бара с выемкой посередине кромки. Материал: слева и справа от плеч, четверти круга плеч,
 * полоса под плечами (кольцо вне выреза) и низ под вырезом. Кромка — прямые, дуги плеч до точки
 * касания и дуга выреза от неё.
 */
function BarCanvas() {
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      <Tinted paint="bg" style={[styles.fill, styles.fillLeft]} />
      <Tinted paint="bg" style={[styles.fill, styles.fillRight]} />
      <Tinted paint="bg" style={[styles.fill, styles.filletLeft]} />
      <Tinted paint="bg" style={[styles.fill, styles.filletRight]} />
      <View style={styles.shoulders}>
        <Tinted paint="border" style={styles.shoulderRing} />
      </View>
      <Tinted paint="bg" style={[styles.fill, styles.fillUnder]} />
      <View style={[styles.filletLineBox, styles.filletLineLeft]}>
        <Tinted paint="line" style={[styles.filletLine, styles.filletLineCircleLeft]} />
      </View>
      <View style={[styles.filletLineBox, styles.filletLineRight]}>
        <Tinted paint="line" style={[styles.filletLine, styles.filletLineCircleRight]} />
      </View>
      <View style={styles.arcBox}>
        <Tinted paint="line" style={styles.arc} />
      </View>
      <EdgeLine style={[styles.edge, styles.edgeLeft]} />
      <EdgeLine style={[styles.edge, styles.edgeRight]} />
    </View>
  );
}

/** Глиф вкладки цветом `tint`. */
function Glyph({ name, focused, tint }: { name: Exclude<Tab2Name, 'Add'>; focused: boolean; tint: string }) {
  const icon = ICONS[name];
  if (name === 'Wardrobe') return <MaterialCommunityIcons name="hanger" size={24} color={tint} />;
  return (
    <Ionicons name={(focused ? icon.on : icon.off) as keyof typeof Ionicons.glyphMap} size={24} color={tint} />
  );
}

/**
 * Иконка вкладки: глиф цвета светлого тона и поверх него цвета тёмного, тон — прозрачностью
 * верхнего (цвет самого глифа анимацией не перекрасить).
 */
function TabIcon({ name, focused }: { name: Exclude<Tab2Name, 'Add'>; focused: boolean }) {
  const top = useAnimatedStyle(() => ({ opacity: toneP.get() }));
  // «Стиль» — искры: призма на 24 pt читалась пирамидкой (владелец 21.10).
  if (name === 'Style') {
    return <StyleTabIcon focused={focused} light={focused ? L.on : L.off} dark={focused ? D.on : D.off} tone={toneP} />;
  }
  return (
    <View>
      <Glyph name={name} focused={focused} tint={focused ? L.on : L.off} />
      <Reanimated.View style={[StyleSheet.absoluteFill, top]}>
        <Glyph name={name} focused={focused} tint={focused ? D.on : D.off} />
      </Reanimated.View>
    </View>
  );
}

function TabLabel({ text, focused }: { text: string; focused: boolean }) {
  const tinted = useAnimatedStyle(
    () => ({
      color: interpolateColor(toneP.get(), [0, 1], focused ? [L.on, D.on] : [L.off, D.off]),
    }),
    [focused],
  );
  return (
    <Reanimated.Text
      style={[styles.label, focused && styles.labelOn, tinted]}
      numberOfLines={1}
      maxFontSizeMultiplier={1.2}
    >
      {text}
    </Reanimated.Text>
  );
}

interface Props {
  active: Tab2Name;
  onPress: (name: Tab2Name) => void;
  wardrobeBadge?: number;
}

export function TabBar2({ active, onPress, wardrobeBadge = 0 }: Props) {
  const insets = useSafeAreaInsets();
  const reduce = useReducedMotion();
  const tone = barToneOf(active);
  // Первый показ бара — сразу нужным тоном (без проявления при старте на ленте); дальше перетекает.
  const shown = useRef(false);
  useEffect(() => {
    const v = tone === 'dark' ? 1 : 0;
    if (!shown.current || reduce) {
      shown.current = true;
      toneP.set(v);
      return;
    }
    toneP.set(withTiming(v, { duration: TONE_MS, easing: TONE_EASE }));
  }, [tone, reduce]);
  return (
    <View
      style={[styles.bar, { paddingBottom: tab2BottomPad(insets.bottom) }]}
      accessibilityRole="tablist"
    >
      <BarCanvas />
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
              <TabIcon name={name} focused={focused} />
              {name === 'Wardrobe' && wardrobeBadge > 0 ? (
                <Tinted paint="border" style={styles.badge}>
                  <Reanimated.Text style={styles.badgeText} maxFontSizeMultiplier={1.2}>
                    {wardrobeBadge}
                  </Reanimated.Text>
                </Tinted>
              ) : null}
            </View>
            <TabLabel text={ICONS[name].label} focused={focused} />
          </Pressable>
        );
      })}
    </View>
  );
}

/** Центр диска на кромке бара: половина диска над кромкой, половина в выемке. */
export const DISC_BELOW_TOP = DISC / 2;

/**
 * Диск «+ Вещь»: графит, футболка с плюсом на груди (холст v50, «как в приложении»). Абсолютом
 * в обёртке навигатора; `bottom` считает `TabNavigator2` от высоты бара.
 */
export function AddDisc({ bottom, onPress }: { bottom: number; onPress: () => void }) {
  // На тёмном баре диск светлый с тёмной футболкой (холст `Feed`), на светлом — графитовый;
  // перетекает вместе с баром (`toneP`).
  const discTint = useAnimatedStyle(() => ({
    backgroundColor: interpolateColor(toneP.get(), [0, 1], [color.btnBg, color.surface]),
  }));
  const plusH = useAnimatedStyle(() => ({
    backgroundColor: interpolateColor(toneP.get(), [0, 1], [color.btnBg, color.surface]),
  }));
  const plusV = useAnimatedStyle(() => ({
    backgroundColor: interpolateColor(toneP.get(), [0, 1], [color.btnBg, color.surface]),
  }));
  const darkShirt = useAnimatedStyle(() => ({ opacity: toneP.get() }));
  const lightShirt = useAnimatedStyle(() => ({ opacity: 1 - toneP.get() }));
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
        <Animated.View style={[styles.disc, styles.discLift, pressStyle]}>
          <Reanimated.View style={[styles.discFace, discTint]}>
            <Reanimated.View style={[styles.discShirt, lightShirt]}>
              <Ionicons name="shirt" size={26} color={color.surface} />
            </Reanimated.View>
            <Reanimated.View style={[styles.discShirt, darkShirt]}>
              <Ionicons name="shirt" size={26} color={color.btnBg} />
            </Reanimated.View>
            <Reanimated.View style={[styles.plusH, plusH]} />
            <Reanimated.View style={[styles.plusV, plusV]} />
          </Reanimated.View>
        </Animated.View>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  // Бар лежит поверх экранов (вкладки сами оставляют под него место, `TabNavigator2`); полотно
  // рисует `BarCanvas`, кромка 1 pt входит в высоту (`TAB2_ROW + отступ + 1`).
  bar: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    flexDirection: 'row',
    alignItems: 'flex-start',
    paddingTop: 7,
    paddingHorizontal: 8,
  },
  // Полотно с выемкой (цвета — по тону, `BarCanvas`). Начало координат — середина кромки (cx, 0).
  fill: { position: 'absolute' },
  fillLeft: { left: 0, top: 0, bottom: 0, right: '50%', marginRight: SHOULDER_X },
  fillRight: { right: 0, top: 0, bottom: 0, left: '50%', marginLeft: SHOULDER_X },
  // Четверть круга плеча: центр (∓SHOULDER_X, FILLET), скруглён внутренний верхний угол.
  filletLeft: {
    top: 0,
    left: '50%',
    marginLeft: -SHOULDER_X,
    width: FILLET,
    height: FILLET,
    borderTopRightRadius: FILLET,
  },
  filletRight: {
    top: 0,
    left: '50%',
    marginLeft: SHOULDER_X - FILLET,
    width: FILLET,
    height: FILLET,
    borderTopLeftRadius: FILLET,
  },
  // Полоса FILLET…R под плечами: кольцо с внутренним радиусом R закрашивает всё вне выреза.
  shoulders: {
    position: 'absolute',
    top: FILLET,
    left: '50%',
    width: SHOULDER_X * 2,
    height: NOTCH_R - FILLET,
    marginLeft: -SHOULDER_X,
    overflow: 'hidden',
  },
  shoulderRing: {
    position: 'absolute',
    left: SHOULDER_X - NOTCH_R - SHOULDER_W,
    top: -FILLET - NOTCH_R - SHOULDER_W,
    width: (NOTCH_R + SHOULDER_W) * 2,
    height: (NOTCH_R + SHOULDER_W) * 2,
    borderRadius: NOTCH_R + SHOULDER_W,
    borderWidth: SHOULDER_W,
  },
  fillUnder: { top: NOTCH_R, bottom: 0, left: '50%', width: SHOULDER_X * 2, marginLeft: -SHOULDER_X },
  // Кромка: дуга плеча от кромки до точки касания (окно 0…TOUCH_Y)…
  filletLineBox: { position: 'absolute', top: 0, width: FILLET, height: TOUCH_Y + 0.5, overflow: 'hidden' },
  filletLineLeft: { left: '50%', marginLeft: -SHOULDER_X },
  filletLineRight: { left: '50%', marginLeft: SHOULDER_X - FILLET },
  filletLine: {
    position: 'absolute',
    top: 0,
    width: FILLET * 2,
    height: FILLET * 2,
    borderRadius: FILLET,
    borderWidth: 1,
  },
  filletLineCircleLeft: { left: -FILLET },
  filletLineCircleRight: { left: 0 },
  // …и дуга выреза от точки касания вниз (окно TOUCH_Y…R).
  arcBox: {
    position: 'absolute',
    top: TOUCH_Y,
    left: '50%',
    width: NOTCH_R * 2,
    height: NOTCH_R - TOUCH_Y + 1,
    marginLeft: -NOTCH_R,
    overflow: 'hidden',
  },
  arc: {
    position: 'absolute',
    left: 0,
    top: -TOUCH_Y - NOTCH_R,
    width: NOTCH_R * 2,
    height: NOTCH_R * 2,
    borderRadius: NOTCH_R,
    borderWidth: 1,
  },
  edge: { position: 'absolute', top: 0, height: 1 },
  edgeLeft: { left: 0, right: '50%', marginRight: SHOULDER_X },
  edgeRight: { right: 0, left: '50%', marginLeft: SHOULDER_X },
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
    width: DISC,
    height: DISC,
    marginLeft: -DISC / 2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Диск парит в выемке без кольца-подложки; лёгкая тень отрыва держит его и над светлым фото.
  disc: {
    width: DISC,
    height: DISC,
    borderRadius: DISC / 2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  discLift: { boxShadow: '0 3px 10px rgba(20,17,19,0.22)' },
  discFace: {
    width: DISC,
    height: DISC,
    borderRadius: DISC / 2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  discShirt: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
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
