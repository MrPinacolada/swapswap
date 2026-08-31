/**
 * Правила экрана «Написать нам» с историей обращений (D-72, слайс «ответы команды»).
 *
 * Вынесено из экрана по той же причине, что `screens/profile/profileItems` и
 * `components/wardrobe/wardrobeRow`: это решения, а не вёрстка. Здесь три решения, каждое из
 * которых один раз уже ломали в этом коде на других экранах:
 *
 * 1. ВЕТКА ЭКРАНА. Их три с половиной, а не две. «Ещё грузим» не имеет права притворяться ни
 *    пустотой (иначе вернувшийся человек видит форму вместо своей переписки, а если он успел
 *    начать печатать — текст придётся выдёргивать у него из-под пальцев), ни ошибкой. Ровно
 *    этот баг чинили в публичном профиле (B-86, `profileGridState`), и повторять его на втором
 *    экране незачем.
 * 2. СТАТУСНАЯ СТРОКА. Молчание — главный источник ощущения «меня игнорируют», поэтому пока
 *    ответа нет, статус говорит словами. Как только ответ есть, строка исчезает: врезка с
 *    ответом сама по себе сообщает всё, а две реплики об одном рядом читаются как баг.
 * 3. КОГДА ГАСИТЬ НЕПРОЧИТАННОЕ. «Открыл список» ≠ «прочитал»: список показывает три строки
 *    своего текста и ни слова из ответа. Гасим на РАЗВОРАЧИВАНИИ карточки, у которой ответ есть.
 *
 * Модуль намеренно без единого рантайм-импорта (ни RN, ни api) — только типы контракта.
 */

import type { FeedbackKind, FeedbackReply, FeedbackThread } from '../../api/feedback';

// ── ветка экрана ────────────────────────────────────────────────────────────────────────────────

export type FeedbackScreenState =
  /** Первая страница ещё летит — скелетон-карточки по форме будущего списка. */
  | 'loading'
  /** История не приехала: сеть/сервер. Говорим словами и даём «Повторить». */
  | 'failed'
  /** Обращений нет (или бэк ещё не умеет их отдавать) — ровно сегодняшняя форма. */
  | 'compose'
  /** Есть что показать. */
  | 'list';

export interface FeedbackScreenInput {
  /** `null` — первой страницы ещё нет (ни успеха, ни отказа). */
  readonly threads: readonly unknown[] | null;
  /** Последняя попытка загрузить первую страницу закончилась отказом. */
  readonly failed: boolean;
}

/**
 * Порядок веток — это и есть правило: «ещё не приехало» не притворяется ни пустотой, ни
 * ошибкой, а отказ уступает уже показанному списку (неудачный перезаход не стирает историю с
 * экрана — тот же приём, что у pull-to-refresh в «Моей одежде»).
 */
export function feedbackScreenState(input: FeedbackScreenInput): FeedbackScreenState {
  if (input.threads == null) return input.failed ? 'failed' : 'loading';
  if (input.threads.length === 0) return 'compose';
  return 'list';
}

/**
 * Отказ, который значит «этой ручки на сервере ещё нет», а не «связь легла».
 *
 * OTA прилетает людям раньше деплоя бэка — на альфе это уже случалось (`/wardrobe/model`, 404).
 * Стена «не удалось загрузить» вместо рабочей формы была бы поломкой на ровном месте: писать нам
 * человек может и без истории. 404/405 → ведём себя как «истории нет» и показываем форму.
 */
export function isHistoryUnsupported(status: number): boolean {
  return status === 404 || status === 405;
}

// ── ответы и статус ─────────────────────────────────────────────────────────────────────────────

/** Ответы обращения, безопасно: старый бэк поля не пришлёт вовсе. */
export function threadReplies(thread: Pick<FeedbackThread, 'replies'>): readonly FeedbackReply[] {
  return thread.replies ?? [];
}

export function threadHasReply(thread: Pick<FeedbackThread, 'replies'>): boolean {
  return threadReplies(thread).length > 0;
}

/**
 * Что написано под своим текстом, пока ответа нет.
 *
 * Ответ есть → `null`: строку заменяет врезка, дублировать её словами не нужно.
 * DONE без единого ответа — край (старые строки, закрытые в CRM до появления ответов). Молчать
 * там нельзя: обращение обработано, и человек имеет право это увидеть.
 */
export function feedbackStatusLine(
  thread: Pick<FeedbackThread, 'status' | 'replies'>,
): string | null {
  if (threadHasReply(thread)) return null;
  switch (thread.status) {
    case 'NEW':
      return 'Отправлено. Скоро прочитаем.';
    case 'SEEN':
      return 'Прочитали — ответим, как разберёмся.';
    case 'DONE':
      return 'Учли, спасибо.';
    default:
      return null;
  }
}

/**
 * Что стоит в мета-строке карточки.
 *
 * Одно правило на разметку И на подпись для скринридера: разъехавшись, они дали бы незрячему
 * человеку не тот экран, что зрячему, и заметить это было бы некому. Ответа нет — статус
 * словами. Ответ есть и карточка свёрнута — «ответила» (иначе точка в профиле ведёт в список,
 * где визуально ничего не изменилось). Развёрнута — молчим: ниже стоит сама врезка.
 */
export function feedbackSummaryLine(input: {
  readonly thread: Pick<FeedbackThread, 'status' | 'replies'>;
  readonly expanded: boolean;
}): string | null {
  if (!threadHasReply(input.thread)) return feedbackStatusLine(input.thread);
  return input.expanded ? null : 'Команда SWAP ответила';
}

// ── непрочитанное ───────────────────────────────────────────────────────────────────────────────

/** Точка на пункте «Написать нам» в профиле: есть ли хоть одно обращение с непрочитанным ответом. */
export function hasUnreadReply(
  threads: readonly Pick<FeedbackThread, 'has_unread_reply'>[] | null,
): boolean {
  return (threads ?? []).some((t) => t.has_unread_reply === true);
}

/**
 * Звать ли `/feedback/{id}/read`.
 *
 * Три условия, и каждое несёт свой смысл: карточку именно РАЗВЕРНУЛИ (открытие списка ответа не
 * показывает), ответ в ней ЕСТЬ (нечего читать — нечего и отмечать), и он ещё НЕ прочитан
 * (курсор серверный, повторный вызов — лишний запрос на каждый тап по карточке).
 */
export function shouldMarkRead(input: {
  readonly expanding: boolean;
  readonly thread: Pick<FeedbackThread, 'replies' | 'has_unread_reply'>;
}): boolean {
  if (!input.expanding) return false;
  if (!threadHasReply(input.thread)) return false;
  return input.thread.has_unread_reply === true;
}

/** Снять «непрочитано» с одного обращения, не трогая остальные (ответ на успешный `/read`). */
export function markThreadRead<T extends { id: number; has_unread_reply?: boolean }>(
  threads: readonly T[] | null,
  id: number,
): T[] {
  return (threads ?? []).map((t) => (t.id === id ? { ...t, has_unread_reply: false } : t));
}

// ── виды обращений ──────────────────────────────────────────────────────────────────────────────

/**
 * Лейблы видов. Один список на форму и на карточку истории: в форме это выбор, в карточке — тег.
 * Разъехавшись, они дали бы человеку две разные подписи одному и тому же обращению.
 */
export const FEEDBACK_KINDS: readonly { readonly value: FeedbackKind; readonly label: string }[] = [
  { value: 'BUG', label: 'Что-то сломалось' },
  { value: 'WISH', label: 'Пожелание' },
  { value: 'OTHER', label: 'Другое' },
];

/** Подпись вида для тега на карточке. Незнакомый вид с нового бэка не роняет строку. */
export function feedbackKindLabel(kind: FeedbackKind): string {
  return FEEDBACK_KINDS.find((k) => k.value === kind)?.label ?? 'Другое';
}
