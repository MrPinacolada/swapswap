/**
 * Шкаф 2.0 (`11-wave2-spec.md` шаг 2; холст `WardrobeFirst` 7б, `WardrobeFew` 11б, `Wardrobe` 11,
 * `WardrobeShop` 11о). Сервер решает ступень и блоки (`GET /wardrobe/home`), экран рисует:
 *
 * - шапка «Шкаф» и подпись по числам (вещей — только свои);
 * - 0 своих: розовая плита «Теперь одну свою вещь», места вещей образа входа («Сними свой свитер»);
 * - полка образов: «Собрать свой образ», копии «Нравится» и собранные ею; «Все N ›» с трёх;
 * - 1–2 свои: лесенка «Ещё одна вещь, и образ будет весь твой»;
 * - 3+ своих: строка «К пальто не хватает сумки» → лента с опорой (13к);
 * - «Мои N · Из магазинов M»: свои вещи пэкшотами или сохранённое магазинов с ценой и
 *   «Дешевле на N ₽», раскупленное — свёрнутой строкой внизу.
 *
 * «+ Вещь» в баре приходит параметром `addSeq` (как у 1.x) и открывает ту же шторку добавления.
 */
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useIsFocused, useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
  type ListRenderItem,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getFavoriteEntries } from '../../api/favorites';
import { getLooksPage, getOwnWardrobePage, getWardrobeHome } from '../../api/wardrobe';
import { Img } from '../../components/ui/Img';
import { Skeleton } from '../../components/ui/Skeleton';
import {
  AddWardrobeSheet,
  type AddWardrobeHandle,
  type BatchStub,
} from '../../components/wardrobe/AddWardrobeSheet';
import { priceDropLabel } from '../../lib/favoriteEntries';
import { haptics } from '../../lib/haptics';
import { cardPhotoFit } from '../../lib/glassBand';
import { priceLabel, productPicture, wardrobePictureIndex } from '../../lib/shopCard';
import { openPaywall } from '../../lib/paywall';
import { track } from '../../lib/telemetry';
import { bucketOf, collapseToBucket, type WardrobeBucket, type WardrobePickerBucket } from '../../lib/wardrobe';
import {
  headerLine,
  isPackshotPending,
  ownChips,
  shopChips,
  twoLineLabel,
  type ShopGroup,
} from '../../lib/wardrobe2';
import { askItemParams } from '../../lib/stylist';
import type { RootStackParamList, TabParamList } from '../../navigation/types';
import { useAccess } from '../../store/access';
import { color, font } from '../../theme';
import type { FavoriteProduct } from '../../types/favorite';
import type { Look, WardrobeHome, WardrobeItem } from '../../types/wardrobe';
import { ItemCard2Sheet, type ItemCard2Handle } from './ItemCard2Sheet';
import { ComposeTile, LookShelfCard } from './LookShelfCard';

const PAD = 24;
const GAP = 8;
const SHELF_LIMIT = 12;
const OWN_PAGE = 60;
const PACKSHOT_POLL_MS = 4000;
const OWN_TILE_H = 136;
const PRODUCT_IMG_H = 140;

type Half = 'mine' | 'shop';
type Cell =
  | { kind: 'own'; item: WardrobeItem }
  | { kind: 'stub'; stub: BatchStub }
  | { kind: 'shoot' }
  | { kind: 'slot'; label: string; uri: string | null; bucket: WardrobePickerBucket | null; key: string }
  | { kind: 'product'; product: FavoriteProduct }
  | { kind: 'skeleton'; shape: 'own' | 'product'; key: string };

/** Сколько плиток рисует скелетон: столько помещается на экране, а не сколько вещей у человека. */
const SKELETON_TILES = 6;
const skeletonCells = (shape: 'own' | 'product'): Cell[] =>
  Array.from({ length: SKELETON_TILES }, (_, i) => ({ kind: 'skeleton', shape, key: `${shape}${i}` }));

function pickerBucket(group: string | null | undefined): WardrobePickerBucket | null {
  const b = collapseToBucket(group);
  return b && b !== 'OTHER' ? b : null;
}

/** Плитка вместо сырого снимка, пока делается пэкшот (владелец 29.10, 04.11). */
function PackingTile() {
  return (
    <View style={styles.packing} accessible accessibilityRole="progressbar" accessibilityLabel="Готовлю фото вещи">
      <ActivityIndicator color={color.primaryDeep} />
      <Text style={styles.packingText}>Готовлю фото</Text>
    </View>
  );
}

/** Своя вещь миниатюрой в строке: подпись там не помещается, остаётся только индикатор. */
function OwnThumb({ item }: { item: WardrobeItem }) {
  if (isPackshotPending(item)) {
    return (
      <View style={styles.packing} accessible accessibilityRole="progressbar" accessibilityLabel="Готовлю фото вещи">
        <ActivityIndicator size="small" color={color.primaryDeep} />
      </View>
    );
  }
  return <Img uri={item.photo} style={styles.fill} contentFit="contain" />;
}

export function Wardrobe2Screen() {
  const insets = useSafeAreaInsets();
  const { width: winW } = useWindowDimensions();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const route = useRoute<RouteProp<TabParamList, 'Wardrobe'>>();
  const addRef = useRef<AddWardrobeHandle>(null);
  const detailRef = useRef<ItemCard2Handle>(null);

  const [home, setHome] = useState<WardrobeHome | null>(null);
  const [looks, setLooks] = useState<Look[]>([]);
  const [own, setOwn] = useState<WardrobeItem[]>([]);
  const [ownCursor, setOwnCursor] = useState<string | null>(null);
  const [saved, setSaved] = useState<FavoriteProduct[]>([]);
  const [stubs, setStubs] = useState<BatchStub[]>([]);
  const [failed, setFailed] = useState(false);
  // Ноль — только если его отдал сервер (владелец 05.11): пока ответа нет, рисуем скелетоны, а не
  // «своих вещей пока нет». Свой флаг у каждой части: на плохой связи они приходят по отдельности.
  const [looksLoaded, setLooksLoaded] = useState(false);
  const [ownLoaded, setOwnLoaded] = useState(false);
  const [savedLoaded, setSavedLoaded] = useState(false);
  const [half, setHalf] = useState<Half>('mine');
  const [ownChip, setOwnChip] = useState<'ALL' | WardrobeBucket>('ALL');
  const [shopChip, setShopChip] = useState<'ALL' | ShopGroup>('ALL');
  const [soldOpen, setSoldOpen] = useState(false);
  const loadingMore = useRef(false);
  const openedOnce = useRef(false);
  // «Сейчас» для меток полки («Сегодня») — на момент загрузки, а не на каждый рендер.
  const [now, setNow] = useState(() => new Date());

  const [refreshing, setRefreshing] = useState(false);
  const load = useCallback(async () => {
    void useAccess.getState().refresh(); // `wardrobe_full`: вещь могли удалить или добавить
    setFailed(false);
    const [h, ls, page, fav] = await Promise.allSettled([
      getWardrobeHome(),
      getLooksPage({ limit: SHELF_LIMIT }),
      getOwnWardrobePage({ limit: OWN_PAGE }),
      getFavoriteEntries(),
    ]);
    setNow(new Date());
    if (h.status === 'fulfilled') setHome(h.value);
    if (ls.status === 'fulfilled') {
      setLooks(ls.value);
      setLooksLoaded(true);
    }
    if (page.status === 'fulfilled') {
      setOwn(page.value.items);
      setOwnCursor(page.value.next_cursor ?? null);
      setOwnLoaded(true);
    }
    if (fav.status === 'fulfilled') {
      setSaved(fav.value.flatMap((e) => (e.kind === 'product' && e.product ? [e.product] : [])));
      setSavedLoaded(true);
    }
    setFailed(
      h.status === 'rejected' || ls.status === 'rejected' || page.status === 'rejected' || fav.status === 'rejected',
    );
    if (h.status === 'fulfilled' && !openedOnce.current) {
      openedOnce.current = true;
      track('client:wardrobe_open', {
        stage: h.value.stage,
        own: Math.min(h.value.own_count, 1000),
        shop: Math.min(h.value.shop_count, 1000),
      });
      if (h.value.missing) track('client:wardrobe_missing_shown', {});
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      openedOnce.current = false;
      void load();
    }, [load]),
  );

  // Пэкшот ещё делается: переспрашиваем, пока экран на виду. Зависнуть опрос не может: воркер сам
  // переводит застрявшие PENDING в FAILED. Только статус и фото у уже показанных вещей, подгруженные
  // страницы списка не трогаем. Плашка «лесенки» живёт в `/wardrobe/home`, поэтому и его.
  const focused = useIsFocused();
  const [pollTick, setPollTick] = useState(0);
  const anyPacking =
    own.some(isPackshotPending) ||
    (home?.ladder?.items.some(isPackshotPending) ?? false) ||
    (home?.missing != null && isPackshotPending(home.missing.anchor));
  useEffect(() => {
    if (!focused || !anyPacking) return;
    const t = setTimeout(() => {
      void Promise.allSettled([getWardrobeHome(), getOwnWardrobePage({ limit: OWN_PAGE })]).then(([h, page]) => {
        if (h.status === 'fulfilled') setHome(h.value);
        if (page.status === 'fulfilled') {
          const fresh = new Map(page.value.items.map((it) => [it.id, it]));
          setOwn((prev) => prev.map((it) => fresh.get(it.id) ?? it));
        }
        setPollTick((n) => n + 1);
      });
    }, PACKSHOT_POLL_MS);
    return () => clearTimeout(t);
  }, [focused, anyPacking, pollTick]);

  // «+ Вещь» в баре — параметр роута (`TabNavigator2.navigateAdd`), как у 1.x.
  const addSeq = route.params?.addSeq;
  const addPhoto = route.params?.addPhoto;
  const handledSeq = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (addSeq == null || addSeq === handledSeq.current) return;
    handledSeq.current = addSeq;
    addRef.current?.open(addPhoto ? { photo: addPhoto } : undefined);
  }, [addSeq, addPhoto]);

  const loadMoreOwn = useCallback(() => {
    if (!ownCursor || loadingMore.current || half !== 'mine') return;
    loadingMore.current = true;
    getOwnWardrobePage({ limit: OWN_PAGE, cursor: ownCursor })
      .then((p) => {
        setOwn((prev) => [...prev, ...p.items.filter((it) => !prev.some((x) => x.id === it.id))]);
        setOwnCursor(p.next_cursor ?? null);
      })
      .catch(() => undefined)
      .finally(() => {
        loadingMore.current = false;
      });
  }, [ownCursor, half]);

  const stage = home?.stage ?? 'empty';
  const mineReady = home != null && ownLoaded;
  // Первый заход без ответа: вместо нулей плитки-заглушки или, если запрос упал, кнопка повтора.
  const firstFailed = failed && !(mineReady && looksLoaded);
  const tileW = Math.floor((winW - PAD * 2 - GAP * 2) / 3);

  const openShoot = useCallback((bucket?: WardrobePickerBucket | null) => {
    haptics.tick();
    addRef.current?.open(bucket ?? undefined);
  }, []);
  const openCompose = useCallback(() => {
    haptics.tick();
    track('client:wardrobe_compose_start', { from: 'shelf' });
    nav.navigate('LookComposer', {});
  }, [nav]);
  const openLook = useCallback(
    (look: Look) => {
      haptics.tick();
      nav.navigate('LookCard2', { lookId: look.id });
    },
    [nav],
  );
  const pullRefresh = useCallback(() => {
    setRefreshing(true);
    void load().finally(() => setRefreshing(false));
  }, [load]);
  const openProduct = useCallback(
    (p: FavoriteProduct) => {
      haptics.tick();
      nav.navigate('ShopProduct', {
        id: p.id,
        saved: true,
        from: 'wardrobe',
        source: 'wardrobe',
        drop: p.price_drop,
      });
    },
    [nav],
  );
  const switchHalf = useCallback((h: Half) => {
    haptics.tick();
    setHalf(h);
    track('client:wardrobe_half', { half: h });
  }, []);

  const ownFiltered = useMemo(
    () => (ownChip === 'ALL' ? own : own.filter((it) => bucketOf(it) === ownChip)),
    [own, ownChip],
  );
  const savedLive = useMemo(() => saved.filter((p) => !p.sold_out), [saved]);
  const savedSold = useMemo(() => saved.filter((p) => p.sold_out), [saved]);
  const savedFiltered = useMemo(
    () => (shopChip === 'ALL' ? savedLive : savedLive.filter((p) => p.group_key === shopChip)),
    [savedLive, shopChip],
  );

  const cells = useMemo<Cell[]>(() => {
    if (half === 'shop') {
      if (!savedLoaded) return failed ? [] : skeletonCells('product');
      const rows: Cell[] = savedFiltered.map((product) => ({ kind: 'product', product }));
      if (soldOpen) rows.push(...savedSold.map((product) => ({ kind: 'product' as const, product })));
      return rows;
    }
    if (!mineReady) return failed ? [] : skeletonCells('own');
    if (stage === 'empty') {
      const slots = home?.first_slots ?? [];
      if (slots.length === 0) return [{ kind: 'shoot' }];
      return slots.map((s) => ({
        kind: 'slot' as const,
        label: twoLineLabel(s.label),
        uri: s.item?.photo ?? null,
        bucket: pickerBucket(s.group_key),
        key: s.group_key,
      }));
    }
    return [
      ...stubs.map((stub) => ({ kind: 'stub' as const, stub })),
      ...ownFiltered.map((item) => ({ kind: 'own' as const, item })),
      { kind: 'shoot' as const },
    ];
  }, [half, savedLoaded, savedFiltered, savedSold, soldOpen, mineReady, failed, stage, home, stubs, ownFiltered]);

  const renderCell: ListRenderItem<Cell> = useCallback(
    ({ item: cell }) => {
      switch (cell.kind) {
        case 'skeleton':
          return cell.shape === 'own' ? (
            <Skeleton width={tileW} height={OWN_TILE_H} rounded={12} />
          ) : (
            <View style={{ width: tileW }}>
              <Skeleton height={PRODUCT_IMG_H} rounded={12} />
              <Skeleton width="60%" height={11} style={styles.skeletonLine} />
              <Skeleton width="40%" height={13} style={styles.skeletonLine} />
            </View>
          );
        case 'own':
          return (
            <Pressable
              onPress={() => detailRef.current?.open(cell.item)}
              accessibilityRole="button"
              accessibilityLabel={cell.item.title ?? 'Вещь'}
              style={({ pressed }) => [styles.ownTile, { width: tileW }, pressed && styles.pressed]}
            >
              {isPackshotPending(cell.item) ? (
                <PackingTile />
              ) : (
                <Img
                  uri={cell.item.photo}
                  style={styles.fill}
                  contentFit="contain"
                  recyclingKey={`w2-${cell.item.id}`}
                />
              )}
            </Pressable>
          );
        case 'stub':
          return (
            <View style={[styles.ownTile, { width: tileW }]}>
              <PackingTile />
            </View>
          );
        case 'shoot':
          return (
            <Pressable
              onPress={() => openShoot()}
              accessibilityRole="button"
              accessibilityLabel="Снять свою вещь"
              style={({ pressed }) => [styles.shootTile, { width: tileW }, pressed && styles.pressed]}
            >
              <Ionicons name="camera-outline" size={22} color={color.ink} />
              <Text style={styles.shootText}>Снять</Text>
            </Pressable>
          );
        case 'slot':
          return (
            <Pressable
              onPress={() => openShoot(cell.bucket)}
              accessibilityRole="button"
              accessibilityLabel={cell.label.replace('\n', ' ')}
              style={({ pressed }) => [styles.slotTile, { width: tileW }, pressed && styles.pressed]}
            >
              {cell.uri ? (
                <Img uri={cell.uri} style={[StyleSheet.absoluteFill, styles.slotImg]} contentFit="contain" />
              ) : null}
              <Text style={styles.slotText}>{cell.label}</Text>
            </Pressable>
          );
        case 'product': {
          const p = cell.product;
          const drop = priceDropLabel(p);
          return (
            <Pressable
              onPress={() => openProduct(p)}
              accessibilityRole="button"
              accessibilityLabel={`${p.title}, ${priceLabel(p)}`}
              style={({ pressed }) => [{ width: tileW }, pressed && styles.pressed, p.sold_out && styles.sold]}
            >
              <View style={styles.productImg}>
                {/* Без метки «В Шкафу» (холст 11о): в этой половине всё и так лежит в Шкафу. */}
                <Img
                  uri={p.pictures[wardrobePictureIndex(p)]}
                  style={styles.fill}
                  contentFit={cardPhotoFit('product', productPicture(p, wardrobePictureIndex(p)))}
                  recyclingKey={`w2p-${p.id}`}
                />
              </View>
              <Text style={styles.brand} numberOfLines={1}>
                {p.store.name.toUpperCase()}
              </Text>
              <Text style={styles.price}>{p.sold_out ? 'Нет в наличии' : priceLabel(p)}</Text>
              {drop && !p.sold_out ? <Text style={styles.drop}>{drop}</Text> : null}
            </Pressable>
          );
        }
      }
    },
    [tileW, openShoot, openProduct],
  );

  const shelfW = stage === 'empty' ? 140 : 156;
  const shelfH = stage === 'empty' ? 186 : 208;
  const composeFirst = stage !== 'few'; // холст: в 11б плитка «Собрать» в конце полки
  const chips = half === 'mine' ? ownChips(own, ownCursor ? home?.own_count : undefined) : shopChips(saved);

  const header = (
    <View style={{ paddingTop: insets.top + 8 }}>
      <View style={styles.titleBlock}>
        <Text style={styles.title} accessibilityRole="header">
          Шкаф
        </Text>
        {home != null ? (
          <Text style={styles.subtitle}>{headerLine(home.looks_total, home.own_count)}</Text>
        ) : firstFailed ? null : (
          <Skeleton width={130} height={14} style={styles.skeletonSub} />
        )}
      </View>

      {home != null && stage === 'empty' ? (
        <Pressable
          onPress={() => openShoot()}
          accessibilityRole="button"
          style={({ pressed }) => [styles.plate, pressed && styles.pressed]}
        >
          <Text style={styles.plateTitle}>Теперь одну свою вещь</Text>
          <Text style={styles.plateText}>Сфотографируй свои вещи и собирай из них образы.</Text>
          <View style={styles.plateBtn}>
            <Ionicons name="camera-outline" size={18} color={color.ink} />
            <Text style={styles.plateBtnText}>Снять свою вещь</Text>
          </View>
        </Pressable>
      ) : null}

      <View style={styles.looksHead}>
        <Text style={styles.h2}>Образы</Text>
        {(home?.looks_total ?? 0) >= 3 ? (
          <Pressable
            onPress={() => nav.navigate('AllLooks2')}
            accessibilityRole="link"
            hitSlop={8}
            style={styles.allLink}
          >
            <Text style={styles.allText}>{`Все ${home?.looks_total ?? 0} ›`}</Text>
          </Pressable>
        ) : null}
      </View>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.shelf} contentContainerStyle={styles.shelfRow}>
        {composeFirst ? <ComposeTile width={shelfW} height={shelfH} onPress={openCompose} /> : null}
        {looksLoaded
          ? looks.map((lk) => (
              <LookShelfCard key={lk.id} look={lk} width={shelfW} height={shelfH} now={now} onPress={openLook} />
            ))
          : failed
            ? null
            : [0, 1].map((i) => <Skeleton key={i} width={shelfW} height={shelfH} rounded={20} />)}
        {composeFirst ? null : <ComposeTile width={shelfW} height={shelfH} onPress={openCompose} />}
      </ScrollView>

      {stage === 'full' && home?.missing ? (
        <Pressable
          onPress={() => {
            haptics.tick();
            track('client:wardrobe_missing_tap', {});
            const m = home.missing;
            if (!m) return;
            nav.navigate('Tabs', {
              screen: 'Shops',
              params: {
                query: {
                  anchorId: m.anchor.id,
                  groups: [m.group_key],
                  title: m.query,
                  reasonTitle: m.reason_title,
                  reasonSub: m.reason_sub,
                  anchorPhoto: m.anchor.photo,
                  seq: Date.now(),
                  origin: 'wardrobe_missing',
                },
              },
            });
          }}
          accessibilityRole="button"
          style={({ pressed }) => [styles.row, styles.missingRow, pressed && styles.pressed]}
        >
          <View style={styles.thumbs}>
            <View style={[styles.thumb, styles.thumbOwn]}>
              <OwnThumb item={home.missing.anchor} />
            </View>
            <View style={[styles.thumb, styles.thumbDashed]}>
              <Img
                uri={home.missing.product.pictures[wardrobePictureIndex(home.missing.product)]}
                style={styles.fill}
                contentFit="contain"
              />
            </View>
          </View>
          <View style={styles.rowText}>
            <Text style={styles.rowTitle}>{home.missing.title}</Text>
            <Text style={styles.rowSub}>{home.missing.where}</Text>
          </View>
          <Ionicons name="chevron-forward" size={18} color={color.muted} />
        </Pressable>
      ) : null}

      <View style={styles.tabs} accessibilityRole="tablist">
        {(['mine', 'shop'] as const).map((h) => (
          <Pressable
            key={h}
            onPress={() => switchHalf(h)}
            accessibilityRole="tab"
            accessibilityState={{ selected: half === h }}
            style={styles.tab}
          >
            <Text style={[styles.tabText, half === h && styles.tabTextOn]}>
              {h === 'mine' ? 'Мои' : 'Из магазинов'}
            </Text>
            {home != null ? (
              <Text style={styles.tabCount}>{h === 'mine' ? home.own_count : home.shop_count}</Text>
            ) : null}
          </Pressable>
        ))}
      </View>

      {half === 'mine' && stage === 'few' && home?.ladder ? (
        <Pressable
          onPress={() => {
            track('client:wardrobe_ladder_tap', {});
            openShoot();
          }}
          accessibilityRole="button"
          style={({ pressed }) => [styles.row, styles.ladderRow, pressed && styles.pressed]}
        >
          <View style={styles.thumbs}>
            {home.ladder.items.map((it) => (
              <View key={it.id} style={[styles.thumb, styles.thumbOwn]}>
                <OwnThumb item={it} />
              </View>
            ))}
            {Array.from({ length: home.ladder.need }, (_, i) => (
              <View key={`need-${i}`} style={[styles.thumb, styles.thumbDashed]} />
            ))}
          </View>
          <View style={styles.rowText}>
            <Text style={styles.rowTitle}>{home.ladder.title}</Text>
            {home.ladder.missing_line ? <Text style={styles.rowSub}>{home.ladder.missing_line}</Text> : null}
          </View>
        </Pressable>
      ) : null}

      {half === 'mine' && mineReady && stage === 'empty' && (home?.first_slots?.length ?? 0) > 0 ? (
        <Text style={styles.hint}>Есть похожие? Сними их, и образ станет твоим.</Text>
      ) : null}

      {(half === 'mine' && mineReady && stage === 'full') || (half === 'shop' && saved.length > 0) ? (
        <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.chips} contentContainerStyle={styles.chipsRow}>
          {chips.map((c) => {
            const on = half === 'mine' ? ownChip === c.key : shopChip === c.key;
            return (
              <Pressable
                key={c.key}
                onPress={() => {
                  haptics.tick();
                  if (half === 'mine') setOwnChip(c.key as 'ALL' | WardrobeBucket);
                  else setShopChip(c.key as 'ALL' | ShopGroup);
                }}
                accessibilityRole="button"
                accessibilityState={{ selected: on }}
                style={[styles.chip, on && styles.chipOn]}
              >
                <Text style={[styles.chipText, on && styles.chipTextOn]}>{`${c.label} ${c.count}`}</Text>
              </Pressable>
            );
          })}
        </ScrollView>
      ) : null}

      {half === 'shop' && savedLoaded && saved.length === 0 ? (
        <Text style={styles.hint}>Здесь будет то, что ты сохранишь в ленте магазинов.</Text>
      ) : null}
      {failed ? (
        <Pressable
          onPress={() => void load()}
          accessibilityRole="button"
          style={({ pressed }) => [styles.retry, pressed && styles.pressed]}
        >
          <Text style={styles.retryText}>Не загрузилось · Повторить</Text>
        </Pressable>
      ) : null}
    </View>
  );

  const footer =
    half === 'shop' && savedSold.length > 0 ? (
      <Pressable
        onPress={() => setSoldOpen((v) => !v)}
        accessibilityRole="button"
        accessibilityState={{ expanded: soldOpen }}
        style={styles.soldRow}
      >
        <Text style={styles.soldText}>{`Раскупили · ${savedSold.length}`}</Text>
        <Ionicons name={soldOpen ? 'chevron-up' : 'chevron-down'} size={18} color={color.muted} />
      </Pressable>
    ) : null;

  return (
    <View style={styles.screen}>
      <FlatList
        data={cells}
        key={half}
        numColumns={3}
        keyExtractor={(c, i) =>
          c.kind === 'skeleton'
            ? c.key
            : c.kind === 'own'
            ? `o${c.item.id}`
            : c.kind === 'product'
              ? `p${c.product.id}`
              : c.kind === 'stub'
                ? `s${c.stub.key}`
                : c.kind === 'slot'
                  ? `f${c.key}`
                  : `x${i}`
        }
        renderItem={renderCell}
        ListHeaderComponent={header}
        ListFooterComponent={footer}
        columnWrapperStyle={half === 'shop' ? styles.colsShop : styles.cols}
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 120 }]}
        onEndReached={loadMoreOwn}
        onEndReachedThreshold={0.5}
        showsVerticalScrollIndicator={false}
        // «Потяни вниз» в тексте ошибки — теперь правда (сверка 26.10, раздел F).
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={pullRefresh} tintColor={color.muted} />}
      />
      <AddWardrobeSheet
        ref={addRef}
        onLimit={() => void openPaywall(nav, { trigger: 'wardrobe' })}
        onAdded={(it) => {
          setOwn((prev) => (it.source_type === 'OWN' ? [it, ...prev.filter((x) => x.id !== it.id)] : prev));
          // Ступень, лесенка и «Мои N» живут в `/wardrobe/home`: без перечитки первая своя вещь
          // висела под плитой «Теперь одну свою вещь» до ухода с вкладки (сверка 25.10).
          void load();
          // Д7 (SPEC-0-1, B7): новая своя вещь сразу открывается карточкой с «Показать, с чем носить».
          if (it.source_type === 'OWN') detailRef.current?.open(it, { added: true });
        }}
        onBatchStart={(s) => setStubs(s)}
        onBatchProgress={(key, it) => {
          setStubs((prev) => prev.filter((s) => s.key !== key));
          if (it.source_type === 'OWN') setOwn((prev) => [it, ...prev.filter((x) => x.id !== it.id)]);
        }}
        onBatchFail={(key) => setStubs((prev) => prev.filter((s) => s.key !== key))}
        onBatchEnd={() => {
          setStubs([]);
          void load();
        }}
      />
      <ItemCard2Sheet
        ref={detailRef}
        onAskNit={(it, how) => nav.navigate('Stylist', askItemParams(it, how))}
        onChanged={(it) => setOwn((prev) => prev.map((x) => (x.id === it.id ? it : x)))}
        onDeleted={(id) => {
          setOwn((prev) => prev.filter((x) => x.id !== id));
          void load();
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: color.bg },
  content: { paddingHorizontal: PAD },
  pressed: { opacity: 0.8 },
  fill: { width: '100%', height: '100%' },
  titleBlock: { marginTop: 8, gap: 2 },
  title: { fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.52, color: color.ink },
  subtitle: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  plate: {
    marginTop: 12,
    padding: 16,
    gap: 4,
    borderRadius: 20,
    backgroundColor: color.primaryDeep,
    boxShadow: '0 2px 6px rgba(44,42,38,0.06), 0 24px 50px -20px rgba(124,51,80,0.28)',
  },
  plateTitle: { fontFamily: font.display, fontSize: 18, lineHeight: 22, letterSpacing: -0.36, color: color.onDeep },
  plateText: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.onDeep },
  plateBtn: {
    marginTop: 8,
    alignSelf: 'flex-start',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    height: 44,
    paddingHorizontal: 16,
    borderRadius: 12,
    backgroundColor: color.surface,
  },
  plateBtnText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  looksHead: { marginTop: 16, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  h2: { fontFamily: font.bold, fontSize: 18, lineHeight: 23, color: color.ink },
  allLink: { minHeight: 44, justifyContent: 'center', marginVertical: -12 },
  allText: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
  shelf: { marginTop: 10, marginRight: -PAD },
  shelfRow: { gap: 12, paddingRight: PAD },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 64,
    paddingVertical: 10,
    paddingHorizontal: 12,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 16,
  },
  missingRow: { marginTop: 14 },
  ladderRow: { marginTop: 12 },
  thumbs: { flexDirection: 'row', gap: 4 },
  thumb: { width: 32, height: 40, borderRadius: 6, padding: 2, backgroundColor: color.surface, overflow: 'hidden' },
  thumbOwn: { borderWidth: 1.5, borderColor: color.ink },
  thumbDashed: { borderWidth: 1.5, borderStyle: 'dashed', borderColor: color.muted },
  rowText: { flex: 1, gap: 1 },
  rowTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  rowSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  tabs: { flexDirection: 'row', alignItems: 'center', gap: 18, marginTop: 6, marginBottom: -10 },
  tab: { flexDirection: 'row', alignItems: 'center', gap: 5, minHeight: 44 },
  tabText: { fontFamily: font.semibold, fontSize: 18, lineHeight: 23, color: color.muted },
  tabTextOn: { fontFamily: font.bold, color: color.ink },
  tabCount: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  hint: { marginTop: 10, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  chips: { marginTop: 10, marginRight: -PAD },
  chipsRow: { gap: 6, paddingRight: PAD },
  chip: { height: 44, paddingHorizontal: 14, borderRadius: 999, backgroundColor: color.surfaceSunk, justifyContent: 'center' },
  chipOn: { backgroundColor: color.ink },
  chipText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  chipTextOn: { color: color.surface },
  cols: { gap: GAP, marginTop: GAP },
  colsShop: { gap: GAP, marginTop: 12 },
  skeletonSub: { marginTop: 4 },
  skeletonLine: { marginTop: 6 },
  retry: { marginTop: 10, minHeight: 44, justifyContent: 'center' },
  retryText: { fontFamily: font.semibold, fontSize: 14, lineHeight: 20, color: color.primaryDeep },
  ownTile: { height: OWN_TILE_H, padding: 10, borderRadius: 12, backgroundColor: color.surface },
  packing: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 8 },
  packingText: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted, textAlign: 'center' },
  shootTile: {
    height: 136,
    borderRadius: 12,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.muted,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  shootText: { fontFamily: font.semibold, fontSize: 14, lineHeight: 18, color: color.ink },
  slotTile: {
    height: 120,
    borderRadius: 12,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.muted,
    overflow: 'hidden',
    alignItems: 'center',
    justifyContent: 'flex-end',
    paddingBottom: 8,
  },
  slotImg: { opacity: 0.35, margin: 8, marginBottom: 36 },
  slotText: { fontFamily: font.bold, fontSize: 12, lineHeight: 15, color: color.ink, textAlign: 'center' },
  productImg: { height: PRODUCT_IMG_H, borderRadius: 12, overflow: 'hidden', backgroundColor: color.surface },
  brand: {
    marginTop: 6,
    fontFamily: font.bold,
    fontSize: 11,
    lineHeight: 14,
    letterSpacing: 0.44,
    color: color.muted,
  },
  price: { marginTop: 2, fontFamily: font.semibold, fontSize: 13, lineHeight: 17, color: color.ink },
  drop: { marginTop: 2, fontFamily: font.semibold, fontSize: 12, lineHeight: 16, color: color.accentDeep },
  sold: { opacity: 0.55 },
  soldRow: {
    marginTop: 14,
    minHeight: 48,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
  soldText: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
});
