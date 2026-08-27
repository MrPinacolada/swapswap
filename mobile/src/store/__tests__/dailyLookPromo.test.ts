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
// Ожидание освободившегося места: тест сам решает, когда «сосед закрылся», — подписку подменяем
// на захват колбэка. Настоящая подписка на четыре стора заперта в `fullScreen.test.ts`.
let freeCb: (() => void) | null = null;
const unsubscribeSlot = jest.fn();
jest.mock('../fullScreen', () => ({
  fullScreenBusy: () => busy,
  onFullScreenFree: (cb: () => void) => {
    freeCb = cb;
    return unsubscribeSlot;
  },
}));

let rewardShown = false;
jest.mock('../../lib/momentSession', () => ({ rewardMomentShown: () => rewardShown }));

const markUninvited = jest.fn();
let gapPassed = true;
jest.mock('../../lib/uninvitedGap', () => ({
  markUninvitedShown: markUninvited,
  uninvitedGapPassed: () => gapPassed,
}));

import { setFeedFocused, useDailyLookPromo } from '../dailyLookPromo';

/** Дать отработать промисам, запущенным без await (переигровка по освободившемуся месту). */
const flush = () => new Promise((r) => setTimeout(r, 0));

beforeEach(() => {
  jest.clearAllMocks();
  due = true;
  busy = false;
  rewardShown = false;
  gapPassed = true;
  freeCb = null;
  setFeedFocused(true); // человек стоит на ленте — обычное состояние для всех сценариев ниже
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

  it('пока ходили в сеть, человек ушёл с ленты — не всплываем поверх чужого экрана', async () => {
    // Регрессия на находку гейта 27.08: фокус проверялся только в эффекте-поводе, а между поводом
    // и показом стоит запрос. Тап по табу успевает увести человека куда угодно, и анонс ложился
    // поверх формы отдачи или чата сделки, сжигая при этом единственную за жизнь отметку.
    refresh.mockImplementationOnce(() => {
      setFeedFocused(false);
      return Promise.resolve();
    });
    await useDailyLookPromo.getState().check(true);
    expect(useDailyLookPromo.getState().visible).toBe(false);
    expect(useDailyLookPromo.getState().presented).toBe(false); // возможность НЕ сгорела
  });

  it('человека нет на ленте — даже не начинаем', async () => {
    setFeedFocused(false);
    await useDailyLookPromo.getState().check(true);
    expect(refresh).not.toHaveBeenCalled();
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

describe('переигровка по освободившемуся месту', () => {
  it('место было занято, сосед закрылся — спрашиваем заново и показываем', async () => {
    // На холодном старте лента в одном коммите запускает три параллельных запроса, и порядок
    // ответов не определён. Без переигровки разовый показ проигрывал эту гонку и молчал до
    // следующего переключения таба — а мог и не дождаться его вовсе.
    busy = true;
    await useDailyLookPromo.getState().check(true);
    expect(useDailyLookPromo.getState().visible).toBe(false);
    expect(freeCb).not.toBeNull();

    busy = false;
    freeCb?.();
    await flush();
    expect(useDailyLookPromo.getState().visible).toBe(true);
  });

  it('отказ НЕ по занятости — на освобождение не подписываемся', async () => {
    due = false;
    busy = true;
    await useDailyLookPromo.getState().check(true);
    expect(freeCb).toBeNull();
  });

  it('показ состоялся — ожидание снимается, подписка не висит', async () => {
    busy = true;
    await useDailyLookPromo.getState().check(true);
    busy = false;
    await useDailyLookPromo.getState().check(true);
    expect(useDailyLookPromo.getState().visible).toBe(true);
    expect(unsubscribeSlot).toHaveBeenCalled();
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
