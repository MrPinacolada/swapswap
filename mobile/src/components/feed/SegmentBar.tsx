import { StyleSheet, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

/** Тон подложки под баром: `dark` — фото тёмное, точки белые (как было всегда); `light` — фото
 *  светлое, точки чернильные. Считается по blurhash'у ВЕРХА кадра (см. `lib/bandLuma`). */
export type SegmentTone = 'dark' | 'light';

interface Props {
  count: number;
  index: number;
  /** Override position (default sits at the top of the photo). */
  style?: StyleProp<ViewStyle>;
  /**
   * Тон кадра под баром. По умолчанию `dark` — ровно прежний вид, поэтому вызовы, которым тон
   * считать неоткуда (детальный экран до загрузки, превью), ничего не меняют.
   *
   * Зачем вообще: на светлом фото (стойка белых рубашек, кадр на простыне) белые точки исчезают
   * бесследно, и человек не знает, что у вещи есть второй кадр. Полоса — единственный признак,
   * что фото листается.
   */
  tone?: SegmentTone;
}

/**
 * B-13: Instagram/Stories-style segment indicator — one bar per photo, the active one filled.
 * Tinder photo-nav affordance (ux gate R-2). Renders nothing for a single photo (R-4): a lone
 * bar is confusing noise. Purely decorative — `pointerEvents="none"` so it never eats a tap.
 */
export function SegmentBar({ count, index, style, tone = 'dark' }: Props) {
  if (count <= 1) return null;
  const light = tone === 'light';
  return (
    <View style={[styles.bar, style]} pointerEvents="none">
      {Array.from({ length: count }).map((_, i) => (
        <View
          key={i}
          style={[
            styles.seg,
            light && styles.segLight,
            i === index && (light ? styles.segActiveLight : styles.segActive),
          ]}
        />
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
  // Чернильный вариант: те же две ступени контраста, что у белого, только в другую сторону.
  segLight: { backgroundColor: 'rgba(39,33,40,0.25)' },
  segActiveLight: { backgroundColor: 'rgba(39,33,40,0.85)' },
});
