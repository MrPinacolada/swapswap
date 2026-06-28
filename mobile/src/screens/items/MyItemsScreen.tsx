import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useState } from 'react';
import { FlatList, StyleSheet, View } from 'react-native';

import { getMyItems } from '../../api/items';
import { MyItemCard } from '../../components/items/MyItemCard';
import { MyItemSkeleton } from '../../components/items/MyItemSkeleton';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import type { RootStackParamList } from '../../navigation/types';
import { space } from '../../theme';
import type { Item } from '../../types/item';

export function MyItemsScreen() {
  // B-12: now a pushed root screen (from Профиль / the upload done-state), not a tab. The empty-CTA
  // opens the Upload modal, which also lives in the root stack.
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const [items, setItems] = useState<Item[] | null>(null);

  const load = useCallback(() => {
    getMyItems()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);
  useEffect(load, [load]);

  // Refresh on focus (statuses change as deals progress).
  useFocusEffect(load);

  return (
    <Screen title="Мои вещи" onBack={() => nav.goBack()}>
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
          // B-12: pops back to the tabs and selects «Отдать» (the upload tab); from a pushed screen
          // a nested-navigate is how we cross from this drill-in to a top-level tab.
          onCta={() => nav.navigate('Tabs', { screen: 'Give' })}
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
