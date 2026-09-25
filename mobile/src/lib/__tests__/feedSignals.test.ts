/** Волна 1 сигналов ленты: границы контракта и механика dwell-часов/позиций/сессии.
 * Чистый TS (jest проекта не рендерит RN) — часы получают инжектированное `now`. */
import {
  clampSignal,
  deckDwellPaused,
  DWELL_MS_MAX,
  DwellClock,
  newInteractionId,
  nextFeedSessionSeq,
  PHOTO_VIEWS_MAX,
  POSITION_MAX,
  recordPagePositions,
  resetFeedSessionSeq,
  SESSION_SEQ_MAX,
} from '../feedSignals';

/** Управляемые часы: тест сам двигает время — никакой зависимости от стенных часов. */
function fakeNow(): { now: () => number; advance: (ms: number) => void; set: (t: number) => void } {
  let t = 1_000_000;
  return {
    now: () => t,
    advance: (ms) => {
      t += ms;
    },
    set: (next) => {
      t = next;
    },
  };
}

describe('DwellClock — паузы §4.2', () => {
  it('копит время только пока не на паузе', () => {
    const clock = fakeNow();
    const dwell = new DwellClock(false, clock.now);
    clock.advance(1_000);
    dwell.setPaused(true); // фон приложения / оверлей поверх колоды
    clock.advance(60_000); // «висела в фоне минуту» — НЕ время карточки
    dwell.setPaused(false);
    clock.advance(500);
    expect(dwell.elapsedMs()).toBe(1_500);
  });

  it('рождённые под паузой часы не идут, пока паузу не сняли', () => {
    // Смена карточки под tg-нуджем/оверлеем: счёт не должен начаться до снятия паузы.
    const clock = fakeNow();
    const dwell = new DwellClock(true, clock.now);
    clock.advance(10_000);
    expect(dwell.elapsedMs()).toBe(0);
    dwell.setPaused(false);
    clock.advance(700);
    expect(dwell.elapsedMs()).toBe(700);
  });

  it('повторная пауза/возобновление идемпотентны — время не двоится и не теряется', () => {
    const clock = fakeNow();
    const dwell = new DwellClock(false, clock.now);
    clock.advance(300);
    dwell.setPaused(true);
    dwell.setPaused(true); // второй сигнал паузы (AppState + фокус могут прийти оба)
    clock.advance(5_000);
    dwell.setPaused(false);
    dwell.setPaused(false);
    clock.advance(200);
    expect(dwell.elapsedMs()).toBe(500);
  });

  it('«зависла на 40 минут» упирается в клэмп контракта', () => {
    const clock = fakeNow();
    const dwell = new DwellClock(false, clock.now);
    clock.advance(40 * 60_000);
    expect(dwell.elapsedMs()).toBe(DWELL_MS_MAX);
  });

  it('скачок часов назад не даёт отрицательного времени', () => {
    const clock = fakeNow();
    const dwell = new DwellClock(false, clock.now);
    clock.set(999_000); // NTP-коррекция назад
    expect(dwell.elapsedMs()).toBe(0);
    dwell.setPaused(true); // и зафиксированный кусок тоже не уходит в минус
    expect(dwell.elapsedMs()).toBe(0);
  });
});

describe('clampSignal — границы контракта §4.1/§12.1', () => {
  it('клэмпит сверху и снизу, округляя до целого', () => {
    expect(clampSignal(150_000, DWELL_MS_MAX)).toBe(DWELL_MS_MAX);
    expect(clampSignal(-5, PHOTO_VIEWS_MAX)).toBe(0);
    expect(clampSignal(7.6, PHOTO_VIEWS_MAX)).toBe(8);
    expect(clampSignal(21, PHOTO_VIEWS_MAX)).toBe(20);
    expect(clampSignal(40_000, POSITION_MAX)).toBe(POSITION_MAX);
    expect(clampSignal(3, SESSION_SEQ_MAX)).toBe(3);
  });

  it('не-число → null: честное «не знаем», а не правдоподобный мусор', () => {
    expect(clampSignal(NaN, POSITION_MAX)).toBeNull();
    expect(clampSignal(Infinity, DWELL_MS_MAX)).toBeNull();
  });
});

describe('recordPagePositions — §12.1 (карта в момент фетча, НЕ арифметика по курсору)', () => {
  it('индексы считаются внутри СВОЕЙ страницы, вторая страница снова с нуля', () => {
    const map = new Map<number, number>();
    recordPagePositions(map, [{ id: 101 }, { id: 102 }, { id: 103 }]);
    recordPagePositions(map, [{ id: 201 }, { id: 202 }]);
    expect(map.get(101)).toBe(0);
    expect(map.get(103)).toBe(2);
    expect(map.get(201)).toBe(0); // не 3: позиция — про страницу, не про деку
    expect(map.get(202)).toBe(1);
  });

  it('дубль id между страницами сохраняет ПЕРВУЮ позицию (она была на экране)', () => {
    const map = new Map<number, number>();
    recordPagePositions(map, [{ id: 7 }]);
    recordPagePositions(map, [{ id: 9 }, { id: 7 }]);
    expect(map.get(7)).toBe(0);
  });
});

describe('session_seq — сквозной счётчик карточек эпизода D-60', () => {
  beforeEach(() => resetFeedSessionSeq());

  it('растёт на каждый свайп и сбрасывается на границе эпизода', () => {
    expect(nextFeedSessionSeq()).toBe(1);
    expect(nextFeedSessionSeq()).toBe(2);
    resetFeedSessionSeq(); // уход в фон → новый foreground (telemetry дёргает это сам)
    expect(nextFeedSessionSeq()).toBe(1);
  });

  it('упирается в потолок SMALLINT, а не переполняется', () => {
    for (let i = 0; i < SESSION_SEQ_MAX + 5; i++) nextFeedSessionSeq();
    expect(nextFeedSessionSeq()).toBe(SESSION_SEQ_MAX);
  });
});

describe('interaction_id', () => {
  it('uuid v4 в границах 8..64 и уникален между свайпами', () => {
    const a = newInteractionId();
    const b = newInteractionId();
    expect(a).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(a.length).toBeGreaterThanOrEqual(8);
    expect(a.length).toBeLessThanOrEqual(64);
    expect(a).not.toBe(b);
  });
});

describe('I1: корешок «Хочу забрать» не останавливает часы следующей карточки', () => {
  it('в паузы деки входят только внешние паузы и tg-нудж', () => {
    expect(deckDwellPaused({ external: false, tgNudge: false })).toBe(false);
    expect(deckDwellPaused({ external: true, tgNudge: false })).toBe(true);
    expect(deckDwellPaused({ external: false, tgNudge: true })).toBe(true);
  });

  it('правый свайп → корешок висит → скип следующей через 1,5 с даёт 1,5 с, а не ноль', () => {
    // Сценарий деки: после правого свайпа наверх выходит карточка B, её часы рождаются в том
    // состоянии паузы, которое считает `deckDwellPaused`. Корешок в этот момент на экране,
    // но фото B человек видит и смахивает её влево через 1,5 с.
    const clock = fakeNow();
    const paused = deckDwellPaused({ external: false, tgNudge: false }); // корешок не аргумент
    const cardB = new DwellClock(paused, clock.now);
    clock.advance(1_500);
    expect(cardB.elapsedMs()).toBe(1_500);
  });

  it('tg-нудж по-прежнему останавливает: карточку под ним не видно', () => {
    const clock = fakeNow();
    const dwell = new DwellClock(false, clock.now);
    clock.advance(800);
    dwell.setPaused(deckDwellPaused({ external: false, tgNudge: true }));
    clock.advance(30_000);
    dwell.setPaused(deckDwellPaused({ external: false, tgNudge: false }));
    clock.advance(200);
    expect(dwell.elapsedMs()).toBe(1_000);
  });
});
