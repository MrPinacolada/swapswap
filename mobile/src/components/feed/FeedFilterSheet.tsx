import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { conditionOptions } from '../../lib/itemText';
import { color, font, radius, space } from '../../theme';
import type { CategoryGroup } from '../../types/category';
import type { ItemCondition } from '../../types/item';
import { Button } from '../ui/Button';

export interface FeedFilterHandle {
  open: () => void;
}

const SNAP_POINTS = ['82%'];

interface Props {
  groups: CategoryGroup[];
  groupKey: string | null;
  condition: ItemCondition | null;
  onApply: (groupKey: string | null, condition: ItemCondition | null) => void;
}

/** Feed filter sheet (D-42). Single-select «Что ищешь?» (type) + «Состояние» — the endpoint takes
 * lists, we send one value. Presented imperatively from the header trigger (B-18: present() must
 * run in the gesture frame). «Показать вещи» applies + closes; «Сбросить» clears the draft. */
export const FeedFilterSheet = forwardRef<FeedFilterHandle, Props>(function FeedFilterSheet(
  { groups, groupKey, condition, onApply },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const [group, setGroup] = useState<string | null>(groupKey);
  const [cond, setCond] = useState<ItemCondition | null>(condition);

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        // Seed the draft from the currently applied filter each time it opens.
        setGroup(groupKey);
        setCond(condition);
        sheet.current?.present();
      },
    }),
    [groupKey, condition],
  );

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  const apply = (): void => {
    onApply(group, cond);
    sheet.current?.dismiss();
  };

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={SNAP_POINTS}
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + space.lg }]}
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.head}>
          <Text style={styles.title}>Фильтры</Text>
          {group != null || cond != null ? (
            <Pressable onPress={() => { setGroup(null); setCond(null); }} hitSlop={8}>
              <Text style={styles.reset}>Сбросить</Text>
            </Pressable>
          ) : null}
        </View>

        <Text style={styles.section}>Что ищешь?</Text>
        <View style={styles.chips}>
          <FilterChip label="Всё" active={group == null} onPress={() => setGroup(null)} />
          {groups.map((g) => (
            <FilterChip
              key={g.key}
              label={g.name}
              active={group === g.key}
              onPress={() => setGroup((cur) => (cur === g.key ? null : g.key))}
            />
          ))}
        </View>

        <Text style={styles.section}>Состояние</Text>
        <View style={styles.chips}>
          <FilterChip label="Любое" active={cond == null} onPress={() => setCond(null)} />
          {conditionOptions.map((o) => (
            <FilterChip
              key={o.value}
              label={o.title}
              active={cond === o.value}
              onPress={() => setCond((cur) => (cur === o.value ? null : o.value))}
            />
          ))}
        </View>

        <Button label="Показать вещи" onPress={apply} style={styles.cta} />
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

function FilterChip({
  label,
  active,
  onPress,
}: {
  label: string;
  active: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={[styles.chip, active ? styles.chipOn : null]}
      accessibilityRole="button"
      accessibilityState={{ selected: active }}
    >
      <Text style={[styles.chipText, active ? styles.chipTextOn : null]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: space.sm, gap: 12 },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  title: { fontFamily: font.display, fontSize: 24, letterSpacing: -0.6, color: color.ink },
  reset: { fontFamily: font.semibold, fontSize: 15, color: color.accentDeep },
  section: { fontFamily: font.semibold, fontSize: 14, color: color.ink, marginTop: 4 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    borderRadius: radius.pill,
    paddingVertical: 9,
    paddingHorizontal: 14,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  chipOn: { backgroundColor: color.primaryDeep, borderColor: color.primaryDeep },
  chipText: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  chipTextOn: { color: color.onAccent, fontFamily: font.semibold },
  cta: { marginTop: 8 },
});
