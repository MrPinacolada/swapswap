import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NavigationProp } from '@react-navigation/native';
import { useCallback, useEffect, useState } from 'react';
import { FlatList, StyleSheet, View } from 'react-native';

import { getMyItems } from '../../api/items';
import { MyItemCard } from '../../components/items/MyItemCard';
import { MyItemSkeleton } from '../../components/items/MyItemSkeleton';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import type { TabParamList } from '../../navigation/types';
import { useNotifications } from '../../store/notifications';
import { space } from '../../theme';
import type { Item } from '../../types/item';

export function MyItemsScreen() {
  const nav = useNavigation<NavigationProp<TabParamList>>();
  const [items, setItems] = useState<Item[] | null>(null);
  const markInterestsSeen = useNotifications((s) => s.markInterestsSeen);

  const load = useCallback(() => {
    getMyItems()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);
  useEffect(load, [load]);

  // Opening this tab clears the interest badge + refreshes (interests land here in Sprint 4).
  useFocusEffect(
    useCallback(() => {
      markInterestsSeen();
      load();
    }, [markInterestsSeen, load]),
  );

  return (
    <Screen title="Мои вещи">
      {items === null ? (
        <View style={styles.list}>
          <MyItemSkeleton />
          <MyItemSkeleton />
          <MyItemSkeleton />
        </View>
      ) : items.length === 0 ? (
        <EmptyState
          title="Пока нет вещей"
          body="Добавь первую, это быстро. Кто-то рядом скажет спасибо."
          cta="Добавить вещь"
          onCta={() => nav.navigate('Upload')}
        />
      ) : (
        <FlatList
          data={items}
          keyExtractor={(it) => String(it.id)}
          renderItem={({ item }) => <MyItemCard item={item} />}
          contentContainerStyle={styles.list}
        />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: space.gutter, gap: 12 },
});
