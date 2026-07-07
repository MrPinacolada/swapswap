import { Ionicons } from '@expo/vector-icons';
import { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';

import { pointsLabel } from '../../lib/format';
import { conditionLabel, defectLabel, distanceLabel } from '../../lib/itemText';
import { canTryOnGroup } from '../../lib/tryon';
import { color, dur, easeOut, font, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';
import { Img } from '../ui/Img';
import { SegmentBar } from './SegmentBar';

// One-time per cold start (ux gate R-7): the first multi-photo card shows a faint left/right
// chevron hint that fades on its own. Module-scoped so it survives remounts but resets on relaunch.
let hintShown = false;

interface Props {
  item: FeedItem;
  /** Active photo (Tinder tap-nav, driven by the deck's tap gesture). Defaults to the first. */
  photoIndex?: number;
  /** True for the top card — gates the one-time tap hint. */
  active?: boolean;
}

/** Big photo-dominant card for the swipe deck. Info sits on a dark bar at the bottom. */
export function SwipeCard({ item, photoIndex = 0, active = false }: Props) {
  const count = item.photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const photo = item.photos[idx];

  // First-session hint: fade two chevrons in the tap zones, then out (R-7). No persistence.
  const hint = useSharedValue(0);
  useEffect(() => {
    if (active && count > 1 && !hintShown) {
      hintShown = true;
      hint.value = 0.72;
      hint.value = withDelay(
        700,
        withTiming(0, {
          duration: dur.d3,
          easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
        }),
      );
    }
  }, [active, count, hint]);
  const hintStyle = useAnimatedStyle(() => ({ opacity: hint.value }));

  return (
    <View style={styles.card}>
      {photo ? (
        <Img uri={photo} style={styles.photo} recyclingKey={`${item.id}-${idx}`} />
      ) : (
        <View style={[styles.photo, styles.photoEmpty]} />
      )}
      <SegmentBar count={count} index={idx} />
      {/* Soft scrim: stacked alphas approximate a gradient (no linear-gradient dep). */}
      <View pointerEvents="none" style={styles.scrim}>
        <View style={[styles.scrimLayer, { height: 190, opacity: 0.1 }]} />
        <View style={[styles.scrimLayer, { height: 130, opacity: 0.16 }]} />
        <View style={[styles.scrimLayer, { height: 84, opacity: 0.22 }]} />
        <View style={[styles.scrimLayer, { height: 44, opacity: 0.3 }]} />
      </View>
      {count > 1 ? (
        <Animated.View pointerEvents="none" style={[styles.hint, hintStyle]}>
          <Ionicons name="chevron-back" size={30} color="rgba(255,255,255,0.82)" />
          <Ionicons name="chevron-forward" size={30} color="rgba(255,255,255,0.82)" />
        </Animated.View>
      ) : null}
      <View style={styles.pointsPill} pointerEvents="none">
        <Text style={styles.pointsText}>{pointsLabel(item.price_points)}</Text>
      </View>
      {/* D-46: try-on affordance on fit-relevant groups. Visual only — the tap is caught by the
          deck's tap gesture (top-right hit-zone), so it never fights the swipe / photo-nav. */}
      {canTryOnGroup(item.group_key) ? (
        <View style={styles.tryOnPill} pointerEvents="none">
          <Ionicons name="shirt-outline" size={20} color={color.white} />
        </View>
      ) : null}
      <View style={styles.info}>
        <Text style={styles.title} numberOfLines={1}>
          {item.title}
        </Text>
        <View style={styles.row}>
          {item.condition ? (
            <View style={styles.chip}>
              <Text style={styles.chipText}>{conditionLabel[item.condition]}</Text>
            </View>
          ) : null}
          {/* B-45: «твой город» (own) избыточен — лента всегда в городе смотрящего; показываем чип
              только когда вещь в СОСЕДНЕМ районе («рядом»), это единственный полезный сигнал. */}
          {item.distance_bucket === 'neighbor' ? (
            <View style={styles.chip}>
              <Text style={styles.chipText}>{distanceLabel[item.distance_bucket]}</Text>
            </View>
          ) : null}
        </View>
        {/* B-05: neuro defect tags + optional note — factual context before a personal pickup. */}
        {item.defect_flags.length > 0 ? (
          <View style={styles.row}>
            {item.defect_flags.map((f) => (
              <View key={f} style={styles.defectChip}>
                <Text style={styles.defectText}>{defectLabel[f] ?? f}</Text>
              </View>
            ))}
          </View>
        ) : null}
        {item.condition_note ? (
          <Text style={styles.note} numberOfLines={1}>
            {item.condition_note}
          </Text>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    flex: 1,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.surface,
    ...shadow.float,
  },
  photo: { flex: 1 },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  scrim: { position: 'absolute', left: 0, right: 0, bottom: 0 },
  scrimLayer: { position: 'absolute', left: 0, right: 0, bottom: 0, backgroundColor: '#1f191e' },
  hint: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    left: 0,
    right: 0,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 18,
  },
  pointsPill: {
    position: 'absolute',
    top: 22,
    left: 14,
    // B-32: deep-rose «Баллы» brand colour so the requested WHITE text reads (≈6:1 AA/AAA); white on
    // the medium accent was only ~3.2:1 (fails AA for this size).
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 7,
    paddingHorizontal: 14,
    zIndex: 3,
  },
  pointsText: { color: color.white, fontFamily: font.bold, fontSize: 14 },
  // D-46 try-on affordance — dark glass (matches the card scrim) so a white glyph reads on any photo.
  tryOnPill: {
    position: 'absolute',
    top: 22,
    right: 14,
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: 'rgba(31,25,30,0.5)',
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 3,
  },
  info: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    padding: 18,
    gap: 10,
  },
  title: { color: color.white, fontFamily: font.bold, fontSize: 22 },
  row: { flexDirection: 'row', gap: 8 },
  chip: { backgroundColor: 'rgba(255,255,255,0.22)', borderRadius: radius.pill, paddingVertical: 5, paddingHorizontal: 12 },
  chipText: { color: color.white, fontSize: 13, fontFamily: font.semibold },
  defectChip: { backgroundColor: 'rgba(0,0,0,0.32)', borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 11 },
  defectText: { color: 'rgba(255,255,255,0.92)', fontSize: 12, fontFamily: font.medium },
  note: { color: 'rgba(255,255,255,0.86)', fontSize: 13, fontFamily: font.regular },
});
