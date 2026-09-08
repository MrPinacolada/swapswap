/**
 * Вариант A «Витрина» (docs/architecture/wardrobe-home-variants.md §4–§5): чистая логика главного
 * экрана гардероба — пороги раскрытия, фильтр одной сетки, колода разбора и вёдра телеметрии.
 *
 * Отдельным модулем от `lib/wardrobe.ts`, потому что тот про ТАКСОНОМИЮ (бакеты, полки, импорт
 * избранного), а тут про ЭКРАН. И потому, что всё здесь — чистые функции без React и без RN: их
 * держит jest (`__tests__/wardrobeHome.test.ts`), а пороги, которые никто не проверяет, разъезжаются
 * с доком на первой же правке вёрстки.
 *
 * Ни одно из чисел ниже человеку НЕ показывается (§2 спеки: «Ни одно из чисел не показывается
 * человеку») — они решают только, что появилось на экране.
 */
import { bucketOf, type WardrobeBucket } from './wardrobe';
import type { WardrobeItem } from '../types/wardrobe';

/** Постоянный фильтр одной сетки: всё · базовый шкаф · полка (`c<id>`, D-94) · импорт из
 *  избранного. `FEED` — поперечный срез (вещи чужие, но лежат в тех же шкафах), поэтому сумма
 *  бирок больше `total`; D-94 этот инвариант сломал раньше и по той же причине. */
export type WardrobeFilter = WardrobeBucket | 'ALL' | 'FEED' | `c${number}`;

/** От скольких вещей появляются бирки-фильтры. Ниже — интерфейс управления пустотой (§3 спеки:
 *  масонри с чипами как несущая конструкция отвергнута всеми линиями ресёрча). */
export const WARDROBE_CHIPS_FROM = 12;
/** От скольких вещей появляется строка поиска. Канон категории (Whering, Indyx) — но у них
 *  средний шкаф ~166 вещей, а у нас медиана 2; поиск по трём вещам был бы издевательством. */
export const WARDROBE_SEARCH_FROM = 30;
/** Своих вещей, ниже которых экран показывает материал, а не инвентарь. */
export const SEED_OWN_MAX = 2;
/** Своих вещей, от которых появляется вход «Разобрать»: чтобы сессия не кончалась за 15 секунд и
 *  не спрашивала про последнее (§2 спеки, persona-fit «просьба отдать последнее»). */
export const SORT_ENTRY_OWN_MIN = 4;
/** Карточек за один заход разбора. Кап — лекарство от «приложение заставляет работать». */
export const SORT_DECK_CAP = 8;
/** Своих вещей, от которых на главном имеет смысл строка про нехватку категории (D-125). */
export const DEFICIT_LINE_OWN_MIN = 3;

/** Состояние главного экрана для `client:wardrobe_home`. Три, а не два: «шкафа нет» и «шкаф
 *  заводится» — разные разговоры и разная разметка, и в замере их тоже надо различать. */
export type WardrobeHomeState = 'empty' | 'seed' | 'filled';

export function wardrobeHomeState(own: number, total: number): WardrobeHomeState {
  if (total === 0) return 'empty';
  return own <= SEED_OWN_MAX ? 'seed' : 'filled';
}

/**
 * Ведро размера для телеметрии. Строкой, а не числом: сырое число вещей — это уже профиль
 * человека, а ряд по нему всё равно пришлось бы бить на ведра при чтении (legal-gate D-60:
 * `user_id` в props запрещён, и мелкая гранулярность его заменяет).
 */
export function wardrobeSizeBucket(n: number): '0' | '1-2' | '3-5' | '6-11' | '12+' {
  if (n <= 0) return '0';
  if (n <= 2) return '1-2';
  if (n <= 5) return '3-5';
  if (n <= 11) return '6-11';
  return '12+';
}

/** FR-5: терминальные статусы публикации — после них вещь можно отдавать снова (инвариант «одна
 *  WardrobeItem — не более одной живой публикации»).
 *
 *  ЗЕРКАЛО `PUBLISH_TERMINAL_STATUSES` из `backend/app/services/wardrobe_service.py`. Разъезд
 *  этих двух множеств виден не как ошибка, а как странность: клиент предложит отдать вещь, а
 *  сервер ответит 409 «Эта вещь уже в ленте» — правим ОБА в одном PR (CLAUDE.md §1). */
const TERMINAL_ITEM_STATUS: ReadonlySet<string> = new Set([
  'REJECTED',
  'WITHDRAWN',
  'HANDED_OVER',
  'CHARITY_PENDING',
]);

/**
 * Есть ли у вещи ЖИВАЯ публикация. Гард строки «Отдать даром» в шторке: второй публикации одной
 * вещи не бывает, бэк отвечает 409 — но узнавать об этом из ошибки после заполненной формы
 * значит потратить минуту человека на заведомо отказанный запрос.
 *
 * `undefined`/`null`/пустая строка — «сервер не сказал», и это НЕ живая публикация: старый бэк
 * поля не шлёт, и молчание не должно прятать единственный мост в ленту.
 */
export function hasLivePublication(item: Pick<WardrobeItem, 'item_status'>): boolean {
  const st = item.item_status;
  if (st == null || st === '') return false;
  return !TERMINAL_ITEM_STATUS.has(st);
}

/** Своих вещей в шкафу. Считается ВЕЗДЕ по `source_type`, а не по `total`: 39% медианного шкафа —
 *  чужие снимки из избранного, годные для образов и не годные для отдачи (D-108). */
export function ownCount(items: readonly WardrobeItem[]): number {
  return items.filter((i) => i.source_type === 'OWN').length;
}

/**
 * Колода разбора: свои вещи, которые сервер счёл созревшими, старые первыми, не больше капа.
 *
 * Порядок — по `id` возрастанию, а НЕ по позиции в ответе. `created_at` в контракте шкафа нет
 * вовсе, а порядок выдачи «новые первыми» ломается легаси-сортировкой (`sort_order` у
 * переставленных вещей кладёт их ПОД непереставленные — см. §7 спеки). `id` — serial и монотонен
 * по времени добавления, то есть ровно то «по дате», которого требует persona-fit: первым
 * спрашиваем про самое давнее, а не про свежекупленное.
 *
 * `review_pending !== false` (а не `=== true`) — окно выката: `undefined` значит «бэк про разбор
 * ещё не знает», а там не разобрано вообще ничего, и каждая своя вещь честно кандидат.
 */
export function sortSessionDeck(
  items: readonly WardrobeItem[],
  cap: number = SORT_DECK_CAP,
): WardrobeItem[] {
  return items
    .filter((i) => i.source_type === 'OWN' && !i.given_away && i.review_pending !== false)
    .slice()
    .sort((a, b) => a.id - b.id)
    .slice(0, Math.max(0, cap));
}

/** Совпало ли название вещи с поисковым запросом. Вещь без названия не находится ничем, кроме
 *  пустого запроса, — и это честнее, чем показывать её на любой запрос. */
function matchesQuery(item: WardrobeItem, query: string): boolean {
  const q = query.trim().toLocaleLowerCase('ru');
  if (q === '') return true;
  return (item.title ?? '').toLocaleLowerCase('ru').includes(q);
}

/** Одна сетка, фильтр поверх — не контейнер (схождение Whering + Indyx, §3 спеки). */
export function filterWardrobeItems(
  items: readonly WardrobeItem[],
  filter: WardrobeFilter,
  query = '',
): WardrobeItem[] {
  return items.filter((i) => {
    if (!matchesQuery(i, query)) return false;
    if (filter === 'ALL') return true;
    if (filter === 'FEED') return i.source_type === 'FEED_ITEM';
    if (filter.startsWith('c')) return i.custom_category_id === Number(filter.slice(1));
    // Вещь на полке в базовом шкафу НЕ считается (D-94: категория у вещи одна, полка приоритетнее).
    return i.custom_category_id == null && bucketOf(i) === filter;
  });
}

/** Расписка итога разбора. Ненулевые строки в фиксированном порядке; оценок нет (§4 п.8: без
 *  геймификации — итог перечисляет сделанное и молчит про качество). */
export function sortSummaryLines(counts: {
  keep: number;
  give: number;
  later: number;
}): { key: 'keep' | 'give' | 'later'; text: string }[] {
  const rows: { key: 'keep' | 'give' | 'later'; text: string }[] = [];
  if (counts.keep > 0) rows.push({ key: 'keep', text: `Оставила себе — ${counts.keep}` });
  if (counts.give > 0) rows.push({ key: 'give', text: `Отдаю даром — ${counts.give}` });
  if (counts.later > 0) rows.push({ key: 'later', text: `Отложила — ${counts.later}` });
  return rows;
}
