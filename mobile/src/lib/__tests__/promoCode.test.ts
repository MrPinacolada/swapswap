import {
  isPromoCodeReady,
  normalizePromoCode,
  PROMO_MAX_LENGTH,
  sanitizePromoInput,
} from '../promoCode';

describe('normalizePromoCode', () => {
  it('убирает пробелы и дефисы и поднимает регистр', () => {
    expect(normalizePromoCode(' abcd-efgh ijkl ')).toBe('ABCDEFGHIJKL');
  });

  it('убирает типографские тире и минус', () => {
    expect(normalizePromoCode('ABCD–EFGH—IJKL−M')).toBe('ABCDEFGHIJKLM');
  });

  it('пустая строка остаётся пустой', () => {
    expect(normalizePromoCode('')).toBe('');
  });
});

describe('isPromoCodeReady', () => {
  it('11 значимых символов мало', () => {
    expect(isPromoCodeReady('ABCD-EFGH-IJK')).toBe(false);
  });

  it('12 значимых символов хватает', () => {
    expect(isPromoCodeReady('ABCD-EFGH-IJKL')).toBe(true);
    expect(isPromoCodeReady('abcdefghijkl')).toBe(true);
  });

  it('дефисы и пробелы не засчитываются', () => {
    expect(isPromoCodeReady('AB-CD EF-GH IJ-K---')).toBe(false);
  });
});

describe('sanitizePromoInput', () => {
  it('поднимает регистр и режет по потолку', () => {
    const long = 'abcd-efgh-ijkl-mnop-qrst';
    const out = sanitizePromoInput(long);
    expect(out).toBe('ABCD-EFGH-IJKL-MNOP-');
    expect(out.length).toBe(PROMO_MAX_LENGTH);
  });
});
