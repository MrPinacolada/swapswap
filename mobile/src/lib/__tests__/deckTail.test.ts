/**
 * Темп догрузки (план ленты Ф2: три оставшиеся карточки) и хвост колоды (UX-гейт волны C).
 *
 * Модель ниже повторяет проводку экранов: дека просит страницу по `deckNeedsMore`, экран держит
 * замок «запрос в пути» и «дальше пусто» и кормит редьюсер хвоста. Сеть — очередь ответов,
 * которые приходят, когда тест скажет: так видно, что пустая дека в ожидании страницы рисует
 * скелетон, а не конец ленты, и что короткая страница не зацикливает запросы.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  DECK_PREFETCH_AT,
  deckNeedsMore,
  deckTailReduce,
  deckTailView,
  type DeckTail,
} from '../deckTail';

type Reply = { items: number } | 'error';

/** Колода + экран: сколько карточек в списке, где курсор, сколько запросов ушло. */
class DeckModel {
  total: number;
  cursor = 0;
  requests = 0;
  tail: DeckTail = 'more';
  private inFlight = false;
  private exhausted = false;
  private readonly replies: Reply[];

  constructor(firstPage: number, replies: Reply[]) {
    this.total = firstPage;
    this.replies = [...replies];
    this.tail = deckTailReduce(this.tail, { type: 'reset' });
    this.maybePrefetch();
  }

  get view(): 'card' | ReturnType<typeof deckTailView> {
    return this.cursor < this.total ? 'card' : deckTailView(this.tail);
  }

  swipe(): void {
    if (this.cursor >= this.total) throw new Error('нечего свайпать');
    this.cursor += 1;
    this.maybePrefetch();
  }

  /** Сервер ответил на запрос, который в пути. */
  respond(): void {
    if (!this.inFlight) throw new Error('запроса нет');
    this.inFlight = false;
    const r = this.replies.shift() ?? { items: 0 };
    if (r === 'error') {
      this.tail = deckTailReduce(this.tail, { type: 'error', quiet: false });
      return;
    }
    this.exhausted = r.items === 0;
    this.total += r.items;
    this.tail = deckTailReduce(this.tail, {
      type: 'page',
      fresh: r.items,
      exhausted: this.exhausted,
    });
    this.maybePrefetch(); // длина списка сменилась → эффект деки переспрашивает
  }

  retry(): void {
    this.request();
  }

  private maybePrefetch(): void {
    if (deckNeedsMore(this.total, this.cursor)) this.request();
  }

  private request(): void {
    if (this.inFlight || this.exhausted) return;
    this.inFlight = true;
    this.requests += 1;
    this.tail = deckTailReduce(this.tail, { type: 'fetch_start', quiet: false });
  }
}

describe('deckNeedsMore — просим при трёх оставшихся', () => {
  it('порог три, а не пять', () => {
    expect(DECK_PREFETCH_AT).toBe(3);
    expect(deckNeedsMore(10, 6)).toBe(false); // осталось 4
    expect(deckNeedsMore(10, 7)).toBe(true); // осталось 3
  });

  it('страница 10: вторая уходит ровно на седьмом свайпе', () => {
    const d = new DeckModel(10, [{ items: 10 }]);
    for (let i = 0; i < 6; i++) d.swipe();
    expect(d.requests).toBe(0);
    d.swipe();
    expect(d.requests).toBe(1);
  });
});

describe('хвост колоды: пустая дека в ожидании страницы — не конец ленты', () => {
  it('быстрый свайп обогнал медленную сеть: скелетон, потом карточки', () => {
    const d = new DeckModel(10, [{ items: 10 }]);
    for (let i = 0; i < 10; i++) d.swipe(); // ответ ещё не пришёл
    expect(d.view).toBe('loading');
    d.respond();
    expect(d.view).toBe('card');
  });

  it('конец ленты только после ответа «дальше пусто»', () => {
    const d = new DeckModel(10, [{ items: 0 }]);
    for (let i = 0; i < 10; i++) d.swipe();
    expect(d.view).toBe('loading');
    d.respond();
    expect(d.view).toBe('end');
  });

  it('упавшая догрузка: «Повторить», а не конец; повтор возвращает карточки', () => {
    const d = new DeckModel(3, ['error', { items: 5 }]);
    expect(d.requests).toBe(1); // 3 карточки — уже на пороге, запрос сразу
    for (let i = 0; i < 3; i++) d.swipe();
    d.respond();
    expect(d.view).toBe('failed');
    d.retry();
    expect(d.view).toBe('loading');
    d.respond();
    expect(d.view).toBe('card');
  });

  it('догрузка упала, пока карточки ещё есть: следующий свайп снова просит, хвост снова «в пути»', () => {
    const d = new DeckModel(3, ['error', { items: 0 }]);
    d.respond();
    expect(d.tail).toBe('failed');
    d.swipe();
    expect(d.requests).toBe(2);
    expect(d.tail).toBe('more');
  });
});

describe('короткие страницы (тонкий каталог, узкий фильтр, Kids): без зацикливания', () => {
  it('первая страница 2 < порога: один запрос, пустой ответ — конец, больше не просим', () => {
    const d = new DeckModel(2, [{ items: 0 }]);
    expect(d.requests).toBe(1);
    d.respond();
    d.swipe();
    d.swipe();
    expect(d.requests).toBe(1);
    expect(d.view).toBe('end');
  });

  it('цепочка коротких страниц 2 → 1 → 0: ровно по запросу на страницу', () => {
    const d = new DeckModel(2, [{ items: 1 }, { items: 0 }]);
    d.respond(); // +1, всё ещё ниже порога → следующий запрос
    expect(d.requests).toBe(2);
    d.respond(); // пусто
    expect(d.requests).toBe(2);
    for (let i = 0; i < 3; i++) d.swipe();
    expect(d.requests).toBe(2);
    expect(d.view).toBe('end');
  });
});

describe('deckTailReduce — события экрана', () => {
  it('фоновый переопрос конца (L26) не мигает скелетоном и не превращает конец в ошибку', () => {
    let t: DeckTail = 'end';
    t = deckTailReduce(t, { type: 'fetch_start', quiet: true });
    expect(t).toBe('end');
    t = deckTailReduce(t, { type: 'error', quiet: true });
    expect(t).toBe('end');
    t = deckTailReduce(t, { type: 'page', fresh: 0, exhausted: true });
    expect(t).toBe('end');
    // Новые вещи всё-таки пришли — хвост снова «дальше есть».
    t = deckTailReduce(t, { type: 'page', fresh: 3, exhausted: false });
    expect(t).toBe('more');
  });

  it('страница целиком из повторов не меняет хвост (решает следующий шаг)', () => {
    expect(deckTailReduce('more', { type: 'page', fresh: 0, exhausted: false })).toBe('more');
  });

  it('Shop: первая страница без next_cursor — конец наступит, когда карточки кончатся', () => {
    let t = deckTailReduce('failed', { type: 'reset' });
    t = deckTailReduce(t, { type: 'page', fresh: 0, exhausted: true });
    expect(deckTailView(t)).toBe('end');
  });

  it('без пропа хвоста дека ведёт себя по-старому: пусто = конец', () => {
    expect(deckTailView(undefined)).toBe('end');
  });
});

describe('проводка экранов (исходник)', () => {
  const read = (...p: string[]) => readFileSync(join(__dirname, '..', '..', ...p), 'utf8');

  it.each([
    ['screens/feed/FeedScreen.tsx', 'getFeedPage'],
    ['screens/shop/ShopFeedScreen.tsx', 'getShopFeed'],
  ])('%s: догрузка ждёт отправленные свайпы (до 400 мс) и только потом просит страницу', (file, fetcher) => {
    const src = read(...file.split('/'));
    const body = src.slice(src.indexOf('const loadMore = useCallback('));
    const wait = body.indexOf('.whenIdle(LOAD_MORE_SWIPE_WAIT_MS)');
    const fetch = body.indexOf(`${fetcher}({`);
    expect(wait).toBeGreaterThan(-1);
    expect(fetch).toBeGreaterThan(wait);
  });

  it.each([
    ['components/feed/SwipeDeck.tsx', 'items'],
    ['components/shop/ShopSwipeDeck.tsx', 'products'],
  ])('%s: порог догрузки общий, пустая дека смотрит на хвост', (file, list) => {
    const src = read(...file.split('/'));
    expect(src).toContain(`deckNeedsMore(${list}.length, cursor)`);
    expect(src).not.toMatch(/PREFETCH_AT = 5/);
    expect(src).toMatch(/deckTailView\(tail\)/);
  });

  it('client:deck_exhausted стреляет только на настоящем конце, не в ожидании страницы', () => {
    // Сама защёлка «один раз на опустошение» заперта в `feedEvents.test.ts` (`deckEndEdge`).
    const src = read('components', 'feed', 'SwipeDeck.tsx');
    expect(src).toMatch(/deckEndEdge\(exhaustedTracked\.current, \{/);
    expect(src).toMatch(/atEnd: items\.length > 0 && tailView === 'end'/);
    // Аналитика v2: общий ряд конца колоды — рядом со старым событием, той же защёлкой.
    expect(src).toMatch(
      /track\('client:deck_exhausted'\);\s*track\('client:deck_end', \{ feed: 'free' \}\);/,
    );
  });

  it('client:deck_end в Shop и Kids — только на настоящем конце колоды', () => {
    const deck = read('components', 'shop', 'ShopSwipeDeck.tsx');
    expect(deck).toMatch(/atEnd: divider == null && products\.length > 0 && tailView === 'end'/);
    expect(deck).toMatch(/if \(edge\.send\) onDeckEnd\?\.\(\);/);
    const screen = read('screens', 'shop', 'ShopFeedScreen.tsx');
    expect(screen).toMatch(/onDeckEnd=\{onDeckEnd\}/);
    expect(screen).toMatch(/track\('client:deck_end', \{ feed: deckEndFeed \}\)/);
  });
});
