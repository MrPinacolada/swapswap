/**
 * Значок вкладки «Стиль» — искры (владелец 21.10: призма на 24 pt читалась пирамидкой, «сделай
 * красивое»). Искры — общий знак обоих героев вкладки: мудборда и звёзд.
 *
 * Неактивна — контурная звезда ✧ и две маленькие искры приглушённым цветом. Открыта — звезда
 * заполняется, за ней мягкое свечение цвета вкладки, три искры мерцают вразнобой (размер и
 * яркость, большая чуть поворачивается). Ушла — мерцание останавливается (батарея). «Уменьшение
 * движения» — искры просто горят.
 *
 * Символы ✦ / ✧ текстом, как искры неба онбординга (`NightSky`): на iOS это не эмодзи. Без SVG.
 */
import { useEffect } from 'react';
import { StyleSheet, View } from 'react-native';
import Reanimated, {
  cancelAnimation,
  Easing,
  interpolate,
  interpolateColor,
  ReduceMotion,
  type SharedValue,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';

const ACCENT_GLOW = 'rgba(155,58,87,0.22)';
const TWINKLE_MS = 2200;

/** Большая звезда и две искры в квадрате 24. */
const SPARKS = [
  { size: 21, left: 0, top: 3, phase: 0, big: true },
  { size: 10, left: 15, top: -2, phase: 0.36, big: false },
  { size: 8, left: 17.5, top: 14, phase: 0.7, big: false },
];

interface Props {
  focused: boolean;
  /** Цвет на светлом и на тёмном баре; между ними — `tone` (0 светлый, 1 тёмный). */
  light: string;
  dark: string;
  tone: SharedValue<number>;
}

export function StyleTabIcon({ focused, light, dark, tone }: Props) {
  const reduce = useReducedMotion();
  const on = useSharedValue(focused ? 1 : 0);
  const wave = useSharedValue(0);

  useEffect(() => {
    on.set(
      withTiming(focused ? 1 : 0, {
        duration: focused ? 420 : 180,
        easing: Easing.out(Easing.cubic),
        reduceMotion: ReduceMotion.System,
      }),
    );
    if (focused && !reduce) {
      wave.set(0);
      wave.set(withRepeat(withTiming(1, { duration: TWINKLE_MS, easing: Easing.linear }), -1, false));
    } else {
      cancelAnimation(wave);
    }
  }, [focused, reduce, on, wave]);

  const glow = useAnimatedStyle(() => ({
    opacity: on.get(),
    transform: [{ scale: interpolate(on.get(), [0, 1], [0.6, 1]) }],
  }));

  return (
    <View
      pointerEvents="none"
      style={styles.box}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      <Reanimated.View style={[styles.glow, glow]} />
      {SPARKS.map((s, i) => (
        <Spark
          key={i}
          {...s}
          focused={focused}
          on={on}
          wave={wave}
          still={reduce}
          light={light}
          dark={dark}
          tone={tone}
        />
      ))}
    </View>
  );
}

function Spark({
  size,
  left,
  top,
  phase,
  big,
  focused,
  on,
  wave,
  still,
  light,
  dark,
  tone,
}: {
  size: number;
  left: number;
  top: number;
  phase: number;
  big: boolean;
  focused: boolean;
  on: SharedValue<number>;
  wave: SharedValue<number>;
  still: boolean;
  light: string;
  dark: string;
  tone: SharedValue<number>;
}) {
  const style = useAnimatedStyle(() => {
    const pulse = still ? 1 : 0.5 + 0.5 * Math.sin(2 * Math.PI * (wave.get() - phase));
    const lit = on.get();
    // Открыта — мерцает; закрыта — маленькие искры приглушены.
    const scale = big ? 0.94 + 0.08 * pulse * lit : (0.75 + 0.25 * lit) * (0.8 + 0.2 * pulse);
    const opacity = big ? 1 : interpolate(lit, [0, 1], [0.55, 0.55 + 0.45 * pulse]);
    const rotate = big ? `${(pulse - 0.5) * 8 * lit}deg` : '0deg';
    return {
      color: interpolateColor(tone.get(), [0, 1], [light, dark]),
      opacity,
      transform: [{ scale }, { rotate }],
    };
  }, [light, dark, big, still]);
  return (
    <Reanimated.Text
      allowFontScaling={false}
      style={[styles.spark, { fontSize: size, lineHeight: size, width: size + 4, left, top }, style]}
    >
      {big && !focused ? '✧' : '✦'}
    </Reanimated.Text>
  );
}

const styles = StyleSheet.create({
  box: { width: 24, height: 24, overflow: 'visible' },
  glow: {
    position: 'absolute',
    left: -7,
    top: -5,
    width: 34,
    height: 34,
    borderRadius: 17,
    experimental_backgroundImage: `radial-gradient(circle closest-side, ${ACCENT_GLOW}, rgba(155,58,87,0))`,
  },
  spark: { position: 'absolute', textAlign: 'center', includeFontPadding: false },
});
