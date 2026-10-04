import { Ionicons } from '@expo/vector-icons';
import { useMemo, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import {
  groupsWithSelection,
  shopCategoryRows,
  toggleExpandedGroup,
} from '../../lib/shopCategoryRows';
import type { ShopCategoryRow } from '../../lib/shopCategoryRows';
import { pricePresetLabel, SHOP_COPY, sizeGroups } from '../../lib/shopScreen';
import type { ShopFilterState } from '../../lib/shopScreen';
import {
  AXIS_LABEL,
  COLOR_FAMILIES,
  DETAIL_AXES,
  detailLabel,
  PRINT_ANY,
  SEARCH_COPY,
} from '../../lib/shopSearch';
import type { DimensionKind } from '../../lib/shopSearch';
import { color, font, radius } from '../../theme';
import type { CategoryGroup } from '../../types/category';
import type { ShopDetailAxis, ShopFilters } from '../../types/shopApi';

interface Props {
  kind: DimensionKind;
  /** Словарь позиции (`GET /shop/filters?position`, без скоупа); `null` пока не приехал. */
  catalog: ShopFilters | null;
  /** Справочник тип-групп (`GET /categories`) для строк групп в категориях. */
  groups: readonly CategoryGroup[];
  /** Фасеты по черновику (`scoped=true`): счётчики цвета и деталей; `null` — ещё в пути. */
  facets: ShopFilters | null;
  /** Запрос фасетов упал: «Считаем…» не висит, детали честно пусты. */
  facetsFailed?: boolean;
  /** `false` — сервер поиска не умеет: «Ещё» это только магазины. */
  details?: boolean;
  draft: ShopFilterState;
  patch: (p: Partial<ShopFilterState>) => void;
}

/**
 * Редактор одной оси, встроенный в панель поиска (владелец 03.10: «всё должно быть в рамках
 * одного экрана»). Раньше чип оси закрывал панель и открывал отдельную мини-шторку; теперь ось
 * раскрывается прямо под чипами, а выбор копится черновиком панели до кнопки «Показать».
 *
 * Категории: строки групп с раскрытием на месте (вариант H, владелец 22.09), без своего поля
 * поиска: поле в шапке этого же экрана уже ищет категорию по слову. Размеры и цена чипами, цвет
 * сеткой кружков 4×4 со счётчиками из фасетов, «Ещё» = детали по осям и магазины.
 */
export function ShopAxisEditor({
  kind,
  catalog,
  groups,
  facets,
  facetsFailed = false,
  details = true,
  draft,
  patch,
}: Props) {
  return (
    <View style={styles.wrap} accessibilityLabel={SEARCH_COPY.dimTitle[kind]}>
      {kind === 'category' ? (
        <CategoryBody catalog={catalog} groups={groups} draft={draft} patch={patch} />
      ) : kind === 'size' ? (
        <SizeBody catalog={catalog} draft={draft} patch={patch} />
      ) : kind === 'color' ? (
        <ColorBody facets={facets} draft={draft} patch={patch} />
      ) : kind === 'price' ? (
        <PriceBody catalog={catalog} draft={draft} patch={patch} />
      ) : (
        <MoreBody
          catalog={catalog}
          facets={facets}
          facetsFailed={facetsFailed}
          details={details}
          draft={draft}
          patch={patch}
        />
      )}
    </View>
  );
}

function toggleIn<T extends string | number>(list: T[], v: T): T[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
}

// ── Категория: строки групп с раскрытием на месте ─────────────────────────────────────────────

function CategoryBody({
  catalog,
  groups,
  draft,
  patch,
}: {
  catalog: ShopFilters | null;
  groups: readonly CategoryGroup[];
  draft: ShopFilterState;
  patch: (p: Partial<ShopFilterState>) => void;
}) {
  // Раскрытые группы: состояние ПРОСМОТРА, не фильтра. Группы с уже выбранными атомиками открыты
  // сразу: счётчик на свёрнутой строке говорит, что выбор есть, но искать его незачем.
  const [expanded, setExpanded] = useState<string[]>(() =>
    groupsWithSelection(catalog?.categories ?? [], draft.categories),
  );
  const rows = useMemo(
    () =>
      shopCategoryRows({
        categories: catalog?.categories ?? [],
        groups,
        selected: draft.categories,
        expanded,
        query: '',
      }),
    [catalog, groups, draft.categories, expanded],
  );
  if (rows.length === 0) return <Text style={styles.note}>{SEARCH_COPY.noOptions}</Text>;
  return (
    <View style={styles.rows}>
      {rows.map((row) =>
        row.kind === 'group' ? (
          <GroupRow
            key={`g:${row.key}`}
            row={row}
            onPress={() => setExpanded((cur) => toggleExpandedGroup(cur, row.key))}
          />
        ) : row.kind === 'all' ? (
          <AllRow key={row.key} row={row} onPress={() => patch({ categories: [] })} />
        ) : (
          <CategoryRow
            key={`c:${row.key}`}
            row={row}
            onPress={() => patch({ categories: toggleIn(draft.categories, row.key) })}
          />
        ),
      )}
    </View>
  );
}

// ── Размер ────────────────────────────────────────────────────────────────────────────────────

function SizeBody({
  catalog,
  draft,
  patch,
}: {
  catalog: ShopFilters | null;
  draft: ShopFilterState;
  patch: (p: Partial<ShopFilterState>) => void;
}) {
  const sizes = catalog?.sizes ?? [];
  if (sizes.length === 0) return <Text style={styles.note}>{SEARCH_COPY.noOptions}</Text>;
  // Подгруппы по шкале (28.09): одежда и обувь (на Kids рост и обувь) раздельно.
  return (
    <>
      {sizeGroups(sizes).map((group, _, all) => (
        <View key={group.label} style={styles.group}>
          {all.length > 1 ? <Text style={styles.subsection}>{group.label}</Text> : null}
          <View style={styles.chips}>
            {group.sizes.map((s) => (
              <FilterChip
                key={s.key}
                label={s.label}
                active={draft.sizes.includes(s.key)}
                onPress={() => patch({ sizes: toggleIn(draft.sizes, s.key) })}
              />
            ))}
          </View>
        </View>
      ))}
    </>
  );
}

// ── Цвет: сетка кружков 4×4 (холст, экран 05) ─────────────────────────────────────────────────

function ColorBody({
  facets,
  draft,
  patch,
}: {
  facets: ShopFilters | null;
  draft: ShopFilterState;
  patch: (p: Partial<ShopFilterState>) => void;
}) {
  const countOf = (key: string): number | null =>
    facets == null ? null : (facets.colors.find((c) => c.key === key)?.count ?? 0);
  return (
    <View style={styles.grid}>
      {COLOR_FAMILIES.map((fam) => {
        const n = countOf(fam.key);
        const on = draft.colors.includes(fam.key);
        const empty = n === 0;
        return (
          <Pressable
            key={fam.key}
            onPress={() => patch({ colors: toggleIn(draft.colors, fam.key) })}
            disabled={empty && !on}
            style={[styles.cell, empty && !on && styles.cellEmpty]}
            accessibilityRole="button"
            accessibilityState={{ selected: on, disabled: empty && !on }}
            accessibilityLabel={n == null ? fam.label : `${fam.label}, ${n}`}
          >
            <View style={[styles.swatchRing, on && styles.swatchRingOn]}>
              {fam.multi ? (
                <View style={styles.swatchMulti}>
                  <View style={[styles.wedge, { backgroundColor: '#c8102e' }]} />
                  <View style={[styles.wedge, { backgroundColor: '#f2c230' }]} />
                  <View style={[styles.wedge, { backgroundColor: '#2d4fa1' }]} />
                  <View style={[styles.wedge, { backgroundColor: '#3a8f4e' }]} />
                </View>
              ) : (
                <View style={[styles.swatch, { backgroundColor: fam.hex }, fam.pale && styles.swatchPale]} />
              )}
              {on ? (
                <View style={styles.swatchCheck}>
                  <Ionicons name="checkmark" size={16} color={fam.pale ? color.ink : color.white} />
                </View>
              ) : null}
            </View>
            <Text style={[styles.cellText, on && styles.cellTextOn]} numberOfLines={1}>
              {fam.label}
            </Text>
            {n != null ? <Text style={styles.cellCount}>{n}</Text> : null}
          </Pressable>
        );
      })}
    </View>
  );
}

// ── Цена: пресеты, одиночный выбор ────────────────────────────────────────────────────────────

function PriceBody({
  catalog,
  draft,
  patch,
}: {
  catalog: ShopFilters | null;
  draft: ShopFilterState;
  patch: (p: Partial<ShopFilterState>) => void;
}) {
  const presets = catalog?.price_presets ?? [];
  return (
    <View style={styles.chips}>
      {presets.map((max) => (
        <FilterChip
          key={max}
          label={pricePresetLabel(max)}
          active={draft.priceMax === max}
          onPress={() => patch({ priceMax: draft.priceMax === max ? null : max })}
        />
      ))}
      <FilterChip
        label={pricePresetLabel(null)}
        active={draft.priceMax == null}
        onPress={() => patch({ priceMax: null })}
      />
    </View>
  );
}

// ── Ещё: детали по осям и магазины ────────────────────────────────────────────────────────────

function MoreBody({
  catalog,
  facets,
  facetsFailed,
  details,
  draft,
  patch,
}: {
  catalog: ShopFilters | null;
  facets: ShopFilters | null;
  facetsFailed: boolean;
  details: boolean;
  draft: ShopFilterState;
  patch: (p: Partial<ShopFilterState>) => void;
}) {
  const byAxis = useMemo(() => {
    const m = new Map<ShopDetailAxis, { key: string; count: number }[]>();
    for (const d of facets?.details ?? []) {
      const list = m.get(d.axis) ?? [];
      list.push({ key: d.key, count: d.count });
      m.set(d.axis, list);
    }
    // «С принтом» (любой) первым: это главный вопрос оси, виды принта после него.
    const print = m.get('print');
    if (print) {
      print.sort((a, b) => (a.key === PRINT_ANY ? -1 : b.key === PRINT_ANY ? 1 : 0));
    }
    return m;
  }, [facets]);
  const stores = catalog?.stores ?? [];
  const anyDetails = DETAIL_AXES.some(
    (a) => (byAxis.get(a)?.length ?? 0) > 0 || draft[a].length > 0,
  );
  return (
    <>
      {!details ? null : facets == null && !facetsFailed ? (
        <Text style={styles.note}>{SEARCH_COPY.counting}</Text>
      ) : !anyDetails ? (
        <Text style={styles.note}>{SEARCH_COPY.noOptions}</Text>
      ) : (
        DETAIL_AXES.map((axis) => {
          const values = byAxis.get(axis) ?? [];
          // Выбранное, которого в фасетах уже нет (скоуп сузился), остаётся чипом: снять его
          // можно только видя.
          const extra = draft[axis].filter((k) => !values.some((v) => v.key === k));
          if (values.length === 0 && extra.length === 0) return null;
          return (
            <View key={axis} style={styles.group}>
              <Text style={styles.subsection}>{AXIS_LABEL[axis]}</Text>
              <View style={styles.chips}>
                {[...values, ...extra.map((k) => ({ key: k, count: 0 }))].map((v) => (
                  <FilterChip
                    key={v.key}
                    label={`${detailLabel(axis, v.key)} · ${v.count}`}
                    active={draft[axis].includes(v.key)}
                    onPress={() => patch({ [axis]: toggleIn(draft[axis], v.key) })}
                  />
                ))}
              </View>
            </View>
          );
        })
      )}
      {stores.length > 0 ? (
        <View style={styles.group}>
          <Text style={styles.subsection}>{SEARCH_COPY.sectionStores}</Text>
          <View style={styles.chips}>
            <FilterChip
              label={SEARCH_COPY.storesAll(stores.length)}
              active={draft.stores.length === 0}
              onPress={() => patch({ stores: [] })}
            />
            {stores.map((s) => (
              <FilterChip
                key={s.id}
                label={s.name}
                active={draft.stores.includes(s.id)}
                onPress={() => patch({ stores: toggleIn(draft.stores, s.id) })}
              />
            ))}
          </View>
        </View>
      ) : null}
    </>
  );
}

// ── Строки категорий ──────────────────────────────────────────────────────────────────────────

/** Число товаров справа в строке. Голая цифра: слово «товаров» сорок раз подряд это шум. */
function RowCount({ n }: { n: number }) {
  return <Text style={styles.rowCount}>{n}</Text>;
}

/**
 * Строка сброса. «Все категории» здесь не ещё одна категория, а ОТСУТСТВИЕ выбора, поэтому слева
 * не чекбокс, а галочка, и роль у строки радио-кнопочная.
 */
function AllRow({
  row,
  onPress,
}: {
  row: Extract<ShopCategoryRow, { kind: 'all' }>;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed ? styles.rowPressed : null]}
      accessibilityRole="radio"
      accessibilityState={{ selected: row.selected }}
      accessibilityLabel={`${SHOP_COPY.filtersAll}, товаров: ${row.count}`}
    >
      <View style={styles.rowMark}>
        {row.selected ? <Ionicons name="checkmark" size={18} color={color.ink} /> : null}
      </View>
      <Text style={[styles.rowText, row.selected ? styles.rowTextOn : null]} numberOfLines={1}>
        {SHOP_COPY.filtersAll}
      </Text>
      <RowCount n={row.count} />
    </Pressable>
  );
}

/** Строка тип-группы: раскрывает свои атомики на месте; счётчик выбранного стоит слева от числа
 *  товаров, чтобы свёрнутая группа не молчала про спрятанный внутри выбор. */
function GroupRow({
  row,
  onPress,
}: {
  row: Extract<ShopCategoryRow, { kind: 'group' }>;
  onPress: () => void;
}) {
  const picked = row.selectedCount > 0;
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed ? styles.rowPressed : null]}
      accessibilityRole="button"
      accessibilityState={{ expanded: row.expanded }}
      accessibilityLabel={
        picked
          ? `${row.name}, выбрано: ${row.selectedCount}, товаров: ${row.count}`
          : `${row.name}, товаров: ${row.count}`
      }
      accessibilityHint={row.expanded ? 'Свернёт список' : 'Покажет категории группы'}
    >
      <Text style={[styles.rowText, styles.groupText]} numberOfLines={1}>
        {row.name}
      </Text>
      {picked ? (
        <View style={styles.pickedBadge}>
          <Text style={styles.pickedBadgeText}>{row.selectedCount}</Text>
        </View>
      ) : null}
      <RowCount n={row.count} />
      <Ionicons name={row.expanded ? 'chevron-up' : 'chevron-down'} size={18} color={color.muted} />
    </Pressable>
  );
}

/** Строка атомика: чекбокс слева, мультивыбор. */
function CategoryRow({
  row,
  onPress,
}: {
  row: Extract<ShopCategoryRow, { kind: 'category' }>;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [
        styles.row,
        row.nested ? styles.rowNested : null,
        pressed ? styles.rowPressed : null,
      ]}
      accessibilityRole="checkbox"
      accessibilityState={{ checked: row.selected }}
      accessibilityLabel={
        row.groupName
          ? `${row.name}, ${row.groupName}, товаров: ${row.count}`
          : `${row.name}, товаров: ${row.count}`
      }
    >
      <View style={[styles.box, row.selected ? styles.boxOn : null]}>
        {row.selected ? <Ionicons name="checkmark" size={14} color={color.white} /> : null}
      </View>
      <View style={styles.rowTextWrap}>
        <Text style={[styles.rowText, row.selected ? styles.rowTextOn : null]} numberOfLines={1}>
          {row.name}
        </Text>
        {row.groupName ? <Text style={styles.rowSub}>{row.groupName}</Text> : null}
      </View>
      <RowCount n={row.count} />
    </Pressable>
  );
}

function FilterChip({ label, active, onPress }: { label: string; active: boolean; onPress: () => void }) {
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
  wrap: { gap: 12 },
  subsection: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  note: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted, paddingVertical: 8 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  group: { gap: 8 },
  // ── Категория: строки ─────────────────────────────────────────────────────────────────────
  // Минус четыре гасит часть `gap` блока: список это продолжение ряда чипов над ним.
  rows: { marginTop: -4 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 48, // тач-таргет: строка целиком, а не только чекбокс
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  rowNested: { paddingLeft: 8 },
  rowPressed: { opacity: 0.55 },
  rowMark: { width: 22, alignItems: 'center' },
  rowTextWrap: { flex: 1 },
  rowText: { flex: 1, fontFamily: font.medium, fontSize: 16, color: color.ink },
  rowTextOn: { fontFamily: font.semibold },
  rowSub: { fontFamily: font.regular, fontSize: 12, color: color.muted, marginTop: 1 },
  rowCount: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  groupText: { fontFamily: font.semibold },
  box: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: color.line,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Тот же графит, что у активного чипа: в Shop материал решения — деньги, не роза «беру».
  boxOn: { backgroundColor: color.ink, borderColor: color.ink },
  pickedBadge: {
    minWidth: 20,
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: radius.pill,
    backgroundColor: color.ink,
    alignItems: 'center',
  },
  pickedBadgeText: { fontFamily: font.semibold, fontSize: 12, color: color.white },
  // ── Цвет: сетка 4×4 ───────────────────────────────────────────────────────────────────────
  grid: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 14 },
  cell: { width: '25%', alignItems: 'center', gap: 6, minHeight: 72 },
  cellEmpty: { opacity: 0.35 },
  // Кольцо шире кружка на 3 с каждой стороны: выбор читается рамкой, а не сменой цвета.
  swatchRing: {
    width: 50,
    height: 50,
    borderRadius: 25,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: 'transparent',
  },
  swatchRingOn: { borderColor: color.ink },
  swatch: { width: 40, height: 40, borderRadius: 20 },
  // Белый и бежевый сливаются с бумагой: у них линия плотнее.
  swatchPale: { borderWidth: 1, borderColor: color.line },
  swatchMulti: {
    width: 40,
    height: 40,
    borderRadius: 20,
    overflow: 'hidden',
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  wedge: { width: '50%', height: '50%' },
  swatchCheck: { position: 'absolute' },
  cellText: { fontFamily: font.medium, fontSize: 12, color: color.ink },
  cellTextOn: { fontFamily: font.semibold },
  cellCount: { fontFamily: font.regular, fontSize: 11, color: color.muted, marginTop: -4 },
  // ── Чипы ──────────────────────────────────────────────────────────────────────────────────
  chip: {
    borderRadius: radius.pill,
    paddingVertical: 9,
    paddingHorizontal: 14,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  chipOn: { backgroundColor: color.ink, borderColor: color.ink },
  chipText: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  chipTextOn: { color: color.white, fontFamily: font.semibold },
});
