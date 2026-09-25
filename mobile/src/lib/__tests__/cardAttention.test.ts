/**
 * Волна C, «внимание в награде»: что карточка накопила к решению. Часы и пороги — ровно то, что
 * уйдёт в журнал решений и станет весом в профиле, поэтому проверяется эффект на числах, а не
 * «не падает». Время инжектится (`now`), как у `DwellClock`.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  CardAttention,
  freeSwipeSignals,
  INFO_OPENED_MIN_MS,
  SHOP_INFO_OPENED_MIN_MS,
} from '../feedSignals';

function fakeNow(start = 1_000) {
  let t = start;
  return { now: () => t, tick: (ms: number) => void (t += ms) };
}

describe('CardAttention, Даром: второй экран внутри карточки', () => {
  it('случайный тап (открыла и закрыла за 200 мс) не засчитывается', () => {
    const c = fakeNow();
    const a = new CardAttention(1, false, {}, c.now);
    a.setInfoOpen(true);
    c.tick(200);
    a.setInfoOpen(false);
    c.tick(3_000);
    expect(a.snapshot().infoOpened).toBe(false);
  });

  it(`описание открыто ${INFO_OPENED_MIN_MS} мс — засчитано, и так и остаётся после закрытия`, () => {
    const c = fakeNow();
    const a = new CardAttention(1, false, {}, c.now);
    a.setInfoOpen(true);
    c.tick(INFO_OPENED_MIN_MS - 1);
    expect(a.snapshot().infoOpened).toBe(false);
    c.tick(1);
    expect(a.snapshot().infoOpened).toBe(true);
    a.setInfoOpen(false);
    c.tick(10_000);
    expect(a.snapshot().infoOpened).toBe(true);
  });

  it('два коротких открытия складываются: 250 + 250 мс это уже прочитала', () => {
    const c = fakeNow();
    const a = new CardAttention(1, false, {}, c.now);
    a.setInfoOpen(true);
    c.tick(250);
    a.setInfoOpen(false);
    c.tick(1_000);
    a.setInfoOpen(true);
    c.tick(250);
    expect(a.snapshot().infoOpened).toBe(true);
  });

  it('пауза деки (фон, шторка поверх) не копит время описания', () => {
    const c = fakeNow();
    const a = new CardAttention(1, false, {}, c.now);
    a.setInfoOpen(true);
    c.tick(100);
    a.setPaused(true); // телефон отложили с открытым описанием
    c.tick(60_000);
    a.setPaused(false);
    c.tick(100);
    expect(a.snapshot().infoOpened).toBe(false);
  });

  it('повторные открытия идемпотентны: время не двоится', () => {
    const c = fakeNow();
    const a = new CardAttention(1, false, {}, c.now);
    a.setInfoOpen(true);
    c.tick(150);
    a.setInfoOpen(true);
    c.tick(150);
    a.setInfoOpen(true);
    expect(a.snapshot().infoOpened).toBe(false); // 300 < 400
  });

  it('dwell, кадры и зум копятся независимо от описания', () => {
    const c = fakeNow();
    const a = new CardAttention(7, false, {}, c.now);
    c.tick(1_500);
    a.notePhoto();
    a.notePhoto();
    a.noteZoom();
    a.noteZoom();
    a.setPaused(true);
    c.tick(5_000);
    expect(a.snapshot()).toEqual({ dwellMs: 1_500, photoViews: 2, zoomed: true, infoOpened: false });
    expect(a.id).toBe(7);
  });

  it('карточка, ставшая верхней под оверлеем, не начинает счёт', () => {
    const c = fakeNow();
    const a = new CardAttention(1, true, {}, c.now);
    a.setInfoOpen(true); // a11y-действие под паузой
    c.tick(2_000);
    expect(a.snapshot()).toMatchObject({ dwellMs: 0, infoOpened: false });
  });
});

describe('CardAttention, Shop: описание — отдельный экран товара', () => {
  const shop = { infoFollowsPause: false, infoMinMs: SHOP_INFO_OPENED_MIN_MS };

  it('ушла на экран товара на 3 с и вернулась: засчитано, хотя дека всё это время на паузе', () => {
    const c = fakeNow();
    const a = new CardAttention(1, false, shop, c.now);
    c.tick(800);
    a.setInfoOpen(true); // тап по инфо-полосе
    a.setPaused(true); // экран товара закрыл ленту
    c.tick(3_000);
    a.setPaused(false);
    a.setInfoOpen(false); // фокус вернулся
    c.tick(600);
    expect(a.snapshot()).toEqual({ dwellMs: 1_400, photoViews: 0, zoomed: false, infoOpened: true });
  });

  it('пуш и сразу назад (700 мс) — не прочитала', () => {
    const c = fakeNow();
    const a = new CardAttention(1, false, shop, c.now);
    a.setInfoOpen(true);
    a.setPaused(true);
    c.tick(700);
    a.setPaused(false);
    a.setInfoOpen(false);
    expect(a.snapshot().infoOpened).toBe(false);
  });
});

describe('freeSwipeSignals — довесок свайпа Даром', () => {
  it('info_opened едет в теле рядом с dwell/кадрами/зумом, клэмпы контракта на месте', () => {
    const s = freeSwipeSignals({
      interactionId: 'abcdefgh-1',
      collected: { dwellMs: 9_999_999, photoViews: 50, zoomed: true, infoOpened: true },
      position: 4,
      sessionSeq: 9,
    });
    expect(s).toEqual({
      interaction_id: 'abcdefgh-1',
      dwell_ms: 120_000,
      photo_views: 20,
      zoomed: true,
      info_opened: true,
      position: 4,
      session_seq: 9,
    });
  });

  it('потерянная запись карточки — все поля внимания null, не правдоподобный ноль', () => {
    const s = freeSwipeSignals({
      interactionId: 'abcdefgh-2',
      collected: null,
      position: undefined,
      sessionSeq: 1,
    });
    expect(s).toMatchObject({
      dwell_ms: null,
      photo_views: null,
      zoomed: null,
      info_opened: null,
      position: null,
    });
  });
});

describe('проводка в колодах (исходник: RN-компоненты этот jest не рендерит)', () => {
  const read = (...p: string[]) => readFileSync(join(__dirname, '..', '..', ...p), 'utf8');
  const free = read('components', 'feed', 'SwipeDeck.tsx');
  const shop = read('components', 'shop', 'ShopSwipeDeck.tsx');
  const feedScreen = read('screens', 'feed', 'FeedScreen.tsx');

  it('Даром: второй экран карточки отдаёт в запись факт открытия и закрытия', () => {
    expect(free).toMatch(/onSignal\?\.\(infoOpen \? 'info_open' : 'info_close'\)/);
    expect(free).toMatch(/rec\.setInfoOpen\(kind === 'info_open'\)/);
    // Решение несёт снимок записи ТОЙ ЖЕ карточки.
    expect(free).toMatch(/rec && rec\.id === item\.id \? rec\.snapshot\(\) : null/);
  });

  it('Shop: тап, уводящий на экран товара, отмечает описание до навигации', () => {
    expect(shop).toMatch(/rec\.setInfoOpen\(true\);\s*onPress\?\.\(product\)/);
    expect(shop).toMatch(/onPress=\{onCardPress\}/);
    expect(shop).toMatch(/infoFollowsPause: false/);
  });

  it('FeedScreen шлёт довесок через freeSwipeSignals (в нём info_opened)', () => {
    expect(feedScreen).toMatch(/freeSwipeSignals\(\{/);
  });
});
