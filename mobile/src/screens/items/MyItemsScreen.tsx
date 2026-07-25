import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { FlatList, RefreshControl, StyleSheet, View } from 'react-native';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import { deleteItem, getMyItems, resubmitItem, respondHandoff } from '../../api/items';
import { CategoryPicker } from '../../components/category/CategoryPicker';
import { MyItemCard } from '../../components/items/MyItemCard';
import { MyItemSkeleton } from '../../components/items/MyItemSkeleton';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { MAX_PHOTOS, pickItemPhotos } from '../../lib/pickItemPhotos';
import type { RootStackParamList } from '../../navigation/types';
import { useDeals } from '../../store/deals';
import { useToast } from '../../store/toast';
import { color, space } from '../../theme';
import type { Category, CategoryCatalog } from '../../types/category';
import type { HandoffChoice, Item } from '../../types/item';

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
  // D-44: category catalog (for the picker + resolving the suggested-group label), the open picker
  // target, and the per-item pending pick (select-then-commit — the CTA on the card sends it).
  const [catalog, setCatalog] = useState<CategoryCatalog | null>(null);
  const [catPicker, setCatPicker] = useState<{ item: Item; group: string | null } | null>(null);
  const [pickedCat, setPickedCat] = useState<Record<number, Category>>({});

  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => {
    getMyItems()
      .then(setItems)
      .catch(() => setItems([]));
  }, []);
  useEffect(load, [load]);

  // #25: pull-to-refresh — statuses change out-of-band (moderation verdict, a deal progressing),
  // so a manual pull is the expected reassurance gesture. Keeps the prior list on a transient fail.
  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      setItems(await getMyItems());
    } catch {
      // keep the current list — a failed refresh shouldn't blank the screen
    } finally {
      setRefreshing(false);
    }
  }, []);
  useEffect(() => {
    getCategories()
      .then(setCatalog)
      .catch(() => undefined);
  }, []);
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

  // PR-3: resolve the moderator-suggested ATOMIC (suggested_category_key) against the catalog —
  // powers the one-tap accept («Похоже, это Шорты») + the picker pre-select.
  const suggestedCat = useCallback(
    (item: Item) =>
      item.suggested_category_key
        ? (catalog?.categories.find((c) => c.key === item.suggested_category_key) ?? null)
        : null,
    [catalog],
  );

  // D-44: category-mismatch recovery. «Сменить категорию» opens the shared picker (pre-scrolled to
  // the moderator-suggested group); a pick stages a pending category; the card's CTA commits it.
  // PR-3: with an atomic suggestion the picker pre-scopes to ITS group (suggested_group may be
  // null on the atomic-kind reject) and pre-selects it.
  const onOpenCategoryPicker = useCallback(
    (item: Item) => {
      setCatPicker({ item, group: item.suggested_group ?? suggestedCat(item)?.group_key ?? null });
    },
    [suggestedCat],
  );

  const onCommitCategory = useCallback(
    async (item: Item) => {
      // PR-3 one-tap accept: no explicit pick → commit the moderator-suggested atomic as-is.
      const cat = pickedCat[item.id] ?? suggestedCat(item);
      if (!cat) return;
      setBusyItemId(item.id);
      try {
        await resubmitItem(item.id, { categoryId: cat.id });
        setPickedCat((prev) => {
          const next = { ...prev };
          delete next[item.id];
          return next;
        });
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
    [pickedCat, suggestedCat, showToast, load],
  );

  const groupName = useCallback(
    (key: string | null) => catalog?.groups.find((g) => g.key === key)?.name ?? null,
    [catalog],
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

  // D-51 §6 off-ramp: owner replies to the charity/keep/remove offer. Backend 409s if a favorite/
  // request landed after the offer → re-surface. Charity copy is truthful (no transfer happened yet).
  const onHandoff = useCallback(
    (item: Item, choice: HandoffChoice) => {
      setBusyItemId(item.id);
      respondHandoff(item.id, choice)
        .then(() => {
          if (choice === 'charity') showToast('Записали. Свяжемся, когда заработает передача.');
          else if (choice === 'remove') {
            setItems((cur) => (cur ?? []).filter((it) => it.id !== item.id));
            showToast('Убрали из ленты.');
            return;
          }
          load(); // keep / charity → reflect the new state
        })
        .catch((e: unknown) => {
          const code = (e as { code?: string } | null)?.code;
          showToast(
            code === 'someone_responded'
              ? 'Кажется, кто-то откликнулся! Вещь снова в ленте.'
              : 'Не получилось. Попробуй ещё раз.',
          );
          load(); // resync — the offer may have been consumed
        })
        .finally(() => setBusyItemId(null));
    },
    [showToast, load],
  );

  const renderItem = useCallback(
    ({ item }: { item: Item }) => (
      <MyItemCard
        item={item}
        busy={busyItemId === item.id}
        onResubmit={onResubmit}
        onClarify={onClarify}
        onDelete={onDelete}
        onOpenDeals={onOpenDeals}
        onHandoff={onHandoff}
        onOpenCategoryPicker={onOpenCategoryPicker}
        onCommitCategory={onCommitCategory}
        pickedCategoryName={pickedCat[item.id]?.name ?? null}
        suggestedGroupName={groupName(item.suggested_group)}
        suggestedCategoryName={suggestedCat(item)?.name ?? null}
      />
    ),
    [
      busyItemId,
      onResubmit,
      onClarify,
      onDelete,
      onOpenDeals,
      onHandoff,
      onOpenCategoryPicker,
      onCommitCategory,
      pickedCat,
      groupName,
      suggestedCat,
    ],
  );

  return (
    <Screen title="Моя одежда" onBack={() => nav.goBack()}>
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
          // iOS: инпут уточнения внутри карточки (MyItemCard) не должен нырять под клавиатуру
          automaticallyAdjustKeyboardInsets
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={color.primary} />
          }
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

      <CategoryPicker
        visible={catPicker != null}
        catalog={catalog}
        selectedId={
          catPicker
            ? (pickedCat[catPicker.item.id]?.id ?? suggestedCat(catPicker.item)?.id ?? null)
            : null
        }
        scrollToGroup={catPicker?.group ?? null}
        onSelect={(c) => {
          if (catPicker) setPickedCat((prev) => ({ ...prev, [catPicker.item.id]: c }));
        }}
        onClose={() => setCatPicker(null)}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: space.gutter, gap: 12 },
});
