import { Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { dealStatusLabel, isMyTurn } from '../../lib/deal';
import { color, font, radius } from '../../theme';
import type { Deal } from '../../types/deal';

/** A deal card in the «Активные сделки» segment. Shows a «Твой ход» chip when the deal is
 * waiting on the current user, otherwise a muted status. Tap → the deal chat. */
export function DealRow({
  deal,
  userId,
  onPress,
}: {
  deal: Deal;
  userId: number | null;
  onPress: (deal: Deal) => void;
}) {
  const myTurn = isMyTurn(deal, userId);
  return (
    <Pressable
      onPress={() => onPress(deal)}
      style={({ pressed }) => [styles.row, pressed ? styles.pressed : null]}
    >
      {deal.item_photo_url ? (
        <Image source={{ uri: deal.item_photo_url }} style={styles.thumb} />
      ) : (
        <View style={[styles.thumb, styles.thumbEmpty]} />
      )}
      <View style={styles.body}>
        <Text style={styles.title} numberOfLines={1}>
          {deal.item_title ?? 'Вещь'}
        </Text>
        {myTurn ? (
          <View style={styles.turnChip}>
            <Text style={styles.turnText}>Твой ход</Text>
          </View>
        ) : (
          <Text style={styles.status}>{dealStatusLabel(deal.status)}</Text>
        )}
      </View>
      <Text style={styles.chevron}>›</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: color.line,
    padding: 12,
  },
  pressed: { opacity: 0.9 },
  thumb: { width: 52, height: 52, borderRadius: radius.sm, backgroundColor: color.surfaceSunk },
  thumbEmpty: { borderWidth: 1, borderColor: color.line },
  body: { flex: 1, gap: 5 },
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  status: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  turnChip: {
    alignSelf: 'flex-start',
    backgroundColor: color.accent,
    borderRadius: radius.pill,
    paddingVertical: 3,
    paddingHorizontal: 10,
  },
  turnText: { fontFamily: font.semibold, fontSize: 12, color: color.onAccent },
  chevron: { fontFamily: font.regular, fontSize: 24, color: color.muted, marginLeft: 2 },
});
