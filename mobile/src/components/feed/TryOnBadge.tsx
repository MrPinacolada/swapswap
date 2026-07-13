import { Ionicons } from '@expo/vector-icons';
import { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { ViewStyle } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';

import { color, font, radius } from '../../theme';

// Warm peach premium accent (theme `onDeepAccent`) — reads on the dark-glass pill over any photo.
const SPARKLE = '#f5c6a6';

/** One twinkling star: fades + scales + rotates in a staggered loop, so a cluster shimmers. */
function Sparkle({ pos, size, delay }: { pos: ViewStyle; size: number; delay: number }) {
  const t = useSharedValue(0);
  useEffect(() => {
    t.value = withDelay(
      delay,
      withRepeat(
        withSequence(
          withTiming(1, { duration: 620, easing: Easing.out(Easing.quad), reduceMotion: ReduceMotion.System }),
          withTiming(0, { duration: 640, easing: Easing.in(Easing.quad), reduceMotion: ReduceMotion.System }),
        ),
        -1,
        false,
      ),
    );
  }, [t, delay]);
  const style = useAnimatedStyle(() => ({
    opacity: 0.2 + t.value * 0.8,
    transform: [{ scale: 0.5 + t.value * 0.6 }, { rotate: `${t.value * 30}deg` }],
  }));
  return (
    <Animated.View style={[styles.sparkle, pos, style]} pointerEvents="none">
      <Ionicons name="sparkles" size={size} color={SPARKLE} />
    </Animated.View>
  );
}

/**
 * Premium «Примерить» affordance (D-46 — будущая платная фича). Dark-glass pill with a warm peach
 * hairline + a shimmer of stars around the shirt icon, so it reads as a treat, not a plain control.
 * Visual only (pointerEvents none): the tap is caught by the deck gesture (SwipeDeck try-on hit-zone),
 * so the shimmer never fights the swipe / photo-nav. reduce-motion freezes the twinkle.
 */
export function TryOnBadge() {
  return (
    <View style={styles.pill} pointerEvents="none">
      <Text style={styles.text}>Примерить</Text>
      <Ionicons name="shirt-outline" size={16} color={color.white} />
      {/* Sparkles cluster on the shirt icon so the «magic» emanates from it. */}
      <Sparkle pos={{ top: -4, right: 6 }} size={11} delay={0} />
      <Sparkle pos={{ top: 8, right: -4 }} size={9} delay={300} />
      <Sparkle pos={{ bottom: -3, right: 14 }} size={10} delay={560} />
    </View>
  );
}

const styles = StyleSheet.create({
  pill: {
    position: 'absolute',
    top: 22,
    right: 14,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    // Match the «баллы» chip: same paddingVertical + pill radius → same height (~32px), not bulky.
    paddingVertical: 7,
    paddingLeft: 13,
    paddingRight: 12,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(31,25,30,0.5)',
    borderWidth: 1,
    borderColor: 'rgba(245,198,166,0.55)', // warm peach hairline — a subtle «premium» frame
    zIndex: 3,
  },
  text: { color: color.white, fontFamily: font.semibold, fontSize: 14 },
  sparkle: { position: 'absolute' },
});
