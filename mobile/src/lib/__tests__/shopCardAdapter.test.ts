/**
 * Адаптер «товар → пропсы карточки» (D-0.20). Товар едет в `SwipeCard` как вещь; всё, чего у
 * вещи нет, собирается отдельным объектом для карточки-стекла. Здесь заперто, что при этом
 * ничего не подделывается: ни хозяйки, ни состояния, ни района, ни примерки.
 */
import {
  productBlurhashes,
  productRecyclingKey,
  productToFeedItem,
  shopCardProps,
  sizesChipLabel,
} from '../shopCardAdapter';
import type { ShopProductCard } from '../../types/shopApi';

const product: ShopProductCard = {
  id: 42,
  title: 'Пальто шерстяное оверсайз',
  price: 2490,
  pictures: ['https://cdn/a.jpg', 'https://cdn/b.jpg', 'https://cdn/c.jpg'],
  pictures_meta: [
    { url: 'https://cdn/a.jpg', band_url: 'https://s3/a.png', blurhash: 'LKO2?U%2', w: 800, h: 1000 },
    { url: 'https://cdn/b.jpg', band_url: null, blurhash: null, w: null, h: null },
    { url: 'https://cdn/c.jpg', band_url: 'https://s3/c.png', blurhash: 'L5H2EC', w: 800, h: 1000 },
  ],
  band_blur_url: 'https://s3/a.png',
  store: { id: 3, name: 'Магазин А', logo_url: 'https://cdn/logo.png' },
  has_sizes: true,
  sizes_in_stock: ['S', 'M', 'L'],
  photo_count: 3,
  status: 'active',
};

describe('productToFeedItem', () => {
  const item = productToFeedItem(product);

  it('название, фото = pictures, blurhash по индексу кадра', () => {
    expect(item.id).toBe(42);
    expect(item.title).toBe(product.title);
    expect(item.photos).toEqual(product.pictures);
    expect(item.photo_blurhashes).toEqual(['LKO2?U%2', null, 'L5H2EC']);
  });

  it('цена едет в price_points как есть (её перекрывает графит до слияния)', () => {
    expect(item.price_points).toBe(2490);
  });

  it('ничего от вещи не выдумывает: без хозяйки, состояния, размера, изъянов, района, примерки', () => {
    expect(item.owner_id).toBeNull();
    expect(item.owner_name).toBeNull();
    expect(item.owner_avatar_url).toBeNull();
    expect(item.owner_is_seed).toBe(false);
    expect(item.condition).toBeNull();
    expect(item.size).toBeNull();
    expect(item.defect_flags).toEqual([]);
    expect(item.condition_note).toBeNull();
    expect(item.distance_bucket).toBe('own');
    expect(item.group_key).toBeNull();
    expect(item.tryon_photo_ok).toBeNull();
    expect(item.in_wardrobe).toBeNull();
  });
});

describe('shopCardProps', () => {
  it('цена, магазин, размеры, число фото и полосы по кадрам', () => {
    expect(shopCardProps(product)).toEqual({
      price: 2490,
      storeId: 3,
      storeName: 'Магазин А',
      storeLogoUrl: 'https://cdn/logo.png',
      sizesLabel: 'S · M · L',
      photoCount: 3,
      bandUrls: ['https://s3/a.png', null, 'https://s3/c.png'],
    });
  });

  it('без размеров у магазина чипа нет, даже если список случайно не пуст', () => {
    expect(shopCardProps({ ...product, has_sizes: false }).sizesLabel).toBeNull();
  });

  it('всё распродано — чипа нет', () => {
    expect(shopCardProps({ ...product, sizes_in_stock: [] }).sizesLabel).toBeNull();
  });

  it('полоса первого кадра берётся из band_blur_url, если мета пуста', () => {
    const p = { ...product, pictures_meta: [], band_blur_url: 'https://s3/first.png' };
    expect(shopCardProps(p).bandUrls).toEqual(['https://s3/first.png', null, null]);
  });

  it('photo_count не меньше числа кадров', () => {
    expect(shopCardProps({ ...product, photo_count: 1 }).photoCount).toBe(3);
  });
});

describe('sizesChipLabel / productBlurhashes / productRecyclingKey', () => {
  it('до четырёх меток через точку, дальше «+N»', () => {
    expect(sizesChipLabel(['XS', 'S', 'M', 'L', 'XL', 'XXL'])).toBe('XS · S · M · L +2');
    expect(sizesChipLabel([' 44 ', ''])).toBe('44');
    expect(sizesChipLabel([])).toBeNull();
  });

  it('blurhash-ы по индексу, null там, где воркер не дошёл', () => {
    expect(productBlurhashes({ ...product, pictures_meta: [] })).toEqual([null, null, null]);
  });

  it('ключ ресайкла в своём пространстве имён, не пересекается с id вещи', () => {
    expect(productRecyclingKey(42)).toBe('shop-42');
  });
});
