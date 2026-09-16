import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { moreLabel } from '../../lib/swapsTray';
import type { TraySummary } from '../../lib/swapsTray';
import { color, font, radius } from '../../theme';
import type { Deal } from '../../types/deal';
import { DealRow } from '../deals/DealRow';

interface Props {
  summary: TraySummary;
  userId: number | null;
  /** Тап по шапке лотка и по «и ещё N ›» → экран «Свопы». */
  onOpen: () => void;
  /** Строка самого срочного хода — те же колбэки, что у строки в списке сделок. */
  onPressDeal: (deal: Deal) => void;
  onPressPhoto: (deal: Deal) => void;
  onWithdraw: (deal: Deal) => void;
}

/**
 * Лоток «Свопы» над сохранёнными (favorites-2026-09-15 §4б): утопленная панель, а не белая
 * карточка с тенью (гейт impeccable: белым он читался как вещь). Подпись перечисляет всё, что
 * человек иначе увидел бы только внутри: в работе, ответить, подтвердить, новые сообщения, спор;
 * пилюля у имени считает только ходы за тобой. Когда такой ход есть, лоток раскрыт сам: внутри
 * строка самого срочного и «и ещё N ›», остальное за тапом. Рисуется и при нуле сделок («Пока
 * пусто»): человек должен знать, где они живут.
 */
export function SwapsTray({
  summary,
  userId,
  onOpen,
  onPressDeal,
  onPressPhoto,
  onWithdraw,
}: Props) {
  const expanded = summary.pill > 0 && summary.urgent != null;
  return (
    <View style={styles.tray}>
      <Pressable
        onPress={onOpen}
        accessibilityRole="button"
        accessibilityLabel={`Свопы. ${summary.subtitle}`}
        accessibilityHint="Открывает список сделок"
        style={({ pressed }) => [styles.head, pressed && styles.pressed]}
      >
        <View style={styles.icon}>
          <Ionicons name="swap-horizontal-outline" size={18} color={color.ink} />
        </View>
        <View style={styles.body}>
          <View style={styles.titleRow}>
            <Text style={styles.title}>Свопы</Text>
            {summary.pill > 0 ? (
              <View style={styles.pill}>
                <Text style={styles.pillText}>{summary.pill > 9 ? '9+' : summary.pill}</Text>
              </View>
            ) : null}
          </View>
          <Text style={styles.sub} numberOfLines={1}>
            {summary.subtitle}
          </Text>
        </View>
        <Ionicons name="chevron-forward" size={18} color={color.muted} />
      </Pressable>

      {expanded && summary.urgent ? (
        <View style={styles.open}>
          {/* showRole=false: в лотке строка одна, и роль в ней называет чип («Хотят забрать» /
              «Подтверди получение»). */}
          <DealRow
            deal={summary.urgent}
            userId={userId}
            showRole={false}
            onPress={onPressDeal}
            onPressPhoto={onPressPhoto}
            onWithdraw={onWithdraw}
          />
          {summary.moreCount > 0 ? (
            <Pressable
              onPress={onOpen}
              accessibilityRole="button"
              accessibilityLabel={`${moreLabel(summary.moreCount)}, открыть свопы`}
              hitSlop={{ top: 6, bottom: 6 }}
              style={({ pressed }) => [styles.more, pressed && styles.pressed]}
            >
              <Text style={styles.moreText}>{moreLabel(summary.moreCount)} ›</Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  tray: {
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
    gap: 10,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 32 },
  pressed: { opacity: 0.85 },
  icon: {
    width: 32,
    height: 32,
    borderRadius: 10,
    backgroundColor: 'rgba(255,255,255,0.7)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  body: { flex: 1, gap: 2 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  title: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  pill: {
    minWidth: 18,
    height: 18,
    borderRadius: 9,
    paddingHorizontal: 5,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pillText: { fontFamily: font.bold, fontSize: 11, color: color.onAccent },
  sub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  open: { gap: 8 },
  more: { alignSelf: 'flex-start', paddingVertical: 4, paddingHorizontal: 2 },
  moreText: { fontFamily: font.medium, fontSize: 13, color: color.primaryDeep },
});
