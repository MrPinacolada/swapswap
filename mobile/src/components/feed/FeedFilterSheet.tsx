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
import type { CategoryGroup, SizeOption } from '../../types/category';
import type { ItemCondition } from '../../types/item';
import { Button } from '../ui/Button';

export interface FeedFilterHandle {
  open: () => void;
}

const SNAP_POINTS = ['82%'];

interface Props {
  /** SWAP Kids (ux-gate): в Kids-режиме секции «Что ищешь?» нет (всё детское), размеры — детские
   * шкалы; в обычном — группы БЕЗ «Детское», вместо него мост-строка в режим. */
  kidsMode: boolean;
  onEnterKids: () => void;
  groups: CategoryGroup[];
  groupKey: string | null;
  condition: ItemCondition | null;
  includeWorn: boolean;
  sizes: string[]; // D-52: selected size codes (multi-select)
  sizeScales: Record<string, SizeOption[]>; // scale → chips (from the catalog)
  groupScales: Record<string, string[]>; // group_key → the size scales present in it
  onApply: (
    groupKey: string | null,
    condition: ItemCondition | null,
    includeWorn: boolean,
    sizes: string[],
  ) => void;
}

/** Feed filter sheet (D-42). Single-select «Что ищешь?» (type) + «Состояние» — the endpoint takes
 * lists, we send one value. Presented imperatively from the header trigger (B-18: present() must
 * run in the gesture frame). «Показать вещи» applies + closes; «Сбросить» clears the draft. */
export const FeedFilterSheet = forwardRef<FeedFilterHandle, Props>(function FeedFilterSheet(
  { kidsMode, onEnterKids, groups, groupKey, condition, includeWorn, sizes, sizeScales, groupScales, onApply },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const [group, setGroup] = useState<string | null>(groupKey);
  const [cond, setCond] = useState<ItemCondition | null>(condition);
  const [worn, setWorn] = useState<boolean>(includeWorn);
  const [sizeSel, setSizeSel] = useState<string[]>(sizes);

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        // Seed the draft from the currently applied filter each time it opens.
        setGroup(groupKey);
        setCond(condition);
        setWorn(includeWorn);
        setSizeSel(sizes);
        sheet.current?.present();
      },
    }),
    [groupKey, condition, includeWorn, sizes],
  );

  // D-52: the size chips available for the drafted group (KIDS spans height+shoe; one-size groups →
  // none). Section reveals only when a group is picked and it has a size axis (ux gate).
  // SWAP Kids: группа фиксирована (KIDS) → детские шкалы (рост + детская обувь) видны сразу.
  const sizeOptions: SizeOption[] = kidsMode
    ? (groupScales.KIDS ?? []).flatMap((s) => sizeScales[s] ?? [])
    : group != null
      ? (groupScales[group] ?? []).flatMap((s) => sizeScales[s] ?? [])
      : [];
  const pickGroup = (next: string | null): void => {
    setGroup(next);
    setSizeSel([]); // sizes are scale-specific → clearing on a group change avoids stale picks
  };
  const toggleSize = (code: string): void =>
    setSizeSel((cur) => (cur.includes(code) ? cur.filter((c) => c !== code) : [...cur, code]));

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  const apply = (): void => {
    onApply(group, cond, worn, sizeSel);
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
          {group != null || cond != null || worn || sizeSel.length > 0 ? (
            <Pressable
              onPress={() => { pickGroup(null); setCond(null); setWorn(false); }}
              hitSlop={8}
            >
              <Text style={styles.reset}>Сбросить</Text>
            </Pressable>
          ) : null}
        </View>

        {kidsMode ? null : (
          <>
            <Text style={styles.section}>Что ищешь?</Text>
            <View style={styles.chips}>
              <FilterChip label="Всё" active={group == null} onPress={() => pickGroup(null)} />
              {groups.map((g) => (
                <FilterChip
                  key={g.key}
                  label={g.name}
                  active={group === g.key}
                  onPress={() => pickGroup(group === g.key ? null : g.key)}
                />
              ))}
            </View>
            {/* ux-gate (must-have): чип «Детское» не исчезает молча — мост в режим SWAP Kids
                для тех, кто искал детское через фильтры по старой привычке. */}
            <Pressable
              onPress={() => {
                sheet.current?.dismiss();
                onEnterKids();
              }}
              style={styles.kidsBridge}
              accessibilityRole="button"
              accessibilityLabel="Ищешь детское? Включить SWAP Kids"
            >
              <Text style={styles.kidsBridgeText}>Ищешь детское?</Text>
              <Text style={styles.kidsBridgeCta}>Включить SWAP Kids →</Text>
            </Pressable>
          </>
        )}

        {/* D-52: «Мой размер» — reveals only after a group with a size axis is picked (chips match
            that group's scale). Multi-select (women span adjacent sizes — ux gate). Item-centric. */}
        {sizeOptions.length > 0 ? (
          <>
            <Text style={styles.section}>Мой размер</Text>
            <View style={styles.chips}>
              {sizeOptions.map((o) => (
                <FilterChip
                  key={o.code}
                  label={o.label}
                  active={sizeSel.includes(o.code)}
                  onPress={() => toggleSize(o.code)}
                />
              ))}
            </View>
          </>
        ) : null}

        <Text style={styles.section}>Состояние</Text>
        <View style={styles.chips}>
          <FilterChip label="Любое" active={cond == null} onPress={() => setCond(null)} />
          {/* §4: FAIR («С историей») is NOT a condition chip here — it's held out of the deck by
              default and controlled by the toggle below (no redundant «show only worn» filter). */}
          {conditionOptions
            .filter((o) => o.value !== 'FAIR')
            .map((o) => (
              <FilterChip
                key={o.value}
                label={o.title}
                active={cond === o.value}
                onPress={() => setCond((cur) => (cur === o.value ? null : o.value))}
              />
            ))}
        </View>

        {/* §4: FAIR is held out of the deck by default; this opt-in pulls it in. No «осторожно»
            framing — worn is never tied to visibility in the copy (feed-algorithm.md §4). */}
        <Pressable
          onPress={() => setWorn((v) => !v)}
          style={[styles.wornRow, worn ? styles.wornRowOn : null]}
          accessibilityRole="switch"
          accessibilityState={{ checked: worn }}
          accessibilityLabel="Показывать и вещи с историей"
        >
          <View style={styles.wornText}>
            <Text style={styles.wornLabel}>Показывать и вещи с историей</Text>
            <Text style={styles.wornHint}>Увидишь чуть больше вариантов рядом</Text>
          </View>
          <View style={[styles.track, worn ? styles.trackOn : null]}>
            <View style={[styles.knob, worn ? styles.knobOn : null]} />
          </View>
        </Pressable>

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
  kidsBridge: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 11,
    paddingHorizontal: 14,
    borderRadius: radius.lg,
    backgroundColor: color.accentTint,
  },
  kidsBridgeText: { fontFamily: font.medium, fontSize: 14, color: color.ink },
  kidsBridgeCta: { fontFamily: font.semibold, fontSize: 14, color: color.accentDeep },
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
  wornRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    marginTop: 4,
    paddingVertical: 12,
    paddingHorizontal: 14,
    borderRadius: radius.lg,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  wornRowOn: { borderColor: color.primaryDeep },
  wornText: { flex: 1, gap: 2 },
  wornLabel: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  wornHint: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  track: {
    width: 46,
    height: 28,
    borderRadius: radius.pill,
    backgroundColor: color.line,
    padding: 3,
    justifyContent: 'center',
  },
  trackOn: { backgroundColor: color.primaryDeep },
  knob: { width: 22, height: 22, borderRadius: 11, backgroundColor: color.bg, alignSelf: 'flex-start' },
  knobOn: { alignSelf: 'flex-end' },
  cta: { marginTop: 8 },
});
