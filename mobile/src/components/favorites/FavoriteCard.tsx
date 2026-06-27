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

/** A favorited item: photo + meta + a state-driven action (request, or a badge). */
export function FavoriteCard({ item, onRequest, onRemove }: Props) {
  const badge = BADGE[item.state];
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
        <View style={styles.meta}>
          <Text style={styles.price}>{pointsLabel(item.price_points)}</Text>
          {item.condition ? <Text style={styles.metaText}> · {conditionLabel[item.condition]}</Text> : null}
        </View>
        <Text style={styles.distance}>{distanceLabel[item.distance_bucket]}</Text>
      </View>
      <View style={styles.action}>
        {item.state === 'available' ? (
          <>
            <Pressable
              style={({ pressed }) => [styles.take, pressed && styles.pressed]}
              onPress={() => onRequest(item.item_id)}
            >
              <Text style={styles.takeText}>Хочу забрать</Text>
            </Pressable>
            <Pressable hitSlop={8} onPress={() => onRemove(item.item_id)}>
              <Text style={styles.remove}>Убрать</Text>
            </Pressable>
          </>
        ) : badge ? (
          <View style={[styles.badge, { backgroundColor: badge.bg }]}>
            <Text style={[styles.badgeText, { color: badge.fg }]}>{badge.label}</Text>
          </View>
        ) : null}
      </View>
    </View>
  );
}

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
  dimmed: { opacity: 0.55 },
  photo: { width: 64, height: 64, borderRadius: radius.md },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  body: { flex: 1, gap: 3 },
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  meta: { flexDirection: 'row', alignItems: 'center' },
  price: { fontFamily: font.bold, fontSize: 14, color: color.accentDeep },
  metaText: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  distance: { fontFamily: font.regular, fontSize: 12, color: color.muted },
  action: { alignItems: 'flex-end', gap: 6 },
  take: { backgroundColor: color.accent, borderRadius: radius.btn, paddingVertical: 9, paddingHorizontal: 14 },
  takeText: { color: color.onAccent, fontFamily: font.semibold, fontSize: 14 },
  pressed: { transform: [{ scale: 0.96 }] },
  remove: { color: color.muted, fontFamily: font.medium, fontSize: 12 },
  badge: { borderRadius: radius.pill, paddingVertical: 6, paddingHorizontal: 12 },
  badgeText: { fontFamily: font.semibold, fontSize: 13 },
});
