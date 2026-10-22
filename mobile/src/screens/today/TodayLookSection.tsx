/**
 * «В образе» под кадром «Сегодня» (холст `TodayScroll`, 9б↓, `08-wave1-spec.md` §5.6): страница
 * листается вниз, а не открывает шторку (владелец 20.10: «на макетах Сегодня скролился вниз и внизу
 * было всякое»). Анонс события строкой (9з), строки вещей («Твоя», «Из отмеченного»), вещь магазина
 * в пунктире, «почему так» абзацем и один следующий шаг по числу своих вещей: 0 — «Снять свою вещь»,
 * 1–2 — «Ещё одна своя вещь», 3+ — «Спросить стилиста про образ» (волна 4, холст `TodayScroll`).
 *
 * Следующий шаг — с объяснением, к чему он (владелец 20.10: кнопка «Снять свою вещь» под строками
 * «Из отмеченного» «вываливается из контекста»): строка над кнопкой связывает её с вещами выше.
 */
import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { formatEventDayTime } from '../../lib/eventTime';
import { color, font } from '../../theme';
import type { EventCard } from '../../types/event';
import type { TodayLook } from '../../types/today';
import type { WardrobeItem } from '../../types/wardrobe';
import { isCutout } from './ItemsGrid';

function lower(s: string): string {
  return s.charAt(0).toLowerCase() + s.slice(1);
}

interface Props {
  look: TodayLook | null;
  /** 9з (холст `TodayEvent`): ближайший анонс города строкой над составом; `null` — строки нет. */
  event: EventCard | null;
  onEvent: (id: number) => void;
  onHideEvent: (id: number) => void;
  onItem: (item: WardrobeItem) => void;
  onShopProduct: (productId: number) => void;
  onAddOwn: () => void;
  /** Волна 4: «Спросить стилиста про образ» — Нить с этим образом контекстом. Нет — кнопки нет. */
  onAskNit?: () => void;
  bottomInset: number;
}

export function TodayLookSection({
  look,
  event,
  onEvent,
  onHideEvent,
  onItem,
  onShopProduct,
  onAddOwn,
  onAskNit,
  bottomInset,
}: Props) {
  const items = (look?.look.items ?? []).map((li) => li.item);
  const own = items.filter((it) => it.source_type === 'OWN').length;
  const slot = look?.shop_slot ?? null;

  return (
    <View style={[styles.panel, { paddingBottom: bottomInset + 48 }]}>
      {event ? (
        <View style={styles.event}>
          <Pressable
            onPress={() => onEvent(event.id)}
            accessibilityRole="button"
            style={({ pressed }) => [styles.eventMain, pressed && styles.pressed]}
          >
            <View style={styles.eventIcon}>
              <Ionicons name="calendar-outline" size={18} color={color.primaryDeep} />
            </View>
            <View style={styles.rowText}>
              <Text style={styles.eventTitle} numberOfLines={1}>
                {event.title}
              </Text>
              <Text style={styles.rowSub} numberOfLines={1}>
                {[event.address, formatEventDayTime(event.starts_at)].filter(Boolean).join(' · ')}
              </Text>
            </View>
          </Pressable>
          <Pressable
            onPress={() => onHideEvent(event.id)}
            accessibilityRole="button"
            accessibilityLabel="Скрыть анонс"
            hitSlop={4}
            style={styles.eventClose}
          >
            <Ionicons name="close" size={18} color={color.muted} />
          </Pressable>
        </View>
      ) : null}
      <Text style={[styles.head, event != null && styles.headAfterEvent]} accessibilityRole="header">
        В образе
      </Text>
      {items.map((it) => (
        <Pressable
          key={it.id}
          onPress={() => onItem(it)}
          accessibilityRole="button"
          style={({ pressed }) => [styles.row, pressed && styles.pressed]}
        >
          <Img uri={it.photo} style={styles.thumb} contentFit={isCutout(it) ? 'contain' : 'cover'} />
          <View style={styles.rowText}>
            <Text style={styles.rowTitle} numberOfLines={1}>
              {it.title ?? 'Вещь'}
            </Text>
            <Text style={styles.rowSub}>{it.source_type === 'OWN' ? 'Твоя' : 'Из отмеченного'}</Text>
          </View>
          <Ionicons name="chevron-forward" size={18} color={color.muted} />
        </Pressable>
      ))}
      {slot ? (
        <Pressable
          onPress={() => onShopProduct(slot.product.id)}
          accessibilityRole="button"
          style={({ pressed }) => [styles.row, pressed && styles.pressed]}
        >
          {slot.role === 'missing' ? (
            <View style={[styles.thumb, styles.dashed]} />
          ) : (
            <Img uri={slot.product.pictures[0]} style={[styles.thumb, styles.dashed]} contentFit="cover" />
          )}
          <View style={styles.rowText}>
            <Text style={styles.rowTitle} numberOfLines={2}>
              {slot.role === 'missing'
                ? `Не хватает: ${lower(slot.product.title)}`
                : `К образу: ${lower(slot.product.title)}`}
            </Text>
            {/* Без города (владелец 20.10): партнёры — интернет-магазины, местного магазина может не быть. */}
            <Text style={styles.rowSub}>{slot.where ?? 'в магазинах'}</Text>
          </View>
          <Ionicons name="chevron-forward" size={18} color={color.muted} />
        </Pressable>
      ) : null}
      {look?.why ? <Text style={styles.why}>{look.why}</Text> : null}
      {own < 3 ? (
        <View style={styles.next}>
          <Text style={styles.nextText}>
            {own === 0
              ? 'Это вещи из магазинов, которые ты отметила. Сними свою, и образы начнут собираться из твоего шкафа.'
              : 'Сними ещё свою вещь, и в образах будет больше твоего.'}
          </Text>
          <Button
            label={own === 0 ? 'Снять свою вещь' : 'Ещё одна своя вещь'}
            icon="camera-outline"
            onPress={onAddOwn}
            style={styles.cta}
          />
        </View>
      ) : onAskNit ? (
        <Button label="Спросить стилиста про образ" icon="sparkles-outline" onPress={onAskNit} style={styles.ask} />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  panel: { backgroundColor: color.bg, paddingHorizontal: 24, paddingTop: 4 },
  head: { marginTop: 8, fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.ink },
  row: {
    minHeight: 72,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  pressed: { opacity: 0.7 },
  event: {
    marginTop: 8,
    minHeight: 64,
    paddingRight: 6,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 16,
  },
  eventMain: {
    flex: 1,
    minWidth: 0,
    minHeight: 62,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingLeft: 12,
  },
  eventIcon: {
    width: 32,
    height: 40,
    borderRadius: 8,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
  },
  eventTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  eventClose: { width: 44, height: 44, borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
  headAfterEvent: { marginTop: 16 },
  thumb: { width: 48, height: 60, borderRadius: 10, backgroundColor: color.surface },
  dashed: { borderWidth: 1.5, borderStyle: 'dashed', borderColor: '#b9a6ae' },
  rowText: { flex: 1, minWidth: 0, gap: 1 },
  rowTitle: { fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  rowSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  ask: { marginTop: 16 },
  why: { marginTop: 18, fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.ink },
  // Следующий шаг отделён от «почему так»: его строка про вещи выше, а не про погоду.
  next: { marginTop: 24, paddingTop: 20, borderTopWidth: 1, borderTopColor: color.line },
  nextText: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  cta: { marginTop: 14, minHeight: 56 },
});
