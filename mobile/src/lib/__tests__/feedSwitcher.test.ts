/**
 * «Своп в шапке» (D-169): порядок имён, выбор ступени, носик подсказки, текст подсказки.
 * Компонент меряет ширины на устройстве; здесь ширины подставлены руками, близко к Unbounded 21.
 */
import { readFileSync } from 'fs';
import { join } from 'path';

import {
  activeNameCenter,
  firstInactiveCenter,
  initialOrder,
  orderFor,
  pickStep,
  rowWidth,
  SWITCHER_STEPS,
  SWITCHER_WORD_GAP,
  swapOrder,
} from '../feedSwitcher';
import type { SwitcherStep, SwitcherWidths } from '../feedSwitcher';
import { switcherHint } from '../shopScreen';

const S14: SwitcherStep = { size: 14, gap: 14, dotGap: 10 };

// Замер на 390 pt при системном шрифте 1,0 (порядок величин с холста 30.09).
const W: SwitcherWidths = {
  swap: 78,
  active: { main: 51, kids: 54, free: 86 },
  inactive: {
    14: { main: 43, kids: 36, free: 57 },
    13: { main: 40, kids: 33, free: 53 },
  },
};

describe('порядок имён', () => {
  it('по умолчанию активное первым, остальные в порядке шторки', () => {
    expect(initialOrder('main')).toEqual(['main', 'kids', 'free']);
    expect(initialOrder('kids')).toEqual(['kids', 'main', 'free']);
    expect(initialOrder('free')).toEqual(['free', 'main', 'kids']);
  });

  it('своп меняет местами нажатое и активное, третье стоит на месте', () => {
    expect(swapOrder(['main', 'kids', 'free'], 'free')).toEqual(['free', 'kids', 'main']);
    expect(swapOrder(['main', 'kids', 'free'], 'kids')).toEqual(['kids', 'main', 'free']);
  });

  it('тап по активному ничего не меняет', () => {
    const o = ['kids', 'main', 'free'] as const;
    expect(swapOrder(o, 'kids')).toBe(o);
  });

  it('смена позиции извне (шторка, конец колоды) — тот же своп, а не сброс порядка', () => {
    expect(orderFor(['free', 'kids', 'main'], 'main')).toEqual(['main', 'kids', 'free']);
    expect(orderFor(null, 'kids')).toEqual(['kids', 'main', 'free']);
    const same = ['free', 'kids', 'main'] as const;
    expect(orderFor(same, 'free')).toBe(same);
  });
});

describe('ступень и запасная шапка', () => {
  it('первая ступень — 14 pt, вторая — 13 pt', () => {
    expect(SWITCHER_STEPS).toEqual([S14, { size: 13, gap: 10, dotGap: 8 }]);
  });

  it('ширина строки складывается из SWAP, зазоров и слов', () => {
    expect(rowWidth(W, 'free', S14)).toBe(78 + SWITCHER_WORD_GAP + 86 + 14 + 43 + 10 + 36);
  });

  it('на 390 pt (298 под строку) — 14 pt', () => {
    expect(pickStep(W, 298)?.size).toBe(14);
  });

  it('решение по худшему случаю: активный Даром не влезает на 14 — вся шапка на 13', () => {
    // При Shop на 14 строка 252, при Даром 273: на 268 места 14 годится только для Shop.
    expect(rowWidth(W, 'main', S14)).toBeLessThanOrEqual(268);
    expect(rowWidth(W, 'free', S14)).toBeGreaterThan(268);
    expect(pickStep(W, 268)?.size).toBe(13);
  });

  it('не влезает и на 13 — null, запасная шапка', () => {
    expect(pickStep(W, 228)).toBeNull();
  });

  it('крупный системный шрифт растит замеры и уводит в запасную шапку', () => {
    const k = 1.3;
    const big: SwitcherWidths = {
      swap: W.swap * k,
      active: { main: W.active.main * k, kids: W.active.kids * k, free: W.active.free * k },
      inactive: {
        14: { main: 43 * k, kids: 36 * k, free: 57 * k },
        13: { main: 40 * k, kids: 33 * k, free: 53 * k },
      },
    };
    expect(pickStep(big, 298)).toBeNull();
  });
});

describe('носик подсказки', () => {
  it('в строке имён — центр первого неактивного', () => {
    expect(firstInactiveCenter(W, ['main', 'kids', 'free'], S14)).toBe(
      78 + SWITCHER_WORD_GAP + 51 + 14 + 36 / 2,
    );
  });

  it('в запасной шапке — центр имени', () => {
    expect(activeNameCenter(W, 'main')).toBe((78 + SWITCHER_WORD_GAP + 51) / 2);
  });
});

describe('текст подсказки', () => {
  it('с глаголом и именами двух других лент', () => {
    expect(switcherHint('main', 'names')).toBe(
      'Нажми на Kids или Даром, чтобы сменить ленту. Kids: детское из магазинов. ' +
        'Даром: вещи, которые люди отдают бесплатно',
    );
    expect(switcherHint('kids', 'names')).toMatch(/^Нажми на Shop или Даром/);
    expect(switcherHint('main', 'fallback')).toBe(
      'Нажми на SWAP Shop: там ещё SWAP Kids и SWAP Даром',
    );
  });

  it('без запрещённых слов и длинного тире', () => {
    for (const p of ['main', 'kids', 'free'] as const) {
      for (const m of ['names', 'fallback'] as const) {
        expect(switcherHint(p, m)).not.toMatch(/сосед|рядом|район|матч|—/i);
      }
    }
  });
});

describe('экран Shop: указка не гасится в момент показа', () => {
  const SRC = readFileSync(join(__dirname, '../../screens/shop/ShopFeedScreen.tsx'), 'utf8');

  it('«видела» ставится по закрытию или по таймеру, а не в эффекте показа', () => {
    expect(SRC).toMatch(/const hintDone = useCallback\(\(\) => \{\s*setHintUp\(false\);\s*markHintSeen\('shop_switcher'\);/);
    expect(SRC).toMatch(/setTimeout\(hintDone, HINT_AUTO_HIDE_MS\)/);
    expect(SRC).toMatch(/onDismiss=\{hintDone\}/);
  });

  it('после третьего свайпа и не поверх плашки пушей', () => {
    expect(SRC).toMatch(/if \(swipeCount\.current === 3\) setSwipedThree\(true\)/);
    expect(SRC).toMatch(/<PushBanner onVisibleChange=\{setPushUp\} \/>/);
    expect(SRC).toMatch(/!swipedThree \|\| pushUp \|\| hintAnchor == null/);
  });

  it('шапка — переключатель, шторка по тапу на активное имя', () => {
    expect(SRC).toMatch(/<FeedSwitcher\s+position=\{feedPosition\}\s+onPick=\{pickFeed\}\s+onActivePress=\{openLayers\}/);
    expect(SRC).not.toMatch(/onTitlePress=/);
  });
});
