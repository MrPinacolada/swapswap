import { StyleSheet, View } from 'react-native';

import { color, radius, shadow } from '../../theme';
import { Skeleton } from '../ui/Skeleton';

/** Loading placeholder matching MyItemCard (thumb + title + chip). */
export function MyItemSkeleton() {
  return (
    <View style={styles.card}>
      <Skeleton width={72} height={72} rounded={radius.md} />
      <View style={styles.text}>
        <Skeleton width="80%" height={16} rounded={6} />
        <Skeleton width={96} height={22} rounded={radius.pill} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    gap: 12,
    backgroundColor: color.surface,
    borderRadius: radius.xl,
    padding: 14,
    ...shadow.card,
  },
  text: { flex: 1, gap: 10, justifyContent: 'center' },
});
