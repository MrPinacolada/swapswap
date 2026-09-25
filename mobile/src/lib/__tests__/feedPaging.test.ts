/**
 * H6 / L26 (план ленты 25.09): правила догрузки ленты Даром на клиенте. Экран их только зовёт,
 * поэтому пороги заперты здесь, а проводка — замками по исходнику ниже.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { appendUniquePage } from '../paging';
import {
  applyReplace,
  DECISION_EVERY,
  DECISION_KEEP,
  DECISION_PAGE,
  deckIndexOf,
  DECK_TTL_MS,
  deckStaleAfterPause,
  EXHAUSTED_REPOLL_MS,
  MAX_DUPLICATE_HOPS,
  mergeFeedPage,
  shouldReplace,
} from '../feedPaging';

const FEED = readFileSync(join(__dirname, '..', '..', 'screens', 'feed', 'FeedScreen.tsx'), 'utf8');

describe('H6: пауза дольше жизни колоды', () => {
  const t0 = 1_700_000_000_000;

  it('TTL колоды клиента = серверный feed_deck_ttl_sec (1800 с)', () => {
    expect(DECK_TTL_MS).toBe(1_800_000);
  });

  it('31 минута в фоне → ленту перечитать с начала', () => {
    expect(deckStaleAfterPause(t0, t0 + 31 * 60_000)).toBe(true);
  });

  it('29 минут → догружаем как раньше, по курсору', () => {
    expect(deckStaleAfterPause(t0, t0 + 29 * 60_000)).toBe(false);
  });

  it('фона не было (inactive на iOS, холодный старт) и скачок часов назад — не повод', () => {
    expect(deckStaleAfterPause(null, t0)).toBe(false);
    expect(deckStaleAfterPause(t0, t0 - 60 * 60_000)).toBe(false);
  });

  it('склейка страницы без дублей: повтор из пересобранной колоды не встаёт второй карточкой', () => {
    const cur = [{ id: 1 }, { id: 2 }, { id: 3 }];
    expect(appendUniquePage(cur, [{ id: 3 }, { id: 4 }, { id: 1 }]).map((i) => i.id)).toEqual([
      1, 2, 3, 4,
    ]);
  });

  it('проводка: дедуп в loadMore, перечитывание после фона, ограниченный повтор при дублях', () => {
    expect(FEED).toMatch(/const fresh = more\.filter\(\(it\) => !shownIds\.current\.has\(it\.id\)\)/);
    expect(FEED).toMatch(/if \(!deckStaleAfterPause\(since, Date\.now\(\)\)\) return;\s*setItems\(null\);[^\n]*\n\s*load\(\);/);
    expect(FEED).toMatch(/duplicateHops\.current < MAX_DUPLICATE_HOPS/);
    expect(MAX_DUPLICATE_HOPS).toBeGreaterThan(0);
  });
});

describe('L26: конец колоды переспрашивается', () => {
  it('интервал в коридоре плана 60–120 с', () => {
    expect(EXHAUSTED_REPOLL_MS).toBeGreaterThanOrEqual(60_000);
    expect(EXHAUSTED_REPOLL_MS).toBeLessThanOrEqual(120_000);
  });

  it('проводка: таймер только на экране и при активном приложении, сразу при возвращении', () => {
    expect(FEED).toMatch(/if \(!appActive \|\| !feedFocused\) return;\s*repollExhausted\(\);\s*const timer = setInterval\(repollExhausted, EXHAUSTED_REPOLL_MS\);/);
    // Переопрос снимает «кончилось» и спрашивает тот же курсор — сервер вливает новое в колоду.
    // Тихо (`true`): экран конца ленты не мигает скелетоном и не становится ошибкой (волна C).
    expect(FEED).toMatch(/if \(!exhausted\.current \|\| loadingMore\.current\) return;\s*exhausted\.current = false;\s*loadMore\(true\);/);
  });

  it('упавший тихий переопрос возвращает «кончилось»: таймер спросит снова, а не замолчит навсегда', () => {
    // Без возврата флага repollExhausted на следующем тике видит exhausted=false и выходит, а
    // дека на экране конца сама не попросит (длина списка не меняется): конец до перезапуска.
    const body = FEED.slice(FEED.indexOf('const loadMore = useCallback('));
    const onError = body.slice(body.indexOf('.catch(() => {'), body.indexOf('.finally('));
    expect(onError).toMatch(/if \(quiet\) exhausted\.current = true;/);
  });
});

describe('Курсор решения (волна E)', () => {
  const list = (ids: number[]) => ids.map((id) => ({ id }));
  const ids = (xs: { id: number }[]) => xs.map((x) => x.id);

  it('константы плана: замена каждые два решения, две карточки на экране, шесть в замене', () => {
    expect([DECISION_EVERY, DECISION_KEEP, DECISION_PAGE]).toEqual([2, 2, 6]);
  });

  it('индекс деки — за последней решённой карточкой, без решений — 0', () => {
    expect(deckIndexOf(list([1, 2, 3, 4]), new Set([1, 2]))).toBe(2);
    expect(deckIndexOf(list([1, 2, 3, 4]), new Set())).toBe(0);
    expect(deckIndexOf(list([1, 2, 3]), new Set([9]))).toBe(0); // решения из прошлой ленты
  });

  it('замена: остаётся всё до keep, хвост — страница сервера без того, что уже в списке', () => {
    const cur = list([1, 2, 3, 4, 5, 6, 7]);
    const out = applyReplace(cur, 2, [3, 4], list([9, 4, 10, 6]));
    expect(ids(out)).toEqual([1, 2, 3, 4, 9, 10, 6]);
  });

  it('гонка: пока летела замена, просвайпнула дальше keep — карточки на экране не трогаем', () => {
    const cur = list([1, 2, 3, 4, 5, 6, 7]);
    // keep был [3, 4], а сейчас наверху 6 (просвайпаны 3, 4, 5): 6 и 7 остаются на месте.
    const out = applyReplace(cur, 5, [3, 4], list([7, 11, 12]));
    expect(ids(out)).toEqual([1, 2, 3, 4, 5, 6, 7, 11, 12]);
  });

  it('пустая замена оставляет только то, что на экране', () => {
    expect(ids(applyReplace(list([1, 2, 3, 4, 5]), 1, [2, 3], []))).toEqual([1, 2, 3]);
  });

  it('ответ на замену: заменил — буфер за keep новый; не смог — дописали как догрузку', () => {
    const cur = list([1, 2, 3, 4, 5]);
    const decided = new Set([1]);
    expect(ids(mergeFeedPage(cur, decided, [2, 3], list([7, 3, 8]), true))).toEqual([1, 2, 3, 7, 8]);
    expect(ids(mergeFeedPage(cur, decided, [2, 3], list([5, 9]), false))).toEqual([
      1, 2, 3, 4, 5, 9,
    ]);
  });

  it('shouldReplace: только с разрешения сервера, от двух решений, и если есть что менять', () => {
    expect(shouldReplace(true, 2, 3)).toBe(true);
    expect(shouldReplace(false, 2, 3)).toBe(false);
    expect(shouldReplace(true, 1, 3)).toBe(false);
    expect(shouldReplace(true, 2, 2)).toBe(false);
  });

  it('проводка: заголовок сервера включает, замена — после постановки свайпа в очередь', () => {
    expect(FEED).toMatch(/decisionOn\.current = page\.decision;/);
    const onSwipe = FEED.slice(FEED.indexOf('const onSwipe = useCallback('));
    const queued = onSwipe.indexOf('swipeQueue.run(');
    const trigger = onSwipe.indexOf('if (shouldReplace(decisionOn.current');
    expect(queued).toBeGreaterThan(0);
    expect(trigger).toBeGreaterThan(queued);
    // Замена ждёт очередь свайпов и делит замок с догрузкой: два запроса ленты разом не летят.
    const body = FEED.slice(FEED.indexOf('const replaceTail = useCallback('));
    expect(body).toMatch(/if \(!cur \|\| loadingMore\.current \|\| exhausted\.current\) return;/);
    expect(body).toMatch(/\.whenIdle\(LOAD_MORE_SWIPE_WAIT_MS\)/);
    expect(body).toMatch(/keep,\s*limit: DECISION_PAGE,/);
    // Фильтр сменился, пока ждали очередь, — запрос по старому скоупу не уходит (гейт tester E).
    for (const fn of ['const replaceTail = useCallback(', 'const loadMore = useCallback(']) {
      const b = FEED.slice(FEED.indexOf(fn));
      const guard = b.indexOf('if (seq !== loadSeq.current) return null;');
      expect(guard).toBeGreaterThan(b.indexOf('.whenIdle(LOAD_MORE_SWIPE_WAIT_MS)'));
      expect(guard).toBeLessThan(b.indexOf('getFeedPage({'));
    }
  });
});
