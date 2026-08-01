import { Ionicons } from '@expo/vector-icons';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { ListRenderItemInfo } from 'react-native';
import Animated, { Easing, FadeInDown, ReduceMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getLooks, getWardrobe } from '../../api/wardrobe';
import { AnimatedNumber } from '../../components/points/AnimatedNumber';
import type { AddWardrobeHandle } from '../../components/wardrobe/AddWardrobeSheet';
import { AddWardrobeSheet } from '../../components/wardrobe/AddWardrobeSheet';
import type { WardrobeFilter } from '../../components/wardrobe/WardrobeFilterChips';
import { WardrobeFilterChips } from '../../components/wardrobe/WardrobeFilterChips';
import type { ImportFavoritesHandle } from '../../components/wardrobe/ImportFavoritesSheet';
import { ImportFavoritesSheet } from '../../components/wardrobe/ImportFavoritesSheet';
import type { WardrobeItemHandle } from '../../components/wardrobe/WardrobeItemSheet';
import { WardrobeItemSheet } from '../../components/wardrobe/WardrobeItemSheet';
import { WardrobeTile } from '../../components/wardrobe/WardrobeTile';
import { Img } from '../../components/ui/Img';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { WARDROBE_BUCKETS, bucketOf, type WardrobeBucket } from '../../lib/wardrobe';
import type { RootStackParamList } from '../../navigation/types';
import { color, easeOut, font, radius, shadow, space } from '../../theme';
import type { Look, WardrobeItem } from '../../types/wardrobe';

const POLL_MS = 4000; // gentle refetch while any garment's background is still being removed
const EASING_FN = Easing.bezierFn(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);

function pluralThings(n: number): string {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return 'вещь';
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return 'вещи';
  return 'вещей';
}
function pluralLooks(n: number): string {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return 'образ';
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return 'образа';
  return 'образов';
}

export function WardrobeScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const insets = useSafeAreaInsets();
  const [items, setItems] = useState<WardrobeItem[] | null>(null);
  const [looks, setLooks] = useState<Look[]>([]);
  const [loadError, setLoadError] = useState(false);
  const [filter, setFilter] = useState<WardrobeFilter>('ALL');
  const addRef = useRef<AddWardrobeHandle>(null);
  const detailRef = useRef<WardrobeItemHandle>(null);
  const importRef = useRef<ImportFavoritesHandle>(null);
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Ids deleted this session — filtered out of every (re)fetch so an in-flight poll that predates
  // the delete can't momentarily resurrect the row (the poll replaces the whole list wholesale).
  const deletedIds = useRef<Set<number>>(new Set());

  const load = useCallback(() => {
    getWardrobe()
      .then((rows) => setItems(rows.filter((r) => !deletedIds.current.has(r.id))))
      // Первая загрузка упала → ЧЕСТНАЯ ошибка с «Повторить», НЕ «Собери свой первый образ»
      // (critique P1: false-empty читается как «гардероб пропал»). Фейл рефетча — тихий (данные есть).
      .catch(() => setItems((prev) => (prev == null ? (setLoadError(true), null) : prev)));
    getLooks()
      .then((ls) => setLooks(ls.filter((l) => l.items.length > 0 || (l.title ?? '') !== '')))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    load();
    return () => {
      if (pollTimer.current) clearTimeout(pollTimer.current);
    };
  }, [load]);

  // Poll while any item is still PENDING bg-removal (no WS event for wardrobe) — stops once settled.
  useEffect(() => {
    if (pollTimer.current) clearTimeout(pollTimer.current);
    if (items?.some((i) => i.bg_status === 'PENDING')) {
      pollTimer.current = setTimeout(load, POLL_MS);
    }
    return () => {
      if (pollTimer.current) clearTimeout(pollTimer.current);
    };
  }, [items, load]);

  const onAdded = useCallback((wi: WardrobeItem) => {
    deletedIds.current.delete(wi.id); // re-adding a previously-deleted id → allow it back
    setItems((prev) => [wi, ...(prev ?? []).filter((i) => i.id !== wi.id)]);
  }, []);
  const onChanged = useCallback((wi: WardrobeItem) => {
    setItems((prev) => (prev ?? []).map((i) => (i.id === wi.id ? wi : i)));
  }, []);
  const onDeleted = useCallback((id: number) => {
    deletedIds.current.add(id);
    setItems((prev) => (prev ?? []).filter((i) => i.id !== id));
  }, []);

  const openAdd = useCallback(() => addRef.current?.open(), []);
  const openImport = useCallback(() => importRef.current?.open(), []);
  const openLooks = useCallback(() => nav.navigate('Looks'), [nav]);

  // Counts drive the tag badges; the filtered `visible` list drives the grid. Both derive purely
  // from the full `items` array (no backend) — bucketOf falls back to OTHER so counts sum to total.
  const { counts, total } = useMemo(() => {
    const c = Object.fromEntries(WARDROBE_BUCKETS.map((b) => [b, 0])) as Record<
      WardrobeBucket,
      number
    >;
    for (const it of items ?? []) c[bucketOf(it)] += 1;
    return { counts: c, total: items?.length ?? 0 };
  }, [items]);

  const visible = useMemo(
    () => (filter === 'ALL' ? (items ?? []) : (items ?? []).filter((i) => bucketOf(i) === filter)),
    [items, filter],
  );

  const empty = items != null && items.length === 0;
  const lastLook = looks[0];

  // Без шахматного сдвига (owner 2026-07-23): с обрезанными разнокалиберными силуэтами
  // дополнительный вертикальный сдвиг читался как бардак, а не ритм.
  const renderTile = useCallback(
    ({ item, index }: ListRenderItemInfo<WardrobeItem>) => (
      <Animated.View
        style={styles.tileCell}
        entering={FadeInDown.duration(320)
          .delay(Math.min(index, 10) * 36)
          .easing(EASING_FN)
          .reduceMotion(ReduceMotion.System)}
      >
        <WardrobeTile item={item} onPress={() => detailRef.current?.open(item)} />
      </Animated.View>
    ),
    [],
  );

  return (
    <Screen title="Гардероб" onBack={() => nav.goBack()}>
      <View style={styles.body}>
        {items == null && loadError ? (
          <View style={styles.errorWrap}>
            <Text style={styles.errorTitle}>Не получилось загрузить гардероб</Text>
            <Text style={styles.errorBody}>Проверь связь и попробуй ещё раз.</Text>
            <View style={styles.errorAction}>
              <Button
                label="Повторить"
                onPress={() => {
                  setLoadError(false); // сброс тут, не в load() (react-hooks/set-state-in-effect)
                  load();
                }}
              />
            </View>
          </View>
        ) : items == null ? (
          <View style={styles.gridPad}>
            <View style={styles.skelRow}>
              <Skeleton height={210} rounded={20} style={styles.skel} />
              <Skeleton height={210} rounded={20} style={styles.skel} />
            </View>
            <View style={styles.skelRow}>
              <Skeleton height={210} rounded={20} style={styles.skel} />
              <Skeleton height={210} rounded={20} style={styles.skel} />
            </View>
          </View>
        ) : empty ? (
          <View style={styles.emptyWrap}>
            {/* Рейл с тремя призрачными «вешалками» — санкционированная §5 иллюстрация из Views. */}
            <View style={styles.rail} />
            <View style={styles.hangerRow}>
              {[-2, 0, 2].map((deg, i) => (
                <Animated.View
                  key={deg}
                  entering={FadeInDown.duration(520)
                    .delay(i * 80)
                    .easing(EASING_FN)
                    .reduceMotion(ReduceMotion.System)}
                >
                  {/* Наклон — на внутреннем View: entering не должен делить transform (см. renderTile). */}
                  <View style={[styles.hanger, { transform: [{ rotate: `${deg}deg` }] }]}>
                    <Ionicons name="shirt-outline" size={30} color={color.muted} style={styles.hangerIcon} />
                  </View>
                </Animated.View>
              ))}
            </View>
            <Text style={styles.emptyTitle}>Собери свой первый образ</Text>
            <Text style={styles.emptyBody}>
              Добавь 3 вещи — свои или из ленты. Мы уберём фон, чтобы их было удобно примерять.
            </Text>
            <View style={styles.emptyActions}>
              <Button label="Сфотографировать" onPress={openAdd} />
              <Button label="Добавить из понравившегося" variant="ghost" onPress={openImport} />
            </View>
          </View>
        ) : (
          <>
            <Animated.FlatList
              data={visible}
              keyExtractor={(i) => String(i.id)}
              numColumns={3}
              renderItem={renderTile}
              columnWrapperStyle={styles.column}
              contentContainerStyle={[styles.grid, { paddingBottom: insets.bottom + 132 }]}
              showsVerticalScrollIndicator={false}
              // Машхед — обычная шапка списка: уезжает со скроллом естественно (санкционированный
              // фолбэк спеки; scroll-collapse наезжал на заголовок экрана — owner 2026-07-23).
              ListHeaderComponent={
                <View style={styles.masthead}>
                  <View style={styles.heroRow}>
                    <AnimatedNumber value={total} style={styles.heroNumber} />
                    <Text style={styles.heroCaption}>
                      {pluralThings(total)}
                      {looks.length ? ` · ${looks.length} ${pluralLooks(looks.length)}` : ''}
                    </Text>
                  </View>
                  <Pressable
                    onPress={openLooks}
                    style={({ pressed }) => [
                      styles.shelf,
                      looks.length === 0 ? styles.shelfEmpty : null,
                      pressed ? styles.shelfPressed : null,
                    ]}
                    accessibilityRole="button"
                    accessibilityLabel={`Образы, ${looks.length}`}
                  >
                    {lastLook ? (
                      <View style={styles.fan}>
                        {lastLook.items.slice(0, 3).map((li, i) => (
                          <Img
                            key={li.item.id}
                            uri={li.item.photo}
                            style={[
                              styles.fanImg,
                              {
                                transform: [{ rotate: `${(i - 1) * 6}deg` }],
                                marginLeft: i === 0 ? 0 : -10,
                              },
                            ]}
                            contentFit={li.item.has_cutout ? 'contain' : 'cover'}
                            recyclingKey={`fan-${li.item.id}`}
                          />
                        ))}
                      </View>
                    ) : (
                      <View style={styles.fanGhost}>
                        <Ionicons name="shirt-outline" size={18} color={color.muted} />
                      </View>
                    )}
                    <Text style={styles.shelfText}>
                      {looks.length ? 'Образы' : 'Собери первый образ'}
                    </Text>
                    {looks.length ? <Text style={styles.shelfCount}>{looks.length}</Text> : null}
                    <Ionicons name="chevron-forward" size={18} color={color.muted} />
                  </Pressable>
                  {/* Бирки full-bleed: компенсируем gutter грида, внутри у них свой. */}
                  <View style={styles.chipsBleed}>
                    <WardrobeFilterChips
                      counts={counts}
                      total={total}
                      selected={filter}
                      onSelect={setFilter}
                    />
                  </View>
                </View>
              }
              ListEmptyComponent={
                filter !== 'ALL' ? (
                  <View style={styles.catEmpty}>
                    <Text style={styles.catEmptyText}>В этой категории пока пусто.</Text>
                  </View>
                ) : null
              }
            />

            {/* Одна плавающая пилюля (owner 2026-07-23): оба пути добавления живут ВНУТРИ шторки —
                строка «Из „Мои вещи"» показывается там до выбора фото. */}
            <View
              style={[styles.pillsWrap, { paddingBottom: Math.max(insets.bottom, space.md) }]}
              pointerEvents="box-none"
            >
              <Pressable
                onPress={openAdd}
                style={({ pressed }) => [styles.pillDark, pressed ? styles.pillDarkPressed : null]}
                accessibilityRole="button"
                accessibilityLabel="Добавить вещь"
              >
                <Text style={styles.pillDarkText}>+ Добавить вещь</Text>
              </Pressable>
            </View>
          </>
        )}
      </View>

      <AddWardrobeSheet ref={addRef} onAdded={onAdded} onImportPress={openImport} />
      <WardrobeItemSheet ref={detailRef} onChanged={onChanged} onDeleted={onDeleted} />
      <ImportFavoritesSheet ref={importRef} onAdded={onAdded} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { flex: 1 },
  gridPad: { padding: space.gutter, gap: 14 },
  skelRow: { flexDirection: 'row', gap: 12 },
  skel: { flex: 1 },
  // ---- masthead (шапка списка — уезжает со скроллом) ----
  masthead: { gap: 12, paddingBottom: 4, paddingTop: 2 },
  chipsBleed: { marginHorizontal: -space.gutter },
  heroRow: { flexDirection: 'row', alignItems: 'baseline', gap: 10 },
  heroNumber: {
    fontFamily: font.display,
    fontSize: 56,
    lineHeight: 60,
    letterSpacing: -1.5,
    color: color.ink,
  },
  heroCaption: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
  shelf: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    paddingVertical: 10,
    paddingHorizontal: 14,
    ...shadow.card,
  },
  shelfEmpty: {
    backgroundColor: 'transparent',
    borderWidth: 1,
    borderColor: color.line,
    borderStyle: 'dashed',
    shadowOpacity: 0,
    elevation: 0,
  },
  shelfPressed: { opacity: 0.85 },
  fan: { flexDirection: 'row', alignItems: 'center' },
  fanImg: { width: 34, height: 42, borderRadius: 8 },
  fanGhost: {
    width: 34,
    height: 42,
    borderRadius: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  shelfText: { flex: 1, fontFamily: font.bold, fontSize: 16, color: color.ink },
  shelfCount: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
  // ---- grid ----
  grid: { paddingHorizontal: space.gutter, gap: 14 },
  column: { gap: 10 },
  // maxWidth caps a short trailing row (1–2 items) to column width (FlatList doesn't pad it, so
  // flex:1 cells would otherwise stretch wider).
  tileCell: { flex: 1, maxWidth: '31.8%' },
  catEmpty: { paddingTop: 56, alignItems: 'center' },
  catEmptyText: { fontFamily: font.regular, fontSize: 15, color: color.muted },
  // ---- floating pills ----
  pillsWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    flexDirection: 'row',
    justifyContent: 'center',
    gap: 10,
  },
  pillDark: {
    minHeight: 52,
    paddingHorizontal: 24,
    borderRadius: radius.pill,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.float,
  },
  pillDarkPressed: { backgroundColor: color.btnBgHover },
  pillDarkText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  // ---- empty state ----
  emptyWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 10,
  },
  rail: { alignSelf: 'stretch', height: 2, backgroundColor: color.ink, opacity: 0.18, borderRadius: 1 },
  hangerRow: { flexDirection: 'row', gap: 14, marginTop: -1, marginBottom: 14 },
  hanger: {
    width: 64,
    height: 80,
    borderRadius: radius.md,
    borderWidth: 1.5,
    borderColor: color.line,
    borderStyle: 'dashed',
    alignItems: 'center',
    justifyContent: 'center',
  },
  hangerIcon: { opacity: 0.35 },
  emptyTitle: {
    fontFamily: font.display,
    fontSize: 22,
    letterSpacing: -0.5,
    color: color.ink,
    textAlign: 'center',
  },
  emptyBody: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
  },
  emptyActions: { alignSelf: 'stretch', gap: 10, marginTop: 12 },
  // ---- error state (critique P1: never fake-empty on a failed fetch) ----
  errorWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 10,
  },
  errorTitle: {
    fontFamily: font.semibold,
    fontSize: 17,
    color: color.ink,
    textAlign: 'center',
  },
  errorBody: { fontFamily: font.regular, fontSize: 14, color: color.muted, textAlign: 'center' },
  errorAction: { alignSelf: 'stretch', marginTop: 12 },
});
