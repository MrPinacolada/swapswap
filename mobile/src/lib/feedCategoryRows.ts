/**
 * Блок «Что ищешь?» шторки фильтров ленты Даром: модель СТРОК (вариант H, владелец 22.09 —
 * «H вариант фильтров применим ко всем лентам»).
 *
 * Тот же приём, что в `lib/shopCategoryRows`: поиск по каталогу + строки тип-групп, свёрнутые по
 * умолчанию, раскрытая группа показывает свои атомики. Отдельный модуль, а не общий с Shop, по
 * двум причинам, и обе про контракт, а не про вкус:
 *
 *  1. Лента Даром фильтруется по `category_ids` — ЧИСЛОВЫМ id (`GET /items/feed`), тогда как
 *     Shop по строковым ключам атомиков. Общий тип строки пришлось бы параметризовать ключом и
 *     хранить оба варианта, чтобы одна лента не начала слать чужой идентификатор молча.
 *  2. Чисел товаров у Даром нет: `/items/feed` их не отдаёт и отдавать не должен (лента считается
 *     под гео-скоупом человека). Строка без числа — не обеднённая строка Shop, а другая строка:
 *     справа у неё только счётчик выбранного.
 *
 * Строка группы, как и в Shop, ТОЛЬКО раскрывается: выбор живёт на атомиках. Чекбокс у группы
 * пробовали (владелец 23.09: «не понял зачем в даром ленте чекбоксы, сделай как в shop») — две
 * тач-зоны в одной строке и два уровня выбора читались хуже, чем экономия тапа.
 *
 * Выбор уезжает в `category_ids` — ИДЕНТИФИКАТОРЫ атомиков, а не параметром `groups`: бэк
 * складывает `groups` и `category_ids` через И (`app/api/items.py`, base_where), и две ручки
 * разом дали бы пустую выдачу ровно тогда, когда человек выбрал группу и атомик из другой, —
 * тихо и необъяснимо. (`groups` остаётся у режима SWAP Kids: это не фильтр, а лента.)
 *
 * Поиск НЕ свой: `lib/categorySearch` уже умеет русскую морфологию и ищет по названию И по имени
 * группы (M-01). Второй матчинг разъехался бы с первым молча.
 */

import { searchCategories } from './categorySearch';
import type { Category, CategoryGroup } from '../types/category';

/** Ключ строки «Всё». Не ключ категории: у атомиков ключи без подчёркиваний по краям. */
export const FEED_ALL_ROW_KEY = '__all__';

export type FeedCategoryRow =
  /** Сброс. Первая строка списка, «горит», когда не выбрано ничего. */
  | { kind: 'all'; key: string; selected: boolean }
  /** Тип-группа: сворачивается и раскрывается на месте. Счётчик — выбранное внутри. */
  | { kind: 'group'; key: string; name: string; selectedCount: number; expanded: boolean }
  /** Атомик: чекбокс, название. `groupName` показываем только в поиске (там строки плоские и
   *  группа рядом не стоит), `nested` — строка под раскрытой группой. */
  | {
      kind: 'category';
      key: string;
      id: number;
      name: string;
      selected: boolean;
      groupName: string | null;
      nested: boolean;
    };

export interface FeedCategoryRowsParams {
  /** Атомики каталога (`GET /categories`), в порядке каталога. */
  categories: readonly Category[];
  /** Справочник тип-групп того же каталога. Пустой = ещё не приехал. */
  groups: readonly CategoryGroup[];
  /** Выбранные id атомиков (то, что уедет в `category_ids`). */
  selected: readonly number[];
  expanded: readonly string[];
  query: string;
}

/**
 * Строки блока. Есть текст в поиске — группы уступают место плоскому списку совпадений (иначе
 * человек ищет «платье», а ему отвечают свёрнутой строкой «Платья», и надо тапнуть ещё раз).
 * Пусто в поиске — строка сброса и строки групп, раскрытые лежат со своими атомиками следом.
 */
export function feedCategoryRows(p: FeedCategoryRowsParams): FeedCategoryRow[] {
  const selected = new Set(p.selected);
  const nameOfGroup = new Map(p.groups.map((g) => [g.key, g.name]));
  const query = p.query.trim();

  if (query.length > 0) {
    return searchCategories(p.categories, p.groups, query).map((c) => ({
      kind: 'category',
      key: c.key,
      id: c.id,
      name: c.name,
      selected: selected.has(c.id),
      groupName: nameOfGroup.get(c.group_key) ?? null,
      nested: false,
    }));
  }

  const expanded = new Set(p.expanded);
  const rows: FeedCategoryRow[] = [
    { kind: 'all', key: FEED_ALL_ROW_KEY, selected: selected.size === 0 },
  ];

  const grouped = new Set<number>();
  for (const g of p.groups) {
    const inGroup = p.categories.filter((c) => c.group_key === g.key);
    if (inGroup.length === 0) continue; // группы без категорий в каталоге строки не получают
    for (const c of inGroup) grouped.add(c.id);
    const open = expanded.has(g.key);
    rows.push({
      kind: 'group',
      key: g.key,
      name: g.name,
      selectedCount: inGroup.filter((c) => selected.has(c.id)).length,
      expanded: open,
    });
    if (!open) continue;
    for (const c of inGroup) {
      rows.push({
        kind: 'category',
        key: c.key,
        id: c.id,
        name: c.name,
        selected: selected.has(c.id),
        groupName: null,
        nested: true,
      });
    }
  }

  // Атомики, для которых группы в справочнике нет (забытый ключ, старый бэк) — плоскими строками
  // в хвосте. Потерять их нельзя: фильтровать по ним было бы нечем, а молчащая строка каталога
  // выглядит как пропавшая категория.
  for (const c of p.categories) {
    if (grouped.has(c.id)) continue;
    rows.push({
      kind: 'category',
      key: c.key,
      id: c.id,
      name: c.name,
      selected: selected.has(c.id),
      groupName: null,
      nested: false,
    });
  }
  return rows;
}

/** Тап по строке атомика. */
export function toggleCategory(selected: readonly number[], id: number): number[] {
  return selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id];
}

/** Тап по строке группы: раскрыть или свернуть. Порядок остальных строк не меняется. */
export function toggleExpandedGroup(expanded: readonly string[], key: string): string[] {
  return expanded.includes(key) ? expanded.filter((k) => k !== key) : [...expanded, key];
}

/**
 * Какие группы раскрыть при ОТКРЫТИИ шторки: те, внутри которых уже что-то выбрано. Свёрнутая
 * строка про свой выбор говорит счётчиком, но правка выбора не должна начинаться с догадки,
 * где он лежит.
 */
export function groupsWithSelection(
  categories: readonly Category[],
  selected: readonly number[],
): string[] {
  const chosen = new Set(selected);
  const keys: string[] = [];
  for (const c of categories) {
    if (!chosen.has(c.id) || keys.includes(c.group_key)) continue;
    keys.push(c.group_key);
  }
  return keys;
}

/**
 * Шкалы размеров для ВЫБРАННЫХ категорий (D-52). Раньше секция «Мой размер» открывалась по
 * выбранной тип-группе; выбор стал атомарным, и шкалы честнее брать у самих атомиков: «Обувь» →
 * обувная, «Верх» + «Низ» → одна одёжная, «Сумки» → никакой, и секции просто нет.
 */
export function scalesForCategories(
  categories: readonly Category[],
  selected: readonly number[],
): string[] {
  const chosen = new Set(selected);
  const scales: string[] = [];
  for (const c of categories) {
    if (!chosen.has(c.id) || c.size_scale == null || scales.includes(c.size_scale)) continue;
    scales.push(c.size_scale);
  }
  return scales;
}

/**
 * Обрезать выбранные размеры до тех, что ещё показываются. Снятая категория забирает с собой
 * свою шкалу, и оставшийся от неё размер был бы невидимым фильтром: лента пуста, а снять нечем.
 */
export function pruneSizes(sizes: readonly string[], allowed: readonly string[]): string[] {
  const codes = new Set(allowed);
  return sizes.filter((s) => codes.has(s));
}
