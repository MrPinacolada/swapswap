/**
 * D-125: гейт показа полноэкранного анонса образа дня.
 *
 * Условия собраны в одной чистой функции ровно потому, что цена ошибки несимметрична: лишний
 * показ раздражает одного человека один раз, пропущенный — сжигает единственную за жизнь аккаунта
 * возможность рассказать про фичу. Здесь заперто каждое из них по отдельности.
 */
import { shouldShowDailyLookPromo } from '../dailyLookPromo';
import type { PromoGate } from '../dailyLookPromo';

const OK: PromoGate = {
  due: true,
  wardrobeEnabled: true,
  foreground: true,
  rewardMomentThisSession: false,
  otherFullScreenBusy: false,
  presented: false,
  uninvitedGapPassed: true,
};

describe('shouldShowDailyLookPromo', () => {
  it('при всех сошедшихся условиях показывает', () => {
    expect(shouldShowDailyLookPromo(OK)).toBe(true);
  });

  it('верит серверу: не положен — не показываем', () => {
    expect(shouldShowDailyLookPromo({ ...OK, due: false })).toBe(false);
  });

  it('гардероб выключен в бандле — кнопка вела бы в никуда', () => {
    expect(shouldShowDailyLookPromo({ ...OK, wardrobeEnabled: false })).toBe(false);
  });

  it('приложение в фоне — показ и хаптика уехали бы в чёрный экран', () => {
    expect(shouldShowDailyLookPromo({ ...OK, foreground: false })).toBe(false);
  });

  it('в этом запуске уже была награда — реклама сразу за призом', () => {
    expect(shouldShowDailyLookPromo({ ...OK, rewardMomentThisSession: true })).toBe(false);
  });

  it('место полноэкранного занято или вот-вот будет — стопка модалок', () => {
    expect(shouldShowDailyLookPromo({ ...OK, otherFullScreenBusy: true })).toBe(false);
  });

  it('уже показывали в этом запуске — второй раз не поднимаем', () => {
    expect(shouldShowDailyLookPromo({ ...OK, presented: true })).toBe(false);
  });

  it('часа с прошлого непрошеного экрана не прошло (owner 2026-08-27)', () => {
    // Подряд эти два экрана получает ровно тот, на ком анонс сработал: увидел, добавил вещей,
    // вернулся на ленту — и тут же образ дня.
    expect(shouldShowDailyLookPromo({ ...OK, uninvitedGapPassed: false })).toBe(false);
  });
});
