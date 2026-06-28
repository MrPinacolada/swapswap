import { Image, StyleSheet, Text, View } from 'react-native';

import { pointsLabel } from '../../lib/format';
import { conditionLabel, defectLabel, distanceLabel } from '../../lib/itemText';
import { color, font, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';

/** Big photo-dominant card for the swipe deck. Info sits on a dark bar at the bottom. */
export function SwipeCard({ item }: { item: FeedItem }) {
  return (
    <View style={styles.card}>
      {item.photos[0] ? (
        <Image source={{ uri: item.photos[0] }} style={styles.photo} />
      ) : (
        <View style={[styles.photo, styles.photoEmpty]} />
      )}
      {/* Soft scrim: stacked alphas approximate a gradient (no linear-gradient dep). */}
      <View pointerEvents="none" style={styles.scrim}>
        <View style={[styles.scrimLayer, { height: 190, opacity: 0.1 }]} />
        <View style={[styles.scrimLayer, { height: 130, opacity: 0.16 }]} />
        <View style={[styles.scrimLayer, { height: 84, opacity: 0.22 }]} />
        <View style={[styles.scrimLayer, { height: 44, opacity: 0.3 }]} />
      </View>
      <View style={styles.pointsPill}>
        <Text style={styles.pointsText}>{pointsLabel(item.price_points)}</Text>
      </View>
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
          <View style={styles.chip}>
            <Text style={styles.chipText}>{distanceLabel[item.distance_bucket]}</Text>
          </View>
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
  pointsPill: {
    position: 'absolute',
    top: 14,
    left: 14,
    backgroundColor: color.accent,
    borderRadius: radius.pill,
    paddingVertical: 7,
    paddingHorizontal: 14,
  },
  pointsText: { color: color.onAccent, fontFamily: font.bold, fontSize: 14 },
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
