/**
 * D-170: какой сегмент гардероба открыть и как подписать карточку образа.
 */
import {
  defaultWardrobeSegment,
  lookCaption,
  lookHasShop,
  lookItemNoun,
  sortLookItems,
} from '../wardrobeLooks';
import type { LookSlot } from '../../types/wardrobe';

const li = (slot: LookSlot, title: string | null, source_type = 'OWN') => ({
  slot,
  item: { title, source_type },
});

describe('сегмент по умолчанию', () => {
  it('шкаф из 0–2 вещей всегда открывается на «Вещах», даже с образом дня', () => {
    expect(defaultWardrobeSegment({ seed: true, lookCount: 3, hasDaily: true })).toBe('items');
  });

  it('«Образы», когда там есть свой образ или образ дня', () => {
    expect(defaultWardrobeSegment({ seed: false, lookCount: 1, hasDaily: false })).toBe('looks');
    expect(defaultWardrobeSegment({ seed: false, lookCount: 0, hasDaily: true })).toBe('looks');
  });

  it('пустым листом «Образы» не открываются', () => {
    expect(defaultWardrobeSegment({ seed: false, lookCount: 0, hasDaily: false })).toBe('items');
  });
});

describe('слово для вещи', () => {
  it('пропускает прилагательные: так называет вещи автоопределение', () => {
    expect(lookItemNoun(li('BOTTOM', 'Синие джинсы'))).toBe('джинсы');
    expect(lookItemNoun(li('TOP', 'Белая футболка оверсайз'))).toBe('футболка');
    expect(lookItemNoun(li('BAG', 'Кожаная сумка'))).toBe('сумка');
  });

  it('товар магазина: существительное первым', () => {
    expect(lookItemNoun(li('TOP', 'Футболка оверсайз с принтом'))).toBe('футболка');
    expect(lookItemNoun(li('FOOTWEAR', 'Туфли-лодочки из замши'))).toBe('туфли-лодочки');
  });

  it('без названия, одни бренды или прилагательные — слово по слоту', () => {
    expect(lookItemNoun(li('TOP', null))).toBe('верх');
    expect(lookItemNoun(li('FOOTWEAR', 'Nike Air'))).toBe('обувь');
    expect(lookItemNoun(li('OUTERWEAR', 'Тёплое'))).toBe('верхняя одежда');
  });
});

describe('подпись карточки', () => {
  it('без названия: две главные вещи, во второй строке остальные', () => {
    const look = {
      title: null,
      items: [
        li('FOOTWEAR', 'Коричневые кеды'),
        li('BAG', 'Чёрная сумка'),
        li('BOTTOM', 'Чёрные джинсы'),
        li('TOP', 'Белая футболка'),
      ],
    };
    expect(lookCaption(look)).toEqual({ title: 'Футболка · джинсы', sub: 'Кеды · сумка' });
  });

  it('своё название первой строкой, состав во второй', () => {
    const look = {
      title: '  Выходные ',
      items: [li('FOOTWEAR', 'Ботильоны'), li('DRESS', 'Жёлтое платье'), li('BAG', 'Сумка')],
    };
    expect(lookCaption(look)).toEqual({ title: 'Выходные', sub: 'Платье · ботильоны · сумка' });
  });

  it('два одинаковых слова подряд склеиваются, пустой образ не остаётся без названия', () => {
    const look = { title: null, items: [li('ACCESSORY', null), li('ACCESSORY', null)] };
    expect(lookCaption(look).title).toBe('Аксессуар');
    expect(lookCaption({ title: '', items: [] })).toEqual({ title: 'Образ', sub: '' });
  });

  it('порядок надевания как у сцены: платье, верх, низ, верхняя одежда, обувь, мелочь', () => {
    const order = sortLookItems([
      li('ACCESSORY', null),
      li('FOOTWEAR', null),
      li('OUTERWEAR', null),
      li('BOTTOM', null),
      li('TOP', null),
      li('DRESS', null),
      li('BAG', null),
    ]).map((x) => x.slot);
    expect(order).toEqual(['DRESS', 'TOP', 'BOTTOM', 'OUTERWEAR', 'FOOTWEAR', 'BAG', 'ACCESSORY']);
  });
});

describe('ярлык Shop', () => {
  it('ставится, если в образе есть товар магазина', () => {
    expect(lookHasShop({ items: [li('TOP', null), li('BAG', null, 'SHOP_PRODUCT')] })).toBe(true);
    expect(lookHasShop({ items: [li('TOP', null, 'FEED_ITEM')] })).toBe(false);
  });
});
