/**
 * H6 / L26 (план ленты 25.09): правила догрузки ленты Даром на клиенте. Экран их только зовёт,
 * поэтому пороги заперты здесь, а проводка — замками по исходнику ниже.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { appendUniquePage } from '../paging';
import {
  DECK_TTL_MS,
  deckStaleAfterPause,
  EXHAUSTED_REPOLL_MS,
  MAX_DUPLICATE_HOPS,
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
