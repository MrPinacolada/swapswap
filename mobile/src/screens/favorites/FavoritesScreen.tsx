import { useFocusEffect } from '@react-navigation/native';
import { useCallback, useEffect, useState } from 'react';
import { FlatList, RefreshControl, StyleSheet, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { requestItem } from '../../api/deals';
import { getFavorites, removeFavorite } from '../../api/favorites';
import { FavoriteCard } from '../../components/favorites/FavoriteCard';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { useFavoritesSignal } from '../../store/favorites';
import { useToast } from '../../store/toast';
import { color, space } from '../../theme';
import type { FavoriteItem } from '../../types/favorite';

export function FavoritesScreen() {
  const [items, setItems] = useState<FavoriteItem[] | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const showToast = useToast((s) => s.show);
  const refreshAt = useFavoritesSignal((s) => s.refreshAt);

  const load = useCallback(() => {
    getFavorites()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);
  useFocusEffect(load);
  // Realtime: an item we favorited became available again (item:available) → reload + clear badge.
  useEffect(() => {
    if (refreshAt) load();
  }, [refreshAt, load]);

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    getFavorites()
      .then(setItems)
      .catch(() => undefined)
      .finally(() => setRefreshing(false));
  }, []);

  const onRequest = useCallback(
    (itemId: number) => {
      requestItem(itemId)
        .then(() => load())
        .catch((e: unknown) => {
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
          load(); // re-sync (someone may have claimed it first)
        });
    },
    [load, showToast],
  );

  const onRemove = useCallback(
    (itemId: number) => {
      setItems((cur) => (cur ?? []).filter((f) => f.item_id !== itemId));
      removeFavorite(itemId).catch(() => load());
    },
    [load],
  );

  if (items === null) {
    return (
      <Screen title="Избранное">
        <View />
      </Screen>
    );
  }
  if (items.length === 0) {
    return (
      <Screen title="Избранное">
        <EmptyState
          title="Здесь будут понравившиеся вещи"
          body="Свайпни вправо в ленте, чтобы сохранить."
        />
      </Screen>
    );
  }
  return (
    <Screen title="Избранное">
      <FlatList
        data={items}
        keyExtractor={(f) => String(f.item_id)}
        renderItem={({ item }) => (
          <FavoriteCard item={item} onRequest={onRequest} onRemove={onRemove} />
        )}
        contentContainerStyle={styles.list}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={color.primary} />
        }
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: space.gutter, gap: 12 },
});
