import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useIsFocused, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import Animated, { Easing, LinearTransition, ReduceMotion } from 'react-native-reanimated';

import { ApiClientError } from '../../api/client';
import { getIncomingRequests, getMyDeals, requestItem, withdrawDeal } from '../../api/deals';
import { getFavoriteEntries, removeFavorite } from '../../api/favorites';
import { getShopMissed, reclaimShopMissed, unfavoriteProduct } from '../../api/shop';
import { swipeQueue } from '../../api/swipeQueue';
import { getMissed, reclaimMissed, swipeRight } from '../../api/swipes';
import { AcceptCard } from '../../components/deals/AcceptCard';
import type { AcceptCardHandle } from '../../components/deals/AcceptCard';
import { DealItemSheet } from '../../components/deals/DealItemSheet';
import type { DealItemHandle } from '../../components/deals/DealItemSheet';
import { FavoriteDetailSheet } from '../../components/favorites/FavoriteDetailSheet';
import type { FavoriteDetailHandle } from '../../components/favorites/FavoriteDetailSheet';
import { FavoriteFeedCard } from '../../components/favorites/FavoriteFeedCard';
import { GhostRow, LIST_GAP, SavedRow } from '../../components/favorites/SavedRow';
import type { RowFrame } from '../../components/favorites/SavedRow';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { MissedShelf } from '../../components/favorites/MissedShelf';
import {
  CartTray,
  SHOP_FIXTURE,
  ShopCard,
  ShopLayerSheet,
  shopMissedFixture,
  SwapsQuietLine,
} from '../../components/favorites/ShopPreview';
import type { ShopFixture } from '../../components/favorites/ShopPreview';
import { SwapsTray } from '../../components/favorites/SwapsTray';
import { LayerWordmark } from '../../components/feed/LayerWordmark';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { entryItems } from '../../lib/favoriteEntries';
import { SHOP_PREVIEW } from '../../lib/favoritesLayout';
import { haptics } from '../../lib/haptics';
import { LAYER_SIZE } from '../../lib/layerWordmark';
import { hoursLeftInWindow, MISSED_URGENT_HOURS } from '../../lib/missedWindow';
import { itemTile, mergeMissed } from '../../lib/missedTiles';
import type { MissedTile } from '../../lib/missedTiles';
import { askPushPrimer } from '../../lib/pushPrimer';
import { SHOP_FEED } from '../../lib/shopFeed';
import { traySummary } from '../../lib/swapsTray';
import { useTabBarInset } from '../../navigation/FloatingTabBar';
import type { RootStackParamList } from '../../navigation/types';
import { useChatBridge } from '../../store/chat';
import { confirmDialog } from '../../store/dialog';
import { useDeals } from '../../store/deals';
import { useFavoritesSignal } from '../../store/favorites';
import { useShop } from '../../store/shop';
import { useFeedSignal } from '../../store/feed';
import { usePoints } from '../../store/points';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, easeOut, font, space } from '../../theme';
import type { Deal } from '../../types/deal';
import type { FavoriteEntry, FavoriteItem, FavoriteProduct } from '../../types/favorite';

type Nav = NativeStackNavigationProp<RootStackParamList>;

/** Строки одного списка (приём с сентинелами, как у групп сделок). */
type Row =
  | { kind: 'tray' }
  | { kind: 'empty' }
  | { kind: 'savedHeader'; count: number }
  | { kind: 'savedHint' }
  /** Сохранённая вещь: карточка, а с отправленной заявкой корешок на её месте. Один вид строки и
   *  один ключ на оба состояния: переход карточка ↔ корешок ведёт `SavedRow` внутри той же
   *  ячейки, а не размонтированием. */
  | { kind: 'saved'; item: FavoriteItem; claim: SentClaim | null }
  /** D-0.36 (экран 17): сохранённый товар магазина в том же списке, по времени сохранения. Та же
   *  карточка-стекло, ручка «Смотреть», заявок и корешков у него нет. */
  | { kind: 'savedProduct'; product: FavoriteProduct }
  | { kind: 'missedHeader'; count: number }
  | { kind: 'missed' }
  /** Слой Shop (превью, `SHOP_PREVIEW`): корзина вместо лотка, свопы тихой строкой, карточки
   *  магазинов, своя полка «Мимо». */
  | { kind: 'cartTray' }
  | { kind: 'swapsQuiet' }
  | { kind: 'shopCard'; item: ShopFixture }
  | { kind: 'shopMissed' };

/** Заявка, отправленная из карточки, пока корешок на её месте. `index` — где стояла карточка:
 *  если список перечитается раньше, чем корешок погаснет, он встанет на то же место. */
interface SentClaim {
  item: FavoriteItem;
  dealId: number;
  index: number;
  cancelling: boolean;
}

/** Призрак уходящей строки: что рисовать и где (в координатах контейнера списка). */
interface Ghost {
  key: number;
  item: FavoriteItem;
  claim: SentClaim | null;
  frame: RowFrame;
}

/** Переезд ячеек при изменении списка: та же кривая и длительность, что у остальных переходов. */
const LIST_MOVE = LinearTransition.duration(260)
  .easing(Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]))
  .reduceMotion(ReduceMotion.System);

const rowKey = (r: Row): string => {
  switch (r.kind) {
    case 'saved':
      return `f:${r.item.item_id}`;
    case 'savedProduct':
      return `p:${r.product.id}`;
    case 'shopCard':
      return `shop:${r.item.id}`;
    default:
      return r.kind;
  }
};

/**
 * «Избранное» одним скроллом (favorites-2026-09-15 §4б/§4в, флаг `FAVORITES_TRAY`): лоток «Свопы»
 * сверху, сохранённые карточками ленты с «Хочу забрать» в полосе, полка «Мимо» в конце. Сегментов
 * и свайпа B-48 нет: единственная вкладка со свайпом в приложении путала палец с лентой, а сделки
 * получили свой экран (`SwapsScreen`), куда ведут лоток и ссылка «и ещё N ›».
 *
 * Загрузка, обновления по WS и обработчики те же, что у прежнего экрана (`FavoritesScreenClassic`):
 * три источника, `refreshAt` / `wsStatus` / `listRefreshAt`, гашение пульса сердца на табе (D-89).
 */
export function FavoritesTray() {
  // Таб-бар лежит поверх экрана стеклом: список уезжает под него, последний ряд дочитывается над ним.
  const tabBarInset = useTabBarInset();
  const nav = useNavigation<Nav>();
  const isFocused = useIsFocused();
  const showToast = useToast((s) => s.show);
  const userId = useProfile((s) => s.userId);
  const refreshAt = useFavoritesSignal((s) => s.refreshAt);
  const wsStatus = useChatBridge((s) => s.status);
  const reconcile = useDeals((s) => s.reconcile);
  const favTab = useDeals((s) => s.favTab);
  const setFavTab = useDeals((s) => s.setFavTab);
  const acceptRef = useRef<AcceptCardHandle>(null);
  const detailRef = useRef<FavoriteDetailHandle>(null);
  const dealItemRef = useRef<DealItemHandle>(null); // #3: item sheet from a deal-row photo tap
  const listRef = useRef<FlatList<Row>>(null);
  // Слой избранного: «Даром» / «Shop» (превью). Локальный: ленты Shop ещё нет, следовать не за чем.
  const [shop, setShop] = useState(false);
  const layerRef = useRef<BottomSheetModal>(null);
  // Фикстура считается один раз на монтирование (в `useState`, а не в рендере: `Date.now` нечистая).
  const [shopMissed] = useState(() => shopMissedFixture(Date.now()));

  // --- Saved (favorites) ---------------------------------------------------------------
  // D-0.36: один список «вещи + товары» по времени сохранения (`GET /favorites/all`). Без
  // `SHOP_FEED` сюда приезжает прежний `/favorites`, завёрнутый в те же строки, и список
  // состоит из одних вещей — ровно как раньше.
  const [entries, setEntries] = useState<FavoriteEntry[] | null>(null);
  // Вещи отдельно: заявки, корешки, призраки и «в гардероб» работают только с ними.
  const items = useMemo(() => (entries == null ? null : entryItems(entries)), [entries]);
  const [refreshing, setRefreshing] = useState(false);
  const [sent, setSent] = useState<Record<number, SentClaim>>({});
  // Уходящая строка (мусорка, заявка из карточки, срок корешка) рисуется ПРИЗРАКОМ поверх списка на
  // своём месте и гаснет там, а из данных уходит сразу: соседи подъезжают тем же движением через
  // `itemLayoutAnimation`, без пустого места и без второго такта. Снимок `exiting` reanimated не
  // подошёл: тень сквозь полупрозрачный снимок давала серый след, а ячейка со снимком держала
  // зазор списка до конца анимации, и сосед доезжал вторым прыжком (owner 2026-09-16).
  const [ghost, setGhost] = useState<Ghost | null>(null);
  const listBoxRef = useRef<View>(null);
  // `sent` в ref для колбэков строк: иначе каждая заявка пересоздавала бы их и перерисовывала все
  // карточки списка (VirtualizedList жаловался на медленное обновление).
  const sentRef = useRef(sent);
  useEffect(() => {
    sentRef.current = sent;
  }, [sent]);

  const loadFavorites = useCallback(() => {
    getFavoriteEntries()
      .then(setEntries)
      .catch(() => setEntries([]));
  }, []);

  /** Убрать вещь из списка строк, не трогая сохранённые товары. */
  const dropItem = useCallback((itemId: number) => {
    setEntries((cur) =>
      cur == null ? cur : cur.filter((e) => !(e.kind === 'item' && e.item?.item_id === itemId)),
    );
  }, []);

  // --- Deals (лоток) ------------------------------------------------------------------
  const [deals, setDeals] = useState<Deal[] | null>(null);

  const loadDeals = useCallback(() => {
    // B-37: «all» — завершённые тоже нужны, лоток считает и их («N завершённых» без живых).
    getMyDeals('all')
      .then((rows) => {
        setDeals(rows);
        // D-110: сервер — источник правды по непрочитанному. Сверка нужна, потому что живой бамп
        // по WS локальный: счётчик, погашенный со второго устройства, иначе завис бы здесь.
        useDeals.getState().reconcileUnread(rows);
      })
      .catch(() => setDeals([]));
  }, []);

  // --- Missed (last 10 left-swipes still inside the 72h reclaim window) -----------------
  // С 05.10 полка «Мимо» общая: вещи Даром и смахнутые товары Shop вместе, свежие первыми.
  // Половины грузятся независимо: отказ одной (старый бэк без `/shop/missed`, сеть) не гасит
  // другую, полка просто показывает то, что пришло.
  const [missed, setMissed] = useState<MissedTile[] | null>(null);

  const fetchMissed = useCallback(
    () =>
      Promise.all([
        getMissed().catch(() => []),
        getShopMissed().catch(() => []),
      ]).then(([items, products]) => setMissed(mergeMissed(items, products))),
    [],
  );
  const loadMissed = useCallback(() => {
    void fetchMissed();
  }, [fetchMissed]);

  useFocusEffect(
    useCallback(() => {
      loadFavorites();
      loadDeals();
      loadMissed();
      // D-89: юзер дошёл до избранного — пульс сердца на табе сделал своё, гасим насовсем.
      useFavoritesSignal.getState().stopHintPulse();
      // D-0.21 (SWAP Shop): вход на вкладку гасит счётчик непросмотренных товаров на сердце
      // (`POST /favorites/seen`). Без флага `SHOP_FEED` метод — no-op.
      useShop.getState().markSeen();
    }, [loadFavorites, loadDeals, loadMissed]),
  );

  // Переходы «в Сделки» из других мест (тост заявки в useRealtime, пуш в pushRuntime, «Мои вещи»,
  // сигнатурный момент) ставят `favTab = 'deals'` и ведут на эту вкладку, ожидая сегмент. Под
  // флагом сегмента нет: снимаем флажок и ведём дальше, на «Свопы». Колбэки зовущих не трогаем,
  // они те же для обеих раскладок. Эффект, а не только фокус: тост могут нажать, уже стоя здесь.
  useEffect(() => {
    if (!isFocused || favTab !== 'deals') return;
    setFavTab('saved');
    nav.navigate('Swaps');
  }, [isFocused, favTab, setFavTab, nav]);

  // Realtime: an item came back (item:available) → refresh favorites; a deal status changed
  // (giver_confirmed / completed / disputed) → refresh the deals list.
  useEffect(() => {
    if (refreshAt) loadFavorites();
  }, [refreshAt, loadFavorites]);
  useEffect(() => {
    if (wsStatus) loadDeals();
  }, [wsStatus, loadDeals]);
  // deal:requested / deal:accepted / deal:declined идут МИМО чат-бриджа — их бампает
  // useDeals.listRefreshAt (иначе: «чип есть — список пуст», «выбрали — строка не обновилась»).
  const dealsListAt = useDeals((s) => s.listRefreshAt);
  useEffect(() => {
    if (dealsListAt) loadDeals();
  }, [dealsListAt, loadDeals]);

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    Promise.all([
      getFavoriteEntries().then(setEntries),
      getMyDeals('all').then(setDeals),
      fetchMissed(),
    ])
      .catch(() => undefined)
      .finally(() => setRefreshing(false));
  }, [fetchMissed]);

  // Заявка из шторки (как раньше): тост, перечитывание, праймер.
  const onRequest = useCallback(
    (itemId: number) => {
      requestItem(itemId, 'favorites')
        .then(() => {
          // Первая заявка сделана: корешок в ленте больше не объясняет «хозяйка увидит профиль»
          // (сервер ставит request_hint_seen сам, здесь — защёлка на сессию против гонки refresh).
          useProfile.getState().markRequestHintSeen();
          showToast('Заявка отправлена. Когда хозяйка подтвердит, появится сделка с чатом.');
          loadFavorites();
          loadDeals();
          void usePoints.getState().refresh(); // D-97: заявка заняла баллы → пилюля committed
          // D-129: момент, ради которого праймер и существует. Заявка отправлена, ответ придёт
          // не сейчас и почти наверняка при закрытом приложении — ровно тогда обещание «позовём»
          // и правдиво, и полезно. Роль здесь всегда «беру».
          void askPushPrimer('first_request', 'taker');
        })
        .catch((e: unknown) => {
          if (e instanceof ApiClientError && e.code === 'profile_name_required') {
            // Owner 2026-07-24: «Хочу забрать» без имени — ведём в профиль, а не просто тостим.
            void confirmDialog({
              title: 'Как тебя зовут?',
              body: e.message,
              confirmLabel: 'В профиль',
              danger: false,
            }).then((go) => {
              if (go) nav.navigate('Tabs', { screen: 'Profile' });
            });
          } else {
            showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
          }
          loadFavorites();
        });
    },
    [loadFavorites, loadDeals, showToast, nav],
  );

  // Заявка из полосы карточки: вместо тоста карточка на месте сменяется корешком «отправлено»
  // с «Отменить» на три секунды (favorites-2026-09-15 §4б). Ошибки те же, что у шторки.
  // Строка измеряет себя (`measureRow` в SavedRow), контейнер списка измеряет себя, и призрак
  // встаёт ровно на место строки в тот же коммит, что и смена данных. Без замера (строка уже
  // размонтирована, окно не готово) данные просто меняются.
  const rowMeasures = useRef<Record<number, () => Promise<RowFrame | null>>>({});
  const withGhost = useCallback(
    (item: FavoriteItem, claim: SentClaim | null, change: () => void) => {
      const measure = rowMeasures.current[item.item_id];
      const box = listBoxRef.current;
      if (!measure || !box) {
        change();
        return;
      }
      void measure().then((frame) => {
        if (!frame) {
          change();
          return;
        }
        box.measureInWindow((bx, by) => {
          setGhost({
            key: item.item_id,
            item,
            claim,
            frame: { ...frame, x: frame.x - bx, y: frame.y - by },
          });
          change();
        });
      });
    },
    [],
  );
  const registerMeasure = useCallback((id: number, fn: (() => Promise<RowFrame | null>) | null) => {
    if (fn) rowMeasures.current[id] = fn;
    else delete rowMeasures.current[id];
  }, []);
  const onGhostDone = useCallback(() => setGhost(null), []);

  const onRequestFromCard = useCallback(
    (item: FavoriteItem) => {
      // Место корешка — индекс СТРОКИ списка, а не вещи: между вещами могут стоять товары.
      const index = (entries ?? []).findIndex(
        (e) => e.kind === 'item' && e.item?.item_id === item.item_id,
      );
      requestItem(item.item_id, 'favorites')
        .then((deal) => {
          useProfile.getState().markRequestHintSeen();
          haptics.commit();
          const claim: SentClaim = { item, dealId: deal.id, index, cancelling: false };
          // Карточка гаснет призраком на своём месте, а корешок встаёт под ним сразу.
          withGhost(item, null, () => setSent((cur) => ({ ...cur, [item.item_id]: claim })));
          void usePoints.getState().refresh(); // D-97: заявка заняла баллы → пилюля committed
          void askPushPrimer('first_request', 'taker');
        })
        .catch((e: unknown) => {
          if (e instanceof ApiClientError && e.code === 'profile_name_required') {
            void confirmDialog({
              title: 'Как тебя зовут?',
              body: e.message,
              confirmLabel: 'В профиль',
              danger: false,
            }).then((go) => {
              if (go) nav.navigate('Tabs', { screen: 'Profile' });
            });
          } else {
            showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
          }
          loadFavorites();
        });
    },
    [entries, loadFavorites, showToast, nav, withGhost],
  );

  // Три секунды прошли: корешок уходит призраком, соседи подъезжают, списки перечитываем, вещь
  // уходит из сохранённых, лоток считает новую заявку.
  const onSentExpire = useCallback(
    (item: FavoriteItem) => {
      withGhost(item, sentRef.current[item.item_id] ?? null, () => {
        setSent((cur) => {
          const { [item.item_id]: _gone, ...rest } = cur;
          return rest;
        });
        dropItem(item.item_id);
        loadFavorites();
        loadDeals();
      });
    },
    [withGhost, dropItem, loadFavorites, loadDeals],
  );

  // «Отменить» на корешке: отзыв без последствий (T1d, D-97), затем повторный favorite, чтобы
  // вещь честно вернулась в сохранённые (паттерн `onClaimCancel` в ленте: `request` на бэке
  // удаляет Favorite). 409 — хозяйка успела принять, это уже сделка.
  const onSentCancel = useCallback(
    (item: FavoriteItem) => {
      const claim = sentRef.current[item.item_id];
      if (!claim || claim.cancelling) return;
      setSent((cur) => {
        const c = cur[item.item_id];
        return c ? { ...cur, [item.item_id]: { ...c, cancelling: true } } : cur;
      });
      const drop = () =>
        setSent((cur) => {
          const { [item.item_id]: _gone, ...rest } = cur;
          return rest;
        });
      withdrawDeal(claim.dealId)
        .then(async () => {
          haptics.oops(); // «мы это откатили»
          void usePoints.getState().refresh();
          try {
            await swipeRight(item.item_id); // без сигналов: это возврат, а не свайп
          } catch {
            // Гонка/лимит: вещь в ленте, а не в избранном. Список ниже скажет честно.
          }
          drop(); // карточка возвращается на место (item ещё в списке) …
          loadFavorites(); // … а список сверяется с сервером
          loadDeals();
        })
        .catch((e: unknown) => {
          if (e instanceof ApiClientError && e.status === 409) {
            showToast('Хозяйка уже приняла заявку, смотри в свопах');
            // Приняла — значит HOLD уже стоит: карта баланса обязана это показать сразу.
            void usePoints.getState().refresh();
          } else {
            showToast('Не получилось. Попробуй ещё раз.');
          }
          drop();
          loadFavorites();
          loadDeals();
        });
    },
    [loadFavorites, loadDeals, showToast],
  );

  const onRemove = useCallback(
    (itemId: number) => {
      dropItem(itemId);
      swipeQueue.drop(`free:${itemId}`); // L9: ждущий повтор свайпа вправо не вернёт сердце
      removeFavorite(itemId).catch(() => loadFavorites());
    },
    [dropItem, loadFavorites],
  );
  // Мусорка на карточке: то же, что «Убрать» в шторке, карточка уходит призраком.
  const onRemoveFromCard = useCallback(
    (it: FavoriteItem) => withGhost(it, null, () => onRemove(it.item_id)),
    [withGhost, onRemove],
  );

  // D-0.36: мусорка на карточке товара — `DELETE /shop/products/{id}/favorite` (идемпотентно).
  // Строка уходит сразу; призрака у товара нет (он измеряется через `SavedRow`, а товар едет
  // карточкой напрямую — заявок и корешков у него не бывает). Ответ несёт свежий счётчик
  // непросмотренного: сердце в баре обязано согласиться со списком в ту же секунду.
  const onRemoveProduct = useCallback(
    (product: FavoriteProduct) => {
      setEntries((cur) =>
        cur == null ? cur : cur.filter((e) => !(e.kind === 'product' && e.product?.id === product.id)),
      );
      swipeQueue.drop(`shop:${product.id}`); // L9: ждущий повтор сердца из колоды не вернёт товар
      unfavoriteProduct(product.id)
        .then((count) => useShop.getState().dispatchUnseen({ type: 'server', count }))
        .catch(() => loadFavorites());
    },
    [loadFavorites],
  );

  // Карточка товара и ручка «Смотреть» ведут в одно место — экран товара (12), `saved: true`.
  // `source` — для `client:product_open`, его шлёт сам экран (аналитика v2, волна 2).
  const openProduct = useCallback(
    (product: FavoriteProduct) =>
      nav.navigate('ShopProduct', {
        id: product.id,
        saved: true,
        from: 'favorites',
        source: 'favorites',
      }),
    [nav],
  );

  // B-80: вещь уехала в гардероб — чиним снимок в списке, из которого шторку и открывают.
  const onSavedToWardrobe = useCallback((itemId: number) => {
    // `null` — список ещё грузится; `?? []` подменил бы загрузку пустым состоянием.
    setEntries((cur) =>
      cur == null
        ? cur
        : cur.map((e) => {
            const it = e.kind === 'item' ? e.item : null;
            return it != null && it.item_id === itemId
              ? { ...e, item: { ...it, in_wardrobe: true } }
              : e;
          }),
    );
  }, []);

  const onReclaim = useCallback(
    (tile: MissedTile) => {
      // Optimistic: drop the tile immediately, then un-skip on the server. On a race
      // (already taken / no longer available) re-sync from the server so the shelf is honest.
      setMissed((cur) => (cur ?? []).filter((m) => m.key !== tile.key));
      const product = tile.kind === 'product';
      (product ? reclaimShopMissed(tile.id) : reclaimMissed(tile.id))
        .then(() => {
          showToast(product ? 'Товар вернулся в ленту.' : 'Вещь вернулась в ленту.');
          // Bug #4: лента живёт локальным state'ом — без сигнала возвращённая карточка не
          // появлялась до смены фильтра, а «лента закончилась» не сбрасывался. У Shop своя
          // колода и свой сигнал (05.10).
          if (product) useShop.getState().reloadFeed();
          else useFeedSignal.getState().bump();
        })
        .catch((e: unknown) => {
          if (e instanceof ApiClientError && e.status === 404) {
            // У товара 404 значит «уже вернули или окно прошло»: забрать его некому.
            showToast(product ? 'Товар уже в ленте.' : 'Эту вещь уже забрали.');
          } else if (e instanceof ApiClientError && e.status === 409) {
            showToast(product ? 'Товар уже не продаётся.' : 'Вещь уже недоступна.');
          } else {
            showToast('Не получилось. Попробуй ещё раз.');
          }
          loadMissed();
        });
    },
    [loadMissed, showToast],
  );

  // T1d (D-97): отзыв своей заявки до принятия — без последствий (холда не было, рейтинг цел).
  const onWithdraw = useCallback(
    (deal: Deal) => {
      void confirmDialog({
        title: 'Отменить заявку?',
        body: 'Вещь вернётся в ленту, баллы останутся при тебе.',
        confirmLabel: 'Отменить заявку',
        cancelLabel: 'Оставить',
      }).then((yes) => {
        if (yes) {
          withdrawDeal(deal.id)
            .then(() => {
              showToast('Заявка отменена.');
              loadDeals();
              // Копия алерта обещает «вещь вернётся в ленту» — без бампа лента (локальный
              // state FeedScreen) не узнала бы об этом до смены фильтра (паттерн Bug #4).
              useFeedSignal.getState().bump();
              // Пилюля «занято заявками» на карте баланса — освободили резерв (D-97).
              void usePoints.getState().refresh();
            })
            .catch((e: unknown) => {
              if (e instanceof ApiClientError && e.status === 409) {
                // Гонка: хозяйка успела принять — это уже сделка, отзыв не работает.
                showToast('Хозяйка уже приняла заявку, смотри в свопах');
              } else {
                showToast('Не получилось. Попробуй ещё раз.');
              }
              loadDeals();
            });
        }
      });
    },
    [loadDeals, showToast],
  );

  const openDeal = useCallback(
    (deal: Deal) => {
      // B-16/B-18: a pending request has no chat yet. The giver tapping the «Хотят забрать» row
      // re-fetches the live request and opens the accept-card IMPERATIVELY (present() must run in
      // this gesture frame — fired from an effect it's dropped on this stack).
      if (deal.status === 'REQUESTED') {
        void getIncomingRequests()
          .then((reqs) => {
            reconcile(reqs); // keep the badge honest (drops it if gone server-side)
            const match = reqs.find((r) => r.deal_id === deal.id);
            if (match) acceptRef.current?.open(match);
          })
          .catch(() => undefined);
        return;
      }
      nav.navigate('DealChat', { deal });
    },
    [nav, reconcile],
  );

  const openSwaps = useCallback(() => nav.navigate('Swaps'), [nav]);
  const scrollToMissed = useCallback(() => listRef.current?.scrollToEnd({ animated: true }), []);

  const summary = useMemo(() => traySummary(deals, userId), [deals, userId]);
  // Ссылка «Мимо K ↓» розовеет, когда хоть у одной пропущенной вещи осталось ≤ 12 ч.
  const missedUrgent = useMemo(
    () => (missed ?? []).some((m) => hoursLeftInWindow(m.swiped_left_at) <= MISSED_URGENT_HOURS),
    [missed],
  );

  const rows = useMemo<Row[]>(() => {
    if (SHOP_PREVIEW && shop) {
      return [
        { kind: 'cartTray' },
        { kind: 'swapsQuiet' },
        { kind: 'savedHeader', count: SHOP_FIXTURE.length },
        ...SHOP_FIXTURE.map<Row>((item) => ({ kind: 'shopCard', item })),
        { kind: 'missedHeader', count: shopMissed.length },
        { kind: 'shopMissed' },
      ];
    }
    const list = entries ?? [];
    const favs = items ?? [];
    const missedCount = missed?.length ?? 0;
    const sentList = Object.values(sent);
    const out: Row[] = [{ kind: 'tray' }];
    const nothing =
      list.length === 0 && sentList.length === 0 && summary.total === 0 && missedCount === 0;
    if (nothing) {
      out.push({ kind: 'empty' });
      return out;
    }
    // Карточки: сохранённое по порядку сервера (вещи и товары вперемешку по времени), корешок на
    // месте своей карточки. Если список перечитали раньше, чем корешок погас, вещи в нём уже нет:
    // ставим корешок туда, где стояла карточка.
    const saved: Row[] = list.flatMap<Row>((e) => {
      if (e.kind === 'product') return e.product ? [{ kind: 'savedProduct', product: e.product }] : [];
      if (!e.item) return [];
      const claim = sent[e.item.item_id] ?? null;
      return [{ kind: 'saved', item: claim ? claim.item : e.item, claim }];
    });
    for (const claim of sentList) {
      if (favs.some((f) => f.item_id === claim.item.item_id)) continue;
      saved.splice(Math.min(claim.index, saved.length), 0, {
        kind: 'saved',
        item: claim.item,
        claim,
      });
    }
    out.push({ kind: 'savedHeader', count: list.length });
    if (saved.length === 0) out.push({ kind: 'savedHint' });
    else out.push(...saved);
    if (missedCount > 0) {
      out.push({ kind: 'missedHeader', count: missedCount }, { kind: 'missed' });
    }
    return out;
  }, [entries, items, missed, sent, summary.total, shop, shopMissed]);

  // Превью Shop: действий за карточками нет, отвечаем тостом.
  const shopStub = useCallback(
    (what: string) => showToast(`${what}: в превью Shop не построено`),
    [showToast],
  );

  const openDetail = useCallback((it: FavoriteItem) => detailRef.current?.open(it), []);

  const renderRow = useCallback(
    ({ item: row }: { item: Row }) => {
      switch (row.kind) {
        case 'tray':
          return (
            <View style={styles.gutter}>
              <SwapsTray
                summary={summary}
                userId={userId}
                onOpen={openSwaps}
                onPressDeal={openDeal}
                onPressPhoto={(d) => dealItemRef.current?.open(d)}
                onWithdraw={onWithdraw}
              />
            </View>
          );
        case 'empty':
          return (
            <View style={styles.emptyWrap}>
              <EmptyState
                title="Здесь будут понравившиеся вещи"
                body="Свайпни вправо в ленте, чтобы сохранить."
              />
            </View>
          );
        case 'savedHeader':
          return (
            <View style={[styles.gutter, styles.sectionRow]}>
              <Text style={styles.section}>
                Сохранённые <Text style={styles.sectionCount}>{row.count}</Text>
              </Text>
              {missed && missed.length > 0 ? (
                <Pressable
                  onPress={scrollToMissed}
                  hitSlop={{ top: 10, bottom: 10, left: 8, right: 8 }}
                  accessibilityRole="button"
                  accessibilityLabel={`Мимо ${missed.length}, к полке пропущенных`}
                  style={({ pressed }) => [styles.missedLink, pressed && styles.pressed]}
                >
                  <Text style={[styles.missedLinkText, missedUrgent && styles.missedLinkUrgent]}>
                    Мимо {missed.length}
                  </Text>
                  <Ionicons
                    name="arrow-down"
                    size={13}
                    color={missedUrgent ? color.accentDeep : color.muted}
                  />
                </Pressable>
              ) : null}
            </View>
          );
        case 'savedHint':
          return (
            <Text style={[styles.gutter, styles.hint]}>
              Свайпни вправо в ленте, чтобы сохранить вещь
            </Text>
          );
        case 'saved':
          return (
            <View style={styles.gutter}>
              <SavedRow
                item={row.item}
                claim={row.claim}
                onPress={openDetail}
                onRequest={onRequestFromCard}
                onRemove={onRemoveFromCard}
                onCancel={onSentCancel}
                onExpire={onSentExpire}
                registerMeasure={registerMeasure}
              />
            </View>
          );
        case 'savedProduct':
          return (
            <View style={styles.gutter}>
              <FavoriteFeedCard
                kind="product"
                product={row.product}
                onPress={openProduct}
                onRemove={onRemoveProduct}
              />
            </View>
          );
        case 'missedHeader':
          return (
            // Подпись справа говорит, что делает тап по плитке (owner 2026-09-16: ярлыки под
            // плитками сняты, «надо где-то подписать, что тап возвращает»).
            <View style={[styles.gutter, styles.sectionRow, styles.sectionNext]}>
              <Text style={styles.section}>
                Мимо <Text style={styles.sectionCount}>{row.count}</Text>
              </Text>
              <Text style={styles.hint}>тап вернёт вещь в ленту</Text>
            </View>
          );
        case 'missed':
          return <MissedShelf items={missed ?? []} onReclaim={onReclaim} />;
        case 'cartTray':
          return (
            <View style={styles.gutter}>
              <CartTray onOpen={() => shopStub('Корзина')} />
            </View>
          );
        case 'swapsQuiet':
          return (
            <View style={styles.gutter}>
              <SwapsQuietLine inWork={summary.total} onOpen={openSwaps} />
            </View>
          );
        case 'shopCard':
          return (
            <View style={styles.gutter}>
              <ShopCard
                item={row.item}
                onPress={() => shopStub('Шторка вещи магазина')}
                onAction={(it) =>
                  shopStub(
                    it.state === 'in_cart'
                      ? 'Корзина'
                      : it.sizeRange
                        ? 'Выбор размера'
                        : 'В корзину',
                  )
                }
                onRemove={() => shopStub('Убрать из сохранённых')}
              />
            </View>
          );
        case 'shopMissed':
          return (
            <MissedShelf
              items={shopMissed.map(itemTile)}
              onReclaim={() => shopStub('Возврат в ленту Shop')}
            />
          );
      }
    },
    [
      summary,
      userId,
      openSwaps,
      openDeal,
      onWithdraw,
      missed,
      missedUrgent,
      scrollToMissed,
      onRequestFromCard,
      onRemoveFromCard,
      onRemoveProduct,
      openProduct,
      openDetail,
      onSentCancel,
      onSentExpire,
      registerMeasure,
      onReclaim,
      shopStub,
      shopMissed,
    ],
  );

  const loading = items === null || deals === null || missed === null;

  return (
    <Screen
      title="Избранное"
      // D-58: слой переключается тапом по заголовку с кареткой, как в ленте; имя слоя
      // аксессуаром заголовка (приём вордмарка Kids), а не пилюлей в шапке.
      onTitlePress={SHOP_PREVIEW ? () => layerRef.current?.present() : undefined}
      titlePressHint={SHOP_PREVIEW ? 'Открывает выбор слоя' : undefined}
      // D-0.27: с `SHOP_FEED` у Shop одно лицо на всех кеглях — ярлык `LayerWordmark` на 14
      // вместо тихой Golos-подписи.
      titleAccessory={
        SHOP_PREVIEW && shop ? (
          SHOP_FEED ? (
            <LayerWordmark position="main" size={LAYER_SIZE.section} />
          ) : (
            <Text style={styles.layerAcc}>Shop</Text>
          )
        ) : null
      }
    >
      {loading ? (
        <View style={styles.loading}>
          <ActivityIndicator color={color.primary} />
        </View>
      ) : (
        <View ref={listBoxRef} style={styles.listBox} collapsable={false}>
        <Animated.FlatList
          ref={listRef}
          data={rows}
          keyExtractor={rowKey}
          renderItem={renderRow}
          // Изменения списка (мусорка, карточка → корешок, уход корешка): уходящая строка сразу
          // покидает данные и гаснет призраком поверх списка на своём месте (`GhostRow`), а
          // переезд ячеек ведёт layout-переход reanimated в UI-потоке, одним движением. Первый
          // OTA D-147 вёл `height` строки руками: на Android это полный layout FlatList на каждый
          // кадр, удаление шло рывками. RN `LayoutAnimation` не вариант: на новой архитектуре
          // reanimated подменяет её драйвер (`setAnimationDelegate`), `configureNext` молчит.
          itemLayoutAnimation={LIST_MOVE}
          // Android по умолчанию отсоединяет вью за экраном; с layout-анимациями это мигание
          // уходящих строк у нижней кромки. Список короткий, память не аргумент.
          removeClippedSubviews={false}
          // Горизонтальных полей у списка нет: их ставит каждая строка сама, а полка «Мимо»
          // едет от края до края. Снизу: gutter + запас под верхнюю половину впадины диска
          // «Отдать» на кромке классического бара (§4в) + инсет плавающего бара, если он.
          contentContainerStyle={[styles.list, { paddingBottom: space.gutter + 16 + tabBarInset }]}
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={color.primary} />
          }
        />
        {ghost ? (
          <GhostRow
            key={ghost.key}
            item={ghost.item}
            claim={ghost.claim}
            frame={ghost.frame}
            onDone={onGhostDone}
          />
        ) : null}
        </View>
      )}

      <FavoriteDetailSheet
        ref={detailRef}
        onRequest={onRequest}
        onRemove={onRemove}
        onSavedToWardrobe={onSavedToWardrobe}
      />
      <DealItemSheet ref={dealItemRef} />
      {SHOP_PREVIEW ? <ShopLayerSheet ref={layerRef} shop={shop} onPick={setShop} /> : null}
      <AcceptCard
        ref={acceptRef}
        onResolved={loadDeals}
        onOpenProfile={(id) => nav.navigate('PublicProfile', { userId: id })}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { paddingTop: 4, gap: LIST_GAP },
  // Контейнер списка: система координат призрака уходящей строки.
  listBox: { flex: 1 },
  gutter: { paddingHorizontal: space.gutter },
  // Имя слоя рядом с заголовком: тихое, по базовой линии (кластер `Screen` выравнивает слова).
  layerAcc: { fontFamily: font.semibold, fontSize: 13, color: color.muted },
  // Пустое «всё»: лоток «Пока пусто» над прежним пустым состоянием; тот центрируется во flex,
  // здесь ему даём высоту явно, список не растягивает строки.
  emptyWrap: { minHeight: 320 },
  sectionRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  section: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  sectionCount: { fontFamily: font.medium, color: color.muted },
  sectionNext: { paddingTop: 8 },
  pressed: { opacity: 0.7 },
  missedLink: { flexDirection: 'row', alignItems: 'center', gap: 3 },
  missedLinkText: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  missedLinkUrgent: { fontFamily: font.semibold, color: color.accentDeep },
  hint: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  loading: { flex: 1, alignItems: 'center', justifyContent: 'center' },
});
