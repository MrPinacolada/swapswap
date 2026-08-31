import { create } from 'zustand';

import { ApiClientError } from '../api/client';
import { listFeedback } from '../api/feedback';
import { hasUnreadReply, isHistoryUnsupported } from '../screens/feedback/feedbackThread';

/**
 * Непрочитанный ответ команды (D-72).
 *
 * Держим ФЛАГ, а не список: точке на пункте меню счётчик не нужен, а второй копией истории
 * пришлось бы синхронизировать всё, что делает экран. Истина живёт на сервере (`has_unread_reply`
 * считается по серверному курсору), поэтому локально мы её только отражаем.
 *
 * `unread === null` — «ещё не знаем»: точку не рисуем, пока не убедились, что она есть. Приём тот
 * же, что в `store/telegram`: мигающий у всех подряд бейдж хуже, чем бейдж, опоздавший на секунду.
 */
interface FeedbackUnreadState {
  unread: boolean | null;
  /** Бамп для открытого списка обращений: пришёл ответ — перечитать первую страницу. */
  signal: number;
  refresh: () => Promise<void>;
  /** Экран истории после успешного `/read` пересчитывает флаг по своему списку. */
  set: (v: boolean) => void;
  /** WS `feedback:replied` — ответ уже есть, ходить за ним не нужно, чтобы зажечь точку. */
  onReplied: () => void;
}

let tick = 0;

export const useFeedbackUnread = create<FeedbackUnreadState>((set) => ({
  unread: null,
  signal: 0,
  refresh: async () => {
    try {
      set({ unread: hasUnreadReply(await listFeedback(1)) });
    } catch (e) {
      // Ручки истории на сервере ещё нет (OTA приехала раньше бэка) — непрочитанного быть не
      // может по построению, и это не отказ. Всё остальное (сеть, 5xx, 401) оставляет прошлое
      // значение: гасить точку из-за пропавшей сети значит соврать, что ответ прочитан.
      if (e instanceof ApiClientError && isHistoryUnsupported(e.status)) set({ unread: false });
    }
  },
  set: (v) => set({ unread: v }),
  onReplied: () => {
    tick += 1;
    set({ unread: true, signal: tick });
  },
}));
