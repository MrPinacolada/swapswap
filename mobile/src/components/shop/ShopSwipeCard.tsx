import type { BandTheme } from '../../lib/bandLuma';
import type { ShopProductCard } from '../../types/shop';
import { SwipeCard } from '../feed/SwipeCard';

type Frame = { x: number; y: number; w: number; h: number };

/**
 * Карточка товара в колоде SWAP Shop (кадр 7): `SwipeCard kind="product"` (D-0.20: одна карточка на
 * все три ленты). Пилюлю цены графитом, чип магазина с логотипом или буквой, чип размеров, чёрточки
 * по числу фото, стекло из `pictures_meta[i].band_url` (фолбэк по blurhash'у), кроп сверху и «Try
 * on» по `group_key` карточка рисует сама (`feed/CardChrome`, `lib/shopCard`). Здесь только
 * подмножество пропсов, которое нужно деке Shop: второго экрана, ряда хозяйки и примерки у товара
 * нет (его информация живёт на экране товара, спек §2.3 п. 12).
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
  /** Фрейм чипа магазина в координатах карточки — деке для тап-зоны «в магазин». */
  onStoreFrame?: (frame: Frame) => void;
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
  onStoreFrame,
  onZoom,
}: Props) {
  return (
    <SwipeCard
      kind="product"
      product={product}
      photoIndex={photoIndex}
      active={active}
      bandTheme={bandTheme}
      tone={tone}
      pillTone={pillTone}
      onInfoLayout={onInfoLayout}
      onStoreFrame={onStoreFrame}
      onZoom={onZoom}
    />
  );
}
