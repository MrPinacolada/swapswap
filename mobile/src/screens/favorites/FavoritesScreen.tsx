import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { getMyDeals, requestItem } from '../../api/deals';
import { getFavorites, removeFavorite } from '../../api/favorites';
import { DealRow } from '../../components/deals/DealRow';
import { FavoriteCard } from '../../components/favorites/FavoriteCard';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { Segmented } from '../../components/ui/Segmented';
import type { RootStackParamList } from '../../navigation/types';
import { useChatBridge } from '../../store/chat';
import { useFavoritesSignal } from '../../store/favorites';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, space } from '../../theme';
import type { Deal } from '../../types/deal';
import type { FavoriteItem } from '../../types/favorite';

type Tab = 'saved' | 'deals';
type Nav = NativeStackNavigationProp<RootStackParamList>;

const SEGMENTS = [
  { key: 'saved' as const, label: 'Сохранённые' },
  { key: 'deals' as const, label: 'Активные сделки' },
];

export function FavoritesScreen() {
  const nav = useNavigation<Nav>();
  const [tab, setTab] = useState<Tab>('saved');
  const showToast = useToast((s) => s.show);
  const userId = useProfile((s) => s.userId);
  const refreshAt = useFavoritesSignal((s) => s.refreshAt);
  const wsStatus = useChatBridge((s) => s.status);

  // --- Saved (favorites) ---------------------------------------------------------------
  const [items, setItems] = useState<FavoriteItem[] | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadFavorites = useCallback(() => {
    getFavorites()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);

  // --- Active deals --------------------------------------------------------------------
  const [deals, setDeals] = useState<Deal[] | null>(null);

  const loadDeals = useCallback(() => {
    getMyDeals('active')
      .then(setDeals)
      .catch(() => setDeals([]));
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadFavorites();
      loadDeals();
    }, [loadFavorites, loadDeals]),
  );

  // Realtime: an item came back (item:available) → refresh favorites; a deal status changed
  // (giver_confirmed / completed / disputed) → refresh the deals list.
  useEffect(() => {
    if (refreshAt) loadFavorites();
  }, [refreshAt, loadFavorites]);
  useEffect(() => {
    if (wsStatus) loadDeals();
  }, [wsStatus, loadDeals]);

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    Promise.all([getFavorites().then(setItems), getMyDeals('active').then(setDeals)])
      .catch(() => undefined)
      .finally(() => setRefreshing(false));
  }, []);

  const onRequest = useCallback(
    (itemId: number) => {
      requestItem(itemId)
        .then(() => {
          loadFavorites();
          loadDeals();
        })
        .catch((e: unknown) => {
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
          loadFavorites();
        });
    },
    [loadFavorites, loadDeals, showToast],
  );

  const onRemove = useCallback(
    (itemId: number) => {
      setItems((cur) => (cur ?? []).filter((f) => f.item_id !== itemId));
      removeFavorite(itemId).catch(() => loadFavorites());
    },
    [loadFavorites],
  );

  const openDeal = useCallback((deal: Deal) => nav.navigate('DealChat', { deal }), [nav]);

  const refreshControl = (
    <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={color.primary} />
  );

  return (
    <Screen title="Избранное">
      <View style={styles.segmentWrap}>
        <Segmented options={SEGMENTS} value={tab} onChange={setTab} />
      </View>

      {tab === 'saved' ? (
        items === null ? (
          <Loading />
        ) : items.length === 0 ? (
          <EmptyState
            title="Здесь будут понравившиеся вещи"
            body="Свайпни вправо в ленте, чтобы сохранить."
          />
        ) : (
          <FlatList
            data={items}
            keyExtractor={(f) => String(f.item_id)}
            renderItem={({ item }) => (
              <FavoriteCard item={item} onRequest={onRequest} onRemove={onRemove} />
            )}
            contentContainerStyle={styles.list}
            refreshControl={refreshControl}
          />
        )
      ) : deals === null ? (
        <Loading />
      ) : deals.length === 0 ? (
        <EmptyState
          title="Активных сделок пока нет"
          body="Когда договоришься о вещи, она появится здесь — с чатом и подтверждением передачи."
        />
      ) : (
        <FlatList
          data={deals}
          keyExtractor={(d) => String(d.id)}
          renderItem={({ item }) => <DealRow deal={item} userId={userId} onPress={openDeal} />}
          contentContainerStyle={styles.list}
          refreshControl={refreshControl}
        />
      )}
    </Screen>
  );
}

function Loading() {
  return (
    <View style={styles.loading}>
      <ActivityIndicator color={color.primary} />
    </View>
  );
}

const styles = StyleSheet.create({
  segmentWrap: { paddingHorizontal: space.gutter, paddingBottom: 12 },
  list: { padding: space.gutter, paddingTop: 4, gap: 12 },
  loading: { flex: 1, alignItems: 'center', justifyContent: 'center' },
});
