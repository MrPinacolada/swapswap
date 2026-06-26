import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { getFeed } from '../../api/items';
import { SwipeDeck } from '../../components/feed/SwipeDeck';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { color } from '../../theme';
import type { FeedItem } from '../../types/item';

export function FeedScreen() {
  const [items, setItems] = useState<FeedItem[] | null>(null);

  const load = useCallback(() => {
    getFeed()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);
  useEffect(load, [load]);

  return (
    <Screen title="Рядом">
      {items === null ? (
        <View style={styles.center}>
          <ActivityIndicator color={color.primary} />
        </View>
      ) : items.length === 0 ? (
        <EmptyState
          title="В твоём районе пока тихо"
          body="Зато ты можешь первой добавить вещь. Кто-то рядом точно обрадуется."
        />
      ) : (
        // Right swipe = «беру» → Interest + HOLD (wired in Sprint 3); left = «мимо».
        <SwipeDeck items={items} />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
});
