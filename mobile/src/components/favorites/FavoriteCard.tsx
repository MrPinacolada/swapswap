import { Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { pointsLabel } from '../../lib/format';
import { conditionLabel, distanceLabel } from '../../lib/itemText';
import { color, font, radius, shadow } from '../../theme';
import type { FavoriteItem, FavoriteState } from '../../types/favorite';

const BADGE: Partial<Record<FavoriteState, { label: string; bg: string; fg: string }>> = {
  pending: { label: 'На рассмотрении', bg: color.surfaceSunk, fg: color.muted },
  reserved: { label: 'Забронировано', bg: color.surfaceSunk, fg: color.muted },
  gone: { label: 'Отдано', bg: color.surfaceSunk, fg: color.muted },
  mine: { label: 'Ты запросила', bg: color.accentTint, fg: color.accentDeep },
};

interface Props {
  item: FavoriteItem;
  onRequest: (itemId: number) => void;
  onRemove: (itemId: number) => void;
}

/**
 * A favorited item (B-11 redesign): photo + a truncating meta block + ONE primary action
 * («Хочу забрать» when available, else a status badge), vertically centered. «Убрать» moved to
 * an unobtrusive corner ✕ so it no longer stacks under the button and crowds the text.
 */
export function FavoriteCard({ item, onRequest, onRemove }: Props) {
  const badge = BADGE[item.state];
  const available = item.state === 'available';
  return (
    <View style={[styles.card, item.state === 'gone' && styles.dimmed]}>
      {item.photos[0] ? (
        <Image source={{ uri: item.photos[0] }} style={styles.photo} />
      ) : (
        <View style={[styles.photo, styles.photoEmpty]} />
      )}

      <View style={styles.body}>
        <Text style={styles.title} numberOfLines={1}>
          {item.title}
        </Text>
        <Text style={styles.meta} numberOfLines={1}>
          <Text style={styles.price}>{pointsLabel(item.price_points)}</Text>
          {item.condition ? `  ·  ${conditionLabel[item.condition]}` : ''}
        </Text>
        <Text style={styles.distance} numberOfLines={1}>
          {distanceLabel[item.distance_bucket]}
        </Text>
      </View>

      {available ? (
        <Pressable
          style={({ pressed }) => [styles.take, pressed && styles.pressed]}
          onPress={() => onRequest(item.item_id)}
        >
          <Text style={styles.takeText}>Хочу забрать</Text>
        </Pressable>
      ) : badge ? (
        <View style={[styles.badge, { backgroundColor: badge.bg }]}>
          <Text style={[styles.badgeText, { color: badge.fg }]}>{badge.label}</Text>
        </View>
      ) : null}

      {available ? (
        <Pressable
          style={styles.removeCorner}
          hitSlop={10}
          onPress={() => onRemove(item.item_id)}
          accessibilityRole="button"
          accessibilityLabel="Убрать из избранного"
        >
          <View style={[styles.removeBar, { transform: [{ rotate: '45deg' }] }]} />
          <View style={[styles.removeBar, { transform: [{ rotate: '-45deg' }] }]} />
        </Pressable>
      ) : null}
    </View>
  );
}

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
  dimmed: { opacity: 0.55 },
  photo: { width: 72, height: 72, borderRadius: radius.md },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  body: { flex: 1, gap: 4 },
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  meta: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  price: { fontFamily: font.bold, fontSize: 14, color: color.accentDeep },
  distance: { fontFamily: font.regular, fontSize: 12, color: color.muted },
  take: { backgroundColor: color.accent, borderRadius: radius.btn, paddingVertical: 10, paddingHorizontal: 16 },
  takeText: { color: color.onAccent, fontFamily: font.semibold, fontSize: 14 },
  pressed: { transform: [{ scale: 0.96 }] },
  badge: { borderRadius: radius.pill, paddingVertical: 7, paddingHorizontal: 12 },
  badgeText: { fontFamily: font.semibold, fontSize: 13 },
  // «Убрать» — unobtrusive ✕ in the corner, off the primary-action column.
  removeCorner: {
    position: 'absolute',
    top: 6,
    right: 6,
    width: 22,
    height: 22,
    alignItems: 'center',
    justifyContent: 'center',
  },
  removeBar: { position: 'absolute', width: 12, height: 1.6, borderRadius: 1, backgroundColor: color.muted },
});
