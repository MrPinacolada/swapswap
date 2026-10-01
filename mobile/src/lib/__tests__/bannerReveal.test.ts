/**
 * D-172: плашки над лентой въезжают после ~10 с листания (owner 2026-10-01).
 *
 * Регрессия здесь тихая: плашка, вернувшаяся на первый кадр, ничего не роняет и ни один тест
 * экрана её не заметит, а плашка, не въехавшая никогда, молча отрезает человека от уведомлений
 * и обновлений. Поэтому под замком обе стороны: и задержка, и то, что въезд всё-таки случается.
 */
import {
  advance,
  bannerRank,
  dueStage,
  initialClock,
  nextCheckMs,
  NEW_SESSION_AFTER_MS,
  noteBackground,
  noteForeground,
  noteSwipe,
  noteTouch,
  REVEAL_AFTER_SWIPE_MS,
  REVEAL_NO_SWIPE_MS,
  REVEAL_STEP_MS,
  type RevealClock,
  setCounting,
  SETTLE_MS,
} from '../bannerReveal';

const T0 = 1_000_000;
const onFeed = (): RevealClock => setCounting(initialClock(), true, T0);

describe('часы', () => {
  it('первая плашка через 10 с после первого свайпа, вторая ещё через 10', () => {
    const c = noteSwipe(onFeed(), T0);
    expect(dueStage(c, T0 + REVEAL_AFTER_SWIPE_MS - 1)).toBe(0);
    expect(dueStage(c, T0 + REVEAL_AFTER_SWIPE_MS)).toBe(1);
    expect(dueStage(c, T0 + REVEAL_AFTER_SWIPE_MS + REVEAL_STEP_MS)).toBe(2);
  });

  it('без свайпов — через 20 с ленты: читающая карточку тоже должна увидеть плашку', () => {
    const c = onFeed();
    expect(dueStage(c, T0 + REVEAL_NO_SWIPE_MS - 1)).toBe(0);
    expect(dueStage(c, T0 + REVEAL_NO_SWIPE_MS)).toBe(1);
  });

  it('поздний первый свайп не отодвигает плашку дальше 20 с ленты', () => {
    const c = noteSwipe(onFeed(), T0 + 15_000);
    expect(dueStage(c, T0 + REVEAL_NO_SWIPE_MS)).toBe(1);
  });

  it('время вне ленты и в фоне не считается', () => {
    let c = noteSwipe(onFeed(), T0);
    c = setCounting(c, false, T0 + 4_000); // ушла в профиль на минуту
    expect(dueStage(c, T0 + 64_000)).toBe(0);
    c = setCounting(c, true, T0 + 64_000);
    expect(dueStage(c, T0 + 64_000 + 5_999)).toBe(0);
    expect(dueStage(c, T0 + 64_000 + 6_000)).toBe(1);
  });

  it('одни часы на обе ленты: смена ленты счёт не обнуляет', () => {
    let c = noteSwipe(onFeed(), T0);
    c = setCounting(c, false, T0 + 7_000); // Shop ушла из фокуса…
    c = setCounting(c, true, T0 + 7_000); // …Даром вошла
    expect(dueStage(c, T0 + REVEAL_AFTER_SWIPE_MS)).toBe(1);
  });
});

describe('въезд только в покое', () => {
  it('сразу после свайпа ждёт SETTLE_MS', () => {
    let c = noteSwipe(onFeed(), T0);
    c = noteSwipe(c, T0 + REVEAL_AFTER_SWIPE_MS); // свайп ровно в момент «пора»
    expect(advance(c, T0 + REVEAL_AFTER_SWIPE_MS + 10).stage).toBe(0);
    expect(nextCheckMs(c, T0 + REVEAL_AFTER_SWIPE_MS + 10)).toBe(SETTLE_MS - 10);
    expect(advance(c, T0 + REVEAL_AFTER_SWIPE_MS + SETTLE_MS).stage).toBe(1);
  });

  it('палец на карточке — не въезжает; отпустила — ждёт конца выброса', () => {
    let c = noteTouch(noteSwipe(onFeed(), T0), true, T0 + 29_000);
    expect(advance(c, T0 + 30_000).stage).toBe(0);
    expect(nextCheckMs(c, T0 + 30_000)).toBeNull();
    c = noteTouch(c, false, T0 + 30_000);
    expect(advance(c, T0 + 30_000).stage).toBe(0);
    expect(advance(c, T0 + 30_000 + SETTLE_MS).stage).toBe(1);
  });

  it('по одной плашке за шаг, даже если обе уже дозрели', () => {
    let c = noteSwipe(onFeed(), T0);
    c = advance(c, T0 + 60_000);
    expect(c.stage).toBe(1);
    expect(nextCheckMs(c, T0 + 60_000)).toBe(0);
    expect(advance(c, T0 + 60_000).stage).toBe(2);
  });

  it('nextCheckMs ведёт ровно к следующему порогу, а стоящие часы не будят', () => {
    const c = noteSwipe(onFeed(), T0);
    expect(nextCheckMs(c, T0 + 3_000)).toBe(REVEAL_AFTER_SWIPE_MS - 3_000);
    expect(nextCheckMs(setCounting(c, false, T0 + 3_000), T0 + 3_000)).toBeNull();
  });
});

describe('потолок: стадия не убегает вперёд пустой', () => {
  it('нечего показывать — не раскрывает и не будит', () => {
    const c = noteSwipe(onFeed(), T0);
    expect(advance(c, T0 + 60_000, 0).stage).toBe(0);
    expect(nextCheckMs(c, T0 + 60_000, 0)).toBeNull();
  });

  it('плашка, пришедшая позже, въезжает в ближайшую паузу', () => {
    let c = advance(noteSwipe(onFeed(), T0), T0 + 60_000, 1);
    expect(c.stage).toBe(1);
    expect(advance(c, T0 + 60_000, 1).stage).toBe(1); // второй пока нечего показывать
    c = noteTouch(c, false, T0 + 70_000); // проверка версии ответила, а палец только что ушёл
    expect(advance(c, T0 + 70_000, 2).stage).toBe(1);
    expect(advance(c, T0 + 70_000 + SETTLE_MS, 2).stage).toBe(2);
  });
});

describe('сессия', () => {
  it('въехавшая плашка переживает короткий уход в фон', () => {
    let c = advance(noteSwipe(onFeed(), T0), T0 + REVEAL_AFTER_SWIPE_MS);
    c = noteBackground(c, T0 + 20_000);
    c = noteForeground(c, T0 + 20_000 + 60_000);
    expect(c.stage).toBe(1);
  });

  it('после 30 минут в фоне — новая сессия: снова отсчёт', () => {
    let c = advance(noteSwipe(onFeed(), T0), T0 + REVEAL_AFTER_SWIPE_MS);
    c = noteBackground(c, T0 + 20_000);
    c = noteForeground(c, T0 + 20_000 + NEW_SESSION_AFTER_MS);
    expect(c.stage).toBe(0);
    expect(c.firstSwipeAtMs).toBeNull();
  });
});

describe('очередь плашек', () => {
  it('уведомления первыми, обновление вторым', () => {
    const both = { push: true, update: true };
    expect(bannerRank('push', both)).toBe(1);
    expect(bannerRank('update', both)).toBe(2);
  });

  it('одна плашка — всегда первая', () => {
    expect(bannerRank('update', { push: false, update: true })).toBe(1);
    expect(bannerRank('push', { push: true, update: false })).toBe(1);
  });

  it('нечего показывать — ранга нет', () => {
    expect(bannerRank('update', { push: true, update: false })).toBe(0);
  });
});
