/**
 * Прогресс мудборда по всем шагам, а не только по доскам (владелец 21.10: «10 из 10 досок,
 * осталось 0», хотя вопросы после досок не отвечены). Шаги: 10 досок, затем статусы любимых
 * досок, слова и «не хочу», цвета, животное. Сервер хранит раздел целиком, даже пустой, поэтому
 * «пропустила» (пустой список, `animal: null`) отличается от «не дошла» (ключа нет).
 */
import type { StyleState } from '../types/style';

export type MoodStep = 'deck' | 'status' | 'words' | 'colors' | 'animal';

/** Шаги после колоды: статусы, слова и «не хочу», цвета, животное. */
const AFTER_DECK = 4;

export interface MoodProgress {
  done: number;
  total: number;
  /** С какого шага продолжать; `null` — всё отвечено, осталось собрать. */
  next: MoodStep | null;
}

export function moodProgress(s: Pick<StyleState, 'deck' | 'refine_deck' | 'answers'>): MoodProgress {
  const a = s.answers;
  const boards = a.boards ?? {};
  const decided = s.deck.filter((b) => boards[String(b.n)] != null).length;
  const deckDone = decided >= s.deck.length;
  const liked = [...s.deck, ...s.refine_deck].filter((b) => boards[String(b.n)] === 'like');
  // Статусы спрашиваются только про любимые доски; ни одной — шаг пройден сам собой.
  const statusDone = deckDone && liked.every((b) => a.status?.[String(b.n)] != null);
  const steps: [MoodStep, boolean][] = [
    ['status', statusDone],
    ['words', 'words' in a],
    ['colors', 'colors' in a],
    ['animal', 'animal' in a],
  ];
  const done = decided + steps.filter(([, ok]) => ok).length;
  const next = !deckDone ? 'deck' : (steps.find(([, ok]) => !ok)?.[0] ?? null);
  return { done, total: s.deck.length + AFTER_DECK, next };
}
