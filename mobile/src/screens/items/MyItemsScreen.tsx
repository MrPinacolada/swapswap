import { useNavigation } from '@react-navigation/native';
import type { NavigationProp } from '@react-navigation/native';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, StyleSheet, View } from 'react-native';

import { getMyItems } from '../../api/items';
import { MyItemCard } from '../../components/items/MyItemCard';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import type { TabParamList } from '../../navigation/types';
import { color, space } from '../../theme';
import type { Item } from '../../types/item';

export function MyItemsScreen() {
  const nav = useNavigation<NavigationProp<TabParamList>>();
  const [items, setItems] = useState<Item[] | null>(null);

  const load = useCallback(() => {
    getMyItems()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);
  useEffect(load, [load]);

  return (
    <Screen title="Мои вещи">
      {items === null ? (
        <View style={styles.center}>
          <ActivityIndicator color={color.primary} />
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
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  list: { padding: space.gutter, gap: 12 },
});
