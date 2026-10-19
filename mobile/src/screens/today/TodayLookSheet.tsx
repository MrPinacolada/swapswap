/**
 * «В образе» (холст `TodayScroll`, 9б↓, `08-wave1-spec.md` §5.6): строки вещей («Твоя», «Из
 * отмеченного»), пунктир «Не хватает» с вещью магазина, «почему так» абзацем и один следующий
 * шаг по числу своих вещей: 0 — «Снять свою вещь», 1–2 — «Ещё одна своя вещь», 3+ — стилист
 * (волна 4, пока скрыт). Чипы призм — волна 3.
 */
import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { color, font } from '../../theme';
import type { TodayLook } from '../../types/today';
import type { WardrobeItem } from '../../types/wardrobe';

function lower(s: string): string {
  return s.charAt(0).toLowerCase() + s.slice(1);
}

interface Props {
  look: TodayLook | null;
  city: string | null;
  onItem: (item: WardrobeItem) => void;
  onShopProduct: (productId: number) => void;
  onAddOwn: () => void;
}

export const TodayLookSheet = forwardRef<BottomSheetModal, Props>(function TodayLookSheet(
  { look, city, onItem, onShopProduct, onAddOwn },
  ref,
) {
  const insets = useSafeAreaInsets();
  const items = (look?.look.items ?? []).map((li) => li.item);
  const own = items.filter((it) => it.source_type === 'OWN').length;
  const slot = look?.shop_slot ?? null;
  const renderBackdrop = useCallback(
    (p: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.42} />
    ),
    [],
  );

  return (
    <BottomSheetModal
      ref={ref}
      snapPoints={['80%']}
      enableDynamicSizing={false}
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 24 }]}>
        <Text style={styles.head}>В образе</Text>
        {items.map((it) => (
          <Pressable
            key={it.id}
            onPress={() => onItem(it)}
            accessibilityRole="button"
            style={({ pressed }) => [styles.row, pressed && styles.pressed]}
          >
            <Img uri={it.photo} style={styles.thumb} contentFit="cover" />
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
              <Text style={styles.rowSub}>{city ? `в магазинах ${city}` : 'в магазинах'}</Text>
            </View>
            <Ionicons name="chevron-forward" size={18} color={color.muted} />
          </Pressable>
        ) : null}
        {look?.why ? <Text style={styles.why}>{look.why}</Text> : null}
        {own < 3 ? (
          <Button
            label={own === 0 ? 'Снять свою вещь' : 'Ещё одна своя вещь'}
            onPress={onAddOwn}
            style={styles.cta}
          />
        ) : null}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: '#d9c6ce', width: 36 },
  content: { paddingHorizontal: 24, paddingTop: 8 },
  head: { fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.ink },
  row: {
    minHeight: 72,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  pressed: { opacity: 0.7 },
  thumb: { width: 48, height: 60, borderRadius: 10, backgroundColor: color.surface },
  dashed: { borderWidth: 1.5, borderStyle: 'dashed', borderColor: '#b9a6ae' },
  rowText: { flex: 1, minWidth: 0, gap: 1 },
  rowTitle: { fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  rowSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  why: { marginTop: 18, fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.ink },
  cta: { marginTop: 20, minHeight: 56 },
});
