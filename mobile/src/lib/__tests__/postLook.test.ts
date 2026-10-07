/**
 * D-175, tg-autopost §6.3–§6.4: разбор `PostLook`, строка температур, снятые товары не идут в
 * шкаф и не держат коллаж.
 */
import { formatTemp, formatTemps, postLookApplyBody, postLookView } from '../postLook';
import { parsePostLook } from '../shopApi';

const product = (id: number) => ({
  id,
  title: `Вещь ${id}`,
  price: 2990,
  pictures: [`https://cdn/p${id}.jpg`],
  pictures_meta: [{ url: `https://media/p${id}.webp` }],
  store: { id: 1, name: 'Магазин' },
});

const raw = {
  public_id: 'Ab3dE6gH9k',
  title: 'джемпер, юбка и ботильоны',
  for_date: '2026-10-09',
  temps: { msk: 9, kzn: 7.4, spb: null },
  members: [
    { slot: 'TOP', product: product(11) },
    { slot: 'BOTTOM', product: null },
    { slot: 'FOOTWEAR', product: product(13) },
    { slot: 'HAT', product: product(14) },
    'мусор',
  ],
};

describe('parsePostLook', () => {
  it('разбирает контракт §11, снятый товар остаётся с product: null', () => {
    const look = parsePostLook(raw)!;
    expect(look.public_id).toBe('Ab3dE6gH9k');
    expect(look.temps).toEqual({ msk: 9, kzn: 7, spb: null });
    expect(look.members.map((m) => [m.slot, m.product?.id ?? null])).toEqual([
      ['TOP', 11],
      ['BOTTOM', null],
      ['FOOTWEAR', 13],
    ]);
  });

  it('пэкшот вещи (§12.1): ссылка или null, пустая строка и старый бэк — null', () => {
    const look = parsePostLook({
      ...raw,
      members: [
        { slot: 'TOP', product: product(11), packshot_url: 'https://media/tgpost/packshots/5/11.png?v=1' },
        { slot: 'BOTTOM', product: product(12), packshot_url: '' },
        { slot: 'FOOTWEAR', product: product(13), packshot_url: 42 },
      ],
    })!;
    expect(look.members.map((m) => m.packshot_url)).toEqual([
      'https://media/tgpost/packshots/5/11.png?v=1',
      null,
      null,
    ]);
    expect(parsePostLook(raw)!.members.every((m) => m.packshot_url === null)).toBe(true);
  });

  it('latest без образа и мусор — null', () => {
    expect(parsePostLook(null)).toBeNull();
    expect(parsePostLook({})).toBeNull();
    expect(parsePostLook({ public_id: '' })).toBeNull();
  });

  it('без temps и members не падает', () => {
    expect(parsePostLook({ public_id: 'Ab3dE6gH9k' })).toEqual({
      public_id: 'Ab3dE6gH9k',
      title: '',
      for_date: '',
      temps: { msk: null, kzn: null, spb: null },
      members: [],
    });
  });
});

describe('температуры', () => {
  it('знак и типографский минус', () => {
    expect(formatTemp(9)).toBe('+9°');
    expect(formatTemp(0)).toBe('0°');
    expect(formatTemp(-3)).toBe('−3°');
  });

  it('три города через точку, город без погоды выпадает', () => {
    expect(formatTemps({ msk: 9, kzn: 7, spb: 8 })).toBe('Москва +9° · Казань +7° · Питер +8°');
    expect(formatTemps({ msk: 9, kzn: null, spb: -1 })).toBe('Москва +9° · Питер −1°');
    expect(formatTemps({ msk: null, kzn: null, spb: null })).toBe('');
  });

  it('без длинного тире', () => {
    expect(formatTemps({ msk: -10, kzn: -2, spb: 0 })).not.toMatch(/—/);
  });
});

describe('экран и «Примерить»', () => {
  it('в коллаже и строках только вещи в продаже, превью первым', () => {
    const v = postLookView(parsePostLook(raw)!);
    expect(v.available.map((m) => m.product?.id)).toEqual([11, 13]);
    expect(v.available[0]?.photo_url).toBe('https://media/p11.webp');
    expect(v.available.every((m) => m.kind === 'shop')).toBe(true);
    expect(v.soldOut.map((m) => m.slot)).toEqual(['BOTTOM']);
    expect(v.complete).toBe(true);
  });

  it('коллаж берёт пэкшот, строки товаров — фото магазина', () => {
    const v = postLookView(
      parsePostLook({
        ...raw,
        members: [
          { slot: 'TOP', product: product(11), packshot_url: 'https://media/shot11.png' },
          { slot: 'FOOTWEAR', product: product(13) },
        ],
      })!,
    );
    expect(v.collage.map((m) => [m.photo_url, m.packshot ?? false])).toEqual([
      ['https://media/shot11.png', true],
      ['https://media/p13.webp', false],
    ]);
    expect(v.available.map((m) => m.photo_url)).toEqual(['https://media/p11.webp', 'https://media/p13.webp']);
  });

  it('меньше двух вещей в продаже — не образ', () => {
    const one = parsePostLook({ ...raw, members: [raw.members[0], raw.members[1]] })!;
    expect(postLookView(one).complete).toBe(false);
  });

  it('снятые товары не передаются', () => {
    expect(postLookApplyBody(parsePostLook(raw)!)).toEqual({
      title: 'джемпер, юбка и ботильоны',
      members: [
        { slot: 'TOP', product_id: 11 },
        { slot: 'FOOTWEAR', product_id: 13 },
      ],
    });
  });

  it('пустой заголовок заменяется, длинный режется до 80', () => {
    const look = parsePostLook({ ...raw, title: '' })!;
    expect(postLookApplyBody(look).title).toBe('Образ из канала');
    expect(postLookApplyBody({ ...look, title: 'я'.repeat(200) }).title).toHaveLength(80);
  });
});
