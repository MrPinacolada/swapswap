/**
 * Счётчик непросмотренных сохранённых товаров (D-0.21): растёт от сохранения, гаснет входом на
 * вкладку, сервер всегда побеждает локальную догадку.
 */
import { unseenBadgeLabel, unseenReduce } from '../shopUnseen';

describe('unseenReduce', () => {
  it('растёт на favorite: оптимистично +1, потом точное число с сервера', () => {
    let n = 0;
    n = unseenReduce(n, { type: 'optimistic_add' });
    expect(n).toBe(1);
    n = unseenReduce(n, { type: 'server', count: 3 });
    expect(n).toBe(3);
  });

  it('гаснет на seen', () => {
    expect(unseenReduce(7, { type: 'seen' })).toBe(0);
  });

  it('сервер побеждает и не уходит ниже нуля', () => {
    expect(unseenReduce(5, { type: 'server', count: 2 })).toBe(2);
    expect(unseenReduce(5, { type: 'server', count: -3 })).toBe(0);
    expect(unseenReduce(5, { type: 'server', count: 2.6 })).toBe(3);
  });

  it('после seen следующее сохранение снова считается с нуля', () => {
    let n = unseenReduce(4, { type: 'seen' });
    n = unseenReduce(n, { type: 'optimistic_add' });
    expect(n).toBe(1);
  });
});

describe('unseenBadgeLabel', () => {
  it('пусто до единицы, число до 99, дальше «99+»', () => {
    expect(unseenBadgeLabel(0)).toBeNull();
    expect(unseenBadgeLabel(-1)).toBeNull();
    expect(unseenBadgeLabel(2)).toBe('2');
    expect(unseenBadgeLabel(99)).toBe('99');
    expect(unseenBadgeLabel(120)).toBe('99+');
  });
});
