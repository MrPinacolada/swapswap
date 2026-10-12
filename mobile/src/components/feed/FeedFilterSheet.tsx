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
import {
  feedCategoryRows,
  groupsWithSelection,
  pruneSizes,
  scalesForCategories,
  toggleCategory,
  toggleExpandedGroup,
} from '../../lib/feedCategoryRows';
import type { FeedCategoryRow } from '../../lib/feedCategoryRows';
import { conditionOptions } from '../../lib/itemText';
import { rangesFromSizes } from '../../lib/kidsSizes';
import { windowFit } from '../../lib/narrowLayout';
import { track } from '../../lib/telemetry';
import { wornFilterState } from '../../lib/wornFilter';
import { color, font, radius, space } from '../../theme';
import type { Category, CategoryGroup, SizeOption } from '../../types/category';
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
  /** H7 (D-0.11): с живым Shop детское от людей в Даром — не режим, а фильтр ленты. Та же пара
   * чипов «Лента» подписана «Вся лента» / «Детское», а применение не трогает позицию ленты
   * (решает экран, см. `FeedScreen.applyFilter`). Без Shop — прежний «SWAP Kids · детское». */
  kidsChip?: boolean;
  /** M7: последний выбор роста и обуви (`store/kidsSizes`). Им засеваются слайдеры, когда в
   * шторке включают детское, чтобы человек не двигал рост заново. */
  kidsSizesMemory?: readonly string[];
  groups: CategoryGroup[];
  /** Атомики каталога (`GET /categories`) без детских: они живут в режиме SWAP Kids. */
  categories: Category[];
  /** Выбранные id атомиков — то, что уезжает в `category_ids` ленты. */
  categoryIds: number[];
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
    categoryIds: number[],
    condition: ItemCondition | null,
    includeWorn: boolean,
    sizes: string[],
  ) => void;
  /** §4.2 (ревью 2026-08-28): шторка закрывает карточку — dwell-часы деки должны стоять. */
  onVisibleChange?: (visible: boolean) => void;
}

/**
 * Feed filter sheet (D-42). «Состояние» — single-select, endpoint принимает списки. Presented
 * imperatively from the header trigger (B-18: present() must run in the gesture frame).
 * «Показать вещи» applies + closes; «Сбросить» clears the draft.
 *
 * «Что ищешь?» — СТРОКИ, не чипы (вариант H, владелец 22.09: «H вариант фильтров применим ко всем
 * лентам»). Десять чипов тип-групп читались двумя рядами без иерархии и без поиска, а под ними
 * лежали сорок шесть атомиков каталога, до которых фильтр не доставал вовсе (с D-44 лента
 * фильтровалась только по группе). Строки дают оба уровня разом: строка группы раскрывает свои
 * атомики на месте, поиск по каталогу находит нужное по слову. Остальные
 * секции остаются на чипах — там короткие метки (S, M, «Новое»), и ряд читается быстрее столбца.
 * Грамматика строк ровно та же, что в Shop (владелец 23.09: «вид фильтров отличается… сделай как
 * в shop»): строка группы только раскрывается, выбор живёт на атомиках.
 *
 * Выбор уезжает в `category_ids` (ЧИСЛА), а не в `groups`: бэк складывает эти параметры через И,
 * и две ручки разом давали бы пустую ленту при «группа + атомик из другой». Подробнее —
 * `lib/feedCategoryRows`. Параметр `groups` остался за режимом SWAP Kids: это лента, не фильтр.
 */
export const FeedFilterSheet = forwardRef<FeedFilterHandle, Props>(function FeedFilterSheet(
  {
    kids,
    kidsChip = false,
    kidsSizesMemory,
    groups,
    categories,
    categoryIds,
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
  const [cats, setCats] = useState<number[]>(categoryIds);
  const [cond, setCond] = useState<ItemCondition | null>(condition);
  const [worn, setWorn] = useState<boolean>(includeWorn);
  const [sizeSel, setSizeSel] = useState<string[]>(sizes);
  // Поиск и раскрытые группы — состояние ПРОСМОТРА, не фильтра: «Сбросить» их не трогает.
  const [query, setQuery] = useState('');
  const [expanded, setExpanded] = useState<string[]>([]);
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
        setCats(categoryIds);
        setCond(condition);
        setWorn(includeWorn);
        setSizeSel(sizes);
        setQuery('');
        // Группы с уже выбранными категориями открыты сразу: счётчик на свёрнутой строке говорит,
        // что выбор есть, но менять его, начиная с поиска этого выбора, незачем.
        setExpanded(groupsWithSelection(categories, categoryIds));
        // Восстанавливаем диапазоны слайдеров из применённых size-кодов.
        setKidsRanges(rangesFromSizes(sizeScales, sizes));
        onVisibleChange?.(true);
        sheet.current?.present();
      },
    }),
    [kids, categoryIds, categories, condition, includeWorn, sizes, sizeScales, onVisibleChange],
  );

  const pickKids = (next: boolean): void => {
    if (next === kidsDraft) return;
    // Аналитика v2, волна 2: нажатие чипа Kids само по себе. `kids_mode_toggled` (на применении)
    // смешивает его со сменой ленты, а `feed_switch` видит только смену позиции; чип с живым Shop —
    // фильтр Даром, и без этого события его было бы не видно вовсе. Только включение: «Вся лента»
    // — выход, не интерес к детскому.
    if (next) track('client:tap', { target: 'kids_chip' });
    setKidsDraft(next);
    setCats([]); // категории/размеры режимов несовместимы (взрослые ↔ рост) — чистим драфт
    setSizeSel([]);
    // M7: в детское — с тем ростом, что выбирали в прошлый раз; во взрослое — чистый лист.
    setKidsRanges(next ? rangesFromSizes(sizeScales, kidsSizesMemory ?? []) : {});
    setQuery('');
    setExpanded([]);
  };

  // D-52: чипы размеров для ВЫБРАННЫХ атомиков (обувь → обувная шкала, верх+низ → одёжная,
  // сумки → никакой). Раньше шкалы брались у выбранной тип-группы; выбор стал атомарным, и
  // спрашивать их у самих категорий честнее. Секции нет, пока ничего не выбрано (ux gate).
  // SWAP Kids: группа фиксирована (KIDS) → детские шкалы (рост + детская обувь) видны сразу.
  const sizeOptions: SizeOption[] = kidsDraft
    ? []
    : scalesForCategories(categories, cats).flatMap((s) => sizeScales[s] ?? []);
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
  /** Общий хвост любого изменения категорий: размеры чужой шкалы уходят вместе с ней (иначе
   *  остаётся невидимый фильтр — лента пуста, а снять нечем). */
  const applyCats = (next: number[]): void => {
    setCats(next);
    const allowed = scalesForCategories(categories, next).flatMap(
      (s) => (sizeScales[s] ?? []).map((o) => o.code),
    );
    setSizeSel((cur) => pruneSizes(cur, allowed));
  };
  const toggleSize = (code: string): void =>
    setSizeSel((cur) => (cur.includes(code) ? cur.filter((c) => c !== code) : [...cur, code]));

  const categoryRows = useMemo(
    () => feedCategoryRows({ categories, groups, selected: cats, expanded, query }),
    [categories, groups, cats, expanded, query],
  );
  const searching = query.trim().length > 0;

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
    onApply(kidsDraft, kidsDraft ? [] : cats, cond, worn, kidsSizes);
    sheet.current?.dismiss();
  };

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
          {/* M-04: в узком окне «Фильтры» в Unbounded 24 вместе со «Сбросить» не помещались в
              строку и рвались переносом. Кегль падает только ниже 300 dp. */}
          <Text
            style={[styles.title, fit.narrow && { fontSize: fit.sheetTitleFontSize }]}
            numberOfLines={1}
          >
            Фильтры
          </Text>
          {cats.length > 0 || cond != null || wornRule.active || sizeSel.length > 0 ? (
            <Pressable
              onPress={() => {
                applyCats([]);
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
          <FilterChip
            label={kidsChip ? 'Детское' : 'SWAP Kids · детское'}
            active={kidsDraft}
            onPress={() => pickKids(true)}
          />
        </View>

        {kidsDraft ? null : (
          <>
            <Text style={styles.section}>Что ищешь?</Text>
            <View style={styles.searchWrap}>
              <Ionicons name="search" size={18} color={color.muted} />
              {/* `BottomSheetTextInput`, а не обычный: только он отдаёт фокус шторке, иначе gorhom
                  не узнаёт про клавиатуру и не поднимает содержимое, а скролл списка ниже
                  перехватывает жест у поля. */}
              <BottomSheetTextInput
                style={styles.search}
                value={query}
                onChangeText={setQuery}
                // Блок живёт только в общем режиме — детские слова-подсказки сюда не попадают.
                placeholder={searchPlaceholder(false)}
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
                <Text style={styles.searchEmptyTitle}>Ничего не нашли</Text>
                <Text style={styles.searchEmptyBody}>{searchEmptyHint(false)}</Text>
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
                    <AllRow key={row.key} row={row} onPress={() => applyCats([])} />
                  ) : (
                    <CategoryRow
                      key={`c:${row.key}`}
                      row={row}
                      onPress={() => applyCats(toggleCategory(cats, row.id))}
                    />
                  ),
                )}
              </View>
            )}
          </>
        )}

        {/* D-52: «Мой размер» — reveals once categories with a size axis are picked (chips match
            their scale). Multi-select (women span adjacent sizes — ux gate). Item-centric. */}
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

/**
 * Строка сброса. «Все категории» здесь не ещё одна категория, а ОТСУТСТВИЕ выбора, поэтому слева не
 * чекбокс (квадрат обещал бы, что галку можно снять — снимается она выбором другой строки), а
 * галочка, и роль у строки радио-кнопочная.
 */
function AllRow({
  row,
  onPress,
}: {
  row: Extract<FeedCategoryRow, { kind: 'all' }>;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed ? styles.rowPressed : null]}
      accessibilityRole="radio"
      accessibilityState={{ selected: row.selected }}
      accessibilityLabel="Все категории"
    >
      <View style={styles.rowMark}>
        {row.selected ? <Ionicons name="checkmark" size={18} color={color.ink} /> : null}
      </View>
      <Text style={[styles.rowText, row.selected ? styles.rowTextOn : null]} numberOfLines={1}>
        Все категории
      </Text>
    </Pressable>
  );
}

/** Строка тип-группы: раскрывает свои атомики НА МЕСТЕ, как в Shop (владелец 23.09: «не понял
 *  зачем в даром ленте чекбоксы, сделай как в shop»). Счётчик выбранного — чтобы свёрнутая
 *  группа не молчала про спрятанный внутри выбор. */
function GroupRow({
  row,
  onPress,
}: {
  row: Extract<FeedCategoryRow, { kind: 'group' }>;
  onPress: () => void;
}) {
  const picked = row.selectedCount > 0;
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed ? styles.rowPressed : null]}
      accessibilityRole="button"
      accessibilityState={{ expanded: row.expanded }}
      accessibilityLabel={picked ? `${row.name}, выбрано: ${row.selectedCount}` : row.name}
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
      <Ionicons name={row.expanded ? 'chevron-up' : 'chevron-down'} size={18} color={color.muted} />
    </Pressable>
  );
}

/** Строка атомика: чекбокс слева, мультивыбор. В поиске под названием стоит имя своей группы —
 *  там строки плоские, и «Платья» из двух разных групп иначе не различить. */
function CategoryRow({
  row,
  onPress,
}: {
  row: Extract<FeedCategoryRow, { kind: 'category' }>;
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
      accessibilityLabel={row.groupName ? `${row.name}, ${row.groupName}` : row.name}
    >
      <View style={[styles.box, row.selected ? styles.boxOn : null]}>
        {row.selected ? <Ionicons name="checkmark" size={14} color={color.onAccent} /> : null}
      </View>
      <View style={styles.rowTextWrap}>
        <Text style={[styles.rowText, row.selected ? styles.rowTextOn : null]} numberOfLines={1}>
          {row.name}
        </Text>
        {row.groupName ? <Text style={styles.rowSub}>{row.groupName}</Text> : null}
      </View>
    </Pressable>
  );
}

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
  // ── «Что ищешь?»: поиск + строки (вариант H) ────────────────────────────────────────────────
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
  // Роза «беру» — цвет решения в Даром (в Shop то же место носит графит: там материал деньги).
  boxOn: { backgroundColor: color.primaryDeep, borderColor: color.primaryDeep },
  pickedBadge: {
    minWidth: 20,
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: radius.pill,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
  },
  pickedBadgeText: { fontFamily: font.semibold, fontSize: 12, color: color.onAccent },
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
