import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import {
  BUCKET_LABEL,
  WARDROBE_PICKER_BUCKETS,
  type WardrobePickerBucket,
} from '../../lib/wardrobe';
import { color, font, space } from '../../theme';
import type { WardrobeCustomCategory } from '../../types/wardrobe';
import { CreateCategoryDialog } from './CreateCategoryDialog';

interface Props {
  visible: boolean;
  /** Кастомные «полки» юзера; заводятся тут же через «+ Свой шкаф». */
  customs: WardrobeCustomCategory[];
  /** Текущая категория вещи: полка имеет приоритет над бакетом (гейт UX 2026-08-15). */
  selectedBucket: WardrobePickerBucket | null;
  selectedCustomId: number | null;
  onSelectBucket: (b: WardrobePickerBucket) => void;
  onSelectCustom: (id: number) => void;
  /** Создание новой полки (диалог внутри пикера) — родитель дописывает её в свой список. */
  onCreated: (cat: WardrobeCustomCategory) => void;
  onClose: () => void;
}

/**
 * D-94: выбор категории вещи гардероба — селект-паттерн аплоада, но состав свой (owner
 * 2026-08-15): РОВНО 4 базовых бакета, БЕЗ «Другое», плюс кастомные полки юзера и строка
 * «+ Свой шкаф». Полноэкранный Modal (обход sheet-жестов, как CategoryPicker); рядки —
 * display-тип его экрана групп. OTHER остаётся внутренним sentinel'ом промаха детекта — руками
 * его не выбрать, вещь из него вытаскивают в бакет или на полку.
 */
export function WardrobeCategoryPicker({
  visible,
  customs,
  selectedBucket,
  selectedCustomId,
  onSelectBucket,
  onSelectCustom,
  onCreated,
  onClose,
}: Props) {
  const insets = useSafeAreaInsets();
  const [createOpen, setCreateOpen] = useState(false);

  const row = (key: string, label: string, on: boolean, onPress: () => void) => (
    <Pressable
      key={key}
      onPress={onPress}
      style={({ pressed }) => [styles.groupRow, pressed ? styles.pressed : null]}
      accessibilityRole="button"
      accessibilityState={{ selected: on }}
      accessibilityLabel={label}
    >
      <Text style={styles.groupName} numberOfLines={1} adjustsFontSizeToFit>
        {label}
      </Text>
      {on ? <Ionicons name="checkmark" size={22} color={color.primaryDeep} /> : null}
    </Pressable>
  );

  return (
    <Modal visible={visible} animationType="slide" onRequestClose={onClose}>
      <View style={[styles.root, { paddingTop: insets.top + 4 }]}>
        <View style={styles.topBar}>
          <Pressable
            onPress={onClose}
            style={styles.iconBtn}
            accessibilityRole="button"
            accessibilityLabel="Закрыть"
          >
            <Ionicons name="close" size={22} color={color.ink} />
          </Pressable>
          <Text style={styles.title}>Шкаф</Text>
          <View style={styles.iconBtn} />
        </View>
        <ScrollView contentContainerStyle={{ paddingBottom: insets.bottom + space.xl }}>
          {WARDROBE_PICKER_BUCKETS.map((b) =>
            row(b, BUCKET_LABEL[b], selectedCustomId == null && selectedBucket === b, () =>
              onSelectBucket(b),
            ),
          )}
          {customs.map((c) =>
            row(`c${c.id}`, c.name, selectedCustomId === c.id, () => onSelectCustom(c.id)),
          )}
          <Pressable
            onPress={() => setCreateOpen(true)}
            style={({ pressed }) => [styles.groupRow, pressed ? styles.pressed : null]}
            accessibilityRole="button"
            accessibilityLabel="Свой шкаф"
          >
            <Text style={[styles.groupName, styles.createName]} numberOfLines={1}>
              + Свой шкаф
            </Text>
          </Pressable>
        </ScrollView>
      </View>
      <CreateCategoryDialog
        visible={createOpen}
        onCreated={onCreated}
        onClose={() => setCreateOpen(false)}
      />
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: space.gutter,
    paddingBottom: space.sm,
  },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  title: { flex: 1, textAlign: 'center', fontFamily: font.semibold, fontSize: 17, color: color.ink },
  pressed: { opacity: 0.55 },
  // Зеркало groupRow/groupName из CategoryPicker — lookbook-рядки с display-типом.
  groupRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 12,
    marginHorizontal: space.gutter,
    paddingVertical: 20,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  groupName: {
    flex: 1,
    fontFamily: font.display,
    fontSize: 22,
    letterSpacing: -0.6,
    color: color.ink,
  },
  createName: { color: color.primaryDeep },
});
