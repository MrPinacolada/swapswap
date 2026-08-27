/**
 * D-125: стор полноэкранного анонса образа дня.
 *
 * Гейт условий заперт отдельно (`lib/__tests__/dailyLookPromo.test.ts`) — здесь про то, чего
 * чистая функция не покрывает: поход за свежим профилем, повторная проверка ПОСЛЕ него и момент,
 * в который уходит серверная отметка. Цена ошибки несимметрична: показ разовый на всю жизнь
 * аккаунта, второго не будет.
 *
 * Клиентского счётчика запусков здесь больше нет — «второй день пользования» считает сервер по
 * возрасту аккаунта (D-125, поправка 27.08), поэтому и перезагружать модуль на каждый сценарий
 * незачем.
 */
const markSeen = jest.fn();
const refresh = jest.fn(() => Promise.resolve());
let due = true;
jest.mock('../profile', () => ({
  useProfile: {
    getState: () => ({ dailyLookPromoDue: due, markDailyLookPromoSeen: markSeen, refresh }),
  },
}));

jest.mock('../../lib/wardrobe', () => ({ WARDROBE_ENABLED: true }));

let busy = false;
jest.mock('../fullScreen', () => ({ fullScreenBusy: () => busy }));

let rewardShown = false;
jest.mock('../../lib/momentSession', () => ({ rewardMomentShown: () => rewardShown }));

const markUninvited = jest.fn();
let gapPassed = true;
jest.mock('../../lib/uninvitedGap', () => ({
  markUninvitedShown: markUninvited,
  uninvitedGapPassed: () => gapPassed,
}));

import { useDailyLookPromo } from '../dailyLookPromo';

beforeEach(() => {
  jest.clearAllMocks();
  due = true;
  busy = false;
  rewardShown = false;
  gapPassed = true;
  useDailyLookPromo.setState({ visible: false, presented: false });
});

describe('useDailyLookPromo.check', () => {
  it('признак ложный — не показываем и в сеть не ходим', async () => {
    due = false;
    await useDailyLookPromo.getState().check(true);
    expect(useDailyLookPromo.getState().visible).toBe(false);
    expect(refresh).not.toHaveBeenCalled();
  });

  it('признак истинный — перечитывает профиль и показывает', async () => {
    await useDailyLookPromo.getState().check(true);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(useDailyLookPromo.getState().visible).toBe(true);
  });

  it('пока ходили в сеть, человек завёл вещь — не показываем', async () => {
    refresh.mockImplementationOnce(() => {
      due = false; // сервер ответил, что анонс больше не положен
      return Promise.resolve();
    });
    await useDailyLookPromo.getState().check(true);
    expect(useDailyLookPromo.getState().visible).toBe(false);
  });

  it('пока ходили в сеть, приехал чужой полноэкранный — не ложимся под него', async () => {
    refresh.mockImplementationOnce(() => {
      busy = true;
      return Promise.resolve();
    });
    await useDailyLookPromo.getState().check(true);
    expect(useDailyLookPromo.getState().visible).toBe(false);
  });

  it('часа с прошлого непрошеного экрана не прошло — молчим', async () => {
    gapPassed = false;
    await useDailyLookPromo.getState().check(true);
    expect(useDailyLookPromo.getState().visible).toBe(false);
    expect(refresh).not.toHaveBeenCalled();
  });

  it('в этом запуске уже показывали — второй раз не поднимаем', async () => {
    await useDailyLookPromo.getState().check(true);
    useDailyLookPromo.getState().dismiss();
    await useDailyLookPromo.getState().check(true);
    expect(useDailyLookPromo.getState().visible).toBe(false);
  });
});

describe('useDailyLookPromo.shown', () => {
  it('отметка и отсчёт часа уходят только когда экран на глазах', async () => {
    await useDailyLookPromo.getState().check(true);
    // Решили показать — но человек ещё ничего не видел.
    expect(markSeen).not.toHaveBeenCalled();
    expect(markUninvited).not.toHaveBeenCalled();

    useDailyLookPromo.getState().shown();
    expect(markSeen).toHaveBeenCalledTimes(1);
    expect(markUninvited).toHaveBeenCalledTimes(1);
  });
});
