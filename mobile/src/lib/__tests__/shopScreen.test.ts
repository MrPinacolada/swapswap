/**
 * Логика экранов SWAP Shop: пометка рекламы (D-0.31), выбор пустого состояния ленты, деньги,
 * фильтры и тексты (спек 08-ui-final §0, §2.5).
 */
import {
  adMarkLine,
  attrsLine,
  colorsLine,
  deckEndBody,
  descriptionText,
  estimateFilteredCount,
  filterAppliedProps,
  filteredEmptyBody,
  formatRub,
  orderSkus,
  pickShopFeedState,
  pricePresetLabel,
  SHOP_COPY,
  SHOP_FILTERS_EMPTY,
  shopFilterSummary,
  shopFiltersActive,
  shopFiltersEqual,
  showProductsLabel,
  sizeGroups,
  storeInitial,
  toStoreLabel,
} from '../shopScreen';
import type { ShopFilters } from '../../types/shopApi';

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

describe('pickShopFeedState', () => {
  const base = { loaded: true, failed: false, count: 5, filtered: false, exhausted: false };
  it('нет фида → «Магазины подключаются» (кадр 10)', () => {
    expect(pickShopFeedState({ ...base, count: 0 })).toBe('no_feed');
    expect(pickShopFeedState({ ...base, count: 0, catalogCount: 0 })).toBe('no_feed');
  });
  it('каталог живой, а колода пуста (всё скрыто или сохранено) → конец колоды, не «подключаются»', () => {
    expect(pickShopFeedState({ ...base, count: 0, catalogCount: 7 })).toBe('deck_end');
  });
  it('пусто по фильтру → «По этим фильтрам пусто» (кадр 16)', () => {
    expect(pickShopFeedState({ ...base, count: 0, filtered: true })).toBe('filtered_empty');
  });
  it('конец колоды → «Ты пересмотрела всё» (кадр 11)', () => {
    expect(pickShopFeedState({ ...base, exhausted: true })).toBe('deck_end');
  });
  it('колода живая', () => {
    expect(pickShopFeedState(base)).toBe('deck');
  });
  it('до ответа — скелетон, после отказа — ошибка, а не «нет фида»', () => {
    expect(pickShopFeedState({ ...base, loaded: false, count: 0 })).toBe('loading');
    expect(pickShopFeedState({ ...base, loaded: false, failed: true, count: 0 })).toBe('failed');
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
  it('склонение «Показать N товаров»', () => {
    expect(showProductsLabel(1)).toBe('Показать 1 товар');
    expect(showProductsLabel(84)).toBe('Показать 84 товара');
    expect(showProductsLabel(11)).toBe('Показать 11 товаров');
    expect(showProductsLabel(null)).toBe('Показать товары');
  });

  it('конец колоды (кадр 11): город из профиля; без города строка та же, но короче', () => {
    expect(deckEndBody('Казань')).toBe(
      'Новые товары приходят каждый день. А пока посмотри, что люди отдают даром в Казани.',
    );
    expect(deckEndBody('Нижний Новгород')).toContain('в Нижнем Новгороде.');
    const noCity = 'Новые товары приходят каждый день. А пока посмотри, что люди отдают даром.';
    expect(deckEndBody(null)).toBe(noCity);
    expect(deckEndBody('Урюпинск')).toBe(noCity);
  });

  it('конец колоды: чисел не выдумываем (их бэк на этом экране не отдаёт)', () => {
    expect(deckEndBody('Москва')).not.toMatch(/\d/);
  });
  it('состав и сезон одной строкой; пусто → null', () => {
    expect(
      attrsLine({ materials: ['Шерсть 70 %', 'полиэстер 30 %'], season: 'осень', color: 'синий', colors: [] }),
    ).toBe('Шерсть 70 %, полиэстер 30 % · осень');
    expect(attrsLine({ materials: [], season: null, color: null, colors: [] })).toBeNull();
    expect(attrsLine(undefined)).toBeNull();
  });

  it('цвета склеенной карточки: строка только когда их больше одного (D-0.38)', () => {
    const attrs = { materials: [], season: null, color: 'Черный' };
    expect(colorsLine({ ...attrs, colors: ['Черный', 'Серый', ' Синий '] })).toBe('Черный · Серый · Синий');
    expect(colorsLine({ ...attrs, colors: ['Черный'] })).toBeNull();
    expect(colorsLine({ ...attrs, colors: [] })).toBeNull();
    expect(colorsLine(undefined)).toBeNull();
  });

  it('описание: пробельное считаем отсутствующим (блока на экране нет)', () => {
    expect(descriptionText('Кружево гипюр\nДлина миди')).toBe('Кружево гипюр\nДлина миди');
    expect(descriptionText('   ')).toBeNull();
    expect(descriptionText(null)).toBeNull();
    expect(descriptionText(undefined)).toBeNull();
  });
  it('размеры по шкале от меньшего; без шкалы порядок фида', () => {
    const skus = [
      { id: 1, size: 'APPAREL_48', size_label: 'XL' },
      { id: 2, size: 'APPAREL_42', size_label: 'S' },
      { id: 3, size: 'APPAREL_44', size_label: 'M' },
    ];
    expect(orderSkus(skus).map((s) => s.size_label)).toEqual(['S', 'M', 'XL']);
    const mixed = [{ id: 1, size: null, size_label: 'L' }, { id: 2, size: 'APPAREL_42', size_label: 'S' }];
    expect(orderSkus(mixed).map((s) => s.size_label)).toEqual(['L', 'S']);
  });
  it('логотип-буква', () => {
    expect(storeInitial('second friends')).toBe('S');
    expect(storeInitial('')).toBe('·');
  });
  it('размеры — выбор, а не ссылки: подпись кнопки несёт выбранный размер (владелец 22.09)', () => {
    expect(SHOP_COPY.sizesLabel).toBe('Размеры в наличии у магазина');
    expect(SHOP_COPY.sizesLabel).not.toMatch(/тап|откроет/);
    expect(toStoreLabel('S')).toBe('В магазин · S');
    expect(toStoreLabel(' 44 ')).toBe('В магазин · 44');
    expect(toStoreLabel(null)).toBe('В магазин');
    expect(toStoreLabel('')).toBe('В магазин');
    expect(toStoreLabel('S')).not.toMatch(/—/);
  });
});

const catalog: ShopFilters = {
  categories: [
    { key: 'JEANS', name: 'Джинсы', count: 10, group_key: 'BOTTOMS' },
    { key: 'DRESSES', name: 'Платья', count: 30, group_key: 'DRESSES' },
  ],
  sizes: [{ key: 'APPAREL_S', label: 'S', count: 4 }],
  price_presets: [2000, 5000, 10000],
  stores: [
    { id: 1, name: 'Магазин А', count: 25 },
    { id: 2, name: 'Магазин Б', count: 15 },
  ],
  only: { my_size: true },
  search: true,
  total: null,
  colors: [],
  details: [],
  without: [],
};

describe('фильтры (кадр 15)', () => {
  it('активность и равенство', () => {
    expect(shopFiltersActive(SHOP_FILTERS_EMPTY)).toBe(false);
    expect(shopFiltersActive({ ...SHOP_FILTERS_EMPTY, stores: [1] })).toBe(true);
    expect(shopFiltersEqual(SHOP_FILTERS_EMPTY, { ...SHOP_FILTERS_EMPTY })).toBe(true);
    expect(shopFiltersEqual(SHOP_FILTERS_EMPTY, { ...SHOP_FILTERS_EMPTY, priceMax: 2000 })).toBe(false);
  });

  it('сводка над колодой', () => {
    expect(
      shopFilterSummary(
        { ...SHOP_FILTERS_EMPTY, categories: ['JEANS'], sizes: ['APPAREL_S'], priceMax: 5000, stores: [2] },
        catalog,
      ),
    ).toBe('Джинсы · до 5\u00a0000\u00a0₽ · S · Магазин Б');
  });

  it('причина пустоты словами (кадр 16)', () => {
    expect(
      filteredEmptyBody(
        { ...SHOP_FILTERS_EMPTY, categories: ['JEANS'], sizes: ['APPAREL_S'], priceMax: 2000 },
        catalog,
      ),
    ).toBe('Джинсы до 2\u00a0000\u00a0₽ в размере S сейчас нет ни в одном из 2 магазинов.');
    expect(filteredEmptyBody(SHOP_FILTERS_EMPTY, catalog)).toBe(
      'Таких товаров сейчас нет ни в одном из 2 магазинов.',
    );
    expect(filteredEmptyBody({ ...SHOP_FILTERS_EMPTY, stores: [1] }, catalog)).toBe(
      'Таких товаров сейчас нет у Магазин А.',
    );
  });

  it('число под кнопкой только там, где его можно честно сложить', () => {
    expect(estimateFilteredCount(SHOP_FILTERS_EMPTY, catalog)).toBe(40);
    expect(estimateFilteredCount({ ...SHOP_FILTERS_EMPTY, categories: ['JEANS'] }, catalog)).toBe(10);
    expect(estimateFilteredCount({ ...SHOP_FILTERS_EMPTY, stores: [1, 2] }, catalog)).toBe(40);
    expect(estimateFilteredCount({ ...SHOP_FILTERS_EMPTY, sizes: ['APPAREL_S'] }, catalog)).toBeNull();
    expect(estimateFilteredCount({ ...SHOP_FILTERS_EMPTY, priceMax: 2000 }, catalog)).toBeNull();
    expect(estimateFilteredCount({ ...SHOP_FILTERS_EMPTY, categories: ['JEANS'], stores: [1] }, catalog)).toBeNull();
    expect(estimateFilteredCount(SHOP_FILTERS_EMPTY, null)).toBeNull();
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
  it('обязательные формулировки на месте', () => {
    expect(SHOP_COPY.noFeedTitle).toBe('Магазины подключаются');
    expect(SHOP_COPY.deckEndTitle).toBe('Ты пересмотрела всё');
    expect(SHOP_COPY.storeConditions).toBe('Продавец и условия покупки на сайте магазина');
    expect(SHOP_COPY.openFree).toBe('Открыть SWAP Даром');
  });

  it('запрещённых слов и длинного тире нет ни в одной строке', () => {
    // Собранные строки тоже: с QA-5 конец колоды — функция, и мимо `SHOP_COPY` она бы проехала
    // без проверки. Плашку возврата (QA-10) владелец убрал 28.09.
    const all = [...Object.values(SHOP_COPY), deckEndBody('Казань'), deckEndBody(null)].join('\n');
    expect(all).not.toMatch(/сосед|рядом|в твоём районе|матч/i);
    expect(all).not.toContain('—');
    // «Try on» не переводим: русской «примерки» в копии Shop быть не должно.
    expect(all).not.toMatch(/примерк/i);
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
