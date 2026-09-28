import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
  BottomSheetTextInput,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { searchEmptyHint, searchPlaceholder } from '../../lib/categorySearch';
import { windowFit } from '../../lib/narrowLayout';
import {
  groupsWithSelection,
  shopCategoryRows,
  toggleExpandedGroup,
} from '../../lib/shopCategoryRows';
import type { ShopCategoryRow } from '../../lib/shopCategoryRows';
import {
  pricePresetLabel,
  SHOP_COPY,
  SHOP_FILTERS_EMPTY,
  shopFiltersActive,
  showProductsLabel,
  sizeGroups,
} from '../../lib/shopScreen';
import type { ShopFilterState } from '../../lib/shopScreen';
import { LAYER_SIZE } from '../../lib/layerWordmark';
import type { FeedPosition } from '../../lib/shopFeed';
import { color, font, radius, space } from '../../theme';
import type { CategoryGroup } from '../../types/category';
import type { ShopFilters } from '../../types/shopApi';
import { LayerWordmark } from '../feed/LayerWordmark';
import { Button } from '../ui/Button';

export interface ShopFilterHandle {
  open: () => void;
}

const SNAP_POINTS = ['82%'];

interface Props {
  /** Чья лента: подпись «SWAP Shop» / «SWAP Kids» рядом с заголовком. */
  position: FeedPosition;
  /** Источники чипов (`GET /shop/filters?position`); `null` пока не приехали. */
  catalog: ShopFilters | null;
  /** Справочник тип-групп (`GET /categories`) — русские имена строк групп. Пустой = ещё не
   *  приехал: блок покажет атомики плоским списком, а не замрёт. */
  groups?: readonly CategoryGroup[];
  applied: ShopFilterState;
  /** Сколько товаров под черновиком; `null` = не знаем (кнопка без числа). */
  countFor?: (draft: ShopFilterState) => number | null;
  onApply: (next: ShopFilterState) => void;
  /** Шторка закрывает карточку — dwell-часы деки должны стоять. */
  onVisibleChange?: (visible: boolean) => void;
}

/**
 * Шторка фильтров SWAP Shop (кадр 15) по образцу `feed/FeedFilterSheet`: та же ручка и фон,
 * «Сбросить» в заголовке, кнопка «Показать N товаров». Секции: «Что ищем» (атомики из фидов,
 * мультивыбор), «Размер», «Цена» пресетами, «Магазины», «Только» («Есть мой размер»;
 * «Со скидкой» убран владельцем 25.09). Пола нет (D-0.19). Черновик сеется из применённого
 * при каждом открытии; смена ленты сбрасывает фильтры на экране, не здесь.
 *
 * «Что ищем» — СТРОКИ, не чипы (вариант H, владелец 22.09). Тридцать атомиков облаком чипов
 * занимали одиннадцать рядов и съедали весь первый экран шторки: до «Размера» и «Цены» человек
 * доскроллить уже не мог. Вместо них поиск по каталогу и десяток строк групп, свёрнутых по
 * умолчанию; раскрытая группа показывает свои атомики строками с чекбоксами. Остальные секции
 * остаются на чипах: там короткие метки (S, M, «до 2 000 ₽»), и ряд из них читается быстрее
 * столбца строк.
 *
 * «Есть мой размер»: своего размера в профиле нет (бэк, `FeedFilters`), поэтому чип это то же
 * самое, что выбранные размеры. Без выбранных размеров его НЕТ вовсе (QA-11): чип, который на
 * тап отвечает подсказкой «Выбери размер выше», это ручка без действия.
 */
export const ShopFilterSheet = forwardRef<ShopFilterHandle, Props>(function ShopFilterSheet(
  { position, catalog, groups, applied, countFor, onApply, onVisibleChange },
  ref,
) {
  const insets = useSafeAreaInsets();
  const fit = windowFit(useWindowDimensions().width);
  const sheet = useRef<BottomSheetModal>(null);
  const [draft, setDraft] = useState<ShopFilterState>(applied);
  // Поиск и раскрытые группы — состояние ПРОСМОТРА, не фильтра: «Сбросить» их не трогает.
  const [query, setQuery] = useState('');
  const [expanded, setExpanded] = useState<string[]>([]);

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        setDraft(applied);
        setQuery('');
        // Группы с уже выбранными атомиками открыты сразу: счётчик на свёрнутой строке говорит,
        // что выбор есть, но менять его, начиная с поиска этого выбора, незачем.
        setExpanded(groupsWithSelection(catalog?.categories ?? [], applied.categories));
        onVisibleChange?.(true);
        sheet.current?.present();
      },
    }),
    [applied, catalog, onVisibleChange],
  );

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  const toggleIn = <T extends string | number>(list: T[], v: T): T[] =>
    list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
  const patch = (p: Partial<ShopFilterState>): void => setDraft((cur) => ({ ...cur, ...p }));

  const apply = (): void => {
    onApply(draft);
    sheet.current?.dismiss();
  };

  const categoryRows = useMemo(
    () =>
      shopCategoryRows({
        categories: catalog?.categories ?? [],
        groups: groups ?? [],
        selected: draft.categories,
        expanded,
        query,
      }),
    [catalog, groups, draft.categories, expanded, query],
  );
  const searching = query.trim().length > 0;
  const kidsCopy = position === 'kids';

  const presets = catalog?.price_presets ?? [];
  const mySizeOn = draft.sizes.length > 0;
  // Чип показываем ТОЛЬКО когда размеры уже выбраны (QA-11): «моего» размера в профиле нет, и
  // без выбора тап по чипу не делал ничего — оставалась подсказка «Выбери размер выше», то есть
  // мёртвая ручка с инструкцией вместо действия. Нет выбора — нет и чипа.
  const showMySize = (catalog?.only.my_size ?? false) && (catalog?.sizes.length ?? 0) > 0 && mySizeOn;
  const count = countFor ? countFor(draft) : null;

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={SNAP_POINTS}
      enablePanDownToClose
      // Поле поиска внутри шторки: `interactive` поднимает её над клавиатурой, `restore`
      // возвращает на место, когда фокус ушёл. Без этого клавиатура накрывает нижние строки
      // списка, а закрыть её нечем — шторка занимает экран целиком.
      keyboardBehavior="interactive"
      keyboardBlurBehavior="restore"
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
        // С открытой клавиатурой первый тап по строке обязан выбрать категорию, а не просто
        // спрятать клавиатуру: иначе каждый выбор после поиска стоит двух тапов.
        keyboardShouldPersistTaps="handled"
      >
        <View style={styles.head}>
          <View style={styles.titleWords}>
            <Text
              style={[styles.title, fit.narrow && { fontSize: fit.sheetTitleFontSize }]}
              numberOfLines={1}
            >
              {SHOP_COPY.filtersTitle}
            </Text>
            {/* Имя ленты тем же вордмарком, что в шапке: видно, чью колоду фильтруем. */}
            <LayerWordmark position={position} size={LAYER_SIZE.section} />
          </View>
          {shopFiltersActive(draft) ? (
            <Pressable onPress={() => setDraft(SHOP_FILTERS_EMPTY)} hitSlop={8}>
              <Text style={styles.reset}>{SHOP_COPY.filtersReset}</Text>
            </Pressable>
          ) : null}
        </View>

        <Text style={styles.section}>{SHOP_COPY.filtersWhat}</Text>
        <View style={styles.searchWrap}>
          <Ionicons name="search" size={18} color={color.muted} />
          {/* `BottomSheetTextInput`, а не обычный: только он отдаёт фокус шторке, иначе gorhom
              не узнаёт про клавиатуру и не поднимает содержимое, а скролл списка ниже
              перехватывает жест у поля. */}
          <BottomSheetTextInput
            style={styles.search}
            value={query}
            onChangeText={setQuery}
            placeholder={searchPlaceholder(kidsCopy)}
            placeholderTextColor={color.muted}
            autoCorrect={false}
            returnKeyType="search"
            accessibilityLabel="Поиск категории"
          />
          {searching ? (
            <Pressable
              onPress={() => setQuery('')}
              hitSlop={10}
              accessibilityRole="button"
              accessibilityLabel="Очистить поиск"
            >
              <Ionicons name="close-circle" size={18} color={color.muted} />
            </Pressable>
          ) : null}
        </View>
        {searching && categoryRows.length === 0 ? (
          <View style={styles.searchEmpty}>
            <Text style={styles.searchEmptyTitle}>{SHOP_COPY.filtersSearchEmpty}</Text>
            <Text style={styles.searchEmptyBody}>{searchEmptyHint(kidsCopy)}</Text>
          </View>
        ) : (
          <View style={styles.rows}>
            {categoryRows.map((row) =>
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
        )}

        {(catalog?.sizes.length ?? 0) > 0 ? (
          <>
            <Text style={styles.section}>{SHOP_COPY.filtersSize}</Text>
            {/* Подгруппы по шкале (28.09): одежда и обувь (на Kids рост и обувь) раздельно. Одна
                шкала — без подзаголовка, как было. */}
            {sizeGroups(catalog!.sizes).map((group, _, all) => (
              <View key={group.label} style={styles.sizeGroup}>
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
        ) : null}

        <Text style={styles.section}>{SHOP_COPY.filtersPrice}</Text>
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

        {(catalog?.stores.length ?? 0) > 0 ? (
          <>
            <Text style={styles.section}>{SHOP_COPY.filtersStores}</Text>
            <View style={styles.chips}>
              <FilterChip
                label={`Все ${catalog!.stores.length}`}
                active={draft.stores.length === 0}
                onPress={() => patch({ stores: [] })}
              />
              {catalog!.stores.map((s) => (
                <FilterChip
                  key={s.id}
                  label={s.name}
                  active={draft.stores.includes(s.id)}
                  onPress={() => patch({ stores: toggleIn(draft.stores, s.id) })}
                />
              ))}
            </View>
          </>
        ) : null}

        {showMySize ? (
          <>
            <Text style={styles.section}>{SHOP_COPY.filtersOnly}</Text>
            <View style={styles.chips}>
              {/* Чип есть только при выбранных размерах, поэтому он всегда горит, а тап по нему
                  их снимает — одно действие, без подсказок (QA-11). */}
              <FilterChip
                label={SHOP_COPY.filtersMySize}
                active
                onPress={() => patch({ sizes: [] })}
              />
            </View>
          </>
        ) : null}

        <Button label={showProductsLabel(count)} onPress={apply} style={styles.cta} />
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

/** Число товаров справа в строке. Голая цифра: слово «товаров» повторённое сорок раз — шум. */
function RowCount({ n }: { n: number }) {
  return <Text style={styles.rowCount}>{n}</Text>;
}

/**
 * Строка сброса. «Всё» здесь не ещё одна категория, а ОТСУТСТВИЕ выбора, поэтому слева не
 * чекбокс (квадрат обещал бы, что галку можно снять — снимается она выбором другой строки), а
 * галочка, и роль у строки радио-кнопочная: выбор один из взаимоисключающих.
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

/** Строка тип-группы: раскрывает свои атомики НА МЕСТЕ. Счётчик выбранного стоит слева от числа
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
      <Ionicons
        name={row.expanded ? 'chevron-up' : 'chevron-down'}
        size={18}
        color={color.muted}
      />
    </Pressable>
  );
}

/** Строка атомика: чекбокс слева, мультивыбор. В поиске под названием стоит имя своей группы,
 *  иначе «Платья» из детского и взрослого каталога не отличить. */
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

function FilterChip({
  label,
  active,
  onPress,
  hint,
}: {
  label: string;
  active: boolean;
  onPress: () => void;
  hint?: string;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={[styles.chip, active ? styles.chipOn : null]}
      accessibilityRole="button"
      accessibilityState={{ selected: active }}
      accessibilityHint={hint}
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
  titleWords: { flexDirection: 'row', alignItems: 'baseline', gap: 10, flexShrink: 1 },
  title: { fontFamily: font.display, fontSize: 24, letterSpacing: -0.6, color: color.ink, flexShrink: 1 },
  reset: { fontFamily: font.semibold, fontSize: 15, color: color.accentDeep },
  section: { fontFamily: font.semibold, fontSize: 14, color: color.ink, marginTop: 4 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  sizeGroup: { gap: 8 },
  subsection: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  // ── «Что ищем»: поиск + строки (вариант H) ──────────────────────────────────────────────────
  searchWrap: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 14,
    height: 46,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  search: { flex: 1, fontFamily: font.regular, fontSize: 16, color: color.ink, padding: 0 },
  searchEmpty: { paddingVertical: space.lg, gap: 6 },
  searchEmptyTitle: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  searchEmptyBody: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  // Минус четыре гасит часть `gap` шторки: список это продолжение поля поиска, а не отдельный
  // блок. Внутри списка воздуха нет вовсе — строки разделяет волосяная линия.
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
  // Атомик под раскрытой группой: сдвиг вправо говорит о вложенности без рамок и фонов.
  rowNested: { paddingLeft: 8 },
  rowPressed: { opacity: 0.55 },
  // Слот под галочкой «Все категории» шириной с чекбокс — названия строк стоят в одной колонке.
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
  // Тот же графит, что у активного чипа ниже: в Shop материал решения — деньги, не роза «беру».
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
  chip: {
    borderRadius: radius.pill,
    paddingVertical: 9,
    paddingHorizontal: 14,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  // Графит, а не роза «беру»: в Shop материал решения — деньги (цена, «В магазин»), и активный
  // чип носит тот же цвет; роза остаётся у сохранённого и у Даром.
  chipOn: { backgroundColor: color.ink, borderColor: color.ink },
  chipText: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  chipTextOn: { color: color.white, fontFamily: font.semibold },
  cta: { marginTop: 8 },
});
