import { api } from './client';

/** Mirrors backend models/enums.FeedbackKind. */
// AI_IMAGE — «Пожаловаться на картинку» на кадре примерки (2.0, волна 1, требование Google Play).
export type FeedbackKind = 'BUG' | 'WISH' | 'OTHER' | 'AI_IMAGE';

/** Mirrors backend models/enums.FeedbackStatus — forward-only NEW → SEEN → DONE. */
export type FeedbackStatus = 'NEW' | 'SEEN' | 'DONE';

/**
 * Ответ команды на обращение.
 *
 * Автора здесь НЕТ и не будет: наружу личность модератора не отдаётся (контракт бэка). Не
 * заводить `author` / `moderator` / `user_name` даже «на будущее» — поле, которого нет в типе,
 * невозможно случайно отрисовать, а отрисованное имя человека из команды обратно не соберёшь.
 * На это стоит замок в `__tests__/feedbackThread.test.ts`.
 */
export interface FeedbackReply {
  id: number;
  text: string;
  created_at: string;
}

/**
 * Обращение целиком: то, что написала я, плюс то, что ответили.
 *
 * `replies` и `has_unread_reply` необязательны СОЗНАТЕЛЬНО. OTA доезжает до людей раньше деплоя
 * бэка (тот же перекос, что поймали на `/wardrobe/model`), поэтому старый ответ без этих полей
 * обязан читаться как «ответов пока нет», а не падать и не рисовать ложную точку.
 */
export interface FeedbackThread {
  id: number;
  kind: FeedbackKind;
  text: string;
  status: FeedbackStatus;
  created_at: string;
  resolved_at: string | null;
  replies?: FeedbackReply[];
  has_unread_reply?: boolean;
}

/** Размер страницы истории. Экран сравнивает с ним длину пришедшей страницы («короче — значит
 * последняя»), поэтому число обязано быть ОДНО — приём B-86 из публичного профиля. */
export const FEEDBACK_PAGE_SIZE = 20;

/** Свои обращения, новые сверху (offset-пагинация, как каталоги/история). */
export function listFeedback(page = 1): Promise<FeedbackThread[]> {
  return api<FeedbackThread[]>(`/feedback?page=${page}&limit=${FEEDBACK_PAGE_SIZE}`);
}

/**
 * Отметить прочтение ЭТОГО обращения (204). Курсор серверный — переживает переустановку и
 * второе устройство, поэтому локального «прочитано» мы не заводим вовсе.
 */
export function markFeedbackRead(id: number): Promise<void> {
  return api<void>(`/feedback/${id}/read`, { method: 'POST' });
}

/** D-72: «Написать нам» — submit a bug/wish. 201 → {id}. 429 feedback_quota_exceeded on flood;
 * 422 on empty/too-long text (surfaced as ApiClientError). app_version/platform are diagnostic. */
export function submitFeedback(input: {
  kind: FeedbackKind;
  text: string;
  appVersion?: string;
  platform?: 'IOS' | 'ANDROID';
}): Promise<{ id: number }> {
  return api<{ id: number }>('/feedback', {
    method: 'POST',
    body: JSON.stringify({
      kind: input.kind,
      text: input.text,
      app_version: input.appVersion,
      platform: input.platform,
    }),
  });
}
