import { useEffect, useState } from 'react';
import { Animated, StyleSheet } from 'react-native';
import type { DimensionValue, StyleProp, ViewStyle } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';

import { color, radius } from '../../theme';

interface Props {
  width?: DimensionValue;
  // DimensionValue, а не number: скелетон ожидания фона в гардеробе растягивается на всю область
  // кадра («100%»), как и по ширине.
  height?: DimensionValue;
  rounded?: number;
  style?: StyleProp<ViewStyle>;
}

/** A calm pulsing placeholder block (opacity only → native-driven, cheap).
 *  Reduce-motion → статичные 0.7, без цикла: скелетон ожидания фона в гардеробе висит 20–30 с,
 *  и бесконечная пульсация на такой срок ломала бы контракт, который остальной экран держит
 *  (ревью 2026-09-04). Одна точка — чинит все вызовы по приложению. */
export function Skeleton({ width = '100%', height = 16, rounded = radius.sm, style }: Props) {
  const reduceMotion = useReducedMotion();
  const [pulse] = useState(() => new Animated.Value(0.5));
  useEffect(() => {
    if (reduceMotion) {
      pulse.setValue(0.7);
      return;
    }
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, { toValue: 1, duration: 700, useNativeDriver: true }),
        Animated.timing(pulse, { toValue: 0.5, duration: 700, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [pulse, reduceMotion]);

  return (
    <Animated.View
      style={[styles.base, { width, height, borderRadius: rounded, opacity: pulse }, style]}
    />
  );
}

const styles = StyleSheet.create({
  base: { backgroundColor: color.surfaceSunk },
});
