/** Bug #1: доставка логов с устройства. Прод-APK нем (Metro нет), Sentry = трансграничная ПД —
 * вместо этого шлём ошибки на свой бэк (POST /client-logs), они видны в логах Coolify рядом с
 * серверными («swap.client»). Fire-and-forget: сбой доставки никогда не ломает приложение. */
import { Platform } from 'react-native';

import { api } from '../api/client';

type Level = 'error' | 'warn' | 'info';

const queue: { level: Level; msg: string; at: string }[] = [];
let flushTimer: ReturnType<typeof setTimeout> | null = null;

function flush(): void {
  flushTimer = null;
  const events = queue.splice(0, 20);
  if (!events.length) return;
  api('/client-logs', {
    method: 'POST',
    body: JSON.stringify({
      events,
      // app_version: не тянем expo-constants ради одного поля на альфе (одна сборка в обороте)
      platform: Platform.OS,
    }),
  }).catch(() => undefined); // лог-канал не имеет права шуметь сам
}

/** Отправить строку лога на бэк (батчится ~2s, максимум 20 событий за POST). */
export function reportClient(level: Level, msg: string): void {
  queue.push({ level, msg: msg.slice(0, 4000), at: new Date().toISOString() });
  if (queue.length > 40) queue.splice(0, queue.length - 40); // не копим бесконечно офлайн
  flushTimer ??= setTimeout(flush, 2000);
}

/** Глобальный хук: фатальные JS-ошибки улетают на бэк ДО краша (насколько успеют). Вызывается
 * один раз из App.tsx; прежний хендлер сохраняется в цепочке. */
export function installGlobalErrorReporter(): void {
  const prev = ErrorUtils.getGlobalHandler();
  ErrorUtils.setGlobalHandler((e: unknown, isFatal?: boolean) => {
    const err = e instanceof Error ? `${e.name}: ${e.message}\n${e.stack ?? ''}` : String(e);
    reportClient('error', `${isFatal ? 'FATAL ' : ''}${err}`);
    flush(); // фатал — не ждём батч
    prev?.(e as Error, isFatal);
  });
}
