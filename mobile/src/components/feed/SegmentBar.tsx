import { StyleSheet, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

interface Props {
  count: number;
  index: number;
  /** Override position (default sits at the top of the photo). */
  style?: StyleProp<ViewStyle>;
}

/**
 * B-13: Instagram/Stories-style segment indicator — one bar per photo, the active one filled.
 * Tinder photo-nav affordance (ux gate R-2). Renders nothing for a single photo (R-4): a lone
 * bar is confusing noise. Purely decorative — `pointerEvents="none"` so it never eats a tap.
 */
export function SegmentBar({ count, index, style }: Props) {
  if (count <= 1) return null;
  return (
    <View style={[styles.bar, style]} pointerEvents="none">
      {Array.from({ length: count }).map((_, i) => (
        <View key={i} style={[styles.seg, i === index && styles.segActive]} />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    position: 'absolute',
    top: 12,
    left: 10,
    right: 10,
    flexDirection: 'row',
    gap: 4,
    zIndex: 2,
  },
  seg: { flex: 1, height: 3, borderRadius: 2, backgroundColor: 'rgba(255,255,255,0.38)' },
  segActive: { backgroundColor: 'rgba(255,255,255,0.95)' },
});
