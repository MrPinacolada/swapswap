import {
  CARD_CHIP_MAX_FONT_SCALE,
  deckControlsGap,
  gridTileWidth,
  isNarrowWindow,
  NARROW_WINDOW_W,
  tabLabelsVisible,
  tryOnHitWidth,
  windowFit,
} from '../narrowLayout';

/**
 * M-04. Баг пришёл из леттербокса: Android держит наш портретный лок, вписывая окно шириной
 * ~194 dp в повёрнутый экран. Вся правка — про то, чтобы вёрстка это пережила, НИЧЕГО не изменив
 * на живом телефоне. Поэтому у каждого теста две половины: «на 320…430 dp значения ровно те, что
 * стояли в стилях до правки» и «на 194 dp включается запасной вариант».
 *
 * 320 dp здесь не абстракция, а самый узкий живой портрет (iPhone SE 1-го поколения). Если хоть
 * один порог переползёт выше него, это увидят настоящие люди, а не эмулятор.
 */

/** Ширины реальных портретов, на которых не должно измениться ничего. */
const LIVE_PORTRAITS = [320, 360, 375, 390, 393, 412, 430];
/** Ширина леттербокс-окна из отчёта QA (AQUOS R7, density 3). */
const LETTERBOX = 194;

describe('isNarrowWindow', () => {
  it('молчит на всех живых портретах', () => {
    for (const w of LIVE_PORTRAITS) expect(isNarrowWindow(w)).toBe(false);
  });

  it('срабатывает на леттербоксе', () => {
    expect(isNarrowWindow(LETTERBOX)).toBe(true);
  });

  it('порог стоит ниже 320 — самого узкого живого портрета', () => {
    expect(NARROW_WINDOW_W).toBeLessThan(320);
    expect(isNarrowWindow(NARROW_WINDOW_W)).toBe(false);
    expect(isNarrowWindow(NARROW_WINDOW_W - 1)).toBe(true);
  });
});

describe('windowFit', () => {
  it('на живых портретах отдаёт прежние хардкоды', () => {
    for (const w of LIVE_PORTRAITS) {
      const f = windowFit(w);
      expect(f).toEqual({
        narrow: false,
        gutter: 20, // space.gutter
        titleFontSize: 21, // type.screen.fontSize
        titleLineHeight: 26, // type.screen.lineHeight
        sheetTitleFontSize: 24, // FeedFilterSheet.title
        cardChipInset: 14, // SwipeCard.pointsPill left / TryOnBadge right
        tryOnCompact: false,
        titleMaxFontScale: undefined,
      });
    }
  });

  it('заголовок экрана не получает потолка масштаба на живых портретах', () => {
    // Потолок — это отобранная доступность: человек с крупным системным шрифтом видит меньше,
    // чем просил. В нормальном окне заголовок помещается и без ограничений.
    for (const w of LIVE_PORTRAITS) expect(windowFit(w).titleMaxFontScale).toBeUndefined();
    expect(windowFit(LETTERBOX).titleMaxFontScale).toBe(1.2);
  });

  it('в леттербоксе ужимает поля, заголовок и чипы', () => {
    const f = windowFit(LETTERBOX);
    expect(f.narrow).toBe(true);
    expect(f.gutter).toBeLessThan(20);
    expect(f.titleFontSize).toBeLessThan(21);
    expect(f.sheetTitleFontSize).toBeLessThan(24);
    expect(f.cardChipInset).toBeLessThan(14);
    expect(f.tryOnCompact).toBe(true);
  });

  it('«Лента» с кареткой помещается в шапку леттербокса', () => {
    // Шапка Screen: gutter слева и справа, gap 12 до кнопки фильтра (40 dp).
    // Кластер заголовка = слово + gap 8 + шеврон 20.
    // Unbounded 800 — широкий гротеск, средняя ширина знака ≈ 0.72 кегля.
    const CARET = 8 + 20;
    const UNBOUNDED_ADVANCE = 0.72;
    const need = (fit: ReturnType<typeof windowFit>, scale: number): number =>
      'Лента'.length * UNBOUNDED_ADVANCE * fit.titleFontSize * scale + CARET;

    const narrow = windowFit(LETTERBOX);
    const availableNarrow = LETTERBOX - narrow.gutter * 2 - 12 - 40;
    // С потолком системного масштаба (1.2) — помещается.
    expect(availableNarrow).toBeGreaterThan(need(narrow, narrow.titleMaxFontScale!));

    // А со СТАРЫМИ метриками (кегль 21, поля 20, без потолка) — не помещалось: это и есть
    // «Лен…» из отчёта QA.
    const before = windowFit(360);
    expect(LETTERBOX - before.gutter * 2 - 12 - 40).toBeLessThan(need(before, 1));
  });
});

describe('tabLabelsVisible', () => {
  it('держит подписи на всех живых портретах — и с гардеробом, и без', () => {
    for (const w of LIVE_PORTRAITS) {
      expect(tabLabelsVisible(w, 5)).toBe(true);
      expect(tabLabelsVisible(w, 4)).toBe(true);
    }
  });

  it('прячет подписи в леттербоксе', () => {
    // 194 / 5 ≈ 39 dp на слот. «Избранное» требует ~53 — отсюда «Изб…» в отчёте QA.
    expect(tabLabelsVisible(LETTERBOX, 5)).toBe(false);
    expect(tabLabelsVisible(LETTERBOX, 4)).toBe(false);
  });

  it('считает по ширине СЛОТА, а не окна: четырём вкладкам хватает более узкого окна', () => {
    expect(tabLabelsVisible(250, 4)).toBe(true); // 62.5 dp на слот
    expect(tabLabelsVisible(250, 5)).toBe(false); // 50 dp на слот
  });

  it('переживает нулевое число слотов, не деля на ноль', () => {
    expect(tabLabelsVisible(360, 0)).toBe(true);
  });
});

describe('deckControlsGap', () => {
  it('на живых портретах отдаёт прежние 96', () => {
    for (const w of LIVE_PORTRAITS) expect(deckControlsGap(w)).toBe(96);
  });

  it('держит обе кнопки внутри окна', () => {
    // «мимо» 62 + «беру» 68 + зазор + по 8 dp полей с каждой стороны.
    for (const w of [...LIVE_PORTRAITS, 280, 240, LETTERBOX, 160]) {
      const span = 62 + deckControlsGap(w) + 68;
      if (w >= 178) expect(span).toBeLessThanOrEqual(w - 16);
    }
  });

  it('в леттербоксе сводит кнопки, но оставляет их различимыми', () => {
    const gap = deckControlsGap(LETTERBOX);
    expect(gap).toBeLessThan(96);
    expect(gap).toBeGreaterThanOrEqual(24); // иначе «беру» и «мимо» слипаются в один таргет
  });

  it('не уходит в отрицательное на абсурдно узком окне', () => {
    expect(deckControlsGap(100)).toBe(24);
    expect(deckControlsGap(0)).toBe(24);
  });
});

describe('tryOnHitWidth', () => {
  it('на живых портретах отдаёт прежние 148', () => {
    // Карточка = окно минус горизонтальные поля колоды (по 12).
    for (const w of LIVE_PORTRAITS) expect(tryOnHitWidth(w - 24)).toBe(148);
  });

  it('на узкой карточке не съедает больше половины верхней полосы', () => {
    const card = LETTERBOX - 24;
    const hit = tryOnHitWidth(card);
    expect(hit).toBeLessThan(148);
    expect(hit).toBeLessThanOrEqual(Math.round(card * 0.5));
  });

  it('остаётся нажимаемым: не ниже 56 dp', () => {
    expect(tryOnHitWidth(80)).toBe(56);
    expect(tryOnHitWidth(0)).toBe(56);
  });
});

describe('gridTileWidth', () => {
  it('повторяет прежнюю формулу лукбука на обычном экране', () => {
    // Было: round((width − 2·gutter − COLUMN_GAP) / 2) с gutter 20 и gap 14.
    for (const w of LIVE_PORTRAITS) {
      expect(gridTileWidth(w, 20, 14, 2)).toBe(Math.round((w - 40 - 14) / 2));
    }
  });

  it('в леттербоксе обе колонки остаются внутри окна', () => {
    const tile = gridTileWidth(LETTERBOX, 20, 14, 2);
    expect(tile * 2 + 14 + 40).toBeLessThanOrEqual(LETTERBOX);
  });

  it('не отдаёт нулевую или отрицательную плитку', () => {
    expect(gridTileWidth(40, 20, 14, 2)).toBeGreaterThan(0);
    expect(gridTileWidth(360, 20, 14, 0)).toBe(0);
  });
});

describe('CARD_CHIP_MAX_FONT_SCALE', () => {
  it('удерживает баллы и «Примерить» в одной строке карточки при крупном системном шрифте', () => {
    // Ширины текста при масштабе 1.0, померены по метрикам Golos: «45 баллов» ≈ 78 dp,
    // «Примерить» ≈ 68 dp. Поля пилюль (28 и 47 dp) от системного масштаба не зависят.
    const POINTS_TEXT = 78;
    const TRYON_TEXT = 68;
    const POINTS_PAD = 14 * 2;
    const TRYON_PAD = 13 + 12 + 6 + 16; // поля + зазор + иконка рубашки
    const INSETS = 14 * 2;

    const rowW = (scale: number): number =>
      POINTS_TEXT * scale + POINTS_PAD + TRYON_TEXT * scale + TRYON_PAD + INSETS;

    const card360 = 360 - 24; // окно минус горизонтальные поля колоды
    // Без потолка системный шрифт ×2 разносил чипы шире карточки — это и есть наезд,
    // который воспроизводится в обычном портрете, без всякого поворота.
    expect(rowW(2)).toBeGreaterThan(card360);
    // С потолком — помещаются.
    expect(rowW(CARD_CHIP_MAX_FONT_SCALE)).toBeLessThanOrEqual(card360);
  });

  it('не режет масштаб слишком агрессивно: крупный шрифт остаётся крупным', () => {
    expect(CARD_CHIP_MAX_FONT_SCALE).toBeGreaterThanOrEqual(1.3);
  });
});
