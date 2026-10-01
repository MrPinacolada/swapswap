/**
 * D-119: раскладка, которая уходит на сервер, всегда проходит его схему (прод 01.10: 422 на
 * `items.0.layout.dx` и образ, который перестал сохраняться).
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { clampLayout, LAYOUT_BOUNDS, layoutPayload } from '../lookLayout';

describe('clampLayout', () => {
  it('подрезает сдвиг, масштаб, поворот и слой под границы схемы', () => {
    expect(clampLayout({ dx: 1.33, dy: -1.7, scale: 3, deg: 270, z: 99 })).toEqual({
      dx: 1,
      dy: -1,
      scale: 2,
      deg: 180,
      z: 64,
    });
    expect(clampLayout({ dx: -0.2, dy: 0.4, scale: 0.1, deg: -400, z: null })).toEqual({
      dx: -0.2,
      dy: 0.4,
      scale: 0.5,
      deg: -180,
      z: null,
    });
  });

  it('нечисло не уходит на сервер: вместо него нейтральное значение', () => {
    expect(clampLayout({ dx: Number.NaN, dy: Infinity, scale: Number.NaN, deg: Number.NaN, z: Number.NaN })).toEqual({
      dx: 0,
      dy: 0,
      scale: 1,
      deg: 0,
      z: null,
    });
  });
});

describe('layoutPayload', () => {
  it('везёт только вещи, которые сейчас в образе', () => {
    const layouts = new Map([
      [7, { dx: 1.33, dy: 0, scale: 1, deg: 0, z: null }], // убранная из образа вещь
      [9, { dx: 0.1, dy: 0.2, scale: 1.4, deg: 5, z: 0 }],
    ]);
    expect(layoutPayload(layouts, new Set([9]))).toEqual([
      { wardrobe_item_id: 9, layout: { dx: 0.1, dy: 0.2, scale: 1.4, deg: 5, z: 0 } },
    ]);
  });

  it('подрезает каждое значение', () => {
    const layouts = new Map([[3, { dx: 1.33, dy: 0, scale: 1, deg: 0, z: null }]]);
    expect(layoutPayload(layouts, new Set([3]))[0]?.layout.dx).toBe(1);
  });
});

describe('границы совпадают с серверной схемой', () => {
  it('backend/app/schemas/wardrobe.py::LookLayout', () => {
    const py = readFileSync(
      join(__dirname, '../../../../backend/app/schemas/wardrobe.py'),
      'utf8',
    );
    const block = py.slice(py.indexOf('class LookLayout(BaseModel)'), py.indexOf('class LookLayoutItemIn'));
    expect(block).toMatch(`dx: float = Field(ge=-${LAYOUT_BOUNDS.shift}, le=${LAYOUT_BOUNDS.shift})`);
    expect(block).toMatch(`dy: float = Field(ge=-${LAYOUT_BOUNDS.shift}, le=${LAYOUT_BOUNDS.shift})`);
    expect(block).toMatch(`scale: float = Field(ge=${LAYOUT_BOUNDS.scaleMin}, le=${LAYOUT_BOUNDS.scaleMax})`);
    expect(block).toMatch(`deg: float = Field(ge=-${LAYOUT_BOUNDS.deg}, le=${LAYOUT_BOUNDS.deg})`);
    expect(block).toMatch(`le=${LAYOUT_BOUNDS.zMax})`);
  });
});
