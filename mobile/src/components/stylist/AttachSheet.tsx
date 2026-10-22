/**
 * «Покажи вещь или образ» (12в′, холст v95): «Снять», «Из галереи» — фото к вопросу (шаг 4);
 * «Из Шкафа» — её вещь контекстом вопроса, без фото и без разбора (вход из вещи, 2.8). Вещи Шкафа
 * раскрываются здесь же рядом плиток.
 */
import {
  BottomSheetBackdrop,
  type BottomSheetBackdropProps,
  BottomSheetModal,
  BottomSheetScrollView,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { forwardRef, useState } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getWardrobePage } from '../../api/wardrobe';
import { color, font } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';
import { Img } from '../ui/Img';

interface Props {
  onCamera: () => void;
  onGallery: () => void;
  onItem: (item: WardrobeItem) => void;
}

export const AttachSheet = forwardRef<BottomSheetModal, Props>(function AttachSheet(
  { onCamera, onGallery, onItem },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [items, setItems] = useState<WardrobeItem[] | null>(null);
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);

  const showWardrobe = () => {
    setOpen(true);
    if (items) return;
    setFailed(false);
    getWardrobePage({ limit: 60 })
      .then((p) => setItems(p.items.filter((i) => i.source_type === 'OWN' && !i.given_away)))
      .catch(() => setFailed(true));
  };

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      onDismiss={() => setOpen(false)}
      backdropComponent={(p: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.5} />
      )}
      handleIndicatorStyle={styles.handle}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.body, { paddingBottom: insets.bottom + 12 }]}>
        <Text style={styles.title} accessibilityRole="header">
          Покажи вещь или образ
        </Text>
        <Text style={styles.sub}>Отвечу про вещь и сочетания, не про фигуру</Text>
        <Row icon="camera-outline" label="Снять" onPress={onCamera} first />
        <Row icon="image-outline" label="Из галереи" onPress={onGallery} />
        <Row icon="shirt-outline" label="Из Шкафа" onPress={showWardrobe} />
        {open ? (
          items == null ? (
            <Text style={styles.hint}>{failed ? 'Не загрузилось. Попробуй ещё раз.' : 'Загружаю Шкаф…'}</Text>
          ) : items.length === 0 ? (
            <Text style={styles.hint}>Своих вещей в Шкафу пока нет. Сними вещь, и подскажу, с чем носить.</Text>
          ) : (
            <BottomSheetScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.items}>
              {items.map((it) => (
                <Pressable
                  key={it.id}
                  onPress={() => onItem(it)}
                  accessibilityRole="button"
                  accessibilityLabel={it.title ?? it.category_word ?? 'Вещь'}
                  style={({ pressed }) => [styles.item, pressed && styles.pressed]}
                >
                  <Img uri={it.photo} style={styles.fill} contentFit="contain" />
                </Pressable>
              ))}
            </BottomSheetScrollView>
          )
        ) : null}
      </BottomSheetView>
    </BottomSheetModal>
  );
});

function Row({
  icon,
  label,
  onPress,
  first,
}: {
  icon: keyof typeof Ionicons.glyphMap;
  label: string;
  onPress: () => void;
  first?: boolean;
}) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" style={[styles.row, !first && styles.rowLine]}>
      <Ionicons name={icon} size={22} color={color.ink} />
      <Text style={styles.rowText}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface, borderTopLeftRadius: 24, borderTopRightRadius: 24 },
  handle: { width: 36, height: 4, backgroundColor: '#d8c9cf' },
  body: { paddingHorizontal: 24, paddingTop: 4 },
  pressed: { opacity: 0.8 },
  fill: { width: '100%', height: '100%' },
  title: { fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: color.ink },
  sub: { marginTop: 4, marginBottom: 8, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  row: { minHeight: 56, flexDirection: 'row', alignItems: 'center', gap: 14 },
  rowLine: { borderTopWidth: 1, borderTopColor: color.line },
  rowText: { flex: 1, fontFamily: font.regular, fontSize: 16, lineHeight: 21, color: color.ink },
  hint: { marginTop: 4, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  items: { gap: 8, paddingVertical: 4 },
  item: {
    width: 72,
    height: 88,
    padding: 6,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.bg,
  },
});
