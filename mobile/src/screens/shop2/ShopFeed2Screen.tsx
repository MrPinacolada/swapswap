/**
 * Лента магазинов 2.0 — вертикальная, одна вещь на экран (`11-wave2-spec.md` шаг 4; холст
 * `Feed*` 13–13о). Выдача та же (`GET /shop/feed` страницами по 10, алгоритм не меняется, решение
 * 15.10); меняется жест и сигналы (5.2): пролистнула ≥ 0,5 с — скип `scroll` со скоростью жеста,
 * крестик — `dismiss` сразу, пролёты и плюсы без сердца — пакетом просмотров раз в страницу.
 *
 * Режимы шапки: «Для тебя» с лупой; 13к «‹ Сумка к пальто» (опора из Шкафа, «Не хватает»,
 * «Сегодня»); 13ж «‹ Похожие». Конец ленты (13н), загрузка (13л), нет связи (13о), первый заход
 * (13в) — здесь же. Свайп-колода 1.x остаётся во входе (`OnbDeckScreen`).
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useIsFocused, useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Image } from 'expo-image';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  AppState,
  BackHandler,
  FlatList,
  Keyboard,
  Linking,
  PixelRatio,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
  type ViewToken,
} from 'react-native';
import Reanimated, {
  Easing,
  FadeIn,
  FadeOut,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import {
  addProductToWardrobe,
  applyShopLookCard,
  favoriteProduct,
  getShopFeed,
  getShopFilters,
  getShopProduct,
  parseShopSearch,
  postShopViews,
  reclaimShopMissed,
  skipProduct,
  unfavoriteProduct,
  type ShopDecisionSignals,
  type ShopViewRow,
} from '../../api/shop';
import { getTryonSavedPending, markTryonSavedSeen } from '../../api/style';
import { swipeQueue } from '../../api/swipeQueue';
import { ShopDividerCard } from '../../components/shop/ShopDividerCard';
import { ShopGoSheet, type ShopGoHandle } from '../../components/shop/ShopGoSheet';
import { ShopSearchEnd } from '../../components/shop/ShopSearchEnd';
import { ShopSearchPanel, useShopSearchParse, type ShopSearchPanelHandle } from '../../components/shop/ShopSearchPanel';
import { Img } from '../../components/ui/Img';
import { newInteractionId, nextFeedSessionSeq } from '../../lib/feedSignals';
import { blurCacheKey, cardPhotoFit } from '../../lib/glassBand';
import { haptics } from '../../lib/haptics';
import { noteShopHeart } from '../../lib/pushPrimer';
import { runPrimerAllow } from '../../lib/pushPrimerFlow';
import { pushNativeAvailable } from '../../lib/pushNative';
import { registerForPush, requestPushPermission } from '../../lib/registerForPush';
import { productPicture } from '../../lib/shopCard';
import { shopWardrobeAddError } from '../../lib/shopWardrobe';
import { INSERT_GAP } from '../../lib/shopInserts';
import { hydrateInsertDay, INSERTS_PER_SESSION } from '../../lib/shopInsertQuota';
import {
  filterAppliedProps,
  SHOP_FILTERS_EMPTY,
  shopFiltersActive,
  shopFiltersEqual,
  type ShopFilterState,
} from '../../lib/shopScreen';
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
import { isDone, showNoCredits, startSaved, watchSaved } from '../../lib/tryonSaved';
import { exitKind, exitVelocity, ViewTracker, type ViewRecord } from '../../lib/verticalFeed';
import { glyphOf } from '../../lib/zodiac';
import { NOTCH_R } from '../../navigation/TabBar2';
import type { RootStackParamList, TabParamList } from '../../navigation/types';
import { useConnectivity } from '../../store/connectivity';
import { useShop } from '../../store/shop';
import { useShopLook } from '../../store/shopLook';
import { useShopPushAsk, type AskPending } from '../../store/shopPushAsk';
import { useShopSearchRecents } from '../../store/shopSearchRecents';
import { useToast } from '../../store/toast';
import { color, dur, easeOut, font } from '../../theme';
import type { CategoryGroup } from '../../types/category';
import type { ShopProductCard } from '../../types/shop';
import type { TryonSaved } from '../../types/style';
import type {
  ShopCardReason,
  ShopFilters,
  ShopFilterWithout,
  ShopLookCard,
  ShopOutEntry,
  ShopRelaxChip,
} from '../../types/shopApi';
import { FeedCard2, type FeedStatus, type FeedTryon } from './FeedCard2';
import { FeedTryOnFailInsert } from './FeedTryOnFailInsert';
import { FeedLookInsert, FeedPushAskInsert } from './FeedInserts';
import { openLimit, openPaywall } from '../../lib/paywall';

const PAGE = 10;
const FIRST_VISIT_KEY = 'feed2_first_visit_v1';
const FIRST_HEART_KEY = 'feed2_first_heart_v1';
const FIRST_DISMISS_KEY = 'feed2_first_dismiss_v1';
/** Крестик: через сколько лента сама листает дальше (первый раз — после подписи). */
const ADVANCE_MS = 350;
const ADVANCE_FIRST_MS = 1200;
/** Сколько после касания лента не двигается сама: палец только что мог начать жест. */
const TRYON_JUMP_AFTER_TOUCH_MS = 500;
const CAPTION_MS = 2000;
/** Видимость считается с 80 % (architect): одна вещь на экран, соседние не текущие. */
const VIEWABILITY = { itemVisiblePercentThreshold: 80 };
const EXPO = Easing.bezier(...easeOut);
/** Лента заходит под бар на глубину выемки под диском «+» (`TabNavigator2`): всё, что стоит от
 *  низа, отсчитывается от кромки бара. */
const UNDER_BAR = NOTCH_R;
/** Номер пакета просмотров в процессе — ключ задачи в очереди повторов (на экран не завязан:
 *  повторное открытие ленты не должно заменить ждущий пакет прошлого захода). */
let viewBatchSeq = 0;

/** Тишина в ленте дольше этого — новая сессия вставок (как в колоде 1.x). */
const INSERT_SESSION_GAP_MS = 30 * 60 * 1000;

/**
 * Вставка ленты (решение 20.10): живёт в экране до смены выдачи, а не в сторе — пролистнутая
 * вставка остаётся на месте, и лента не прыгает, если вернуться к ней. `at` — сколько товаров
 * лежит перед ней.
 */
type Insert =
  | { kind: 'look'; key: string; at: number; card: ShopLookCard; lookId?: number }
  | { kind: 'ask'; key: string; at: number; ask: AskPending; settled: boolean; granted: boolean }
  // Волна 3 (13е′, 13е‴): готовая фоновая примерка следующей карточкой и сбой, если вещь уже пролистнута.
  | { kind: 'tryon'; key: string; at: number; product: ShopProductCard; run: TryonSaved }
  | { kind: 'tryonFail'; key: string; at: number; product: ShopProductCard; run: TryonSaved };

/** Граница стадии поиска (вариант Б, 04.10): точный запрос кончился, дальше без снятого чипа. */
interface StageDivider {
  key: string;
  at: number;
  dropped: ShopRelaxChip[];
  nextCount: number;
}

type Row =
  | { kind: 'product'; product: ShopProductCard; pi: number }
  | { kind: 'insert'; insert: Insert }
  | { kind: 'divider'; divider: StageDivider }
  | { kind: 'searchEmpty' }
  | { kind: 'end' };
interface CardMeta {
  page: number;
  position: number;
  explore?: boolean;
  reason?: ShopCardReason;
}

async function onceFlag(key: string): Promise<boolean> {
  try {
    if ((await AsyncStorage.getItem(key)) === '1') return false;
    await AsyncStorage.setItem(key, '1');
    return true;
  } catch {
    return false;
  }
}

export function ShopFeed2Screen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const route = useRoute<RouteProp<TabParamList, 'Shops'>>();
  const query = route.params?.query ?? null;
  const similar = route.params?.similar ?? null;
  // Волна 3: «В твоём направлении» с результата мудборда.
  const styleMode = route.params?.style ?? null;
  const styleSeq = styleMode?.seq ?? null;
  useEffect(() => {
    if (styleSeq != null) track('client:style_feed_open', {});
  }, [styleSeq]);
  // «В духе знака» с карты знака: профиль знака вверх, «не подходит» — фильтром.
  const signMode = route.params?.sign ?? null;
  const signSeq = signMode?.seq ?? null;
  useEffect(() => {
    if (signSeq != null) track('client:sign_feed_open', {});
  }, [signSeq]);
  const showToast = useToast((s) => s.show);
  const offline = useConnectivity((s) => s.offline);
  const dispatchUnseen = useShop((s) => s.dispatchUnseen);
  const reduce = useReducedMotion();

  const [height, setHeight] = useState(0);
  const [width, setWidth] = useState(0);
  const [items, setItems] = useState<ShopProductCard[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [ended, setEnded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saved, setSaved] = useState<ReadonlySet<number>>(new Set());
  const [inWardrobe, setInWardrobe] = useState<ReadonlySet<number>>(new Set());
  const [dismissed, setDismissed] = useState<ReadonlySet<number>>(new Set());
  const [caption, setCaption] = useState<{ id: number; kind: 'saved' | 'dismissed' } | null>(null);
  const [current, setCurrent] = useState(0);
  const [hint, setHint] = useState(false);
  const [lastPhoto, setLastPhoto] = useState<string | null>(null);
  const [inserts, setInserts] = useState<Insert[]>([]);
  const [insertBusy, setInsertBusy] = useState<string | null>(null);

  const list = useRef<FlatList<Row>>(null);
  // Волна 3 (5.5): фоновые примерки вещей ленты — ход по товару, слежение, отметка «показана».
  const [runs, setRuns] = useState<ReadonlyMap<number, TryonSaved>>(new Map());
  const [starting, setStarting] = useState<ReadonlySet<number>>(new Set());
  const watchers = useRef(new Map<number, () => void>());
  const seenSent = useRef(new Set<number>());
  const go = useRef<ShopGoHandle>(null);
  /** Товар → его вещь в Шкафу (ответ «В шкаф»): строка «Лежит в Шкафу» открывает с ней конструктор. */
  const wardrobeIds = useRef(new Map<number, number>());
  const tracker = useRef(new ViewTracker(nextFeedSessionSeq));
  // Мета карточек (страница, позиция, ε, «почему»): состояние — для рендера, ref — для обработчиков.
  const [metaMap, setMetaMap] = useState<ReadonlyMap<number, CardMeta>>(new Map());
  const meta = useRef(new Map<number, CardMeta>());
  const pageNo = useRef(0);
  const views = useRef<ShopViewRow[]>([]);
  const loadingMore = useRef(false);
  const dragV = useRef<number | null>(null);
  const itemsRef = useRef(items);
  useEffect(() => {
    itemsRef.current = items;
  }, [items]);
  const currentRef = useRef(0);
  const rowsRef = useRef<Row[]>([]);
  const insertsRef = useRef<Insert[]>([]);
  useEffect(() => {
    insertsRef.current = inserts;
  }, [inserts]);
  // Вставки (просьба о пушах, «Собрали образ»): номер текущего товара, место прошлой вставки и
  // потолок за сессию (`lib/shopInsertQuota`) — те же правила, что в колоде 1.x.
  const currentPi = useRef(0);
  const lastInsertAt = useRef<number | null>(null);
  const insertSession = useRef({ count: 0, last: 0 });
  const currentInsert = useRef<string | null>(null);
  const canPlaceInsert = useCallback(() => insertSession.current.count < INSERTS_PER_SESSION, []);
  const placeInsert = useCallback((at: number) => {
    lastInsertAt.current = at;
    insertSession.current.count += 1;
  }, []);

  // ── Поиск (13п, 13р): нынешние поле, панель и уточнения 1.x без изменений (решение 15.10) ──────
  const [filters, setFilters] = useState<ShopFilterState>(SHOP_FILTERS_EMPTY);
  const filtered = shopFiltersActive(filters);
  const feedScope = useMemo(() => filtersScope(filters), [filters]);
  const [catalog, setCatalog] = useState<ShopFilters | null>(null);
  const [groupNames, setGroupNames] = useState<CategoryGroup[]>([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchText, setSearchText] = useState('');
  // Черновик уточнений: панель правит его, лента меняется по «Показать» или по запросу из поля.
  const [draft, setDraft] = useState<ShopFilterState>(SHOP_FILTERS_EMPTY);
  const [submitting, setSubmitting] = useState(false);
  const submitSeq = useRef(0);
  const panelRef = useRef<ShopSearchPanelHandle>(null);
  const parse = useShopSearchParse(searchOpen ? searchText : '', 'main');
  const recents = useShopSearchRecents((s) => s.recents);
  const pushRecent = useShopSearchRecents((s) => s.push);
  const removeRecent = useShopSearchRecents((s) => s.remove);
  const [dividers, setDividers] = useState<StageDivider[]>([]);
  // «Нашлось» по точному скоупу с первой страницы: пустая выдача при живых товарах честно говорит
  // «ты уже всё посмотрела», а не «таких нет» (гейты 04.10).
  const [exactTotal, setExactTotal] = useState<number | null>(null);
  const [stayEnd, setStayEnd] = useState(false);
  // Заголовок шапки под запросом: текст, как его написали (только на экране, никуда не уходит).
  const [searchLabel, setSearchLabel] = useState<string | null>(null);
  // «Похожие на это платье» (13ж) — слово сервера по атомику товара.
  const [similarTitle, setSimilarTitle] = useState<string | null>(null);

  // Опора 13к и «Похожие» 13ж: решения в них — под фильтром (`filtered`, M14), признак атомика
  // запрос держит сам (`fixed`), поверхность ухода своя. Поиск — те же правила, признаки — из
  // самого запроса (`fixedFeatures`).
  const mode: 'feed' | 'missing' | 'similar' | 'search' | 'style' | 'sign' = query
    ? 'missing'
    : similar
      ? 'similar'
      : styleMode
        ? 'style'
        : signMode
          ? 'sign'
          : filtered
          ? 'search'
          : 'feed';
  // «В духе знака» — тот же подбор по стилю: решения пишутся с источником `style`.
  const decisionSource = mode === 'sign' ? 'style' : mode;
  const scopeKey = `${mode}:${query?.seq ?? ''}:${similar?.seq ?? ''}:${styleMode?.seq ?? ''}:${signMode?.seq ?? ''}:${mode === 'search' ? JSON.stringify(feedScope) : ''}`;
  const fixed = useMemo(
    () =>
      mode === 'search' ? fixedFeatures(filters) : mode === 'feed' || mode === 'style' || mode === 'sign' ? null : ['atom'],
    [mode, filters],
  );

  const decision = useCallback(
    (id: number, extra: Partial<ShopDecisionSignals>): ShopDecisionSignals & { filtered?: boolean } => {
      const m = meta.current.get(id);
      const rec = tracker.current.get(id);
      const dw = tracker.current.dwell(id, Date.now());
      return {
        interaction_id: newInteractionId(),
        dwell_ms: dw ? Math.min(Math.round(dw.first), 120_000) : null,
        // Сколько кадров видела: первый плюс пролистанные вбок. Зума у карточки 2.0 нет.
        photo_views: rec ? 1 + (photosSeen.current.get(id)?.size ?? 0) : null,
        zoomed: null,
        info_opened: null,
        position: m?.position ?? null,
        session_seq: rec?.seq ?? null,
        ...(m?.explore === undefined ? {} : { explore: m.explore }),
        ...(fixed && fixed.length > 0 ? { fixed } : {}),
        ui: 'vertical',
        source: decisionSource,
        view_ms_total: dw ? Math.round(dw.total) : null,
        returns: rec?.returns ?? null,
        reason_kind: mode === 'missing' ? 'anchor' : m?.reason ? 'look_gap' : null,
        ...extra,
      };
    },
    [mode, fixed, decisionSource],
  );

  const viewRow = useCallback(
    (rec: ViewRecord): ShopViewRow => {
    const m = meta.current.get(rec.id);
    return {
      product_id: rec.id,
      session_seq: rec.seq,
      visible_ms: Math.round(rec.totalMs),
      gesture: rec.skipSent ? 'scroll' : null,
      returns: rec.returns,
      ui: 'vertical',
      explore: m?.explore ?? null,
      page: m?.page ?? null,
      source: decisionSource,
      reason_kind: mode === 'missing' ? 'anchor' : m?.reason ? 'look_gap' : null,
      exit_v: rec.exitV,
    };
    },
    [mode, decisionSource],
  );

  const flushViews = useCallback(() => {
    const batch = views.current.splice(0, 50);
    // Через очередь повторов, как решения (5.2): офлайн копит, при переполнении пакет просмотров
    // уходит первым. Ключ — свой у каждого пакета: пакеты друг друга не заменяют.
    if (batch.length > 0) {
      void swipeQueue
        .run(`views:${++viewBatchSeq}`, () => postShopViews(batch), { expendable: true })
        .catch(() => undefined);
    }
  }, []);

  /** `force` — всё накопленное; `keepCurrent` — кроме вещи на экране (перед следующей страницей:
   *  её ещё могут отметить); `leaving` — уход из выдачи, вещь на экране уходит просмотром. */
  const sendDue = useCallback(
    (force: boolean, keepCurrent = false, leaving = false) => {
      const due = leaving
        ? tracker.current.leave(currentRef.current, Date.now())
        : tracker.current.due(currentRef.current, force, keepCurrent);
      for (const rec of due.skips) {
        const exitV = rec.exitV;
        const signals = decision(rec.id, {
          gesture: 'scroll',
          exit: exitKind(exitV),
          exit_v: exitV,
          dwell_ms: rec.firstDwell != null ? Math.round(rec.firstDwell) : null,
          view_ms_total: Math.round(rec.totalMs),
          returns: rec.returns,
        });
        void swipeQueue
          .run(`shop:${rec.id}`, () => skipProduct(rec.id, signals, mode === 'feed' ? undefined : true))
          .catch(() => undefined);
        // Без dwell и без товара (гейт 25.09, D-60): только сам факт и жест (спека 5.1 п. 12).
        track('client:shop_swipe_left', { gesture: 'scroll' });
      }
      for (const rec of due.views) views.current.push(viewRow(rec));
      if (force || views.current.length >= 50) flushViews();
    },
    [decision, mode, viewRow, flushViews],
  );

  // Поколение выдачи: первая страница новой выдачи гасит догрузку и ответы прежней (как
  // `loadSeq` в колоде 1.x) — иначе смена режима во время загрузки терялась бы за охраной.
  const loadSeq = useRef(0);
  const load = useCallback(
    async (next: string | null) => {
      if (next && loadingMore.current) return;
      const seq = next ? loadSeq.current : ++loadSeq.current;
      loadingMore.current = true;
      // Перед следующей страницей — всё накопленное, кроме вещи на экране (5.2: иначе сервер
      // собрал бы страницу без них).
      if (next) sendDue(true, true);
      flushViews();
      try {
        const page = await getShopFeed({
          position: 'main',
          cursor: next,
          limit: PAGE,
          groups: query?.groups,
          similar_to: similar?.productId ?? null,
          style: mode === 'style',
          sign: mode === 'sign',
          ...(mode === 'search' ? feedScope : {}),
        });
        if (seq !== loadSeq.current) return;
        pageNo.current += 1;
        // Граница стадии — за последней вещью этой страницы (и на странице без новых вещей тоже:
        // иначе следующая стадия въехала бы без объяснения, tester 04.10 M-1).
        const b = page.boundary;
        if (b) {
          const before = next ? itemsRef.current : [];
          const seen = new Set(before.map((p) => p.id));
          const at = before.length + page.items.filter((p) => !seen.has(p.id)).length;
          if (at > 0) {
            setDividers((ds) => [
              ...(next ? ds : []).filter((d) => d.at !== at),
              { key: `div-${at}-${b.dropped.join('.')}`, at, dropped: b.dropped, nextCount: b.next_count },
            ]);
          }
        } else if (!next) {
          setDividers([]);
        }
        page.items.forEach((p, i) =>
          meta.current.set(p.id, {
            page: pageNo.current,
            position: i,
            explore: page.explore.get(p.id),
            reason: page.reasons.get(p.id),
          }),
        );
        setMetaMap(new Map(meta.current));
        setItems((prev) => (next ? [...prev, ...page.items.filter((p) => !prev.some((x) => x.id === p.id))] : page.items));
        setInWardrobe((prev) => {
          const s = new Set(next ? prev : []);
          for (const p of page.items) if (p.in_wardrobe) s.add(p.id);
          return s;
        });
        setCursor(page.next_cursor);
        setEnded(page.next_cursor == null);
        setExactTotal((prev) => (next ? prev : page.total));
        setSimilarTitle((prev) => (next ? prev : page.title));
      } catch {
        if (!next && seq === loadSeq.current) showToast('Не загрузилось. Зайди в ленту ещё раз.');
      } finally {
        if (seq === loadSeq.current) {
          setLoading(false);
          loadingMore.current = false;
        }
      }
    },
    [query, similar, mode, feedScope, sendDue, flushViews, showToast],
  );

  // Новый режим (опора, «Похожие», обычная лента) — новая выдача и новая сессия сигналов.
  // Состояние сбрасывается при рендере (смена параметра роута), сеть и счётчики — в эффекте.
  const [scope, setScope] = useState(scopeKey);
  if (scope !== scopeKey) {
    setScope(scopeKey);
    setCurrent(0);
    setItems([]);
    setDismissed(new Set());
    setInserts([]);
    setDividers([]);
    setStayEnd(false);
    setEnded(false);
    setCursor(null);
    setLoading(true);
  }
  const deckEndSent = useRef(false);
  const photosSeen = useRef(new Map<number, Set<number>>());
  const notePhoto = useCallback((id: number, i: number) => {
    const seen = photosSeen.current.get(id) ?? new Set<number>();
    seen.add(i);
    photosSeen.current.set(id, seen);
  }, []);
  // Хвост выдачи (1–2 последние вещи) уходит с режимом, в котором её показывали: отправка — в
  // очистке эффекта, а `sendDue` берётся из последнего отрисованного кадра прежнего режима
  // (очистки эффектов идут раньше их тел, ref ещё не обновлён). Уход из ленты — та же очистка.
  const sendDueRef = useRef(sendDue);
  useEffect(() => {
    sendDueRef.current = sendDue;
  });
  useEffect(() => {
    tracker.current.reset();
    deckEndSent.current = false;
    photosSeen.current.clear();
    meta.current.clear();
    pageNo.current = 0;
    currentRef.current = 0;
    currentPi.current = 0;
    // Места вставок считались по прошлой выдаче и ничего не значат (tester 05.10, M-2).
    useShopLook.getState().drop();
    useShopPushAsk.getState().drop();
    lastInsertAt.current = null;
    currentInsert.current = null;
    void load(null);
    list.current?.scrollToOffset({ offset: 0, animated: false });
    // Вещь на экране — просмотром, а не пропуском (гейт 26.10, tester M-5): с неё обычно и уходят
    // в «Похожие» или в поиск, это интерес. Уход из ленты на вещи — тоже не «не нравится».
    return () => sendDueRef.current(true, true, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- перезагрузка только по смене режима
  }, [scopeKey]);

  // Первый заход (13в): лента один раз приподнимается, «↑ Листай вверх».
  useEffect(() => {
    // Флаг только читается: «уже показывали» ставится, когда подсказка правда на экране (ниже).
    void AsyncStorage.getItem(FIRST_VISIT_KEY)
      .then((v) => setHint(v !== '1'))
      .catch(() => undefined);
  }, []);

  const hintShown = hint && items.length > 1;
  useEffect(() => {
    if (hintShown) void AsyncStorage.setItem(FIRST_VISIT_KEY, '1').catch(() => undefined);
  }, [hintShown]);

  // Лестница просьбы с диска, счёт образов за день и разрешение ОС читаются заранее: решение на
  // сердце синхронное (как в колоде 1.x).
  useEffect(() => {
    const ask = useShopPushAsk.getState();
    void ask.hydrate();
    void hydrateInsertDay();
    void ask.refreshPermission();
  }, []);

  // «Собрали образ» собирает сервер асинхронно; когда стор поставил карточку — она ложится в ленту
  // не ближе двух товаров от текущего, чтобы лента не прыгнула под пальцем.
  useEffect(
    () =>
      useShopLook.subscribe((s, prev) => {
        const slot = s.slot;
        if (!slot || slot.key === prev.slot?.key) return;
        const at = Math.max(slot.index, currentPi.current + 2);
        lastInsertAt.current = at;
        setInserts((list) =>
          list.some((x) => x.key === slot.key) ? list : [...list, { kind: 'look', key: slot.key, at, card: slot.card }],
        );
      }),
    [],
  );

  // Пауза счёта внимания: уход с экрана и фон (5.2). Перед уходом — всё отложенное, кроме вещи на
  // экране: уход — не пролистывание. Иначе тап по названию или смена вкладки ставили скип и
  // прятали на 3 дня ту вещь, которую она только что открыла (сверка 25.10).
  useFocusEffect(
    useCallback(() => {
      tracker.current.setPaused(false, Date.now());
      return () => {
        tracker.current.setPaused(true, Date.now());
        sendDue(true, true);
      };
    }, [sendDue]),
  );
  useEffect(() => {
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active') {
        tracker.current.setPaused(false, Date.now());
        // Уведомления могли включить или выключить в настройках телефона.
        void useShopPushAsk.getState().refreshPermission();
      } else {
        tracker.current.setPaused(true, Date.now());
        // iOS выгружает приложение в фоне — концы прошлых сессий иначе терялись бы. Вещь на
        // экране остаётся: если приложение выгрузят, её сессия пропадёт, но ложного скипа не будет.
        sendDue(true, true);
      }
    });
    return () => sub.remove();
  }, [sendDue]);

  const rows = useMemo<Row[]>(() => {
    // Первая страница в пути — строк нет, сверху слой загрузки (13л).
    if (loading && items.length === 0) return [];
    // «Таких пока нет» (кадр 08 поиска): честный ноль с «без него N» по каждому чипу.
    if (items.length === 0 && ended && mode === 'search') return [{ kind: 'searchEmpty' }];
    // Разделитель и вставка встают перед товаром с номером `at` (разделитель первым: он граница
    // стадии). Вставка дальше загруженного ждёт страницы; разделитель в конце загруженного стоит
    // сразу — за ним «Дальше» и догрузка.
    const queue: { at: number; row: Row }[] = [
      ...dividers.map((d) => ({ at: d.at, row: { kind: 'divider', divider: d } as const })),
      ...inserts.map((i) => ({ at: i.at, row: { kind: 'insert', insert: i } as const })),
    ].sort((a, b) => a.at - b.at);
    const out: Row[] = [];
    let k = 0;
    items.forEach((product, pi) => {
      for (let next = queue[k]; next && next.at <= pi; next = queue[k]) {
        out.push(next.row);
        k += 1;
      }
      out.push({ kind: 'product', product, pi });
    });
    for (const rest of queue.slice(k)) {
      if (ended || (rest.row.kind === 'divider' && rest.at <= items.length)) out.push(rest.row);
    }
    if (ended) out.push({ kind: 'end' });
    return out;
  }, [items, ended, loading, inserts, dividers, mode]);
  useEffect(() => {
    rowsRef.current = rows;
  }, [rows]);

  // Карточка товара показана впервые в сессии: счёт захода и «Собрали образ» по счёту карточек
  // (не раньше 8-й, `store/shopLook`). Вставки — только в обычной ленте.
  const noteCard = useCallback(
    (pi: number) => {
      countShopSwipe('shop');
      if (mode !== 'feed') return;
      const now = Date.now();
      if (now - insertSession.current.last > INSERT_SESSION_GAP_MS) insertSession.current.count = 0;
      insertSession.current.last = now;
      useShopLook.getState().noteSwipe({
        swipedAt: () => currentPi.current,
        lastInsert: () => lastInsertAt.current,
        placed: placeInsert,
        canPlace: canPlaceInsert,
      });
    },
    [mode, placeInsert, canPlaceInsert],
  );

  // ── Фоновая примерка (волна 3, 5.5): 13е на карточке, 13е′ готовая следующей, 13е‴ сбой вставкой ──

  const removeInsert = useCallback((key: string) => {
    setInserts((list) => list.filter((x) => x.key !== key));
  }, []);

  /** Готовую показали: отметка на сервере (вставка не повторится после перезапуска) и показ в
   *  журнал с `source=tryon` — без `session_seq`, вставка не двигает счёт карточек (5.4). */
  const noteTryonShown = useCallback((ins: Extract<Insert, { kind: 'tryon' }>) => {
    if (seenSent.current.has(ins.run.look_id)) return;
    seenSent.current.add(ins.run.look_id);
    markTryonSavedSeen(ins.run.look_id).catch(() => undefined);
    views.current.push({ product_id: ins.product.id, ui: 'vertical', source: 'tryon' });
  }, []);

  /** Неудачу увидели (на карточке или вставкой) — отметка на сервере: из `pending` она больше не
   *  вернётся (пуша о сбое нет, вставка при возврате — гейт tester 21.10, M-9). */
  const noteFailSeen = useCallback((lookId: number) => {
    if (seenSent.current.has(lookId)) return;
    seenSent.current.add(lookId);
    markTryonSavedSeen(lookId).catch(() => undefined);
  }, []);

  /** Вставка примерки, на которую перелистнуть, как только она появится в строках. */
  const jumpTo = useRef<string | null>(null);
  /** Палец на экране и момент, когда его убрали: под пальцем лента сама не двигается. */
  const touching = useRef(false);
  const touchEndAt = useRef(0);
  const goOpen = useRef(false);

  const runUpdate = useCallback((p: ShopProductCard, run: TryonSaved) => {
    setRuns((m) => new Map(m).set(p.id, run));
    if (!isDone(run.state)) return;
    watchers.current.get(p.id)?.();
    watchers.current.delete(p.id);
    if (run.state === 'ready' && run.result_url) {
      haptics.moment();
      // «В Шкафу» здесь не ставим (перепроверка 26.10, M-7): примерка кладёт строку магазина для
      // образа, а кнопка значит «вещь у меня есть» — сказать это после примерки должно быть можно.
      const key = `tryon-${run.look_id}`;
      // «Готовую покажу следующей»: за вещью на экране, где бы она ни была.
      setInserts((list) =>
        list.some((x) => x.key === key)
          ? list
          : [...list, { kind: 'tryon', key, at: currentPi.current + 1, product: p, run }],
      );
      // Всё ещё смотрит на эту вещь: сама перелистну на результат (владелец 04.11, D-189).
      const onIt = rowsRef.current[currentRef.current];
      if (onIt?.kind === 'product' && onIt.product.id === p.id) jumpTo.current = key;
      return;
    }
    // Сбой: вещь ещё на экране — «Не получилось» прямо на карточке; уже пролистнута — вставкой.
    const here = rowsRef.current[currentRef.current];
    if (here?.kind === 'product' && here.product.id === p.id) {
      noteFailSeen(run.look_id);
      return;
    }
    const key = `tryonfail-${run.look_id}`;
    setInserts((list) =>
      list.some((x) => x.key === key)
        ? list
        : [...list, { kind: 'tryonFail', key, at: currentPi.current + 1, product: p, run }],
    );
  }, [noteFailSeen]);

  const follow = useCallback(
    (p: ShopProductCard, run: TryonSaved) => {
      watchers.current.get(p.id)?.();
      runUpdate(p, run);
      if (!isDone(run.state)) watchers.current.set(p.id, watchSaved(run, (next) => runUpdate(p, next)));
    },
    [runUpdate],
  );
  useEffect(() => {
    const live = watchers.current;
    return () => {
      for (const stop of live.values()) stop();
      live.clear();
    };
  }, []);

  const startTry = useCallback(
    async (p: ShopProductCard) => {
      if (starting.has(p.id)) return;
      const cur = runs.get(p.id);
      if (cur && !isDone(cur.state)) return;
      if (!p.tryon_available) {
        showToast('Эту вещь пока не примерить виртуально.');
        return;
      }
      tracker.current.markPlus(p.id, 'other');
      haptics.commit();
      setStarting((prev) => new Set(prev).add(p.id));
      const out = await startSaved({ product_id: p.id }, 'feed');
      setStarting((prev) => {
        const next = new Set(prev);
        next.delete(p.id);
        return next;
      });
      if (out.kind === 'started' && out.run.reused && out.run.state === 'ready') {
        // Уже примерена на этой фигуре (26.10): открываем готовый образ, второй раз не платим.
        nav.navigate('LookCard2', { lookId: out.run.look_id });
      } else if (out.kind === 'started') follow(p, out.run);
      else if (out.kind === 'no_credits')
        // SPEC-2, шаг 6: шторка «когда будет снова»; даты нет — прежний экран доступа.
        void showNoCredits(() => openLimit(nav, 'tryon', { unsavedItem: !saved.has(p.id) }));
      else if (out.kind === 'busy') showToast('Примерка уже идёт, покажу, как будет готово.');
      else if (out.code === 'model_required')
        showToast('Добавь фото или размер, и примерю на тебе ›', {
          variant: 'action',
          onPress: () => nav.navigate('Me'),
        });
      else showToast(out.message);
    },
    [starting, runs, follow, showToast, nav, saved],
  );

  // Ушла из ленты посреди примерки — при возврате готовая встаёт первой, идущая продолжает
  // следиться (5.5: `GET /tryon/saved/pending`).
  useEffect(() => {
    let alive = true;
    getTryonSavedPending()
      .then((list) =>
        Promise.all(
          list
            .filter((r) => r.product_id != null)
            .map((r) =>
              getShopProduct(r.product_id!)
                .then((d) => {
                  if (!alive) return;
                  const card: ShopProductCard = { ...d, store: d.store };
                  follow(card, r);
                })
                .catch(() => undefined),
            ),
        ),
      )
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [follow]);

  const tryonOf = useCallback(
    (p: ShopProductCard): FeedTryon | null => {
      if (starting.has(p.id)) return { phase: 'running', word: null };
      const run = runs.get(p.id);
      if (!run || run.state === 'ready') return null;
      return { phase: isDone(run.state) ? 'failed' : 'running', word: run.word };
    },
    [starting, runs],
  );

  // Вставку пролистнули: образ — пропуск, просьба — «не сейчас» (холст 13т, 13у). Сама вставка
  // остаётся на месте до смены выдачи.
  const leaveInsert = useCallback((key: string) => {
    const ins = insertsRef.current.find((x) => x.key === key);
    if (!ins) return;
    if (ins.kind === 'look') {
      if (useShopLook.getState().slot?.key === key) useShopLook.getState().gone();
      return;
    }
    if (ins.kind !== 'ask' || ins.settled) return;
    const ask = useShopPushAsk.getState();
    ask.close();
    ask.settle(false, Date.now());
    track('client:push_ask_decline', { step: ins.ask.step, cycle: ins.ask.cycle, via: 'scroll' });
    setInserts((list) => list.map((x) => (x.key === key && x.kind === 'ask' ? { ...x, settled: true } : x)));
  }, []);

  // FlatList не умеет менять `onViewableItemsChanged` на лету: колбэк стабильный, работа — в ref.
  const rowChange = useRef<(row: Row, index: number) => void>(() => undefined);
  useEffect(() => {
    rowChange.current = (row, index) => {
      currentRef.current = index;
      setCurrent(index);
      // Первая карточка видна сразу после загрузки — это ещё не листание (C18: подсказка гасла,
      // не успев появиться).
      if (index > 0) setHint(false);
      const left = currentInsert.current;
      currentInsert.current = row.kind === 'insert' ? row.insert.key : null;
      if (left && left !== currentInsert.current) leaveInsert(left);
      if (row.kind === 'insert' && row.insert.kind === 'tryon') noteTryonShown(row.insert);
      // Неудачу показали — пролистнутая тоже не вернётся из `pending` после перезапуска (tester L-B).
      if (row.kind === 'insert' && row.insert.kind === 'tryonFail') noteFailSeen(row.insert.run.look_id);
      // Конец выдачи на экране — `client:deck_end` раз на выдачу (сводка «Выдача кончилась» в
      // CRM; сверка 26.10, раздел E). Лента 2.0 одна, детское — раздел внутри неё.
      if (row.kind === 'end' && !deckEndSent.current) {
        deckEndSent.current = true;
        track('client:deck_end', { feed: 'shop' });
      }
      if (row.kind !== 'product') {
        tracker.current.hide(Date.now());
        return;
      }
      currentPi.current = row.pi;
      // Кадр для слоя загрузки: на нём она стояла, его размытая копия держит экран, пока едет
      // новая выдача (13л: «экран не прыгает»).
      setLastPhoto(row.product.pictures[0] ?? null);
      const first = !tracker.current.get(row.product.id);
      tracker.current.show(row.product.id, index, Date.now());
      if (first) noteCard(row.pi);
    };
  }, [leaveInsert, noteCard, noteTryonShown, noteFailSeen]);
  const onViewable = useCallback(({ viewableItems }: { viewableItems: ViewToken<Row>[] }) => {
    const v = viewableItems.find((t) => t.isViewable);
    if (v && v.index != null) rowChange.current(v.item, v.index);
  }, []);

  // Отправка отложенного по мере листания и догрузка за три карточки до конца.
  useEffect(() => {
    sendDue(false);
    if (!ended && cursor && current >= rows.length - 4) void load(cursor);
  }, [current, rows.length, ended, cursor, sendDue, load]);

  const onScrollBeginDrag = useCallback(() => {
    dragV.current = null;
  }, []);
  const onScrollEndDrag = useCallback((e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const v = exitVelocity(e.nativeEvent.velocity?.y, Platform.OS, PixelRatio.get());
    const leaving = rowsRef.current[currentRef.current];
    if (leaving?.kind === 'product') tracker.current.noteExit(leaving.product.id, v);
  }, []);

  const showCaption = useCallback((id: number, kind: 'saved' | 'dismissed') => {
    setCaption({ id, kind });
    setTimeout(() => setCaption((c) => (c?.id === id && c.kind === kind ? null : c)), CAPTION_MS);
  }, []);

  // Просьба о пушах по сохранённому (3-е / 9-е / 15-е сердце, `lib/shopPushAsk`): за следующей
  // вещью — та уже подгружена, — и не ближе INSERT_GAP товаров к прошлой вставке.
  const considerAsk = useCallback(
    (p: ShopProductCard) => {
      const pi = itemsRef.current.findIndex((x) => x.id === p.id);
      if (pi < 0) return;
      const last = lastInsertAt.current;
      const at = last == null ? pi + 2 : Math.max(pi + 2, last + INSERT_GAP);
      const { asked } = noteShopHeart(p, at, mode === 'feed' && canPlaceInsert());
      const pending = useShopPushAsk.getState().pending;
      if (!asked || !pending) return;
      placeInsert(at);
      track('client:push_primer_shown', {
        trigger: 'shop_heart',
        kind: pending.kind,
        step: pending.step,
        cycle: pending.cycle,
      });
      setInserts((list) => [
        ...list,
        { kind: 'ask', key: `ask-${p.id}-${pending.step}-${pending.cycle}`, at, ask: pending, settled: false, granted: false },
      ]);
    },
    [mode, canPlaceInsert, placeInsert],
  );

  const heart = useCallback(
    (p: ShopProductCard, gesture: 'button' | 'double_tap') => {
      const was = saved.has(p.id);
      haptics.tick();
      setSaved((prev) => {
        const s = new Set(prev);
        if (was) s.delete(p.id);
        else s.add(p.id);
        return s;
      });
      if (!was) {
        tracker.current.markPlus(p.id, 'heart');
        void onceFlag(FIRST_HEART_KEY).then((first) => first && showCaption(p.id, 'saved'));
        considerAsk(p);
      }
      const signals = decision(p.id, was ? {} : { gesture });
      void swipeQueue
        .run(`shop:${p.id}`, () =>
          (was ? unfavoriteProduct(p.id, signals) : favoriteProduct(p.id, signals)).then((count) =>
            dispatchUnseen({ type: 'server', count }),
          ),
        )
        .catch(() => showToast('Нет связи. Отправим, как только она появится.'));
    },
    [saved, decision, dispatchUnseen, showToast, showCaption, considerAsk],
  );

  const dismiss = useCallback(
    (p: ShopProductCard, index: number) => {
      if (dismissed.has(p.id)) {
        // Повторный тап по залитому крестику — снять скрытие (5.2, без всплывашек).
        haptics.tick();
        setDismissed((prev) => {
          const s = new Set(prev);
          s.delete(p.id);
          return s;
        });
        tracker.current.markDismissed(p.id, false);
        // Тем же ключом карточки, что и скип: снятие заменяет ждущий в очереди скип (сеть
        // лежала — скип не доехал и уже не доедет) и само повторяется, пока связи нет.
        void swipeQueue.run(`shop:${p.id}`, () => reclaimShopMissed(p.id)).catch(() => undefined);
        return;
      }
      haptics.oops();
      setDismissed((prev) => new Set(prev).add(p.id));
      setSaved((prev) => {
        const s = new Set(prev);
        s.delete(p.id);
        return s;
      });
      tracker.current.markDismissed(p.id, true);
      track('client:shop_swipe_left', { gesture: 'dismiss' });
      const signals = decision(p.id, { gesture: 'dismiss' });
      void swipeQueue
        .run(`shop:${p.id}`, () => skipProduct(p.id, signals, mode === 'feed' ? undefined : true))
        .catch(() => undefined);
      void onceFlag(FIRST_DISMISS_KEY).then((first) => {
        if (first) showCaption(p.id, 'dismissed');
        setTimeout(
          () => {
            if (currentRef.current === index) list.current?.scrollToIndex({ index: index + 1, animated: !reduce });
          },
          first ? ADVANCE_FIRST_MS : ADVANCE_MS,
        );
      });
    },
    [dismissed, decision, mode, showCaption, reduce],
  );

  const toWardrobe = useCallback(
    (p: ShopProductCard) => {
      if (inWardrobe.has(p.id)) {
        nav.navigate('Tabs', { screen: 'Wardrobe' });
        return;
      }
      haptics.commit();
      setInWardrobe((prev) => new Set(prev).add(p.id));
      tracker.current.markPlus(p.id, 'heart');
      // «В шкаф» = «эта вещь у меня есть» (владелец 26.10): в «Мои», сердце сервер снимает.
      addProductToWardrobe(p.id, 'feed', decision(p.id, { gesture: 'button' }), true)
        .then((r) => {
          if (r.wardrobe_item_id != null) wardrobeIds.current.set(p.id, r.wardrobe_item_id);
          if (saved.has(p.id)) {
            setSaved((prev) => {
              const next = new Set(prev);
              next.delete(p.id);
              return next;
            });
          }
        })
        .catch((e: unknown) => {
          setInWardrobe((prev) => {
            const s = new Set(prev);
            s.delete(p.id);
            return s;
          });
          if (e instanceof ApiClientError && e.code === 'wardrobe_limit') {
            void openPaywall(nav, { trigger: 'wardrobe' });
            return;
          }
          // Тот же текст, что на экране товара: «раскупили» и отказ сервера своими словами.
          showToast(shopWardrobeAddError(e instanceof ApiClientError ? e : null));
        });
    },
    [inWardrobe, saved, decision, showToast, nav],
  );

  /** 13д: «Лежит в Шкафу · собери с ним образ» → конструктор с этой вещью. Вещь лежала в Шкафу ещё
   *  до ленты — её id даёт тот же идемпотентный «В шкаф» (повтор ничего не пишет и не ставит в
   *  очередь, только возвращает вещь). */
  const composeWith = useCallback(
    (p: ShopProductCard) => {
      const open = (itemId: number): void => {
        track('client:wardrobe_compose_start', { from: 'item' });
        nav.navigate('LookComposer', { prefillItemId: itemId });
      };
      const known = wardrobeIds.current.get(p.id);
      if (known != null) {
        open(known);
        return;
      }
      addProductToWardrobe(p.id, 'feed')
        .then((r) => {
          if (r.wardrobe_item_id == null) throw new Error('no_wardrobe_item');
          wardrobeIds.current.set(p.id, r.wardrobe_item_id);
          open(r.wardrobe_item_id);
        })
        .catch((e: unknown) => showToast(shopWardrobeAddError(e instanceof ApiClientError ? e : null)));
    },
    [nav, showToast],
  );

  /** Ушла в магазин — вещь сохраняется на сервере, как в 1.x: иначе сердце залито только на
   *  экране, вещи нет в «Из магазинов» и пушей о цене (tester 20.10). */
  const onOut = useCallback(
    (id: number) => {
      if (saved.has(id)) return;
      tracker.current.markPlus(id, 'heart');
      setSaved((prev) => new Set(prev).add(id));
      favoriteProduct(id, decision(id, {}))
        .then((count) => dispatchUnseen({ type: 'server', count }))
        .catch(() =>
          setSaved((prev) => {
            const s = new Set(prev);
            s.delete(id);
            return s;
          }),
        );
    },
    [saved, decision, dispatchUnseen],
  );

  // Метка ухода в магазин (5.1 п. 8): лента, лента с опорой 13к или вход, откуда опора пришла.
  const goEntry: ShopOutEntry =
    mode === 'missing' ? (query?.origin ?? 'feed2_query') : mode === 'style'
        ? 'style_feed'
        : mode === 'sign'
          ? 'sign_feed'
          : 'feed2';
  const openGo = useCallback(
    (p: ShopProductCard) => {
      tracker.current.markPlus(p.id, 'other');
      tracker.current.setPaused(true, Date.now());
      goOpen.current = true;
      go.current?.open({
        card: p,
        entry: goEntry,
        explore: meta.current.get(p.id)?.explore,
      });
    },
    [goEntry],
  );

  // Открыть карточку товара — интерес (гейт 26.10, tester M-6): без отметки, вернувшись и
  // пролистав дальше, она отправляла «пропуск» вещи, которую на карточке сохранила или купила.
  const openInfo = useCallback(
    (p: ShopProductCard) => {
      tracker.current.markPlus(p.id, 'other');
      nav.navigate('ShopProduct', {
        id: p.id,
        saved: saved.has(p.id),
        from: 'feed',
        source: 'feed',
        outEntry: goEntry,
      });
    },
    [nav, saved, goEntry],
  );

  const openSimilar = useCallback(
    (p: ShopProductCard) => {
      tracker.current.markPlus(p.id, 'other');
      haptics.tick();
      nav.navigate('Tabs', {
        screen: 'Shops',
        params: { similar: { productId: p.id, title: p.title, photo: p.pictures[0], seq: Date.now() } },
      });
    },
    [nav],
  );

  // ── Поиск ─────────────────────────────────────────────────────────────────────────────────────
  // Словарь осей и имена тип-групп для панели: запрос один на монтирование, отказ тихий (панель
  // покажет то, что есть).
  useEffect(() => {
    let alive = true;
    getShopFilters('main')
      .then((f) => alive && setCatalog(f))
      .catch(() => undefined);
    getCategories()
      .then((c) => alive && setGroupNames(c.groups))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  const searchEnabled = catalog == null ? true : catalog.search;

  // Применение одно на всё: новый скоуп → новая выдача (`scopeKey`). Запрос из поиска снимает
  // опору и «Похожие» (13к: «запрос сбрасывается в поиске»).
  const applyFilters = useCallback(
    (next: ShopFilterState) => {
      const anchored = query != null || similar != null || styleMode != null || signMode != null;
      if (!anchored && shopFiltersEqual(next, filters)) return;
      track('client:shop_filter_applied', filterAppliedProps(next));
      if (anchored) nav.setParams({ query: undefined, similar: undefined, style: undefined, sign: undefined } as never);
      setFilters(next);
    },
    [filters, query, similar, styleMode, signMode, nav],
  );
  const clearFilters = useCallback(() => setFilters(SHOP_FILTERS_EMPTY), []);

  // Проявление и уход стартуют из обработчика, на UI-потоке, не дожидаясь рендера (как в 1.x).
  // Пока поиск открыт, время на экране у вещи не идёт.
  const showSearch = useCallback((on: boolean) => {
    panelRef.current?.reveal(on);
    if (!on) Keyboard.dismiss();
    setSearchOpen(on);
    tracker.current.setPaused(on, Date.now());
  }, []);
  const openSearch = useCallback(() => {
    track('client:tap', { target: 'search_open' });
    setHint(false);
    setSearchText('');
    setDraft(filters);
    showSearch(true);
  }, [filters, showSearch]);
  const closeSearch = useCallback(() => showSearch(false), [showSearch]);
  // Текст запроса в выдачу: разбор уже готов или снимается сейчас; отказ разбора — поиск по
  // словам как есть. Запрос ложится поверх черновика; пустой ввод применяет выбранное чипами.
  const submitSearch = useCallback(
    (raw: string) => {
      const q = raw.trim();
      showSearch(false);
      if (!q) {
        submitSeq.current += 1;
        setSubmitting(false);
        setSearchLabel(null);
        applyFilters(draft);
        return;
      }
      pushRecent(q);
      setSearchLabel(q);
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
      void parseShopSearch(q, 'main')
        .catch(() => null)
        .then((parsed) => {
          if (seq !== submitSeq.current) return;
          setSubmitting(false);
          applyFilters(parsed ? parsedToFilters(parsed, base) : { ...base, q });
        });
    },
    [draft, parse, pushRecent, applyFilters, showSearch],
  );
  const applyDraft = useCallback(() => {
    submitSeq.current += 1;
    setSubmitting(false);
    showSearch(false);
    // Черновик чипами без текста: прежний текст в шапке уже не про эту выдачу.
    if (!draft.q) setSearchLabel(null);
    applyFilters(draft);
  }, [applyFilters, draft, showSearch]);
  // «Сбросить всё»: под применённым запросом — лента без фильтров и поиск закрыт; иначе
  // сбрасывается только черновик.
  const resetSearch = useCallback(() => {
    if (!filtered) {
      setDraft(SHOP_FILTERS_EMPTY);
      return;
    }
    submitSeq.current += 1;
    setSubmitting(false);
    showSearch(false);
    clearFilters();
  }, [filtered, clearFilters, showSearch]);
  const editQuery = useCallback(() => setSearchText(draft.q), [draft.q]);
  const onAxisOpen = useCallback(() => track('client:tap', { target: 'refine_open' }), []);
  // Аппаратная «Назад» на Android закрывает поиск, а не уводит с экрана (гейты 04.10) — только
  // пока лента в фокусе.
  const focused = useIsFocused();

  useEffect(() => {
    const key = jumpTo.current;
    if (key == null) return;
    const index = rows.findIndex((r) => r.kind === 'insert' && r.insert.key === key);
    if (index < 0) return;
    jumpTo.current = null;
    if (index !== currentRef.current + 1) return;
    const free =
      focused &&
      !searchOpen &&
      !goOpen.current &&
      !touching.current &&
      Date.now() - touchEndAt.current > TRYON_JUMP_AFTER_TOUCH_MS &&
      AppState.currentState === 'active';
    if (free) list.current?.scrollToIndex({ index, animated: !reduce });
    else showToast('Примерка готова, листай дальше');
  }, [rows, focused, searchOpen, reduce, showToast]);
  useEffect(() => {
    if (!searchOpen || !focused) return;
    const sub = BackHandler.addEventListener('hardwareBackPress', () => {
      showSearch(false);
      return true;
    });
    return () => sub.remove();
  }, [searchOpen, focused, showSearch]);

  // Разделитель стадии: «Дальше» листает к следующей стадии, «Остаться» режет выдачу на границе
  // и глушит догрузку.
  const passDivider = useCallback(
    (rowIndex: number) => {
      track('client:tap', { target: 'search_divider_more' });
      if (rowIndex + 1 < rowsRef.current.length) {
        list.current?.scrollToIndex({ index: rowIndex + 1, animated: !reduce });
      } else if (cursor) {
        void load(cursor);
      }
    },
    [reduce, cursor, load],
  );
  const stayAt = useCallback((d: StageDivider) => {
    track('client:tap', { target: 'search_divider_stay' });
    loadSeq.current += 1;
    loadingMore.current = false;
    setCursor(null);
    setEnded(true);
    setStayEnd(true);
    setDividers([]);
    setInserts((list) => list.filter((x) => x.at < d.at));
    setItems((cur) => cur.slice(0, d.at));
  }, []);

  // «Таких пока нет»: счётчики «без одного чипа» по текущему скоупу, только когда кадр нужен.
  const [scopedBy, setScopedBy] = useState<{ key: string; value: ShopFilters } | null>(null);
  const scoped = scopedBy?.key === scopeKey ? scopedBy.value : null;
  const emptyUnderSearch = mode === 'search' && ended && !loading && items.length === 0;
  useEffect(() => {
    if (!emptyUnderSearch) return;
    let alive = true;
    getShopFilters('main', feedScope)
      .then((f) => alive && setScopedBy({ key: scopeKey, value: f }))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [emptyUnderSearch, feedScope, scopeKey]);

  // «Примерить образ» (13т): вещи и образ в Шкаф, дальше примерка образа — как у карточки 1.x.
  const tryLook = useCallback(
    (ins: Extract<Insert, { kind: 'look' }>) => {
      if (insertBusy) return;
      if (ins.lookId != null) {
        nav.navigate('LookComposer', { lookId: ins.lookId, autoTryOn: true });
        return;
      }
      setInsertBusy(ins.key);
      haptics.commit();
      applyShopLookCard(ins.card)
        .then(({ look_id, added }) => {
          track('client:shop_look_card_tryon', { saved_items_added: added });
          const look = useShopLook.getState();
          if (look.slot?.key === ins.key) {
            look.tried();
            look.gone();
          }
          setInserts((list) => list.map((x) => (x.key === ins.key && x.kind === 'look' ? { ...x, lookId: look_id } : x)));
          nav.navigate('LookComposer', { lookId: look_id, autoTryOn: true });
        })
        .catch((e: unknown) =>
          showToast(e instanceof ApiClientError && e.message ? e.message : 'Не получилось сохранить образ.'),
        )
        .finally(() => setInsertBusy(null));
    },
    [insertBusy, nav, showToast],
  );

  // «Включить» (13у): системный запрос; «уже отказано» — настройки телефона. Включила — лента
  // сама листает дальше.
  const acceptAsk = useCallback(
    (ins: Extract<Insert, { kind: 'ask' }>, rowIndex: number) => {
      if (insertBusy) return;
      const props = { trigger: 'shop_heart', step: ins.ask.step, cycle: ins.ask.cycle, via: 'button' };
      const settle = (granted: boolean) => {
        const ask = useShopPushAsk.getState();
        if (!ins.settled) ask.close();
        // Вернулась к уже отклонённой просьбе: лестница шагнула при пролистывании, второй раз — только согласие.
        if (!ins.settled || granted) ask.settle(granted, Date.now());
        setInserts((list) =>
          list.map((x) => (x.key === ins.key && x.kind === 'ask' ? { ...x, settled: true, granted: x.granted || granted } : x)),
        );
      };
      if (ins.ask.kind === 'settings') {
        settle(false);
        track('client:push_settings_open', props);
        void Linking.openSettings().catch(() => undefined);
        return;
      }
      setInsertBusy(ins.key);
      void (async () => {
        const { outcome } = await runPrimerAllow({
          requestPermission: requestPushPermission,
          register: () => void registerForPush({ force: true }),
          supported: pushNativeAvailable,
        });
        const granted = outcome === 'granted';
        void useShopPushAsk.getState().refreshPermission();
        settle(granted);
        track('client:push_permission', { ...props, granted });
        setInsertBusy(null);
        if (granted && currentRef.current === rowIndex) {
          list.current?.scrollToIndex({ index: rowIndex + 1, animated: !reduce });
        }
      })();
    },
    [insertBusy, reduce],
  );

  const statusOf = useCallback(
    (p: ShopProductCard): FeedStatus => {
      if (query) {
        return {
          kind: 'anchor',
          title: query.reasonTitle,
          sub: query.reasonSub,
          thumbs: query.anchorPhoto ? [{ url: query.anchorPhoto, own: true }] : [],
        };
      }
      const reason = metaMap.get(p.id)?.reason;
      if (reason) return { kind: 'reason', reason };
      if (inWardrobe.has(p.id)) return { kind: 'wardrobe' };
      return null;
    },
    [query, inWardrobe, metaMap],
  );

  const renderRow = useCallback(
    ({ item: row, index }: { item: Row; index: number }) => {
      if (!height || !width) return null;
      if (row.kind === 'insert') {
        const ins = row.insert;
        if (ins.kind === 'tryon') {
          const q = ins.product;
          // 13е′: та же карточка, кадр — готовая примерка; строка — «Уже в Шкафу образом».
          const shown: ShopProductCard = {
            ...q,
            pictures: [ins.run.result_url ?? q.pictures[0] ?? ''],
            pictures_meta: [],
            photo_count: 1,
          };
          // `word` — винительный («Примеряю юбку»); для «ты в …» нужен предложный, его даёт сервер.
          const sub = [ins.run.on_you ? `ты ${ins.run.on_you}` : null, ins.run.store].filter(Boolean).join(' ');
          return (
            <FeedCard2
              product={shown}
              width={width}
              height={height}
              topInset={insets.top}
              status={{
                kind: 'anchor',
                title: 'Уже в Шкафу образом',
                sub: sub || undefined,
                thumbs: q.pictures[0] ? [{ url: q.pictures[0], own: false }] : [],
              }}
              tryonBadge
              saved={saved.has(q.id)}
              inWardrobe
              dismissed={dismissed.has(q.id)}
              caption={null}
              offline={offline}
              onHeart={(g) => heart(q, g)}
              onPhoto={(i) => notePhoto(q.id, i)}
              onDismiss={() => dismiss(q, index)}
              onSimilar={() => openSimilar(q)}
              onTryOn={() => void startTry(q)}
              onWardrobe={() => toWardrobe(q)}
              onGo={() => openGo(q)}
              onInfo={() => openInfo(q)}
            />
          );
        }
        if (ins.kind === 'tryonFail') {
          return (
            <FeedTryOnFailInsert
              width={width}
              height={height}
              photo={ins.product.pictures[0] ?? null}
              title={ins.product.title}
              word={ins.run.word}
              onClose={() => {
                noteFailSeen(ins.run.look_id);
                removeInsert(ins.key);
              }}
              onRetry={() => {
                noteFailSeen(ins.run.look_id);
                removeInsert(ins.key);
                void startTry(ins.product);
              }}
            />
          );
        }
        return ins.kind === 'look' ? (
          <FeedLookInsert
            card={ins.card}
            busy={insertBusy === ins.key}
            onTry={() => tryLook(ins)}
            width={width}
            height={height}
            topInset={insets.top}
          />
        ) : (
          <FeedPushAskInsert
            kind={ins.ask.kind}
            product={ins.ask.product}
            busy={insertBusy === ins.key}
            granted={ins.granted}
            onAccept={() => acceptAsk(ins, index)}
            width={width}
            height={height}
            topInset={insets.top}
          />
        );
      }
      if (row.kind === 'divider') {
        const d = row.divider;
        return (
          <PaperRow width={width} height={height} topInset={insets.top}>
            <View style={styles.paperCard}>
              <ShopDividerCard
                copy={dividerCopy(d.dropped, d.nextCount, filters, catalog)}
                onMore={() => passDivider(index)}
                onStay={() => stayAt(d)}
              />
            </View>
          </PaperRow>
        );
      }
      if (row.kind === 'searchEmpty') {
        return (
          <PaperRow width={width} height={height} topInset={insets.top}>
            <ShopSearchEnd
              copy={searchEndCopy(filters, catalog, scoped?.without ?? [], catalog?.stores.length ?? 0, exactTotal)}
              onDrop={(chip: ShopFilterWithout['chip']) => applyFilters(withoutChip(filters, chip))}
              onReset={clearFilters}
            />
          </PaperRow>
        );
      }
      if (row.kind === 'end') {
        const toSaved = () => nav.navigate('Tabs', { screen: 'Wardrobe' });
        // Под запросом — «это всё по запросу» и «Сбросить всё»; в опоре и «Похожих» — назад к
        // ленте; в обычной ленте — «На сегодня всё» и поиск (13н).
        return mode === 'search' ? (
          <EndCard
            width={width}
            height={height}
            title={stayEnd ? SEARCH_COPY.stayEndTitle : SEARCH_COPY.filteredEndTitle}
            text={stayEnd ? SEARCH_COPY.stayEndBody(items.length) : SEARCH_COPY.filteredEndBody}
            cta={{ icon: 'refresh', label: SEARCH_COPY.resetAll, onPress: clearFilters }}
            savedCount={saved.size}
            onSaved={toSaved}
          />
        ) : (
          <EndCard
            width={width}
            height={height}
            title="На сегодня всё"
            text="Завтра утром здесь будут новые вещи под тебя"
            cta={
              mode === 'feed'
                ? { icon: 'search', label: 'Найти что-то своё', onPress: openSearch }
                : {
                    icon: 'chevron-back',
                    label: 'Назад к ленте',
                    onPress: () =>
                      nav.setParams({ query: undefined, similar: undefined, style: undefined, sign: undefined } as never),
                  }
            }
            savedCount={saved.size}
            onSaved={toSaved}
          />
        );
      }
      const p = row.product;
      return (
        <FeedCard2
          product={p}
          width={width}
          height={height}
          topInset={insets.top}
          status={statusOf(p)}
          saved={saved.has(p.id)}
          inWardrobe={inWardrobe.has(p.id)}
          dismissed={dismissed.has(p.id)}
          caption={caption?.id === p.id ? caption.kind : null}
          offline={offline}
          onHeart={(g) => heart(p, g)}
              onPhoto={(i) => notePhoto(p.id, i)}
          onDismiss={() => dismiss(p, index)}
          onSimilar={() => openSimilar(p)}
          onTryOn={() => void startTry(p)}
          tryon={tryonOf(p)}
          onWardrobe={() => toWardrobe(p)}
          onGo={() => openGo(p)}
          onInfo={() => openInfo(p)}
          onStatus={(() => {
            // Строка нажимается, только когда ей есть куда вести: «почему» — карточка образа,
            // «Лежит в Шкафу» — конструктор с вещью (13д). Опора 13к — подпись, не кнопка.
            // Порядок тот же, что у `statusOf`.
            if (query) return undefined;
            const reason = metaMap.get(p.id)?.reason;
            if (reason) return () => nav.navigate('LookCard2', { lookId: reason.look_id });
            if (inWardrobe.has(p.id)) return () => composeWith(p);
            return undefined;
          })()}
        />
      );
    },
    [
      height,
      width,
      insets.top,
      saved,
      inWardrobe,
      dismissed,
      caption,
      offline,
      heart,
      dismiss,
      openSimilar,
      openInfo,
      notePhoto,
      toWardrobe,
      openGo,
      statusOf,
      composeWith,
      query,
      nav,
      metaMap,
      insertBusy,
      tryLook,
      acceptAsk,
      startTry,
      tryonOf,
      removeInsert,
      noteFailSeen,
      filters,
      catalog,
      scoped,
      exactTotal,
      passDivider,
      stayAt,
      applyFilters,
      clearFilters,
      mode,
      stayEnd,
      items.length,
      openSearch,
    ],
  );

  // Шапка темнеет на светлом пэкшоте (13а, решение 20.10): то же правило, что кадр целиком.
  const currentRow = rows[current];
  const light =
    currentRow?.kind === 'product' &&
    cardPhotoFit('product', productPicture(currentRow.product, 0)) === 'contain';

  const headInk = light ? color.ink : color.white;
  const headShadow = light ? null : styles.headShadow;
  // «‹» в поиске снимает запрос, в опоре и «Похожих» — их параметры.
  const back = useCallback(() => {
    if (mode === 'search') {
      setSearchLabel(null);
      clearFilters();
      return;
    }
    nav.setParams({ query: undefined, similar: undefined, style: undefined, sign: undefined } as never);
  }, [mode, clearFilters, nav]);
  const headTitle = query
    ? query.title
    : mode === 'style'
      ? 'В твоём направлении'
      : mode === 'sign'
      ? `В духе ${signMode?.name ?? 'знака'}`
      : mode === 'search'
      ? (searchLabel ?? 'Поиск')
      : (similarTitle ?? 'Похожие');

  return (
    <View
      style={styles.screen}
      onLayout={(e) => {
        setHeight(Math.round(e.nativeEvent.layout.height));
        setWidth(Math.round(e.nativeEvent.layout.width));
      }}
    >
      <StatusBar style={light || searchOpen ? 'dark' : 'light'} />
      {height > 0 ? (
        <FlatList
          ref={list}
          onTouchStart={() => {
            touching.current = true;
          }}
          onTouchEnd={() => {
            touching.current = false;
            touchEndAt.current = Date.now();
          }}
          onTouchCancel={() => {
            touching.current = false;
            touchEndAt.current = Date.now();
          }}
          data={rows}
          keyExtractor={(r, i) =>
            r.kind === 'product' ? `p${r.product.id}` : r.kind === 'insert' ? r.insert.key : `${r.kind}${i}`
          }
          renderItem={renderRow}
          pagingEnabled
          showsVerticalScrollIndicator={false}
          decelerationRate="fast"
          getItemLayout={(_, index) => ({ length: height, offset: height * index, index })}
          onViewableItemsChanged={onViewable}
          viewabilityConfig={VIEWABILITY}
          onScrollBeginDrag={onScrollBeginDrag}
          onScrollEndDrag={onScrollEndDrag}
          windowSize={5}
          initialNumToRender={2}
          maxToRenderPerBatch={3}
          removeClippedSubviews
          bounces
        />
      ) : null}

      {/* Загрузка (13л): разбор запроса и первая страница новой выдачи. Слой поверх ленты под шапкой;
          пришла выдача — растворяется, и вещь проявляется на том же месте. */}
      {((loading && items.length === 0) || submitting) && height > 0 ? (
        <Reanimated.View
          entering={FadeIn.duration(dur.d1)}
          exiting={FadeOut.duration(dur.d2)}
          style={StyleSheet.absoluteFill}
          pointerEvents="none"
        >
          <LoadingCard width={width} height={height} photo={lastPhoto} reduce={reduce} />
        </Reanimated.View>
      ) : null}

      {/* Шапка без полосы: «Для тебя» и лупа; в опоре, «Похожих» и поиске — «‹» и заголовок (13к). */}
      <View style={[styles.head, { top: insets.top + 10 }]} pointerEvents="box-none">
        {mode === 'feed' ? (
          <Text style={[styles.headTitle, { color: headInk }, headShadow]}>Для тебя</Text>
        ) : (
          <Pressable
            onPress={back}
            accessibilityRole="button"
            accessibilityLabel={mode === 'search' ? 'Сбросить поиск и вернуться к ленте' : 'Назад к ленте'}
            style={styles.headBack}
          >
            <Ionicons name="chevron-back" size={24} color={headInk} />
            {(query?.anchorPhoto ?? similar?.photo) ? (
              <Img uri={query?.anchorPhoto ?? similar?.photo} style={styles.headThumb} contentFit="cover" />
            ) : null}
            {/* «В духе знака» — глиф знака перед заголовком, как на выборе даты (владелец 21.10). */}
            {mode === 'sign' && signMode?.key ? (
              <Text style={[styles.headGlyph, { color: headInk }, headShadow]} aria-hidden>
                {glyphOf(signMode.key)}
              </Text>
            ) : null}
            <Text style={[styles.headTitle, { color: headInk }, headShadow]} numberOfLines={1}>
              {headTitle}
            </Text>
          </Pressable>
        )}
        <Pressable
          onPress={openSearch}
          accessibilityRole="button"
          accessibilityLabel={
            !searchEnabled
              ? SEARCH_COPY.filtersTitle
              : mode === 'search' || mode === 'missing'
                ? SEARCH_COPY.a11ySearchActive
                : SEARCH_COPY.a11ySearch
          }
          style={styles.search}
        >
          <Ionicons name={searchEnabled ? 'search' : 'options-outline'} size={24} color={headInk} />
          {/* Метка активного запроса — сердечко, не точка (владелец 03.10, холст 13к, 13р); под
              ним светлое сердечко чуть крупнее — кайма от лупы (холст: `#f4ebef`, не цвет сцены). */}
          {mode === 'search' || mode === 'missing' ? (
            <View style={styles.searchMark} pointerEvents="none">
              <Ionicons name="heart" size={15} color={color.bg} style={styles.searchMarkHalo} />
              <Ionicons name="heart" size={11} color="#d2718e" />
            </View>
          ) : null}
        </Pressable>
      </View>

      {offline ? (
        <Reanimated.View entering={FadeIn.duration(dur.d1)} exiting={FadeOut.duration(dur.d1)} style={[styles.offline, { top: insets.top + 62 }]}>
          <Text style={styles.offlineText}>Нет связи · листаю загруженное</Text>
        </Reanimated.View>
      ) : null}

      {hintShown ? <FirstVisitHint reduce={reduce} bottom={88 + UNDER_BAR} /> : null}

      {/* Экран поиска: оверлей поверх ленты и шапки, смонтирован всегда (закрытый прозрачен и не
          ловит касаний) — открывается без монтажа, как в 1.x. */}
      <ShopSearchPanel
        ref={panelRef}
        open={searchOpen}
        searchEnabled={searchEnabled}
        topInset={insets.top}
        bottomInset={UNDER_BAR}
        position="main"
        query={searchText}
        onQuery={setSearchText}
        onCancel={closeSearch}
        parse={parse}
        catalog={catalog}
        groups={groupNames}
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

      <ShopGoSheet
        ref={go}
        onOut={onOut}
        onClose={() => {
          goOpen.current = false;
          tracker.current.setPaused(false, Date.now());
        }}
      />
    </View>
  );
}

/** 13в: пилюля «↑ Листай вверх»; лента приподнимается один раз (без движения при «Уменьшить»). */
function FirstVisitHint({ reduce, bottom }: { reduce: boolean; bottom: number }) {
  const lift = useSharedValue(0);
  // VoiceOver: `accessibilityLiveRegion` ниже работает только на Android.
  useEffect(() => {
    if (Platform.OS === 'ios') AccessibilityInfo.announceForAccessibility('Листай вверх');
  }, []);
  useEffect(() => {
    if (reduce) return;
    lift.set(
      withDelay(
        500,
        withRepeat(
          withSequence(withTiming(-14, { duration: 520, easing: EXPO }), withTiming(0, { duration: 520, easing: EXPO })),
          2,
          false,
        ),
      ),
    );
  }, [reduce, lift]);
  const style = useAnimatedStyle(() => ({ transform: [{ translateY: lift.get() }] }));
  return (
    <Reanimated.View
      pointerEvents="none"
      entering={FadeIn.duration(dur.d2)}
      exiting={FadeOut.duration(dur.d1)}
      style={[styles.hint, { bottom }, style]}
      accessibilityLiveRegion="polite"
    >
      <Ionicons name="arrow-up" size={16} color={color.ink} />
      <Text style={styles.hintText}>Листай вверх</Text>
    </Reanimated.View>
  );
}

/** Размытие кадра под слоем загрузки (холст 13л: blur 16, яркость .85, кадр чуть крупнее). */
const LOADING_BLUR = 16;

/**
 * 13л: размытый кадр, на котором она стояла, и серые строки на местах текста и плашки, без спиннера.
 * Строки мягко дышат: видно, что лента грузится, а не зависла. С «Уменьшением движения» — стоят.
 */
function LoadingCard({
  width,
  height,
  photo,
  reduce,
}: {
  width: number;
  height: number;
  photo: string | null;
  reduce: boolean;
}) {
  const pulse = useSharedValue(0);
  useEffect(() => {
    if (reduce) return;
    pulse.set(
      withRepeat(
        withSequence(withTiming(1, { duration: 700, easing: EXPO }), withTiming(0, { duration: 700, easing: EXPO })),
        -1,
        false,
      ),
    );
  }, [reduce, pulse]);
  const breathe = useAnimatedStyle(() => ({ opacity: 0.7 + 0.3 * pulse.get() }));
  return (
    <View style={[styles.loading, { width, height }]} accessibilityLabel="Загружаю вещи" accessibilityRole="progressbar">
      {photo ? (
        <>
          <Image
            source={{ uri: photo, cacheKey: blurCacheKey(photo, LOADING_BLUR) }}
            style={[StyleSheet.absoluteFill, styles.loadingPhoto]}
            contentFit="cover"
            contentPosition="top"
            blurRadius={LOADING_BLUR}
            cachePolicy="memory-disk"
            transition={0}
            accessible={false}
          />
          <View style={[StyleSheet.absoluteFill, styles.loadingDim]} />
        </>
      ) : null}
      <Reanimated.View style={[StyleSheet.absoluteFill, breathe]}>
        <View style={styles.skelBlock}>
          <View style={[styles.skel, { width: 84, height: 12 }]} />
          <View style={[styles.skel, { width: 190, height: 16, marginTop: 8 }]} />
          <View style={styles.skelRow}>
            <View style={[styles.skel, styles.skelThumb]} />
            <View style={[styles.skel, styles.skelThumb]} />
            <View style={styles.skelLines}>
              <View style={[styles.skel, { width: 140, height: 12, marginTop: 4 }]} />
              <View style={[styles.skel, { width: 100, height: 10, marginTop: 8 }]} />
            </View>
          </View>
          <View style={[styles.skelRow, styles.skelPrice]}>
            <View style={[styles.skel, { width: 92, height: 20 }]} />
            <View style={[styles.skel, { width: 124, height: 40, borderRadius: 20 }]} />
          </View>
        </View>
        {/* Колонка справа (вариант 1): две реакции и три действия с подписями, без капсулы. */}
        <View style={styles.skelCol}>
          <View style={[styles.skel, styles.skelReact]} />
          <View style={[styles.skel, styles.skelReact, { marginTop: 16 }]} />
          {[0, 1, 2].map((i) => (
            <View key={i} style={[styles.skelAction, { marginTop: i === 0 ? 30 : 15 }]}>
              <View style={[styles.skel, styles.skelIcon]} />
              <View style={[styles.skel, styles.skelLabel]} />
            </View>
          ))}
        </View>
      </Reanimated.View>
    </View>
  );
}

/** Светлая карточка поиска (разделитель стадии, «таких пока нет») на тёмной сцене под шапкой:
 *  те же компоненты, что в колоде 1.x (решение 15.10), в геометрии карточки. */
function PaperRow({
  width,
  height,
  topInset,
  children,
}: {
  width: number;
  height: number;
  topInset: number;
  children: React.ReactNode;
}) {
  return <View style={[styles.paperRow, { width, height, paddingTop: topInset + 64 }]}>{children}</View>;
}

function EndCard({
  width,
  height,
  title,
  text,
  cta,
  savedCount,
  onSaved,
}: {
  width: number;
  height: number;
  title: string;
  text: string;
  cta: { icon: keyof typeof Ionicons.glyphMap; label: string; onPress: () => void };
  savedCount: number;
  onSaved: () => void;
}) {
  return (
    <View style={[styles.end, { width, height }]}>
      <View style={styles.endTick}>
        <Ionicons name="checkmark" size={28} color={color.white} />
      </View>
      <Text style={styles.endTitle}>{title}</Text>
      <Text style={styles.endText}>{text}</Text>
      <Pressable onPress={cta.onPress} accessibilityRole="button" style={styles.endBtn}>
        <Ionicons name={cta.icon} size={18} color={color.ink} />
        <Text style={styles.endBtnText}>{cta.label}</Text>
      </Pressable>
      <Pressable onPress={onSaved} accessibilityRole="link" style={styles.endLink}>
        <Text style={styles.endLinkText}>{savedCount > 0 ? `Сохранённое в Шкафу · ${savedCount}` : 'Сохранённое в Шкафу'}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#141113' },
  head: {
    position: 'absolute',
    left: 16,
    right: 10,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  headTitle: { fontFamily: font.bold, fontSize: 18, lineHeight: 24, flexShrink: 1 },
  headGlyph: { fontSize: 20, lineHeight: 24, marginRight: 6 },
  headShadow: { textShadowColor: 'rgba(0,0,0,0.45)', textShadowRadius: 6, textShadowOffset: { width: 0, height: 1 } },
  headBack: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 44, flexShrink: 1, marginLeft: -8 },
  // Холст 13к / 13ж: миниатюра 24×30, радиус 6.
  headThumb: { width: 24, height: 30, borderRadius: 6, backgroundColor: color.surface },
  search: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  // Холст: коробка 15×15 у правого верхнего угла лупы (right 4, top 6).
  searchMark: {
    position: 'absolute',
    right: 4,
    top: 6,
    width: 15,
    height: 15,
    alignItems: 'center',
    justifyContent: 'center',
  },
  searchMarkHalo: { position: 'absolute' },
  // «Таких пока нет» держит свой нижний отступ; под бар уходит только глубина выемки.
  paperRow: { backgroundColor: '#141113', paddingBottom: UNDER_BAR },
  // Низ карточки — выше кнопки «+» над баром (как плашка кнопок, 44 от бара).
  paperCard: { flex: 1, marginHorizontal: 12, marginBottom: 44 },
  offline: {
    position: 'absolute',
    alignSelf: 'center',
    paddingHorizontal: 14,
    paddingVertical: 7,
    borderRadius: 999,
    backgroundColor: 'rgba(20,17,19,0.72)',
  },
  offlineText: { fontFamily: font.semibold, fontSize: 13, color: color.white },
  hint: {
    position: 'absolute',
    alignSelf: 'center',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    height: 36,
    paddingHorizontal: 14,
    borderRadius: 18,
    backgroundColor: color.surface,
    boxShadow: '0 4px 14px rgba(0,0,0,0.25)',
  },
  hintText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  loading: { backgroundColor: '#141113', overflow: 'hidden' },
  loadingPhoto: { transform: [{ scale: 1.1 }] },
  loadingDim: { backgroundColor: 'rgba(0,0,0,0.15)' },
  // Места текста и плашки — как у карточки (низ вровень с плашкой, 44 над баром), размеры по 13л.
  skelBlock: { position: 'absolute', left: 16, bottom: 44 + UNDER_BAR },
  skel: { backgroundColor: 'rgba(255,255,255,0.16)', borderRadius: 6 },
  skelRow: { flexDirection: 'row', gap: 4, marginTop: 12 },
  skelThumb: { width: 28, height: 36 },
  skelLines: { marginLeft: 6 },
  skelPrice: { gap: 14, alignItems: 'center' },
  // Как колонка карточки: центр в 36 от края, низ вровень с текстом.
  skelCol: { position: 'absolute', right: 4, bottom: 44 + UNDER_BAR + 2, width: 64, alignItems: 'center' },
  skelReact: { width: 30, height: 30, borderRadius: 15 },
  skelAction: { alignItems: 'center', gap: 5 },
  skelIcon: { width: 24, height: 24, borderRadius: 7 },
  skelLabel: { width: 44, height: 8, borderRadius: 4 },
  end: {
    backgroundColor: '#141113',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 32,
    paddingBottom: UNDER_BAR,
  },
  endTick: {
    width: 64,
    height: 64,
    borderRadius: 32,
    borderWidth: 2,
    borderColor: 'rgba(255,255,255,0.4)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  endTitle: { marginTop: 18, fontFamily: font.display, fontSize: 24, lineHeight: 30, color: color.white, textAlign: 'center' },
  endText: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: 'rgba(255,255,255,0.78)', textAlign: 'center' },
  endBtn: {
    marginTop: 24,
    height: 52,
    paddingHorizontal: 20,
    borderRadius: 26,
    backgroundColor: color.surface,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  endBtnText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  endLink: { marginTop: 14, minHeight: 44, justifyContent: 'center' },
  endLinkText: { fontFamily: font.semibold, fontSize: 15, color: color.white, textDecorationLine: 'underline' },
});
