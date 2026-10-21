/**
 * Волна 3, 4.4: строки «Что учитываю в образах». «Не хочу» честно делится на то, что узнаётся по
 * признаку вещи, и то, что только по словам в названии; «Под тебя» склоняет число вещей.
 */
import { avoidLine, fitLine } from '../styleExplain';

describe('avoidLine', () => {
  it('уверенное — списком, по названию — с оговоркой', () => {
    expect(
      avoidLine([
        { key: 'mini', label: 'Мини', detect: 'attr' },
        { key: 'print', label: 'Принты', detect: 'attr' },
        { key: 'rhinestones', label: 'Стразы', detect: 'stem' },
      ]),
    ).toBe('Мини, принты. Стразы узнаю не всегда');
  });

  it('только по названию — оговорка с заглавной', () => {
    expect(avoidLine([{ key: 'fur', label: 'Мех', detect: 'stem' }])).toBe('Мех узнаю не всегда');
  });

  it('пусто — пустая строка (экран такую строку не показывает)', () => {
    expect(avoidLine([])).toBe('');
  });
});

describe('fitLine', () => {
  it('склоняет вещи и называет фигуру', () => {
    expect(fitLine({ own_items: 9, size: '44', has_photo: true })).toBe('9 вещей, размер 44, твоё фото');
    expect(fitLine({ own_items: 1, size: null, has_photo: false })).toBe('1 вещь, готовая фигура');
    expect(fitLine({ own_items: 3, size: '46', has_photo: false })).toBe('3 вещи, размер 46, готовая фигура');
    expect(fitLine({ own_items: 11, size: null, has_photo: true })).toBe('11 вещей, твоё фото');
  });
});
