/**
 * D-0.47 «товар магазина в гардероб» (владелец 22.09), сторона магазина: тихая метка на карточке и
 * отказы «В шкаф» (`lib/shopWardrobe`).
 */
import { IN_WARDROBE_CHIP, productFactChips, shopWardrobeAddError } from '../shopWardrobe';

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
    for (const text of [IN_WARDROBE_CHIP, shopWardrobeAddError({ code: 'sold_out' }), shopWardrobeAddError(null)]) {
      expect(text).not.toMatch(/сосед|рядом|в твоём районе|матч/i);
      expect(text).not.toContain('—');
    }
  });
});

describe('отказы добавления', () => {
  it('sold_out переводим сами: человек смотрит на конкретную карточку', () => {
    expect(shopWardrobeAddError({ code: 'sold_out', message: 'Товар распродан.' })).toBe(
      'Этот товар распродан. Добавить его в гардероб не получится.',
    );
  });

  it('остальное показываем текстом бэка (дневная квота и прочее уже написаны по-людски)', () => {
    expect(shopWardrobeAddError({ code: 'quota_exceeded', message: 'На сегодня хватит.' })).toBe(
      'На сегодня хватит.',
    );
  });

  it('без текста и без ошибки вовсе — свой дефолт, а не пустой тост', () => {
    expect(shopWardrobeAddError({ code: 'weird' })).toBe('Не получилось добавить в гардероб.');
    expect(shopWardrobeAddError({ code: 'weird', message: '   ' })).toBe(
      'Не получилось добавить в гардероб.',
    );
    expect(shopWardrobeAddError(null)).toBe('Не получилось добавить в гардероб.');
  });
});
