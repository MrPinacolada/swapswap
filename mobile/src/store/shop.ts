import { create } from 'zustand';

import { getFavoritesUnseen, markFavoritesSeen } from '../api/shop';
import { SHOP_FEED } from '../lib/shopFeed';
import { unseenReduce } from '../lib/shopUnseen';
import type { UnseenAction } from '../lib/shopUnseen';

/**
 * Состояние SWAP Shop, живущее между экранами (D-0.36):
 * - счётчик непросмотренных сохранённых товаров — бейдж на сердце в баре (D-0.21). Растёт от
 *   ответа сервера на свайп вправо, гаснет входом на вкладку «Избранное»;
 * - «ушла на сайт магазина»: экран товара запоминает товар перед `Linking.openURL`, а лента
 *   при следующем возвращении приложения на передний план показывает плашку «<Название> осталось
 *   в сохранённых, если передумаешь» (кадр 9). Один раз на уход: плашка забирает запись.
 *
 * Все действия — no-op при выключенном `SHOP_FEED`: сеть не дёргаем, бейдж не рисуем.
 */
export interface ShopReturn {
  productId: number;
  title: string;
  photo: string | null;
}

/** D-0.47: последнее решение «в гардероб / из гардероба», сделанное на экране товара. */
export interface ShopWardrobeNote {
  productId: number;
  inWardrobe: boolean;
}

interface ShopState {
  unseenCount: number;
  /** Товар, ради которого приложение ушло в браузер; `null` — нечего показывать. */
  pendingReturn: ShopReturn | null;
  /** Порядковый номер ухода: лента убирает товар из колоды и по нему отличает новый уход от
   *  старого, даже если id совпал. */
  outSeq: number;
  /** D-0.47: последнее решение про шкаф и его порядковый номер. Пара «значение + счётчик» — тот
   *  же приём, что у `pendingReturn`/`outSeq`: колода чинит свою карточку по счётчику и не
   *  перечитывает ленту ради одного булева. */
  lastWardrobe: ShopWardrobeNote | null;
  wardrobeSeq: number;
  /** Порядковый номер «колоду надо перечитать» (05.10): товар вернули в ленту с полки «Мимо»,
   *  а колода Shop живёт своим состоянием и на фокус не перечитывается. */
  feedReloadSeq: number;
  dispatchUnseen: (action: UnseenAction) => void;
  /** Свежий счётчик с сервера (вход в приложение / возврат из фона). */
  refreshUnseen: () => Promise<void>;
  /** Вход на вкладку «Избранное»: локально 0 сразу, серверу `POST /favorites/seen`. */
  markSeen: () => void;
  /** Экран товара: ушли к магазину. */
  noteOut: (product: { id: number; title: string; photo: string | null }) => void;
  /** Экран товара: товар лёг в гардероб или ушёл оттуда — колоде есть что поправить у себя. */
  noteWardrobe: (productId: number, inWardrobe: boolean) => void;
  /** Лента: забрать запись об уходе (плашка показана). */
  takeReturn: () => ShopReturn | null;
  /** Полка «Мимо»: товар вернулся в ленту, колоде перечитаться. */
  reloadFeed: () => void;
}

export const useShop = create<ShopState>((set, get) => ({
  unseenCount: 0,
  pendingReturn: null,
  outSeq: 0,
  lastWardrobe: null,
  wardrobeSeq: 0,
  feedReloadSeq: 0,
  reloadFeed: () => set({ feedReloadSeq: get().feedReloadSeq + 1 }),
  dispatchUnseen: (action) => set({ unseenCount: unseenReduce(get().unseenCount, action) }),
  refreshUnseen: async () => {
    if (!SHOP_FEED) return;
    try {
      const count = await getFavoritesUnseen();
      set({ unseenCount: unseenReduce(get().unseenCount, { type: 'server', count }) });
    } catch {
      // Бейдж — не критичный сигнал: остаёмся при последнем известном числе.
    }
  },
  markSeen: () => {
    if (!SHOP_FEED) return;
    if (get().unseenCount !== 0) set({ unseenCount: 0 });
    // Идемпотентно и fire-and-forget: гашение не должно зависеть от сети, а повтор безвреден.
    void markFavoritesSeen().catch(() => undefined);
  },
  noteOut: (product) =>
    set({
      pendingReturn: { productId: product.id, title: product.title, photo: product.photo },
      outSeq: get().outSeq + 1,
    }),
  noteWardrobe: (productId, inWardrobe) =>
    set({ lastWardrobe: { productId, inWardrobe }, wardrobeSeq: get().wardrobeSeq + 1 }),
  takeReturn: () => {
    const cur = get().pendingReturn;
    if (cur) set({ pendingReturn: null });
    return cur;
  },
}));
