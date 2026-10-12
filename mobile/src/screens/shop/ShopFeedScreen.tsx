import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import type { BottomTabNavigationProp } from '@react-navigation/bottom-tabs';
import { useIsFocused, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { AppState, BackHandler, Keyboard, Linking, Pressable, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import {
  applyShopLookCard,
  favoriteProduct,
  getShopFeed,
  getShopFilters,
  parseShopSearch,
  skipProduct,
} from '../../api/shop';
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
import { TryOnSheet } from '../../components/feed/TryOnSheet';
import type { TryOnSheetHandle } from '../../components/feed/TryOnSheet';
import { KidsBackdrop } from '../../components/kids/KidsIdentity';
import { HintTooltip } from '../../components/shop/HintTooltip';
import { ShopDividerCard } from '../../components/shop/ShopDividerCard';
import { ShopEmptyState } from '../../components/shop/ShopEmptyState';
import { DUEL_COPY, ShopDuelCard } from '../../components/shop/ShopDuelCard';
import { LOOK_COPY, ShopLookCardView } from '../../components/shop/ShopLookCardView';
import { ShopPushAskCard } from '../../components/shop/ShopPushAskCard';
import { ShopSearchEnd } from '../../components/shop/ShopSearchEnd';
import { ShopSearchPanel, useShopSearchParse } from '../../components/shop/ShopSearchPanel';
import type { ShopSearchPanelHandle } from '../../components/shop/ShopSearchPanel';
import { ShopSwipeDeck } from '../../components/shop/ShopSwipeDeck';
import type { DeckInsert, ShopCardSignals, ShopSwipeDirection } from '../../components/shop/ShopSwipeDeck';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { UpdateBanner } from '../../components/ui/UpdateBanner';
import { useTabBarInset } from '../../navigation/FloatingTabBar';
import type { RootStackParamList, TabParamList } from '../../navigation/types';
import { reportAppMetricaEvent } from '../../lib/appMetrica';
import { deckTailReduce } from '../../lib/deckTail';
import { deckEndEdge, feedName, feedSwitchProps } from '../../lib/feedEvents';
import type { FeedSwitchVia } from '../../lib/feedEvents';
import { MAX_DUPLICATE_HOPS } from '../../lib/feedPaging';
import { newInteractionId, nextFeedSessionSeq, recordPagePositions } from '../../lib/feedSignals';
import { shopDeckOpenSource } from '../../lib/funnelEvents';
import { noteShopHeart } from '../../lib/pushPrimer';
import { runPrimerAllow } from '../../lib/pushPrimerFlow';
import { pushNativeAvailable } from '../../lib/pushNative';
import { registerForPush, requestPushPermission } from '../../lib/registerForPush';
import { ASK_COPY } from '../../lib/shopPushAsk';
import { INSERT_GAP } from '../../lib/shopDuel';
import { hydrateInsertDay, INSERTS_PER_SESSION } from '../../lib/shopInsertQuota';
import { retryKindOf } from '../../lib/retryQueue';
import type { FeedPosition } from '../../lib/shopFeed';
import { shopDecisionSignals } from '../../lib/shopSignals';
import {
  catalogProductCount,
  deckEndBody,
  filterAppliedProps,
  pickShopFeedState,
  SHOP_COPY,
  SHOP_FILTERS_EMPTY,
  shopFiltersActive,
  shopFiltersEqual,
  switcherHint,
} from '../../lib/shopScreen';
import type { ShopFilterState } from '../../lib/shopScreen';
import {
  dividerCopy,
  filtersScope,
  fixedFeatures,
  parsedToFilters,
  SEARCH_COPY,
  searchEndCopy,
  withoutChip,
} from '../../lib/shopSearch';
import { countShopSwipe, track } from '../../lib/telemetry';
import { bannerFeedFocus, bannerSwipe } from '../../store/bannerReveal';
import { useFeedMode } from '../../store/feedMode';
import { useProfile } from '../../store/profile';
import { useShop } from '../../store/shop';
import { installShopProbe, reportShopResponse } from '../../store/shopAvailability';
import type { ShopWardrobeNote } from '../../store/shop';
import { useShopDuel } from '../../store/shopDuel';
import { useShopLook } from '../../store/shopLook';
import { useShopPushAsk } from '../../store/shopPushAsk';
import { useShopSearchRecents } from '../../store/shopSearchRecents';
import { useToast } from '../../store/toast';
import { color, space } from '../../theme';
import type { CategoryGroup } from '../../types/category';
import type {
  ShopFilters,
  ShopFilterWithout,
  ShopPosition,
  ShopProductCard,
  ShopRelaxChip,
} from '../../types/shopApi';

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

/** Граница стадии поиска в колоде (вариант Б): `index` — сколько карточек перед ней. */
interface StageDivider {
  index: number;
  dropped: ShopRelaxChip[];
  nextCount: number;
}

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
/** Тишина в ленте дольше этого — новая сессия для потолка вставок (как у сторов вставок). */
const INSERT_SESSION_GAP_MS = 30 * 60 * 1000;

const DUEL_BOTH_TOAST = 'Обе остались в сохранённых';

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
  // Примерка товара (05.10): та же шторка, что в ленте Даром. Пока она открыта, часы внимания
  // карточки стоят: шторка закрывает её на всё время платной примерки (`tryOnUp` ниже в `paused`).
  const tryOnRef = useRef<TryOnSheetHandle>(null);
  const [tryOnUp, setTryOnUp] = useState(false);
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
  const feedScope = useMemo(() => filtersScope(filters), [filters]);
  // Поиск (02.10): границы стадий (вариант Б) встают в колоду разделителями; «остаться» режет
  // колоду на границе и выключает догрузку. Числа «нашлось N» над колодой нет (владелец 03.10).
  const [dividers, setDividers] = useState<StageDivider[]>([]);
  // «Нашлось» по точному скоупу с первой страницы (без учёта скрытого и сохранённого этим
  // человеком). Над колодой его не показываем; он нужен, чтобы пустая колода при живых товарах
  // честно говорила «ты уже всё посмотрела», а не «таких нет» (гейты 04.10).
  const [exactTotal, setExactTotal] = useState<number | null>(null);
  // Поколение отправки запроса (гейты 04.10): пока едет разбор, человек может сменить ленту или
  // применить черновик, и опоздавший ответ не должен перетереть более новое решение. На это
  // время колоду НАКРЫВАЕТ скелетон (`submitting`): свайпать её под старым скоупом незачем. Именно
  // накрывает, а не сменяет: дека остаётся смонтированной и держит свой курсор. Иначе повторный
  // тот же запрос (фильтры не изменились, перезагрузки нет) монтировал деку заново с первой
  // карточки поверх уже пролистанных (гейты 04.10, раунд 2).
  const submitSeq = useRef(0);
  const [submitting, setSubmitting] = useState(false);
  // Сервер умеет поиск (`/shop/filters.search`). Пока словарь не приехал, считаем, что умеет:
  // иначе лупа мигала бы иконкой фильтров на каждом старте.
  const searchEnabled = catalog == null ? true : catalog.search;
  const [stayEnd, setStayEnd] = useState(false);
  // Снимок колоды для догрузки: индекс разделителя считается от длины списка на момент ответа,
  // а не из обновителя setState (там побочным эффектам не место).
  const productsRef = useRef<ShopProductCard[] | null>(null);
  // Вставки колоды (просьба, дуэль, образ): где лёг последний свайп и последняя вставка — от них
  // считается место следующей.
  const lastSwipedAt = useRef(-1);
  const lastInsertIndex = useRef<number | null>(null);
  // Потолок вставок за сессию (владелец 05.10, `lib/shopInsertQuota`): сессия — до 30 минут
  // тишины в ленте, как у просьбы, дуэли и образа.
  const insertSession = useRef({ count: 0, last: 0 });
  const canPlaceInsert = useCallback(() => insertSession.current.count < INSERTS_PER_SESSION, []);
  const placeInsert = useCallback((index: number) => {
    lastInsertIndex.current = index;
    insertSession.current.count += 1;
  }, []);
  // Новая колода (первая страница, смена ленты, поиск, «остаться»): места вставок считались по
  // старой и ничего не значат — снимаем их, иначе вставка всплыла бы посреди чужой колоды или,
  // оказавшись за концом короткой выдачи, держала бы стор и глушила новые (tester 05.10, M-2).
  const resetInserts = useCallback(() => {
    useShopPushAsk.getState().drop();
    useShopDuel.getState().drop();
    useShopLook.getState().drop();
    lastSwipedAt.current = -1;
    lastInsertIndex.current = null;
  }, []);
  useEffect(() => {
    productsRef.current = products;
  }, [products]);

  const load = useCallback(() => {
    const seq = ++loadSeq.current;
    loadingMore.current = false;
    exhausted.current = false;
    cursor.current = null;
    swiped.current = new Set();
    getShopFeed({ position, ...feedScope })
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
        // Новая колода: прежние разделители и «остаться» сброшены вместе с ней.
        setStayEnd(false);
        setExactTotal(page.total);
        const b = page.boundary;
        setDividers(
          b && page.items.length > 0
            ? [{ index: page.items.length, dropped: b.dropped, nextCount: b.next_count }]
            : [],
        );
        resetInserts();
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
  }, [position, feedScope, resetInserts]);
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
      .then(() => getShopFeed({ position, cursor: pageCursor, ...feedScope }))
      .then((page) => {
        if (seq !== loadSeq.current) return;
        cursor.current = page.next_cursor;
        // Пустая страница с курсором — граница на пустую стадию: бэк пропускает пустые сам,
        // но страница стадии может опустеть и от скрытого этим человеком. Курсор есть — идём.
        exhausted.current = page.next_cursor == null;
        recordPagePositions(positions.current, page.items);
        for (const [id, flag] of page.explore) exploreFlags.current.set(id, flag);
        const fresh = page.items.filter((p) => !shownIds.current.has(p.id));
        for (const p of fresh) shownIds.current.add(p.id);
        const base = productsRef.current ?? [];
        const seen = new Set(base.map((p) => p.id));
        const add = fresh.filter((p) => !seen.has(p.id));
        const nextLen = base.length + add.length;
        if (page.boundary) {
          // Граница стадии после карточек этой страницы: разделитель встаёт за последней из них.
          // И на странице без новых карточек тоже (tester 04.10, M-1): иначе следующая стадия
          // въезжала без разделителя, а человек видел товары мимо своего запроса без объяснения.
          const b = page.boundary;
          setDividers((ds) => [
            ...ds.filter((d) => d.index !== nextLen),
            { index: nextLen, dropped: b.dropped, nextCount: b.next_count },
          ]);
        }
        if (add.length > 0) {
          duplicateHops.current = 0;
          setProducts([...base, ...add]);
        } else if (!exhausted.current) {
          if (duplicateHops.current < MAX_DUPLICATE_HOPS) {
            duplicateHops.current += 1;
            hop = true;
          } else {
            exhausted.current = true;
          }
        }
        dispatchTail({ type: 'page', fresh: add.length, exhausted: exhausted.current });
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
  }, [position, feedScope]);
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
    (next: FeedPosition, via: FeedSwitchVia) => {
      const prev = useFeedMode.getState();
      if (next === prev.feedPosition) return;
      setProducts(null); // скелетон → load() по смене deps
      setFilters(SHOP_FILTERS_EMPTY); // смена ленты сбрасывает фильтры (спек §2.3)
      submitSeq.current += 1; // разбор запроса, летящий для прежней ленты, сюда не ляжет
      setSubmitting(false);
      setFeedPosition(next);
      const kidsNext = next === 'kids';
      if (kidsNext !== prev.kids) track('client:kids_mode_toggled', { on: kidsNext });
      // Аналитика v2: сама смена ленты, одна на смену. Переходы из Даром шлёт лента Даром.
      const sw = feedSwitchProps(prev.feedPosition, useFeedMode.getState().feedPosition, via);
      if (sw) track('client:feed_switch', sw);
    },
    [setFeedPosition],
  );
  const pickFromSheet = useCallback(
    (next: FeedPosition) => switchPosition(next, 'sheet'),
    [switchPosition],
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
  const [hintAnchor, setHintAnchor] = useState<{ x: number; mode: 'names' | 'fallback' } | null>(
    null,
  );
  useEffect(() => {
    if (!profileLoaded || hintSeen || !swipedThree || hintAnchor == null) return;
    if (!feedFocused || hintUp) return;
    const show = setTimeout(() => setHintUp(true), 400);
    return () => clearTimeout(show);
  }, [profileLoaded, hintSeen, swipedThree, hintAnchor, feedFocused, hintUp]);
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
      switchPosition(next, 'header');
    },
    [hintUp, hintDone, switchPosition],
  );
  const openLayers = useCallback(() => {
    if (hintUp) hintDone();
    track('client:tap', { target: 'kids_layer_open' });
    layerRef.current?.present();
  }, [hintUp, hintDone]);

  // Полка «Мимо» в избранном вернула товар в ленту (05.10): колода перечитывается с начала, как
  // лента Даром на тот же сигнал (`useFeedSignal`). Первый тик пропускаем: это не возврат.
  const feedReloadSeq = useShop((s) => s.feedReloadSeq);
  const seenReloadSeq = useRef(feedReloadSeq);
  useEffect(() => {
    if (feedReloadSeq === seenReloadSeq.current) return;
    seenReloadSeq.current = feedReloadSeq;
    setProducts(null);
    load();
  }, [feedReloadSeq, load]);

  // ── Возврат с сайта магазина ────────────────────────────────────────────────────────────────
  // Плашки «осталось в сохранённых» (кадр 9) больше нет: владелец 28.09 убрал её после выката.
  const outSeq = useShop((s) => s.outSeq);
  // Ушли к магазину: товар уезжает из колоды, если ещё впереди («лента на следующей карточке»).
  useEffect(() => {
    if (outSeq === 0) return;
    const pending = useShop.getState().pendingReturn;
    if (!pending || swiped.current.has(pending.productId)) return;
    const list = productsRef.current;
    const at = list?.findIndex((p) => p.id === pending.productId) ?? -1;
    if (list == null || at < 0) return;
    setProducts(list.filter((p) => p.id !== pending.productId));
    // Разделители за уехавшей карточкой сдвигаются на одну, чтобы стоять у той же границы.
    setDividers((ds) => ds.map((d) => (d.index > at ? { ...d, index: d.index - 1 } : d)));
    useShopPushAsk.getState().shiftIndex(at);
    useShopDuel.getState().shiftIndex(at);
    useShopLook.getState().shiftIndex(at);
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
  // ── Карточка-дуэль (05.10) ─────────────────────────────────────────────────────────────────
  // Счёт сессии и сама карточка — `store/shopDuel.ts`, пару подбирает сервер.
  const duelSlot = useShopDuel((st) => st.slot);
  const duelInsert = useMemo<DeckInsert | null>(() => {
    if (!duelSlot) return null;
    const { duel, phase } = duelSlot;
    const duelStore = useShopDuel.getState;
    return {
      key: duelSlot.key,
      index: duelSlot.index,
      node: (
        <ShopDuelCard
          duel={duel}
          onPick={(side, via) => duelStore().pick(side, via)}
          onBoth={() => duelStore().both()}
          onUndo={() => duelStore().undo()}
          chosen={duelSlot.chosen}
        />
      ),
      a11yLabel:
        phase === 'pair'
          ? `${DUEL_COPY.title} ${duel.left.title} или ${duel.right.title}`
          : `${DUEL_COPY.resultKicker}: ${(duelSlot.chosen === 'left' ? duel.left : duel.right).title}`,
      actions:
        phase === 'pair'
          ? [
              { name: 'left', label: `Выбрать: ${duel.left.title}` },
              { name: 'right', label: `Выбрать: ${duel.right.title}` },
              { name: 'both', label: DUEL_COPY.both },
              { name: 'skip', label: 'Пропустить' },
            ]
          : [
              { name: 'undo', label: DUEL_COPY.undo },
              { name: 'skip', label: 'Дальше' },
            ],
      onAction: (name) => {
        if (name === 'left' || name === 'right') duelStore().pick(name, 'label');
        else if (name === 'both') duelStore().both();
        else if (name === 'undo') duelStore().undo();
        else duelStore().leave('skip');
      },
      onSwipe: (dir) => {
        if (duelStore().gone(dir) === 'both') showToast(DUEL_BOTH_TOAST);
      },
      leave: duelSlot.leave,
    };
  }, [duelSlot, showToast]);

  const onSwipe = useCallback(
    (product: ShopProductCard, dir: ShopSwipeDirection, collected: ShopCardSignals | null) => {
      swiped.current.add(product.id);
      swipeCount.current += 1;
      // Счётчик захода для `client:session_end` (аналитика v2, волна 2): `sw_shop` / `sw_kids`.
      // Только карточки товаров: вставки колоды (дуэль, образ, просьба) шлют свои события.
      countShopSwipe(kids ? 'kids' : 'shop');
      lastSwipedAt.current = productsRef.current?.findIndex((p) => p.id === product.id) ?? -1;
      const swipeAt = Date.now();
      if (swipeAt - insertSession.current.last > INSERT_SESSION_GAP_MS) {
        insertSession.current.count = 0;
      }
      insertSession.current.last = swipeAt;
      // Карточка образа встаёт по счёту всех карточек сессии, не сердечек (холст: «не раньше
      // 8-й карточки»). Только в основной ленте, как и дуэль.
      if (!kids) {
        useShopLook.getState().noteSwipe({
          swipedAt: () => lastSwipedAt.current,
          lastInsert: () => lastInsertIndex.current,
          placed: placeInsert,
          canPlace: canPlaceInsert,
        });
      }
      bannerSwipe(); // D-172: первый свайп заводит отсчёт до въезда плашек
      if (swipeCount.current === 3) setSwipedThree(true); // указка на переключатель (D-169)
      // S-LOG: довесок решения. interaction_id один на решение — повтор из очереди сервер дедупит.
      const signals = shopDecisionSignals({
        interactionId: newInteractionId(),
        collected,
        position: positions.current.get(product.id),
        sessionSeq: nextFeedSessionSeq(),
        explore: exploreFlags.current.get(product.id),
        // Поиск (02.10): признаки, которые несёт сам запрос, решение под ним не кредитует.
        fixed: filtered ? fixedFeatures(filters) : undefined,
      });
      if (dir === 'take') {
        // Карточка-просьба об уведомлениях ложится в колоду по счёту сердечек (3, 9, 15; холст,
        // кадр 05) — за следующую карточку: та уже выглядывает из стопки, подменять её нельзя.
        const at = productsRef.current?.findIndex((p) => p.id === product.id) ?? -1;
        if (at >= 0) {
          // Не ближе INSERT_GAP товаров к прошлой вставке (tester 05.10, L-3).
          const last = lastInsertIndex.current;
          const askAt = last == null ? at + 2 : Math.max(at + 2, last + INSERT_GAP);
          const { hearts, asked } = noteShopHeart(product, askAt, canPlaceInsert());
          if (asked) placeInsert(askAt);
          // Дуэль и образ — только в основной ленте: в Kids пара из взрослых сохранённых и образ
          // из основной ленты были бы чужими (tester 05.10, L-4).
          if (!kids) {
            useShopDuel.getState().noteHeart(product, hearts, asked, {
              swipedAt: () => lastSwipedAt.current,
              lastInsert: () => lastInsertIndex.current,
              placed: placeInsert,
              canPlace: canPlaceInsert,
            });
          }
        }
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
    [dispatchUnseen, onDecisionError, filtered, filters, kids, canPlaceInsert, placeInsert],
  );
  // ── Карточка-просьба об уведомлениях (05.10) ───────────────────────────────────────────────
  const askPending = useShopPushAsk((s) => s.pending);
  const [askBusy, setAskBusy] = useState(false);
  // Лестница с диска и разрешение ОС читаются заранее: решение на сердечке синхронное. Разрешение
  // перечитываем при возврате в приложение — его могли включить или выключить в настройках.
  useEffect(() => {
    const ask = useShopPushAsk.getState();
    void ask.hydrate();
    void hydrateInsertDay();
    void ask.refreshPermission();
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') void useShopPushAsk.getState().refreshPermission();
    });
    return () => sub.remove();
  }, []);
  // Знаменатель к согласиям: событие на каждую вставшую карточку, тот же тип, что у праймера.
  useEffect(() => {
    if (!askPending) return;
    track('client:push_primer_shown', {
      trigger: 'shop_heart',
      kind: askPending.kind,
      step: askPending.step,
      cycle: askPending.cycle,
    });
  }, [askPending]);
  const acceptAsk = useCallback(
    (via: 'button' | 'swipe') => {
      const shown = useShopPushAsk.getState().pending;
      if (!shown || askBusy) return;
      const props = { trigger: 'shop_heart', step: shown.step, cycle: shown.cycle, via };
      if (shown.kind === 'settings') {
        // ОС диалог больше не покажет: только системные настройки. Включила там или нет, мы не
        // узнаем до возврата, поэтому шаг лестницы засчитывается как показ без согласия; если
        // включила, карточку дальше гасит само разрешение.
        useShopPushAsk.getState().close();
        useShopPushAsk.getState().settle(false, Date.now());
        track('client:push_settings_open', props);
        void Linking.openSettings().catch(() => undefined);
        return;
      }
      // Свайпом карточка уже улетела: снимаем её сразу, диалог ОС ответит поверх ленты. Кнопкой —
      // держим на месте с крутилкой, пока диалог не ответит.
      if (via === 'swipe') useShopPushAsk.getState().close();
      setAskBusy(true);
      void (async () => {
        const { outcome } = await runPrimerAllow({
          requestPermission: requestPushPermission,
          register: () => void registerForPush({ force: true }),
          supported: pushNativeAvailable,
        });
        const granted = outcome === 'granted';
        void useShopPushAsk.getState().refreshPermission();
        useShopPushAsk.getState().close();
        useShopPushAsk.getState().settle(granted, Date.now());
        track('client:push_permission', { ...props, granted });
        setAskBusy(false);
      })();
    },
    [askBusy],
  );
  const declineAsk = useCallback((via: 'button' | 'swipe') => {
    const shown = useShopPushAsk.getState().close();
    if (!shown) return;
    useShopPushAsk.getState().settle(false, Date.now());
    track('client:push_ask_decline', { step: shown.step, cycle: shown.cycle, via });
  }, []);
  const askInsert = useMemo<DeckInsert | null>(() => {
    if (!askPending) return null;
    const copy = askPending.kind === 'settings' ? ASK_COPY.settings : ASK_COPY.ask;
    return {
      key: `push-ask-${askPending.product.id}`,
      index: askPending.index,
      node: (
        <ShopPushAskCard
          kind={askPending.kind}
          product={askPending.product}
          busy={askBusy}
          onAccept={() => acceptAsk('button')}
        />
      ),
      a11yLabel: `${copy.title}. ${copy.body}`,
      actions: [
        { name: 'accept', label: copy.a11yCta },
        { name: 'decline', label: ASK_COPY.notNow },
      ],
      onAction: (name) => (name === 'accept' ? acceptAsk('button') : declineAsk('button')),
      onSwipe: (dir) => (dir === 'take' ? acceptAsk('swipe') : declineAsk('swipe')),
    };
  }, [askPending, askBusy, acceptAsk, declineAsk]);
  // ── Карточка образа (05.10) ─────────────────────────────────────────────────────────────────
  const lookSlot = useShopLook((st) => st.slot);
  const [lookBusy, setLookBusy] = useState(false);
  const tryLook = useCallback(() => {
    const slot = useShopLook.getState().slot;
    if (!slot || lookBusy) return;
    setLookBusy(true);
    applyShopLookCard(slot.card)
      .then(({ look_id, added }) => {
        track('client:shop_look_card_tryon', { saved_items_added: added });
        useShopLook.getState().tried();
        rootNav.navigate('LookComposer', { lookId: look_id, autoTryOn: true });
      })
      .catch((e: unknown) => {
        showToast(
          e instanceof ApiClientError && e.message ? e.message : 'Не получилось сохранить образ.',
        );
      })
      .finally(() => setLookBusy(false));
  }, [lookBusy, rootNav, showToast]);
  const lookInsert = useMemo<DeckInsert | null>(() => {
    if (!lookSlot) return null;
    return {
      key: lookSlot.key,
      index: lookSlot.index,
      node: <ShopLookCardView card={lookSlot.card} busy={lookBusy} onTry={tryLook} />,
      a11yLabel: `${lookSlot.card.kicker}. ${lookSlot.card.title}`,
      actions: [
        { name: 'try', label: LOOK_COPY.cta },
        { name: 'skip', label: 'Пропустить' },
      ],
      onAction: (name) => (name === 'try' ? tryLook() : useShopLook.getState().leave('skip')),
      onSwipe: () => useShopLook.getState().gone(),
      leave: lookSlot.leave,
    };
  }, [lookSlot, lookBusy, tryLook]);

  const deckInserts = useMemo(() => {
    const out: DeckInsert[] = [];
    if (askInsert) out.push(askInsert);
    if (duelInsert) out.push(duelInsert);
    if (lookInsert) out.push(lookInsert);
    return out;
  }, [askInsert, duelInsert, lookInsert]);

  // Тап по карточке → экран товара. `client:product_open` шлёт сам экран (аналитика v2, волна 2;
  // прежний `shop_card_tap` новый бандл не шлёт: два события на одно открытие задвоили бы
  // воронку). Источник — лента или поиск: результаты поиска живут в этой же колоде.
  const onPress = useCallback(
    (product: ShopProductCard) => {
      const source = shopDeckOpenSource({ kids, searched: filtered });
      rootNav.navigate('ShopProduct', { id: product.id, from: 'feed', source });
    },
    [rootNav, kids, filtered],
  );
  // Чип магазина на карточке → экран магазина (кадр 14). Своего события в allowlist'е
  // `analytics.py` нет; воронка магазина видна по `product_open {source: 'store'}` из сетки.
  const onStorePress = useCallback(
    (product: ShopProductCard) => rootNav.navigate('ShopStore', { id: product.store.id }),
    [rootNav],
  );
  // Пилюля «Try on» на карточке → шторка примерки. Событие открытия пишет сама шторка.
  const onTryOn = useCallback(
    (product: ShopProductCard) => tryOnRef.current?.openProduct(product),
    [],
  );

  // ── Фильтры и поиск (пересмотр 02.10) ────────────────────────────────────────────────────────
  // Шторка на пять секций и иконка «фильтры» ушли: лупа в шапке, поле поиска на месте имён
  // лент, а под ним один экран поиска: чипы осей и их редакторы прямо под чипами, без шторок
  // (владелец 03.10: «всё должно быть в рамках одного экрана»). Над колодой про активный запрос
  // говорит только точка на лупе: строка чипов под шапкой отнимала высоту у карточки (владелец
  // 03.10). Применение одно на всё: `applyFilters` перезагружает колоду под новый скоуп.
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
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState('');
  const parse = useShopSearchParse(searchOpen ? query : '', position);
  const recents = useShopSearchRecents((s) => s.recents);
  const pushRecent = useShopSearchRecents((s) => s.push);
  const removeRecent = useShopSearchRecents((s) => s.remove);
  // Черновик уточнений: экран поиска правит его чипами и редакторами осей, колода меняется
  // только по «Показать» или по запросу из поля. «Отмена» черновик бросает.
  const [draft, setDraft] = useState<ShopFilterState>(SHOP_FILTERS_EMPTY);
  // Поле открывается пустым: под активным запросом панель показывает его чипы («Сейчас ищем»),
  // а остаток слов стоит среди них своим чипом и возвращается в поле по тапу.
  const panelRef = useRef<ShopSearchPanelHandle>(null);
  // Проявление и уход стартуют сразу из обработчика, на UI-потоке, не дожидаясь рендера экрана.
  const showSearch = useCallback((on: boolean) => {
    panelRef.current?.reveal(on);
    if (!on) Keyboard.dismiss();
    setSearchOpen(on);
  }, []);
  const openSearch = useCallback(() => {
    if (hintUp) hintDone();
    track('client:tap', { target: 'search_open' });
    setQuery('');
    setDraft(filters);
    showSearch(true);
  }, [filters, hintUp, hintDone, showSearch]);
  const closeSearch = useCallback(() => showSearch(false), [showSearch]);
  // Текст запроса в путь: разбор уже готов для этого текста или снимается сейчас; отказ разбора
  // это поиск по словам как есть, а не ошибка. Запрос ложится поверх черновика: размер,
  // выбранный в этом же заходе, переживает «джинсы» из поля. Пустой ввод ничего не меняет.
  const submitSearch = useCallback(
    (raw: string) => {
      const q = raw.trim();
      showSearch(false);
      // Любая синхронная ветка гасит и поколение, и флаг: ответ прежнего разбора, ещё летящий,
      // выйдет по поколению, не сняв `submitting`, и скелетон остался бы навсегда (раунд 2).
      if (!q) {
        // «Найти» с пустым полем: применяем то, что выбрано чипами, а не бросаем черновик молча.
        submitSeq.current += 1;
        setSubmitting(false);
        applyFilters(draft);
        return;
      }
      pushRecent(q);
      const base = { ...draft, q: '' };
      const ready = parse.forQuery === q ? parse.value : null;
      if (ready) {
        submitSeq.current += 1;
        setSubmitting(false);
        applyFilters(parsedToFilters(ready, base));
        return;
      }
      const seq = ++submitSeq.current;
      setSubmitting(true);
      void parseShopSearch(q, position)
        .catch(() => null)
        .then((parsed) => {
          if (seq !== submitSeq.current) return;
          setSubmitting(false);
          applyFilters(parsed ? parsedToFilters(parsed, base) : { ...base, q });
        });
    },
    [draft, parse, position, pushRecent, applyFilters, showSearch],
  );
  // «Показать N товаров»: черновик в колоду, поиск закрыт.
  const applyDraft = useCallback(() => {
    submitSeq.current += 1;
    setSubmitting(false);
    showSearch(false);
    applyFilters(draft);
  }, [applyFilters, draft, showSearch]);
  // Аппаратная «Назад» на Android закрывает поиск, а не уводит с экрана (гейты 04.10).
  // Только пока лента в фокусе: таб-бар под оверлеем доступен, и на чужой вкладке первое
  // «Назад» иначе уходило бы на закрытие невидимой панели (раунд 2).
  useEffect(() => {
    if (!searchOpen || !feedFocused) return;
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      showSearch(false);
      return true;
    });
    return () => sub.remove();
  }, [searchOpen, feedFocused, showSearch]);
  // Чип остатка слов возвращает текст в поле, экран поиска остаётся.
  const editQuery = useCallback(() => setQuery(draft.q), [draft.q]);
  const onAxisOpen = useCallback(() => track('client:tap', { target: 'refine_open' }), []);
  const dropChip = useCallback(
    (chip: ShopFilterWithout['chip']) => applyFilters(withoutChip(filters, chip)),
    [applyFilters, filters],
  );
  // «Сбросить всё»: под применённым запросом это одно решительное действие (колода без
  // фильтров, поиск закрыт); если применять ещё нечего, сбрасывается только черновик.
  const resetSearch = useCallback(() => {
    if (!shopFiltersActive(filters)) {
      setDraft(SHOP_FILTERS_EMPTY);
      return;
    }
    submitSeq.current += 1;
    setSubmitting(false);
    showSearch(false);
    clearFilters();
  }, [filters, clearFilters, showSearch]);

  // Кадр «таких пока нет»: счётчики «без одного чипа» по текущему скоупу, только когда он нужен.
  // Ответ хранится вместе со своим скоупом: чужой (от прежних фильтров) не показывается.
  const [scopedBy, setScopedBy] = useState<{ scope: typeof feedScope; value: ShopFilters } | null>(null);
  const scoped = scopedBy?.scope === feedScope ? scopedBy.value : null;
  const emptyUnderFilter = products != null && products.length === 0 && filtered;
  useEffect(() => {
    if (!emptyUnderFilter) return;
    let alive = true;
    getShopFilters(position, feedScope)
      .then((f) => alive && setScopedBy({ scope: feedScope, value: f }))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [emptyUnderFilter, position, feedScope]);

  // Разделители стадий в колоде (вариант Б): «Дальше» убирает разделитель, под ним уже лежит
  // следующая стадия; «Остаться» режет колоду на границе, глушит догрузку и ответ в пути.
  const passDivider = useCallback((index: number) => {
    track('client:tap', { target: 'search_divider_more' });
    setDividers((ds) => ds.filter((d) => d.index !== index));
  }, []);
  const stayAt = useCallback((index: number) => {
    track('client:tap', { target: 'search_divider_stay' });
    loadSeq.current += 1;
    loadingMore.current = false;
    exhausted.current = true;
    cursor.current = null;
    setDividers([]);
    resetInserts();
    setStayEnd(true);
    setProducts((cur) => (cur == null ? cur : cur.slice(0, index)));
    dispatchTail({ type: 'page', fresh: 0, exhausted: true });
  }, [resetInserts]);
  const deckDividers = useMemo(
    () =>
      dividers.map((d) => ({
        index: d.index,
        node: (
          <ShopDividerCard
            copy={dividerCopy(d.dropped, d.nextCount, filters, catalog)}
            onMore={() => passDivider(d.index)}
            onStay={() => stayAt(d.index)}
          />
        ),
      })),
    [dividers, filters, catalog, passDivider, stayAt],
  );

  // ── Паузы dwell-часов ────────────────────────────────────────────────────────────────────────
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => setAppActive(next === 'active'));
    return () => sub.remove();
  }, []);
  const paused = !appActive || !feedFocused || searchOpen || submitting || tryOnUp;
  // D-172: часы въезда плашек над лентой — общие с лентой Даром (`store/bannerReveal.ts`).
  useEffect(() => {
    bannerFeedFocus('shop', !paused);
    return () => bannerFeedFocus('shop', false);
  }, [paused]);

  // «Открыть SWAP Даром» в конце колоды и при пустом каталоге — смена ленты кнопкой (`cta`).
  const openFree = useCallback(() => switchPosition('free', 'cta'), [switchPosition]);
  const openSaved = useCallback(() => navigation.navigate('Favorites'), [navigation]);

  const state = pickShopFeedState({
    loaded: products != null,
    failed: loadFailed,
    count: products?.length ?? 0,
    filtered,
    exhausted: false, // конец колоды знает дека: она рисует `endOverlay`, когда карточки кончились
    catalogCount: catalogProductCount(catalog),
  });

  // Аналитика v2: `client:deck_end` — один раз на опустошение. Колоду, долистанную свайпами,
  // замечает сама дека (`onDeckEnd`); здесь второй путь к тому же экрану — пустая первая страница
  // при живом каталоге («ты пересмотрела всё»: всё скрыто или сохранено). Защёлка взводится, когда
  // экран конца ушёл (новая колода, смена ленты), иначе поздний ответ каталога или смена позиции
  // без перезагрузки колоды прислали бы второй конец того же опустошения.
  const deckEndFeed = feedName(feedPosition);
  const onDeckEnd = useCallback(
    () => track('client:deck_end', { feed: deckEndFeed }),
    [deckEndFeed],
  );
  const emptyEndSent = useRef(false);
  useEffect(() => {
    const atEnd = state === 'deck_end';
    const edge = deckEndEdge(emptyEndSent.current, { hasCard: !atEnd, atEnd });
    emptyEndSent.current = edge.sent;
    if (edge.send) onDeckEnd();
  }, [state, onDeckEnd]);
  const deckEnd = filtered ? (
    // Конец колоды под запросом: после «Остаться» это всё точное, иначе кончились и стадии.
    <ShopEmptyState
      title={stayEnd ? SEARCH_COPY.stayEndTitle : SEARCH_COPY.filteredEndTitle}
      body={stayEnd ? SEARCH_COPY.stayEndBody(products?.length ?? 0) : SEARCH_COPY.filteredEndBody}
      cta={SEARCH_COPY.resetAll}
      onCta={clearFilters}
      secondary={{ label: SHOP_COPY.deckEndSaved, onPress: openSaved }}
    />
  ) : (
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
      // D-169: имена трёх лент в строке заголовка; шторка — по тапу на активное имя. Шапка в
      // поиске не меняется: экран поиска ложится поверх неё оверлеем со своим полем (03.10).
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
          onPress={openSearch}
          hitSlop={{ top: 10, bottom: 10, left: 12, right: 16 }}
          style={styles.trigger}
          accessibilityRole="button"
          accessibilityLabel={
            !searchEnabled
              ? SEARCH_COPY.filtersTitle
              : filtered
                ? SEARCH_COPY.a11ySearchActive
                : SEARCH_COPY.a11ySearch
          }
        >
          {/* Лупа обещает поле поиска; без поиска на сервере экран работает чипами, и иконка
              честно говорит «фильтры». */}
          <Ionicons name={searchEnabled ? 'search' : 'options-outline'} size={22} color={color.ink} />
          {/* Метка активного запроса: сердечко размером с прежнюю точку (владелец 03.10).
              Под ним то же сердечко цвета фона чуть крупнее: кайма, отделяющая метку от лупы. */}
          {filtered ? (
            <View style={styles.triggerMark} pointerEvents="none">
              <Ionicons name="heart" size={15} color={color.bg} style={styles.triggerMarkHalo} />
              <Ionicons name="heart" size={11} color={color.accent} />
            </View>
          ) : null}
        </Pressable>
      }
    >
      {/* Под экраном поиска указке не место: она всплыла бы поверх него (tester 04.10). */}
      {hintUp && hintAnchor != null && !searchOpen ? (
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
      {/* Плашки «уведомления не включены» над лентой Shop больше нет (владелец 05.10): просьба
          стоит в колоде карточкой, по счёту сердечек (`lib/shopPushAsk.ts`). */}
      <EventBanner />

      {/* Сцена в своей коробке: пока едет разбор запроса, скелетон НАКРЫВАЕТ её, а дека под
          ним остаётся смонтированной и держит курсор (гейты 04.10, раунд 2). */}
      <View style={styles.stage}>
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
            // «Таких пока нет» (02.10): честный ноль с «без него N» по каждому чипу.
            <ShopSearchEnd
              copy={searchEndCopy(
                filters,
                catalog,
                scoped?.without ?? [],
                catalog?.stores.length ?? 0,
                exactTotal,
              )}
              onDrop={dropChip}
              onReset={clearFilters}
            />
          ) : (
            <ShopSwipeDeck
              products={products ?? []}
              onSwipe={onSwipe}
              onPress={onPress}
              onStorePress={onStorePress}
              onTryOn={onTryOn}
              onNeedMore={loadMore}
              tail={tail}
              onRetry={retryMore}
              paused={paused}
              endOverlay={deckEnd}
              onDeckEnd={onDeckEnd}
              dividers={deckDividers}
              inserts={deckInserts}
            />
          )}
        </FeedStage>
        {submitting ? (
          <View style={styles.stageCover}>
            <FeedSkeleton />
          </View>
        ) : null}
      </View>

      {/* Экран поиска: оверлей поверх ленты и её шапки, смонтирован всегда (закрытый прозрачен
          и не ловит касаний), поэтому открывается и уходит без монтажа. */}
      <ShopSearchPanel
        ref={panelRef}
        open={searchOpen}
        searchEnabled={searchEnabled}
        topInset={insets.top}
        bottomInset={tabBarInset}
        position={position}
        query={query}
        onQuery={setQuery}
        onCancel={closeSearch}
        parse={parse}
        catalog={catalog}
        groups={groups}
        recents={recents}
        applied={filters}
        draft={draft}
        onDraft={setDraft}
        onSubmit={submitSearch}
        onRemoveRecent={removeRecent}
        onEditQuery={editQuery}
        onApply={applyDraft}
        onReset={resetSearch}
        onAxisOpen={onAxisOpen}
      />

      <KidsLayerSheet ref={layerRef} position={feedPosition} onPick={pickFromSheet} />
      <TryOnSheet ref={tryOnRef} onVisibleChange={setTryOnUp} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  // Коробка фильтра узкая и прижата к полю, как «‹»/«✕» в `Screen`: 40 pt по центру отнимали у
  // имён лент 16 pt, и на 360 pt (частый Android) строка свопа не влезала (D-169). Цель касания
  // добирает hitSlop.
  trigger: { width: 28, height: 40, alignItems: 'flex-end', justifyContent: 'center' },
  // Коробка 15×15 на месте прежней точки 9 pt: центры совпадают, сердечко 11 pt весит столько же.
  triggerMark: {
    position: 'absolute',
    top: 4,
    right: -5,
    width: 15,
    height: 15,
    alignItems: 'center',
    justifyContent: 'center',
  },
  triggerMarkHalo: { position: 'absolute' },
  // Под кластером заголовка, носиком в него (кадр 8); `top` считается на месте от safe-area.
  hint: { left: space.gutter },
  stage: { flex: 1 },
  // Плотный фон: под скелетоном не должна просвечивать колода прежнего запроса.
  stageCover: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: color.bg },
  // Полосы над колодой нет и в поиске (владелец 22.09 и снова 03.10): что запрос включён,
  // говорит точка на лупе, а чипы осей и их редакторы живут на экране поиска (`ShopSearchPanel`).
  // Строка под шапкой платила высотой карточки за то, что нужно раз в минуту.
});
