/** Bug #1: доставка логов с устройства. Прод-APK нем (Metro нет), Sentry = трансграничная ПД —
 * вместо этого шлём ошибки на свой бэк (POST /client-logs), они видны в логах Coolify рядом с
 * серверными («swap.client»). Fire-and-forget: сбой доставки никогда не ломает приложение. */
import * as Updates from 'expo-updates';
import { Platform } from 'react-native';

import { api } from '../api/client';

type Level = 'error' | 'warn' | 'info';

/**
 * Чем подписан лог: `<runtimeVersion>+<первые 8 символов updateId>`, например `0.1.1+a1b2c3d4`.
 *
 * ЗАЧЕМ ОБА. Прежний довод («одна сборка в обороте, не тянем ради этого зависимость») умер
 * 31.08.2026 вместе с выпуском 0.1.1: runtimeVersion = appVersion, поэтому линии 0.1.0 и 0.1.1
 * живут одновременно и OTA публикуется на обе (docs/operations/releasing.md). С пустым полем в
 * логе стояло `v=?`, и «баг в текущем бандле» было не отличить от «человек на старой сборке» —
 * а это разные решения: чинить и выкатывать OTA или ждать, пока установка обновится из стора.
 * `runtimeVersion` отвечает «какая нативная сборка», `updateId` — «какой JS-бандл поверх неё»
 * (в одну сборку за день уезжает несколько OTA, и падать может ровно последняя).
 *
 * Новой зависимости нет: `expo-updates` уже в бандле (`lib/appUpdate.ts`, `lib/otaReload.ts`),
 * и `registerForPush.ts` уже шлёт бэку runtimeVersion этим же способом.
 *
 * ФОРМАТ. Восемь символов updateId, а не весь UUID: поле у бэка `max_length=40` (а у соседней
 * ручки push — 20), и полный id (36) вместе с версией в 40 не влезает — старый бэк ответил бы
 * 422 и потерял ВЕСЬ батч крашей. Восьми хватает: бандлов на линию считанные штуки. Заодно это
 * не превращает каждую строку лога в простыню.
 *
 * ЕСЛИ ВЕРСИИ НЕТ — `dev`, а не исключение: в Expo Go и дев-клиенте expo-updates выключен и
 * `runtimeVersion` пуст (на этом же признаке стоит `appUpdate.ts`). Пустой `updateId` — не
 * ошибка, а «запущен встроенный бандл, OTA не применялась»; тогда версия идёт без суффикса.
 */
export function readAppVersion(): string {
  try {
    const runtime = Updates.runtimeVersion;
    if (!runtime) return 'dev';
    const bundle = Updates.updateId;
    return `${runtime}${bundle ? `+${bundle.slice(0, 8)}` : ''}`.slice(0, 40);
  } catch {
    // Крашрепортер не имеет права падать сам — тем более на чтении собственной подписи.
    return 'dev';
  }
}

/** Значение за время процесса не меняется, а лог шлётся из обработчика краша — не время ходить
 *  в нативный модуль на каждом флаше. */
let appVersion: string | null = null;

const queue: { level: Level; msg: string; at: string }[] = [];
let flushTimer: ReturnType<typeof setTimeout> | null = null;

function flush(): void {
  flushTimer = null;
  const events = queue.splice(0, 20);
  if (!events.length) return;
  appVersion ??= readAppVersion();
  api('/client-logs', {
    method: 'POST',
    body: JSON.stringify({
      events,
      app_version: appVersion,
      platform: Platform.OS,
    }),
  }).catch(() => undefined); // лог-канал не имеет права шуметь сам
}

/** Отправить строку лога на бэк (батчится ~2s, максимум 20 событий за POST). */
export function reportClient(level: Level, msg: string): void {
  // 4000 — кап схемы бэка (`_MAX_MSG` в `api/client_logs.py`), и с 03.09.2026 он же кап записи
  // в лог: столько же, сколько мы шлём. Длиннее — 422 на весь батч, короче — обрезанный стек.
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
