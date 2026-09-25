import { AppState } from 'react-native';

import { RetryQueue } from '../lib/retryQueue';
import { useConnectivity } from '../store/connectivity';

/**
 * Общая очередь решений по карточкам (L9): свайпы Даром и Shop. Механика и правила — в
 * `lib/retryQueue`; здесь только поводы повторить сразу, не дожидаясь backoff'а: связь
 * вернулась (стор `connectivity` выводит её из исхода наших же запросов) и приложение вышло на
 * передний план. Сам backoff-таймер работает и без них.
 */
export const swipeQueue = new RetryQueue();

useConnectivity.subscribe((s, prev) => {
  if (prev.offline && !s.offline) swipeQueue.flush();
});

AppState.addEventListener('change', (s) => {
  if (s === 'active') swipeQueue.flush();
});

/** Сколько ждать уже отправленные свайпы перед догрузкой страницы (план ленты, Ф2: до 400 мс). */
export const LOAD_MORE_SWIPE_WAIT_MS = 400;
