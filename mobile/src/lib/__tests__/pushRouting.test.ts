/**
 * Куда ведёт тап. Роутинг — единственное, что человек замечает в пуше после текста: увёл не туда —
 * и уведомление сработало против нас (человек открыл приложение и не нашёл то, ради чего открыл).
 */
import { routeForPush } from '../pushRouting';
import { knownPushEvents } from '../pushCopy';

describe('routeForPush', () => {
  it('волна 4: «Нить ответила» — экран Нити; без 2.0 — лента', () => {
    expect(routeForPush('stylist:answered', 12, { newAccent: true })).toEqual({ kind: 'stylist' });
    expect(routeForPush('stylist:answered', 12)).toEqual({ kind: 'feed' });
  });

  it('волна 5: коллаж мудборда — результат мудборда; без 2.0 — лента', () => {
    for (const e of ['mood:ready', 'mood:failed']) {
      expect(routeForPush(e, 7, { newAccent: true })).toEqual({ kind: 'mood' });
      expect(routeForPush(e, 7)).toEqual({ kind: 'feed' });
    }
  });

  it('все события сделок и чата ведут в сегмент «Сделки»', () => {
    for (const e of [
      'deal:requested',
      'deal:accepted',
      'deal:declined',
      'deal:giver_confirmed',
      'deal:completed',
      'deal:cancelled',
      'deal:reminder',
      'deal:request_expiring',
      'deal:resolved',
      'deal:post_dispute_resolved',
      'deal:message',
    ]) {
      expect(routeForPush(e, 42)).toEqual({ kind: 'deals' });
    }
  });

  it('ответ команды ведёт в свои обращения, а НЕ в сделки', () => {
    // Он лежит в категории «Сообщения» вместе с чатом, но экран у него другой; спутать эти два
    // легко именно потому, что категория одна.
    expect(routeForPush('feedback:replied', 7)).toEqual({ kind: 'feedback' });
  });

  it('события вещей ведут в «Мою одежду»', () => {
    for (const e of [
      'item:moderated:active',
      'item:moderated:rejected',
      'item:moderated:needs_review',
      'item:watched',
    ]) {
      expect(routeForPush(e, 5)).toEqual({ kind: 'myItems' });
    }
  });

  it('анонс свопа открывается по id, а без id уводит в ленту', () => {
    expect(routeForPush('event:updated', 12)).toEqual({ kind: 'event', eventId: 12 });
    expect(routeForPush('event:cancelled', null)).toEqual({ kind: 'feed' });
  });

  it('примерка и оплата ведут в гардероб', () => {
    expect(routeForPush('look:tryon_done', 3)).toEqual({ kind: 'wardrobe' });
    // billing:credited приходит без сущности (entity_id = 0 → null): это и есть «домашний экран
    // категории» из соглашения контракта.
    expect(routeForPush('billing:credited', null)).toEqual({ kind: 'wardrobe' });
  });

  it('при выключенном гардеробе не ведёт в несуществующий таб', () => {
    // Таб рендерится по фича-флагу; navigate в отсутствующий роут — это предупреждение в консоль
    // и человек, оставшийся там, где был.
    expect(routeForPush('look:tryon_done', 3, { wardrobeEnabled: false })).toEqual({ kind: 'feed' });
  });

  it('незнакомое событие ведёт в ленту и не бросает', () => {
    expect(() => routeForPush('totally:new', 1)).not.toThrow();
    expect(routeForPush('totally:new', 1)).toEqual({ kind: 'feed' });
    expect(routeForPush('', null)).toEqual({ kind: 'feed' });
  });

  it('у каждого известного события есть маршрут, и это не «ничего»', () => {
    for (const e of knownPushEvents()) {
      const route = routeForPush(e, 1);
      expect(route.kind).toBeTruthy();
    }
  });
});

describe('пуши по сохранённому в Shop (05.10)', () => {
  it('открывают товар из конверта, без товара — ленту', () => {
    expect(routeForPush('shop:price_drop', 42)).toEqual({ kind: 'shopProduct', productId: 42 });
    expect(routeForPush('shop:gone', 7)).toEqual({ kind: 'shopProduct', productId: 7 });
    expect(routeForPush('shop:gone', 0)).toEqual({ kind: 'feed' });
    expect(routeForPush('shop:price_drop', null)).toEqual({ kind: 'feed' });
    // Образ — свой экран (07.10).
    expect(routeForPush('shop:look', 0)).toEqual({ kind: 'shopLook' });
  });

  it('без Shop или без гардероба ведут в ленту, а не в незарегистрированный экран', () => {
    const off = { shopEnabled: false };
    expect(routeForPush('shop:look', 0, off)).toEqual({ kind: 'feed' });
    expect(routeForPush('shop:price_drop', 42, off)).toEqual({ kind: 'feed' });
    expect(routeForPush('shop:look', 0, { wardrobeEnabled: false })).toEqual({ kind: 'feed' });
  });
});

describe('SWAP 2.0: «Сегодня» (волна 1, §5.7)', () => {
  const on = { newAccent: true };

  it('утренний образ и готовая примерка ведут на «Сегодня»', () => {
    expect(routeForPush('today:ready', 5, on)).toEqual({ kind: 'today' });
    expect(routeForPush('today:week', 5, on)).toEqual({ kind: 'today' });
    expect(routeForPush('look:tryon_done', 9, on)).toEqual({ kind: 'today' });
    expect(routeForPush('look:tryon_failed', 9, on)).toEqual({ kind: 'today' });
  });

  it('без 2.0 примерка по-прежнему ведёт в гардероб, остальное не трогаем', () => {
    expect(routeForPush('look:tryon_done', 9)).toEqual({ kind: 'wardrobe' });
    expect(routeForPush('billing:credited', 0, on)).toEqual({ kind: 'wardrobe' });
    expect(routeForPush('shop:price_drop', 42, on)).toEqual({ kind: 'shopProduct', productId: 42 });
  });
});

describe('SWAP 2.0: волна 3 — фоновая примерка и пуши о вкусе', () => {
  const on = { newAccent: true };

  it('готовая фоновая примерка ведёт в ленту магазинов, а не на «Сегодня»', () => {
    expect(routeForPush('look:tryon_saved_ready', 12, on)).toEqual({ kind: 'shops' });
    expect(routeForPush('look:tryon_saved_ready', 12, { ...on, shopEnabled: false })).toEqual({ kind: 'today' });
  });

  it('«Появилось под твой вкус» — лента в её направлении, «Подешевело» — товар с меткой', () => {
    expect(routeForPush('shop:taste_new', 0, on)).toEqual({ kind: 'shopsStyle' });
    expect(routeForPush('shop:taste_drop', 42, on)).toEqual({ kind: 'shopProduct', productId: 42, taste: true });
    expect(routeForPush('shop:taste_drop', 0, on)).toEqual({ kind: 'feed' });
  });

  it('без Shop пуши о вкусе ведут в ленту', () => {
    const off = { ...on, shopEnabled: false };
    expect(routeForPush('shop:taste_new', 0, off)).toEqual({ kind: 'feed' });
    expect(routeForPush('shop:taste_drop', 42, off)).toEqual({ kind: 'feed' });
  });
});

describe('SWAP 2.0: волна 7 — Даром-пуши без экранов Даром', () => {
  it('уже доставленные `deal:*` и `item:*` в 2.0 ведут на «Сегодня»', () => {
    const on = { newAccent: true };
    expect(routeForPush('deal:accepted', 3, on)).toEqual({ kind: 'today' });
    expect(routeForPush('deal:message', 3, on)).toEqual({ kind: 'today' });
    expect(routeForPush('item:moderated:active', 8, on)).toEqual({ kind: 'today' });
    expect(routeForPush('item:watched', 8, on)).toEqual({ kind: 'today' });
  });

  it('в 1.x — как раньше: сделки и «Моя одежда»; ответ команды и офлайн-свопы не тронуты', () => {
    expect(routeForPush('deal:accepted', 3)).toEqual({ kind: 'deals' });
    expect(routeForPush('item:watched', 8)).toEqual({ kind: 'myItems' });
    expect(routeForPush('feedback:replied', 0, { newAccent: true })).toEqual({ kind: 'feedback' });
    expect(routeForPush('event:updated', 4, { newAccent: true })).toEqual({ kind: 'event', eventId: 4 });
  });
});
