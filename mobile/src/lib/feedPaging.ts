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

// ── Курсор решения (план ленты 25.09, Ф7, волна E) ──────────────────────────────────────────
// Сервер учится на каждом решении, но до экрана это доезжало только со следующей страницей —
// через 5–14 карточек. Теперь каждые два решения клиент оставляет на экране две ближайшие
// карточки (их фото уже прогреты) и просит сервер заменить всё, что за ними: хвост буфера
// пересортирован с учётом решений до этой секунды. Включается заголовком сервера
// X-Feed-Decision (флаг FEED_DECISION_CURSOR), без него клиент живёт как раньше.

/** Сколько решений между заменами буфера (план: задержка обучения ~2 карточки). */
export const DECISION_EVERY = 2;

/** Сколько карточек остаются на экране при замене: верхняя и та, что под ней. */
export const DECISION_KEEP = 2;

/** Размер замены: хватает до следующей замены с запасом, лишнего фото сеть не качает. */
export const DECISION_PAGE = 6;

/**
 * Индекс первой непросвайпнутой карточки. Свайпы идут строго по порядку, поэтому это место за
 * последней решённой карточкой списка — и так он сходится с декой даже после сброса ленты.
 */
export function deckIndexOf(items: readonly { id: number }[], decided: ReadonlySet<number>): number {
  for (let i = items.length - 1; i >= 0; i--) {
    const it = items[i];
    if (it && decided.has(it.id)) return i + 1;
  }
  return 0;
}

/** Пора ли менять буфер: курсор решения включён, решений с прошлой замены достаточно, и за
 *  оставляемыми карточками есть что менять. */
export function shouldReplace(
  enabled: boolean,
  decisionsSince: number,
  unswiped: number,
): boolean {
  return enabled && decisionsSince >= DECISION_EVERY && unswiped > DECISION_KEEP;
}

/**
 * Применить замену буфера. Остаётся всё до `keep` включительно — и не меньше двух карточек от
 * текущей: пока запрос летел, человек мог просвайпнуть дальше, и карточки на экране трогать
 * нельзя (иначе дека прыгнет). Хвост — страница сервера без того, что уже есть в списке.
 */
export function applyReplace<T extends { id: number }>(
  items: readonly T[],
  deckIndex: number,
  keep: readonly number[],
  page: readonly T[],
): T[] {
  let lastKeep = -1;
  for (const id of keep) lastKeep = Math.max(lastKeep, items.findIndex((it) => it.id === id));
  const keepEnd = Math.min(Math.max(lastKeep + 1, deckIndex + DECISION_KEEP), items.length);
  const kept = items.slice(0, keepEnd);
  const have = new Set(kept.map((it) => it.id));
  return [...kept, ...page.filter((it) => !have.has(it.id))];
}

/**
 * Склеить ответ на запрос замены с тем, что на экране: сервер заменил буфер — `applyReplace`,
 * не смог (колода пересобрана, лок занят) — это обычная страница по курсору, дописываем без
 * дублей, как догрузку.
 */
export function mergeFeedPage<T extends { id: number }>(
  items: readonly T[],
  decided: ReadonlySet<number>,
  keep: readonly number[],
  page: readonly T[],
  replaced: boolean,
): T[] {
  if (replaced) return applyReplace(items, deckIndexOf(items, decided), keep, page);
  const have = new Set(items.map((it) => it.id));
  return [...items, ...page.filter((it) => !have.has(it.id))];
}
