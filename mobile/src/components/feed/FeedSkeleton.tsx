import { StyleSheet, View } from 'react-native';

import { color, radius, shadow } from '../../theme';
import { Skeleton } from '../ui/Skeleton';

/** Loading state for the swipe deck: one calm card placeholder + the action controls,
 * matching the real deck footprint so nothing jumps when items arrive. */
export function FeedSkeleton() {
  return (
    <View style={styles.root}>
      <View style={styles.deck}>
        <View style={styles.card}>
          <Skeleton width={84} height={28} rounded={radius.pill} style={styles.pill} />
          <View style={styles.info}>
            <Skeleton width="64%" height={22} rounded={8} />
            <View style={styles.row}>
              <Skeleton width={96} height={26} rounded={radius.pill} />
              <Skeleton width={84} height={26} rounded={radius.pill} />
            </View>
          </View>
        </View>
      </View>
      <View style={styles.controls}>
        <Skeleton width={62} height={62} rounded={31} />
        <Skeleton width={62} height={62} rounded={31} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingTop: 4 },
  deck: { flex: 1, paddingHorizontal: 18 },
  card: {
    flex: 1,
    margin: 6,
    borderRadius: radius.xl,
    backgroundColor: color.surface,
    overflow: 'hidden',
    ...shadow.float,
  },
  pill: { position: 'absolute', top: 14, left: 14 },
  info: { position: 'absolute', left: 0, right: 0, bottom: 0, padding: 18, gap: 10 },
  row: { flexDirection: 'row', gap: 8 },
  controls: { flexDirection: 'row', justifyContent: 'center', gap: 84, paddingVertical: 16 },
});
