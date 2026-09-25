/**
 * Тумблер «Показывать и вещи с историей» и серверный флаг `feed_worn_filter_supported`.
 *
 * ЗАЧЕМ ЗАМОК. FAIR-гейт живёт только в legacy-ветке ленты. Когда владелец включает колоду
 * (`feed_deck_enabled`), сервер `include_worn` принимает и молча игнорирует — а тумблер до этой
 * правки продолжал стоять в шторке и делать вид, что чем-то управляет. Обратная сторона той же
 * ошибки страшнее: спрятать строку, но продолжать считать фильтр активным, — тогда на кнопке
 * фильтров горит точка, над лентой висит «с историей», а снять это нечем.
 *
 * Этот jest компонентов не рендерит (см. jest.config.js — не jest-expo), поэтому проверяется
 * двумя способами: поведением чистого правила (`lib/wornFilter`, единственный источник обоих
 * решений) и ассертами по ИСХОДНИКУ шторки и экрана — приём из `feedCard.test.ts`, где так же
 * заперты call-site'ы.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { wornFilterState } from '../../../lib/wornFilter';

const read = (relative: string): string => {
  const text = readFileSync(join(__dirname, '..', relative), 'utf8');
  // Промах по пути (файл переименовали) обязан упасть, а не тихо пройти пустой строкой.
  expect(text.length).toBeGreaterThan(0);
  return text;
};

const SHEET = read('FeedFilterSheet.tsx');
const SCREEN = read(join('..', '..', 'screens', 'feed', 'FeedScreen.tsx'));

describe('правило тумблера «вещи с историей»', () => {
  it('сервер слушает include_worn → тумблер на месте', () => {
    expect(wornFilterState({ includeWorn: false, supported: true }).visible).toBe(true);
    expect(wornFilterState({ includeWorn: true, supported: true }).visible).toBe(true);
  });

  it('сервер его игнорирует (колода включена) → тумблера нет', () => {
    expect(wornFilterState({ includeWorn: false, supported: false }).visible).toBe(false);
    // Даже с уже выбранным «да»: значение живёт, ручки нет.
    expect(wornFilterState({ includeWorn: true, supported: false }).visible).toBe(false);
  });

  it('спрятанный фильтр не числится активным — иначе призрак в бейдже', () => {
    expect(wornFilterState({ includeWorn: true, supported: false }).active).toBe(false);
    expect(wornFilterState({ includeWorn: true, supported: true }).active).toBe(true);
    expect(wornFilterState({ includeWorn: false, supported: true }).active).toBe(false);
  });

  it('активным не бывает то, чего не видно', () => {
    for (const includeWorn of [false, true]) {
      for (const supported of [false, true]) {
        const s = wornFilterState({ includeWorn, supported });
        expect(s.active && !s.visible).toBe(false);
      }
    }
  });
});

describe('шторка фильтров', () => {
  it('строка тумблера отрисована под условием, а не безусловно', () => {
    expect(SHEET).toContain('{wornRule.visible ? (');
    // Единственная копия подписи — внутри условной ветки (accessibilityLabel + сам Text).
    expect(SHEET.match(/Показывать и вещи с историей/g)?.length).toBe(2);
  });

  it('решение берётся из общего правила, а не из локального if по пропу', () => {
    expect(SHEET).toContain("import { wornFilterState } from '../../lib/wornFilter'");
    expect(SHEET).toContain('wornFilterSupported: boolean;');
    expect(SHEET).toContain(
      'const wornRule = wornFilterState({ includeWorn: worn, supported: wornFilterSupported });',
    );
  });

  it('«Сбросить» не появляется ради спрятанного тумблера и не гасит его', () => {
    expect(SHEET).toContain('cond != null || wornRule.active ||');
    expect(SHEET).toContain('if (wornRule.visible) setWorn(false);');
    // Безусловного сброса не осталось: он молча стёр бы выбор, который человеку не показывают.
    expect(SHEET).not.toContain('setCond(null); setWorn(false);');
  });

  it('применение фильтров отдаёт значение как есть — спрятанный тумблер ничего не обнуляет', () => {
    expect(SHEET).toContain('onApply(kidsDraft, kidsDraft ? [] : cats, cond, worn, kidsSizes)');
  });
});

describe('лента', () => {
  it('флаг приезжает из профиля (/users/me), а не из бандла', () => {
    expect(SCREEN).toContain('const wornFilterSupported = useProfile((s) => s.wornFilterSupported)');
    expect(SCREEN).toContain('wornFilterSupported={wornFilterSupported}');
  });

  it('точка на кнопке и пустое состояние считают тот же active', () => {
    expect(SCREEN).toMatch(
      /filterCategories\.length > 0 \|\|\s+filterCondition != null \|\|\s+wornFilter\.active \|\|\s+filterSizes\.length > 0/,
    );
    // `filtered` — общий источник для триггер-точки и пустого состояния «с фильтрами».
    expect(SCREEN).toContain('{filtered ? <View style={styles.triggerDot} /> : null}');
  });

  it('полосы активных фильтров над колодой нет (владелец 22.09)', () => {
    // Что фильтр включён, говорит точка на иконке; снимается он в самой шторке.
    expect(SCREEN).not.toContain('activeStrip');
    expect(SCREEN).not.toContain('filterSummary');
  });

  it('сброс фильтров и смена режима не трогают спрятанное значение', () => {
    expect(SCREEN.match(/if \(wornFilterSupported\) setFilterIncludeWorn\(false\)/g)?.length).toBe(
      2,
    );
    expect(SCREEN).not.toContain('\n    setFilterIncludeWorn(false);');
  });

  it('на бэк include_worn продолжает уезжать — сервер сам решает, слушать ли его', () => {
    // Все три запроса ленты (load, loadMore и замена по курсору решения) шлют значение как
    // есть; в колоде бэк его игнорирует, и ломать тут нечего.
    const sent = SCREEN.match(/includeWorn: filterIncludeWorn,\n\s+sizes: filterSizes,/g);
    expect(sent?.length).toBe(3);
  });
});
