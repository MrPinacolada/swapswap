/**
 * Блок «Что ищешь?» шторки ленты Даром после перехода на строки (вариант H, владелец 22.09:
 * «H вариант фильтров применим ко всем лентам»).
 *
 * Две половины, обе нужны. Модель строк (`lib/feedCategoryRows`) проверяется как чистая функция:
 * что свёрнуто, что раскрыто, сколько выбрано внутри свёрнутой группы, что показывает поиск,
 * какие шкалы размеров остаются живыми. Разметка проверяется ЧТЕНИЕМ ИСХОДНИКА (jest в
 * мобилке компоненты не рендерит) — и читается ровно то, что ломается молча: чипы возвращаются в
 * блок категорий, выбор уезжает на бэк параметром `groups` вместо `category_ids`, строка теряет
 * состояние для скринридера или становится ниже пальца.
 *
 * Каталог в фикстуре — срез `backend/app/services/category_service.py` (D-44).
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  FEED_ALL_ROW_KEY,
  feedCategoryRows,
  groupsWithSelection,
  pruneSizes,
  scalesForCategories,
  toggleCategory,
  toggleExpandedGroup,
} from '../../../lib/feedCategoryRows';
import type { FeedCategoryRow } from '../../../lib/feedCategoryRows';
import type { Category, CategoryGroup } from '../../../types/category';

const GROUPS: CategoryGroup[] = [
  { key: 'TOPS', name: 'Верх' },
  { key: 'BOTTOMS', name: 'Низ' },
  { key: 'DRESSES', name: 'Платья' },
  { key: 'FOOTWEAR', name: 'Обувь' },
  { key: 'BAGS', name: 'Сумки' },
];

const cat = (
  id: number,
  key: string,
  name: string,
  group_key: string,
  size_scale: Category['size_scale'],
): Category => ({ id, key, name, group_key, base_price_points: 9, sort_order: id, size_scale });

const CATEGORIES: Category[] = [
  cat(1, 'TOPS_TSHIRTS', 'Футболки и майки', 'TOPS', 'APPAREL'),
  cat(2, 'TOPS_SHIRTS', 'Рубашки и блузки', 'TOPS', 'APPAREL'),
  cat(3, 'BOTTOMS_JEANS', 'Джинсы', 'BOTTOMS', 'APPAREL'),
  cat(4, 'BOTTOMS_SKIRTS', 'Юбки', 'BOTTOMS', 'APPAREL'),
  cat(5, 'DRESSES_DRESSES', 'Платья', 'DRESSES', 'APPAREL'),
  cat(6, 'FOOTWEAR_BOOTS', 'Ботинки и сапоги', 'FOOTWEAR', 'SHOE'),
  cat(7, 'BAGS_TOTES', 'Сумки', 'BAGS', null),
];

const rows = (p: Partial<Parameters<typeof feedCategoryRows>[0]> = {}): FeedCategoryRow[] =>
  feedCategoryRows({
    categories: CATEGORIES,
    groups: GROUPS,
    selected: [],
    expanded: [],
    query: '',
    ...p,
  });

const names = (list: FeedCategoryRow[]): string[] =>
  list.map((r) => (r.kind === 'all' ? 'Все категории' : r.name));

describe('строки групп: свёрнуты по умолчанию', () => {
  it('на первом экране только сброс и группы, атомиков нет', () => {
    const list = rows();
    expect(names(list)).toEqual(['Все категории', 'Верх', 'Низ', 'Платья', 'Обувь', 'Сумки']);
    expect(list.filter((r) => r.kind === 'category')).toHaveLength(0);
  });

  it('счётчик выбранного виден на СВЁРНУТОЙ группе', () => {
    // Сама группа не выбирается (как в Shop) — про спрятанный внутри выбор говорит счётчик.
    expect(rows().find((r) => r.kind === 'group' && r.key === 'TOPS')).toMatchObject({
      selectedCount: 0,
      expanded: false,
    });
    expect(
      rows({ selected: [1] }).find((r) => r.kind === 'group' && r.key === 'TOPS'),
    ).toMatchObject({ selectedCount: 1, expanded: false });
    expect(
      rows({ selected: [1, 2] }).find((r) => r.kind === 'group' && r.key === 'TOPS'),
    ).toMatchObject({ selectedCount: 2 });
  });
});

describe('раскрытие группы на месте', () => {
  it('атомики встают сразу под своей группой и только у неё', () => {
    const list = rows({ expanded: ['BOTTOMS'] });
    expect(names(list)).toEqual([
      'Все категории',
      'Верх',
      'Низ',
      'Джинсы',
      'Юбки',
      'Платья',
      'Обувь',
      'Сумки',
    ]);
    expect(list.filter((r) => r.kind === 'category').every((r) => r.nested)).toBe(true);
  });

  it('тап по строке группы раскрывает и сворачивает', () => {
    const opened = toggleExpandedGroup([], 'BOTTOMS');
    expect(opened).toEqual(['BOTTOMS']);
    expect(rows({ expanded: opened }).some((r) => r.kind === 'category')).toBe(true);
    expect(rows({ expanded: toggleExpandedGroup(opened, 'BOTTOMS') }).some((r) => r.kind === 'category')).toBe(
      false,
    );
  });

  it('при открытии шторки раскрываются группы, где уже что-то выбрано', () => {
    expect(groupsWithSelection(CATEGORIES, [1])).toEqual(['TOPS']);
    expect(groupsWithSelection(CATEGORIES, [1, 3])).toEqual(['TOPS', 'BOTTOMS']);
    expect(groupsWithSelection(CATEGORIES, [])).toEqual([]);
  });
});

describe('выбор — только на атомиках', () => {
  it('атомик переключается сам по себе', () => {
    expect(toggleCategory([1], 3).sort()).toEqual([1, 3]);
    expect(toggleCategory([1, 3], 1)).toEqual([3]);
  });

  it('«Все категории» горит, пока не выбрано ничего, и гаснет от любого выбора', () => {
    expect(rows()[0]).toMatchObject({ kind: 'all', key: FEED_ALL_ROW_KEY, selected: true });
    expect(rows({ selected: [3] })[0]).toMatchObject({ selected: false });
  });
});

describe('поиск', () => {
  it('единственное число находит категорию (морфология из categorySearch)', () => {
    const list = rows({ query: 'платье' });
    expect(names(list)).toEqual(['Платья']);
    expect(list[0]).toMatchObject({ kind: 'category', id: 5, groupName: 'Платья', nested: false });
  });

  it('группы уступают место плоскому списку: ни строк групп, ни строки сброса', () => {
    const list = rows({ query: 'обувь' }); // слово группы, не названия
    expect(list.every((r) => r.kind === 'category')).toBe(true);
    expect(names(list)).toEqual(['Ботинки и сапоги']);
    expect(list.map((r) => r.key)).not.toContain(FEED_ALL_ROW_KEY);
  });

  it('совпадений нет — список пуст (экран подскажет другое слово)', () => {
    expect(rows({ query: 'велосипед' })).toEqual([]);
  });

  it('выбор в поиске виден: отмеченная категория приходит отмеченной', () => {
    expect(rows({ query: 'джинсы', selected: [3] })[0]).toMatchObject({ id: 3, selected: true });
  });
});

describe('«Мой размер» идёт за выбранными категориями (D-52)', () => {
  it('шкалы берутся у самих атомиков, а не у тип-группы', () => {
    expect(scalesForCategories(CATEGORIES, [])).toEqual([]);
    expect(scalesForCategories(CATEGORIES, [6])).toEqual(['SHOE']);
    expect(scalesForCategories(CATEGORIES, [1, 3])).toEqual(['APPAREL']); // одна шкала на двоих
    expect(scalesForCategories(CATEGORIES, [1, 6])).toEqual(['APPAREL', 'SHOE']);
    expect(scalesForCategories(CATEGORIES, [7])).toEqual([]); // сумки — без размера
  });

  it('снятая категория забирает свои размеры: невидимого фильтра не остаётся', () => {
    expect(pruneSizes(['APPAREL_S', 'SHOE_38'], ['APPAREL_S', 'APPAREL_M'])).toEqual(['APPAREL_S']);
    expect(pruneSizes(['APPAREL_S'], [])).toEqual([]);
  });
});

describe('справочник групп ещё не приехал', () => {
  it('атомики не теряются: плоский список строк вместо групп', () => {
    const list = rows({ groups: [] });
    expect(list.filter((r) => r.kind === 'group')).toHaveLength(0);
    expect(list.filter((r) => r.kind === 'category')).toHaveLength(CATEGORIES.length);
    expect(list.every((r) => r.kind !== 'category' || !r.nested)).toBe(true);
  });
});

// ── Разметка шторки и вызов ленты (чтение исходника) ──────────────────────────────────────────

const SRC = join(__dirname, '..', '..', '..');
const stripComments = (s: string): string =>
  s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');
const SHEET = stripComments(readFileSync(join(SRC, 'components/feed/FeedFilterSheet.tsx'), 'utf8'));
const SCREEN = stripComments(readFileSync(join(SRC, 'screens/feed/FeedScreen.tsx'), 'utf8'));
const API = stripComments(readFileSync(join(SRC, 'api/items.ts'), 'utf8'));
/** Разметка блока «Что ищешь?»: от его заголовка до СЛЕДУЮЩЕГО за ним «Мой размер» (раньше по
 *  файлу это же слово стоит запасным заголовком детской шкалы). */
const WHAT_START = SHEET.indexOf('Что ищешь?');
const WHAT_BLOCK = SHEET.slice(WHAT_START, SHEET.indexOf('Мой размер', WHAT_START));

describe('разметка блока «Что ищешь?»', () => {
  it('чипов в блоке категорий не осталось вовсе', () => {
    expect(WHAT_BLOCK.length).toBeGreaterThan(200);
    expect(WHAT_BLOCK).not.toMatch(/FilterChip/);
    expect(WHAT_BLOCK).not.toMatch(/styles\.chips/);
  });

  it('чипы остаются в остальных секциях (лента, размер, состояние)', () => {
    expect([...SHEET.matchAll(/<FilterChip/g)].length).toBeGreaterThanOrEqual(4);
  });

  it('поиск переиспользует lib/categorySearch, а не свой матчинг', () => {
    expect(SHEET).toMatch(/from '\.\.\/\.\.\/lib\/categorySearch'/);
    expect(SHEET).not.toMatch(/\.includes\(query/);
  });

  it('поле ввода — BottomSheetTextInput, шторка знает про клавиатуру, тапы проходят сквозь неё', () => {
    expect(SHEET).toMatch(/<BottomSheetTextInput/);
    expect(SHEET).toMatch(/keyboardBehavior="interactive"/);
    expect(SHEET).toMatch(/keyboardBlurBehavior="restore"/);
    expect(SHEET).toMatch(/keyboardShouldPersistTaps="handled"/);
  });

  it('доступность: группа с состоянием раскрытия, категория чекбоксом, сброс радио-кнопкой', () => {
    expect(SHEET).toMatch(/accessibilityState=\{\{ expanded: row\.expanded \}\}/);
    expect(SHEET).toMatch(/accessibilityRole="checkbox"[\s\S]{0,120}checked: row\.selected/);
    expect(SHEET).toMatch(/accessibilityRole="radio"[\s\S]{0,120}selected: row\.selected/);
  });

  it('у строки группы чекбокса нет — она только раскрывается (как в Shop)', () => {
    const groupRow = SHEET.slice(SHEET.indexOf('function GroupRow'), SHEET.indexOf('function CategoryRow'));
    expect(groupRow.length).toBeGreaterThan(200);
    expect(groupRow).not.toMatch(/styles\.box/);
    expect(groupRow).not.toMatch(/accessibilityRole="checkbox"/);
  });

  it('тач-таргет строки не ниже 44', () => {
    const min = /row: \{[\s\S]*?minHeight: (\d+)/.exec(SHEET)?.[1];
    expect(Number(min)).toBeGreaterThanOrEqual(44);
  });

  it('размеры чистятся при каждой смене категорий — одним общим хвостом', () => {
    expect(SHEET).toMatch(/const applyCats = \(next: number\[\]\): void =>/);
    expect(SHEET).toMatch(/setSizeSel\(\(cur\) => pruneSizes\(cur, allowed\)\)/);
  });
});

describe('на бэк уезжают category_ids, а не группа', () => {
  it('клиент умеет слать список id', () => {
    expect(API).toMatch(/p\.append\('category_ids', String\(id\)\)/);
  });

  it('в общем режиме groups не шлётся вовсе — иначе бэк сложит две ручки через И', () => {
    // `kidsFeed` = детский режим без Shop или чип «Детское» в Даром с Shop (H7).
    const calls = [...SCREEN.matchAll(/group: kidsFeed \? 'KIDS' : null/g)];
    expect(calls).toHaveLength(3); // load + loadMore + replaceTail (курсор решения, волна E)
    expect(SCREEN).toMatch(/const kidsFeed = shopLive \? kidsChip : kids;/);
    expect([...SCREEN.matchAll(/categoryIds: filterCategories/g)]).toHaveLength(3);
    expect(SCREEN).not.toMatch(/filterGroup/);
  });

  it('детские категории в фильтр общей ленты не попадают (D-58)', () => {
    expect(SCREEN).toMatch(/categories \?\? \[\]\)\.filter\(\(c\) => c\.group_key !== 'KIDS'\)/);
  });
});
