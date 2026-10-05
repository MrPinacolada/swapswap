/**
 * Карточка-просьба об уведомлениях в колоде Shop (05.10): лестница 3 / 9 / 15 сердечек, одна за
 * сессию, после круга без согласия пауза 7 дней, круги бесконечные. Плюс замки по исходнику:
 * плашки над лентой Shop больше нет, а свайп вставки не двигает колоду.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  afterAsk,
  ASK_COPY,
  ASK_PAUSE_MS,
  decideShopAsk,
  EMPTY_ASK,
  parseAskRecord,
  type AskInput,
} from '../shopPushAsk';

const NOW = 1_800_000_000_000;
const base: AskInput = {
  record: EMPTY_ASK,
  hearts: 3,
  askedThisSession: false,
  permission: 'undetermined',
  supported: true,
  now: NOW,
};

describe('когда встаёт карточка', () => {
  it('нулевой шаг — ровно на 3-м сердечке, не на 2-м и не на 4-м', () => {
    expect(decideShopAsk(base)).toBe('ask');
    expect(decideShopAsk({ ...base, hearts: 2 })).toBeNull();
    expect(decideShopAsk({ ...base, hearts: 4 })).toBeNull();
  });

  it('шаги лестницы: 9-е и 15-е сердечко', () => {
    expect(decideShopAsk({ ...base, record: { ...EMPTY_ASK, step: 1 }, hearts: 9 })).toBe('ask');
    expect(decideShopAsk({ ...base, record: { ...EMPTY_ASK, step: 1 }, hearts: 3 })).toBeNull();
    expect(decideShopAsk({ ...base, record: { ...EMPTY_ASK, step: 2 }, hearts: 15 })).toBe('ask');
  });

  it('одна за сессию', () => {
    expect(decideShopAsk({ ...base, askedThisSession: true })).toBeNull();
  });

  it('разрешение есть или нативной части нет — карточки нет', () => {
    expect(decideShopAsk({ ...base, permission: 'granted' })).toBeNull();
    expect(decideShopAsk({ ...base, supported: false })).toBeNull();
  });

  it('ОС уже отказала — та же лестница, но карточка ведёт в настройки', () => {
    expect(decideShopAsk({ ...base, permission: 'denied' })).toBe('settings');
  });

  it('пауза держит до своей минуты', () => {
    const paused = { ...EMPTY_ASK, pauseUntil: NOW + 1 };
    expect(decideShopAsk({ ...base, record: paused })).toBeNull();
    expect(decideShopAsk({ ...base, record: paused, now: NOW + 1 })).toBe('ask');
  });
});

describe('лестница после показа', () => {
  it('без согласия — шаг вперёд, после третьего пауза 7 дней и снова с 3-го', () => {
    let r = afterAsk(EMPTY_ASK, false, NOW);
    expect(r).toEqual({ step: 1, pauseUntil: 0, cycle: 0 });
    r = afterAsk(r, false, NOW);
    expect(r.step).toBe(2);
    r = afterAsk(r, false, NOW);
    expect(r).toEqual({ step: 0, pauseUntil: NOW + ASK_PAUSE_MS, cycle: 1 });
    expect(ASK_PAUSE_MS).toBe(7 * 24 * 60 * 60 * 1000);
  });

  it('круги не кончаются: после паузы лестница снова работает', () => {
    let r = EMPTY_ASK;
    for (let i = 0; i < 9; i++) r = afterAsk(r, false, NOW);
    expect(r.cycle).toBe(3);
    expect(decideShopAsk({ ...base, record: r, now: r.pauseUntil })).toBe('ask');
  });

  it('грант лестницу не трогает', () => {
    const r = { step: 2, pauseUntil: 0, cycle: 1 };
    expect(afterAsk(r, true, NOW)).toEqual(r);
  });

  it('битая запись на диске — начало лестницы', () => {
    expect(parseAskRecord(null)).toEqual(EMPTY_ASK);
    expect(parseAskRecord('{oops')).toEqual(EMPTY_ASK);
    expect(parseAskRecord('{"step":99,"pauseUntil":"x","cycle":-2}')).toEqual({
      step: 2,
      pauseUntil: 0,
      cycle: 0,
    });
  });
});

describe('тексты', () => {
  it('ни рекламы, ни времени отправки (владелец 05.10)', () => {
    const all = JSON.stringify(ASK_COPY);
    expect(all).not.toMatch(/реклам|будн|9 до 11|утр/i);
  });
});

const SRC = join(__dirname, '..', '..');
const read = (p: string) => readFileSync(join(SRC, p), 'utf8');

describe('замки по исходнику', () => {
  it('плашки уведомлений над лентой Shop нет', () => {
    expect(read('screens/shop/ShopFeedScreen.tsx')).not.toMatch(/<PushBanner\b/);
  });

  it('просьба ложится в колоду за следующую карточку, а не всплывает поверх (владелец 05.10)', () => {
    const screen = read('screens/shop/ShopFeedScreen.tsx');
    // За следующую карточку, и не ближе INSERT_GAP к прошлой вставке (tester 05.10, L-3).
    expect(screen).toMatch(/const askAt = last == null \? at \+ 2 : Math\.max\(at \+ 2, last \+ INSERT_GAP\);/);
    expect(screen).toMatch(/noteShopHeart\(product, askAt, canPlaceInsert\(\)\)/);
    const deck = read('components/shop/ShopSwipeDeck.tsx');
    expect(deck).toMatch(/inserts\?\.find\(\(i\) => i\.index === cursor\)/);
    expect(deck).toMatch(/inserts\?\.find\(\(i\) => i\.index === cursor \+ 1\)/);
    expect(deck).toMatch(/\{peek \? \(\s*<InsertPeek/);
    // Решение синхронное: никакого await между сердечком и колодой.
    const helper = read('lib/pushPrimer.ts');
    const fn = helper.slice(helper.indexOf('export function noteShopHeart'));
    expect(fn.slice(0, fn.indexOf('\n}\n'))).not.toMatch(/await/);
  });

  it('свайп вставки не двигает курсор колоды и не пишет решение по товару', () => {
    const deck = read('components/shop/ShopSwipeDeck.tsx');
    const gone = deck.slice(deck.indexOf('const onInsertGone'));
    const body = gone.slice(0, gone.indexOf('});'));
    expect(body).not.toMatch(/setCursor|onSwipe\?\.\(/);
    expect(body).toMatch(/insert\?\.onSwipe\(dir\)/);
  });

  it('под вставкой кнопки колоды гаснут, но остаются на месте', () => {
    const deck = read('components/shop/ShopSwipeDeck.tsx');
    expect(deck).toMatch(/showInsert && styles\.controlsAway/);
    expect(deck).toMatch(/pointerEvents=\{showInsert \? 'none' : 'auto'\}/);
  });
});
