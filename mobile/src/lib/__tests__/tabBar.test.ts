/**
 * Аналитика v2, волна 1: `upload_start` — только реальное открытие формы выкладки вещи в Даром.
 * Плавающий бар в узком окне слал его на каждое «добавить вещь в шкаф» (`tabPress` пятого слота
 * в лице гардероба), и вход в публикацию в отчёте рос сам по себе.
 */
import { uploadStartOnPress } from '../tabBar';

describe('uploadStartOnPress', () => {
  it('лицо «Отдать», форма не на экране — вход в публикацию', () => {
    expect(uploadStartOnPress('give', false)).toBe(true);
  });

  it('лицо «в шкаф» (таб гардероба) — не уходит: нажатие ведёт в шторку гардероба', () => {
    expect(uploadStartOnPress('wardrobe', false)).toBe(false);
    expect(uploadStartOnPress('wardrobe', true)).toBe(false);
  });

  it('форма уже открыта — повторное нажатие ничего не открывает и не считается', () => {
    expect(uploadStartOnPress('give', true)).toBe(false);
  });
});
