import { bandLabel, conditionLabel, weatherLine } from '../weather';

describe('состояние погоды по-русски', () => {
  it('переводит коды провайдера', () => {
    expect(conditionLabel('Clear')).toBe('ясно');
    expect(conditionLabel('rain')).toBe('дождь');
    expect(conditionLabel('THUNDERSTORM')).toBe('гроза');
  });

  it('незнакомый код даёт пустоту, а не английское слово', () => {
    // Провайдер вправе завести новую группу. В этот день человек не должен увидеть «clouds»
    // посреди русского интерфейса — вызывающий просто не напечатает состояние.
    expect(conditionLabel('freezing_rain_of_frogs')).toBe('');
    expect(conditionLabel(null)).toBe('');
    expect(conditionLabel(undefined)).toBe('');
  });
});

describe('строка погоды', () => {
  it('печатает ОЩУЩАЕМУЮ температуру со знаком', () => {
    expect(weatherLine(18.4, 'clear')).toBe('+18° · ясно');
    expect(weatherLine(-7.6, 'snow')).toBe('-8° · снег');
    expect(weatherLine(0.2, 'clouds')).toBe('0° · облачно');
  });

  it('без известного состояния остаётся одна температура', () => {
    expect(weatherLine(12, 'нечто')).toBe('+12°');
  });
});

describe('полоса уместности образа', () => {
  it('записывает закрытую полосу диапазоном', () => {
    expect(bandLabel({ min_c: 4, max_c: 20 })).toBe('+4°…+20°');
  });

  it('открытые границы читаются словом, а не пустым краем', () => {
    // «от +4» и «до +20» — разные утверждения, и оба честные. Диапазон с пропущенным краем
    // («…+20») выглядел бы как обрезанный текст.
    expect(bandLabel({ min_c: 4, max_c: null })).toBe('от +4°');
    expect(bandLabel({ min_c: null, max_c: 20 })).toBe('до +20°');
  });

  it('минус несёт свой знак', () => {
    expect(bandLabel({ min_c: null, max_c: -5 })).toBe('до -5°');
  });
});
