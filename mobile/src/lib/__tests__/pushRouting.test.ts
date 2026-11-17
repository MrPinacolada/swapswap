/**
 * Куда ведёт тап. Роутинг — единственное, что человек замечает в пуше после текста: увёл не туда —
 * и уведомление сработало против нас (человек открыл приложение и не нашёл то, ради чего открыл).
 */
import { routeForPush } from '../pushRouting';
import { knownPushEvents } from '../pushCopy';

describe('routeForPush', () => {
  it('волна 4: «Нить ответила» — экран Нити', () => {
    expect(routeForPush('stylist:answered', 12)).toEqual({ kind: 'stylist' });
  });

  it('волна 5: коллаж мудборда — результат мудборда', () => {
    for (const e of ['mood:ready', 'mood:failed']) {
      expect(routeForPush(e, 7)).toEqual({ kind: 'mood' });
    }
  });

  it('ответ команды ведёт в свои обращения', () => {
    expect(routeForPush('feedback:replied', 7)).toEqual({ kind: 'feedback' });
  });

  it('событие открывается по id, а без id уводит на «Сегодня»', () => {
    expect(routeForPush('event:updated', 12)).toEqual({ kind: 'event', eventId: 12 });
    expect(routeForPush('event:cancelled', null)).toEqual({ kind: 'today' });
  });

  it('утренний образ, готовая примерка и оплата ведут на «Сегодня»', () => {
    expect(routeForPush('today:ready', 5)).toEqual({ kind: 'today' });
    expect(routeForPush('today:week', 5)).toEqual({ kind: 'today' });
    expect(routeForPush('look:tryon_done', 9)).toEqual({ kind: 'today' });
    expect(routeForPush('look:tryon_failed', 9)).toEqual({ kind: 'today' });
    // billing:credited приходит без сущности (entity_id = 0 → null).
    expect(routeForPush('billing:credited', null)).toEqual({ kind: 'today' });
  });

  it('уже доставленные пуши Даром (`deal:*`, `item:*`) ведут на «Сегодня», экранов Даром нет', () => {
    expect(routeForPush('deal:accepted', 3)).toEqual({ kind: 'today' });
    expect(routeForPush('deal:message', 3)).toEqual({ kind: 'today' });
    expect(routeForPush('item:moderated:active', 8)).toEqual({ kind: 'today' });
    expect(routeForPush('item:watched', 8)).toEqual({ kind: 'today' });
  });

  it('незнакомое событие ведёт на «Сегодня» и не бросает', () => {
    expect(() => routeForPush('totally:new', 1)).not.toThrow();
    expect(routeForPush('totally:new', 1)).toEqual({ kind: 'today' });
    expect(routeForPush('', null)).toEqual({ kind: 'today' });
  });

  it('у каждого известного события есть маршрут, и это не «ничего»', () => {
    for (const e of knownPushEvents()) {
      expect(routeForPush(e, 1).kind).toBeTruthy();
    }
  });
});

describe('пуши по сохранённому в Shop (05.10)', () => {
  it('открывают товар из конверта, без товара — ленту магазинов', () => {
    expect(routeForPush('shop:price_drop', 42)).toEqual({ kind: 'shopProduct', productId: 42 });
    expect(routeForPush('shop:gone', 7)).toEqual({ kind: 'shopProduct', productId: 7 });
    expect(routeForPush('shop:gone', 0)).toEqual({ kind: 'shops' });
    expect(routeForPush('shop:price_drop', null)).toEqual({ kind: 'shops' });
    expect(routeForPush('shop:look', 0)).toEqual({ kind: 'shops' });
  });
});

describe('SPEC-2, шаг 9 — «снова доступно» и молчащим', () => {
  it('Нить — в чат, примерки — в ленту, образ недели — на «Сегодня»', () => {
    expect(routeForPush('stylist:back', 5)).toEqual({ kind: 'stylist' });
    expect(routeForPush('stylist:nudge', 5)).toEqual({ kind: 'stylist' });
    expect(routeForPush('stylist:nudge_item', 5)).toEqual({ kind: 'stylist' });
    expect(routeForPush('tryon:back', 5)).toEqual({ kind: 'shops' });
    expect(routeForPush('today:nudge', 5)).toEqual({ kind: 'today' });
  });
});

describe('волна 3 — фоновая примерка и пуши о вкусе', () => {
  it('готовая фоновая примерка ведёт в ленту магазинов, а не на «Сегодня»', () => {
    expect(routeForPush('look:tryon_saved_ready', 12)).toEqual({ kind: 'shops' });
  });

  it('«Появилось под твой вкус» — лента в её направлении, «Подешевело» — товар с меткой', () => {
    expect(routeForPush('shop:taste_new', 0)).toEqual({ kind: 'shopsStyle' });
    expect(routeForPush('shop:taste_drop', 42)).toEqual({ kind: 'shopProduct', productId: 42, taste: true });
    expect(routeForPush('shop:taste_drop', 0)).toEqual({ kind: 'shops' });
  });
});
