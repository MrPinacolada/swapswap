import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { colorFamily } from '../../lib/shopSearch';
import type { DimensionKind, StripChip } from '../../lib/shopSearch';
import { color, font, radius } from '../../theme';

interface Props {
  chips: StripChip[];
  /** Какая ось сейчас раскрыта редактором под чипами. */
  openDim?: DimensionKind | null;
  /** Тап по телу чипа: раскрыть ось под чипами (или вернуть текст запроса в поле). */
  onOpen: (dim: DimensionKind | 'query') => void;
  /** Крестик на выбранном чипе. */
  onClear: (dim: DimensionKind | 'query') => void;
}

/**
 * Чипы уточнений активного запроса: остаток слов, затем оси «Категория · Размер · Цвет · Цена ·
 * Ещё»; выбранная ось показывает значение и крестик, пустая — ключ и шеврон.
 *
 * Живут В ПАНЕЛИ ПОИСКА, а не строкой над колодой (владелец 03.10): полоса под шапкой отнимала у
 * карточки 44 pt высоты, то есть платила просмотром вещи за то, что нужно раз в минуту. Ту же
 * полосу в роли сводки владелец уже снимал 22.09 по той же причине. Над колодой про активный
 * запрос говорит точка на лупе, а править его идут в лупу. Здесь места хватает, поэтому чипы
 * переносятся по строкам, а не прокручиваются вбок.
 *
 * Тап по чипу оси раскрывает её редактор под этим же рядом (`ShopAxisEditor`), экран поиска
 * остаётся на месте: отдельная шторка на каждую ось выкидывала из поиска (владелец 03.10).
 */
export function RefineChips({ chips, openDim = null, onOpen, onClear }: Props) {
  return (
    <View style={styles.wrap} accessibilityRole="toolbar" accessibilityLabel="Уточнения поиска">
      {chips.map((chip) => {
        const dim = chip.kind === 'query' ? 'query' : chip.dim;
        const active = chip.kind === 'query' || chip.active;
        const open = dim !== 'query' && dim === openDim;
        return (
          <View key={dim} style={[styles.chip, active && styles.chipOn, open && styles.chipOpen]}>
            <Pressable
              onPress={() => onOpen(dim)}
              style={styles.chipBody}
              accessibilityRole="button"
              accessibilityState={dim === 'query' ? { selected: active } : { selected: active, expanded: open }}
              accessibilityLabel={chip.label}
              accessibilityHint={open ? 'Свернуть' : active ? 'Изменить' : 'Выбрать'}
            >
              {chip.kind === 'axis' && chip.swatch ? (
                <View style={[styles.swatch, { backgroundColor: colorFamily(chip.swatch).hex }]} />
              ) : null}
              <Text style={[styles.text, active && styles.textOn]} numberOfLines={1}>
                {chip.label}
              </Text>
              {!active ? (
                <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={14} color={open ? color.ink : color.muted} />
              ) : null}
            </Pressable>
            {active ? (
              <Pressable
                onPress={() => onClear(dim)}
                style={styles.x}
                accessibilityRole="button"
                accessibilityLabel={`Снять: ${chip.label}`}
              >
                <Ionicons name="close" size={14} color={color.white} />
              </Pressable>
            ) : null}
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    height: 36,
    maxWidth: '100%',
    flexDirection: 'row',
    alignItems: 'center',
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    // Прозрачная рамка у всех: раскрытие оси красит её, а не добавляет, и чип не прыгает.
    borderWidth: 1.5,
    borderColor: 'transparent',
  },
  // Графит выбора (материал решения в Shop — деньги, не роза «беру»).
  chipOn: { backgroundColor: color.ink, borderColor: color.ink },
  // Раскрытая ось: графитовая обводка, чтобы было видно, чей редактор стоит под рядом чипов.
  chipOpen: { borderColor: color.ink },
  chipBody: {
    height: 33,
    flexShrink: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
  },
  text: { fontFamily: font.medium, fontSize: 14, color: color.ink, flexShrink: 1 },
  textOn: { fontFamily: font.semibold, color: color.white },
  // Отдельная цель 32×36 у крестика: снятие и правка — разные жесты.
  x: { width: 32, height: 33, alignItems: 'center', justifyContent: 'center', marginLeft: -6 },
  swatch: { width: 14, height: 14, borderRadius: 7, borderWidth: 1, borderColor: 'rgba(255,255,255,0.4)' },
});
