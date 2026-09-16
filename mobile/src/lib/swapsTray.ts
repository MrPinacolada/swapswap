import type { Deal } from '../types/deal';
import { dealRole, isTerminalDeal } from './deal';
import { pluralRu } from './format';

/** Что лоток «Свопы» говорит о сделках, не открывая их (favorites-2026-09-15 §4б). */
export interface TraySummary {
  /** Всего сделок в ответе, включая завершённые. 0 → лоток подписан «Пока пусто». */
  total: number;
  /** «В работе» = все незавершённые, независимо от того, чей ход (уточнение ux-гейта раунда 3:
   *  на кадре C было пять живых строк против «2 в работе», правило нигде не было записано). */
  inWork: number;
  /** Входящие заявки на мои вещи (REQUESTED, я отдаю) — «ответить». */
  toAnswer: number;
  /** Отдающая отметила передачу, ход за мной (GIVER_CONFIRMED, я забираю) — «подтвердить». */
  toConfirm: number;
  /** Непрочитанные по живым сделкам, суммой. На завершённых чат уже квитанция, их не считаем. */
  unread: number;
  disputed: boolean;
  /** Пилюля у имени лотка: только ходы за мной, ответить + подтвердить. Непрочитанные и спор в
   *  число не входят: пилюля обещает «нужно нажать», а не «есть что почитать». */
  pill: number;
  /** Подпись под именем лотка, одной строкой через « · ». */
  subtitle: string;
  /** Самый срочный ход за мной: входящая заявка с наименьшим остатком окна (по `created_at`),
   *  иначе самое давнее «подтверди получение». Его строка раскрывается в лотке. */
  urgent: Deal | null;
  /** Сколько ходов за мной осталось за строкой `urgent` («и ещё N ›»). */
  moreCount: number;
}

const oldestBy = (rows: Deal[], key: 'created_at' | 'giver_confirmed_at'): Deal | null => {
  let best: Deal | null = null;
  let bestMs = Number.POSITIVE_INFINITY;
  for (const d of rows) {
    const raw = d[key];
    // Без даты (старый ответ сервера) сделка не выигрывает, но и не выпадает: если она одна,
    // строка всё равно нужна.
    const ms = raw ? new Date(raw).getTime() : Number.POSITIVE_INFINITY;
    if (best == null || ms < bestMs) {
      best = d;
      bestMs = ms;
    }
  }
  return best;
};

/** Считает лоток по списку `GET /deals?scope=all`. Чистая функция: та же арифметика в тесте и на
 *  экране. */
export function traySummary(deals: Deal[] | null, userId: number | null): TraySummary {
  const all = deals ?? [];
  const live = all.filter((d) => !isTerminalDeal(d.status));
  const answer = live.filter((d) => d.status === 'REQUESTED' && dealRole(d, userId) === 'giver');
  const confirm = live.filter(
    (d) => d.status === 'GIVER_CONFIRMED' && dealRole(d, userId) === 'receiver',
  );
  const unread = live.reduce((sum, d) => sum + Math.max(0, d.unread_count ?? 0), 0);
  const disputed = live.some((d) => d.status === 'DISPUTED');
  const pill = answer.length + confirm.length;

  const parts: string[] = [];
  if (all.length === 0) {
    parts.push('Пока пусто');
  } else if (live.length > 0) {
    parts.push(`${live.length} в работе`);
  } else {
    // Живых нет, но история есть: «0 в работе» читалось бы сбоем счётчика.
    const done = all.length;
    parts.push(`${done} ${pluralRu(done, 'завершённая', 'завершённые', 'завершённых')}`);
  }
  if (answer.length > 0) parts.push(`${answer.length} ответить`);
  if (confirm.length > 0) parts.push(`${confirm.length} подтвердить`);
  if (unread > 0) {
    parts.push(`${unread} ${pluralRu(unread, 'новое сообщение', 'новых сообщения', 'новых сообщений')}`);
  }
  if (disputed) parts.push('спор');

  const urgent = oldestBy(answer, 'created_at') ?? oldestBy(confirm, 'giver_confirmed_at');

  return {
    total: all.length,
    inWork: live.length,
    toAnswer: answer.length,
    toConfirm: confirm.length,
    unread,
    disputed,
    pill,
    subtitle: parts.join(' · '),
    urgent,
    moreCount: Math.max(0, pill - 1),
  };
}

/** «и ещё одно» / «и ещё N» под раскрытой строкой лотка. */
export function moreLabel(n: number): string {
  return n === 1 ? 'и ещё одно' : `и ещё ${n}`;
}
