import { StyleSheet, Text, View } from 'react-native';

import { revealLead, statusChip } from '../../lib/itemText';
import { color, font, radius, shadow } from '../../theme';
import type { Item } from '../../types/item';
import { Chip } from '../ui/Chip';
import { Img } from '../ui/Img';

export function MyItemCard({ item }: { item: Item }) {
  const chip = statusChip(item.status);
  const dimmed = item.status === 'HANDED_OVER';
  const showReveal = item.status === 'ACTIVE' && item.condition && item.price_points != null;

  return (
    <View style={[styles.card, dimmed ? styles.dimmed : null]}>
      <View style={styles.head}>
        {item.photos[0] ? (
          <Img uri={item.photos[0]} style={styles.thumb} recyclingKey={String(item.id)} />
        ) : (
          <View style={[styles.thumb, styles.thumbEmpty]} />
        )}
        <View style={styles.headText}>
          <Text style={styles.title} numberOfLines={2}>
            {item.title}
          </Text>
          <Chip label={chip.label} bg={chip.bg} fg={chip.fg} />
        </View>
      </View>

      {showReveal && item.condition ? (
        <View style={styles.reveal}>
          <Text style={styles.revealPlus}>+{item.price_points}</Text>
          <Text style={styles.revealCopy}>{revealLead[item.condition]}</Text>
        </View>
      ) : null}

      {item.status === 'PENDING' ? (
        <Text style={styles.pending}>Проверяем фото, обычно меньше минуты.</Text>
      ) : null}

      {item.status === 'NEEDS_REVIEW' ? (
        <Text style={styles.pending}>Модератор смотрит вещь. Обычно в течение дня.</Text>
      ) : null}

      {item.status === 'REJECTED' && item.rejected_reason ? (
        <View style={styles.rejected}>
          <Text style={styles.reason}>{item.rejected_reason}</Text>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: color.surface, borderRadius: radius.xl, padding: 14, gap: 12, ...shadow.card },
  dimmed: { opacity: 0.6 },
  head: { flexDirection: 'row', gap: 12 },
  thumb: { width: 72, height: 72, borderRadius: radius.md },
  thumbEmpty: { backgroundColor: color.surfaceSunk },
  headText: { flex: 1, gap: 8, justifyContent: 'center' },
  title: { color: color.ink, fontFamily: font.semibold, fontSize: 16, lineHeight: 21 },
  reveal: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.giveTint,
    borderRadius: radius.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
  },
  revealPlus: { color: color.giveDeep, fontFamily: font.display, fontSize: 26, letterSpacing: -0.5 },
  revealCopy: { flex: 1, color: color.giveDeep, fontFamily: font.medium, fontSize: 13, lineHeight: 18 },
  pending: { color: color.muted, fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
  rejected: { backgroundColor: color.surfaceSunk, borderRadius: radius.md, paddingVertical: 10, paddingHorizontal: 14 },
  reason: { color: color.ink, fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
});
