/**
 * «С чем носить?» — выбор вещи для вопроса (макет Д5, холст v115; SPEC-0-1, шаг 3, B4).
 *
 * Открывается первой подсказкой «С чем носить…» и кнопкой на кадре образа дня. Четыре источника:
 * снять, фото из галереи, своя вещь из Шкафа, сохранённое в магазинах. Фото идёт вопросом с
 * кадром, вещь Шкафа и товар магазина — контекстом вопроса.
 *
 * Шкаф читается одним запросом на оба списка: сохранённое в магазинах — те же строки Шкафа с
 * `shop_product_id`. Навигации внутри нет (шторка живёт вне NavigationContainer).
 */
import {
  BottomSheetBackdrop,
  type BottomSheetBackdropProps,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { forwardRef, useCallback, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getWardrobePage } from '../../api/wardrobe';
import { color, font } from '../../theme';
import type { StylistContext } from '../../types/stylist';
import type { WardrobeItem } from '../../types/wardrobe';
import { Img } from '../ui/Img';

interface Props {
  onCamera: () => void;
  onGallery: () => void;
  onPick: (context: StylistContext) => void;
}

/** Сколько плиток показываем сразу: два ряда по три, остальное — по «Показать ещё». */
const FIRST = 6;

function word(it: WardrobeItem): string {
  return it.category_word ?? it.title ?? 'Вещь';
}

function capital(s: string): string {
  return s ? s[0]!.toUpperCase() + s.slice(1) : s;
}

export const PickItemSheet = forwardRef<BottomSheetModal, Props>(function PickItemSheet(
  { onCamera, onGallery, onPick },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [items, setItems] = useState<WardrobeItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [all, setAll] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    getWardrobePage({ limit: 60 })
      .then((p) => setItems(p.items))
      .catch(() => setFailed(true));
  }, []);

  const own = items?.filter((i) => i.source_type === 'OWN') ?? [];
  const shop = items?.filter((i) => i.source_type !== 'OWN' && i.shop_product_id != null) ?? [];
  const list = saved ? shop : own;
  const shown = all ? list : list.slice(0, FIRST);

  const pick = (it: WardrobeItem) => {
    if (it.source_type === 'OWN') onPick({ kind: 'item', id: it.id, label: it.title ?? capital(word(it)) });
    else if (it.shop_product_id != null)
      onPick({ kind: 'product', id: it.shop_product_id, label: capital(it.category_word ?? 'Вещь') });
  };

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      onChange={(i) => {
        // Каждое открытие — свежий Шкаф: вещь могли добавить минуту назад.
        if (i >= 0) load();
      }}
      onDismiss={() => {
        setSaved(false);
        setAll(false);
      }}
      backdropComponent={(p: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.5} />
      )}
      handleIndicatorStyle={styles.handle}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView contentContainerStyle={[styles.body, { paddingBottom: insets.bottom + 12 }]}>
        <Text style={styles.title} accessibilityRole="header">
          С чем носить?
        </Text>
        <Text style={styles.sub}>Покажи вещь, соберу с ней образы</Text>

        <View style={styles.pair}>
          <Pressable
            onPress={onCamera}
            accessibilityRole="button"
            style={({ pressed }) => [styles.btn, styles.btnMain, pressed && styles.pressed]}
          >
            <Text style={[styles.btnText, styles.btnMainText]}>Снять вещь</Text>
          </Pressable>
          <Pressable
            onPress={onGallery}
            accessibilityRole="button"
            style={({ pressed }) => [styles.btn, styles.btnLine, pressed && styles.pressed]}
          >
            <Text style={styles.btnText}>Фото из галереи</Text>
          </Pressable>
        </View>

        <Text style={styles.head} accessibilityRole="header">
          {saved ? 'Из сохранённого в магазинах' : 'Из Шкафа'}
        </Text>
        {items == null ? (
          failed ? (
            <Pressable onPress={load} accessibilityRole="button" style={styles.retry}>
              <Text style={styles.hint}>Не загрузилось. Попробовать ещё раз</Text>
            </Pressable>
          ) : (
            <Text style={styles.hint}>Загружаю…</Text>
          )
        ) : list.length === 0 ? (
          <Text style={styles.hint}>
            {saved
              ? 'Сохранённого пока нет. Отметь вещь сердцем в магазинах, и она появится здесь.'
              : 'Своих вещей в Шкафу пока нет. Сними вещь, и подскажу, с чем носить.'}
          </Text>
        ) : (
          <View style={styles.grid}>
            {shown.map((it) => (
              <Pressable
                key={it.id}
                onPress={() => pick(it)}
                accessibilityRole="button"
                accessibilityLabel={capital(word(it))}
                style={({ pressed }) => [styles.cell, pressed && styles.pressed]}
              >
                <View style={styles.thumb}>
                  <Img uri={it.photo} style={styles.fill} contentFit="contain" />
                </View>
                <Text style={styles.cellText} numberOfLines={1}>
                  {capital(word(it))}
                </Text>
              </Pressable>
            ))}
          </View>
        )}
        {!all && list.length > FIRST ? (
          <Pressable onPress={() => setAll(true)} accessibilityRole="button" style={styles.more}>
            <Text style={styles.moreText}>Показать ещё</Text>
          </Pressable>
        ) : null}

        <Pressable
          onPress={() => {
            setSaved((v) => !v);
            setAll(false);
          }}
          accessibilityRole="button"
          style={({ pressed }) => [styles.switch, pressed && styles.pressed]}
        >
          <Text style={styles.switchText}>{saved ? 'Из Шкафа' : 'Из сохранённого в магазинах'}</Text>
          <Ionicons name="chevron-forward" size={18} color={color.muted} />
        </Pressable>
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface, borderTopLeftRadius: 24, borderTopRightRadius: 24 },
  handle: { width: 36, height: 4, backgroundColor: '#d8c9cf' },
  body: { paddingHorizontal: 24, paddingTop: 8 },
  pressed: { opacity: 0.8 },
  fill: { width: '100%', height: '100%' },
  title: { fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink },
  sub: { marginTop: 2, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  pair: { marginTop: 16, flexDirection: 'row', gap: 8 },
  btn: { flex: 1, height: 56, borderRadius: 13, alignItems: 'center', justifyContent: 'center' },
  btnMain: { backgroundColor: color.btnBg },
  btnLine: { borderWidth: 1.5, borderColor: color.line },
  btnText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  btnMainText: { color: color.white },
  head: { marginTop: 22, fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.ink },
  hint: { marginTop: 10, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  retry: { minHeight: 44, justifyContent: 'center' },
  grid: { marginTop: 10, flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -5 },
  cell: { width: '33.333%', paddingHorizontal: 5, marginBottom: 10, gap: 6 },
  thumb: { height: 132, padding: 6, borderRadius: 14, overflow: 'hidden', backgroundColor: color.surfaceSunk },
  cellText: { fontFamily: font.semibold, fontSize: 13, lineHeight: 17, color: color.ink },
  more: { minHeight: 44, justifyContent: 'center' },
  moreText: { fontFamily: font.semibold, fontSize: 14, lineHeight: 20, color: color.ink },
  switch: {
    marginTop: 8,
    minHeight: 52,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
  switchText: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
});
