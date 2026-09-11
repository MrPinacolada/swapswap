/**
 * Замок на выбор темы подписи в карточке ленты (owner 2026-09-10: белый текст пропадает на светлых
 * фото). Проверяем не «функция что-то вернула», а три вещи, от которых зависит читаемость:
 *
 *   1. КАЛИБРОВКА. Белый кадр обязан дать ~1, чёрный ~0, средне-серый — заметно НИЖЕ середины
 *      (0.216, а не 0.5): яркость считается в линейном пространстве, и если кто-то однажды уберёт
 *      sRGB→linear, серый уедет на 0.5 и порог начнёт срабатывать на половине ленты.
 *   2. ЧТО СМОТРИМ ИМЕННО НИЗ. На кадре «тёмный верх / светлый низ» полоса y ∈ [0.62, 1] обязана
 *      быть ярче полосы по всему кадру. Без этого функция вырождается в «средняя яркость фото»,
 *      а текст лежит внизу.
 *   3. И ИМЕННО СЛЕВА. `xTo` отрезает правый край полосы, где стоит пилюля «Подробнее» с
 *      собственным кольцом: тема заголовка решается по той области, где заголовок и лежит.
 *   4. БИТЫЙ ХЭШ НЕ ВАЛИТ КАРТОЧКУ. blurhash приходит с сервера (D-64) и в принципе может быть
 *      обрезан/пуст — здесь только null и никаких исключений посреди рендера ленты.
 *
 * Хэши для калибровки собираются прямо здесь, из спеки (base83), а не берутся «известными
 * строками»: у сплошного цвета все AC-коэффициенты нулевые, поэтому строка целиком предсказуема,
 * и тест заодно документирует формат.
 */

import { bandThemeFor, blurhashBandLuma, THEME_THRESHOLD } from '../bandLuma';

const B83 = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz#$%*+,-.:;=?@[]^_{|}~';

/** base83 фиксированной длины — обратная к декодеру в bandLuma.ts. */
const enc = (value: number, len: number): string => {
  let out = '';
  let rest = value;
  for (let i = 0; i < len; i++) {
    out = B83.charAt(rest % 83) + out;
    rest = Math.floor(rest / 83);
  }
  return out;
};

/** Сплошной цвет: 1×1 компонента (флаг '0'), maxAC не важен, DC = сам цвет. */
const solid = (rgb: number): string => `00${enc(rgb, 4)}`;

/**
 * Вертикальный градиент: 1×2 компоненты (флаг '9' → numX=1, numY=2), maxAC = (82+1)/166 = 0.5,
 * DC = серый, единственный AC = '00' → (0−9)/9 = −1 по всем каналам → −0.5 × cos(πy).
 * cos(πy) равен +1 наверху и −1 внизу, коэффициент отрицательный → верх тёмный, низ светлый.
 */
const DARK_TOP_BRIGHT_BOTTOM = `9${enc(82, 1)}${enc(0x808080, 4)}00`;

/**
 * Горизонтальный градиент: 2×1 компоненты (флаг '1' → numX=2, numY=1), maxAC = 0.5, DC = серый,
 * единственный AC = максимум по всем каналам (18 → (18−9)/9 = +1) → +0.5 × cos(πx).
 * cos(πx) равен +1 слева и −1 справа → левый край светлый, правый тёмный.
 */
const BRIGHT_LEFT_DARK_RIGHT = `1${enc(82, 1)}${enc(0x808080, 4)}${enc(18 * 361 + 18 * 19 + 18, 2)}`;

/**
 * Тот же вертикальный градиент, но ПОЛОГИЙ: AC = 6 → (6−9)/9 = −0.333 → signPow2 = −0.111 →
 * −0.056 × cos(πy). Яркость гуляет в пределах 0.216 ± 0.056, то есть НИКОГДА не упирается в 0 и 1.
 *
 * Нужен именно такой для проверок монотонности: у крутого градиента верх кадра уходит в минус и
 * прижимается клампом к нулю, поэтому две разные узкие полоски сверху дают одинаковый ноль —
 * монотонность на них не проверишь, хотя функция исправна.
 */
const GENTLE_DARK_TOP = `9${enc(82, 1)}${enc(0x808080, 4)}${enc(6 * 361 + 6 * 19 + 6, 2)}`;

describe('blurhashBandLuma — калибровка по сплошным цветам', () => {
  it('белый кадр → яркость ≈ 1', () => {
    expect(blurhashBandLuma(solid(0xffffff))).toBeCloseTo(1, 6);
  });

  it('чёрный кадр → яркость ≈ 0', () => {
    expect(blurhashBandLuma(solid(0x000000))).toBeCloseTo(0, 6);
  });

  it('средне-серый лежит между ними и НЕ равен 0.5 — счёт идёт в линейном пространстве', () => {
    const grey = blurhashBandLuma(solid(0x808080));
    expect(grey).not.toBeNull();
    expect(grey as number).toBeGreaterThan(0);
    expect(grey as number).toBeLessThan(1);
    // sRGB 128 → linear 0.2159. Именно поэтому порог светлой темы стоит на 0.55, а не «на глаз».
    expect(grey as number).toBeCloseTo(0.2159, 3);
  });

  it('серый с таким значением остаётся тёмной темой, белый — светлой', () => {
    expect(bandThemeFor(blurhashBandLuma(solid(0x808080)))).toBe('dark');
    expect(bandThemeFor(blurhashBandLuma(solid(0xffffff)))).toBe('light');
  });
});

describe('blurhashBandLuma — полоса, а не весь кадр', () => {
  it('низ кадра «тёмный верх / светлый низ» ярче, чем кадр целиком', () => {
    const band = blurhashBandLuma(DARK_TOP_BRIGHT_BOTTOM, 0.62);
    const whole = blurhashBandLuma(DARK_TOP_BRIGHT_BOTTOM, 0);
    expect(band).not.toBeNull();
    expect(whole).not.toBeNull();
    expect(band as number).toBeGreaterThan(whole as number);
  });

  it('чем ниже начало полосы, тем ярче — монотонно по yFrom', () => {
    const lumas = [0, 0.25, 0.5, 0.75, 0.9].map((y) => blurhashBandLuma(DARK_TOP_BRIGHT_BOTTOM, y));
    lumas.forEach((l) => expect(l).not.toBeNull());
    for (let i = 1; i < lumas.length; i++) {
      expect(lumas[i] as number).toBeGreaterThan(lumas[i - 1] as number);
    }
  });

  it('на реальном 4×3-хэше не разваливается: результат внутри [0, 1]', () => {
    // Пример из README blurhash — та же геометрия, что шлёт бэк (components_x=4, components_y=3).
    const real = blurhashBandLuma('LEHV6nWB2yk8pyo0adR*.7kCMdnj');
    expect(real).not.toBeNull();
    expect(real as number).toBeGreaterThanOrEqual(0);
    expect(real as number).toBeLessThanOrEqual(1);
  });

  it('сплошному цвету полоса безразлична', () => {
    expect(blurhashBandLuma(solid(0xffffff), 0)).toBeCloseTo(
      blurhashBandLuma(solid(0xffffff), 0.9) as number,
      6,
    );
  });
});

describe('blurhashBandLuma — xTo сужает выборку к тексту', () => {
  it('на кадре «светлый слева / тёмный справа» левые 70% ярче, чем вся ширина', () => {
    // Ровно тот случай, ради которого xTo появился: справа в полосе стоит пилюля со своим
    // кольцом, и её тёмный фон не должен утащить заголовок в белый текст.
    const left = blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, 0.7);
    const whole = blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, 1);
    expect(left).not.toBeNull();
    expect(whole).not.toBeNull();
    expect(left as number).toBeGreaterThan(whole as number);
  });

  it('чем уже левая доля, тем ярче — монотонно по xTo', () => {
    const lumas = [1, 0.85, 0.7, 0.5, 0.3].map((x) =>
      blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, x),
    );
    lumas.forEach((l) => expect(l).not.toBeNull());
    for (let i = 1; i < lumas.length; i++) {
      expect(lumas[i] as number).toBeGreaterThan(lumas[i - 1] as number);
    }
  });

  it('0.7 — значение по умолчанию, вызов без третьего аргумента даёт то же число', () => {
    expect(blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62)).toBeCloseTo(
      blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, 0.7) as number,
      12,
    );
  });

  it('сплошному цвету ширина выборки безразлична', () => {
    expect(blurhashBandLuma(solid(0xffffff), 0.62, 0.2)).toBeCloseTo(
      blurhashBandLuma(solid(0xffffff), 0.62, 1) as number,
      6,
    );
  });

  it('xFrom отрезает выборку СЛЕВА: правая доля темнее левой', () => {
    // Ровно случай кадра 16: «светлая стена слева, чёрная рубашка справа». Пилюля стоит справа и
    // обязана мерить свой кусок, иначе получает ink-текст поверх чёрного.
    const left = blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, 0.7, 1, 0);
    const right = blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, 1, 1, 0.7);
    expect(left).not.toBeNull();
    expect(right).not.toBeNull();
    expect(right as number).toBeLessThan(left as number);
  });

  it('0 — значение по умолчанию, вызов без пятого аргумента даёт то же число', () => {
    expect(blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, 0.7, 1)).toBeCloseTo(
      blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, 0.7, 1, 0) as number,
      12,
    );
  });

  it('перевёрнутый горизонтальный диапазон не даёт NaN', () => {
    const inverted = blurhashBandLuma(BRIGHT_LEFT_DARK_RIGHT, 0.62, 0.2, 1, 0.9);
    expect(inverted).not.toBeNull();
    expect(Number.isFinite(inverted as number)).toBe(true);
  });
});

describe('blurhashBandLuma — yTo: тем же вызовом меряется ВЕРХ кадра', () => {
  it('верхняя полоска кадра «тёмный верх / светлый низ» темнее нижней', () => {
    // Под сегмент-баром и бейджем «Примерить» фотография своя: на светлом кадре белые точки
    // исчезают ровно так же, как белый заголовок внизу. Меряем той же функцией, а не второй.
    const top = blurhashBandLuma(DARK_TOP_BRIGHT_BOTTOM, 0, 1, 0.16);
    const bottom = blurhashBandLuma(DARK_TOP_BRIGHT_BOTTOM, 0.62, 1, 1);
    expect(top).not.toBeNull();
    expect(bottom).not.toBeNull();
    expect(top as number).toBeLessThan(bottom as number);
  });

  it('чем ниже опускается нижняя граница, тем ярче — монотонно по yTo', () => {
    const lumas = [0.16, 0.4, 0.7, 1].map((y) => blurhashBandLuma(GENTLE_DARK_TOP, 0, 1, y));
    lumas.forEach((l) => expect(l).not.toBeNull());
    for (let i = 1; i < lumas.length; i++) {
      expect(lumas[i] as number).toBeGreaterThan(lumas[i - 1] as number);
    }
  });

  it('1 — значение по умолчанию, вызов без четвёртого аргумента даёт то же число', () => {
    expect(blurhashBandLuma(DARK_TOP_BRIGHT_BOTTOM, 0.62, 0.7)).toBeCloseTo(
      blurhashBandLuma(DARK_TOP_BRIGHT_BOTTOM, 0.62, 0.7, 1) as number,
      12,
    );
  });

  it('перевёрнутый диапазон не даёт NaN и не делит на ноль', () => {
    // yTo ниже yFrom — опечатка вызова; функция обязана вернуть число, а не уронить ленту.
    const inverted = blurhashBandLuma(DARK_TOP_BRIGHT_BOTTOM, 0.8, 1, 0.2);
    expect(inverted).not.toBeNull();
    expect(Number.isFinite(inverted as number)).toBe(true);
    expect(inverted as number).toBeGreaterThanOrEqual(0);
    expect(inverted as number).toBeLessThanOrEqual(1);
  });
});

describe('blurhashBandLuma — битые входы дают null, а не исключение', () => {
  it.each([
    ['null', null],
    ['undefined', undefined],
    ['пустая строка', ''],
    ['короткая строка', 'abc'],
    ['чужой символ в DC', '00FFF!'],
    ['чужой символ в AC', `9${enc(82, 1)}${enc(0x808080, 4)}0\\`],
    ['длина не совпала с числом компонент', '9000000'],
    ['4×3-хэш обрезан', 'LEHV6nWB2yk8pyo0adR*'],
  ])('%s → null', (_name, input) => {
    expect(blurhashBandLuma(input as string | null | undefined)).toBeNull();
  });
});

describe('bandThemeFor', () => {
  it('null → dark: «не знаем» безопаснее трактовать как тёмное фото', () => {
    expect(bandThemeFor(null)).toBe('dark');
  });

  it('0.3 → dark, 0.7 → light', () => {
    expect(bandThemeFor(0.3)).toBe('dark');
    expect(bandThemeFor(0.7)).toBe('light');
  });

  it('граница порога включена в светлую тему', () => {
    expect(bandThemeFor(THEME_THRESHOLD)).toBe('light');
    expect(bandThemeFor(THEME_THRESHOLD - 0.00001)).toBe('dark');
  });

  it('порог стоит на 0.42: стойка светлых рубашек читается, а не «почти проходит»', () => {
    // Замер симулятора 2026-09-10: кадр 10 (вешалка светлых рубашек) даёт 0.445 и при пороге 0.55
    // уезжал в тёмную тему — белый заголовок на нём НЕ ЧИТАЛСЯ. Порог опущен по фотографии, а не
    // по рассуждению; спорная зона 0.42–0.55 теперь светлая.
    expect(THEME_THRESHOLD).toBe(0.42);
    expect(bandThemeFor(0.445)).toBe('light');
    expect(bandThemeFor(0.5)).toBe('light');
    // Ниже порога по-прежнему тёмная: ink по тёмному фото — та же ошибка, только зеркальная.
    expect(bandThemeFor(0.3)).toBe('dark');
    expect(bandThemeFor(0.41)).toBe('dark');
  });

  it('порог настраивается', () => {
    expect(bandThemeFor(0.3, 0.25)).toBe('light');
    expect(bandThemeFor(0.7, 0.8)).toBe('dark');
  });
});
