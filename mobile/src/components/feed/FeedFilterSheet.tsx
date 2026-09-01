import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { conditionOptions } from '../../lib/itemText';
import { windowFit } from '../../lib/narrowLayout';
import { wornFilterState } from '../../lib/wornFilter';
import { color, font, radius, space } from '../../theme';
import type { CategoryGroup, SizeOption } from '../../types/category';
import type { ItemCondition } from '../../types/item';
import { Button } from '../ui/Button';
import { RangeSlider } from '../ui/RangeSlider';

export interface FeedFilterHandle {
  open: () => void;
}

const SNAP_POINTS = ['82%'];

interface Props {
  /** SWAP Kids (owner, 2026-07-15): переключатель режима живёт ЗДЕСЬ, в шторке (не в шапке —
   * «слишком бросается в глаза»). В Kids-драфте секции «Что ищешь?» нет (всё детское),
   * размеры — детские шкалы. Применяется вместе с фильтрами по «Показать вещи». */
  kids: boolean;
  groups: CategoryGroup[];
  groupKey: string | null;
  condition: ItemCondition | null;
  includeWorn: boolean;
  /** `UserRead.feed_worn_filter_supported`: сервер слушает `include_worn`. false (колода) →
   * строки тумблера в шторке нет — управлять нечем. Значение `includeWorn` при этом НЕ
   * трогаем ни здесь, ни на экране: флаг обратим (см. `lib/wornFilter`). */
  wornFilterSupported: boolean;
  sizes: string[]; // D-52: selected size codes (multi-select)
  sizeScales: Record<string, SizeOption[]>; // scale → chips (from the catalog)
  groupScales: Record<string, string[]>; // group_key → the size scales present in it
  onApply: (
    kids: boolean,
    groupKey: string | null,
    condition: ItemCondition | null,
    includeWorn: boolean,
    sizes: string[],
  ) => void;
  /** §4.2 (ревью 2026-08-28): шторка закрывает карточку — dwell-часы деки должны стоять. */
  onVisibleChange?: (visible: boolean) => void;
}

/** Feed filter sheet (D-42). Single-select «Что ищешь?» (type) + «Состояние» — the endpoint takes
 * lists, we send one value. Presented imperatively from the header trigger (B-18: present() must
 * run in the gesture frame). «Показать вещи» applies + closes; «Сбросить» clears the draft. */
export const FeedFilterSheet = forwardRef<FeedFilterHandle, Props>(function FeedFilterSheet(
  {
    kids,
    groups,
    groupKey,
    condition,
    includeWorn,
    wornFilterSupported,
    sizes,
    sizeScales,
    groupScales,
    onApply,
    onVisibleChange,
  },
  ref,
) {
  const insets = useSafeAreaInsets();
  const fit = windowFit(useWindowDimensions().width); // M-04: узкое окно
  const sheet = useRef<BottomSheetModal>(null);
  const [kidsDraft, setKidsDraft] = useState<boolean>(kids);
  const [group, setGroup] = useState<string | null>(groupKey);
  const [cond, setCond] = useState<ItemCondition | null>(condition);
  const [worn, setWorn] = useState<boolean>(includeWorn);
  const [sizeSel, setSizeSel] = useState<string[]>(sizes);
  // Видимость строки и её вклад в «есть что сбрасывать» — из одного правила, чтобы «Сбросить»
  // не появлялось ради фильтра, которого на экране нет.
  const wornRule = wornFilterState({ includeWorn: worn, supported: wornFilterSupported });
  // Kids-слайдеры: [lo, hi] индексы по каждой шкале; отсутствие ключа = полный диапазон.
  const [kidsRanges, setKidsRanges] = useState<Record<string, [number, number]>>({});

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        // Seed the draft from the currently applied filter each time it opens.
        setKidsDraft(kids);
        setGroup(groupKey);
        setCond(condition);
        setWorn(includeWorn);
        setSizeSel(sizes);
        // Восстанавливаем диапазоны слайдеров из применённых size-кодов.
        const ranges: Record<string, [number, number]> = {};
        for (const [scale, opts] of Object.entries(sizeScales)) {
          const idxs = opts
            .map((o, i) => (sizes.includes(o.code) ? i : -1))
            .filter((i) => i >= 0);
          if (idxs.length > 0) ranges[scale] = [Math.min(...idxs), Math.max(...idxs)];
        }
        setKidsRanges(ranges);
        onVisibleChange?.(true);
        sheet.current?.present();
      },
    }),
    [kids, groupKey, condition, includeWorn, sizes, sizeScales, onVisibleChange],
  );

  const pickKids = (next: boolean): void => {
    if (next === kidsDraft) return;
    setKidsDraft(next);
    setGroup(null); // группы/размеры режимов несовместимы (взрослые ↔ рост) — чистим драфт
    setSizeSel([]);
    setKidsRanges({});
  };

  // D-52: the size chips available for the drafted group (KIDS spans height+shoe; one-size groups →
  // none). Section reveals only when a group is picked and it has a size axis (ux gate).
  // SWAP Kids: группа фиксирована (KIDS) → детские шкалы (рост + детская обувь) видны сразу.
  const sizeOptions: SizeOption[] =
    group != null && !kidsDraft
      ? (groupScales[group] ?? []).flatMap((s) => sizeScales[s] ?? [])
      : [];
  // Kids (owner, 2026-07-15): рост и обувь — два RANGE-СЛАЙДЕРА (не стена чипов). Диапазон
  // мапится в тот же multi-select sizes[]-контракт (все коды внутри «от–до»); полный диапазон
  // = фильтра нет.
  const KIDS_SCALE_TITLES: Record<string, string> = {
    KIDS_HEIGHT: 'Рост',
    KIDS_SHOE: 'Размер обуви',
  };
  const kidsScaleSections: { scale: string; title: string; options: SizeOption[] }[] = kidsDraft
    ? (groupScales.KIDS ?? [])
        .map((s) => ({
          scale: s,
          title: KIDS_SCALE_TITLES[s] ?? 'Мой размер',
          options: sizeScales[s] ?? [],
        }))
        .filter((sec) => sec.options.length > 0)
    : [];
  const rangeOf = (scale: string): [number, number] => {
    const opts = sizeScales[scale] ?? [];
    const found = kidsRanges[scale];
    return found ?? [0, Math.max(opts.length - 1, 0)];
  };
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
    // Kids: диапазоны слайдеров → плоский список size-кодов (полный диапазон = без фильтра).
    const kidsSizes = kidsDraft
      ? kidsScaleSections.flatMap(({ scale, options }) => {
          const [lo, hi] = rangeOf(scale);
          if (lo === 0 && hi === options.length - 1) return [];
          return options.slice(lo, hi + 1).map((o) => o.code);
        })
      : sizeSel;
    onApply(kidsDraft, kidsDraft ? null : group, cond, worn, kidsSizes);
    sheet.current?.dismiss();
  };

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={SNAP_POINTS}
      enablePanDownToClose
      onDismiss={() => onVisibleChange?.(false)}
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView
        contentContainerStyle={[
          styles.content,
          { paddingBottom: insets.bottom + space.lg, paddingHorizontal: fit.gutter },
        ]}
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.head}>
          {/* M-04: в узком окне «Фильтры» в Unbounded 24 вместе со «Сбросить» не помещались в
              строку и рвались переносом. Кегль падает только ниже 300 dp. */}
          <Text
            style={[styles.title, fit.narrow && { fontSize: fit.sheetTitleFontSize }]}
            numberOfLines={1}
          >
            Фильтры
          </Text>
          {group != null || cond != null || wornRule.active || sizeSel.length > 0 ? (
            <Pressable
              onPress={() => {
                pickGroup(null);
                setCond(null);
                // Спрятанный тумблер «Сбросить» не гасит: человек его не видит и снять не
                // просил, а откат серверного флага обязан вернуть ему прежний выбор.
                if (wornRule.visible) setWorn(false);
              }}
              hitSlop={8}
            >
              <Text style={styles.reset}>Сбросить</Text>
            </Pressable>
          ) : null}
        </View>

        {/* SWAP Kids — переключатель режима (owner: в шторке, не в шапке). Заодно это и мост
            «где детское?» для тех, кто ищет его в фильтрах (ux-gate must-have). */}
        <Text style={styles.section}>Лента</Text>
        <View style={styles.chips}>
          <FilterChip label="Вся лента" active={!kidsDraft} onPress={() => pickKids(false)} />
          <FilterChip label="SWAP Kids · детское" active={kidsDraft} onPress={() => pickKids(true)} />
        </View>

        {kidsDraft ? null : (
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

        {/* SWAP Kids: рост и обувь — два range-слайдера «от–до» (owner: не стена чипов). */}
        {kidsScaleSections.map(({ scale, title, options }) => {
          const [lo, hi] = rangeOf(scale);
          const full = lo === 0 && hi === options.length - 1;
          return (
            <View key={scale} style={styles.kidsScaleSection}>
              <View style={styles.kidsScaleHead}>
                <Text style={styles.section}>{title}</Text>
                <Text style={styles.kidsScaleValue}>
                  {full ? 'любой' : `${options[lo]!.label} — ${options[hi]!.label}`}
                </Text>
              </View>
              <RangeSlider
                count={options.length}
                lo={lo}
                hi={hi}
                onChange={(nextLo, nextHi) =>
                  setKidsRanges((cur) => ({ ...cur, [scale]: [nextLo, nextHi] }))
                }
              />
            </View>
          );
        })}

        <Text style={styles.section}>Состояние</Text>
        <View style={styles.chips}>
          <FilterChip label="Любое" active={cond == null} onPress={() => setCond(null)} />
          {/* §4: FAIR («С историей») is NOT a condition chip here — it's held out of the deck by
              default; where the server still gates it, the opt-in below is the only control
              (no redundant «show only worn» filter). */}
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
            framing — worn is never tied to visibility in the copy (feed-algorithm.md §4).
            Строки нет, когда сервер `include_worn` не слушает (колода): мёртвой ручке на
            экране не место. Секции у неё своей нет, а раскладка держится на `content.gap`,
            поэтому исчезает она без сиротского заголовка и без дырки перед кнопкой. */}
        {wornRule.visible ? (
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
        ) : null}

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
  title: { fontFamily: font.display, fontSize: 24, letterSpacing: -0.6, color: color.ink, flexShrink: 1 },
  reset: { fontFamily: font.semibold, fontSize: 15, color: color.accentDeep },
  section: { fontFamily: font.semibold, fontSize: 14, color: color.ink, marginTop: 4 },
  kidsScaleSection: { gap: 2 },
  kidsScaleHead: {
    flexDirection: 'row',
    alignItems: 'baseline',
    justifyContent: 'space-between',
  },
  kidsScaleValue: { fontFamily: font.semibold, fontSize: 14, color: color.accentDeep },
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
