/**
 * Блок «Что ищем» шторки фильтров Shop после перехода на строки (вариант H, владелец 22.09).
 *
 * Две половины, обе нужны. Модель строк (`lib/shopCategoryRows`) проверяется как чистая функция:
 * что свёрнуто, что раскрыто, сколько товаров в группе, сколько в ней выбрано, что показывает
 * поиск. Разметка проверяется ЧТЕНИЕМ ИСХОДНИКА (приём `shopWardrobeSurface.test.ts` /
 * `qaShopFeedOffSource.test.ts`: jest в мобилке компоненты не рендерит) — и читается ровно то,
 * что ломается молча: чип возвращается в блок категорий, строка группы теряет состояние
 * раскрытия для скринридера, строка становится ниже пальца, «Все категории» перестаёт быть
 * сбросом.
 *
 * Каталог в фикстуре — срез `backend/app/services/category_service.py` (D-44).
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  ALL_ROW_KEY,
  groupsWithSelection,
  shopCategoryRows,
  toggleExpandedGroup,
} from '../../../lib/shopCategoryRows';
import type { ShopCategoryRow } from '../../../lib/shopCategoryRows';
import { SHOP_COPY } from '../../../lib/shopScreen';
import type { CategoryGroup } from '../../../types/category';
import type { ShopFilterCategory } from '../../../types/shopApi';

const GROUPS: CategoryGroup[] = [
  { key: 'TOPS', name: 'Верх' },
  { key: 'BOTTOMS', name: 'Низ' },
  { key: 'DRESSES', name: 'Платья' },
  { key: 'FOOTWEAR', name: 'Обувь' },
  { key: 'BAGS', name: 'Сумки' },
];

const CATEGORIES: ShopFilterCategory[] = [
  { key: 'TOPS_TSHIRTS', name: 'Футболки и майки', count: 12, group_key: 'TOPS' },
  { key: 'TOPS_SHIRTS', name: 'Рубашки и блузки', count: 8, group_key: 'TOPS' },
  { key: 'BOTTOMS_JEANS', name: 'Джинсы', count: 20, group_key: 'BOTTOMS' },
  { key: 'BOTTOMS_SKIRTS', name: 'Юбки', count: 5, group_key: 'BOTTOMS' },
  { key: 'DRESSES_DRESSES', name: 'Платья', count: 30, group_key: 'DRESSES' },
  { key: 'FOOTWEAR_BOOTS', name: 'Ботинки и сапоги', count: 7, group_key: 'FOOTWEAR' },
];

const rows = (p: Partial<Parameters<typeof shopCategoryRows>[0]> = {}): ShopCategoryRow[] =>
  shopCategoryRows({
    categories: CATEGORIES,
    groups: GROUPS,
    selected: [],
    expanded: [],
    query: '',
    ...p,
  });

const names = (list: ShopCategoryRow[]): string[] =>
  list.map((r) => (r.kind === 'all' ? SHOP_COPY.filtersAll : r.name));

describe('строки групп: свёрнуты по умолчанию', () => {
  it('на первом экране только сброс и группы, атомиков нет', () => {
    const list = rows();
    expect(names(list)).toEqual(['Все категории', 'Верх', 'Низ', 'Платья', 'Обувь']);
    expect(list.filter((r) => r.kind === 'category')).toHaveLength(0);
    // Группа без товаров в этой ленте строки не получает: пустая строка это обещание, которого
    // лента не выполнит.
    expect(names(list)).not.toContain('Сумки');
  });

  it('в строке группы — число товаров суммой по её категориям', () => {
    const bottoms = rows().find((r) => r.kind === 'group' && r.key === 'BOTTOMS');
    expect(bottoms).toMatchObject({ count: 25, selectedCount: 0, expanded: false });
  });

  it('счётчик выбранного виден на СВЁРНУТОЙ группе', () => {
    const list = rows({ selected: ['BOTTOMS_JEANS', 'BOTTOMS_SKIRTS', 'TOPS_SHIRTS'] });
    expect(list.find((r) => r.kind === 'group' && r.key === 'BOTTOMS')).toMatchObject({
      selectedCount: 2,
      expanded: false,
    });
    expect(list.find((r) => r.kind === 'group' && r.key === 'TOPS')).toMatchObject({
      selectedCount: 1,
    });
    expect(list.find((r) => r.kind === 'group' && r.key === 'DRESSES')).toMatchObject({
      selectedCount: 0,
    });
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
    ]);
    expect(list.filter((r) => r.kind === 'category').every((r) => r.nested)).toBe(true);
  });

  it('тап по строке раскрывает и сворачивает', () => {
    const opened = toggleExpandedGroup([], 'BOTTOMS');
    expect(opened).toEqual(['BOTTOMS']);
    expect(rows({ expanded: opened }).some((r) => r.kind === 'category')).toBe(true);
    const closed = toggleExpandedGroup(opened, 'BOTTOMS');
    expect(closed).toEqual([]);
    expect(rows({ expanded: closed }).some((r) => r.kind === 'category')).toBe(false);
  });

  it('в раскрытой группе отмечены ровно выбранные атомики', () => {
    const list = rows({ expanded: ['BOTTOMS'], selected: ['BOTTOMS_JEANS'] });
    const picked = list.filter((r) => r.kind === 'category' && r.selected);
    expect(picked.map((r) => r.key)).toEqual(['BOTTOMS_JEANS']);
  });

  it('при открытии шторки раскрываются группы, где уже что-то выбрано', () => {
    expect(groupsWithSelection(CATEGORIES, ['BOTTOMS_JEANS', 'FOOTWEAR_BOOTS'])).toEqual([
      'BOTTOMS',
      'FOOTWEAR',
    ]);
    expect(groupsWithSelection(CATEGORIES, [])).toEqual([]);
  });
});

describe('поиск', () => {
  it('единственное число находит категорию (морфология из categorySearch)', () => {
    const list = rows({ query: 'платье' });
    expect(names(list)).toEqual(['Платья']);
    expect(list[0]).toMatchObject({ kind: 'category', groupName: 'Платья', nested: false });
  });

  it('группы уступают место плоскому списку: ни строк групп, ни строки сброса', () => {
    const list = rows({ query: 'обувь' }); // слово группы, не названия
    expect(list.every((r) => r.kind === 'category')).toBe(true);
    expect(names(list)).toEqual(['Ботинки и сапоги']);
    expect(list.map((r) => r.key)).not.toContain(ALL_ROW_KEY);
  });

  it('очистка поля возвращает группы', () => {
    expect(names(rows({ query: '' }))).toEqual([
      'Все категории',
      'Верх',
      'Низ',
      'Платья',
      'Обувь',
    ]);
  });

  it('совпадений нет — список пуст (экран подскажет другое слово)', () => {
    expect(rows({ query: 'велосипед' })).toEqual([]);
  });

  it('выбор в поиске виден: отмеченная категория приходит отмеченной', () => {
    const list = rows({ query: 'джинсы', selected: ['BOTTOMS_JEANS'] });
    expect(list[0]).toMatchObject({ key: 'BOTTOMS_JEANS', selected: true });
  });
});

describe('«Все категории» — сброс, а не категория', () => {
  it('горит, пока не выбрано ничего, и гаснет от любого выбора', () => {
    expect(rows()[0]).toMatchObject({ kind: 'all', selected: true });
    expect(rows({ selected: ['BOTTOMS_JEANS'] })[0]).toMatchObject({ selected: false });
  });

  it('несёт общее число товаров ленты', () => {
    expect(rows()[0]).toMatchObject({ count: 82 });
  });
});

describe('бэк без group_key (OTA раньше деплоя)', () => {
  it('атомики не теряются: плоский список строк вместо групп', () => {
    const list = shopCategoryRows({
      categories: CATEGORIES.map((c) => ({ ...c, group_key: null })),
      groups: GROUPS,
      selected: [],
      expanded: [],
      query: '',
    });
    expect(list.filter((r) => r.kind === 'group')).toHaveLength(0);
    expect(list.filter((r) => r.kind === 'category')).toHaveLength(CATEGORIES.length);
    expect(list.every((r) => r.kind !== 'category' || !r.nested)).toBe(true);
  });

  it('справочник групп ещё не приехал — то же самое, блок не пустеет', () => {
    const list = rows({ groups: [] });
    expect(list.filter((r) => r.kind === 'category')).toHaveLength(CATEGORIES.length);
  });
});

// ── Разметка шторки (чтение исходника) ────────────────────────────────────────────────────────

const SRC = join(__dirname, '..', '..', '..');
const stripComments = (s: string): string =>
  s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');
// С 03.10 блок категорий живёт телом `CategoryBody` редактора оси (`ShopAxisEditor`), который
// раскрывается на экране поиска под чипами: шторок осей больше нет (владелец: «всё в рамках
// одного экрана»). Строки групп остались как были; своего поля поиска у списка нет, потому что
// поле в шапке того же экрана уже ищет категорию по слову.
const SHEET = stripComments(readFileSync(join(SRC, 'components/shop/ShopAxisEditor.tsx'), 'utf8'));
const PANEL = stripComments(readFileSync(join(SRC, 'components/shop/ShopSearchPanel.tsx'), 'utf8'));
/** Разметка блока категорий: от тела категорий до тела размеров. */
const WHAT_BLOCK = SHEET.slice(SHEET.indexOf('function CategoryBody('), SHEET.indexOf('function SizeBody('));

describe('разметка блока «Что ищем»', () => {
  it('чипов в блоке категорий не осталось вовсе', () => {
    expect(WHAT_BLOCK.length).toBeGreaterThan(200);
    expect(WHAT_BLOCK).not.toMatch(/FilterChip/);
    expect(WHAT_BLOCK).not.toMatch(/styles\.chips/);
    // Кнопки «показать все» тоже нет: список раскрывается группами, а не порциями.
    expect(WHAT_BLOCK).not.toMatch(/показать все/i);
  });

  it('чипы остаются в остальных осях (размер, цена, детали, магазины)', () => {
    const rest = SHEET.slice(SHEET.indexOf('function SizeBody('));
    expect([...rest.matchAll(/<FilterChip/g)].length).toBeGreaterThanOrEqual(4);
  });

  it('оси правятся на экране поиска: ни шторок, ни второго поля ввода', () => {
    // Редактор оси и панель не знают про gorhom: чип раскрывает ось под собой, а не уводит в шторку.
    expect(SHEET).not.toMatch(/BottomSheet/);
    expect(PANEL).not.toMatch(/BottomSheet/);
    expect(SHEET).not.toMatch(/TextInput/);
    // Редактор стоит в панели под рядом чипов, выбор копится черновиком до одной кнопки.
    expect(PANEL).toMatch(/<RefineChips[\s\S]{0,600}<ShopAxisEditor/);
    expect(PANEL).toMatch(/<Button label=\{SEARCH_COPY\.show\(total\)\} onPress=\{onApply\}/);
    // С открытой клавиатурой первый тап по чипу обязан сработать, а не только спрятать клавиатуру.
    expect(PANEL).toMatch(/keyboardShouldPersistTaps="handled"/);
  });

  it('«Все категории» сбрасывает выбор категорий', () => {
    expect(WHAT_BLOCK).toMatch(/AllRow[\s\S]{0,120}patch\(\{ categories: \[\] \}\)/);
  });

  it('доступность: группа с состоянием раскрытия, категория чекбоксом, сброс радио-кнопкой', () => {
    expect(SHEET).toMatch(/accessibilityState=\{\{ expanded: row\.expanded \}\}/);
    expect(SHEET).toMatch(/accessibilityRole="checkbox"[\s\S]{0,120}checked: row\.selected/);
    expect(SHEET).toMatch(/accessibilityRole="radio"[\s\S]{0,120}selected: row\.selected/);
  });

  it('тач-таргет строки не ниже 44', () => {
    const min = /row: \{[\s\S]*?minHeight: (\d+)/.exec(SHEET)?.[1];
    expect(Number(min)).toBeGreaterThanOrEqual(44);
  });
});
