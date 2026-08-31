/**
 * Разбор входящего пуша в наш обезличенный конверт `{event_type, entity_id}` (D-129 п.2).
 *
 * ПОЧЕМУ ЭТО ОТДЕЛЬНАЯ ЧИСТАЯ ФУНКЦИЯ, А НЕ ДВЕ СТРОЧКИ В ОБРАБОТЧИКЕ. Одно и то же поле доезжает
 * до JS тремя разными путями, и все три реальны:
 *
 * 1. **Android/FCM.** `expo-notifications` кладёт в `content.data` РАСПАРСЕННЫЙ JSON из ключа
 *    `body` FCM-конверта (`NotificationData.body` → `JSONObject`, проверено в
 *    `android/.../model/NotificationData.kt`). То есть `{"event_type":…}` приезжает верхним
 *    уровнем — но только если бэк положил его именно в `body`.
 * 2. **iOS/APNs.** В `content.data` попадает весь payload без `aps`, то есть наши ключи опять
 *    верхним уровнем.
 * 3. **Локальный показ.** Уведомление, которое мы нарисовали сами через `scheduleNotificationAsync`
 *    (ветка, когда сервер прислал data-only без текста), несёт `data` ровно в том виде, в каком мы
 *    его туда положили.
 *
 * Плюс исторический шов: если бэк однажды положит конверт строкой в `data.body` (а не объектом),
 * без парсинга строки клиент молча потеряет РОВНО ту часть, ради которой всё делается. Поэтому
 * разбор терпимый, но не доверчивый: `entity_id` приводится к целому, `0` означает «сущности нет»
 * (соглашение из контракта §3) и превращается в `null`.
 *
 * ⚠️ Ничего, кроме этих двух полей, отсюда не читается и читаться не может: их там нет. Появится
 * третье поле — это правка D-129 и перечня передаваемых ПД, а не правка парсера.
 */

export interface PushEnvelope {
  eventType: string;
  /** `null`, если сущности нет (сервер шлёт `0`) или значение не разобралось в целое. */
  entityId: number | null;
}

function toEntityId(raw: unknown): number | null {
  const n = typeof raw === 'string' ? Number(raw) : raw;
  if (typeof n !== 'number' || !Number.isFinite(n)) return null;
  const id = Math.trunc(n);
  return id > 0 ? id : null; // 0 = «сущности нет», отрицательных не бывает
}

function readEnvelope(source: Record<string, unknown> | null | undefined): PushEnvelope | null {
  if (!source) return null;
  const eventType = source.event_type;
  if (typeof eventType !== 'string' || !eventType) return null;
  return { eventType, entityId: toEntityId(source.entity_id) };
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (typeof value === 'string') {
    try {
      const parsed: unknown = JSON.parse(value);
      return typeof parsed === 'object' && parsed !== null ? (parsed as Record<string, unknown>) : null;
    } catch {
      return null; // не JSON — значит не наш конверт, а чужая строка
    }
  }
  return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : null;
}

/**
 * Достать конверт из `notification.request.content.data`. Возвращает `null`, если это не наш пуш
 * (чужое уведомление, старый формат, мусор) — вызывающий обязан на этом остановиться, а не гадать.
 */
export function pushEnvelopeFrom(data: unknown): PushEnvelope | null {
  const top = asRecord(data);
  if (!top) return null;
  return readEnvelope(top) ?? readEnvelope(asRecord(top.body)) ?? readEnvelope(asRecord(top.data));
}
