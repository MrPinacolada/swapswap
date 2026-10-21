/**
 * Ответы мудборда (волна 3, `14-wave3-spec.md` 2.9): пакетом на каждом шаге, через общую
 * очередь повторов — без связи ответы копятся на телефоне и уходят, когда связь вернулась.
 *
 * Ключ — по разделу ответа (доска, статусы, слова…): новое решение по тому же разделу вытесняет
 * ждущее старое (`RetryQueue.run`), а разные доски друг друга не трогают — сервер сливает доски
 * и статусы по ключу доски.
 */
import { putStyleAnswers } from '../api/style';
import { swipeQueue } from '../api/swipeQueue';
import type { StyleAnswersIn } from '../types/style';

export function sendAnswers(section: string, body: StyleAnswersIn): void {
  swipeQueue
    .run(`style:${section}`, async () => {
      await putStyleAnswers(body);
    })
    .catch(() => undefined);
}

/** Отправить всё, что ждёт, прежде чем собирать профиль. `false` — что-то так и не ушло (нет
 *  связи): собирать по неполным ответам нельзя, экран показывает «Собрать, когда будет связь». */
export async function settleAnswers(maxMs = 4000): Promise<boolean> {
  swipeQueue.flush();
  await swipeQueue.whenIdle(maxMs);
  return swipeQueue.size === 0;
}
