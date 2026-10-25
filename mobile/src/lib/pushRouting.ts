/**
 * Куда ведёт тап по пушу. ЧИСТАЯ функция: `event_type` + `entity_id` → описание маршрута.
 *
 * ПОЧЕМУ ОПИСАНИЕ, А НЕ СРАЗУ `navigate()`. Тап по уведомлению приходит в двух совершенно разных
 * ситуациях: приложение живо (слушатель отвечает мгновенно) и приложение поднимается с нуля
 * (`getLastNotificationResponseAsync`, навигатор ещё не смонтирован). Решение «куда» одинаково в
 * обеих, а вот «как туда попасть» — разное: во втором случае надо дождаться готовности навигатора.
 * Разделив их, мы получаем то, что можно накрыть тестами целиком, без навигатора и без нативного
 * модуля: у роутинга нет ни одного импорта, и это сознательно.
 *
 * ⚠️ ПОЧЕМУ СДЕЛКА ВЕДЁТ В СПИСОК, А НЕ В ЧАТ. Маршрут `DealChat` принимает объект `Deal` целиком
 * (`navigation/types.ts`), а у нас на руках только `deal_id` — тащить сделку догрузкой из
 * обработчика тапа значит городить сеть в момент холодного старта, на самой плохой связи, ради
 * экрана, до которого от списка один тап. Ровно тот же приём уже принят для WS-тостов
 * (`ws/useRealtime.ts`): ведём в «Избранное» → сегмент «Сделки», где человека встречает счётчик на
 * нужной строке. Появится маршрут по `dealId` — здесь меняется одна ветка.
 */

/** Куда ведём. Плоский union, а не пара «экран + параметры»: каждый вариант несёт ровно то, что
 *  нужно именно ему, и добавить новый нельзя, не обработав его в `pushRuntime`. */
export type PushRoute =
  /** «Избранное» с сегментом «Сделки» — все события сделок и чата. */
  | { kind: 'deals' }
  /** «Моя одежда» — модерация, снятие, «твою вещь заметили». */
  | { kind: 'myItems' }
  /** Гардероб — примерка и зачисление (домашний экран категории «Примерка»). */
  | { kind: 'wardrobe' }
  /** История обращений — ответ команды. */
  | { kind: 'feedback' }
  /** Карточка офлайн-свопа. */
  | { kind: 'event'; eventId: number }
  /** Лента Shop с карточкой образа на ближайшем свайпе (пуш «Собрали образ», 05.10). */
  | { kind: 'shopLook' }
  /** Экран товара Shop: подешевевшая сохранённая или похожая на пропавшую (05.10); `taste` —
   *  пуш о вкусе (волна 3), уход в магазин с меткой `push_taste`. */
  | { kind: 'shopProduct'; productId: number; taste?: boolean }
  /** Волна 3: лента магазинов — готовая фоновая примерка встаёт там первой карточкой. */
  | { kind: 'shops' }
  /** Волна 3: лента «В твоём направлении» — пуш «Появилось под твой вкус». */
  | { kind: 'shopsStyle' }
  /** SWAP 2.0: «Сегодня» — утренний образ и готовая примерка образа дня, недели, входа. */
  | { kind: 'today' }
  /** Волна 4: «Нить ответила» — экран Нити, ответ уже в переписке. */
  | { kind: 'stylist' }
  /** Волна 5: коллаж мудборда готов или не собрался — результат мудборда, он покажет итог. */
  | { kind: 'mood' }
  /** Лента — домашний экран и приют для всего незнакомого. */
  | { kind: 'feed' };

export interface RouteOptions {
  /** Таб гардероба рендерится по фича-флагу (`lib/wardrobe`); при выключенном его в баре НЕТ, и
   *  `navigate('Wardrobe')` уводит в никуда. Тогда ведём в ленту, а не в несуществующий таб. */
  wardrobeEnabled?: boolean;
  /** Экраны Shop зарегистрированы только под `SHOP_FEED` (`RootNavigator`): без него пуши `shop:*`
   *  ведут в ленту, а не в несуществующий маршрут (tester 07.10, L-1). */
  shopEnabled?: boolean;
  /** SWAP 2.0 (`08-wave1-spec.md` §5.7): `today:*` и примерка образа ведут на «Сегодня». */
  newAccent?: boolean;
}

/**
 * Маршрут по обезличенному конверту. Никогда не бросает и никогда не возвращает `undefined`:
 * незнакомое событие (бэк уехал вперёд клиента) ведёт в ленту — это домашний экран, из которого
 * человек доберётся куда угодно, а не тупик.
 */
export function routeForPush(
  eventType: string,
  entityId: number | null,
  { wardrobeEnabled = true, shopEnabled = true, newAccent = false }: RouteOptions = {},
): PushRoute {
  // 2.0: утренний образ и готовая примерка — «Сегодня». Вид образа конверт не несёт (в нём только
  // маршрут), поэтому `look:*` целиком: примерка своих образов из конструктора в 2.0 тоже начинается
  // с «Сегодня», а Шкаф — соседняя вкладка.
  // Волна 3: готовая фоновая примерка вещи — в ленту, где она ждёт первой карточкой.
  if (newAccent && eventType === 'look:tryon_saved_ready') {
    return shopEnabled ? { kind: 'shops' } : { kind: 'today' };
  }
  if (newAccent && (eventType.startsWith('today:') || eventType.startsWith('look:'))) {
    return { kind: 'today' };
  }
  // Волна 4: ответ Нити. Без 2.0 экрана нет — в ленту, как всё незнакомое.
  if (eventType.startsWith('stylist:')) return newAccent ? { kind: 'stylist' } : { kind: 'feed' };
  // Волна 5: коллаж мудборда. Без 2.0 экрана нет — в ленту.
  if (eventType.startsWith('mood:')) return newAccent ? { kind: 'mood' } : { kind: 'feed' };
  // Волна 6: доступ на 30 дней — «Сегодня»: там плашка конца срока и «доступ закончился».
  if (eventType.startsWith('access:')) return newAccent ? { kind: 'today' } : { kind: 'feed' };
  // «Telegram подключён»: профиль открывается с «Сегодня» одним касанием, своего маршрута нет.
  if (eventType === 'tg:linked') return newAccent ? { kind: 'today' } : { kind: 'feed' };

  // Ответ команды на обращение живёт в «Сообщениях» вместе с чатом, но экран у него свой.
  if (eventType === 'feedback:replied') return { kind: 'feedback' };

  // Все сделки, включая чат и споры: одна дверь — сегмент «Сделки». Модерация, «заметили», снятие
  // — «Моя одежда». В 2.0 экранов Даром нет (волна 7, 2.3): уже доставленный пуш ведёт на «Сегодня».
  if (eventType.startsWith('deal:')) return newAccent ? { kind: 'today' } : { kind: 'deals' };
  if (eventType.startsWith('item:')) return newAccent ? { kind: 'today' } : { kind: 'myItems' };

  // Анонс офлайн-свопа. Без id карточку не открыть — уводим в ленту, где анонс живёт плашкой.
  if (eventType.startsWith('event:')) {
    return entityId != null ? { kind: 'event', eventId: entityId } : { kind: 'feed' };
  }

  // Примерка и зачисление оплаты. `billing:credited` приходит без сущности (`entity_id = 0`) —
  // это и есть случай «домашний экран категории» из соглашения контракта §3.
  if (eventType.startsWith('look:') || eventType.startsWith('billing:')) {
    return wardrobeEnabled ? { kind: 'wardrobe' } : { kind: 'feed' };
  }

  // Пуши по сохранённому в Shop (05.10). Образ — свой экран (07.10), примерять его без гардероба
  // негде; у остальных `entity_id` — товар, который открыть.
  if (eventType.startsWith('shop:') && !shopEnabled) return { kind: 'feed' };
  if (eventType === 'shop:look') return wardrobeEnabled ? { kind: 'shopLook' } : { kind: 'feed' };
  // Пуши о вкусе (волна 3): «появилось» — лента в её направлении, «подешевело» — экран товара.
  if (eventType === 'shop:taste_new') return newAccent ? { kind: 'shopsStyle' } : { kind: 'feed' };
  if (eventType === 'shop:taste_drop' && entityId != null && entityId > 0) {
    return { kind: 'shopProduct', productId: entityId, taste: true };
  }
  if (eventType.startsWith('shop:')) {
    return entityId != null && entityId > 0
      ? { kind: 'shopProduct', productId: entityId }
      : { kind: 'feed' };
  }

  return { kind: 'feed' };
}
