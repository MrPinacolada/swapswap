/**
 * D-95, перетаскивание вещей внутри шкафа. Регресс-замок на баг 2026-08-24 («драг не работает»).
 *
 * Баг был в геометрии, а не в логике: попадание считалось от абсолютной координаты пальца, которую
 * переводили в координаты грида через замер, сделанный ОДИН раз в `onLayout`. Грид живёт внутри
 * ScrollView, `onLayout` при прокрутке не срабатывает — и после первого же скролла точка отсчёта
 * уезжала на величину прокрутки. Ни один тест этого не ловил, потому что ловить было нечего: вся
 * серверная половина зелёная, клиентский код «выглядел правильным».
 *
 * Поэтому здесь заперты два СВОЙСТВА, а не числа:
 *   1. в расчёт цели не входит ни одна экранная координата — прокрутке физически негде повлиять;
 *   2. промаха не существует: любая точка грида даёт позицию, а не «в конец шкафа».
 */

import { dragPointIn, nearestCellIndex } from '../gridGeometry';

const CELL = 112;
const ROW = 150;
const COL_GAP = 10;

/** Сетка 3 × N в координатах грида — как её отдаёт onLayout. */
function grid(count: number) {
  return Array.from({ length: count }, (_, index) => ({
    index,
    cx: (index % 3) * (CELL + COL_GAP) + CELL / 2,
    cy: Math.floor(index / 3) * ROW + CELL / 2,
  }));
}

function rectOf(index: number) {
  return {
    x: (index % 3) * (CELL + COL_GAP),
    y: Math.floor(index / 3) * ROW,
    width: CELL,
    height: CELL,
  };
}

describe('точка перетаскивания', () => {
  it('считается от плитки и смещения жеста, без единой экранной координаты', () => {
    // Именно это и есть исправление: подставить сюда прокрутку некуда, аргументов для неё нет.
    const p = dragPointIn(rectOf(0), CELL + COL_GAP, 0);
    expect(p).toEqual({ x: CELL / 2 + CELL + COL_GAP, y: CELL / 2 });
  });

  it('одно и то же смещение даёт одну и ту же цель в любом ряду', () => {
    const cells = grid(9);
    // Тащим вещь #0 на соседнюю справа и вещь #6 на соседнюю справа — оба раза «на одну вправо».
    expect(nearestCellIndex(cells, dragPointIn(rectOf(0), CELL + COL_GAP, 0))).toBe(1);
    expect(nearestCellIndex(cells, dragPointIn(rectOf(6), CELL + COL_GAP, 0))).toBe(7);
  });
});

describe('ближайшая ячейка вместо строгого попадания', () => {
  const cells = grid(7);

  it('находит цель в зазоре между рядами', () => {
    // Плитка 112px, шаг ряда 150px — между рядами 38px пустоты. Старый код возвращал здесь null,
    // и вызывающий читал это как «в конец шкафа»: человек целился в четвёртую позицию, чуть не
    // доводил палец до ячейки — и вещь уезжала в самый низ шкафа.
    const p = { x: CELL / 2, y: 140 };
    expect(p.y).toBeGreaterThan(CELL); // точка действительно в зазоре, а не в ячейке
    expect(p.y).toBeLessThan(ROW);
    expect(nearestCellIndex(cells, p)).toBe(3);
  });

  it('находит цель в пустоте справа от последней вещи', () => {
    // Последний ряд неполный: седьмая вещь одна в первой колонке, справа от неё пусто.
    const p = { x: CELL + COL_GAP + CELL / 2, y: 2 * ROW + CELL / 2 };
    expect(nearestCellIndex(cells, p)).toBe(6);
  });

  it('никогда не возвращает null на непустой сетке', () => {
    for (const x of [-500, 0, 200, 5000]) {
      for (const y of [-500, 0, 300, 5000]) {
        expect(nearestCellIndex(cells, { x, y })).not.toBeNull();
      }
    }
  });

  it('на пустой сетке цели нет', () => {
    expect(nearestCellIndex([], { x: 0, y: 0 })).toBeNull();
  });

  it('бросок в свою же ячейку даёт свой же индекс, а не соседний', () => {
    // Дрожание пальца не должно превращаться в перестановку: вызывающий гасит to === from.
    expect(nearestCellIndex(cells, dragPointIn(rectOf(4), 3, -4))).toBe(4);
  });
});
