/**
 * Анкета «Твой мудборд» v4 — правила теста 4 (артефакт «Твой мудборд · тест 4», 18.11), без экранов.
 * Перенос поведения как есть (решение владельца: содержание и порядок теста не меняем):
 * - порядок стилей — 14 ядровых вперемешку, потом 14 остальных вперемешку, ставится один раз;
 * - слово стиля: первое нажатие «да», второе «нет», третье снимает;
 * - чипы вопроса: до `max` ответов, лишний вытесняет самый ранний; `max = 1` — замена;
 * - длины: «не ношу» — только отдельно; цвета «хочу» и «не надену» друг друга исключают.
 */
import type {
  Mood4Answers,
  Mood4Catalog,
  Mood4Limits,
  Mood4Mark,
  Mood4Patch,
} from '../types/style';

export const NOT_WORN = 'не ношу';
export const CORE_N = 14;
export const HEIGHT_MIN = 130;
export const HEIGHT_MAX = 210;

export type LimitListKey = 'skirt' | 'dress' | 'heel' | 'metal' | 'cwant' | 'cno';

function shuffle<T>(a: T[], rnd: () => number): T[] {
  const out = a.slice();
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(rnd() * (i + 1));
    const t = out[i] as T;
    out[i] = out[j] as T;
    out[j] = t;
  }
  return out;
}

/** Порядок показа: ядро вперемешку, затем остальные вперемешку (как `newState` теста). */
export function newOrder(catalog: Mood4Catalog, rnd: () => number = Math.random): string[] {
  const core = catalog.styles.filter((s) => s.core).map((s) => s.id);
  const rest = catalog.styles.filter((s) => !s.core).map((s) => s.id);
  return [...shuffle(core, rnd), ...shuffle(rest, rnd)];
}

/** Слово: нет → «да» → «нет» → снято. */
export function nextMark(cur: Mood4Mark | undefined): Mood4Mark | null {
  if (cur === 'yes') return 'no';
  if (cur === 'no') return null;
  return 'yes';
}

/** Чип вопроса «о себе»: снять, заменить (один ответ) или добавить, вытеснив самый ранний. */
export function toggleChoice(cur: string[], value: string, max: number): string[] {
  if (cur.includes(value)) return cur.filter((x) => x !== value);
  if (max === 1) return [value];
  const next = [...cur, value];
  return max > 0 && next.length > max ? next.slice(next.length - max) : next;
}

/** Чип границы → изменённые поля `lim` (цвета тянут за собой противоположный список). */
export function toggleLimit(
  lim: Mood4Limits,
  key: LimitListKey,
  value: string,
  single: boolean,
): Partial<Mood4Limits> {
  const cur = lim[key];
  let next: string[];
  if (cur.includes(value)) next = cur.filter((x) => x !== value);
  else if (single) next = [value];
  else if (value === NOT_WORN) next = [value];
  else next = [...cur.filter((x) => x !== NOT_WORN), value];
  const out: Partial<Mood4Limits> = { [key]: next };
  if (key === 'cwant') {
    const cno = lim.cno.filter((x) => !next.includes(x));
    if (cno.length !== lim.cno.length) out.cno = cno;
  }
  if (key === 'cno') {
    const cwant = lim.cwant.filter((x) => !next.includes(x));
    if (cwant.length !== lim.cwant.length) out.cwant = cwant;
  }
  return out;
}

/** Рост из поля ввода: пусто — снят, иначе целое в пределах теста, вне — `undefined` (не шлём). */
export function parseHeight(text: string): number | null | undefined {
  const t = text.trim();
  if (!t) return null;
  if (!/^\d{2,3}$/.test(t)) return undefined;
  const h = Number(t);
  return h >= HEIGHT_MIN && h <= HEIGHT_MAX ? h : undefined;
}

/** Ответ уже записанный локально поверх присланного сервером: та же логика, что `style_v4.merge`. */
export function applyPatch(a: Mood4Answers, p: Mood4Patch): Mood4Answers {
  const out: Mood4Answers = { ...a, lim: { ...a.lim } };
  if (p.order && !a.order.length) out.order = p.order;
  if (p.r) {
    const r = { ...a.r };
    for (const [id, v] of Object.entries(p.r)) {
      if (v == null) delete r[id];
      else r[id] = v;
    }
    out.r = r;
  }
  if (p.tok) {
    const tok = { ...a.tok };
    for (const [id, marks] of Object.entries(p.tok)) {
      const m = { ...(tok[id] ?? {}) };
      for (const [w, v] of Object.entries(marks)) {
        if (v == null) delete m[w];
        else m[w] = v;
      }
      tok[id] = m;
    }
    out.tok = tok;
  }
  if (p.q) out.q = { ...a.q, ...p.q };
  if (p.open !== undefined) out.open = p.open;
  if (p.lim) out.lim = { ...out.lim, ...p.lim };
  return out;
}

/** Две правки подряд одним телом: позднее побеждает, словари сливаются по ключу. */
export function mergePatches(a: Mood4Patch, b: Mood4Patch): Mood4Patch {
  const out: Mood4Patch = { ...a, ...b };
  if (a.r || b.r) out.r = { ...a.r, ...b.r };
  if (a.tok || b.tok) {
    const tok: NonNullable<Mood4Patch['tok']> = { ...a.tok };
    for (const [id, m] of Object.entries(b.tok ?? {})) tok[id] = { ...(tok[id] ?? {}), ...m };
    out.tok = tok;
  }
  if (a.q || b.q) out.q = { ...a.q, ...b.q };
  if (a.lim || b.lim) out.lim = { ...a.lim, ...b.lim };
  if (a.order && !b.order) out.order = a.order;
  return out;
}

/** С какого стиля продолжить: первый неотвеченный по её порядку, все отвечены — последний. */
export function resumeIndex(a: Mood4Answers): number {
  const i = a.order.findIndex((id) => a.r[id] == null);
  return i === -1 ? Math.max(0, a.order.length - 1) : i;
}

export function answeredCount(a: Mood4Answers): number {
  return a.order.filter((id) => a.r[id] != null).length;
}
