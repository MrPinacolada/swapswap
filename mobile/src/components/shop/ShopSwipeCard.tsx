import { useCallback, useState } from 'react';
import { StyleSheet, Text, useWindowDimensions, View } from 'react-native';

import type { BandTheme } from '../../lib/bandLuma';
import { pointsLabel } from '../../lib/format';
import { CARD_CHIP_MAX_FONT_SCALE, windowFit } from '../../lib/narrowLayout';
import { productToFeedItem, shopCardProps } from '../../lib/shopCardAdapter';
import { formatRub, storeInitial } from '../../lib/shopScreen';
import { color, font, radius } from '../../theme';
import type { ShopProductCard } from '../../types/shopApi';
import { SwipeCard } from '../feed/SwipeCard';
import { Img } from '../ui/Img';

type Frame = { x: number; y: number; w: number; h: number };

/**
 * Карточка товара в колоде SWAP Shop (кадр 7): обёртка над `SwipeCard` (D-0.20: одна карточка на
 * все три ленты). Товар едет в карточку как вещь через `productToFeedItem`, а всё, чего у вещи
 * нет, объявлено ЗДЕСЬ пропсами и ждёт карточку-стекло из параллельной линии:
 *
 *   price · storeId · storeName · storeLogoUrl · sizesLabel · photoCount · bandUrls
 *   (см. `ShopCardProps` в `lib/shopCardAdapter`)
 *
 * До слияния эти пропсы рисует временный слой поверх `SwipeCard` (`TempProductChrome` ниже):
 * графитовая пилюля цены на месте пилюли баллов и ряд «магазин · размеры» над названием. При
 * слиянии слой снимается целиком, а пропсы уходят в `SwipeCard` как есть. Сам `SwipeCard` этот
 * файл не трогает.
 */
interface Props {
  product: ShopProductCard;
  photoIndex?: number;
  active?: boolean;
  bandTheme: BandTheme;
  tone?: BandTheme;
  pillTone?: BandTheme;
  /** Фрейм инфо-полосы в координатах карточки — деке для тап-зоны «к товару». */
  onInfoLayout?: (frame: Frame) => void;
  onZoom?: () => void;
}

export function ShopSwipeCard({
  product,
  photoIndex = 0,
  active = false,
  bandTheme,
  tone,
  pillTone,
  onInfoLayout,
  onZoom,
}: Props) {
  const item = productToFeedItem(product);
  const card = shopCardProps(product);
  // Верх инфо-полосы в координатах карточки: временный ряд «магазин · размеры» встаёт над ней.
  const [bandTop, setBandTop] = useState<number | null>(null);
  const onBand = useCallback(
    (f: Frame) => {
      setBandTop((cur) => (cur === f.y ? cur : f.y));
      onInfoLayout?.(f);
    },
    [onInfoLayout],
  );
  return (
    <View style={styles.root}>
      <SwipeCard
        item={item}
        photoIndex={photoIndex}
        active={active}
        bandTheme={bandTheme}
        tone={tone}
        pillTone={pillTone}
        onInfoLayout={onBand}
        onZoom={onZoom}
      />
      <TempProductChrome
        price={card.price}
        storeName={card.storeName}
        storeLogoUrl={card.storeLogoUrl}
        sizesLabel={card.sizesLabel}
        pointsPlaceholder={pointsLabel(item.price_points)}
        bandTop={bandTop}
      />
    </View>
  );
}

/**
 * ВРЕМЕННО, до слияния с карточкой-стеклом. Чисто презентационный слой (`pointerEvents="none"`):
 * жесты ловит дека. Пилюля цены стоит ровно на месте пилюли баллов `CardChrome` (top 22, инсет
 * из `windowFit`, те же поля 5,5/8,5 и кегль) и не уже её: ширина пилюли баллов оценивается по
 * длине её текста, чтобы роза не выглядывала из-под графита. Ряд «магазин · размеры» встаёт НАД
 * инфо-полосой (её верх меряет `onInfoLayout`): внутрь полосы без правки `CardChrome` не попасть,
 * а под ней ряд накрывали круги ✕/♥, которые сидят на кромке карточки.
 */
function TempProductChrome({
  price,
  storeName,
  storeLogoUrl,
  sizesLabel,
  pointsPlaceholder,
  bandTop,
}: {
  price: number;
  storeName: string;
  storeLogoUrl: string | null;
  sizesLabel: string | null;
  pointsPlaceholder: string;
  bandTop: number | null;
}) {
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  // Golos Bold 14: ~8,4 pt на знак плюс поля 14+14 пилюли баллов.
  const coverWidth = Math.ceil(pointsPlaceholder.length * 8.4 + 28);
  return (
    <View style={StyleSheet.absoluteFill} pointerEvents="none">
      <View style={[styles.pricePill, { left: fit.cardChipInset, minWidth: coverWidth }]}>
        <Text
          style={styles.priceText}
          numberOfLines={1}
          maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
        >
          {formatRub(price)}
        </Text>
      </View>
      {bandTop == null ? null : (
      <View style={[styles.row, { top: bandTop - ROW_H - ROW_GAP }]}>
        <View style={styles.storeChip}>
          {storeLogoUrl ? (
            <Img uri={storeLogoUrl} style={styles.storeLogo} recyclingKey={`store-${storeName}`} />
          ) : (
            <View style={[styles.storeLogo, styles.storeLogoEmpty]}>
              <Text style={styles.storeInitial}>{storeInitial(storeName)}</Text>
            </View>
          )}
          <Text style={styles.storeName} numberOfLines={1}>
            {storeName}
          </Text>
        </View>
        {sizesLabel ? (
          <View style={styles.sizesChip}>
            <Text style={styles.sizesText} numberOfLines={1}>
              {sizesLabel}
            </Text>
          </View>
        ) : null}
      </View>
      )}
    </View>
  );
}

/** Высота ряда чипов (чип магазина 28) и зазор до названия. */
const ROW_H = 28;
const ROW_GAP = 8;

const styles = StyleSheet.create({
  root: { flex: 1 },
  // Геометрия пилюли баллов из `CardChrome.pointsPill`, материал — графит «настоящих денег».
  pricePill: {
    position: 'absolute',
    top: 22,
    backgroundColor: color.btnBg,
    borderRadius: radius.pill,
    paddingTop: 5.5,
    paddingBottom: 8.5,
    paddingHorizontal: 14,
    alignItems: 'center',
    zIndex: 4,
  },
  priceText: { color: color.white, fontFamily: font.bold, fontSize: 14, includeFontPadding: false },
  // Над инфо-полосой; `top` считается от измеренного верха полосы.
  row: {
    position: 'absolute',
    left: 18,
    right: 18,
    height: ROW_H,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    zIndex: 4,
  },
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
    flexShrink: 1,
  },
  storeLogo: { width: 20, height: 20, borderRadius: 6 },
  storeLogoEmpty: { backgroundColor: color.ink, alignItems: 'center', justifyContent: 'center' },
  storeInitial: { color: color.white, fontSize: 10, fontFamily: font.bold, includeFontPadding: false },
  storeName: { color: color.ink, fontSize: 13, fontFamily: font.semibold, flexShrink: 1 },
  sizesChip: {
    borderRadius: radius.pill,
    paddingTop: 3.5,
    paddingBottom: 6.5,
    paddingHorizontal: 12,
    backgroundColor: 'rgba(255,255,255,0.22)',
    flexShrink: 1,
  },
  sizesText: {
    color: color.white,
    fontSize: 13,
    fontFamily: font.semibold,
    letterSpacing: 0.4,
    includeFontPadding: false,
  },
});
