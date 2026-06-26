import { useEffect, useState } from 'react';
import { Animated, StyleSheet } from 'react-native';
import type { DimensionValue, StyleProp, ViewStyle } from 'react-native';

import { color, radius } from '../../theme';

interface Props {
  width?: DimensionValue;
  height?: number;
  rounded?: number;
  style?: StyleProp<ViewStyle>;
}

/** A calm pulsing placeholder block (opacity only → native-driven, cheap). */
export function Skeleton({ width = '100%', height = 16, rounded = radius.sm, style }: Props) {
  const [pulse] = useState(() => new Animated.Value(0.5));
  useEffect(() => {
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, { toValue: 1, duration: 700, useNativeDriver: true }),
        Animated.timing(pulse, { toValue: 0.5, duration: 700, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [pulse]);

  return (
    <Animated.View
      style={[styles.base, { width, height, borderRadius: rounded, opacity: pulse }, style]}
    />
  );
}

const styles = StyleSheet.create({
  base: { backgroundColor: color.surfaceSunk },
});
