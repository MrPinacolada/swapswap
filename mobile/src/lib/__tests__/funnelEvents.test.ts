/**
 * Аналитика v2, волна 2: события воронок (`lib/funnelEvents.ts`). Ошибка здесь не видна ни на
 * одном экране: она проявляется в отчёте — открытие товара без источника или посчитанное дважды
 * при возврате на экран, значение вне серверного словаря (бэк роняет такое событие целиком,
 * `CLIENT_CLOSED_SCHEMAS`), чат без стороны сделки.
 */
import {
  chatOpenProps,
  emptyFeedSwipes,
  feedSwipeProps,
  freeDeckFeed,
  lookTryOnResultProps,
  OnceLatch,
  openKey,
  PRODUCT_OPEN_SOURCES,
  productOpenProps,
  shopDeckOpenSource,
  tryOnPhotoPickedProps,
} from '../funnelEvents';

describe('client:product_open — источник', () => {
  it('словарь ровно тот, что принимает бэк', () => {
    expect([...PRODUCT_OPEN_SOURCES].sort()).toEqual(
      [
        'deeplink',
        'favorites',
        'feed',
        'kids',
        'look',
        'push',
        'search',
        'store',
        'wardrobe',
        // Волна 3: карта знака и результат мудборда.
        'stars',
        'mood',
        // Волна 4: вещь магазина из образа Нити.
        'stylist',
      ].sort(),
    );
  });

  it('известный источник уходит как есть', () => {
    for (const source of PRODUCT_OPEN_SOURCES) {
      expect(productOpenProps(source)).toEqual({ source });
    }
  });

  it('нет параметра или он чужой — deeplink, а не дроп события', () => {
    expect(productOpenProps(undefined)).toEqual({ source: 'deeplink' });
    expect(productOpenProps(null)).toEqual({ source: 'deeplink' });
    expect(productOpenProps('')).toEqual({ source: 'deeplink' });
    expect(productOpenProps('tg_channel')).toEqual({ source: 'deeplink' });
    expect(productOpenProps(7)).toEqual({ source: 'deeplink' });
  });

  it('в props только источник: ни id товара, ни магазина', () => {
    expect(Object.keys(productOpenProps('feed'))).toEqual(['source']);
  });

  it('колода магазинной ленты: поиск сильнее ленты, без поиска — Shop или Kids', () => {
    expect(shopDeckOpenSource({ kids: false, searched: false })).toBe('feed');
    expect(shopDeckOpenSource({ kids: true, searched: false })).toBe('kids');
    expect(shopDeckOpenSource({ kids: false, searched: true })).toBe('search');
    expect(shopDeckOpenSource({ kids: true, searched: true })).toBe('search');
  });
});

describe('OnceLatch — один раз на открытие', () => {
  it('первый вызов с ключом — да, повтор (возврат на экран, второй прогон эффекта) — нет', () => {
    const latch = new OnceLatch();
    const key = openKey('ShopProduct-abc', 42);
    expect(latch.take(key)).toBe(true);
    expect(latch.take(key)).toBe(false);
    expect(latch.take(key)).toBe(false);
  });

  it('тот же маршрут с другим товаром (пуш поверх открытого) — новое открытие', () => {
    const latch = new OnceLatch();
    expect(latch.take(openKey('ShopProduct-abc', 1))).toBe(true);
    expect(latch.take(openKey('ShopProduct-abc', 2))).toBe(true);
    expect(latch.take(openKey('ShopProduct-abc', 1))).toBe(false);
  });

  it('другой маршрут с тем же товаром — тоже новое открытие', () => {
    const latch = new OnceLatch();
    expect(latch.take(openKey('ShopProduct-a', 1))).toBe(true);
    expect(latch.take(openKey('ShopProduct-b', 1))).toBe(true);
  });

  it('память ограничена: вытесняется самый старый ключ, свежие держатся', () => {
    const latch = new OnceLatch(2);
    expect(latch.take('a')).toBe(true);
    expect(latch.take('b')).toBe(true);
    expect(latch.take('c')).toBe(true); // `a` вытеснен
    expect(latch.take('b')).toBe(false);
    expect(latch.take('c')).toBe(false);
    expect(latch.take('a')).toBe(true);
  });

  it('ключ различает маршрут и предмет без склеек', () => {
    expect(openKey('r1', 23)).not.toBe(openKey('r12', 3));
  });
});

describe('client:tryon_photo_picked', () => {
  it('источник и предмет как есть, других ключей нет', () => {
    expect(tryOnPhotoPickedProps('gallery', 'item')).toEqual({ source: 'gallery', subject: 'item' });
    expect(tryOnPhotoPickedProps('gallery', 'product')).toEqual({
      source: 'gallery',
      subject: 'product',
    });
    expect(tryOnPhotoPickedProps('saved', 'look')).toEqual({ source: 'saved', subject: 'look' });
    expect(tryOnPhotoPickedProps('camera', 'look')).toEqual({ source: 'camera', subject: 'look' });
  });
});

describe('client:look_tryon_result_viewed', () => {
  it('целиком — partial: false', () => {
    expect(lookTryOnResultProps({ type: 'look:tryon_done', failedSlot: null })).toEqual({
      partial: false,
    });
  });

  it('не все вещи — partial: true по типу ивента или по названной вещи', () => {
    expect(lookTryOnResultProps({ type: 'look:tryon_partial', failedSlot: 'shoes' })).toEqual({
      partial: true,
    });
    expect(lookTryOnResultProps({ type: 'look:tryon_partial', failedSlot: null })).toEqual({
      partial: true,
    });
    expect(lookTryOnResultProps({ type: 'look:tryon_done', failedSlot: 'top' })).toEqual({
      partial: true,
    });
  });
});

describe('client:chat_open — сторона сделки', () => {
  it('роль уходит как есть', () => {
    expect(chatOpenProps('giver')).toEqual({ role: 'giver' });
    expect(chatOpenProps('receiver')).toEqual({ role: 'receiver' });
  });

  it('роль не известна — события нет (экран ждёт профиль)', () => {
    expect(chatOpenProps(null)).toBeNull();
  });
});

describe('client:session_end — свайпы по лентам', () => {
  it('пустой заход — нули по всем трём лентам', () => {
    expect(feedSwipeProps(emptyFeedSwipes())).toEqual({ sw_shop: 0, sw_kids: 0, sw_free: 0 });
  });

  it('ключи — имена лент с префиксом sw_', () => {
    expect(feedSwipeProps({ shop: 5, kids: 2, free: 9 })).toEqual({
      sw_shop: 5,
      sw_kids: 2,
      sw_free: 9,
    });
  });

  it('новый пустой счётчик — свежий объект, а не общий', () => {
    const a = emptyFeedSwipes();
    a.shop += 1;
    expect(emptyFeedSwipes().shop).toBe(0);
  });

  it('колода Даром: Kids только в режиме без живого Shop, остальное — free', () => {
    expect(freeDeckFeed('free')).toBe('free');
    expect(freeDeckFeed('kids')).toBe('kids');
    // Shop выключен на сервере: на позиции `main` экран показывает Даром.
    expect(freeDeckFeed('main')).toBe('free');
  });
});
