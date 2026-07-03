import { Image, StyleSheet, Text, View } from 'react-native';

import { pointsLabel } from '../../lib/format';
import { conditionLabel, distanceLabel } from '../../lib/itemText';
import { color, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';

export function FeedCard({ item }: { item: FeedItem }) {
  return (
    <View style={styles.card}>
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
          {item.condition ? (
            <View style={styles.condition}>
              <Text style={styles.conditionText}>{conditionLabel[item.condition]}</Text>
            </View>
          ) : null}
          <View style={styles.distance}>
            <Text style={styles.distanceText}>{distanceLabel[item.distance_bucket]}</Text>
          </View>
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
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
    // B-32: deep-rose «Баллы» brand colour so the requested WHITE text reads (≈6:1 AA), vs ~3.2:1
    // for white on the medium accent.
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 6,
    paddingHorizontal: 12,
  },
  pointsText: { color: color.white, fontWeight: '700', fontSize: 13 },
  meta: { padding: 14, gap: 8 },
  title: { color: color.ink, fontWeight: '600', fontSize: 16, lineHeight: 21 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  condition: { backgroundColor: color.surfaceSunk, borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 10 },
  conditionText: { color: color.muted, fontSize: 12, fontWeight: '600' },
  distance: { backgroundColor: color.surfaceSunk, borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 10 },
  distanceText: { color: color.muted, fontSize: 12, fontWeight: '600' },
});
