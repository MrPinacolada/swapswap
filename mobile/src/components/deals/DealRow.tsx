import { Pressable, StyleSheet, Text, View } from 'react-native';

import {
  dealRole,
  dealStatusLabel,
  isMyTurn,
  isTerminalDeal,
  requestCountdownLabel,
  statusChip,
} from '../../lib/deal';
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
  onPressPhoto,
}: {
  deal: Deal;
  userId: number | null;
  onPress: (deal: Deal) => void;
  // #3: tap the photo → item sheet (works regardless of `navigable`); the rest → chat/accept.
  onPressPhoto: (deal: Deal) => void;
}) {
  const myTurn = isMyTurn(deal, userId);
  const requested = deal.status === 'REQUESTED';
  const giverRequested = requested && dealRole(deal, userId) === 'giver';
  // B-37: a finished deal (COMPLETED/CANCELLED) stays in the list, dimmed, with a colour chip;
  // still tappable → its read-only chat (the «receipt»).
  const terminal = isTerminalDeal(deal.status);
  const chip = terminal ? statusChip(deal.status) : null;
  // REQUESTED has no chat yet (opens at AGREED). Giver can tap to re-surface the accept-card;
  // the receiver's row is informational (just waiting).
  const navigable = !requested || giverRequested;
  return (
    <View style={styles.row}>
      {/* #3: тап по ФОТО → шторка вещи (как в избранном), всегда активен — даже на неактивной
          строке «Ждём ответа хозяина» (посмотреть вещь безвредно). Своя press-подсветка. */}
      <Pressable
        onPress={() => onPressPhoto(deal)}
        accessibilityRole="button"
        accessibilityLabel="Посмотреть вещь"
        style={({ pressed }) => (pressed ? styles.pressed : null)}
      >
        {deal.item_photo_url ? (
          <Img
            uri={deal.item_photo_url}
            style={[styles.thumb, terminal && styles.dim]}
            recyclingKey={String(deal.id)}
          />
        ) : (
          <View style={[styles.thumb, styles.thumbEmpty, terminal && styles.dim]} />
        )}
      </Pressable>
      {/* Остальная строка — как раньше: открывает чат / accept-card (или неактивна). */}
      <Pressable
        onPress={navigable ? () => onPress(deal) : undefined}
        disabled={!navigable}
        style={({ pressed }) => [styles.rest, pressed && navigable ? styles.pressed : null]}
      >
        <View style={styles.body}>
          <Text style={[styles.title, terminal && styles.titleDim]} numberOfLines={1}>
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
          ) : chip ? (
            <View style={[styles.statusChip, { backgroundColor: chip.bg }]}>
              <Text style={[styles.statusChipText, { color: chip.fg }]}>
                {dealStatusLabel(deal.status)}
              </Text>
            </View>
          ) : (
            <Text style={styles.status}>
              {requested ? 'Ждём ответа хозяина' : dealStatusLabel(deal.status)}
            </Text>
          )}
        </View>
        {navigable ? <Text style={styles.chevron}>›</Text> : null}
      </Pressable>
    </View>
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
  // #3: the tappable «rest» zone (title + status + chevron) — fills the row beside the photo.
  rest: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 12 },
  thumb: { width: 52, height: 52, borderRadius: radius.sm, backgroundColor: color.surfaceSunk },
  thumbEmpty: { borderWidth: 1, borderColor: color.line },
  body: { flex: 1, gap: 5 },
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  status: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  requestedRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  turnChip: {
    alignSelf: 'flex-start',
    backgroundColor: color.primaryDeep,
    borderRadius: radius.pill,
    paddingVertical: 3,
    paddingHorizontal: 10,
  },
  turnText: { fontFamily: font.semibold, fontSize: 12, color: color.onAccent },
  countdown: { fontFamily: font.medium, fontSize: 12, color: color.muted },
  // B-37: terminal-deal treatment — dimmed thumb/title + a colour status chip (statusChip palette).
  dim: { opacity: 0.55 },
  titleDim: { color: color.muted },
  statusChip: { alignSelf: 'flex-start', borderRadius: radius.pill, paddingVertical: 3, paddingHorizontal: 10 },
  statusChipText: { fontFamily: font.semibold, fontSize: 12 },
  chevron: { fontFamily: font.regular, fontSize: 24, color: color.muted, marginLeft: 2 },
});
