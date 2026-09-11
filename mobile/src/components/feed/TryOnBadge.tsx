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

import { CARD_CHIP_MAX_FONT_SCALE } from '../../lib/narrowLayout';
import { color, font, radius } from '../../theme';

// Warm peach premium accent (theme `onDeepAccent`) — reads on the dark-glass pill over any photo.
const SPARKLE = '#f5c6a6';

/** Тон кадра под бейджем: `dark` — тёмное стекло с белым словом (как было), `light` — светлая
 *  заливка с чернильным. Считается по blurhash'у ВЕРХА фото (`lib/bandLuma`). */
export type TryOnTone = 'dark' | 'light';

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
 *
 * M-04: пилюля БОЛЬШЕ НЕ позиционирует себя сама. Раньше здесь стоял `position: absolute` с
 * top/right, а слева, в такой же абсолютной пилюле, сидели баллы — две абсолютные соседки не
 * знают друг о друге и в узком окне наезжали одна на другую. Теперь обе живут в одном ряду
 * (`justifyContent: 'space-between'`), и наложение стало невозможным как класс, а не
 * маловероятным по арифметике. Координаты при этом те же: ряд стоит на top 22 между полями 14.
 *
 * @param compact — без слова, только рубашка с искрами. Аффорданс держится иконкой: в окне
 * шириной ~194 dp слово «Примерить» физически не соседствует с пилюлей баллов.
 * @param tone — тон кадра ПОД бейджем (см. `lib/bandLuma`). По умолчанию `dark` = прежний вид:
 * тёмное стекло с белым текстом. На светлом фото оно растворялось вместе со словом, поэтому
 * `light` переворачивает материал — светлая заливка с чернильным текстом, тот же силуэт.
 */
export function TryOnBadge({
  compact = false,
  tone = 'dark',
}: {
  compact?: boolean;
  tone?: TryOnTone;
}) {
  const light = tone === 'light';
  const fg = light ? color.ink : color.white;
  return (
    <View
      style={[styles.pill, compact && styles.pillCompact, light && styles.pillLight]}
      pointerEvents="none"
    >
      {compact ? null : (
        <Text
          style={[styles.text, light && styles.textLight]}
          numberOfLines={1}
          maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
        >
          Примерить
        </Text>
      )}
      <Ionicons name="shirt-outline" size={16} color={fg} />
      {/* Sparkles cluster on the shirt icon so the «magic» emanates from it. */}
      <Sparkle pos={{ top: -4, right: 6 }} size={11} delay={0} />
      <Sparkle pos={{ top: 8, right: -4 }} size={9} delay={300} />
      <Sparkle pos={{ bottom: -3, right: 14 }} size={10} delay={560} />
    </View>
  );
}

const styles = StyleSheet.create({
  pill: {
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
    // Ряд ужимает соседа, а не эту пилюлю: она и так на грани минимального тап-таргета.
    flexShrink: 0,
  },
  // Без слова пилюля становится круглой: боковые поля выравниваются под одну иконку.
  pillCompact: { paddingLeft: 9, paddingRight: 9 },
  // Светлый кадр: материал переворачивается. Персиковая обводка остаётся — она и есть «премиум».
  pillLight: { backgroundColor: 'rgba(255,255,255,0.82)' },
  text: { color: color.white, fontFamily: font.semibold, fontSize: 14 },
  textLight: { color: color.ink },
  sparkle: { position: 'absolute' },
});
