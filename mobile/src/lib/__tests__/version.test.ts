import { isNewer } from '../version';

/**
 * Сравнение версий — место, где ошибиться можно в обе стороны, и обе дорогие: промолчать про
 * обновление (человек навсегда отрезан от OTA) или показать «обновись» на свежей сборке
 * (доверие к баннеру умирает с первого раза).
 */
describe('isNewer', () => {
  it('видит новее по каждой позиции', () => {
    expect(isNewer('0.1.1', '0.1.0')).toBe(true);
    expect(isNewer('0.2.0', '0.1.9')).toBe(true);
    expect(isNewer('1.0.0', '0.9.9')).toBe(true);
  });

  it('молчит на равной и более старой', () => {
    expect(isNewer('0.1.0', '0.1.0')).toBe(false);
    expect(isNewer('0.1.0', '0.1.1')).toBe(false);
    expect(isNewer('0.9.9', '1.0.0')).toBe(false);
  });

  it('сравнивает числами, а не строками', () => {
    // Строковое сравнение сказало бы «0.1.10 < 0.1.9» и оставило людей без обновления.
    expect(isNewer('0.1.10', '0.1.9')).toBe(true);
    expect(isNewer('0.1.9', '0.1.10')).toBe(false);
  });

  it('переживает разную длину и мусор', () => {
    expect(isNewer('0.2', '0.1.9')).toBe(true);
    expect(isNewer('0.1', '0.1.0')).toBe(false);
    expect(isNewer('', '0.1.0')).toBe(false);
    expect(isNewer('0.1.x', '0.1.0')).toBe(false);
  });
});
