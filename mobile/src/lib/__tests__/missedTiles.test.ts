import { MISSED_SHELF_MAX, mergeMissed } from '../missedTiles';
import { parseShopMissed } from '../shopApi';
import type { MissedItem } from '../../types/missed';

const item = (id: number, at: string): MissedItem => ({
  id,
  title: `Вещь ${id}`,
  photos: [`https://s3/i${id}.jpg`],
  price_points: 9,
  condition: null,
  distance_bucket: 'neighbor',
  category_name: 'Платья',
  swiped_left_at: at,
});

const rawProduct = (id: number, at: string) => ({
  product: { id, title: `Товар ${id}`, pictures: [`https://s3/p${id}.jpg`], price: 2990 },
  swiped_left_at: at,
});

describe('полка «Мимо»: вещи и товары вместе (05.10)', () => {
  it('свежие свайпы первыми, вещь и товар перемешаны по времени', () => {
    const tiles = mergeMissed(
      [item(1, '2026-10-05T08:00:00Z'), item(2, '2026-10-05T06:00:00Z')],
      parseShopMissed([rawProduct(1, '2026-10-05T07:00:00Z')]),
    );
    expect(tiles.map((t) => t.key)).toEqual(['item-1', 'product-1', 'item-2']);
  });

  it('у вещи и товара с одним id разные ключи, фото и название переносятся', () => {
    const [p, i] = mergeMissed(
      [item(7, '2026-10-05T06:00:00Z')],
      parseShopMissed([rawProduct(7, '2026-10-05T07:00:00Z')]),
    );
    expect(p).toMatchObject({ kind: 'product', id: 7, key: 'product-7', title: 'Товар 7' });
    expect(p?.photo).toBe('https://s3/p7.jpg');
    expect(i).toMatchObject({ kind: 'item', id: 7, key: 'item-7', photo: 'https://s3/i7.jpg' });
  });

  it('полка не длиннее потолка: оставляет самые свежие из обеих половин', () => {
    const items = Array.from({ length: 8 }, (_, i) => item(i + 1, `2026-10-05T0${i}:00:00Z`));
    const products = parseShopMissed(
      Array.from({ length: 8 }, (_, i) => rawProduct(i + 1, `2026-10-05T0${i}:30:00Z`)),
    );
    const tiles = mergeMissed(items, products);
    expect(tiles).toHaveLength(MISSED_SHELF_MAX);
    expect(tiles[0]?.key).toBe('product-8');
  });

  it('мусор в ответе ручки товаров отбрасывается, а не роняет полку', () => {
    expect(parseShopMissed(null)).toEqual([]);
    expect(parseShopMissed([{ product: null }, { swiped_left_at: 'x' }, rawProduct(0, 'x')])).toEqual(
      [],
    );
    expect(parseShopMissed([rawProduct(3, '2026-10-05T07:00:00Z')])).toHaveLength(1);
  });
});
