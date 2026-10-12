import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import type { BottomTabNavigationProp } from '@react-navigation/bottom-tabs';
import { useIsFocused, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as Location from 'expo-location';
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { AppState, Pressable, StyleSheet, View } from 'react-native';

import { getCategories } from '../../api/categories';
import { requestItem, withdrawDeal } from '../../api/deals';
import { getFeedPage } from '../../api/items';
import { swipeLeft, swipeRight } from '../../api/swipes';
import { LOAD_MORE_SWIPE_WAIT_MS, swipeQueue } from '../../api/swipeQueue';
import type { SwipeSignals } from '../../api/swipes';
import { updateLocation } from '../../api/users';
import { ClaimStub } from '../../components/feed/ClaimStub';
import { FeedFilterSheet } from '../../components/feed/FeedFilterSheet';
import type { FeedFilterHandle } from '../../components/feed/FeedFilterSheet';
import { FeedSkeleton } from '../../components/feed/FeedSkeleton';
import { FeedStage } from '../../components/feed/FeedStage';
import {
  FeedSwitcher,
  feedSwitchCarry,
  feedSwitchSettled,
} from '../../components/feed/FeedSwitcher';
import { KidsLayerSheet } from '../../components/feed/KidsLayerSheet';
import { EventBanner } from '../../components/events/EventBanner';
import { KidsBackdrop, KidsWordmark } from '../../components/kids/KidsIdentity';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { GeoPrePrompt } from '../../components/feed/GeoPrePrompt';
import { SwipeDeck } from '../../components/feed/SwipeDeck';
import type { CardSignals } from '../../components/feed/SwipeDeck';
import { PushBanner } from '../../components/push/PushBanner';
import { HintTooltip } from '../../components/shop/HintTooltip';
import { UpdateBanner } from '../../components/ui/UpdateBanner';
import { TryOnSheet } from '../../components/feed/TryOnSheet';
import type { TryOnSheetHandle } from '../../components/feed/TryOnSheet';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { ApiClientError } from '../../api/client';
import {
  CLAIM_COPY,
  CLAIM_IDLE,
  CLAIM_TELEMETRY,
  claimDismissalCounts,
  claimFailureEvent,
  claimReduce,
  claimShowDelayMs,
  freePoints,
  isClaimSuppressed,
  mapClaimError,
  mapWithdrawError,
  noteClaimDismissed,
  noteClaimSucceeded,
  toClaimItem,
} from '../../lib/claimStub';
import type {
  ClaimDismissReason,
  ClaimLive,
  ClaimState,
  ClaimTelemetryEvent,
} from '../../lib/claimStub';
import {
  freeSwipeSignals,
  newInteractionId,
  nextFeedSessionSeq,
  recordPagePositions,
} from '../../lib/feedSignals';
import { deckNeedsMore, deckTailReduce } from '../../lib/deckTail';
import { feedSwitchProps } from '../../lib/feedEvents';
import type { FeedSwitchVia } from '../../lib/feedEvents';
import {
  deckIndexOf,
  deckStaleAfterPause,
  DECISION_KEEP,
  DECISION_PAGE,
  EXHAUSTED_REPOLL_MS,
  MAX_DUPLICATE_HOPS,
  mergeFeedPage,
  shouldReplace,
} from '../../lib/feedPaging';
import { freeDeckFeed } from '../../lib/funnelEvents';
import { haptics } from '../../lib/haptics';
import { askPushPrimer } from '../../lib/pushPrimer';
import { feedHeader, SHOP_FEED } from '../../lib/shopFeed';
import type { FeedPosition } from '../../lib/shopFeed';
import { SHOP_COPY } from '../../lib/shopScreen';
import { connectTelegram, enableTelegramNotifications } from '../../lib/telegram';
import { TG_NUDGES } from '../../lib/tgNudge';
import { bannerFeedFocus, bannerSwipe } from '../../store/bannerReveal';
import { retryKindOf } from '../../lib/retryQueue';
import { countSwipe, track } from '../../lib/telemetry';
import { WARDROBE_ENABLED } from '../../lib/wardrobe';
import { wornFilterState } from '../../lib/wornFilter';
import type { RootStackParamList, TabParamList } from '../../navigation/types';
import { useFavoritesSignal } from '../../store/favorites';
import { useFeedSignal } from '../../store/feed';
import { useFeedMode } from '../../store/feedMode';
import { useKidsSizes } from '../../store/kidsSizes';
import { useShopLive } from '../../store/shopAvailability';
import { useTabBarInset } from '../../navigation/FloatingTabBar';
import { useProfile } from '../../store/profile';
import { useCredits } from '../../store/credits';
import { setFeedFocused, useDailyLookPromo } from '../../store/dailyLookPromo';
import { useDailyReveal } from '../../store/dailyReveal';
import { useEvents } from '../../store/events';
import { useItemSent } from '../../store/itemSent';
import { usePoints } from '../../store/points';
import { useSignatureMoment } from '../../store/signatureMoment';
import { useTelegram } from '../../store/telegram';
import { useToast } from '../../store/toast';
import { color } from '../../theme';
import type { CategoryCatalog } from '../../types/category';
import type { FeedItem, ItemCondition } from '../../types/item';

// Soft-ask the geo rationale once per app session before the OS dialog. Module-scoped so it
// survives FeedScreen remounts (tab switches) but resets on a cold start. Persisted-once
// (across launches) waits on a storage layer — not a dependency yet (best-effort, D-03).
let geoPrePromptShown = false;

// D-0.36 (SWAP Shop): лента магазинов живёт своим экраном и подключается ЛЕНИВО под флагом.
// Ленивый require, а не импорт (приём `PickupZoneMap` в SwipeCard): с выключенным `SHOP_FEED`
// модуль экрана и вся его ветка (`api/shop`, стор Shop, колода товаров) в рантайме не
// загружаются вовсе, а не просто не рендерятся. Заперто `screens/shop/__tests__/shopFeedLock.test.ts`.
const ShopFeedScreen: typeof import('../shop/ShopFeedScreen').ShopFeedScreen | null = SHOP_FEED
  ? // eslint-disable-next-line @typescript-eslint/no-require-imports
    require('../shop/ShopFeedScreen').ShopFeedScreen
  : null;

/** Развилка лент по позиции (D-0.26): магазинные позиции (`main`, `kids`) под флагом уезжают в
 * `ShopFeedScreen`, Даром — прежняя лента ниже. Хуки до развилки, порядок хуков постоянен.
 *
 * REL: если сервер ответил, что Shop выключен (`store/shopAvailability`), магазинные позиции
 * живут прежней лентой Даром: `kids` — детский режим Даром, `main` — вся лента. Позиция при этом
 * не меняется, включат флаг на сервере — человек окажется там, где был. */
export function FeedScreen() {
  const feedPosition = useFeedMode((s) => s.feedPosition);
  const shopLive = useShopLive();
  if (ShopFeedScreen != null && shopLive && feedPosition !== 'free') return <ShopFeedScreen />;
  return <FreeFeedScreen />;
}

/** Лента SWAP Даром: вещи от людей, свайп вправо = избранное, корешок «Хочу забрать». */
function FreeFeedScreen() {
  const [items, setItems] = useState<FeedItem[] | null>(null);
  const district = useProfile((s) => s.district);
  const profileLoaded = useProfile((s) => s.loaded);
  const refreshProfile = useProfile((s) => s.refresh);
  const setDistrict = useProfile((s) => s.setDistrict);
  const showToast = useToast((s) => s.show);
  const navigation = useNavigation<BottomTabNavigationProp<TabParamList>>();
  // Play-P0: PublicProfile живёт в РУТОВОМ стеке (не в табах) — второй типизированный хук,
  // nested-навигация всплывает вверх сама (тот же паттерн, что EventBanner → EventDetail).
  const rootNav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const geoRef = useRef<BottomSheetModal>(null);
  const prePromptRef = useRef<BottomSheetModal>(null);
  const filterRef = useRef<FeedFilterHandle>(null);
  const layerRef = useRef<BottomSheetModal>(null); // D-83 §5.1: выбор слоя из заголовка
  const tryOnRef = useRef<TryOnSheetHandle>(null);
  // D-55 PR-M1: нудж бота в деке живёт только когда ТОЧНО знаем, что бот не подключён.
  const tgLinked = useTelegram((s) => s.linked);
  const tgNotify = useTelegram((s) => s.notify);
  const refreshTg = useTelegram((s) => s.refresh);
  useEffect(() => {
    if (tgLinked == null) void refreshTg();
  }, [tgLinked, refreshTg]);
  // Привязка могла появиться сама (вход через бота) — тогда прыгать в Telegram незачем,
  // нужно только согласие. Нудж показываем в обоих случаях: без согласия бот всё равно нем.
  const onTgConnect = useCallback(() => {
    if (tgLinked === true) void enableTelegramNotifications(showToast);
    else void connectTelegram('feed_card', showToast);
  }, [tgLinked, showToast]);
  // На Android бота не зовём вовсе: касса там в приложении (TG_NUDGES, owner 2026-10-01).
  const tgNudgeNeeded = TG_NUDGES && (tgLinked === false || (tgLinked === true && !tgNotify));
  // D-42 feed filters (single-select). A filter change reloads via `load` (which resets the
  // cursor) — reusing the exact reset path district-change uses (BA FR-2, mandatory).
  const [catalog, setCatalog] = useState<CategoryCatalog | null>(null);
  // Вариант H (владелец 22.09): фильтр по КАТЕГОРИЯМ, а не по тип-группе. Группа в шторке
  // выбирается целиком и разворачивается в id своих атомиков — бэк складывает `groups` и
  // `category_ids` через И, поэтому механизм обязан быть один (см. `lib/feedCategoryRows`).
  const [filterCategories, setFilterCategories] = useState<number[]>([]);
  const [filterCondition, setFilterCondition] = useState<ItemCondition | null>(null);
  const [filterIncludeWorn, setFilterIncludeWorn] = useState(false); // §4: «вещи с историей»
  // D-52: multi-select size filter. M7: детская лента на холодном старте встаёт с тем ростом, что
  // выбирали в прошлый раз (`store/kidsSizes`); взрослая — без размеров, как раньше.
  const [filterSizes, setFilterSizes] = useState<string[]>(() =>
    useFeedMode.getState().kids ? useKidsSizes.getState().sizes : [],
  );
  // «Вещи с историей» — фильтр только пока сервер его слушает: в колоде (feed-deck-spec §4)
  // `include_worn` игнорируется, тумблера в шторке нет, и числиться активным ему тоже нельзя —
  // иначе получится призрак: точка на кнопке и полоска «с историей», которую нечем снять.
  // Правило общее со шторкой, в `lib/wornFilter`.
  const wornFilterSupported = useProfile((s) => s.wornFilterSupported);
  const wornFilter = wornFilterState({
    includeWorn: filterIncludeWorn,
    supported: wornFilterSupported,
  });
  const otherFiltered =
    filterCategories.length > 0 ||
    filterCondition != null ||
    wornFilter.active ||
    filterSizes.length > 0;
  // SWAP Kids (ux-gate): РЕЖИМ ленты, не фильтр. В Kids вся лента детская; в общем режиме
  // группа «Детское» уходит из фильтра (вместо неё — мост в режим внутри шторки).
  // Таб-бар лежит поверх экрана; на ленте карточка обязана кончаться над ним.
  const tabBarInset = useTabBarInset();
  const kids = useFeedMode((s) => s.kids);
  const setKids = useFeedMode((s) => s.setKids);
  // H7 (D-0.11, план ленты 25.09): с живым Shop позиция `kids` ведёт в магазинную SWAP Kids, и
  // бесплатное детское от людей пропадало из свайп-ленты совсем. Теперь оно в Даром фильтром:
  // чип «Детское» в шторке (пара «Лента»), `groups=KIDS`, позиция ленты не трогается. Без Shop
  // (флаг выключен или сервер его выключил, REL) детское остаётся режимом, как до эпика.
  const shopLive = useShopLive();
  const [kidsChip, setKidsChip] = useState(false);
  const kidsSizesMemory = useKidsSizes((s) => s.sizes);
  // M7: детская лента встала без роста, потому что к моменту монтирования не ответил диск с
  // ростом ИЛИ сама позиция `kids` приехала позже (гидрация `feedMode`, `/users/me`). Какой из
  // двух ответов придёт последним, заранее неизвестно, поэтому засев — на их встрече (подписка на
  // оба стора), один раз за вход в детское и только поверх пустого выбора.
  const kidsSeeded = useRef(false);
  useEffect(() => {
    const seed = (): void => {
      if (!useFeedMode.getState().kids) {
        kidsSeeded.current = false;
        return;
      }
      if (kidsSeeded.current || !useKidsSizes.getState().hydrated) return;
      kidsSeeded.current = true;
      const remembered = useKidsSizes.getState().sizes;
      if (remembered.length > 0) setFilterSizes((cur) => (cur.length > 0 ? cur : remembered));
    };
    // Оба уже на месте к монтированию — рост поставил инициализатор `filterSizes`.
    kidsSeeded.current = useFeedMode.getState().kids && useKidsSizes.getState().hydrated;
    const offSizes = useKidsSizes.subscribe(seed);
    const offMode = useFeedMode.subscribe(seed);
    return () => {
      offSizes();
      offMode();
    };
  }, []);
  const kidsFeed = shopLive ? kidsChip : kids;
  // Чип — такой же фильтр, как остальные: о нём говорит точка на иконке шторки (полос над
  // колодой нет, владелец 22.09).
  const filtered = otherFiltered || (shopLive && kidsChip);
  // D-0.26: позиция ленты (`main` только с `SHOP_FEED`); `kids` — производное от неё.
  const feedPosition = useFeedMode((s) => s.feedPosition);
  const setFeedPosition = useFeedMode((s) => s.setFeedPosition);
  const switchPosition = useCallback(
    (next: FeedPosition, via: FeedSwitchVia) => {
      const prev = useFeedMode.getState();
      if (next === prev.feedPosition) return;
      setItems(null); // тот же reset-путь, что applyFilter: скелетон → load() по смене deps
      setFilterCategories([]); // фильтры режимов несовместимы (размеры взрослые ≠ рост) — чистый лист
      setFilterCondition(null);
      if (wornFilterSupported) setFilterIncludeWorn(false); // спрятанный тумблер не трогаем
      // M7: вход в детскую ленту — с прошлым ростом, выход — без размеров.
      setFilterSizes(next === 'kids' ? useKidsSizes.getState().sizes : []);
      setKidsChip(false);
      setFeedPosition(next);
      // D-58: метрика ux-гейта — только когда Kids реально включился или выключился.
      const kidsNext = next === 'kids';
      if (kidsNext !== prev.kids) track('client:kids_mode_toggled', { on: kidsNext });
      // Аналитика v2: сама смена ленты, одна на смену. Шлёт экран, на котором человек стоял:
      // из магазинных лент — `ShopFeedScreen`, отсюда — из Даром, поэтому двойного счёта нет.
      const sw = feedSwitchProps(prev.feedPosition, useFeedMode.getState().feedPosition, via);
      if (sw) track('client:feed_switch', sw);
    },
    [setFeedPosition, wornFilterSupported],
  );
  const pickFromHeader = useCallback(
    (next: FeedPosition) => switchPosition(next, 'header'),
    [switchPosition],
  );
  const pickFromSheet = useCallback(
    (next: FeedPosition) => switchPosition(next, 'sheet'),
    [switchPosition],
  );
  // Единственный вызов — «Выйти из SWAP Kids» на пустой детской ленте, отсюда `cta`.
  const switchKids = useCallback(
    (next: boolean) => switchPosition(next ? 'kids' : 'free', 'cta'),
    [switchPosition],
  );
  const openLayers = useCallback(() => {
    track('client:tap', { target: 'kids_layer_open' });
    layerRef.current?.present();
  }, []);
  // Пришли из Kids (другой экран): паттерн гаснет, а не пропадает рывком (D-169).
  const [backdropFrom] = useState(() => {
    const c = feedSwitchCarry();
    // Доигранный заранее своп уже погасил паттерн на прошлом экране.
    return c == null ? undefined : c.played ? 0 : c.from === 'kids' ? 1 : 0;
  });
  // Переход на ленту другого экрана начат: лента уезжает, паттерн гаснет (D-169).
  const [leaving, setLeaving] = useState(false);
  const onLeave = useCallback(() => setLeaving(true), []);
  // TODO(shop-feed, спек §1.5 / §2.3): данные для `main` (колода `/shop/feed`) в этой фазе не
  // подключены — под именем SWAP Shop пока едет та же лента, что в Даром. Флаг выключен.
  const header = feedHeader(feedPosition, shopLive);
  const groups = useMemo(() => (catalog?.groups ?? []).filter((g) => g.key !== 'KIDS'), [catalog]);
  // D-58: детское в общей ленте не показывается, поэтому и в фильтре его категорий нет — в Kids
  // у шторки свои ручки (рост и обувь слайдерами), а блока «Что ищешь?» там нет вовсе.
  const feedCategories = useMemo(
    () => (catalog?.categories ?? []).filter((c) => c.group_key !== 'KIDS'),
    [catalog],
  );
  // D-52: which size scales appear in each type-group (KIDS spans height + shoe; FOOTWEAR = shoe;
  // bags/accessories = none) → the sheet reveals the right chips once a group is picked.
  const groupScales = useMemo<Record<string, string[]>>(() => {
    const map: Record<string, string[]> = {};
    for (const c of catalog?.categories ?? []) {
      if (c.size_scale == null) continue;
      const list = (map[c.group_key] ??= []);
      if (!list.includes(c.size_scale)) list.push(c.size_scale);
    }
    return map;
  }, [catalog]);
  // Cursor-paginated feed: the deck holds only what's loaded, fetched in pages of 20 as the
  // user nears the end. Right-swipe = favorite (zero-cost, D-18) — no balance gate.
  const cursor = useRef<number | undefined>(undefined);
  const loadingMore = useRef(false);
  const exhausted = useRef(false);
  // H6: id уже склеенных в колоду вещей — зеркало `items` для дедупа догрузки (в апдейтере
  // setItems считать «сколько новых» нельзя, а решение «спросить ещё» нужно здесь же).
  const shownIds = useRef(new Set<number>());
  // H6: сколько раз подряд страница пришла целиком из уже показанного. Такой ответ не двигает
  // деку, и её prefetch-эффект сам больше не выстрелит — просим следующую сами, но не бесконечно.
  const duplicateHops = useRef(0);
  // Курсор решения (волна E, `lib/feedPaging`): сервер разрешил (заголовок страницы), какие
  // карточки уже решены (граница деки), сколько решений с последней пересортировки, и зеркало
  // списка — замена считается от того, что на экране прямо сейчас.
  const decisionOn = useRef(false);
  const decided = useRef(new Set<number>());
  const decisionsSince = useRef(0);
  const itemsRef = useRef<FeedItem[] | null>(null);
  useEffect(() => {
    itemsRef.current = items;
  }, [items]);
  // QS-M16 (B-65): a generation counter so a stale in-flight fetch (e.g. a loadMore from the previous
  // filter, or a racing reload) can't append/overwrite the cursor after a newer load started. Every
  // load() bumps it; each fetch captures the value at kick-off and discards its result if it changed.
  const loadSeq = useRef(0);
  /** Первая загрузка ленты не удалась — показываем ошибку, а не «пусто» (см. `load`). */
  const [loadFailed, setLoadFailed] = useState(false);
  // §12.1 (обязательное условие приёмки): позиция карточки = индекс ВНУТРИ своей страницы,
  // зафиксированный картой itemId → index В МОМЕНТ фетча. Модульная арифметика по курсору
  // запрещена спекой (страницы неоднородны: ε-подмес, короткий хвост). Сброс — вместе с лентой.
  const positions = useRef(new Map<number, number>());
  // Хвост колоды для пустой деки (`lib/deckTail`, UX-гейт волны C): страница в пути → скелетон,
  // догрузка упала → «Повторить», сервер сказал «дальше пусто» → конец ленты.
  const [tail, dispatchTail] = useReducer(deckTailReduce, 'more');

  const load = useCallback(() => {
    const seq = ++loadSeq.current;
    loadingMore.current = false;
    exhausted.current = false;
    cursor.current = undefined;
    duplicateHops.current = 0;
    decided.current = new Set();
    decisionsSince.current = 0;
    getFeedPage({
      // Kids-режим или чип «Детское» = вся лента детская; в общем режиме групп нет
      group: kidsFeed ? 'KIDS' : null,
      categoryIds: filterCategories,
      condition: filterCondition,
      includeWorn: filterIncludeWorn,
      sizes: filterSizes,
    })
      // Сразу после смены ленты колода ждёт конца свопа в шапке: её монтаж держит UI-поток, и
      // своп посреди пути перескакивал кусок (D-169). Пока ждём, въезжает скелетон.
      .then((page) => feedSwitchSettled().then(() => page))
      .then((page) => {
        if (seq !== loadSeq.current) return; // a newer load superseded this one
        decisionOn.current = page.decision;
        const first = page.items;
        exhausted.current = first.length === 0;
        dispatchTail(
          first.length === 0 ? { type: 'page', fresh: 0, exhausted: true } : { type: 'reset' },
        );
        cursor.current = first.at(-1)?.id;
        positions.current = new Map();
        recordPagePositions(positions.current, first);
        shownIds.current = new Set(first.map((it) => it.id));
        setLoadFailed(false);
        setItems(first);
      })
      .catch(() => {
        // НЕ `setItems([])`. Пустой массив здесь означал «в городе нет вещей» — и экран так и
        // писал, «В твоём городе пока тихо», при живой ленте и мёртвой сети. Это ложь про
        // главную метрику продукта: человек делает вывод, что брать нечего, и уходит.
        // Отказ первой загрузки — честная ошибка с «Повторить»; отказ рефетча поверх уже
        // показанных вещей глотаем тихо, данные на экране остаются валидными.
        if (seq !== loadSeq.current) return;
        setItems((prev) => (prev == null ? (setLoadFailed(true), null) : prev));
      });
  }, [kidsFeed, filterCategories, filterCondition, filterIncludeWorn, filterSizes]);
  useEffect(load, [load]); // re-runs on filter/mode change → cursor reset + refetch
  // Bug #4: внешние мутации ленты (reclaim пропущенного из Избранного) шлют bump-сигнал —
  // полный reset-путь как в applyFilter: скелетон → SwipeDeck ремоунт (его внутренний cursor
  // сбрасывается) → load() сбрасывает cursor/exhausted/loadSeq. Пропускаем самый первый тик.
  const feedRefreshAt = useFeedSignal((s) => s.refreshAt);
  const seenRefreshAt = useRef(feedRefreshAt);
  useEffect(() => {
    if (feedRefreshAt === seenRefreshAt.current) return;
    seenRefreshAt.current = feedRefreshAt;
    setItems(null);
    load();
  }, [feedRefreshAt, load]);
  useEffect(() => void refreshProfile(), [refreshProfile]);
  // Баланс примерок — заранее, а не на открытии шторки: иначе первый кадр рисуется по старому
  // состоянию и через полсекунды прыгает на кассу (owner 2026-07-30, «моргает стейт»).
  const refreshCredits = useCredits((s) => s.refresh);
  useEffect(() => {
    void refreshCredits();
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') void refreshCredits();
    });
    return () => sub.remove();
  }, [refreshCredits]);
  // Баланс баллов — так же, как примерки: корешок «Хочу забрать» показывает «у тебя 15» и
  // решает, хватает ли на вещь, по стору; стор обновлялся только из профиля и после заявки, то
  // есть в ленте «у тебя 15» врало бы после любой сделки на другом устройстве.
  const refreshPoints = usePoints((s) => s.refresh);
  useEffect(() => {
    void refreshPoints();
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') void refreshPoints();
    });
    return () => sub.remove();
  }, [refreshPoints]);
  // D-120: «собрали образ на сегодня». Спрашиваем СЕРВЕР, показывать ли, на монтировании ленты и
  // на возвращении из фона — там же, где это делает анонс офлайн-свопа, и по той же причине:
  // полноэкранный экран не должен всплывать посреди жеста или поверх другого потока. Условия
  // считает бэк (`reveal`), здесь только повод спросить.
  //
  // Спрашиваем ТОЛЬКО при включённом гардеробе и только пока лента на экране. Раньше не спрашивали
  // ни того, ни другого, и `GET /wardrobe/daily` — самая дорогая ручка приложения (advisory-lock,
  // двойной обход шкафа, прогон подбора) — уходил на каждое возвращение из фона у всех подряд,
  // включая тех, у кого гардероба нет и таба тоже нет.
  //
  // Фокус объявлен здесь, а не рядом с анонсом ниже: им пользуются оба эффекта, а зависимость
  // читается в момент РЕНДЕРА — объявленная ниже по файлу, она дала бы ReferenceError на первом же
  // кадре ленты.
  const feedFocused = useIsFocused();
  const checkDailyReveal = useDailyReveal((s) => s.check);
  useEffect(() => {
    if (!WARDROBE_ENABLED || !feedFocused) return;
    void checkDailyReveal();
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') void checkDailyReveal();
    });
    return () => sub.remove();
  }, [checkDailyReveal, feedFocused]);
  // D-125: анонс образа дня тем, у кого гардероба нет. Повод спросить — тот же и там же, где у
  // образа дня и у анонса офлайн-свопа: монтирование ленты плюс возвращение приложения из фона.
  // Лента — экран, на который человек попадает сам, минуя все гейты входа, так что «на переднем
  // плане» тут выполняется по построению, а не проверяется на удачу. Кому и когда показывать,
  // решают сервер и store; здесь только повод.
  //
  // `promoDue` стоит в зависимостях НЕ для красоты: он приезжает из /users/me асинхронно и почти
  // наверняка позже, чем смонтируется лента. Без него проверка отработала бы один раз на пустых
  // данных, ответила «нет» и больше не повторилась бы никогда — а следующий запуск повторил бы ту
  // же гонку. Флаг меняется не чаще раза за запуск, так что переподписка на AppState стоит копейки.
  //
  // Клиентского счётчика запусков здесь больше нет: «второй день пользования» считает СЕРВЕР по
  // возрасту аккаунта (D-125). Счётчик считал не сессии, а загрузки JS-бандла, и человек,
  // бросивший регистрацию на экране телефона и вернувшийся назавтра, получал полноэкранный экран
  // в свою первую же настоящую сессию.
  //
  // ТОЛЬКО КОГДА ЛЕНТА НА ЭКРАНЕ (owner 2026-08-27: «давай только на ленте будет»). Лента —
  // начальный маршрут, и табы её не отцепляют (`detachInactiveScreens={false}`), то есть она
  // смонтирована ВСЕГДА: и когда человек в чате сделки, и когда заполняет форму отдачи. Без
  // проверки фокуса возвращение из фона в любом из этих мест поднимало бы поверх них
  // полноэкранный анонс, а его кнопка уводила бы оттуда, теряя недописанное.
  //
  // Фокус едет ещё и в стор (`setFeedFocused`). Проверка здесь отвечает на «стоит ли начинать», а
  // между началом и показом стоит поход в сеть за свежим признаком: за эти сотни миллисекунд тап по
  // табу успевает увести человека куда угодно, и решение о показе должно спрашивать про фокус
  // ЗАНОВО. Снимок в параметре тут не годится — ровно как и с передним планом.
  const checkPromo = useDailyLookPromo((s) => s.check);
  const promoDue = useProfile((s) => s.dailyLookPromoDue);
  useEffect(() => {
    setFeedFocused(feedFocused);
    if (!feedFocused) return;
    checkPromo(AppState.currentState === 'active');
    const sub = AppState.addEventListener('change', (next) => checkPromo(next === 'active'));
    return () => {
      sub.remove();
      setFeedFocused(false);
    };
  }, [checkPromo, promoDue, feedFocused]);
  useEffect(() => {
    getCategories()
      .then(setCatalog)
      .catch(() => undefined);
  }, []);
  // D-60: «открыл ленту» на клиенте (дополняет серверный feed_loaded: фиксирует и показ из памяти
  // без сетевого фетча — таб-переключение обратно на ленту).
  useEffect(() => track('client:feed_opened'), []);

  // D-0.36 (спек §2.1): разовый тултип диска «Отдать» при первом входе в Даром после переворота.
  // Серверный флаг `hint_free_disc_seen` (fail-safe: без флага Shop и без явного false — молчим),
  // показывается поверх живой колоды, гасится тапом, сам уходит через восемь секунд.
  const hintFreeDiscSeen = useProfile((s) => s.hintFreeDiscSeen);
  const markHintSeen = useProfile((s) => s.markHintSeen);
  const [discHintUp, setDiscHintUp] = useState(false);
  useEffect(() => {
    if (!shopLive || !profileLoaded || hintFreeDiscSeen || items == null || !feedFocused) return;
    const show = setTimeout(() => setDiscHintUp(true), 600);
    return () => clearTimeout(show);
  }, [shopLive, profileLoaded, hintFreeDiscSeen, items, feedFocused]);
  useEffect(() => {
    if (!discHintUp) return;
    markHintSeen('free_disc');
    const hide = setTimeout(() => setDiscHintUp(false), 8000);
    return () => clearTimeout(hide);
  }, [discHintUp, markHintSeen]);

  const applyFilter = useCallback(
    (
      kidsNext: boolean,
      catIds: number[],
      cond: ItemCondition | null,
      worn: boolean,
      sizes: string[],
    ) => {
      setItems(null); // skeleton while the refiltered page loads (event handler → not an effect)
      if (kidsNext !== kidsFeed) {
        track('client:kids_mode_toggled', { on: kidsNext }); // D-58 — только реальная смена режима
      }
      // H7: с живым Shop «Детское» — чип Даром, позиция ленты остаётся `free`. Без Shop — режим.
      if (shopLive) setKidsChip(kidsNext);
      else {
        const from = useFeedMode.getState().feedPosition;
        setKids(kidsNext); // режим приходит из шторки вместе с фильтрами (owner)
        // Аналитика v2: без Shop чип меняет позицию ленты — это смена ленты, а не фильтр.
        const sw = feedSwitchProps(from, useFeedMode.getState().feedPosition, 'chip');
        if (sw) track('client:feed_switch', sw);
      }
      if (kidsNext) useKidsSizes.getState().remember(sizes); // M7, «любой» — тоже выбор
      setFilterCategories(catIds);
      setFilterCondition(cond);
      setFilterIncludeWorn(worn);
      setFilterSizes(sizes); // `load` re-runs via its deps → cursor reset inside
    },
    [setKids, shopLive, kidsFeed],
  );
  const clearFilter = useCallback(() => {
    setItems(null);
    setKidsChip(false);
    setFilterCategories([]);
    setFilterCondition(null);
    // Пока тумблер спрятан, «Сбросить фильтры» его не гасит: человек его не видит и снять не
    // просил, а откат серверного флага обязан вернуть ему прежний выбор, а не пустоту.
    if (wornFilterSupported) setFilterIncludeWorn(false);
    setFilterSizes([]);
  }, [wornFilterSupported]);
  // First Feed entry, no district yet → soft-ask the geo rationale once, before any OS dialog.
  // `present()` is an imperative sheet method (not React state) so it's safe in an effect body.
  useEffect(() => {
    if (geoPrePromptShown || !profileLoaded || district !== null) return;
    geoPrePromptShown = true;
    prePromptRef.current?.present();
  }, [profileLoaded, district]);

  // B-46: OS geolocation → coordinates → backend resolves the feed city (no external geocoder).
  // Any failure (permission denied, no 152-ФЗ geo consent → 422, point outside our cities, network)
  // falls back to the manual city picker so the flow always completes (D-17).
  const onAllowGeo = useCallback(async () => {
    prePromptRef.current?.dismiss();
    try {
      const { status } = await Location.requestForegroundPermissionsAsync();
      if (status !== 'granted') {
        geoRef.current?.present();
        return;
      }
      const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
      const user = await updateLocation(pos.coords.latitude, pos.coords.longitude);
      if (user.district) {
        setDistrict(user.district);
        load(); // QS-H1 (B-65): district isn't a `load` dep, so setDistrict alone never refetches —
        // without this the first-run happy path shows «в городе тихо» even when the city has items.
      } else {
        geoRef.current?.present(); // GPS outside launch geography → pick a city by hand
      }
    } catch {
      geoRef.current?.present();
    }
  }, [setDistrict, load]);

  const onPickManually = useCallback(() => {
    prePromptRef.current?.dismiss();
    geoRef.current?.present();
  }, []);

  // Ссылка на свежий loadMore — для повтора изнутри его же ответа (дубли, H6).
  const loadMoreRef = useRef<((quiet?: boolean) => void) | null>(null);
  // `quiet` — фоновый переопрос конца ленты (L26): он не должен ни мигать скелетоном на экране
  // конца, ни превращать его в ошибку, если сеть моргнула.
  const loadMore = useCallback((quiet = false) => {
    if (loadingMore.current || exhausted.current) return;
    loadingMore.current = true;
    dispatchTail({ type: 'fetch_start', quiet });
    const seq = loadSeq.current; // QS-M16: pin the generation; a filter change/reload invalidates it
    let hop = false;
    // План ленты (Ф2): свайпы, которые уже летят, сначала доезжают (не дольше 400 мс) — сервер,
    // пересобирающий страницу по живому профилю, должен увидеть решение, принятое только что.
    swipeQueue
      .whenIdle(LOAD_MORE_SWIPE_WAIT_MS)
      .then(() => {
        // Пока ждали очередь свайпов, сменился фильтр или режим: запрос по старому скоупу не
        // шлём (сервер пересобрал бы колоду под старый фильтр, гейт tester волны E).
        if (seq !== loadSeq.current) return null;
        // Страница по курсору тоже пересортирована по всем решениям — счёт до замены с нуля.
        decisionsSince.current = 0;
        return getFeedPage({
          cursor: cursor.current,
          group: kidsFeed ? 'KIDS' : null,
          categoryIds: filterCategories,
          condition: filterCondition,
          includeWorn: filterIncludeWorn,
          sizes: filterSizes,
        });
      })
      .then((page) => {
        // a newer load ran → this page belongs to a stale filter
        if (page == null || seq !== loadSeq.current) return;
        decisionOn.current = page.decision;
        const more = page.items;
        exhausted.current = more.length === 0;
        if (more.length === 0) {
          dispatchTail({ type: 'page', fresh: 0, exhausted: true });
          return;
        }
        cursor.current = more.at(-1)?.id;
        recordPagePositions(positions.current, more); // §12.1: индексы НОВОЙ страницы, с нуля
        // H6: дубли по id отбрасываем — сервер после протухшей колоды мог отдать уже показанное.
        const fresh = more.filter((it) => !shownIds.current.has(it.id));
        if (fresh.length > 0) {
          duplicateHops.current = 0;
          for (const it of fresh) shownIds.current.add(it.id);
          setItems((cur) => [...(cur ?? []), ...fresh]);
          dispatchTail({ type: 'page', fresh: fresh.length, exhausted: false });
        } else if (duplicateHops.current < MAX_DUPLICATE_HOPS) {
          // Страница целиком из показанного: дека не сдвинется и сама больше не попросит.
          duplicateHops.current += 1;
          hop = true;
        } else {
          // Повторы кончились — считаем колоду досмотренной: дальше её переспросит L26-таймер.
          exhausted.current = true;
          dispatchTail({ type: 'page', fresh: 0, exhausted: true });
        }
      })
      .catch(() => {
        if (seq !== loadSeq.current) return;
        // L26: тихий переопрос конца упал — конец ленты остаётся концом, и флаг возвращается.
        // Иначе `repollExhausted` видел бы exhausted=false и больше не спрашивал никогда: экран
        // конца висел бы до перезапуска, хотя новые вещи в колоду уже влились.
        if (quiet) exhausted.current = true;
        // Потолок ожидания — таймаут `api()` (15 с): дольше скелетон на пустой деке не висит.
        dispatchTail({ type: 'error', quiet });
      })
      .finally(() => {
        if (seq !== loadSeq.current) return;
        loadingMore.current = false;
        if (hop) loadMoreRef.current?.(quiet);
      });
  }, [kidsFeed, filterCategories, filterCondition, filterIncludeWorn, filterSizes]);
  useEffect(() => {
    loadMoreRef.current = loadMore;
  }, [loadMore]);

  // Курсор решения (волна E): каждые два решения — замена всего, что за двумя карточками на
  // экране, свежей пересортировкой сервера. Делит замок с догрузкой (`loadingMore`): два запроса
  // ленты разом не летают. Сбой — тишина: буфер на экране остаётся валидным.
  const replaceTail = useCallback(() => {
    const cur = itemsRef.current;
    if (!cur || loadingMore.current || exhausted.current) return;
    const at = deckIndexOf(cur, decided.current);
    const keep = cur.slice(at, at + DECISION_KEEP).map((it) => it.id);
    if (keep.length === 0) return;
    loadingMore.current = true;
    decisionsSince.current = 0;
    const seq = loadSeq.current;
    swipeQueue
      .whenIdle(LOAD_MORE_SWIPE_WAIT_MS)
      .then(() => {
        // Фильтр или режим сменился, пока ждали очередь свайпов, — замена по старому скоупу не
        // уходит вовсе.
        if (seq !== loadSeq.current) return null;
        return getFeedPage({
          cursor: cursor.current,
          keep,
          limit: DECISION_PAGE,
          group: kidsFeed ? 'KIDS' : null,
          categoryIds: filterCategories,
          condition: filterCondition,
          includeWorn: filterIncludeWorn,
          sizes: filterSizes,
        });
      })
      .then((page) => {
        if (page == null || seq !== loadSeq.current) return;
        decisionOn.current = page.decision;
        const now = itemsRef.current ?? [];
        const next = mergeFeedPage(now, decided.current, keep, page.items, page.replaced);
        recordPagePositions(positions.current, page.items); // §12.1: индексы новой страницы
        shownIds.current = new Set(next.map((it) => it.id));
        cursor.current = next.at(-1)?.id;
        itemsRef.current = next;
        setItems(next);
        // Пусто за оставленными карточками — дальше конец ленты (его переспросит L26-таймер).
        exhausted.current = page.items.length === 0;
        dispatchTail({ type: 'page', fresh: page.items.length, exhausted: exhausted.current });
      })
      .catch(() => undefined)
      .finally(() => {
        if (seq !== loadSeq.current) return;
        loadingMore.current = false;
        // Пока замена летела, дека могла дойти до края: её просьба о догрузке упёрлась в замок и
        // сама не повторится, если список не поменялся (замена упала) — повторяем за неё.
        const list = itemsRef.current ?? [];
        if (deckNeedsMore(list.length, deckIndexOf(list, decided.current))) {
          loadMoreRef.current?.();
        }
      });
  }, [kidsFeed, filterCategories, filterCondition, filterIncludeWorn, filterSizes]);

  // H6: вернулась после паузы дольше жизни серверной колоды (30 мин) — лента перечитывается с
  // начала. Иначе следующая страница шла бы по курсору в пересобранной колоде: свежий верх
  // пропущен, возможны повторы. `inactive` (шторка iOS) паузой не считается — только фон.
  const backgroundAt = useRef<number | null>(null);
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'background') {
        backgroundAt.current = Date.now();
        return;
      }
      if (next !== 'active') return;
      const since = backgroundAt.current;
      backgroundAt.current = null;
      if (!deckStaleAfterPause(since, Date.now())) return;
      setItems(null); // тот же reset-путь, что у фильтра: скелетон → новая колода
      load();
    });
    return () => sub.remove();
  }, [load]);

  // L26: «Ты пересмотрела всё» — не навсегда. Пока лента на экране, раз в полторы минуты и при
  // возвращении на неё переспрашиваем тот же курсор: сервер вливает в колоду новые вещи и
  // вернувшиеся в ACTIVE, и они должны появиться без перезапуска приложения.
  const repollExhausted = useCallback(() => {
    if (!exhausted.current || loadingMore.current) return;
    exhausted.current = false;
    loadMore(true);
  }, [loadMore]);
  // Догрузка по просьбе деки и «Повторить» на упавшей. Обёртка, а не сам loadMore: кнопка
  // передала бы событие нажатия первым аргументом, и оно прочиталось бы как `quiet`.
  const requestMore = useCallback(() => loadMore(), [loadMore]);

  // ── Корешок «Хочу забрать» (спека: docs/architecture/claim-prompt-spec.md, логика: lib/claimStub) ──
  // Владелец стейта — здесь: ack свайпа, requestItem/withdrawDeal/повторный swipeRight, тосты и
  // телеметрия. Дека только рендерит элемент в cardArea; dwell корешок не останавливает (I1).
  //
  // Баннера «сердечко ≠ заявка» (gates 2026-08-12) больше нет (BA FR-6): корешок в состоянии
  // «первая заявка» объясняет тот же момент, а два объяснения разом хуже одного. Серверный флаг
  // `favorite_hint_seen` и пульс сердца на табе (D-89) остались — это отдельный слой сигнала.
  const [claim, dispatchClaim] = useReducer(claimReduce, CLAIM_IDLE);
  const claimRef = useRef<ClaimState>(claim);
  useEffect(() => {
    claimRef.current = claim;
  }, [claim]);
  // Порядковый номер свайпа: ack старого свайпа не показывает корешок, если после него уже был
  // другой; ожидающий показ (ждём конец полёта карточки) отменяется любым новым свайпом.
  const swipeSeq = useRef(0);
  const claimShowTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Нудж бота поверх колоды: корешок под ним не показываем и не начинаем показывать.
  const [tgNudgeUp, setTgNudgeUp] = useState(false);
  const tgNudgeUpRef = useRef(false);
  // D-129: пуш-праймер после первой заявки поднимаем, когда корешок УШЁЛ, а не на тапе.
  const primerPending = useRef(false);
  // Заявка в полёте (id вещи). СИНХРОННЫЙ замок против двойного тапа по «Хочу забрать»:
  // `claimRef` догоняет стейт эффектом, то есть два тапа в одном кадре оба видят `offer` и
  // шлют два requestItem — второй ловит 409 `mine: true`, а `stillMine()` к тому моменту уже
  // false (фаза `sent`), и под корешком «Заявка отправлена» всплывал тост «Эту вещь уже кто-то
  // попросил» (tester 2026-09-03). Ставится до любого await, снимается в finally.
  const claimInFlight = useRef<number | null>(null);

  const trackClaim = useCallback(
    (event: ClaimTelemetryEvent, s: ClaimLive, extra?: { reason: ClaimDismissReason }) => {
      track(CLAIM_TELEMETRY, {
        event,
        first: s.first,
        shown_ms: Date.now() - s.shownAt,
        ...extra,
      });
    },
    [],
  );

  /** Закрытие без заявки. Явный отказ (крестик / «Оставить» / полный таймаут от живого
   * предложения, на которое было чем ответить — см. claimDismissalCounts) идёт в счётчик
   * подавления: после трёх корешок не появляется до холодного старта. Свайп, навигация и сброс
   * колоды — не отказ. Причина уходит и в уход (свайп короче), и в телеметрию полем `reason`. */
  const closeClaim = useCallback(
    (reason: ClaimDismissReason) => {
      const s = claimRef.current;
      if (s.phase === 'idle') return;
      if (claimDismissalCounts(s, reason)) noteClaimDismissed();
      trackClaim('dismissed', s, { reason });
      dispatchClaim({ type: 'dismiss', reason });
    },
    [trackClaim],
  );

  /** Показ (или замена содержимого на месте при серии правых свайпов). Замена — не отказ и в
   * счётчик подавления не идёт: три сохранённые подряд вещи не должны выключать корешок. */
  const offerClaim = useCallback(
    (feedItem: FeedItem) => {
      const prev = claimRef.current;
      if (prev.phase !== 'idle') trackClaim('replaced', prev);
      const pts = usePoints.getState();
      const profile = useProfile.getState();
      // «Первая заявка» — только по явному false с сервера (`request_hint_seen`); старый бэк
      // поля не шлёт, стор держит true (fail-safe), и строки про хозяйку тогда нет.
      const first = profile.loaded && !profile.requestHintSeen;
      dispatchClaim({
        type: 'offer',
        item: toClaimItem(feedItem),
        first,
        free: freePoints(pts.available, pts.committed),
        committed: pts.committed,
        now: Date.now(),
      });
      track(CLAIM_TELEMETRY, { event: 'shown', first, shown_ms: 0 });
    },
    [trackClaim],
  );

  const onClaim = useCallback(() => {
    const s = claimRef.current;
    if ((s.phase !== 'offer' && s.phase !== 'error') || s.insufficient != null) return;
    if (claimInFlight.current != null) return; // второй тап того же кадра — см. claimInFlight
    const itemId = s.item.id;
    const price = s.item.price;
    claimInFlight.current = itemId;
    haptics.commit(); // единственная хаптика корешка на пути «беру»; появление — молча
    dispatchClaim({ type: 'tap' });
    // Ответ мог прийти, когда корешок уже заменён следующим свайпом или ушёл: тогда состояние
    // не трогаем (редьюсер и сам не примет), а говорим тостом.
    const stillMine = (): ClaimLive | null => {
      const c = claimRef.current;
      return c.phase === 'sending' && c.item.id === itemId ? c : null;
    };
    requestItem(itemId, 'feed_prompt')
      .then((deal) => {
        // Сервер ставит request_hint_seen сам на этой же заявке; локально — защёлка на сессию,
        // чтобы refresh() профиля, обогнавший запись, не воскресил «первую заявку».
        useProfile.getState().markRequestHintSeen();
        noteClaimSucceeded();
        void refreshPoints(); // D-97: заявка заняла баллы
        primerPending.current = true;
        const cur = stillMine();
        if (cur) {
          dispatchClaim({ type: 'sent', dealId: deal.id });
          trackClaim('claimed', cur);
        } else {
          showToast(CLAIM_COPY.toast_sent);
        }
      })
      .catch((e: unknown) => {
        const pts = usePoints.getState();
        const outcome = mapClaimError(e, {
          price,
          free: freePoints(pts.available, pts.committed),
          committed: pts.committed,
        });
        // §2 хаптика: `oops` на «уже забрали» и на сетевую ошибку; нехватка, «сначала имя» и
        // «заявка уже стоит» — пассивные состояния, без импульса.
        if (
          outcome.phase === 'taken' ||
          outcome.phase === 'owner_gone' ||
          outcome.phase === 'error'
        ) {
          haptics.oops();
        }
        if (outcome.phase === 'insufficient') void refreshPoints(); // стор устарел — сверим
        const cur = stillMine();
        if (cur) {
          dispatchClaim({ type: 'failed', outcome });
          trackClaim(claimFailureEvent(outcome), cur);
        } else {
          showToast(e instanceof ApiClientError ? e.message : CLAIM_COPY.error_sub);
        }
      })
      .finally(() => {
        claimInFlight.current = null;
      });
  }, [refreshPoints, showToast, trackClaim]);

  const onClaimCancel = useCallback(() => {
    const s = claimRef.current;
    if (s.phase !== 'sent' || s.dealId == null) return;
    const { dealId, item } = s;
    dispatchClaim({ type: 'cancel' });
    const stillMine = (): ClaimLive | null => {
      const c = claimRef.current;
      return c.phase === 'cancelling' && c.dealId === dealId ? c : null;
    };
    withdrawDeal(dealId) // T1d, D-97: без последствий
      .then(async () => {
        haptics.oops(); // «мы это откатили»
        void refreshPoints();
        // Owner: `request` на бэке удаляет Favorite. Чтобы «вещь в избранном» было правдой,
        // кладём её обратно повторным swipeRight БЕЗ сигналов (204, идемпотентно, бесплатно).
        // Ленту НЕ бампим: bump сбрасывает колоду в скелетон под пальцем.
        let refavorited = true;
        try {
          await swipeRight(item.id);
        } catch {
          refavorited = false; // гонка/лимит: копия честно скажет «снова в ленте»
        }
        const cur = stillMine();
        if (cur) {
          dispatchClaim({ type: 'cancelled', refavorited });
          trackClaim('cancelled', cur);
        } else {
          showToast(CLAIM_COPY.toast_cancelled);
        }
      })
      .catch((e: unknown) => {
        const { late } = mapWithdrawError(e); // 409: хозяйка уже приняла
        // Приняла — значит HOLD уже стоит (spec §2/§4 п.7): «в заявках» стало «заморожено»,
        // и карта баланса обязана это показать сразу, а не после следующего профиля.
        if (late != null) void refreshPoints();
        const cur = stillMine();
        if (cur) dispatchClaim({ type: 'cancel_failed', late });
        if (late == null) showToast(CLAIM_COPY.toast_cancel_failed);
        else if (!cur) showToast(late);
      });
  }, [refreshPoints, showToast, trackClaim]);

  const onClaimKeep = useCallback(() => closeClaim('keep'), [closeClaim]);
  // Крестик: на предложении — то же, что «Оставить» (счётчик деградации через claimIgnored);
  // после отправки — только спрятать, заявку не отзываем (отменить можно из «Сделок»).
  const onClaimClose = useCallback(() => closeClaim('close'), [closeClaim]);
  const onClaimExpire = useCallback(() => closeClaim('timeout'), [closeClaim]);
  const onClaimGive = useCallback(() => {
    closeClaim('nav');
    navigation.navigate('Give');
  }, [closeClaim, navigation]);
  const onClaimProfile = useCallback(() => {
    closeClaim('nav');
    navigation.navigate('Profile');
  }, [closeClaim, navigation]);
  const onClaimHidden = useCallback((reason: ClaimDismissReason | null) => {
    if (!primerPending.current) return;
    primerPending.current = false;
    // D-129: момент, ради которого праймер существует, — но не поверх скан-режима и не поверх
    // полёта карточки: после ухода по свайпу ждём, пока карточка долетит.
    setTimeout(() => void askPushPrimer('first_request', 'taker'), reason === 'swipe' ? 300 : 0);
  }, []);
  // Сброс колоды (фильтр/город/bump → скелетон, дека ремоунтится) уносит и корешок: иначе он
  // въехал бы заново поверх новой колоды с устаревшей вещью.
  useEffect(() => {
    if (items === null) closeClaim('reset');
  }, [items, closeClaim]);
  useEffect(() => {
    tgNudgeUpRef.current = tgNudgeUp;
    if (tgNudgeUp) closeClaim('reset');
  }, [tgNudgeUp, closeClaim]);
  useEffect(
    () => () => {
      if (claimShowTimer.current) clearTimeout(claimShowTimer.current);
    },
    [],
  );

  // §4.2: паузы dwell-часов деки. Лента смонтирована ВСЕГДА (`detachInactiveScreens=false`),
  // поэтому «карточка на экране» ≠ «карточка смонтирована»: фон приложения, уход с таба и
  // любой полноэкранный хост поверх колоды обязаны останавливать счёт — иначе «зависла на 40
  // минут» (мусорный сигнал №1 по частоте, §4.2). Паузу от tg-нуджа дека добавляет сама.
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => setAppActive(next === 'active'));
    return () => sub.remove();
  }, []);
  // Видимые полноэкранные хосты (список — зеркало store/fullScreen.ts, но только «на экране
  // прямо сейчас»: летящий запрос соседа колоду не закрывает и паузой быть не должен).
  const momentUp = useSignatureMoment((s) => s.current != null);
  const itemSentUp = useItemSent((s) => s.card != null);
  const eventUp = useEvents((s) => s.current != null);
  const revealUp = useDailyReveal((s) => s.card != null);
  const promoUp = useDailyLookPromo((s) => s.visible);
  // Feed-локальные шиты (ревью 2026-08-28): TryOnSheet висит ~30-60с платной примерки и
  // доступен ТОЛЬКО у tryon_available-вещей — без паузы dwell завышался бы коррелированно с
  // классом вещи (ровно смещение, против которого писался §4.2). Фильтры и GeoPicker
  // закрывают карточку так же.
  const [tryOnUp, setTryOnUp] = useState(false);
  const [filterUp, setFilterUp] = useState(false);
  const [geoUp, setGeoUp] = useState(false);
  const signalsPaused =
    !appActive ||
    !feedFocused ||
    momentUp ||
    itemSentUp ||
    eventUp ||
    revealUp ||
    promoUp ||
    tryOnUp ||
    filterUp ||
    geoUp;
  // D-172: часы въезда плашек над лентой идут там же, где dwell: лента видна и ничто её не
  // закрывает. Часы общие с лентой Shop (`store/bannerReveal.ts`).
  useEffect(() => {
    bannerFeedFocus('darom', !signalsPaused);
    return () => bannerFeedFocus('darom', false);
  }, [signalsPaused]);

  // L26: переопрос конца колоды — таймером, пока лента на экране и приложение активно, и сразу
  // при возвращении на неё (фокус таба, выход из фона).
  useEffect(() => {
    if (!appActive || !feedFocused) return;
    repollExhausted();
    const timer = setInterval(repollExhausted, EXHAUSTED_REPOLL_MS);
    return () => clearInterval(timer);
  }, [appActive, feedFocused, repollExhausted]);

  const onSwipe = useCallback(
    (item: FeedItem, dir: 'take' | 'skip', collected: CardSignals | null) => {
      // take = «в избранное» (favorite); skip = «мимо». Both are fire-and-forget + idempotent.
      // D-60: счётчик эпизода, уедет одним client:session_end при уходе в фон. Лента — по позиции
      // в момент свайпа (аналитика v2, волна 2: `sw_free` / `sw_kids`).
      countSwipe(dir, freeDeckFeed(useFeedMode.getState().feedPosition));
      bannerSwipe(); // D-172: первый свайп заводит отсчёт до въезда плашек
      // §4.1: довесок сигналов — шлём всегда (при выключенном серверном сборе он молча
      // игнорируется). Клэмпы дублируют серверные границы: заведомо невалидное (скачок часов)
      // не должно кормить анти-фрод-эвристики §4.5 нашими же артефактами.
      // Волна C: плюс `info_opened` — открывала ли второй экран карточки до решения.
      const signals: SwipeSignals = freeSwipeSignals({
        interactionId: newInteractionId(), // дедуп ретраев на сервере
        collected,
        position: positions.current.get(item.id), // §12.1
        sessionSeq: nextFeedSessionSeq(),
      });
      // Корешок (§5): левый свайп закрывает его сразу; правый заменит содержимое, когда придёт
      // ack — до тех пор старый корешок остаётся (иначе серия правых стробит).
      const seq = ++swipeSeq.current;
      const swipeAt = Date.now();
      if (claimShowTimer.current) {
        clearTimeout(claimShowTimer.current);
        claimShowTimer.current = null;
      }
      if (dir === 'skip') closeClaim('swipe');
      // L9: решение едет через очередь ретраев — не доехало (нет сети, 429, 5xx) — повторится само
      // с тем же interaction_id, сервер дубль не запишет. Второе решение по той же вещи заменяет
      // первое в очереди.
      const call = swipeQueue.run(`free:${item.id}`, () =>
        dir === 'take' ? swipeRight(item.id, signals) : swipeLeft(item.id, signals),
      );
      call
        .then(() => {
          if (dir !== 'take') return;
          // D-89: первый УСПЕШНЫЙ правый свайп (ack сервера, не жест — оптимистичный офлайн-свайп
          // сжёг бы показ) — сердце на табе «Избранное» бьётся, пока туда не зайдут; серверный
          // флаг гасим тут же, store.markFavoriteHintSeen синхронно защёлкивает его локально,
          // так что rapid-свайпы до второго ack показ не задваивают. Баннера-объяснения больше
          // нет (BA FR-6): его роль играет корешок в состоянии «первая заявка».
          const profile = useProfile.getState();
          if (profile.loaded && !profile.favoriteHintSeen) {
            profile.markFavoriteHintSeen();
            useFavoritesSignal.getState().startHintPulse();
          }
          // Корешок: показ не раньше конца полёта карточки + 120 мс; если после этого свайпа
          // уже был другой — не для старой вещи; ack позже 4 с — пропускаем; под нуджем бота и
          // после трёх явных отказов за сессию (крестик / «Оставить» / таймаут) — не показываем
          // вовсе.
          if (seq !== swipeSeq.current || tgNudgeUpRef.current || isClaimSuppressed()) return;
          const delay = claimShowDelayMs(swipeAt, Date.now());
          if (delay == null) return;
          claimShowTimer.current = setTimeout(() => {
            claimShowTimer.current = null;
            if (seq !== swipeSeq.current || tgNudgeUpRef.current || isClaimSuppressed()) return;
            offerClaim(item);
          }, delay);
        })
        .catch((e: unknown) => {
          // §4.4: 429 — анти-DoS-потолок свайпов, не «нет связи»; врать про сеть нельзя. Решение
          // при этом не потеряно: оно в очереди и уйдёт, когда лимит отпустит (L9).
          if (e instanceof ApiClientError && e.status === 429) {
            showToast('Слишком быстро. Секунду и продолжай.');
          } else if (retryKindOf(e) === 'retry') {
            showToast('Нет связи. Отправим, как только она появится.');
          }
          // Честный отказ (вещи уже нет в ленте и т.п.) повторять незачем, и сказать о нём нечего.
        });
      // Курсор решения (волна E): после свайпа, уже стоящего в очереди, — замена хвоста, чтобы
      // сервер пересортировал его и с этим решением тоже (`replaceTail` ждёт очередь).
      decided.current.add(item.id);
      decisionsSince.current += 1;
      const list = itemsRef.current ?? [];
      const unswiped = list.length - deckIndexOf(list, decided.current);
      if (shouldReplace(decisionOn.current, decisionsSince.current, unswiped)) replaceTail();
    },
    [showToast, closeClaim, offerClaim, replaceTail],
  );

  // Undo-кнопка деки убрана (owner 2026-08-14): центр под карточкой занял диск «Отдать» из бара.
  // Откат «беру» остался естественным путём — удаление из избранного (D-90 возвращает вещь в ленту).

  // #23: from the end-of-deck «ты всё пересмотрела» → jump to the «Отдать» tab (demand→supply).
  const onGive = useCallback(() => navigation.navigate('Give'), [navigation]);
  // Грубое состояние ленты для сцены: его смена — кроссфейд (скелетон → колода и т. п.).
  const stageKey =
    items === null && loadFailed
      ? 'failed'
      : items === null
        ? 'loading'
        : profileLoaded && district === null
          ? 'geo'
          : items.length === 0
            ? 'empty'
            : 'deck';

  return (
    <Screen
      // В детском слое вордмарк САМ становится заголовком, а не приписывается к «Ленте»:
      // «Лента SWAP Kids» — это два названия одного места, и на узких экранах первое из них
      // всё равно уезжало в многоточие. Куда ты попала, при этом видно: таб внизу подписан
      // «Лента», так что слово из шапки не теряется. С `SHOP_FEED` так у всех трёх позиций:
      // имя ленты (`LayerWordmark`, D-0.27) и есть заголовок. Развилка в `lib/shopFeed.feedHeader`.
      // С живым Shop это «своп в шапке» (D-169): имена трёх лент в строке, шторка — по тапу на
      // активное имя. Без Shop лент две, и остаётся прежний заголовок с кареткой.
      title={header.title}
      bottomInset={tabBarInset}
      // Идентичность Kids (фон, вордмарк) с живым Shop переехала на магазинную SWAP Kids (D-0.11):
      // у чипа «Детское» в Даром фона нет.
      background={<KidsBackdrop active={kids && !shopLive && !leaving} from={backdropFrom} />}
      titleAccessory={
        header.accessory === 'layer' ? (
          <FeedSwitcher
            position={feedPosition}
            onPick={pickFromHeader}
            onActivePress={openLayers}
            onLeave={onLeave}
          />
        ) : header.accessory === 'kids' ? (
          <KidsWordmark />
        ) : null
      }
      onTitlePress={header.accessory === 'layer' ? undefined : openLayers}
      titlePressHint={header.accessory === 'layer' ? undefined : 'Открывает выбор ленты'}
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
      {/* Магазина нет → о новой НАТИВНОЙ сборке сказать некому: OTA до неё не долетает.
          Плашка сама молчит на iOS и когда обновляться незачем. */}
      <UpdateBanner />

      {/* D-129: «уведомления не работают» — плашка тем, у кого нет согласия ИЛИ разрешения ОС.
          Порядок в слоте зафиксирован ux-гейтом 31.08 и не случаен: обновление → уведомления →
          анонс. Устаревшая сборка отрезана от OTA, то есть ставит под угрозу вообще все будущие
          починки, включая починку этого же пуш-бага; уведомления бьют по доверию к продукту
          (не узнала про заявку на свою вещь); анонс офлайн-свопа ждать может дольше всех.
          Три плашки разом — переходное состояние ЭТОГО релиза (у старой базы разом нет
          согласия), а не постоянное: отдельного лимита под них не заводим. */}
      <PushBanner />

      {/* D-49: offline-swap announcement banner — its own Feed slot (never AppToast's band). Also
          self-syncs /events/active + enqueues the first-time overlay on Feed mount / foreground. */}
      <EventBanner />

      {/* Смена ленты — въезд справа, смена состояния внутри ленты — кроссфейд (D-169). */}
      <FeedStage feedKey={feedPosition} stateKey={stageKey} leaving={leaving}>
        {items === null && loadFailed ? (
          <EmptyState
            title="Не получилось загрузить ленту"
            body="Проверь связь и попробуй ещё раз."
            cta="Повторить"
            onCta={() => {
              setLoadFailed(false); // сброс тут, а не в load(): load зовётся из эффекта
              load();
            }}
          />
        ) : items === null ? (
          <FeedSkeleton />
        ) : profileLoaded && district === null ? (
          <EmptyState
            title="Не вижу твой город"
            body="Включи геолокацию или выбери город вручную — покажем вещи рядом."
            cta="Выбрать город"
            onCta={() => geoRef.current?.present()}
          />
        ) : items.length === 0 ? (
          otherFiltered ? (
            <EmptyState
              title="Пока пусто с такими фильтрами"
              body="В твоём районе сейчас нет подходящих вещей. Сбрось фильтры или загляни позже — вещи добавляются каждый день."
              cta="Сбросить фильтры"
              onCta={clearFilter}
            />
          ) : shopLive && kidsChip ? (
            // H7: чип «Детское» без вещей — выход прямо отсюда, а не через шторку.
            <EmptyState
              title="Детских вещей пока нет"
              body="Новые появляются каждый день. Загляни позже или вернись ко всей ленте."
              cta="Показать всю ленту"
              onCta={() => applyFilter(false, [], filterCondition, filterIncludeWorn, [])}
            />
          ) : kids ? (
            // ux-gate: mode-aware пустое состояние с ЯВНЫМ выходом из режима
            <EmptyState
              title="Детских вещей рядом пока нет"
              body="Загляни позже — или вернись в общую ленту."
              cta="Выйти из SWAP Kids"
              onCta={() => switchKids(false)}
            />
          ) : (
            <EmptyState
              title="В твоём городе пока тихо"
              body="Можешь первой добавить вещь — или выбрать другой город."
              cta="Сменить город"
              onCta={() => geoRef.current?.present()}
            />
          )
        ) : (
          <SwipeDeck
            items={items}
            onSwipe={onSwipe}
            onNeedMore={requestMore}
            tail={tail}
            onRetry={requestMore}
            onGive={onGive}
            onTgConnect={tgNudgeNeeded ? onTgConnect : undefined}
            signalsPaused={signalsPaused}
            claimStub={
              <ClaimStub
                state={claim}
                paused={signalsPaused}
                onClaim={onClaim}
                onKeep={onClaimKeep}
                onClose={onClaimClose}
                onCancel={onClaimCancel}
                onRetry={onClaim}
                onGive={onClaimGive}
                onProfile={onClaimProfile}
                onExpire={onClaimExpire}
                onHidden={onClaimHidden}
              />
            }
            onTgNudgeChange={setTgNudgeUp}
            onTryOn={(item) => tryOnRef.current?.open(item)}
            onOwnerPress={(item) => {
              // Play-P0: пилюля владелицы → её публичный профиль (там же жалоба/блокировка).
              if (item.owner_id != null) {
                track('client:tap', { target: 'profile_open' });
                rootNav.navigate('PublicProfile', { userId: item.owner_id });
              }
            }}
          />
        )}
      </FeedStage>
      {discHintUp ? (
        // Носиком в диск «Отдать», который выглядывает из бара под лентой (кадр 19 обхода).
        <HintTooltip
          text={SHOP_COPY.freeDiscHint}
          placement="above"
          maxWidth={300}
          onDismiss={() => setDiscHintUp(false)}
          style={styles.discHint}
        />
      ) : null}
      <GeoPrePrompt ref={prePromptRef} onAllowGeo={onAllowGeo} onPickManually={onPickManually} />
      <GeoPicker
        ref={geoRef}
        onVisibleChange={setGeoUp}
        onPicked={(c) => {
          setDistrict(c);
          load(); // refresh the feed for the chosen city
        }}
      />
      <KidsLayerSheet
        ref={layerRef}
        position={feedPosition}
        onPick={pickFromSheet}
        shopFeed={shopLive}
      />
      <FeedFilterSheet
        ref={filterRef}
        kids={kidsFeed}
        kidsChip={shopLive}
        kidsSizesMemory={kidsSizesMemory}
        groups={groups}
        categories={feedCategories}
        categoryIds={filterCategories}
        condition={filterCondition}
        includeWorn={filterIncludeWorn}
        wornFilterSupported={wornFilterSupported}
        sizes={filterSizes}
        sizeScales={catalog?.size_scales ?? {}}
        groupScales={groupScales}
        onApply={applyFilter}
        onVisibleChange={setFilterUp}
      />
      <TryOnSheet ref={tryOnRef} onVisibleChange={setTryOnUp} />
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
  // Полоса активных фильтров снята (владелец 22.09), как и в ленте магазинов: о включённом
  // фильтре говорит точка на иконке в шапке, снимается он в шторке.
  // Над диском «Отдать»: диск торчит из бара на ~24 pt, плашка встаёт чуть выше его макушки.
  discHint: { left: 0, right: 0, bottom: 34, alignItems: 'center' },
});
