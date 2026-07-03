import { Ionicons } from '@expo/vector-icons';
import { memo } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { hoursLeftInWindow, hoursLeftLabel, MISSED_URGENT_HOURS } from '../../lib/missedWindow';
import { color, font, radius, shadow } from '../../theme';
import type { MissedItem } from '../../types/missed';
import { Img } from '../ui/Img';

interface Props {
  item: MissedItem;
  onReclaim: (itemId: number) => void;
}

/**
 * A left-swiped item still inside its 72h reclaim window. B-31 redesign: pulled up to FavoriteCard's
 * calm rhythm — 72px photo, roomy padding, and a single TEXT meta line «category · ⏱ countdown»
 * instead of two competing chunky pills; the reclaim action is now a soft accent-tint «Вернуть» pill
 * (with an undo glyph) rather than a loud solid button bolted to the edge. Countdown warms to the
 * accent under 12h — a nudge, never red. Reclaim is zero-cost, so no points copy. Memoized.
 */
function MissedRowBase({ item, onReclaim }: Props) {
  const hoursLeft = hoursLeftInWindow(item.swiped_left_at);
  const urgent = hoursLeft <= MISSED_URGENT_HOURS;

  return (
    <View style={styles.card}>
      {item.photos[0] ? (
        <Img uri={item.photos[0]} style={styles.photo} recyclingKey={String(item.id)} />
      ) : (
        <View style={[styles.photo, styles.photoEmpty]} />
      )}

      <View style={styles.body}>
        <Text style={styles.title} numberOfLines={1}>
          {item.title}
        </Text>
        <View style={styles.metaRow}>
          <Text style={styles.category} numberOfLines={1}>
            {item.category_name}
          </Text>
          <Text style={styles.sep}>·</Text>
          <Ionicons name="time-outline" size={13} color={urgent ? color.accentDeep : color.muted} />
          <Text style={[styles.time, urgent && styles.timeUrgent]} numberOfLines={1}>
            {hoursLeftLabel(hoursLeft)}
          </Text>
        </View>
      </View>

      <Pressable
        style={({ pressed }) => [styles.reclaim, pressed && styles.pressed]}
        onPress={() => onReclaim(item.id)}
        hitSlop={6}
        accessibilityRole="button"
        accessibilityLabel={`Вернуть «${item.title}» в ленту`}
      >
        <Ionicons name="arrow-undo-outline" size={15} color={color.accentDeep} />
        <Text style={styles.reclaimText}>Вернуть</Text>
      </Pressable>
    </View>
  );
}

export const MissedRow = memo(MissedRowBase);

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    padding: 12,
    gap: 12,
    ...shadow.card,
  },
  photo: { width: 72, height: 72, borderRadius: radius.md },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  body: { flex: 1, gap: 5 },
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  metaRow: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  category: { fontFamily: font.regular, fontSize: 13, color: color.muted, flexShrink: 1 },
  sep: { fontFamily: font.regular, fontSize: 13, color: color.line },
  time: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  timeUrgent: { fontFamily: font.semibold, color: color.accentDeep },
  // Soft «bring it back» affordance — accent-tint pill, not a loud solid CTA (reclaim is low-stakes
  // and reversible). Keeps the ≥44 touch target.
  reclaim: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    minHeight: 44,
    paddingHorizontal: 14,
    backgroundColor: color.accentTint,
    borderRadius: radius.btn,
  },
  reclaimText: { color: color.accentDeep, fontFamily: font.semibold, fontSize: 14 },
  pressed: { opacity: 0.85 },
});
