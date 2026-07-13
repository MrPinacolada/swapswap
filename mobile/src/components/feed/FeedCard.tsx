import { Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { pointsLabel } from '../../lib/format';
import { conditionLabel, distanceLabel, sizeBadge } from '../../lib/itemText';
import { color, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';

/** Compact 2-column catalog card (public profile grid, #41). `flex:1` + a 2-line title reserve keep
 * cards in a row the same height; the chips wrap instead of clipping. `onPress` opens the photo
 * preview sheet. */
export function FeedCard({ item, onPress }: { item: FeedItem; onPress?: () => void }) {
  return (
    <Pressable
      style={styles.card}
      onPress={onPress}
      disabled={!onPress}
      accessibilityRole="button"
      accessibilityLabel={item.title}
    >
      <View style={styles.photoWrap}>
        {item.photos[0] ? (
          <Image source={{ uri: item.photos[0] }} style={styles.photo} />
        ) : (
          <View style={[styles.photo, styles.photoEmpty]} />
        )}
        <View style={styles.pointsPill}>
          <Text style={styles.pointsText}>{pointsLabel(item.price_points)}</Text>
        </View>
      </View>
      <View style={styles.meta}>
        <Text style={styles.title} numberOfLines={2}>
          {item.title}
        </Text>
        <View style={styles.row}>
          {item.size ? (
            <View style={styles.chip}>
              <Text style={styles.chipText}>{sizeBadge(item.size)}</Text>
            </View>
          ) : null}
          {item.condition ? (
            <View style={styles.chip}>
              <Text style={styles.chipText}>{conditionLabel[item.condition]}</Text>
            </View>
          ) : null}
          {/* B-45: «твой город» (own) is redundant — the feed is always the viewer's own city; show
              the distance chip only for a neighbouring area. */}
          {item.distance_bucket === 'neighbor' ? (
            <View style={styles.chip}>
              <Text style={styles.chipText}>{distanceLabel[item.distance_bucket]}</Text>
            </View>
          ) : null}
        </View>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    flex: 1, // fill the (row-stretched) grid cell → cards in a row share the same height
    backgroundColor: color.surface,
    borderRadius: radius.xl,
    overflow: 'hidden',
    ...shadow.card,
  },
  photoWrap: { position: 'relative' },
  photo: { width: '100%', aspectRatio: 4 / 3 },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  pointsPill: {
    position: 'absolute',
    top: 12,
    left: 12,
    // B-32: deep-rose «Баллы» brand colour so the requested WHITE text reads (≈6:1 AA).
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 6,
    paddingHorizontal: 12,
  },
  pointsText: { color: color.white, fontWeight: '700', fontSize: 13 },
  meta: { padding: 14, gap: 8 },
  // Reserve 2 lines so a 1-line and a 2-line title leave the chips at the same y (row alignment).
  title: { color: color.ink, fontWeight: '600', fontSize: 16, lineHeight: 21, minHeight: 42 },
  // wrap defensively so a chip never clips past the card edge (distance is neighbour-only, B-45).
  row: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8 },
  chip: { backgroundColor: color.surfaceSunk, borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 10 },
  chipText: { color: color.muted, fontSize: 12, fontWeight: '600' },
});
