/**
 * Пауза между непрошеными полноэкранными (owner 2026-08-27: «надо чтобы между ними хотя бы час
 * был, а не подряд»).
 *
 * Правило владельца, а не эвристика, поэтому заперто тестом: тихо съехавший на минуту порог никак
 * себя не проявит, а человек получит два полноэкранных экрана подряд — ровно то, чего просили не
 * делать.
 */
import {
  UNINVITED_GAP_MS,
  markUninvitedShown,
  resetUninvitedGapForTests,
  uninvitedGapPassed,
} from '../uninvitedGap';

const T0 = 1_700_000_000_000;
let now = T0;

beforeEach(() => {
  now = T0;
  jest.spyOn(Date, 'now').mockImplementation(() => now);
  resetUninvitedGapForTests();
});

afterEach(() => jest.restoreAllMocks());

describe('uninvitedGapPassed', () => {
  it('первый непрошеный за запуск проходит всегда', () => {
    expect(uninvitedGapPassed()).toBe(true);
  });

  it('сразу после показа — не проходит', () => {
    markUninvitedShown();
    expect(uninvitedGapPassed()).toBe(false);
  });

  it('за минуту до часа — всё ещё не проходит', () => {
    markUninvitedShown();
    now += UNINVITED_GAP_MS - 60_000;
    expect(uninvitedGapPassed()).toBe(false);
  });

  it('ровно час — проходит', () => {
    markUninvitedShown();
    now += UNINVITED_GAP_MS;
    expect(uninvitedGapPassed()).toBe(true);
  });

  it('час — это шестьдесят минут, а не что-нибудь другое', () => {
    expect(UNINVITED_GAP_MS).toBe(60 * 60 * 1000);
  });

  it('отсчёт ведётся от ПОСЛЕДНЕГО показа, а не от первого', () => {
    markUninvitedShown();
    now += UNINVITED_GAP_MS;
    markUninvitedShown(); // второй экран всё-таки показали
    now += UNINVITED_GAP_MS - 1;
    expect(uninvitedGapPassed()).toBe(false);
  });
});
