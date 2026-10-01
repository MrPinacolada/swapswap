import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import type { BottomTabNavigationProp } from '@react-navigation/bottom-tabs';
import { useIsFocused, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { AppState, Pressable, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import { favoriteProduct, getShopFeed, getShopFilters, skipProduct } from '../../api/shop';
import { LOAD_MORE_SWIPE_WAIT_MS, swipeQueue } from '../../api/swipeQueue';
import { EventBanner } from '../../components/events/EventBanner';
import { FeedSkeleton } from '../../components/feed/FeedSkeleton';
import { FeedStage } from '../../components/feed/FeedStage';
import {
  FeedSwitcher,
  feedSwitchCarry,
  feedSwitchSettled,
} from '../../components/feed/FeedSwitcher';
import { KidsLayerSheet } from '../../components/feed/KidsLayerSheet';
import { KidsBackdrop } from '../../components/kids/KidsIdentity';
import { PushBanner } from '../../components/push/PushBanner';
import { HintTooltip } from '../../components/shop/HintTooltip';
import { ShopEmptyState } from '../../components/shop/ShopEmptyState';
import { ShopFilterSheet } from '../../components/shop/ShopFilterSheet';
import type { ShopFilterHandle } from '../../components/shop/ShopFilterSheet';
import { ShopSwipeDeck } from '../../components/shop/ShopSwipeDeck';
import type { ShopCardSignals, ShopSwipeDirection } from '../../components/shop/ShopSwipeDeck';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { UpdateBanner } from '../../components/ui/UpdateBanner';
import { useTabBarInset } from '../../navigation/FloatingTabBar';
import type { RootStackParamList, TabParamList } from '../../navigation/types';
import { reportAppMetricaEvent } from '../../lib/appMetrica';
import { deckTailReduce } from '../../lib/deckTail';
import { MAX_DUPLICATE_HOPS } from '../../lib/feedPaging';
import { newInteractionId, nextFeedSessionSeq, recordPagePositions } from '../../lib/feedSignals';
import { retryKindOf } from '../../lib/retryQueue';
import type { FeedPosition } from '../../lib/shopFeed';
import { shopDecisionSignals } from '../../lib/shopSignals';
import {
  catalogProductCount,
  deckEndBody,
  estimateFilteredCount,
  filterAppliedProps,
  filteredEmptyBody,
  pickShopFeedState,
  SHOP_COPY,
  SHOP_FILTERS_EMPTY,
  shopFiltersActive,
  shopFiltersEqual,
  switcherHint,
} from '../../lib/shopScreen';
import type { ShopFilterState } from '../../lib/shopScreen';
import { track } from '../../lib/telemetry';
import { bannerFeedFocus, bannerSwipe } from '../../store/bannerReveal';
import { useFeedMode } from '../../store/feedMode';
import { useProfile } from '../../store/profile';
import { useShop } from '../../store/shop';
import { installShopProbe, reportShopResponse } from '../../store/shopAvailability';
import type { ShopWardrobeNote } from '../../store/shop';
import { useToast } from '../../store/toast';
import { color, space } from '../../theme';
import type { CategoryGroup } from '../../types/category';
import type { ShopFilters, ShopPosition, ShopProductCard } from '../../types/shopApi';

// REL: пробник «Shop на сервере снова жив?» — дешёвая ручка источников фильтров, без показов и
// журнала. Ставится при загрузке модуля: он грузится только под `SHOP_FEED` (ленивый require в
// `FeedScreen`), так что стор доступности сам `api/shop` не тянет.
installShopProbe(() => getShopFilters('main'));

/** Сколько живёт разовая указка на переключатель, если её не закрыли тапом. */
const HINT_AUTO_HIDE_MS = 8000;
/** Высота шапки `Screen` (paddingTop 16 + строка 26 + paddingBottom 16): указка встаёт под ней. */
const HEADER_H = 58;
/** Половина носика `HintTooltip` (квадрат 12, повёрнутый на 45°). */
const HINT_ARROW_HALF = 6;

/**
 * D-0.47: проставить в колоде метку «уже в гардеробе» ровно у одной карточки.
 *
 * Возвращает ТОТ ЖЕ массив, если менять нечего: метка приезжает эхом с экрана товара, а он мог
 * лежать и не в этой колоде (сохранённые, сетка магазина) — пересобирать список ради ничего
 * значит перерисовать деку на пустом месте.
 */
function withWardrobeMark(cards: ShopProductCard[], note: ShopWardrobeNote): ShopProductCard[] {
  if (!cards.some((p) => p.id === note.productId && p.in_wardrobe !== note.inWardrobe)) return cards;
  return cards.map((p) =>
    p.id === note.productId ? { ...p, in_wardrobe: note.inWardrobe } : p,
  );
}

/**
 * Лента SWAP Shop / SWAP Kids (спек 08-ui-final §2.3, кадры 7–11, 16). Монтируется из
 * `FeedScreen` только под `SHOP_FEED` и только на магазинных позициях; в Даром работает прежняя
 * лента. Колода — `GET /shop/feed?position`, свайп вправо сохраняет бесплатно и без корешка
 * (D-0.21), влево скрывает на 7 дней, тап по карточке открывает экран товара.
 *
 * Гео здесь не гейт: магазины доставляют по РФ, колода строится по позиции, а не по району.
 */
export function ShopFeedScreen() {
  const feedPosition = useFeedMode((s) => s.feedPosition);
  const setFeedPosition = useFeedMode((s) => s.setFeedPosition);
  const kids = feedPosition === 'kids';
  // Пришли с Даром (другой экран): паттерн Kids проявляется, а не включается рывком (D-169).
  const [backdropFrom] = useState(() => {
    const c = feedSwitchCarry();
    // Доигранный заранее своп уже погасил паттерн на прошлом экране.
    return c == null ? undefined : c.played ? 0 : c.from === 'kids' ? 1 : 0;
  });
  // Переход на ленту другого экрана начат: лента уезжает, паттерн гаснет (D-169).
  const [leaving, setLeaving] = useState(false);
  const onLeave = useCallback(() => setLeaving(true), []);
  const position: ShopPosition = kids ? 'kids' : 'main';
  const tabBarInset = useTabBarInset();
  const navigation = useNavigation<BottomTabNavigationProp<TabParamList>>();
  const rootNav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const showToast = useToast((s) => s.show);
  const layerRef = useRef<BottomSheetModal>(null);
  const filterRef = useRef<ShopFilterHandle>(null);
  const feedFocused = useIsFocused();
  const insets = useSafeAreaInsets();

  // ── Колода ───────────────────────────────────────────────────────────────────────────────────
  const [products, setProducts] = useState<ShopProductCard[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [filters, setFilters] = useState<ShopFilterState>(SHOP_FILTERS_EMPTY);
  const [catalog, setCatalog] = useState<ShopFilters | null>(null);
  const cursor = useRef<string | null>(null);
  const exhausted = useRef(false);
  const loadingMore = useRef(false);
  // Поколение загрузки (тот же приём, что `loadSeq` в ленте Даром): ответ старого запроса не
  // должен ни перезаписать новую колоду, ни сдвинуть её курсор.
  const loadSeq = useRef(0);
  // Что уже свайпнули в этой колоде: курсор деки равен числу свайпов, и убирать из списка
  // можно только то, что ещё впереди (см. `outSeq` ниже).
  const swiped = useRef(new Set<number>());
  // S-LOG, §12.1: позиция карточки = индекс внутри своей страницы в момент фетча (как в Даром).
  const positions = useRef(new Map<number, number>());
  // S-LOG: какие карточки пришли ε-пином (пометка выдачи, в карточке её нет).
  const exploreFlags = useRef(new Map<number, boolean>());
  // Хвост колоды (`lib/deckTail`, UX-гейт волны C): пустая дека при странице в пути — скелетон,
  // при упавшей догрузке — «Повторить», конец ленты — только когда `next_cursor` кончился.
  const [tail, dispatchTail] = useReducer(deckTailReduce, 'more');
  // id карточек, уже лёгших в колоду: догрузка из одних повторов деку не сдвинет, и её
  // prefetch-эффект сам больше не выстрелит (длина списка та же) — без этого скелетон висел бы.
  const shownIds = useRef(new Set<number>());
  const duplicateHops = useRef(0);
  const filtered = shopFiltersActive(filters);

  const load = useCallback(() => {
    const seq = ++loadSeq.current;
    loadingMore.current = false;
    exhausted.current = false;
    cursor.current = null;
    swiped.current = new Set();
    getShopFeed({
      position,
      categories: filters.categories,
      sizes: filters.sizes,
      price_max: filters.priceMax,
      stores: filters.stores,
    })
      // Сразу после смены ленты колода ждёт конца свопа в шапке: её монтаж держит UI-поток, и
      // своп посреди пути перескакивал кусок (D-169). Пока ждём, въезжает скелетон.
      .then((page) => feedSwitchSettled().then(() => page))
      .then((page) => {
        if (seq !== loadSeq.current) return;
        reportShopResponse(null);
        cursor.current = page.next_cursor;
        exhausted.current = page.next_cursor == null;
        shownIds.current = new Set(page.items.map((p) => p.id));
        duplicateHops.current = 0;
        dispatchTail({ type: 'reset' });
        if (exhausted.current) dispatchTail({ type: 'page', fresh: 0, exhausted: true });
        positions.current = new Map();
        recordPagePositions(positions.current, page.items);
        exploreFlags.current = new Map(page.explore);
        setLoadFailed(false);
        setProducts(page.items);
      })
      .catch((e: unknown) => {
        // REL: 404 `not_found` = Shop выключен на сервере. Стор доступности переводит приложение
        // на ленту Даром (развилка в `FeedScreen`), этот экран размонтируется — экрана ошибки с
        // вечным «Повторить» у человека не будет.
        reportShopResponse(e);
        // Как в ленте Даром: отказ первой загрузки — честная ошибка с «Повторить», а не
        // «магазины подключаются» при живом каталоге и мёртвой сети.
        if (seq !== loadSeq.current) return;
        setProducts((prev) => (prev == null ? (setLoadFailed(true), null) : prev));
      });
  }, [position, filters]);
  useEffect(load, [load]);

  // Ссылка на свежий loadMore — для повтора изнутри его же ответа (страница из одних повторов).
  const loadMoreRef = useRef<(() => void) | null>(null);
  const loadMore = useCallback(() => {
    if (loadingMore.current || exhausted.current || cursor.current == null) return;
    loadingMore.current = true;
    dispatchTail({ type: 'fetch_start', quiet: false });
    const seq = loadSeq.current;
    let hop = false;
    const pageCursor = cursor.current;
    // Свайпы, которые уже летят, доезжают до догрузки (не дольше 400 мс): страница, собранная на
    // сервере после них, их учитывает.
    swipeQueue
      .whenIdle(LOAD_MORE_SWIPE_WAIT_MS)
      .then(() =>
        getShopFeed({
          position,
          cursor: pageCursor,
          categories: filters.categories,
          sizes: filters.sizes,
          price_max: filters.priceMax,
          stores: filters.stores,
        }),
      )
      .then((page) => {
        if (seq !== loadSeq.current) return;
        cursor.current = page.next_cursor;
        exhausted.current = page.next_cursor == null || page.items.length === 0;
        recordPagePositions(positions.current, page.items);
        for (const [id, flag] of page.explore) exploreFlags.current.set(id, flag);
        const fresh = page.items.filter((p) => !shownIds.current.has(p.id));
        for (const p of fresh) shownIds.current.add(p.id);
        if (fresh.length > 0) {
          duplicateHops.current = 0;
          setProducts((cur) => {
            const seen = new Set((cur ?? []).map((p) => p.id));
            return [...(cur ?? []), ...fresh.filter((p) => !seen.has(p.id))];
          });
        } else if (!exhausted.current) {
          if (duplicateHops.current < MAX_DUPLICATE_HOPS) {
            duplicateHops.current += 1;
            hop = true;
          } else {
            exhausted.current = true;
          }
        }
        dispatchTail({ type: 'page', fresh: fresh.length, exhausted: exhausted.current });
      })
      .catch(() => {
        // Потолок ожидания — таймаут `api()` (15 с): дольше скелетон на пустой деке не висит.
        if (seq === loadSeq.current) dispatchTail({ type: 'error', quiet: false });
      })
      .finally(() => {
        if (seq !== loadSeq.current) return;
        loadingMore.current = false;
        if (hop) loadMoreRef.current?.();
      });
  }, [position, filters]);
  useEffect(() => {
    loadMoreRef.current = loadMore;
  }, [loadMore]);
  // «Повторить» на упавшей догрузке: обёртка, чтобы событие нажатия не ушло аргументом.
  const retryMore = useCallback(() => loadMore(), [loadMore]);

  // Источники чипов фильтров — по позиции; отказ тихий (шторка покажет только цену).
  useEffect(() => {
    let alive = true;
    getShopFilters(position)
      .then((f) => alive && setCatalog(f))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [position]);

  // Русские имена тип-групп для строк шторки фильтров. Источник тот же, что у пикера загрузки
  // (`GET /categories`, D-44): `/shop/filters` отдаёт только `group_key`, и заводить вторую
  // копию словаря имён на клиенте нельзя — она разъедется с каталогом молча. Запрос один на
  // монтирование (каталог от позиции не зависит), отказ тихий: без имён блок покажет атомики
  // плоским списком. Стартуем вместе с колодой, чтобы к тапу по «Фильтрам» имена уже были.
  const [groups, setGroups] = useState<CategoryGroup[]>([]);
  useEffect(() => {
    let alive = true;
    getCategories()
      .then((c) => alive && setGroups(c.groups))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  // ── Переключатель лент ───────────────────────────────────────────────────────────────────────
  const switchPosition = useCallback(
    (next: FeedPosition) => {
      const prev = useFeedMode.getState();
      if (next === prev.feedPosition) return;
      setProducts(null); // скелетон → load() по смене deps
      setFilters(SHOP_FILTERS_EMPTY); // смена ленты сбрасывает фильтры (спек §2.3)
      setFeedPosition(next);
      const kidsNext = next === 'kids';
      if (kidsNext !== prev.kids) track('client:kids_mode_toggled', { on: kidsNext });
    },
    [setFeedPosition],
  );

  // `client:shop_view {position, source}`: первый показ — открытие, дальше — переключатель.
  const viewedOnce = useRef(false);
  useEffect(() => {
    track('client:shop_view', { position, source: viewedOnce.current ? 'switcher' : 'open' });
    if (!viewedOnce.current) reportAppMetricaEvent('shop_opened'); // D-165: пользователь Shop
    viewedOnce.current = true;
  }, [position]);

  // ── Разовая указка на переключатель (кадр 8, D-169) ──────────────────────────────────────────
  // Прежняя всплывала через 600 мс после загрузки колоды, когда взгляд уже на фото, ложилась на
  // плашку пушей, носиком смотрела в «SWAP» и гасила флаг в момент показа: пропустила — не
  // увидишь никогда (гейты 30.09). Теперь: после третьего свайпа, не поверх плашки пушей, носиком
  // на имя другой ленты, а «видела» — только когда закрыла или указка отстояла своё.
  const city = useProfile((s) => s.city);
  const profileLoaded = useProfile((s) => s.loaded);
  const hintSeen = useProfile((s) => s.hintShopSwitcherSeen);
  const markHintSeen = useProfile((s) => s.markHintSeen);
  const [hintUp, setHintUp] = useState(false);
  const swipeCount = useRef(0);
  const [swipedThree, setSwipedThree] = useState(false);
  const [pushUp, setPushUp] = useState(false);
  const [hintAnchor, setHintAnchor] = useState<{ x: number; mode: 'names' | 'fallback' } | null>(
    null,
  );
  useEffect(() => {
    if (!profileLoaded || hintSeen || !swipedThree || pushUp || hintAnchor == null) return;
    if (!feedFocused || hintUp) return;
    const show = setTimeout(() => setHintUp(true), 400);
    return () => clearTimeout(show);
  }, [profileLoaded, hintSeen, swipedThree, pushUp, hintAnchor, feedFocused, hintUp]);
  const hintDone = useCallback(() => {
    setHintUp(false);
    markHintSeen('shop_switcher');
  }, [markHintSeen]);
  useEffect(() => {
    if (!hintUp) return;
    const hide = setTimeout(hintDone, HINT_AUTO_HIDE_MS);
    return () => clearTimeout(hide);
  }, [hintUp, hintDone]);
  // Нашла переключатель сама, пока указка висела, — указка своё сделала.
  const pickFeed = useCallback(
    (next: FeedPosition) => {
      if (hintUp) hintDone();
      switchPosition(next);
    },
    [hintUp, hintDone, switchPosition],
  );
  const openLayers = useCallback(() => {
    if (hintUp) hintDone();
    track('client:tap', { target: 'kids_layer_open' });
    layerRef.current?.present();
  }, [hintUp, hintDone]);

  // ── Возврат с сайта магазина ────────────────────────────────────────────────────────────────
  // Плашки «осталось в сохранённых» (кадр 9) больше нет: владелец 28.09 убрал её после выката.
  const outSeq = useShop((s) => s.outSeq);
  // Ушли к магазину: товар уезжает из колоды, если ещё впереди («лента на следующей карточке»).
  useEffect(() => {
    if (outSeq === 0) return;
    const pending = useShop.getState().pendingReturn;
    if (!pending || swiped.current.has(pending.productId)) return;
    setProducts((cur) => (cur == null ? cur : cur.filter((p) => p.id !== pending.productId)));
  }, [outSeq]);
  // D-0.47: на экране товара его положили в гардероб (или забрали оттуда) — чиним метку на
  // карточке. Колода на фокус не перечитывается сознательно (человек продолжает с того же места),
  // поэтому серверная правда доедет сюда только следующей загрузкой ленты, а метка нужна сразу.
  //
  // ПОДПИСКОЙ, а не эффектом по счётчику: правка прилетает извне, и правильная форма для этого —
  // «подписаться на внешний источник и звать setState в колбэке» (react-hooks/set-state-in-effect).
  // Побочный плюс — правка применяется РОВНО один раз на событие: производное значение на рендере
  // переписывало бы карточку вечно и после перезагрузки ленты спорило бы с сервером.
  useEffect(
    () =>
      useShop.subscribe((s, prev) => {
        const note = s.lastWardrobe;
        if (s.wardrobeSeq === prev.wardrobeSeq || note == null) return;
        setProducts((cur) => (cur == null ? cur : withWardrobeMark(cur, note)));
      }),
    [],
  );
  // Вернулись на передний план: свежий счётчик на сердце — сохранить могли и с другого устройства.
  const refreshUnseen = useShop((s) => s.refreshUnseen);
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') void refreshUnseen();
    });
    return () => sub.remove();
  }, [refreshUnseen]);

  // ── Свайпы и тап ─────────────────────────────────────────────────────────────────────────────
  const dispatchUnseen = useShop((s) => s.dispatchUnseen);
  // L9 + S-LOG: отказ решения. 429 — честно «слишком быстро» (раньше на скипе глотался молча),
  // сеть — «отправим позже». Решение в обоих случаях уже в очереди ретраев и уйдёт само.
  const onDecisionError = useCallback(
    (e: unknown) => {
      if (e instanceof ApiClientError && e.status === 429) {
        showToast('Слишком быстро. Секунду и продолжай.');
      } else if (retryKindOf(e) === 'retry') {
        showToast('Нет связи. Отправим, как только она появится.');
      }
    },
    [showToast],
  );
  const onSwipe = useCallback(
    (product: ShopProductCard, dir: ShopSwipeDirection, collected: ShopCardSignals | null) => {
      swiped.current.add(product.id);
      swipeCount.current += 1;
      bannerSwipe(); // D-172: первый свайп заводит отсчёт до въезда плашек
      if (swipeCount.current === 3) setSwipedThree(true); // указка на переключатель (D-169)
      // S-LOG: довесок решения. interaction_id один на решение — повтор из очереди сервер дедупит.
      const signals = shopDecisionSignals({
        interactionId: newInteractionId(),
        collected,
        position: positions.current.get(product.id),
        sessionSeq: nextFeedSessionSeq(),
        explore: exploreFlags.current.get(product.id),
      });
      if (dir === 'take') {
        // Бейдж на сердце растёт сразу, сервер потом скажет точное число (D-0.21).
        dispatchUnseen({ type: 'optimistic_add' });
        // Счётчик — из ЛЮБОЙ удачной попытки, в том числе из повтора очереди: иначе после
        // офлайн-свайпа бейдж жил бы оптимистичным числом до следующего захода на вкладку.
        swipeQueue
          .run(`shop:${product.id}`, () =>
            favoriteProduct(product.id, signals).then((count) => {
              dispatchUnseen({ type: 'server', count });
            }),
          )
          .catch(onDecisionError);
        return;
      }
      // Без dwell (гейт 25.09, D-60): точное время просмотра уходит в журнал решений с user_id,
      // а это событие несёт session_id = subid; одно и то же число склеило бы их джойном.
      track('client:shop_swipe_left', {});
      // Идемпотентно; вернётся через 7 дней и так, но решение должно доехать до журнала (S-LOG).
      // M14: фильтр — на момент свайпа, а не на момент повтора из очереди.
      const underFilter = filtered;
      swipeQueue
        .run(`shop:${product.id}`, () => skipProduct(product.id, signals, underFilter))
        .catch(onDecisionError);
    },
    [dispatchUnseen, onDecisionError, filtered],
  );
  const onPress = useCallback(
    (product: ShopProductCard) => {
      track('client:shop_card_tap', { source: 'feed' });
      rootNav.navigate('ShopProduct', { id: product.id, from: 'feed' });
    },
    [rootNav],
  );
  // Чип магазина на карточке → экран магазина (кадр 14). Своего события в allowlist'е
  // `analytics.py` нет; воронка магазина видна по `shop_card_tap {source: 'store'}` из сетки.
  const onStorePress = useCallback(
    (product: ShopProductCard) => rootNav.navigate('ShopStore', { id: product.store.id }),
    [rootNav],
  );

  // ── Фильтры ──────────────────────────────────────────────────────────────────────────────────
  const [filterUp, setFilterUp] = useState(false);
  const applyFilters = useCallback(
    (next: ShopFilterState) => {
      if (shopFiltersEqual(next, filters)) return;
      track('client:shop_filter_applied', filterAppliedProps(next));
      setProducts(null);
      setFilters(next);
    },
    [filters],
  );
  const clearFilters = useCallback(() => {
    setProducts(null);
    setFilters(SHOP_FILTERS_EMPTY);
  }, []);
  const countFor = useCallback((draft: ShopFilterState) => estimateFilteredCount(draft, catalog), [catalog]);

  // ── Паузы dwell-часов ────────────────────────────────────────────────────────────────────────
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => setAppActive(next === 'active'));
    return () => sub.remove();
  }, []);
  const paused = !appActive || !feedFocused || filterUp;
  // D-172: часы въезда плашек над лентой — общие с лентой Даром (`store/bannerReveal.ts`).
  useEffect(() => {
    bannerFeedFocus('shop', !paused);
    return () => bannerFeedFocus('shop', false);
  }, [paused]);

  const openFree = useCallback(() => switchPosition('free'), [switchPosition]);
  const openSaved = useCallback(() => navigation.navigate('Favorites'), [navigation]);

  const state = pickShopFeedState({
    loaded: products != null,
    failed: loadFailed,
    count: products?.length ?? 0,
    filtered,
    exhausted: false, // конец колоды знает дека: она рисует `endOverlay`, когда карточки кончились
    catalogCount: catalogProductCount(catalog),
  });
  const deckEnd = (
    <ShopEmptyState
      title={SHOP_COPY.deckEndTitle}
      // Спек §2.5: «А пока посмотри, что люди отдают даром в <городе>». Город из профиля —
      // другого источника у этого экрана нет (`/shop/feed` его не отдаёт, ленту Даром Shop не
      // запрашивает); без города строка собирается без него.
      body={deckEndBody(city)}
      cta={SHOP_COPY.openFree}
      onCta={openFree}
      secondary={{ label: SHOP_COPY.deckEndSaved, onPress: openSaved }}
    />
  );

  return (
    <Screen
      title={undefined}
      bottomInset={tabBarInset}
      background={<KidsBackdrop active={kids && !leaving} from={backdropFrom} />}
      // D-169: имена трёх лент в строке заголовка; шторка — по тапу на активное имя.
      titleAccessory={
        <FeedSwitcher
          position={feedPosition}
          onPick={pickFeed}
          onActivePress={openLayers}
          onHintAnchor={setHintAnchor}
          onLeave={onLeave}
        />
      }
      headerRight={
        <Pressable
          onPress={() => {
            track('client:tap', { target: 'filter_open' });
            filterRef.current?.open();
          }}
          hitSlop={{ top: 10, bottom: 10, left: 12, right: 16 }}
          style={styles.trigger}
          accessibilityRole="button"
          accessibilityLabel="Фильтры"
        >
          <Ionicons name="options-outline" size={22} color={color.ink} />
          {filtered ? <View style={styles.triggerDot} /> : null}
        </Pressable>
      }
    >
      {hintUp && hintAnchor != null ? (
        <HintTooltip
          text={switcherHint(feedPosition, hintAnchor.mode)}
          placement="below"
          // Носик на имя другой ленты (в запасной шапке — на имя с кареткой). Плашка стоит на
          // поле экрана, переключатель тоже, поэтому x переключателя и есть x внутри плашки.
          arrowLeft={Math.max(14, Math.round(hintAnchor.x) - HINT_ARROW_HALF)}
          onDismiss={hintDone}
          // Абсолют считается от края экрана, поля `Screen` не в счёт: safe-area + шапка.
          style={[styles.hint, { top: insets.top + HEADER_H - 6 }]}
        />
      ) : null}

      <UpdateBanner />
      <PushBanner onVisibleChange={setPushUp} />
      <EventBanner />

      {/* Смена ленты — въезд справа, смена состояния внутри ленты — кроссфейд (D-169). */}
      <FeedStage feedKey={feedPosition} stateKey={state} leaving={leaving}>
        {state === 'failed' ? (
          <EmptyState
            title={SHOP_COPY.loadFailedTitle}
            body={SHOP_COPY.loadFailedBody}
            cta={SHOP_COPY.retry}
            onCta={() => {
              setLoadFailed(false);
              load();
            }}
          />
        ) : state === 'loading' ? (
          <FeedSkeleton />
        ) : state === 'no_feed' ? (
          <ShopEmptyState
            ghosts
            title={SHOP_COPY.noFeedTitle}
            body={kids ? SHOP_COPY.noFeedBodyKids : SHOP_COPY.noFeedBody}
            cta={SHOP_COPY.openFree}
            onCta={openFree}
          />
        ) : state === 'deck_end' ? (
          deckEnd
        ) : state === 'filtered_empty' ? (
          <ShopEmptyState
            ghosts
            title={SHOP_COPY.filteredEmptyTitle}
            body={filteredEmptyBody(filters, catalog)}
            cta={SHOP_COPY.resetFilters}
            onCta={clearFilters}
          />
        ) : (
          <ShopSwipeDeck
            products={products ?? []}
            onSwipe={onSwipe}
            onPress={onPress}
            onStorePress={onStorePress}
            onNeedMore={loadMore}
            tail={tail}
            onRetry={retryMore}
            paused={paused}
            endOverlay={deckEnd}
          />
        )}
      </FeedStage>

      <KidsLayerSheet ref={layerRef} position={feedPosition} onPick={switchPosition} />
      <ShopFilterSheet
        ref={filterRef}
        position={feedPosition}
        catalog={catalog}
        groups={groups}
        applied={filters}
        countFor={countFor}
        onApply={applyFilters}
        onVisibleChange={setFilterUp}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  // Коробка фильтра узкая и прижата к полю, как «‹»/«✕» в `Screen`: 40 pt по центру отнимали у
  // имён лент 16 pt, и на 360 pt (частый Android) строка свопа не влезала (D-169). Цель касания
  // добирает hitSlop.
  trigger: { width: 28, height: 40, alignItems: 'flex-end', justifyContent: 'center' },
  triggerDot: {
    position: 'absolute',
    top: 7,
    right: -2,
    width: 9,
    height: 9,
    borderRadius: 5,
    backgroundColor: color.accent,
    borderWidth: 1.5,
    borderColor: color.bg,
  },
  // Под кластером заголовка, носиком в него (кадр 8); `top` считается на месте от safe-area.
  hint: { left: space.gutter },
  // Полосы активных фильтров тут больше нет (владелец 22.09): что фильтр включён, говорит точка
  // на иконке в шапке, а снимается он в самой шторке. Полоса дублировала индикатор и съедала
  // ряд над колодой, то есть платила высотой карточки за то, что и так было видно.
});
