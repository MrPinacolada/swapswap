import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import type { BottomTabNavigationProp } from '@react-navigation/bottom-tabs';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as Location from 'expo-location';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AppState, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { getCategories } from '../../api/categories';
import { removeFavorite } from '../../api/favorites';
import { getFeed } from '../../api/items';
import { reclaimMissed, swipeLeft, swipeRight } from '../../api/swipes';
import { updateLocation } from '../../api/users';
import { FeedFilterSheet } from '../../components/feed/FeedFilterSheet';
import type { FeedFilterHandle } from '../../components/feed/FeedFilterSheet';
import { FeedSkeleton } from '../../components/feed/FeedSkeleton';
import { EventBanner } from '../../components/events/EventBanner';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { GeoPrePrompt } from '../../components/feed/GeoPrePrompt';
import { SwipeDeck } from '../../components/feed/SwipeDeck';
import { UpdateBanner } from '../../components/ui/UpdateBanner';
import { TryOnSheet } from '../../components/feed/TryOnSheet';
import type { TryOnSheetHandle } from '../../components/feed/TryOnSheet';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { conditionLabel } from '../../lib/itemText';
import { connectTelegram, enableTelegramNotifications } from '../../lib/telegram';
import { countSwipe, track } from '../../lib/telemetry';
import type { RootStackParamList, TabParamList } from '../../navigation/types';
import { useFeedSignal } from '../../store/feed';
import { useFeedMode } from '../../store/feedMode';
import { useProfile } from '../../store/profile';
import { useCredits } from '../../store/credits';
import { useTelegram } from '../../store/telegram';
import { useToast } from '../../store/toast';
import { color, dur, easeOut, font, radius, space } from '../../theme';
import type { CategoryCatalog } from '../../types/category';
import type { FeedItem, ItemCondition } from '../../types/item';

// Soft-ask the geo rationale once per app session before the OS dialog. Module-scoped so it
// survives FeedScreen remounts (tab switches) but resets on a cold start. Persisted-once
// (across launches) waits on a storage layer — not a dependency yet (best-effort, D-03).
let geoPrePromptShown = false;

// «SWAP Kids» рядом с «Рядом» (owner: не чип, а текст размером заголовка, каждая буква — свой
// цвет ИЗ фонового паттерна; палитра сэмплирована с ассета PIL'ом).
// Пер-буквенная раскраска (owner-тюнинг): горчичный только на S и i, в WAP не использовать
// (сливается). Тона — палитра фона, but углублённые (owner: пастель «блеклая» для текста):
// тот же хью, больше насыщенности, меньше светлоты.
const KIDS_LETTERS: [string, string | null][] = [
  ['S', '#C7901B'], // горчичный
  ['W', '#F4707E'], // лосось
  ['A', '#3FAEB0'], // мята
  ['P', '#6F6E6C'], // серый
  [' ', null],
  ['K', '#F4707E'],
  ['i', '#C7901B'], // горчичный
  ['d', '#3FAEB0'],
  ['s', '#6F6E6C'],
];

function KidsWordmark() {
  return (
    <Text style={styles.kidsWordmark} numberOfLines={1}>
      {KIDS_LETTERS.map(([ch, c], i) => (
        <Text key={i} style={c ? { color: c } : undefined}>
          {ch}
        </Text>
      ))}
    </Text>
  );
}

// SWAP Kids: owner-ассет фона детской ленты (Rainbow_Space_Pattern_01 — бесшовный тайл,
// ужат до 1600px и объявлен @2x → тайл 800pt). Живёт ПОД шапкой и контентом
// (Screen.background), появляется/уходит плавным фейдом. resizeMode="repeat" — бесшовная
// укладка без масштабирования.
const KIDS_BG = require('../../assets/kids-bg.jpg');
const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);

export function FeedScreen() {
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
  const filtered =
    filterGroup != null || filterCondition != null || filterIncludeWorn || filterSizes.length > 0;
  // SWAP Kids (ux-gate): РЕЖИМ ленты, не фильтр. В Kids вся лента детская; в общем режиме
  // группа «Детское» уходит из фильтра (вместо неё — мост в режим внутри шторки).
  const kids = useFeedMode((s) => s.kids);
  const setKids = useFeedMode((s) => s.setKids);
  const switchKids = useCallback(
    (next: boolean) => {
      if (next === useFeedMode.getState().kids) return;
      setItems(null); // тот же reset-путь, что applyFilter: скелетон → load() по смене deps
      setFilterGroup(null); // фильтры режимов несовместимы (размеры взрослые ≠ рост) — чистый лист
      setFilterCondition(null);
      setFilterIncludeWorn(false);
      setFilterSizes([]);
      setKids(next);
      track('client:kids_mode_toggled', { on: next }); // D-58: метрика ux-гейта
    },
    [setKids],
  );
  const groups = useMemo(
    () => (catalog?.groups ?? []).filter((g) => g.key !== 'KIDS'),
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
  // QS-M16 (B-65): a generation counter so a stale in-flight fetch (e.g. a loadMore from the previous
  // filter, or a racing reload) can't append/overwrite the cursor after a newer load started. Every
  // load() bumps it; each fetch captures the value at kick-off and discards its result if it changed.
  const loadSeq = useRef(0);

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
        setItems(first);
      })
      .catch(() => {
        if (seq === loadSeq.current) setItems([]);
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
  useEffect(() => {
    getCategories()
      .then(setCatalog)
      .catch(() => undefined);
  }, []);
  // D-60: «открыл ленту» на клиенте (дополняет серверный feed_loaded: фиксирует и показ из памяти
  // без сетевого фетча — таб-переключение обратно на ленту).
  useEffect(() => track('client:feed_opened'), []);

  const applyFilter = useCallback(
    (kidsNext: boolean, g: string | null, cond: ItemCondition | null, worn: boolean, sizes: string[]) => {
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
    setFilterIncludeWorn(false);
    setFilterSizes([]);
  }, []);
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
      const idxs = opts.map((o, i) => (filterSizes.includes(o.code) ? i : -1)).filter((i) => i >= 0);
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
    filterIncludeWorn ? 'с историей' : null,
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
          setItems((cur) => [...(cur ?? []), ...more]);
        }
      })
      .catch(() => undefined)
      .finally(() => {
        if (seq === loadSeq.current) loadingMore.current = false;
      });
  }, [kids, filterGroup, filterCondition, filterIncludeWorn, filterSizes]);

  const onSwipe = useCallback(
    (item: FeedItem, dir: 'take' | 'skip') => {
      // take = «в избранное» (favorite); skip = «мимо». Both are fire-and-forget + idempotent.
      countSwipe(dir); // D-60: счётчик эпизода, уедет одним client:session_end при уходе в фон
      const call = dir === 'take' ? swipeRight(item.id) : swipeLeft(item.id);
      call.catch(() => showToast('Нет связи. Попробуй ещё раз.'));
    },
    [showToast],
  );

  // Undo (ux gate R-6): reverse the last swipe's server effect. take → un-favorite; skip →
  // reclaim from the missed window. Best-effort: the card already returned client-side.
  const onUndo = useCallback((item: FeedItem, dir: 'take' | 'skip') => {
    track('client:undo');
    const call = dir === 'take' ? removeFavorite(item.id) : reclaimMissed(item.id);
    call.catch(() => undefined);
  }, []);

  // #23: from the end-of-deck «ты всё пересмотрела» → jump to the «Отдать» tab (demand→supply).
  const onGive = useCallback(() => navigation.navigate('Give'), [navigation]);

  // Плавный переход фона Kids-режима (owner): картинка всегда в дереве, opacity анимируется.
  const kidsBgOpacity = useSharedValue(kids ? 1 : 0);
  useEffect(() => {
    kidsBgOpacity.value = withTiming(kids ? 1 : 0, {
      duration: dur.d3,
      easing: EASE,
      reduceMotion: ReduceMotion.System,
    });
  }, [kids, kidsBgOpacity]);
  const kidsBgStyle = useAnimatedStyle(() => ({ opacity: kidsBgOpacity.value }));

  return (
    <Screen
      title="Лента"
      background={
        <Animated.Image source={KIDS_BG} resizeMode="repeat" style={[styles.kidsBg, kidsBgStyle]} />
      }
      titleAccessory={kids ? <KidsWordmark /> : null}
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

      {/* D-49: offline-swap announcement banner — its own Feed slot (never AppToast's band). Also
          self-syncs /events/active + enqueues the first-time overlay on Feed mount / foreground. */}
      <EventBanner />

      {items === null ? (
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
          onUndo={onUndo}
          onNeedMore={loadMore}
          onGive={onGive}
          onTgConnect={tgNudgeNeeded ? onTgConnect : undefined}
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
      <GeoPrePrompt ref={prePromptRef} onAllowGeo={onAllowGeo} onPickManually={onPickManually} />
      <GeoPicker
        ref={geoRef}
        onPicked={(c) => {
          setDistrict(c);
          load(); // refresh the feed for the chosen city
        }}
      />
      <FeedFilterSheet
        ref={filterRef}
        kids={kids}
        groups={groups}
        groupKey={filterGroup}
        condition={filterCondition}
        includeWorn={filterIncludeWorn}
        sizes={filterSizes}
        sizeScales={catalog?.size_scales ?? {}}
        groupScales={groupScales}
        onApply={applyFilter}
      />
      <TryOnSheet ref={tryOnRef} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  kidsBg: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    width: undefined,
    height: undefined,
    pointerEvents: 'none',
  },
  // Как заголовок «Рядом» (type.screen), цвета букв задаются пер-спаном в KidsWordmark.
  kidsWordmark: { fontFamily: font.display, fontSize: 21, lineHeight: 26, letterSpacing: -0.6 },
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
});
