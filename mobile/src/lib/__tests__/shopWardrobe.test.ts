/**
 * D-0.47 «товар магазина в гардероб» (владелец 22.09), сторона магазина: тихая метка на карточке и
 * состояния строки «В гардероб» на экране товара (`lib/shopWardrobe`).
 *
 * Зачем тест на такие мелочи. Ровно эта развилка — «предложить добавить или сказать, что уже» —
 * однажды дала баг «добавить в гардероб можно дважды»: правило было размазано тернарниками по
 * разметке, и проверить его можно было только глазами (см. `components/wardrobe/wardrobeRow.ts`).
 * Здесь оно одно, и оно заперто.
 */
import {
  IN_WARDROBE_CHIP,
  productFactChips,
  SHOP_WARDROBE_COPY,
  shopProductLine,
  shopWardrobeAddError,
  shopWardrobeRemoveError,
  shopWardrobeRowState,
} from '../shopWardrobe';
import type { ShopWardrobeRowInput } from '../shopWardrobe';

/** Узкий неразрывный пробел из `formatRub` — escape-ом, чтобы редактор его не «починил». */
const NBSP = ' ';

const row = (over: Partial<ShopWardrobeRowInput> = {}) =>
  shopWardrobeRowState({
    enabled: true,
    status: 'ACTIVE',
    inWardrobe: false,
    busy: false,
    ...over,
  });

describe('метка «уже в гардеробе» на карточке товара', () => {
  it('показывается ТОЛЬКО когда товар в гардеробе', () => {
    expect(productFactChips({ in_wardrobe: true })).toEqual([IN_WARDROBE_CHIP]);
    expect(productFactChips({ in_wardrobe: false })).toEqual([]);
  });

  it('обычная карточка остаётся без чипов: пустой массив, а не пустая строка', () => {
    // Ряд чипов рисуется по `facts.length > 0` (`CardChrome`, `FavoriteFeedCard`), и чип-призрак
    // растил бы полосу карточки на 28 pt у КАЖДОГО товара.
    const chips = productFactChips({ in_wardrobe: false });
    expect(chips).toHaveLength(0);
    expect(chips.every((c) => c.trim() !== '')).toBe(true);
  });

  it('слова метки: без «сосед», «рядом», «в твоём районе», «матч» и без длинного тире', () => {
    expect(IN_WARDROBE_CHIP).toBe('Уже в гардеробе');
    for (const text of [IN_WARDROBE_CHIP, ...Object.values(SHOP_WARDROBE_COPY)]) {
      expect(text).not.toMatch(/сосед|рядом|в твоём районе|матч/i);
      expect(text).not.toContain('—');
    }
  });
});

describe('строка «В гардероб» на экране товара', () => {
  it('выключенная фича и незагруженная карточка прячут строку', () => {
    expect(row({ enabled: false })).toBe('hidden');
    expect(row({ enabled: false, inWardrobe: true })).toBe('hidden');
    expect(row({ status: null })).toBe('hidden');
  });

  it('активный товар не в шкафу — предложение', () => {
    expect(row()).toBe('idle');
  });

  it('в шкафу — статус с действием: повторный тап убирает', () => {
    expect(row({ inWardrobe: true })).toBe('in');
  });

  it('запрос в полёте важнее «уже в шкафу»: обещать результат рано', () => {
    expect(row({ busy: true })).toBe('busy');
    expect(row({ busy: true, inWardrobe: true })).toBe('busy');
  });

  it('распроданный товар не предлагаем: бэк ответит 422 sold_out', () => {
    expect(row({ status: 'SOLD_OUT' })).toBe('hidden');
    expect(row({ status: 'HIDDEN' })).toBe('hidden');
    expect(row({ status: 'UNMAPPED' })).toBe('hidden');
  });

  it('…но распроданный ИЗ ШКАФА показываем: иначе его оттуда не убрать', () => {
    expect(row({ status: 'SOLD_OUT', inWardrobe: true })).toBe('in');
  });
});

describe('отказы добавления', () => {
  it('sold_out переводим сами: человек смотрит на конкретную карточку', () => {
    expect(shopWardrobeAddError({ code: 'sold_out', message: 'Товар распродан.' })).toBe(
      SHOP_WARDROBE_COPY.soldOut,
    );
  });

  it('остальное показываем текстом бэка (дневная квота и прочее уже написаны по-людски)', () => {
    expect(shopWardrobeAddError({ code: 'quota_exceeded', message: 'На сегодня хватит.' })).toBe(
      'На сегодня хватит.',
    );
  });

  it('без текста и без ошибки вовсе — свой дефолт, а не пустой тост', () => {
    expect(shopWardrobeAddError({ code: 'weird' })).toBe(SHOP_WARDROBE_COPY.addFailed);
    expect(shopWardrobeAddError({ code: 'weird', message: '   ' })).toBe(
      SHOP_WARDROBE_COPY.addFailed,
    );
    expect(shopWardrobeAddError(null)).toBe(SHOP_WARDROBE_COPY.addFailed);
  });

  it('у снятия свой дефолт: убрать вещь из своего шкафа мешает только связь', () => {
    expect(shopWardrobeRemoveError(null)).toBe(SHOP_WARDROBE_COPY.removeFailed);
    expect(shopWardrobeRemoveError({ code: 'sold_out', message: 'Товар распродан.' })).toBe(
      'Товар распродан.',
    );
  });
});

describe('строка магазина и цены под ссылкой в шторке вещи', () => {
  it('магазин и СЕГОДНЯШНЯЯ цена одной строкой', () => {
    expect(shopProductLine({ store_name: "O'STIN", price: 2499 })).toBe(
      `O'STIN · 2${NBSP}499${NBSP}₽`,
    );
  });

  it('без имени магазина остаётся одна цена, без висящего разделителя', () => {
    expect(shopProductLine({ store_name: '  ', price: 990 })).toBe(`990${NBSP}₽`);
  });
});
