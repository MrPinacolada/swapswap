import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { getIncomingRequests, getMyDeals, requestItem } from '../../api/deals';
import { getFavorites, removeFavorite } from '../../api/favorites';
import { getMissed, reclaimMissed } from '../../api/swipes';
import { AcceptCard } from '../../components/deals/AcceptCard';
import type { AcceptCardHandle } from '../../components/deals/AcceptCard';
import { DealRow } from '../../components/deals/DealRow';
import { FavoriteCard } from '../../components/favorites/FavoriteCard';
import { FavoriteDetailSheet } from '../../components/favorites/FavoriteDetailSheet';
import type { FavoriteDetailHandle } from '../../components/favorites/FavoriteDetailSheet';
import { MissedRow } from '../../components/favorites/MissedRow';
import { PushPrePrompt } from '../../components/push/PushPrePrompt';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { Segmented } from '../../components/ui/Segmented';
import { registerForPush } from '../../lib/registerForPush';
import type { RootStackParamList } from '../../navigation/types';
import { useChatBridge } from '../../store/chat';
import { useDeals } from '../../store/deals';
import { useFavoritesSignal } from '../../store/favorites';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, space } from '../../theme';
import type { Deal } from '../../types/deal';
import type { FavoriteItem } from '../../types/favorite';
import type { MissedItem } from '../../types/missed';

type Tab = 'saved' | 'deals' | 'missed';
type Nav = NativeStackNavigationProp<RootStackParamList>;

// Soft-ask the push rationale once per app session, the first time the user opens «Активные
// сделки» (where a push actually helps). Module-scoped so it survives screen remounts but
// resets on a cold start. Persisted-once across launches waits on a storage layer, not a
// dependency yet (best-effort, D-10).
let pushPrePromptShown = false;


export function FavoritesScreen() {
  const nav = useNavigation<Nav>();
  const [tab, setTab] = useState<Tab>('saved');
  const showToast = useToast((s) => s.show);
  const userId = useProfile((s) => s.userId);
  const refreshAt = useFavoritesSignal((s) => s.refreshAt);
  const wsStatus = useChatBridge((s) => s.status);
  const reconcile = useDeals((s) => s.reconcile);
  const pendingCount = useDeals((s) => s.pending.length);
  const acceptRef = useRef<AcceptCardHandle>(null);
  // Push-less reminder (D-39): a count pill on «Сделки» so a postponed «Хотят забрать» request
  // (the accept-card is dismissable) stays visible on return — see B-06 note on the short label.
  const segments = useMemo(
    () => [
      { key: 'saved' as const, label: 'Сохранённые' },
      { key: 'deals' as const, label: 'Сделки', badge: pendingCount },
      { key: 'missed' as const, label: 'Пропущенные' },
    ],
    [pendingCount],
  );
  const pushPromptRef = useRef<BottomSheetModal>(null);
  const detailRef = useRef<FavoriteDetailHandle>(null);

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

  // --- Missed (last 10 left-swipes still inside the 72h reclaim window) -----------------
  const [missed, setMissed] = useState<MissedItem[] | null>(null);

  const loadMissed = useCallback(() => {
    getMissed()
      .then(setMissed)
      .catch(() => setMissed([]));
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadFavorites();
      loadDeals();
      loadMissed();
    }, [loadFavorites, loadDeals, loadMissed]),
  );

  // Realtime: an item came back (item:available) → refresh favorites; a deal status changed
  // (giver_confirmed / completed / disputed) → refresh the deals list.
  useEffect(() => {
    if (refreshAt) loadFavorites();
  }, [refreshAt, loadFavorites]);
  useEffect(() => {
    if (wsStatus) loadDeals();
  }, [wsStatus, loadDeals]);

  // First time the user opens «Активные сделки» (where a push is genuinely useful) → soft-ask
  // the push rationale once. `present()` is an imperative sheet method (not React state), so
  // it's safe in an effect body — same pattern as FeedScreen's geo pre-prompt.
  useEffect(() => {
    if (pushPrePromptShown || tab !== 'deals') return;
    pushPrePromptShown = true;
    pushPromptRef.current?.present();
  }, [tab]);

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    Promise.all([
      getFavorites().then(setItems),
      getMyDeals('active').then(setDeals),
      getMissed().then(setMissed),
    ])
      .catch(() => undefined)
      .finally(() => setRefreshing(false));
  }, []);

  const onRequest = useCallback(
    (itemId: number) => {
      requestItem(itemId)
        .then(() => {
          // Feedback so «Хочу забрать» never feels like a no-op: the request is sent, the item
          // leaves «Сохранённые», and we wait on the owner to accept (then a deal + chat appear).
          showToast('Заявка отправлена. Когда хозяин подтвердит — появится сделка с чатом.');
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

  const onReclaim = useCallback(
    (itemId: number) => {
      // Optimistic: drop the row immediately, then un-skip on the server. On a race
      // (already taken / no longer available) re-sync from the server so the list is honest.
      setMissed((cur) => (cur ?? []).filter((m) => m.id !== itemId));
      reclaimMissed(itemId)
        .then(() => showToast('Вещь вернулась в ленту.'))
        .catch((e: unknown) => {
          if (e instanceof ApiClientError && e.status === 404) {
            showToast('Эту вещь уже забрали.');
          } else if (e instanceof ApiClientError && e.status === 409) {
            showToast('Вещь уже недоступна.');
          } else {
            showToast('Не получилось. Попробуй ещё раз.');
          }
          loadMissed();
        });
    },
    [loadMissed, showToast],
  );

  const onAllowPush = useCallback(() => {
    pushPromptRef.current?.dismiss();
    // Best-effort registration. The real OS dialog + native token fetch fire inside
    // registerForPush() once the push SDK is wired (D-10); until then this is a no-op.
    void registerForPush();
  }, []);

  const onNotNowPush = useCallback(() => {
    pushPromptRef.current?.dismiss();
  }, []);

  const openDeal = useCallback(
    (deal: Deal) => {
      // B-16/B-18: a pending request has no chat yet. The giver tapping the «Хотят забрать» row
      // re-fetches the live request and opens the accept-card IMPERATIVELY (present() must run in
      // this gesture frame — fired from an effect it's dropped on this stack).
      if (deal.status === 'REQUESTED') {
        void getIncomingRequests()
          .then((reqs) => {
            reconcile(reqs); // keep the badge honest (drops it if gone server-side)
            const match = reqs.find((r) => r.deal_id === deal.id);
            if (match) acceptRef.current?.open(match);
          })
          .catch(() => undefined);
        return;
      }
      nav.navigate('DealChat', { deal });
    },
    [nav, reconcile],
  );

  const renderFavorite = useCallback(
    ({ item }: { item: FavoriteItem }) => (
      <FavoriteCard item={item} onPress={(it) => detailRef.current?.open(it)} />
    ),
    [],
  );

  const renderDeal = useCallback(
    ({ item }: { item: Deal }) => <DealRow deal={item} userId={userId} onPress={openDeal} />,
    [userId, openDeal],
  );

  const renderMissed = useCallback(
    ({ item }: { item: MissedItem }) => <MissedRow item={item} onReclaim={onReclaim} />,
    [onReclaim],
  );

  const refreshControl = (
    <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={color.primary} />
  );

  return (
    <Screen title="Избранное">
      <View style={styles.segmentWrap}>
        <Segmented options={segments} value={tab} onChange={setTab} />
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
            renderItem={renderFavorite}
            contentContainerStyle={styles.list}
            refreshControl={refreshControl}
          />
        )
      ) : tab === 'deals' ? (
        deals === null ? (
          <Loading />
        ) : deals.length === 0 ? (
          <EmptyState
            title="Активных сделок пока нет"
            body="Когда договоришься о вещи, она появится здесь, с чатом и подтверждением передачи."
          />
        ) : (
          <FlatList
            data={deals}
            keyExtractor={(d) => String(d.id)}
            renderItem={renderDeal}
            contentContainerStyle={styles.list}
            refreshControl={refreshControl}
          />
        )
      ) : missed === null ? (
        <Loading />
      ) : missed.length === 0 ? (
        <EmptyState
          title="Пропущенных вещей нет"
          body="Если свайпнешь мимо, вещи появятся здесь на 72 часа."
        />
      ) : (
        <FlatList
          data={missed}
          keyExtractor={(m) => String(m.id)}
          renderItem={renderMissed}
          contentContainerStyle={styles.list}
          refreshControl={refreshControl}
        />
      )}

      <PushPrePrompt ref={pushPromptRef} onAllow={onAllowPush} onNotNow={onNotNowPush} />
      <FavoriteDetailSheet ref={detailRef} onRequest={onRequest} onRemove={onRemove} />
      <AcceptCard ref={acceptRef} onResolved={loadDeals} />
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
