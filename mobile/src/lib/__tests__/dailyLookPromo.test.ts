/**
 * D-125: гейт показа полноэкранного анонса образа дня.
 *
 * Условия собраны в одной чистой функции ровно потому, что цена ошибки несимметрична: лишний
 * показ раздражает одного человека один раз, пропущенный — сжигает единственную за жизнь аккаунта
 * возможность рассказать про фичу. Здесь заперто каждое из них по отдельности.
 */
import { promoWaitsForFullScreen, shouldShowDailyLookPromo } from '../dailyLookPromo';
import type { PromoGate } from '../dailyLookPromo';

const OK: PromoGate = {
  due: true,
  wardrobeEnabled: true,
  foreground: true,
  rewardMomentThisSession: false,
  otherFullScreenBusy: false,
  presented: false,
  uninvitedGapPassed: true,
  feedFocused: true,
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

  it('лента не на экране — анонс не ложится поверх чужого потока (owner 2026-08-27)', () => {
    // Лента смонтирована всегда (табы её не отцепляют), поэтому «где человек» — это фокус. Без
    // этого условия анонс всплывал бы поверх чата сделки или наполовину заполненной формы отдачи,
    // а его кнопка уводила бы оттуда, теряя недописанное.
    expect(shouldShowDailyLookPromo({ ...OK, feedFocused: false })).toBe(false);
  });
});

describe('promoWaitsForFullScreen', () => {
  it('мешает только занятое место — ждём, когда освободится', () => {
    expect(promoWaitsForFullScreen({ ...OK, otherFullScreenBusy: true })).toBe(true);
  });

  it('всё сошлось и место свободно — ждать нечего, показываем сейчас', () => {
    expect(promoWaitsForFullScreen(OK)).toBe(false);
  });

  it('не положен — ждать бессмысленно, даже если место занято', () => {
    // Иначе подписку на четыре чужих стора получала бы вся база на каждом фокусе ленты.
    expect(promoWaitsForFullScreen({ ...OK, due: false, otherFullScreenBusy: true })).toBe(false);
  });

  it('человек ушёл с ленты — ждать освобождения тоже незачем', () => {
    expect(
      promoWaitsForFullScreen({ ...OK, feedFocused: false, otherFullScreenBusy: true }),
    ).toBe(false);
  });

  it('уже показывали — второго раза не будет ни при каком месте', () => {
    expect(promoWaitsForFullScreen({ ...OK, presented: true, otherFullScreenBusy: true })).toBe(
      false,
    );
  });
});
