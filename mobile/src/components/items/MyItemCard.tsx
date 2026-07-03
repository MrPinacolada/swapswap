import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { revealLead, statusChip } from '../../lib/itemText';
import { color, font, radius, shadow } from '../../theme';
import type { Item } from '../../types/item';
import { Button } from '../ui/Button';
import { Chip } from '../ui/Chip';
import { Img } from '../ui/Img';

interface Props {
  item: Item;
  onResubmit: (item: Item) => void;
  onDelete: (item: Item) => void;
  onOpenDeals: () => void;
}

/**
 * B-39 (Phase 1): the card is no longer a dead end. A «•••» → delete (with confirm in the parent)
 * on any non-deal status; a prominent «Исправить и отправить снова» on REJECTED (soft nudge on
 * NEEDS_REVIEW) that re-photographs via the existing resubmit; a «смотреть в «Сделках»» link for
 * items already in a deal (no destructive action here — the deal-cancel flow owns that). Full
 * title/description edit is Phase 2 (its own gate).
 */
export function MyItemCard({ item, onResubmit, onDelete, onOpenDeals }: Props) {
  const chip = statusChip(item.status);
  const dimmed = item.status === 'HANDED_OVER';
  const showReveal = item.status === 'ACTIVE' && item.condition && item.price_points != null;
  const inDeal = item.status === 'PENDING_ACCEPTANCE' || item.status === 'RESERVED';
  const manageable =
    item.status === 'PENDING' ||
    item.status === 'ACTIVE' ||
    item.status === 'NEEDS_REVIEW' ||
    item.status === 'REJECTED';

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
        {manageable ? (
          <Pressable
            onPress={() => onDelete(item)}
            hitSlop={10}
            accessibilityRole="button"
            accessibilityLabel="Удалить вещь"
            style={styles.kebab}
          >
            <Ionicons name="ellipsis-horizontal" size={20} color={color.muted} />
          </Pressable>
        ) : null}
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

      {/* Recovery: REJECTED gets a prominent CTA, NEEDS_REVIEW a soft nudge — both re-photograph. */}
      {item.status === 'REJECTED' ? (
        <Button label="Исправить и отправить снова" onPress={() => onResubmit(item)} />
      ) : item.status === 'NEEDS_REVIEW' ? (
        <Pressable onPress={() => onResubmit(item)} hitSlop={6}>
          <Text style={styles.ghost}>Фото неудачное? Пересними</Text>
        </Pressable>
      ) : null}

      {inDeal ? (
        <Pressable onPress={onOpenDeals} hitSlop={6} style={styles.dealLink}>
          <Text style={styles.dealLinkText} numberOfLines={1}>
            {item.status === 'PENDING_ACCEPTANCE'
              ? 'Кто-то откликнулся · смотреть в «Сделках»'
              : 'Договорились о передаче · смотреть в «Сделках»'}
          </Text>
          <Ionicons name="chevron-forward" size={16} color={color.primaryDeep} />
        </Pressable>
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
  kebab: { padding: 4, alignSelf: 'flex-start' },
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
  ghost: { color: color.primaryDeep, fontFamily: font.medium, fontSize: 14, paddingVertical: 2 },
  dealLink: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  dealLinkText: { flex: 1, color: color.primaryDeep, fontFamily: font.medium, fontSize: 14 },
});
