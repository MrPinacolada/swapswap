/**
 * Куда ведёт тап по пушу. ЧИСТАЯ функция: `event_type` + `entity_id` → описание маршрута.
 *
 * ПОЧЕМУ ОПИСАНИЕ, А НЕ СРАЗУ `navigate()`. Тап по уведомлению приходит в двух совершенно разных
 * ситуациях: приложение живо (слушатель отвечает мгновенно) и приложение поднимается с нуля
 * (`getLastNotificationResponseAsync`, навигатор ещё не смонтирован). Решение «куда» одинаково в
 * обеих, а вот «как туда попасть» — разное: во втором случае надо дождаться готовности навигатора.
 * Разделив их, мы получаем то, что можно накрыть тестами целиком, без навигатора и без нативного
 * модуля: у роутинга нет ни одного импорта, и это сознательно.
 */

/** Куда ведём. Плоский union, а не пара «экран + параметры»: каждый вариант несёт ровно то, что
 *  нужно именно ему, и добавить новый нельзя, не обработав его в `pushRuntime`. */
export type PushRoute =
  /** История обращений — ответ команды. */
  | { kind: 'feedback' }
  /** Карточка события. */
  | { kind: 'event'; eventId: number }
  /** Экран товара: подешевевшая сохранённая или похожая на пропавшую; `taste` — пуш о вкусе
   *  (волна 3), уход в магазин с меткой `push_taste`. */
  | { kind: 'shopProduct'; productId: number; taste?: boolean }
  /** Лента магазинов — готовая фоновая примерка встаёт там первой карточкой. */
  | { kind: 'shops' }
  /** Лента «В твоём направлении» — пуш «Появилось под твой вкус». */
  | { kind: 'shopsStyle' }
  /** «Сегодня» — утренний образ, примерки, доступ и приют для всего незнакомого. */
  | { kind: 'today' }
  /** «Нить ответила» — экран Нити, ответ уже в переписке. */
  | { kind: 'stylist' }
  /** Коллаж мудборда готов или не собрался — результат мудборда. */
  | { kind: 'mood' };

/**
 * Маршрут по обезличенному конверту. Никогда не бросает и никогда не возвращает `undefined`:
 * незнакомое событие (бэк уехал вперёд клиента) ведёт на «Сегодня» — домашний экран, а не тупик.
 */
export function routeForPush(eventType: string, entityId: number | null): PushRoute {
  // Готовая фоновая примерка вещи — в ленту, где она ждёт первой карточкой.
  if (eventType === 'look:tryon_saved_ready') return { kind: 'shops' };
  // «Примерки снова есть» (SPEC-2, шаг 9) — в ленту, где примеряют сохранённое и новое.
  if (eventType === 'tryon:back') return { kind: 'shops' };
  // Утренний образ и готовая примерка — «Сегодня»: вид образа конверт не несёт.
  if (eventType.startsWith('today:') || eventType.startsWith('look:')) return { kind: 'today' };
  if (eventType.startsWith('stylist:')) return { kind: 'stylist' };
  if (eventType.startsWith('mood:')) return { kind: 'mood' };
  if (eventType === 'feedback:replied') return { kind: 'feedback' };
  // Без id карточку события не открыть — на «Сегодня».
  if (eventType.startsWith('event:')) {
    return entityId != null ? { kind: 'event', eventId: entityId } : { kind: 'today' };
  }
  // Пуши о вкусе (волна 3): «появилось» — лента в её направлении, «подешевело» — экран товара.
  if (eventType === 'shop:taste_new') return { kind: 'shopsStyle' };
  if (eventType === 'shop:taste_drop' && entityId != null && entityId > 0) {
    return { kind: 'shopProduct', productId: entityId, taste: true };
  }
  // Пуши по сохранённому (05.10): у товарных `entity_id` — товар; образ — лента магазинов.
  if (eventType.startsWith('shop:')) {
    return entityId != null && entityId > 0
      ? { kind: 'shopProduct', productId: entityId }
      : { kind: 'shops' };
  }
  // Доступ, «Telegram подключён», зачисление оплаты и всё незнакомое.
  return { kind: 'today' };
}
