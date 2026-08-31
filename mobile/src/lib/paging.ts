/**
 * Общие правила offset-пагинации списков. Ни одного импорта — ни RN, ни api.
 *
 * Жили в `screens/profile/profileItems` (B-86, грид чужого профиля) и переехали сюда, когда за
 * тем же понадобился второй экран (история обращений, D-72). Скопировать их было бы ровно тем
 * дефектом, который в этом коде уже ловили замком в `wardrobeRow.test`: две копии одного правила
 * расходятся молча. `profileItems` их ре-экспортирует, поэтому старые импорты и их тесты живы.
 */

export interface LoadMoreInput {
  /** Запрос страницы уже летит. */
  readonly loading: boolean;
  /** Прошлая страница пришла короткой — дальше ничего нет. */
  readonly exhausted: boolean;
  /** Первая страница ещё не приехала (или приехала пустой) — догружать нечего. */
  readonly loaded: number | null;
}

/**
 * `onEndReached` у FlatList стреляет пачкой за один импульс скролла, поэтому «летит ли запрос»
 * обязано читаться синхронно (на экране — ref, не state: setState к следующему выстрелу применить
 * не успеет). Здесь заперто само правило, а экран через него и ходит.
 */
export function canLoadMore(input: LoadMoreInput): boolean {
  if (input.loading || input.exhausted) return false;
  return input.loaded != null && input.loaded > 0;
}

/** Страница короче размера страницы (в том числе пустая) — дальше пусто, больше не спрашиваем. */
export function isLastPage(received: number, pageSize: number): boolean {
  return received < pageSize;
}

/**
 * Приклеить страницу к списку, отбросив уже показанные элементы.
 *
 * Дубли тут не гипотетические: пагинация offset'ная, а список живёт своей жизнью — пока человек
 * листает, содержимое первой страницы сдвигается. Дубль — это не только вторая карточка, но и
 * падение FlatList на повторяющемся ключе.
 */
export function appendUniquePage<T extends { id: number }>(
  current: readonly T[] | null,
  page: readonly T[],
): T[] {
  const seen = new Set((current ?? []).map((it) => it.id));
  return [...(current ?? []), ...page.filter((it) => !seen.has(it.id))];
}
