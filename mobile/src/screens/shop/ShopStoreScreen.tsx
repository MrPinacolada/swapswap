import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, StyleSheet, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { getShopStore } from '../../api/shop';
import { FeedCardSkeleton } from '../../components/feed/FeedCardSkeleton';
import { ShopGridCard } from '../../components/shop/ShopGridCard';
import { EmptyState } from '../../components/ui/EmptyState';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { SHOP_COPY, storeInitial } from '../../lib/shopScreen';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { color, font, space } from '../../theme';
import type { ShopProductCard, ShopStoreRead } from '../../types/shopApi';

type Nav = NativeStackNavigationProp<RootStackParamList, 'ShopStore'>;

/**
 * Экран магазина (кадр 14) в грамматике `PublicProfileScreen` (D-0.23): та же шапка (аватар 84,
 * имя в Unbounded, строка под именем) и та же сетка в две колонки, что у профиля человека.
 * Вместо рейтинга — «юрлицо · ИНН», вместо «Пожаловаться» — условия: строка `conditions_text`
 * магазина (если он её прислал) и ВСЕГДА обязательная фраза «Продавец и условия покупки на
 * сайте магазина» (спек §2.5). Раньше `conditions_text` её вытеснял, а над ними висела
 * захардкоженная «Доставка по России · Оплата на сайте магазина» — обещание за магазин, которого
 * никто не давал (QA-10). Сетка догружается по курсору.
 */
export function ShopStoreScreen() {
  const nav = useNavigation<Nav>();
  const { id } = useRoute<RouteProp<RootStackParamList, 'ShopStore'>>().params;
  const [store, setStore] = useState<ShopStoreRead | null>(null);
  const [items, setItems] = useState<ShopProductCard[] | null>(null);
  const [gone, setGone] = useState(false);
  const [failed, setFailed] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const seq = useRef(0);
  const cursor = useRef<string | null>(null);
  const fetchingMore = useRef(false);

  const fetchStore = useCallback(() => {
    const mine = ++seq.current;
    cursor.current = null;
    fetchingMore.current = false;
    getShopStore(id)
      .then((s) => {
        if (mine !== seq.current) return;
        cursor.current = s.next_cursor;
        setStore(s);
        setItems(s.items);
      })
      .catch((e: unknown) => {
        if (mine !== seq.current) return;
        if (e instanceof ApiClientError && e.status === 404) setGone(true);
        else setFailed(true);
      });
  }, [id]);
  useEffect(fetchStore, [fetchStore]);

  const loadMore = useCallback(() => {
    if (fetchingMore.current || cursor.current == null || items == null) return;
    const mine = seq.current;
    fetchingMore.current = true;
    setLoadingMore(true);
    getShopStore(id, cursor.current)
      .then((page) => {
        if (mine !== seq.current) return;
        cursor.current = page.next_cursor;
        if (page.items.length > 0) {
          setItems((cur) => {
            const seen = new Set((cur ?? []).map((p) => p.id));
            return [...(cur ?? []), ...page.items.filter((p) => !seen.has(p.id))];
          });
        }
      })
      .catch(() => undefined) // молча: сетка на экране остаётся, следующий скролл попробует снова
      .finally(() => {
        if (mine !== seq.current) return;
        fetchingMore.current = false;
        setLoadingMore(false);
      });
  }, [id, items]);

  const openProduct = useCallback(
    (product: ShopProductCard) => {
      track('client:shop_card_tap', { source: 'store' });
      nav.navigate('ShopProduct', { id: product.id, from: 'store' });
    },
    [nav],
  );

  if (gone) {
    return (
      <Screen title={SHOP_COPY.storeTitle} onBack={() => nav.goBack()}>
        <EmptyState title={SHOP_COPY.storeGone} body={SHOP_COPY.storeGoneBody} />
      </Screen>
    );
  }
  if (failed) {
    return (
      <Screen title={SHOP_COPY.storeTitle} onBack={() => nav.goBack()}>
        <EmptyState
          title="Не получилось загрузить"
          body={SHOP_COPY.loadFailedBody}
          cta={SHOP_COPY.retry}
          onCta={() => {
            setFailed(false);
            setStore(null);
            setItems(null);
            fetchStore();
          }}
        />
      </Screen>
    );
  }

  const legal = store
    ? [store.legal_name, store.inn ? `ИНН ${store.inn}` : null].filter(Boolean).join(' · ')
    : '';
  // Условия магазина от него самого; обязательную фразу они НЕ заменяют (QA-10, спек §2.5).
  const own = store?.conditions_text?.trim() ?? '';
  const conditions = own && own !== SHOP_COPY.storeConditions ? own : null;

  const header = (
    <View style={styles.head}>
      {store == null ? (
        <>
          <Skeleton width={84} height={84} rounded={42} />
          <Skeleton width={150} height={24} rounded={8} style={styles.headBar} />
          <Skeleton width={190} height={15} rounded={6} style={styles.headBarSub} />
        </>
      ) : (
        <>
          {/* Шапка магазина в грамматике профиля (D-0.23), но на месте аватара — бренд (D-0.45):
              широкий логотип из сети (поля срезаны, коробка 240×80), без него буква имени
              графитом. Знак карточки (`logo_url`) сюда не идёт: он сделан под тёмное стекло
              полосы, на светлой шапке ему не хватит контраста. */}
          {store.logo_wide_url ? (
            <Img
              uri={store.logo_wide_url}
              style={styles.wideLogo}
              contentFit="contain"
              recyclingKey={`store-wide-${store.id}`}
              accessibilityLabel={store.name}
            />
          ) : (
            <View style={[styles.avatar, styles.avatarFallback]}>
              <Text style={styles.avatarText}>{storeInitial(store.name)}</Text>
            </View>
          )}
          <Text style={styles.name} numberOfLines={1}>
            {store.name}
          </Text>
          {legal ? (
            <Text style={styles.trust} numberOfLines={1}>
              {legal}
            </Text>
          ) : null}
          {/* Условия магазина, если он их прислал, и ОБЯЗАТЕЛЬНАЯ фраза (спек §2.5) всегда:
              она говорит, кто продавец и где договор, и подменять её условиями доставки нельзя.
              Если магазин прислал ровно её же — не повторяем дважды. */}
          {conditions ? <Text style={styles.cond}>{conditions}</Text> : null}
          <Text style={styles.cond}>{SHOP_COPY.storeConditions}</Text>
          <Text style={styles.section}>{`Товары · ${store.products_count}`}</Text>
        </>
      )}
    </View>
  );

  return (
    <Screen title={SHOP_COPY.storeTitle} onBack={() => nav.goBack()}>
      <FlatList
        data={items ?? []}
        keyExtractor={(p) => String(p.id)}
        renderItem={({ item }) => (
          <View style={styles.cell}>
            <ShopGridCard product={item} onPress={() => openProduct(item)} />
          </View>
        )}
        numColumns={2}
        columnWrapperStyle={styles.rowGap}
        contentContainerStyle={styles.list}
        ListHeaderComponent={header}
        onEndReached={loadMore}
        onEndReachedThreshold={0.6}
        ListEmptyComponent={
          items == null ? (
            <View style={styles.skeletonGrid}>
              {[0, 1].map((row) => (
                <View key={row} style={styles.rowGap}>
                  <View style={styles.cell}>
                    <FeedCardSkeleton />
                  </View>
                  <View style={styles.cell}>
                    <FeedCardSkeleton />
                  </View>
                </View>
              ))}
            </View>
          ) : (
            <EmptyState title="Пока пусто" body="Товары появятся после следующего снятия фида." />
          )
        }
        ListFooterComponent={
          loadingMore ? (
            <View style={styles.moreRow}>
              <ActivityIndicator color={color.primary} />
            </View>
          ) : null
        }
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: space.gutter, gap: 12 },
  rowGap: { flexDirection: 'row', gap: 12 },
  cell: { flex: 1, maxWidth: '50%' },
  head: { alignItems: 'center', gap: 4, paddingBottom: 16 },
  headBar: { marginTop: 12 },
  headBarSub: { marginTop: 7 },
  avatar: { width: 84, height: 84, borderRadius: 42 },
  // Широкий логотип: коробка бэка 240×80 pt, здесь на 56 высоты — вордмарк читается, а шапка
  // остаётся той же высоты, что с кругом 84 (запас идёт в отступ до названия).
  wideLogo: { width: 168, height: 56, marginVertical: 14 },
  // Знак (квадрат с полями) — скруглённый квадрат, не круг: круг срезал бы углы знака.
  // Логотип-буква графитом: материал магазина, не роза человека.
  avatarFallback: { backgroundColor: color.ink, alignItems: 'center', justifyContent: 'center' },
  avatarText: { fontFamily: font.display, fontSize: 34, color: color.white },
  name: { fontFamily: font.display, fontSize: 24, letterSpacing: -0.6, color: color.ink, marginTop: 6 },
  trust: { fontFamily: font.semibold, fontSize: 15, color: color.muted, marginTop: 2 },
  cond: { fontFamily: font.medium, fontSize: 13, lineHeight: 18, color: color.muted, textAlign: 'center' },
  section: { alignSelf: 'flex-start', fontFamily: font.semibold, fontSize: 14, color: color.ink, marginTop: 18 },
  skeletonGrid: { gap: 12 },
  moreRow: { height: 44, alignItems: 'center', justifyContent: 'center' },
});
