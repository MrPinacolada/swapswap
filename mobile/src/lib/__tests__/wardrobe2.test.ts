import {
  headerLine,
  isPackshotPending,
  originLine,
  ownChips,
  shelfLabel,
  shopChips,
  twoLineLabel,
} from '../wardrobe2';

describe('Шкаф 2.0: лоадер вместо сырого снимка', () => {
  it('лоадер только пока пэкшот готовится и фото не выбрано вручную', () => {
    expect(isPackshotPending({ bg_status: 'PENDING', display_mode: 'AUTO' })).toBe(true);
    expect(isPackshotPending({ bg_status: 'DONE', display_mode: 'AUTO' })).toBe(false);
    expect(isPackshotPending({ bg_status: 'FAILED', display_mode: 'AUTO' })).toBe(false);
    expect(isPackshotPending({ bg_status: 'PENDING', display_mode: 'ORIGINAL' })).toBe(false);
  });
});

describe('Шкаф 2.0: подписи', () => {
  it('шапка считает только свои вещи и склоняет', () => {
    expect(headerLine(1, 0)).toBe('1 образ · своих вещей пока нет');
    expect(headerLine(2, 2)).toBe('2 образа · 2 вещи');
    expect(headerLine(4, 12)).toBe('4 образа · 12 вещей');
    expect(headerLine(0, 1)).toBe('Образов пока нет · 1 вещь');
  });

  it('метка полки: вход — «Новый», сегодня — «Сегодня», иначе дата', () => {
    const now = new Date(2026, 9, 20, 12);
    expect(shelfLabel({ kind: 'onboarding', liked_at: null, created_at: null }, now)).toBe('Новый');
    expect(
      shelfLabel({ kind: 'manual', liked_at: new Date(2026, 9, 20, 8).toISOString(), created_at: null }, now),
    ).toBe('Сегодня');
    expect(
      shelfLabel({ kind: 'manual', liked_at: null, created_at: new Date(2026, 9, 14, 8).toISOString() }, now),
    ).toBe('14 окт');
    expect(shelfLabel({ kind: 'manual', liked_at: null, created_at: null }, now)).toBeNull();
  });

  it('низ кадра карточки: «Понравился» и «Собран»', () => {
    const liked = new Date(2026, 9, 21, 9).toISOString();
    expect(originLine({ origin: 'liked', liked_at: liked, created_at: liked })).toBe('Понравился 21 октября');
    const built = new Date(2026, 9, 9, 9).toISOString();
    expect(originLine({ origin: 'built', liked_at: null, created_at: built })).toBe('Собран 9 октября');
    expect(originLine({ origin: null, liked_at: null, created_at: built })).toBeNull();
    // Волна 3: фоновая примерка вещи на полке.
    expect(originLine({ origin: 'tryon', liked_at: null, created_at: built })).toBe('Примерка 9 октября');
  });

  it('чипы «Мои» — в порядке холста, без пустых групп', () => {
    const items = [
      { group_key: 'TOPS' },
      { group_key: 'TOPS' },
      { group_key: 'BOTTOMS' },
      { group_key: 'OUTERWEAR' },
    ];
    expect(ownChips(items).map((c) => `${c.label} ${c.count}`)).toEqual([
      'Все 4',
      'Верх 2',
      'Низ 1',
      'Верхняя одежда 1',
    ]);
  });

  it('чипы «Мои» при неполном списке — «Все» как на вкладке, группы по загруженным', () => {
    const page = [{ group_key: 'TOPS' }, { group_key: 'BOTTOMS' }];
    expect(ownChips(page, 75).map((c) => `${c.label} ${c.count}`)).toEqual(['Все 75', 'Верх 1', 'Низ 1']);
  });

  it('чипы «Из магазинов» не считают раскупленное', () => {
    const products = [
      { group_key: 'DRESSES', sold_out: false },
      { group_key: 'BAGS', sold_out: false },
      { group_key: 'BAGS', sold_out: true },
    ];
    expect(shopChips(products).map((c) => `${c.label} ${c.count}`)).toEqual([
      'Все 2',
      'Платья 1',
      'Сумки 1',
    ]);
  });

  it('подпись места в две строки', () => {
    expect(twoLineLabel('Сними свой свитер')).toBe('Сними свой\nсвитер');
  });
});
