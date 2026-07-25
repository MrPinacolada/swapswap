/**
 * Push notification copy registry (D-10). Push payloads are data-only `{event_type, entity_id}`
 * and carry NO personal data: no names, no item titles, no phone numbers. The app renders the
 * visible title/body locally from this registry, keyed by `event_type`. Same warm «ты» voice as
 * the rest of the app, no em dashes. When a new push event is added on the backend, mirror it
 * here in the SAME PR or it falls through to the generic copy below.
 *
 * Voice note: the text is deliberately vague about *which* item/person (it's PD-free); the user
 * taps through to the in-app screen (chat / deal / my items) to see the specifics over the wire.
 */

/** The data-only push event types the backend emits (mirror of the worker's PushEvent enum). */
export type PushEventType =
  | 'deal:requested'
  | 'deal:accepted'
  | 'deal:giver_confirmed'
  | 'deal:completed'
  | 'deal:cancelled'
  | 'item:moderated';

/** A moderation push needs the outcome to pick the right line; it rides in the data payload as
 * a sub-key (still PD-free: it's an enum, not content). */
export type ModerationOutcome = 'active' | 'rejected' | 'needs_review';

export interface PushCopy {
  title: string;
  body: string;
}

/** Static, per-event copy. `item:moderated` is resolved separately (it branches on outcome). */
const REGISTRY: Record<Exclude<PushEventType, 'item:moderated'>, PushCopy> = {
  // Someone tapped «Хочу забрать» on the recipient-owner's item.
  'deal:requested': {
    title: 'Хотят твою вещь',
    body: 'Кто-то рядом хочет её забрать. Загляни и выбери получателя.',
  },
  // The giver accepted this taker → they're chosen.
  'deal:accepted': {
    title: 'Тебя выбрали',
    body: 'Вещь твоя, если договоритесь о встрече. Открой чат сделки.',
  },
  // The giver pressed «Я отдала» → the receiver needs to confirm receipt.
  'deal:giver_confirmed': {
    title: 'Подтверди получение',
    body: 'Вещь отметили как переданную. Нажми «Я забрала», когда она у тебя.',
  },
  // The deal closed: points moved, item handed over.
  'deal:completed': {
    title: 'Вещь нашла хозяйку',
    body: 'Сделка завершена. Спасибо, что не дала вещи пылиться.',
  },
  // The deal fell through (cancel / no-show / cascade).
  'deal:cancelled': {
    title: 'Сделка отменилась',
    body: 'Эта сделка не состоялась. Баллы вернулись, вещь снова в ленте.',
  },
};

const MODERATION: Record<ModerationOutcome, PushCopy> = {
  active: {
    title: 'Вещь опубликована',
    body: 'Проверка пройдена, вещь уже в ленте у соседей.',
  },
  rejected: {
    title: 'Вещь не прошла проверку',
    body: 'Загляни в «Моя одежда» — там написано, что поправить.',
  },
  needs_review: {
    title: 'Вещь на ручной проверке',
    body: 'Смотрим её внимательнее. Как закончим, дадим знать.',
  },
};

const FALLBACK: PushCopy = {
  title: 'SWAP',
  body: 'Есть обновление по твоим вещам. Открой приложение.',
};

/**
 * Resolve the visible notification copy for a data-only push. `outcome` is only read for
 * `item:moderated`; everything else is a static lookup. Never throws — unknown event types
 * fall back to the generic line so a backend-ahead-of-client release still notifies.
 */
export function pushCopyFor(eventType: string, outcome?: string): PushCopy {
  if (eventType === 'item:moderated') {
    if (outcome === 'active' || outcome === 'rejected' || outcome === 'needs_review') {
      return MODERATION[outcome];
    }
    return MODERATION.active;
  }
  if (eventType in REGISTRY) {
    return REGISTRY[eventType as Exclude<PushEventType, 'item:moderated'>];
  }
  return FALLBACK;
}
