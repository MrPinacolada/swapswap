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

/** A left-swiped item still inside its 72h reclaim window. Photo + title + category pill + a
 * calm countdown, with a small «Вернуть» that un-skips it back into the feed. No points copy
 * here (reclaim is zero-cost). Memoized: the FlatList re-renders only the rows that change. */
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
          <View style={styles.categoryPill}>
            <Text style={styles.categoryText} numberOfLines={1}>
              {item.category_name}
            </Text>
          </View>
          <View style={[styles.timePill, urgent && styles.timePillUrgent]}>
            <Text style={[styles.timeText, urgent && styles.timeTextUrgent]}>
              {hoursLeftLabel(hoursLeft)}
            </Text>
          </View>
        </View>
      </View>

      <Pressable
        style={({ pressed }) => [styles.reclaim, pressed && styles.pressed]}
        onPress={() => onReclaim(item.id)}
        hitSlop={6}
        accessibilityRole="button"
        accessibilityLabel={`Вернуть «${item.title}» в ленту`}
      >
        <Text style={styles.reclaimText}>Вернуть</Text>
      </Pressable>
    </View>
  );
}

export const MissedRow = memo(MissedRowBase);

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    padding: 10,
    gap: 12,
    alignItems: 'center',
    ...shadow.card,
  },
  photo: { width: 64, height: 64, borderRadius: radius.md },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  body: { flex: 1, gap: 6 },
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  metaRow: { flexDirection: 'row', alignItems: 'center', gap: 6, flexWrap: 'wrap' },
  categoryPill: {
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 3,
    paddingHorizontal: 9,
    maxWidth: 130,
  },
  categoryText: { fontFamily: font.medium, fontSize: 12, color: color.muted },
  // Calm by default (sunk track, muted). Under 12h it warms to the accent tint — a nudge, never red.
  timePill: {
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 3,
    paddingHorizontal: 9,
  },
  timePillUrgent: { backgroundColor: color.accentTint },
  timeText: { fontFamily: font.semibold, fontSize: 12, color: color.muted },
  timeTextUrgent: { color: color.accentDeep },
  reclaim: {
    minHeight: 44,
    justifyContent: 'center',
    backgroundColor: color.accent,
    borderRadius: radius.btn,
    paddingHorizontal: 16,
  },
  reclaimText: { color: color.onAccent, fontFamily: font.semibold, fontSize: 14 },
  pressed: { transform: [{ scale: 0.96 }] },
});
