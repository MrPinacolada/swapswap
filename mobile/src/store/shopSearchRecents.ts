import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import { pushRecent, RECENTS_MAX } from '../lib/shopSearch';

/**
 * Недавние запросы поиска в лентах магазинов (02.10, холст экран 02). Живут ТОЛЬКО на
 * устройстве: текст запроса на сервер не уезжает ни в профиль, ни в телеметрию (legal 02.10),
 * а здесь он нужен ровно затем, чтобы повторить вчерашний «джинсы с принтом» одним тапом.
 * Пять строк, новые сверху, повтор поднимает строку наверх (`lib/shopSearch.pushRecent`).
 *
 * Стираются при удалении аккаунта (`ProfileScreen.onConfirmDelete`), выход из аккаунта их не
 * трогает (владелец 04.10): тот же человек вернётся к своим запросам. Следствие: другой
 * человек, вошедший на этом же устройстве, эти пять строк увидит (security 04.10 считал это
 * находкой M-3; чистка по смене пользователя не сделана).
 */
const KEY = 'swap.shop.searchRecents';

interface RecentsState {
  recents: string[];
  loaded: boolean;
  push: (q: string) => void;
  remove: (q: string) => void;
  clear: () => void;
}

function persist(list: string[]): void {
  AsyncStorage.setItem(KEY, JSON.stringify(list)).catch(() => undefined);
}

export const useShopSearchRecents = create<RecentsState>((set, get) => ({
  recents: [],
  loaded: false,
  push: (q) => {
    const next = pushRecent(get().recents, q);
    set({ recents: next });
    persist(next);
  },
  remove: (q) => {
    const next = get().recents.filter((x) => x !== q);
    set({ recents: next });
    persist(next);
  },
  clear: () => {
    set({ recents: [] });
    AsyncStorage.removeItem(KEY).catch(() => undefined);
  },
}));

/** Чтение диска при старте; мусор на диске (чужой формат) = пустой список, не падение. */
export function hydrateShopSearchRecents(): void {
  AsyncStorage.getItem(KEY)
    .then((raw) => {
      let list: string[] = [];
      if (raw) {
        try {
          const parsed: unknown = JSON.parse(raw);
          if (Array.isArray(parsed)) {
            list = parsed.filter((x): x is string => typeof x === 'string').slice(0, RECENTS_MAX);
          }
        } catch {
          list = [];
        }
      }
      // Успели набрать запрос до ответа диска: его не теряем, диск только дополняет.
      const cur = useShopSearchRecents.getState().recents;
      const merged = cur.length ? [...cur, ...list.filter((x) => !cur.includes(x))].slice(0, RECENTS_MAX) : list;
      useShopSearchRecents.setState({ recents: merged, loaded: true });
    })
    .catch(() => useShopSearchRecents.setState({ loaded: true }));
}

hydrateShopSearchRecents();
