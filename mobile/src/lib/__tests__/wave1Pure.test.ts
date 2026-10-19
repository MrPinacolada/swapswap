/**
 * SWAP 2.0, волна 1: чистые функции входа и «Сегодня».
 */
import { daysIn, signLine, signOf } from '../zodiac';
import { tBucket } from '../tBucket';


describe('знак по дате — те же границы, что у бэка', () => {
  it('границы знаков включительно', () => {
    expect(signOf(22, 10).key).toBe('libra');
    expect(signOf(23, 10).key).toBe('scorpio');
    expect(signOf(21, 11).key).toBe('scorpio');
    expect(signOf(22, 11).key).toBe('sagittarius');
  });

  it('Козерог через Новый год', () => {
    expect(signOf(22, 12).key).toBe('capricorn');
    expect(signOf(1, 1).key).toBe('capricorn');
    expect(signOf(19, 1).key).toBe('capricorn');
    expect(signOf(20, 1).key).toBe('aquarius');
  });

  it('строка знака как на холсте', () => {
    expect(signLine(signOf(2, 11))).toBe('Скорпион · с 23 октября по 21 ноября');
  });

  it('29 февраля без года есть, в невисокосный — нет', () => {
    expect(daysIn(2, null)).toBe(29);
    expect(daysIn(2, 2023)).toBe(28);
    expect(daysIn(2, 2000)).toBe(29);
    expect(daysIn(4, 2001)).toBe(30);
  });
});

describe('бакет времени для событий', () => {
  it('границы бакетов сервера', () => {
    expect(tBucket(4999)).toBe('lt5');
    expect(tBucket(5000)).toBe('5_15');
    expect(tBucket(29_999)).toBe('15_30');
    expect(tBucket(59_000)).toBe('30_60');
    expect(tBucket(60_000)).toBe('gt60');
  });
});
