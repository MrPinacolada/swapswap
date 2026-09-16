/**
 * Превью слоя Shop на экране «Избранное» (owner 2026-09-16: «покажи, что будет, когда shop
 * включён»). Ленты Shop, корзины и магазинов в продукте ещё нет, поэтому здесь ВЫМЫШЛЕННЫЕ
 * магазины и вещи (юр-гейт концепта: настоящие товарные знаки в макетах не показывать), а
 * действия отвечают тостом. Живёт за `SHOP_PREVIEW` в `lib/favoritesLayout.ts`; когда слой
 * построят, фикстуры уйдут, а карточка и лоток станут настоящими компонентами.
 *
 * Что показывает (favorites-2026-09-15 §4б «Флип на Shop», §4в): лоток «Корзина» вместо «Свопы»
 * (та же утопленная панель, иконка сумки, в подписи сразу «оплата в магазине»), свопы даром
 * второй тихой строкой (замороженные баллы нельзя прятать совсем, D-141), карточка ленты с
 * другим цветом денег: пилюля цены и ручка графитом (роза остаётся баллам), магазин на месте
 * чипа владелицы, из полосы нельзя положить в корзину без размера («Выбрать размер» при
 * диапазоне), вещь в корзине показана кнопкой «В корзине · 38 ✓» (в корзину), распроданная —
 * штампом, как разобранная в «Даром».
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { forwardRef, memo, useCallback } from 'react';
import { Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import { color, font, radius, shadow, space } from '../../theme';
import type { MissedItem } from '../../types/missed';
import { BAND, chromeStyles } from '../feed/CardChrome';
import { Img } from '../ui/Img';

const VIGNETTE = require('../../assets/card-vignette.png') as number;
const VIGNETTE_H = 150;

export interface ShopFixture {
  id: number;
  title: string;
  photo: string;
  /** Цена в рублях, уже отформатированная (в проде: `Intl`/форматтер денег). */
  price: string;
  store: string;
  /** Один размер («р. 38»), диапазон («S–L», выбор обязателен) или без размера. */
  size: string | null;
  sizeRange: boolean;
  state: 'available' | 'in_cart' | 'sold_out';
  inCartSize?: string;
}

/** Вымышленные магазины и вещи. Фото из дев-сида (Unsplash), как у вещей «Даром». */
export const SHOP_FIXTURE: ShopFixture[] = [
  {
    id: 900_001,
    title: 'Свитер из мериноса',
    photo:
      'https://images.unsplash.com/photo-1556905055-8f358a7a47b2?w=900&h=1200&fit=crop&crop=entropy&q=80&auto=format',
    price: '2 400 ₽',
    store: 'Лён и шерсть',
    size: 'S–L',
    sizeRange: true,
    state: 'available',
  },
  {
    id: 900_002,
    title: 'Ботинки челси',
    photo: 'https://images.unsplash.com/photo-1485462537746-965f33f7f6a7?w=900&h=1200&fit=crop&q=80',
    price: '5 990 ₽',
    store: 'Обувь у Ани',
    size: 'р. 38',
    sizeRange: false,
    state: 'in_cart',
    inCartSize: '38',
  },
  {
    id: 900_003,
    title: 'Кожаная сумка',
    photo:
      'https://images.unsplash.com/photo-1584917865442-de89df76afd3?w=900&h=1200&fit=crop&crop=entropy&q=80&auto=format',
    price: '3 200 ₽',
    store: 'Лён и шерсть',
    size: null,
    sizeRange: false,
    state: 'sold_out',
  },
  {
    id: 900_004,
    title: 'Кардиган кремовый',
    photo:
      'https://images.unsplash.com/photo-1434389677669-e08b4cac3105?w=900&h=1200&fit=crop&crop=entropy&q=80&auto=format',
    price: '1 890 ₽',
    store: 'Второй шанс',
    size: 'M–XL',
    sizeRange: true,
    state: 'available',
  },
];

/** Пропущенные вещи Shop для полки «Мимо»: те же 72 часа, та же полка. */
export function shopMissedFixture(now: number): MissedItem[] {
  const hoursAgo = (h: number) => new Date(now - h * 3_600_000).toISOString();
  return [
    {
      id: 900_101,
      title: 'Кардиган кремовый',
      photos: [SHOP_FIXTURE[3]?.photo ?? ''],
      price_points: 0,
      condition: null,
      distance_bucket: 'own',
      category_name: 'Кардиганы',
      swiped_left_at: hoursAgo(23),
    },
    {
      id: 900_102,
      title: 'Ботинки челси',
      photos: [SHOP_FIXTURE[1]?.photo ?? ''],
      price_points: 0,
      condition: null,
      distance_bucket: 'own',
      category_name: 'Ботинки',
      swiped_left_at: hoursAgo(69),
    },
  ];
}

/** Лоток «Корзина»: та же утопленная панель, что «Свопы», с иконкой сумки. */
export function CartTray({ onOpen }: { onOpen: () => void }) {
  return (
    <View style={styles.tray}>
      <Pressable
        onPress={onOpen}
        accessibilityRole="button"
        accessibilityLabel="Корзина. 3 вещи, 2 магазина, оплата в магазине"
        accessibilityHint="Открывает корзину"
        style={({ pressed }) => [styles.head, pressed && styles.pressed]}
      >
        <View style={styles.icon}>
          <Ionicons name="bag-outline" size={18} color={color.ink} />
        </View>
        <View style={styles.body}>
          <Text style={styles.title}>Корзина</Text>
          <Text style={styles.sub} numberOfLines={1}>
            3 вещи · 2 магазина · оплата в магазине
          </Text>
        </View>
        <Ionicons name="chevron-forward" size={18} color={color.muted} />
      </Pressable>
    </View>
  );
}

/** Свопы даром под корзиной: далеко, но видимы (D-141). */
export function SwapsQuietLine({ inWork, onOpen }: { inWork: number; onOpen: () => void }) {
  return (
    <Pressable
      onPress={onOpen}
      accessibilityRole="button"
      accessibilityLabel={`Свопы даром, ${inWork} в работе`}
      hitSlop={{ top: 6, bottom: 6 }}
      style={({ pressed }) => [styles.quiet, pressed && styles.pressed]}
    >
      <Text style={styles.quietText}>
        Свопы даром <Text style={styles.quietStrong}>{inWork} в работе</Text>
      </Text>
      <Ionicons name="chevron-forward" size={16} color={color.muted} />
    </Pressable>
  );
}

interface CardProps {
  item: ShopFixture;
  onPress: (item: ShopFixture) => void;
  /** «В корзину» / «Выбрать размер» / тап по «В корзине». */
  onAction: (item: ShopFixture) => void;
  onRemove: (item: ShopFixture) => void;
}

/**
 * Карточка вещи из магазина: та же карточка ленты, что у «Даром» (`FavoriteFeedCard`), с другим
 * цветом денег. Дублирует её разметку осознанно: до настоящего слоя Shop общий компонент был бы
 * обобщением по одному вымышленному примеру.
 */
function ShopCardBase({ item, onPress, onAction, onRemove }: CardProps) {
  const band = BAND.dark;
  const soldOut = item.state === 'sold_out';
  const ctaLabel = item.state === 'in_cart'
    ? `В корзине · ${item.inCartSize ?? ''} ✓`
    : item.sizeRange
      ? 'Выбрать размер'
      : 'В корзину';
  return (
    <Pressable
      style={({ pressed }) => [styles.card, pressed && styles.cardPressed]}
      onPress={() => onPress(item)}
      accessibilityRole="button"
      accessibilityLabel={`Открыть «${item.title}»`}
    >
      <Img uri={item.photo} style={styles.photo} recyclingKey={`shop-${item.id}`} />
      <View style={styles.pointsWrap} pointerEvents="none">
        <View style={[chromeStyles.pointsPill, styles.rubPill]}>
          <Text style={chromeStyles.pointsText} numberOfLines={1}>
            {item.price}
          </Text>
        </View>
      </View>
      <Image source={VIGNETTE} style={styles.vignette} resizeMode="stretch" accessible={false} />
      {soldOut ? (
        <View style={styles.scrim} pointerEvents="none">
          <View style={styles.stamp}>
            <Text style={styles.stampText} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.7}>
              РАСПРОДАНО
            </Text>
          </View>
        </View>
      ) : null}
      <View style={styles.info}>
        <View style={styles.titleRow}>
          <Text style={[styles.title2, band.title, soldOut && styles.titleDim]} numberOfLines={2}>
            {item.title}
          </Text>
          {!soldOut ? (
            <Pressable
              onPress={() => onAction(item)}
              accessibilityRole="button"
              accessibilityLabel={ctaLabel}
              style={({ pressed }) => [
                styles.handle,
                item.state === 'in_cart' ? styles.inCart : styles.cta,
                pressed && styles.ctaPressed,
              ]}
            >
              <Text
                style={item.state === 'in_cart' ? styles.inCartText : styles.ctaText}
                numberOfLines={1}
              >
                {ctaLabel}
              </Text>
            </Pressable>
          ) : null}
        </View>
        <View style={styles.chipRow}>
          {/* Магазин на месте чипа владелицы: тот же сплошной белый с кружком. */}
          <View style={styles.storeChip}>
            <View style={styles.storeAvatar}>
              <Text style={styles.storeInitial}>{item.store.slice(0, 1).toUpperCase()}</Text>
            </View>
            <Text style={styles.storeName} numberOfLines={1}>
              {item.store}
            </Text>
          </View>
          {item.size ? (
            <View style={[chromeStyles.chip, band.chip]}>
              <Text style={[chromeStyles.chipText, band.chipText]}>{item.size}</Text>
            </View>
          ) : null}
        </View>
      </View>
      <Pressable
        onPress={() => onRemove(item)}
        hitSlop={8}
        accessibilityRole="button"
        accessibilityLabel={`Убрать «${item.title}» из сохранённых`}
        style={({ pressed }) => [styles.trash, pressed && styles.trashPressed]}
      >
        <Ionicons name="trash-outline" size={16} color={color.white} />
      </Pressable>
    </Pressable>
  );
}

export const ShopCard = memo(ShopCardBase);

/** Выбор слоя избранного: «Даром» / «Shop», та же шторка, что у ленты (D-58, KidsLayerSheet). */
export const ShopLayerSheet = forwardRef<
  BottomSheetModal,
  { shop: boolean; onPick: (shop: boolean) => void }
>(function ShopLayerSheet({ shop, onPick }, ref) {
  const insets = useSafeAreaInsets();
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );
  const pick = useCallback(
    (next: boolean) => {
      haptics.tick();
      if (ref && typeof ref !== 'function') ref.current?.dismiss();
      onPick(next);
    },
    [onPick, ref],
  );
  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.sheetBg}
    >
      <BottomSheetView style={[styles.sheet, { paddingBottom: insets.bottom + space.md }]}>
        <LayerRow
          selected={!shop}
          label="Даром"
          caption="Вещи от людей"
          onPress={() => pick(false)}
        />
        <View style={styles.rule} />
        <LayerRow
          selected={shop}
          label="Shop"
          caption="Вещи из магазинов · превью"
          onPress={() => pick(true)}
        />
      </BottomSheetView>
    </BottomSheetModal>
  );
});

function LayerRow({
  selected,
  label,
  caption,
  onPress,
}: {
  selected: boolean;
  label: string;
  caption: string;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed && styles.pressed]}
      accessibilityRole="radio"
      accessibilityState={{ selected }}
      accessibilityLabel={label}
    >
      <View style={styles.rowText}>
        <Text style={styles.rowTitle}>{label}</Text>
        <Text style={styles.rowCaption}>{caption}</Text>
      </View>
      {selected ? <Ionicons name="checkmark" size={22} color={color.primary} /> : null}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // Лоток: копия метрик SwapsTray.
  tray: {
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 32 },
  pressed: { opacity: 0.85 },
  icon: {
    width: 32,
    height: 32,
    borderRadius: 10,
    backgroundColor: 'rgba(255,255,255,0.7)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  body: { flex: 1, gap: 2 },
  title: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  quiet: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 4,
    minHeight: 28,
  },
  quietText: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  quietStrong: { fontFamily: font.semibold, color: color.ink },

  // Карточка: метрики FavoriteFeedCard.
  card: {
    aspectRatio: 4 / 3,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
    ...shadow.card,
  },
  cardPressed: { opacity: 0.92 },
  photo: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  pointsWrap: { position: 'absolute', top: 14, left: 14, zIndex: 3 },
  // Цвет денег: рубли графитом, роза остаётся баллам.
  rubPill: { backgroundColor: color.btnBg },
  vignette: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    width: '100%',
    height: VIGNETTE_H,
    pointerEvents: 'none',
  },
  scrim: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(0,0,0,0.5)',
    alignItems: 'center',
    justifyContent: 'center',
    paddingBottom: 56,
    zIndex: 4,
  },
  stamp: {
    maxWidth: '82%',
    borderWidth: 4,
    borderColor: 'rgba(255,255,255,0.92)',
    borderRadius: radius.md,
    paddingVertical: 7,
    paddingHorizontal: 16,
    backgroundColor: 'rgba(255,255,255,0.12)',
    transform: [{ rotate: '-11deg' }],
  },
  stampText: { fontFamily: font.display, fontSize: 26, letterSpacing: -0.5, color: color.white },
  info: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: 16,
    paddingBottom: 14,
    gap: 9,
    zIndex: 5,
  },
  titleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 },
  title2: { flexShrink: 1, minWidth: 0, fontFamily: font.bold, fontSize: 18, lineHeight: 22 },
  titleDim: { color: 'rgba(255,255,255,0.8)' },
  handle: {
    flexShrink: 0,
    height: 40,
    paddingHorizontal: 14,
    borderRadius: radius.btn,
    alignItems: 'center',
    justifyContent: 'center',
  },
  cta: { backgroundColor: color.btnBg },
  ctaPressed: { opacity: 0.85 },
  ctaText: { color: color.white, fontFamily: font.semibold, fontSize: 13 },
  // «В корзине»: кнопка (ведёт в корзину), но белая: действие уже сделано.
  inCart: { backgroundColor: 'rgba(255,255,255,0.94)' },
  inCartText: { color: color.ink, fontFamily: font.semibold, fontSize: 13 },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, alignItems: 'center' },
  storeChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    backgroundColor: 'rgba(255,255,255,0.94)',
    borderRadius: radius.pill,
    paddingVertical: 4,
    paddingLeft: 4,
    paddingRight: 12,
    maxWidth: 170,
  },
  storeAvatar: {
    width: 20,
    height: 20,
    borderRadius: 10,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  storeInitial: { color: color.white, fontSize: 11, fontFamily: font.bold },
  storeName: { color: color.ink, fontSize: 13, fontFamily: font.semibold, flexShrink: 1 },
  trash: {
    position: 'absolute',
    right: 14,
    top: 14,
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: 'rgba(0,0,0,0.32)',
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 6,
  },
  trashPressed: { backgroundColor: 'rgba(0,0,0,0.5)' },

  // Шторка слоя: словарь KidsLayerSheet.
  sheetBg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  sheet: { paddingHorizontal: space.gutter, paddingTop: 6 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 14,
    gap: 12,
  },
  rowText: { flex: 1, gap: 2 },
  rowTitle: { fontFamily: font.semibold, fontSize: 17, color: color.ink },
  rowCaption: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  rule: { height: 1, backgroundColor: color.line },
});
