/**
 * Логика экранов SWAP Shop: пометка рекламы (D-0.31), выбор пустого состояния ленты, деньги,
 * фильтры и тексты (спек 08-ui-final §0, §2.5).
 */
import {
  adMarkLine,
  filterAppliedProps,
  formatRub,
  pricePresetLabel,
  SHOP_COPY,
  SHOP_FILTERS_EMPTY,
  shopFiltersActive,
  shopFiltersEqual,
  sizeGroups,
  storeInitial,
} from '../shopScreen';

const store = { name: 'Магазин А', legal_name: 'ООО «А»' };

describe('adMarkLine (D-0.31)', () => {
  it('готовый ad_mark_text главнее сборки из юрлица', () => {
    expect(adMarkLine({ ad_mark_text: 'Реклама · АО «Секонд Френдс»', erid: 'X1', store })).toBe(
      'Реклама · АО «Секонд Френдс» · erid X1',
    );
  });

  it('если в готовом тексте erid уже есть, второй раз не дописываем', () => {
    expect(adMarkLine({ ad_mark_text: 'Реклама · ООО «А» · erid X1', erid: 'X1', store })).toBe(
      'Реклама · ООО «А» · erid X1',
    );
  });

  it('без готового текста: «Реклама · <legal_name> · erid <erid>»', () => {
    expect(adMarkLine({ ad_mark_text: null, erid: '2bL9aM', store })).toBe('Реклама · ООО «А» · erid 2bL9aM');
  });

  it('без юрлица подставляется имя магазина; без erid строка короче, но есть', () => {
    expect(adMarkLine({ ad_mark_text: null, erid: null, store: { name: 'Магазин Б', legal_name: null } })).toBe(
      'Реклама · Магазин Б',
    );
    expect(adMarkLine({ ad_mark_text: '  ', erid: ' ', store })).toBe('Реклама · ООО «А»');
  });
});


describe('деньги и подписи', () => {
  it('formatRub: разряды неразрывным пробелом, знак рубля', () => {
    expect(formatRub(2490)).toBe('2\u00a0490\u00a0₽');
    expect(formatRub(990)).toBe('990\u00a0₽');
    expect(formatRub(1234567)).toBe('1\u00a0234\u00a0567\u00a0₽');
    expect(formatRub(-5)).toBe('0\u00a0₽');
  });
  it('пресеты цены', () => {
    expect(pricePresetLabel(2000)).toBe('до 2\u00a0000\u00a0₽');
    expect(pricePresetLabel(null)).toBe('любая');
  });
  it('логотип-буква', () => {
    expect(storeInitial('second friends')).toBe('S');
    expect(storeInitial('')).toBe('·');
  });
});

describe('фильтры (кадр 15)', () => {
  it('активность и равенство', () => {
    expect(shopFiltersActive(SHOP_FILTERS_EMPTY)).toBe(false);
    expect(shopFiltersActive({ ...SHOP_FILTERS_EMPTY, stores: [1] })).toBe(true);
    expect(shopFiltersEqual(SHOP_FILTERS_EMPTY, { ...SHOP_FILTERS_EMPTY })).toBe(true);
    expect(shopFiltersEqual(SHOP_FILTERS_EMPTY, { ...SHOP_FILTERS_EMPTY, priceMax: 2000 })).toBe(false);
  });

  it('телеметрия — числа и булевы, без текстов и null', () => {
    const props = filterAppliedProps({
      ...SHOP_FILTERS_EMPTY,
      categories: ['JEANS'],
      stores: [1],
      colors: ['BLUE'],
      print: ['PRINT'],
      q: '  с карманами  ',
    });
    // Текст запроса в телеметрию не едет (legal 02.10): только число слов остатка.
    expect(props).toEqual({ categories: 1, sizes: 0, price_max: 0, stores: 1, colors: 1, details: 1, q: 2 });
    for (const v of Object.values(props)) expect(['number', 'boolean']).toContain(typeof v);
    expect(shopFiltersActive({ ...SHOP_FILTERS_EMPTY, q: '   ' })).toBe(false);
    expect(shopFiltersActive({ ...SHOP_FILTERS_EMPTY, colors: ['RED'] })).toBe(true);
    expect(shopFiltersEqual({ ...SHOP_FILTERS_EMPTY, q: 'a ' }, { ...SHOP_FILTERS_EMPTY, q: ' a' })).toBe(true);
  });
});


describe('тексты (§0, §2.5)', () => {
  it('запрещённых слов и длинного тире нет ни в одной строке', () => {
    const all = Object.values(SHOP_COPY).join('\n');
    expect(all).not.toMatch(/сосед|рядом|в твоём районе|матч/i);
    expect(all).not.toContain('—');
  });
});

describe('размеры в шторке фильтров по шкалам (владелец 28.09)', () => {
  const size = (key: string) => ({ key, label: key, count: 1 });

  it('основная лента: одежда и обувь раздельно, порядок сервера', () => {
    const groups = sizeGroups([size('APPAREL_40'), size('APPAREL_42'), size('SHOE_35'), size('SHOE_40')]);
    expect(groups.map((g) => g.label)).toEqual(['Одежда', 'Обувь']);
    expect(groups[1]!.sizes.map((s) => s.key)).toEqual(['SHOE_35', 'SHOE_40']);
  });

  it('Kids: рост и детская обувь; незнакомая шкала — в «Другие», а не пропадает', () => {
    const groups = sizeGroups([size('KIDS_H_104'), size('KIDS_S_30'), size('ONE_SIZE')]);
    expect(groups.map((g) => [g.label, g.sizes.length])).toEqual([
      ['Рост', 1],
      ['Обувь', 1],
      ['Другие', 1],
    ]);
  });
});
