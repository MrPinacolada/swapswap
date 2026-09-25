/**
 * M7 (план ленты 25.09): рост ребёнка в детской ленте Даром переживает холодный старт и смену
 * режима. Чистые правила — здесь; стор с диском — `store/__tests__/kidsSizes.test.ts`.
 */
import { parseKidsSizes, rangesFromSizes, serializeKidsSizes } from '../kidsSizes';
import type { SizeOption } from '../../types/category';

const opt = (code: string): SizeOption => ({ code, label: code }) as SizeOption;
const scales: Record<string, SizeOption[]> = {
  KIDS_HEIGHT: ['KH_92', 'KH_98', 'KH_104', 'KH_110', 'KH_116'].map(opt),
  KIDS_SHOE: ['KS_24', 'KS_25', 'KS_26'].map(opt),
};

describe('parseKidsSizes / serializeKidsSizes', () => {
  it('туда и обратно без потерь', () => {
    expect(parseKidsSizes(serializeKidsSizes(['KH_98', 'KH_104']))).toEqual(['KH_98', 'KH_104']);
  });

  it('битая или чужая запись — «любой», а не падение', () => {
    expect(parseKidsSizes(null)).toEqual([]);
    expect(parseKidsSizes('{oops')).toEqual([]);
    expect(parseKidsSizes('{"a":1}')).toEqual([]);
    expect(parseKidsSizes('[1, null, "KH_92", ""]')).toEqual(['KH_92']);
  });

  it('пустой выбор — тоже выбор («любой»)', () => {
    expect(parseKidsSizes(serializeKidsSizes([]))).toEqual([]);
  });
});

describe('rangesFromSizes — положения слайдеров', () => {
  it('рост 98–110 и обувь 25 разворачиваются в диапазоны своих шкал', () => {
    expect(rangesFromSizes(scales, ['KH_98', 'KH_104', 'KH_110', 'KS_25'])).toEqual({
      KIDS_HEIGHT: [1, 3],
      KIDS_SHOE: [1, 1],
    });
  });

  it('шкала без выбранных кодов в ответ не попадает (= полный диапазон, «любой»)', () => {
    expect(rangesFromSizes(scales, ['KH_92'])).toEqual({ KIDS_HEIGHT: [0, 0] });
    expect(rangesFromSizes(scales, [])).toEqual({});
  });
});
