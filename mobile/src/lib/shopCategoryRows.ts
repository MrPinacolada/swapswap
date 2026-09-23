/**
 * Блок «Что ищем» шторки фильтров Shop: модель СТРОК (вариант H, владелец 22.09).
 *
 * Почему отдельный модуль, а не разметка внутри компонента: тридцать атомиков одним облаком
 * чипов занимали одиннадцать рядов и съедали весь первый экран шторки, то есть вместо выбора
 * человек получал стену. Строчная грамматика прячет атомики под десятком строк групп, но вся
 * арифметика такого списка (что во что вложено, сколько товаров в группе, сколько в ней
 * выбрано, что показывать при поиске) — чистая функция. Здесь она и живёт: jest в мобилке
 * компоненты не рендерит, и проверить строки можно только так.
 *
 * Поиск НЕ свой: `lib/categorySearch` уже умеет русскую морфологию и ищет по названию И по имени
 * группы (M-01). Вторая реализация разъехалась бы с первой ровно на том, на чём разъехался
 * подстрочный `includes` в пикере загрузки: «платье» не находило «Платья».
 *
 * Имя группы берётся из `GET /categories` (`CategoryCatalog.groups`) — того же справочника, что
 * строит пикер загрузки. `/shop/filters` отдаёт только `group_key`: второй копии русских имён в
 * контракте заводить нельзя, она разъедется с первой молча.
 */

import { searchCategories } from './categorySearch';
import type { CategoryGroup } from '../types/category';
import type { ShopFilterCategory } from '../types/shopApi';

/** Ключ строки «Все категории». Не ключ категории — ключи атомиков приходят с бэка в верхнем
 *  регистре, подчёркивания по краям с ними не столкнутся. */
export const ALL_ROW_KEY = '__all__';

export type ShopCategoryRow =
  /** Сброс категорий. Первая строка списка, «горит», когда не выбрано ничего. */
  | { kind: 'all'; key: string; selected: boolean; count: number }
  /** Тип-группа: сворачивается и раскрывается на месте. */
  | { kind: 'group'; key: string; name: string; count: number; selectedCount: number; expanded: boolean }
  /** Атомик: чекбокс, название, число товаров. `groupName` показываем только в поиске (там
   *  строки плоские и группа рядом не стоит), `nested` — строка под раскрытой группой. */
  | {
      kind: 'category';
      key: string;
      name: string;
      count: number;
      selected: boolean;
      groupName: string | null;
      nested: boolean;
    };

export interface ShopCategoryRowsParams {
  /** Атомики с товарами (`GET /shop/filters`), в порядке каталога. */
  categories: readonly ShopFilterCategory[];
  /** Справочник тип-групп (`GET /categories`), в порядке каталога. Пустой = ещё не приехал. */
  groups: readonly CategoryGroup[];
  selected: readonly string[];
  expanded: readonly string[];
  query: string;
}

/**
 * Строки блока. Есть текст в поиске — группы уступают место плоскому списку совпадений (иначе
 * человек ищет «платье», а ему отвечают свёрнутой строкой «Платья», и надо тапнуть ещё раз).
 * Пусто в поиске — строка сброса и строки групп, раскрытые лежат со своими атомиками следом.
 */
export function shopCategoryRows(p: ShopCategoryRowsParams): ShopCategoryRow[] {
  const selected = new Set(p.selected);
  const nameOfGroup = new Map(p.groups.map((g) => [g.key, g.name]));
  const query = p.query.trim();

  if (query.length > 0) {
    // `searchCategories` ищет и по имени группы, поэтому ему нужен непустой `group_key`; у
    // категории без группы (старый бэк, легаси-строка) подставляем пустую строку — она просто
    // не добавит совпадений.
    const searchable = p.categories.map((c) => ({ ...c, group_key: c.group_key ?? '' }));
    return searchCategories(searchable, p.groups, query).map((c) => ({
      kind: 'category',
      key: c.key,
      name: c.name,
      count: c.count,
      selected: selected.has(c.key),
      groupName: nameOfGroup.get(c.group_key) ?? null,
      nested: false,
    }));
  }

  const expanded = new Set(p.expanded);
  const rows: ShopCategoryRow[] = [
    {
      kind: 'all',
      key: ALL_ROW_KEY,
      selected: selected.size === 0,
      count: p.categories.reduce((n, c) => n + c.count, 0),
    },
  ];

  const grouped = new Set<string>();
  for (const g of p.groups) {
    const inGroup = p.categories.filter((c) => c.group_key === g.key);
    if (inGroup.length === 0) continue; // группа без товаров в этой ленте строки не получает
    for (const c of inGroup) grouped.add(c.key);
    const open = expanded.has(g.key);
    rows.push({
      kind: 'group',
      key: g.key,
      name: g.name,
      count: inGroup.reduce((n, c) => n + c.count, 0),
      selectedCount: inGroup.filter((c) => selected.has(c.key)).length,
      expanded: open,
    });
    if (!open) continue;
    for (const c of inGroup) {
      rows.push({
        kind: 'category',
        key: c.key,
        name: c.name,
        count: c.count,
        selected: selected.has(c.key),
        groupName: null,
        nested: true,
      });
    }
  }

  // Категории, для которых группы нет (справочник ещё не приехал, старый бэк без `group_key`,
  // забытый ключ) — плоскими строками в хвосте. Потерять их нельзя: без этой ветки блок на
  // старом бэке оказался бы пустым, а фильтровать было бы нечем.
  for (const c of p.categories) {
    if (grouped.has(c.key)) continue;
    rows.push({
      kind: 'category',
      key: c.key,
      name: c.name,
      count: c.count,
      selected: selected.has(c.key),
      groupName: null,
      nested: false,
    });
  }
  return rows;
}

/** Тап по строке группы: раскрыть или свернуть. Порядок остальных не меняется. */
export function toggleExpandedGroup(expanded: readonly string[], key: string): string[] {
  return expanded.includes(key) ? expanded.filter((k) => k !== key) : [...expanded, key];
}

/**
 * Какие группы раскрыть при ОТКРЫТИИ шторки: те, внутри которых уже что-то выбрано. Свёрнутая
 * строка про свой выбор говорит счётчиком, но правка выбора не должна начинаться с догадки,
 * где он лежит.
 */
export function groupsWithSelection(
  categories: readonly ShopFilterCategory[],
  selected: readonly string[],
): string[] {
  const chosen = new Set(selected);
  const keys: string[] = [];
  for (const c of categories) {
    const g = c.group_key;
    if (g == null || !chosen.has(c.key) || keys.includes(g)) continue;
    keys.push(g);
  }
  return keys;
}
