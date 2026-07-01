import { Pressable, StyleSheet, Text, View } from 'react-native';

import { dealRole, dealStatusLabel, isMyTurn, requestCountdownLabel } from '../../lib/deal';
import { color, font, radius } from '../../theme';
import type { Deal } from '../../types/deal';
import { Img } from '../ui/Img';

/** A deal card in the «Сделки» segment. «Твой ход» chip when waiting on the current user; for a
 * pending request (B-16) the giver sees «Хотят забрать» (tap → re-open accept-card), the receiver
 * «Ждём ответа хозяина» (no chat yet → not navigable). Otherwise a muted status; tap → the chat. */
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
  const requested = deal.status === 'REQUESTED';
  const giverRequested = requested && dealRole(deal, userId) === 'giver';
  // REQUESTED has no chat yet (opens at AGREED). Giver can tap to re-surface the accept-card;
  // the receiver's row is informational (just waiting).
  const navigable = !requested || giverRequested;
  return (
    <Pressable
      onPress={navigable ? () => onPress(deal) : undefined}
      disabled={!navigable}
      style={({ pressed }) => [styles.row, pressed ? styles.pressed : null]}
    >
      {deal.item_photo_url ? (
        <Img uri={deal.item_photo_url} style={styles.thumb} recyclingKey={String(deal.id)} />
      ) : (
        <View style={[styles.thumb, styles.thumbEmpty]} />
      )}
      <View style={styles.body}>
        <Text style={styles.title} numberOfLines={1}>
          {deal.item_title ?? 'Вещь'}
        </Text>
        {giverRequested ? (
          <View style={styles.requestedRow}>
            <View style={styles.turnChip}>
              <Text style={styles.turnText}>Хотят забрать</Text>
            </View>
            {deal.created_at ? (
              <Text style={styles.countdown}>{requestCountdownLabel(deal.created_at)}</Text>
            ) : null}
          </View>
        ) : myTurn ? (
          <View style={styles.turnChip}>
            <Text style={styles.turnText}>Твой ход</Text>
          </View>
        ) : (
          <Text style={styles.status}>
            {requested ? 'Ждём ответа хозяина' : dealStatusLabel(deal.status)}
          </Text>
        )}
      </View>
      {navigable ? <Text style={styles.chevron}>›</Text> : null}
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
  requestedRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  turnChip: {
    alignSelf: 'flex-start',
    backgroundColor: color.accent,
    borderRadius: radius.pill,
    paddingVertical: 3,
    paddingHorizontal: 10,
  },
  turnText: { fontFamily: font.semibold, fontSize: 12, color: color.onAccent },
  countdown: { fontFamily: font.medium, fontSize: 12, color: color.muted },
  chevron: { fontFamily: font.regular, fontSize: 24, color: color.muted, marginLeft: 2 },
});
