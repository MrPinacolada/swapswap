import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { FlatList, StyleSheet, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { deleteItem, getMyItems, resubmitItem } from '../../api/items';
import { MyItemCard } from '../../components/items/MyItemCard';
import { MyItemSkeleton } from '../../components/items/MyItemSkeleton';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { MAX_PHOTOS, pickItemPhotos } from '../../lib/pickItemPhotos';
import type { RootStackParamList } from '../../navigation/types';
import { useDeals } from '../../store/deals';
import { useToast } from '../../store/toast';
import { space } from '../../theme';
import type { Item } from '../../types/item';

export function MyItemsScreen() {
  // B-12: a pushed root screen (from Профиль / the upload done-state), not a tab.
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const [items, setItems] = useState<Item[] | null>(null);
  const [busy, setBusy] = useState(false);
  // B-53: per-card busy — the clarify CTA shows a spinner on ITS card only (and double-taps
  // can't burn a second non-refundable resubmit attempt).
  const [busyItemId, setBusyItemId] = useState<number | null>(null);
  const showToast = useToast((s) => s.show);
  const confirmRef = useRef<BottomSheetModal>(null);
  const pendingDelete = useRef<Item | null>(null);

  const load = useCallback(() => {
    getMyItems()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);
  useEffect(load, [load]);
  // Refresh on focus (statuses change as deals progress).
  useFocusEffect(load);

  // B-39: «Исправить и отправить снова» / «Пересними» → pick fresh photos → resubmit (→ PENDING).
  const onResubmit = useCallback(
    async (item: Item) => {
      const { photos, skippedBig, canceled } = await pickItemPhotos(MAX_PHOTOS);
      if (canceled) return;
      if (!photos.length) {
        showToast(skippedBig ? 'Фото больше 8 МБ, выбери полегче.' : 'Не получилось открыть фото.');
        return;
      }
      setBusyItemId(item.id);
      try {
        await resubmitItem(item.id, { photos });
        showToast('Отправили на повторную проверку.');
        load();
      } catch {
        showToast('Не получилось. Попробуй ещё раз.');
      } finally {
        setBusyItemId(null);
      }
    },
    [showToast, load],
  );

  // B-53: clarify tap-chip / «Другая вещь…» → text-only resubmit (photos untouched); the backend
  // re-runs moderation focused on the named item. Server 422s carry friendly copy (bad label /
  // attempts limit) — surface them as-is.
  const onClarify = useCallback(
    async (item: Item, label: string) => {
      setBusyItemId(item.id);
      try {
        await resubmitItem(item.id, { clarifyLabel: label });
        showToast('Отправили на проверку. Обычно меньше минуты.');
        load();
      } catch (e) {
        showToast(
          e instanceof ApiClientError && e.message ? e.message : 'Не получилось. Попробуй ещё раз.',
        );
      } finally {
        setBusyItemId(null);
      }
    },
    [showToast, load],
  );

  // B-39: kebab «Удалить» → confirm sheet → delete (backend cascade-releases any live request).
  const onDelete = useCallback((item: Item) => {
    pendingDelete.current = item;
    confirmRef.current?.present();
  }, []);

  const confirmDelete = useCallback(() => {
    const item = pendingDelete.current;
    if (!item) return;
    setBusy(true);
    deleteItem(item.id)
      .then(() => {
        confirmRef.current?.dismiss();
        setItems((cur) => (cur ?? []).filter((it) => it.id !== item.id));
        showToast('Вещь удалена.');
      })
      .catch(() => showToast('Не получилось удалить. Попробуй ещё раз.'))
      .finally(() => setBusy(false));
  }, [showToast]);

  // B-39: a card already in a deal funnels to «Сделки» (no destructive action here — the deal-cancel
  // flow owns that). Jump the «Избранное» segment (B-35 pattern) + navigate to the tab.
  const onOpenDeals = useCallback(() => {
    useDeals.getState().setFavTab('deals');
    nav.navigate('Tabs', { screen: 'Favorites' });
  }, [nav]);

  const renderItem = useCallback(
    ({ item }: { item: Item }) => (
      <MyItemCard
        item={item}
        busy={busyItemId === item.id}
        onResubmit={onResubmit}
        onClarify={onClarify}
        onDelete={onDelete}
        onOpenDeals={onOpenDeals}
      />
    ),
    [busyItemId, onResubmit, onClarify, onDelete, onOpenDeals],
  );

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
          // B-12: pops back to the tabs and selects «Отдать» (the upload tab).
          onCta={() => nav.navigate('Tabs', { screen: 'Give' })}
        />
      ) : (
        <FlatList
          data={items}
          keyExtractor={(it) => String(it.id)}
          renderItem={renderItem}
          contentContainerStyle={styles.list}
        />
      )}

      <ConfirmSheet
        ref={confirmRef}
        title="Удалить вещь?"
        body="Это действие нельзя отменить. Фото и описание будут удалены."
        primaryLabel="Да, удалить"
        cancelLabel="Отмена"
        onConfirm={confirmDelete}
        busy={busy}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: space.gutter, gap: 12 },
});
