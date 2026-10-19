import type { LookReactionOut, Reaction, TodayAlternative, TodayOut } from '../types/today';
import { api } from './client';

/** «Сегодня» (волна 1, §5): открытие дня — рендер при открытии, один в сутки. */
export function openToday(): Promise<TodayOut> {
  return api<TodayOut>('/today', { method: 'POST' });
}

export function getTodayAlternatives(): Promise<TodayAlternative[]> {
  return api<TodayAlternative[]>('/today/alternatives');
}

export function notePushRow(action: 'shown' | 'dismissed' | 'enabled'): Promise<void> {
  return api<void>('/today/push-row', { method: 'POST', body: JSON.stringify({ action }) });
}

/** «Нравится / Не очень» на образе входа, дня или недели; `null` — «Отменить». */
export function reactToLook(
  lookId: number,
  reaction: Reaction | null,
  reasons: string[] = [],
): Promise<LookReactionOut> {
  return api<LookReactionOut>(`/wardrobe/looks/${lookId}/reaction`, {
    method: 'POST',
    body: JSON.stringify({ reaction, reasons }),
  });
}
