import { BottomSheetBackdrop, BottomSheetModal, BottomSheetScrollView } from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { windowFit } from '../../lib/narrowLayout';
import {
  pricePresetLabel,
  SHOP_COPY,
  SHOP_FILTERS_EMPTY,
  shopFiltersActive,
  showProductsLabel,
} from '../../lib/shopScreen';
import type { ShopFilterState } from '../../lib/shopScreen';
import { LAYER_SIZE } from '../../lib/layerWordmark';
import type { FeedPosition } from '../../lib/shopFeed';
import { color, font, radius, space } from '../../theme';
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
  applied: ShopFilterState;
  /** Сколько товаров под черновиком; `null` = не знаем (кнопка без числа). */
  countFor?: (draft: ShopFilterState) => number | null;
  onApply: (next: ShopFilterState) => void;
  /** Шторка закрывает карточку — dwell-часы деки должны стоять. */
  onVisibleChange?: (visible: boolean) => void;
}

/**
 * Шторка фильтров SWAP Shop (кадр 15) по образцу `feed/FeedFilterSheet`: те же чипы, та же
 * ручка и фон, «Сбросить» в заголовке, кнопка «Показать N товаров». Секции: «Что ищем»
 * (атомики из фидов, мультивыбор), «Размер», «Цена» пресетами, «Магазины», «Только» («Со
 * скидкой», «Есть мой размер»). Пола нет (D-0.19). Черновик сеется из применённого при каждом
 * открытии; смена ленты сбрасывает фильтры на экране, не здесь.
 *
 * «Есть мой размер»: своего размера в профиле нет (бэк, `FeedFilters`), поэтому чип это то же
 * самое, что выбранные размеры. Без выбранных размеров его НЕТ вовсе (QA-11): чип, который на
 * тап отвечает подсказкой «Выбери размер выше», это ручка без действия.
 */
export const ShopFilterSheet = forwardRef<ShopFilterHandle, Props>(function ShopFilterSheet(
  { position, catalog, applied, countFor, onApply, onVisibleChange },
  ref,
) {
  const insets = useSafeAreaInsets();
  const fit = windowFit(useWindowDimensions().width);
  const sheet = useRef<BottomSheetModal>(null);
  const [draft, setDraft] = useState<ShopFilterState>(applied);

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        setDraft(applied);
        onVisibleChange?.(true);
        sheet.current?.present();
      },
    }),
    [applied, onVisibleChange],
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

  const presets = catalog?.price_presets ?? [];
  const showDiscount = catalog?.only.discount ?? false;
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
        <View style={styles.chips}>
          <FilterChip
            label={SHOP_COPY.filtersAll}
            active={draft.categories.length === 0}
            onPress={() => patch({ categories: [] })}
          />
          {(catalog?.categories ?? []).map((c) => (
            <FilterChip
              key={c.key}
              label={c.name}
              active={draft.categories.includes(c.key)}
              onPress={() => patch({ categories: toggleIn(draft.categories, c.key) })}
            />
          ))}
        </View>

        {(catalog?.sizes.length ?? 0) > 0 ? (
          <>
            <Text style={styles.section}>{SHOP_COPY.filtersSize}</Text>
            <View style={styles.chips}>
              {catalog!.sizes.map((s) => (
                <FilterChip
                  key={s.key}
                  label={s.label}
                  active={draft.sizes.includes(s.key)}
                  onPress={() => patch({ sizes: toggleIn(draft.sizes, s.key) })}
                />
              ))}
            </View>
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

        {showDiscount || showMySize ? (
          <>
            <Text style={styles.section}>{SHOP_COPY.filtersOnly}</Text>
            <View style={styles.chips}>
              {showDiscount ? (
                <FilterChip
                  label={SHOP_COPY.filtersDiscount}
                  active={draft.discount}
                  onPress={() => patch({ discount: !draft.discount })}
                />
              ) : null}
              {showMySize ? (
                // Чип есть только при выбранных размерах, поэтому он всегда горит, а тап по
                // нему их снимает — одно действие, без подсказок (QA-11).
                <FilterChip
                  label={SHOP_COPY.filtersMySize}
                  active
                  onPress={() => patch({ sizes: [] })}
                />
              ) : null}
            </View>
          </>
        ) : null}

        <Button label={showProductsLabel(count)} onPress={apply} style={styles.cta} />
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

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
