import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import type { BottomTabNavigationProp } from '@react-navigation/bottom-tabs';
import { useIsFocused, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as Location from 'expo-location';
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { AppState, Pressable, StyleSheet, Text, View } from 'react-native';

import { getCategories } from '../../api/categories';
import { requestItem, withdrawDeal } from '../../api/deals';
import { getFeed } from '../../api/items';
import { swipeLeft, swipeRight } from '../../api/swipes';
import type { SwipeSignals } from '../../api/swipes';
import { updateLocation } from '../../api/users';
import { ClaimStub } from '../../components/feed/ClaimStub';
import { FeedFilterSheet } from '../../components/feed/FeedFilterSheet';
import type { FeedFilterHandle } from '../../components/feed/FeedFilterSheet';
import { FeedSkeleton } from '../../components/feed/FeedSkeleton';
import { KidsLayerSheet } from '../../components/feed/KidsLayerSheet';
import { LayerWordmark } from '../../components/feed/LayerWordmark';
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
  clampSignal,
  DWELL_MS_MAX,
  newInteractionId,
  nextFeedSessionSeq,
  PHOTO_VIEWS_MAX,
  POSITION_MAX,
  recordPagePositions,
  SESSION_SEQ_MAX,
} from '../../lib/feedSignals';
import { haptics } from '../../lib/haptics';
import { conditionLabel } from '../../lib/itemText';
import { askPushPrimer } from '../../lib/pushPrimer';
import { feedHeader, SHOP_FEED } from '../../lib/shopFeed';
import type { FeedPosition } from '../../lib/shopFeed';
import { SHOP_COPY } from '../../lib/shopScreen';
import { connectTelegram, enableTelegramNotifications } from '../../lib/telegram';
import { countSwipe, track } from '../../lib/telemetry';
import { WARDROBE_ENABLED } from '../../lib/wardrobe';
import { wornFilterState } from '../../lib/wornFilter';
import type { RootStackParamList, TabParamList } from '../../navigation/types';
import { useFavoritesSignal } from '../../store/favorites';
import { useFeedSignal } from '../../store/feed';
import { useFeedMode } from '../../store/feedMode';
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
import { color, font, radius, space } from '../../theme';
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
 * `ShopFeedScreen`, Даром — прежняя лента ниже. Один хук до развилки, порядок хуков постоянен. */
export function FeedScreen() {
  const feedPosition = useFeedMode((s) => s.feedPosition);
  if (ShopFeedScreen != null && feedPosition !== 'free') return <ShopFeedScreen />;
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
  const tgNudgeNeeded = tgLinked === false || (tgLinked === true && !tgNotify);
  // D-42 feed filters (single-select). A filter change reloads via `load` (which resets the
  // cursor) — reusing the exact reset path district-change uses (BA FR-2, mandatory).
  const [catalog, setCatalog] = useState<CategoryCatalog | null>(null);
  const [filterGroup, setFilterGroup] = useState<string | null>(null);
  const [filterCondition, setFilterCondition] = useState<ItemCondition | null>(null);
  const [filterIncludeWorn, setFilterIncludeWorn] = useState(false); // §4: «вещи с историей»
  const [filterSizes, setFilterSizes] = useState<string[]>([]); // D-52: multi-select size filter
  // «Вещи с историей» — фильтр только пока сервер его слушает: в колоде (feed-deck-spec §4)
  // `include_worn` игнорируется, тумблера в шторке нет, и числиться активным ему тоже нельзя —
  // иначе получится призрак: точка на кнопке и полоска «с историей», которую нечем снять.
  // Правило общее со шторкой, в `lib/wornFilter`.
  const wornFilterSupported = useProfile((s) => s.wornFilterSupported);
  const wornFilter = wornFilterState({
    includeWorn: filterIncludeWorn,
    supported: wornFilterSupported,
  });
  const filtered =
    filterGroup != null || filterCondition != null || wornFilter.active || filterSizes.length > 0;
  // SWAP Kids (ux-gate): РЕЖИМ ленты, не фильтр. В Kids вся лента детская; в общем режиме
  // группа «Детское» уходит из фильтра (вместо неё — мост в режим внутри шторки).
  // Таб-бар лежит поверх экрана; на ленте карточка обязана кончаться над ним.
  const tabBarInset = useTabBarInset();
  const kids = useFeedMode((s) => s.kids);
  const setKids = useFeedMode((s) => s.setKids);
  // D-0.26: позиция ленты (`main` только с `SHOP_FEED`); `kids` — производное от неё.
  const feedPosition = useFeedMode((s) => s.feedPosition);
  const setFeedPosition = useFeedMode((s) => s.setFeedPosition);
  const switchPosition = useCallback(
    (next: FeedPosition) => {
      const prev = useFeedMode.getState();
      if (next === prev.feedPosition) return;
      setItems(null); // тот же reset-путь, что applyFilter: скелетон → load() по смене deps
      setFilterGroup(null); // фильтры режимов несовместимы (размеры взрослые ≠ рост) — чистый лист
      setFilterCondition(null);
      if (wornFilterSupported) setFilterIncludeWorn(false); // спрятанный тумблер не трогаем
      setFilterSizes([]);
      setFeedPosition(next);
      // D-58: метрика ux-гейта — только когда Kids реально включился или выключился.
      const kidsNext = next === 'kids';
      if (kidsNext !== prev.kids) track('client:kids_mode_toggled', { on: kidsNext });
    },
    [setFeedPosition, wornFilterSupported],
  );
  const switchKids = useCallback(
    (next: boolean) => switchPosition(next ? 'kids' : 'free'),
    [switchPosition],
  );
  // TODO(shop-feed, спек §1.5 / §2.3): данные для `main` (колода `/shop/feed`) в этой фазе не
  // подключены — под именем SWAP Shop пока едет та же лента, что в Даром. Флаг выключен.
  const header = feedHeader(feedPosition);
  const groups = useMemo(() => (catalog?.groups ?? []).filter((g) => g.key !== 'KIDS'), [catalog]);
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

  const load = useCallback(() => {
    const seq = ++loadSeq.current;
    loadingMore.current = false;
    exhausted.current = false;
    cursor.current = undefined;
    getFeed({
      group: kids ? 'KIDS' : filterGroup, // Kids-режим = вся лента детская
      condition: filterCondition,
      includeWorn: filterIncludeWorn,
      sizes: filterSizes,
    })
      .then((first) => {
        if (seq !== loadSeq.current) return; // a newer load superseded this one
        exhausted.current = first.length === 0;
        cursor.current = first.at(-1)?.id;
        positions.current = new Map();
        recordPagePositions(positions.current, first);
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
  }, [kids, filterGroup, filterCondition, filterIncludeWorn, filterSizes]);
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
    if (!SHOP_FEED || !profileLoaded || hintFreeDiscSeen || items == null || !feedFocused) return;
    const show = setTimeout(() => setDiscHintUp(true), 600);
    return () => clearTimeout(show);
  }, [profileLoaded, hintFreeDiscSeen, items, feedFocused]);
  useEffect(() => {
    if (!discHintUp) return;
    markHintSeen('free_disc');
    const hide = setTimeout(() => setDiscHintUp(false), 8000);
    return () => clearTimeout(hide);
  }, [discHintUp, markHintSeen]);

  const applyFilter = useCallback(
    (
      kidsNext: boolean,
      g: string | null,
      cond: ItemCondition | null,
      worn: boolean,
      sizes: string[],
    ) => {
      setItems(null); // skeleton while the refiltered page loads (event handler → not an effect)
      if (kidsNext !== useFeedMode.getState().kids) {
        track('client:kids_mode_toggled', { on: kidsNext }); // D-58 — только реальная смена режима
      }
      setKids(kidsNext); // режим приходит из шторки вместе с фильтрами (owner)
      setFilterGroup(g);
      setFilterCondition(cond);
      setFilterIncludeWorn(worn);
      setFilterSizes(sizes); // `load` re-runs via its deps → cursor reset inside
    },
    [setKids],
  );
  const clearFilter = useCallback(() => {
    setItems(null);
    setFilterGroup(null);
    setFilterCondition(null);
    // Пока тумблер спрятан, «Сбросить фильтры» его не гасит: человек его не видит и снять не
    // просил, а откат серверного флага обязан вернуть ему прежний выбор, а не пустоту.
    if (wornFilterSupported) setFilterIncludeWorn(false);
    setFilterSizes([]);
  }, [wornFilterSupported]);
  // Kids: слайдерные диапазоны показываем по-человечески («рост 80–116 см · обувь 22–27»),
  // а не сырым счётчиком кодов («размер · 15» — owner-баг: два фильтра выглядели одним).
  const kidsSizeSummary = useMemo(() => {
    if (!kids || filterSizes.length === 0 || catalog == null) return null;
    const parts: string[] = [];
    for (const [scale, title] of [
      ['KIDS_HEIGHT', 'рост'],
      ['KIDS_SHOE', 'обувь'],
    ] as const) {
      const opts = catalog.size_scales[scale] ?? [];
      const idxs = opts
        .map((o, i) => (filterSizes.includes(o.code) ? i : -1))
        .filter((i) => i >= 0);
      if (idxs.length === 0) continue;
      const strip = (l: string): string => l.replace(' см', '');
      const lo = strip(opts[Math.min(...idxs)]!.label);
      const hi = strip(opts[Math.max(...idxs)]!.label);
      const range = lo === hi ? lo : `${lo}–${hi}`;
      parts.push(`${title} ${range}${scale === 'KIDS_HEIGHT' ? ' см' : ''}`);
    }
    return parts.length > 0 ? parts.join(' · ') : null;
  }, [kids, filterSizes, catalog]);
  const filterSummary = [
    filterGroup != null ? groups.find((g) => g.key === filterGroup)?.name : null,
    filterCondition != null ? conditionLabel[filterCondition] : null,
    wornFilter.active ? 'с историей' : null,
    filterSizes.length > 0 ? (kidsSizeSummary ?? `размер · ${filterSizes.length}`) : null,
  ]
    .filter(Boolean)
    .join(' · ');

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

  const loadMore = useCallback(() => {
    if (loadingMore.current || exhausted.current) return;
    loadingMore.current = true;
    const seq = loadSeq.current; // QS-M16: pin the generation; a filter change/reload invalidates it
    getFeed({
      cursor: cursor.current,
      group: kids ? 'KIDS' : filterGroup,
      condition: filterCondition,
      includeWorn: filterIncludeWorn,
      sizes: filterSizes,
    })
      .then((more) => {
        if (seq !== loadSeq.current) return; // a newer load ran → this page belongs to a stale filter
        exhausted.current = more.length === 0;
        if (more.length > 0) {
          cursor.current = more.at(-1)?.id;
          recordPagePositions(positions.current, more); // §12.1: индексы НОВОЙ страницы, с нуля
          setItems((cur) => [...(cur ?? []), ...more]);
        }
      })
      .catch(() => undefined)
      .finally(() => {
        if (seq === loadSeq.current) loadingMore.current = false;
      });
  }, [kids, filterGroup, filterCondition, filterIncludeWorn, filterSizes]);

  // ── Корешок «Хочу забрать» (спека: docs/architecture/claim-prompt-spec.md, логика: lib/claimStub) ──
  // Владелец стейта — здесь: ack свайпа, requestItem/withdrawDeal/повторный swipeRight, тосты и
  // телеметрия. Дека только рендерит элемент в cardArea и ставит dwell на паузу.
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

  const onSwipe = useCallback(
    (item: FeedItem, dir: 'take' | 'skip', collected: CardSignals | null) => {
      // take = «в избранное» (favorite); skip = «мимо». Both are fire-and-forget + idempotent.
      countSwipe(dir); // D-60: счётчик эпизода, уедет одним client:session_end при уходе в фон
      // §4.1: довесок сигналов — шлём всегда (при выключенном серверном сборе он молча
      // игнорируется). Клэмпы дублируют серверные границы: заведомо невалидное (скачок часов)
      // не должно кормить анти-фрод-эвристики §4.5 нашими же артефактами.
      const signals: SwipeSignals = {
        interaction_id: newInteractionId(), // дедуп ретраев на сервере
        dwell_ms: collected ? clampSignal(collected.dwellMs, DWELL_MS_MAX) : null,
        photo_views: collected ? clampSignal(collected.photoViews, PHOTO_VIEWS_MAX) : null,
        zoomed: collected?.zoomed ?? null,
        position: clampSignal(positions.current.get(item.id) ?? NaN, POSITION_MAX), // §12.1
        session_seq: clampSignal(nextFeedSessionSeq(), SESSION_SEQ_MAX),
      };
      // Корешок (§5): левый свайп закрывает его сразу; правый заменит содержимое, когда придёт
      // ack — до тех пор старый корешок остаётся (иначе серия правых стробит).
      const seq = ++swipeSeq.current;
      const swipeAt = Date.now();
      if (claimShowTimer.current) {
        clearTimeout(claimShowTimer.current);
        claimShowTimer.current = null;
      }
      if (dir === 'skip') closeClaim('swipe');
      const call = dir === 'take' ? swipeRight(item.id, signals) : swipeLeft(item.id, signals);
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
          // §4.4: 429 — анти-DoS-потолок свайпов, не «нет связи»; врать про сеть нельзя.
          if (e instanceof ApiClientError && e.status === 429) {
            showToast('Слишком быстро. Секунду — и продолжай.');
          } else {
            showToast('Нет связи. Попробуй ещё раз.');
          }
        });
    },
    [showToast, closeClaim, offerClaim],
  );

  // Undo-кнопка деки убрана (owner 2026-08-14): центр под карточкой занял диск «Отдать» из бара.
  // Откат «беру» остался естественным путём — удаление из избранного (D-90 возвращает вещь в ленту).

  // #23: from the end-of-deck «ты всё пересмотрела» → jump to the «Отдать» tab (demand→supply).
  const onGive = useCallback(() => navigation.navigate('Give'), [navigation]);

  return (
    <Screen
      // В детском слое вордмарк САМ становится заголовком, а не приписывается к «Ленте»:
      // «Лента SWAP Kids» — это два названия одного места, и на узких экранах первое из них
      // всё равно уезжало в многоточие. Куда ты попала, при этом видно: таб внизу подписан
      // «Лента», так что слово из шапки не теряется. С `SHOP_FEED` так у всех трёх позиций:
      // имя ленты (`LayerWordmark`, D-0.27) и есть заголовок. Развилка в `lib/shopFeed.feedHeader`.
      title={header.title}
      bottomInset={tabBarInset}
      background={<KidsBackdrop active={kids} />}
      titleAccessory={
        header.accessory === 'layer' ? (
          <LayerWordmark position={feedPosition} />
        ) : header.accessory === 'kids' ? (
          <KidsWordmark />
        ) : null
      }
      onTitlePress={() => {
        track('client:tap', { target: 'kids_layer_open' });
        layerRef.current?.present();
      }}
      titlePressHint="Открывает выбор ленты"
      headerRight={
        <Pressable
          onPress={() => {
            track('client:tap', { target: 'filter_open' });
            filterRef.current?.open();
          }}
          hitSlop={10}
          style={styles.trigger}
          accessibilityRole="button"
          accessibilityLabel="Фильтры"
        >
          <Ionicons name="options-outline" size={22} color={color.ink} />
          {filtered ? <View style={styles.triggerDot} /> : null}
        </Pressable>
      }
    >
      {/* Active-filter strip — only when filtered. Tap ✕ (whole strip) resets to the full feed. */}
      {filtered ? (
        <Pressable style={styles.activeStrip} onPress={clearFilter} accessibilityRole="button">
          <Text style={styles.activeText} numberOfLines={1}>
            {filterSummary}
          </Text>
          <View style={styles.activeClear}>
            <Ionicons name="close" size={14} color={color.accentDeep} />
          </View>
        </Pressable>
      ) : null}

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
        filtered ? (
          <EmptyState
            title="Пока пусто с такими фильтрами"
            body="В твоём районе сейчас нет подходящих вещей. Сбрось фильтры или загляни позже — вещи добавляются каждый день."
            cta="Сбросить фильтры"
            onCta={clearFilter}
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
          onNeedMore={loadMore}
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
          claimStubUp={claim.phase !== 'idle'}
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
      <KidsLayerSheet ref={layerRef} position={feedPosition} onPick={switchPosition} />
      <FeedFilterSheet
        ref={filterRef}
        kids={kids}
        groups={groups}
        groupKey={filterGroup}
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
  trigger: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center' },
  triggerDot: {
    position: 'absolute',
    top: 7,
    right: 7,
    width: 9,
    height: 9,
    borderRadius: 5,
    backgroundColor: color.accent,
    borderWidth: 1.5,
    borderColor: color.bg,
  },
  activeStrip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    alignSelf: 'flex-start',
    marginHorizontal: space.gutter,
    marginBottom: 8,
    paddingVertical: 6,
    paddingLeft: 12,
    paddingRight: 8,
    borderRadius: radius.pill,
    backgroundColor: color.accentTint,
  },
  activeText: { fontFamily: font.semibold, fontSize: 13, color: color.accentDeep, maxWidth: 260 },
  activeClear: { alignItems: 'center', justifyContent: 'center' },
  // Над диском «Отдать»: диск торчит из бара на ~24 pt, плашка встаёт чуть выше его макушки.
  discHint: { left: 0, right: 0, bottom: 34, alignItems: 'center' },
});
