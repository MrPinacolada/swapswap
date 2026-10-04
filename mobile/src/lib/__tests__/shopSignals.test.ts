/**
 * S-LOG (план ленты 25.09): довесок к решению по карточке Shop. Контракт общий с бэком — те же
 * имена и границы, что у свайпа Даром (`SwipeSignalIn`), плюс `explore`. Если имена разъедутся,
 * бэк молча не запишет позицию и dwell, и настраивать веса будет не на чем.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { parseFeedExplore } from '../shopApi';
import { shopDecisionSignals } from '../shopSignals';

describe('shopDecisionSignals', () => {
  it('поля и имена — ровно как у свайпа Даром, плюс explore', () => {
    const s = shopDecisionSignals({
      interactionId: 'abcdefgh-1234',
      collected: { dwellMs: 2_345.6, photoViews: 3, zoomed: true, infoOpened: true },
      position: 7,
      sessionSeq: 12,
      explore: true,
    });
    expect(s).toEqual({
      interaction_id: 'abcdefgh-1234',
      dwell_ms: 2_346,
      photo_views: 3,
      zoomed: true,
      info_opened: true,
      position: 7,
      session_seq: 12,
      explore: true,
    });
  });

  it('клэмпы серверных границ: dwell ≤ 120 000, кадры ≤ 20', () => {
    const s = shopDecisionSignals({
      interactionId: 'abcdefgh',
      collected: { dwellMs: 9_999_999, photoViews: 500, zoomed: false, infoOpened: false },
      position: 0,
      sessionSeq: 1,
      explore: false,
    });
    expect(s.dwell_ms).toBe(120_000);
    expect(s.photo_views).toBe(20);
    expect(s.explore).toBe(false);
  });

  it('потерянные сигналы и неизвестная позиция — честный null; без флага ε ключа нет', () => {
    const s = shopDecisionSignals({
      interactionId: 'abcdefgh',
      collected: null,
      position: undefined,
      sessionSeq: 3,
      explore: undefined,
    });
    expect(s).toMatchObject({
      dwell_ms: null,
      photo_views: null,
      zoomed: null,
      info_opened: null,
      position: null,
    });
    expect('explore' in s).toBe(false);
  });

  it('поиск (02.10): `fixed` едет только непустым списком, имя как в ShopDecisionIn бэка', () => {
    const base = {
      interactionId: 'abcdefgh',
      collected: null,
      position: undefined,
      sessionSeq: 1,
      explore: undefined,
    };
    expect('fixed' in shopDecisionSignals(base)).toBe(false);
    expect('fixed' in shopDecisionSignals({ ...base, fixed: [] })).toBe(false);
    expect(shopDecisionSignals({ ...base, fixed: ['atom', 'print'] }).fixed).toEqual(['atom', 'print']);
    const py = readFileSync(
      join(__dirname, '..', '..', '..', '..', 'backend', 'app', 'schemas', 'shop.py'),
      'utf8',
    );
    expect(py).toMatch(/^ {4}fixed: /m);
  });

  it('имена совпадают с серверной схемой свайпа (backend/app/schemas/swipe.py)', () => {
    const py = readFileSync(
      join(__dirname, '..', '..', '..', '..', 'backend', 'app', 'schemas', 'swipe.py'),
      'utf8',
    );
    const s = shopDecisionSignals({
      interactionId: 'abcdefgh',
      collected: { dwellMs: 1, photoViews: 1, zoomed: false, infoOpened: false },
      position: 1,
      sessionSeq: 1,
      explore: undefined,
    });
    for (const key of Object.keys(s)) {
      const re = new RegExp(`^ {4}${key}: `, 'm');
      expect(py).toMatch(re);
    }
  });
});

describe('parseFeedExplore — ε-пины страницы', () => {
  it('берёт только настоящий булев', () => {
    const m = parseFeedExplore({
      items: [
        { id: 1, explore: true },
        { id: 2, explore: false },
        { id: 3, explore: 'true' },
        { id: 4 },
      ],
    });
    expect([...m.entries()]).toEqual([
      [1, true],
      [2, false],
    ]);
  });

  it('старый бэк без поля и мусор — пустая карта', () => {
    expect(parseFeedExplore({ items: [{ id: 1 }] }).size).toBe(0);
    expect(parseFeedExplore(null).size).toBe(0);
  });
});
