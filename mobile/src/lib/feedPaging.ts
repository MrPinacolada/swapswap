/**
 * Правила догрузки ленты Даром на клиенте (план ленты 25.09, H6 и L26). Чистый модуль: заперт
 * тестом `lib/__tests__/feedPaging.test.ts`, экран `FeedScreen` только зовёт.
 */

/** Жизнь серверной колоды Даром (`feed_deck_ttl_sec` = 1800 на бэке): курсор старше неё сервер
 * отдаёт уже по пересобранной колоде. */
export const DECK_TTL_MS = 30 * 60_000;

/** L26: как часто переспрашивать конец колоды, пока лента на экране (план: 60–120 с). */
export const EXHAUSTED_REPOLL_MS = 90_000;

/** H6: сколько раз подряд просить следующую страницу, если пришла целиком из показанного. */
export const MAX_DUPLICATE_HOPS = 3;

/**
 * H6: колода, которую держит клиент, пережила серверную — после такой паузы ленту надо
 * перечитать с начала, а не догружать по старому курсору. `backgroundAt = null` — фона не было.
 * Скачок часов назад (отрицательная пауза) перечитыванием не считается.
 */
export function deckStaleAfterPause(
  backgroundAt: number | null,
  now: number,
  ttlMs: number = DECK_TTL_MS,
): boolean {
  if (backgroundAt == null) return false;
  return now - backgroundAt > ttlMs;
}
