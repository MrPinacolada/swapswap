import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { pointsLabel } from '../../lib/format';
import { conditionLabel, distanceLabel } from '../../lib/itemText';
import { color, font, radius, shadow } from '../../theme';
import type { FavoriteItem, FavoriteState } from '../../types/favorite';
import { Img } from '../ui/Img';

const BADGE: Partial<Record<FavoriteState, { label: string; bg: string; fg: string }>> = {
  pending: { label: 'На рассмотрении', bg: color.surfaceSunk, fg: color.muted },
  reserved: { label: 'Забронировано', bg: color.surfaceSunk, fg: color.muted },
  // Не приглушаем и не пишем «Отдано»: вещь никуда не делась, хозяйка её обновляет.
  paused: { label: 'Обновляется', bg: color.surfaceSunk, fg: color.muted },
  gone: { label: 'Отдано', bg: color.surfaceSunk, fg: color.muted },
  mine: { label: 'Ты запросила', bg: color.accentTint, fg: color.accentDeep },
};

interface Props {
  item: FavoriteItem;
  onPress: (item: FavoriteItem) => void;
}

/**
 * B-13 redesign: the whole card is now a tap target that opens the detail shutter
 * (FavoriteDetailSheet) where «Хочу забрать», «Убрать» and «Примерить» live with room to breathe.
 * That fixes the B-11 crowding + the un-tappable corner ✕ in one move. The row stays a clean
 * photo + facts + a chevron affordance; non-available items keep their status badge at a glance.
 */
export function FavoriteCard({ item, onPress }: Props) {
  const badge = BADGE[item.state];
  const available = item.state === 'available';
  return (
    <Pressable
      style={({ pressed }) => [styles.card, item.state === 'gone' && styles.dimmed, pressed && styles.pressed]}
      onPress={() => onPress(item)}
      accessibilityRole="button"
      accessibilityLabel={`Открыть «${item.title}»`}
    >
      {item.photos[0] ? (
        <Img uri={item.photos[0]} style={styles.photo} recyclingKey={String(item.item_id)} />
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
        {available ? (
          // B-45: distance only for a neighbouring area — «твой город» (own) is redundant.
          item.distance_bucket === 'neighbor' ? (
            <Text style={styles.distance} numberOfLines={1}>
              {distanceLabel[item.distance_bucket]}
            </Text>
          ) : null
        ) : badge ? (
          <View style={[styles.badge, { backgroundColor: badge.bg }]}>
            <Text style={[styles.badgeText, { color: badge.fg }]}>{badge.label}</Text>
          </View>
        ) : null}
      </View>

      <Ionicons name="chevron-forward" size={20} color={color.muted} />
    </Pressable>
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
  pressed: { opacity: 0.9 },
  photo: { width: 72, height: 72, borderRadius: radius.md },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  body: { flex: 1, gap: 4 },
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  meta: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  price: { fontFamily: font.bold, fontSize: 14, color: color.accentDeep },
  distance: { fontFamily: font.regular, fontSize: 12, color: color.muted },
  badge: { alignSelf: 'flex-start', borderRadius: radius.pill, paddingVertical: 5, paddingHorizontal: 10 },
  badgeText: { fontFamily: font.semibold, fontSize: 12 },
});
