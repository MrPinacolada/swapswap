import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, RefreshControl, StyleSheet, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { getIncomingRequests, getMyDeals, withdrawDeal } from '../../api/deals';
import { AcceptCard } from '../../components/deals/AcceptCard';
import type { AcceptCardHandle } from '../../components/deals/AcceptCard';
import { DealItemSheet } from '../../components/deals/DealItemSheet';
import type { DealItemHandle } from '../../components/deals/DealItemSheet';
import { DealRow } from '../../components/deals/DealRow';
import { KidsWordmark } from '../../components/kids/KidsIdentity';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { dealRole } from '../../lib/deal';
import { dealRowKey, groupDeals } from '../../lib/dealGroups';
import type { DealListRow } from '../../lib/dealGroups';
import { askPushPrimer, canOfferSecondChance } from '../../lib/pushPrimer';
import type { RootStackParamList } from '../../navigation/types';
import { useChatBridge } from '../../store/chat';
import { confirmDialog } from '../../store/dialog';
import { useDeals } from '../../store/deals';
import { useFeedSignal } from '../../store/feed';
import { usePoints } from '../../store/points';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { Deal } from '../../types/deal';

type Nav = NativeStackNavigationProp<RootStackParamList>;

/**
 * «Свопы»: список сделок своим стек-экраном (примерка favorites-2026-09-15 §4б/§4в). Содержимое
 * равно прежней вкладке «Сделки» в «Избранном»: те же группы «Отдаю / Забираю / SWAP Kids /
 * Завершённые» (`lib/dealGroups`), те же строки, accept-карточка и шторка вещи; завершённые
 * раскрыты, как и были. В «Избранном» от сделок остался лоток с пилюлей ходов за тобой, тап по
 * нему ведёт сюда.
 */
export function SwapsScreen() {
  const nav = useNavigation<Nav>();
  const showToast = useToast((s) => s.show);
  const userId = useProfile((s) => s.userId);
  const wsStatus = useChatBridge((s) => s.status);
  const reconcile = useDeals((s) => s.reconcile);
  const acceptRef = useRef<AcceptCardHandle>(null);
  const dealItemRef = useRef<DealItemHandle>(null); // #3: item sheet from a deal-row photo tap

  const [deals, setDeals] = useState<Deal[] | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadDeals = useCallback(() => {
    // B-37: «all» keeps finished deals (COMPLETED/CANCELLED) in the list; they sink below a divider.
    getMyDeals('all')
      .then((rows) => {
        setDeals(rows);
        // D-110: сервер — источник правды по непрочитанному. Сверка нужна, потому что живой бамп
        // по WS локальный: счётчик, погашенный со второго устройства, иначе завис бы здесь.
        useDeals.getState().reconcileUnread(rows);
      })
      .catch(() => setDeals([]));
  }, []);

  useFocusEffect(
    useCallback(() => {
      loadDeals();
    }, [loadDeals]),
  );

  // Realtime: a deal status changed (giver_confirmed / completed / disputed) → refresh the list.
  useEffect(() => {
    if (wsStatus) loadDeals();
  }, [wsStatus, loadDeals]);
  // deal:requested / deal:accepted / deal:declined идут МИМО чат-бриджа — их бампает
  // useDeals.listRefreshAt (иначе: «чип есть — список пуст», «выбрали — строка не обновилась»).
  const dealsListAt = useDeals((s) => s.listRefreshAt);
  useEffect(() => {
    if (dealsListAt) loadDeals();
  }, [dealsListAt, loadDeals]);

  // D-129, второй шанс праймера уведомлений. Узкий по построению: только тем, кто отложил (не
  // отказал в ОС), только при живой сделке и не чаще раза в 30 дней, максимум дважды за жизнь —
  // правила держит `decidePrimer`, здесь только повод и форма.
  //
  // Форма — тост-действие, а не шторка. Шторка поверх экрана второй раз читается как «берут на
  // измор»; тост человек может просто не трогать, и тогда ничего не произойдёт вообще. Ни один
  // показ не тратится, пока он не нажал: `askPushPrimer` зовётся из обработчика тапа.
  const secondChanceOffered = useRef(false);
  useEffect(() => {
    if (secondChanceOffered.current || deals == null) return;
    const live = deals.find(
      (d) => d.status === 'REQUESTED' || d.status === 'AGREED' || d.status === 'GIVER_CONFIRMED',
    );
    if (!live) return;
    secondChanceOffered.current = true; // одна попытка на монтирование, дальше решает стор
    void canOfferSecondChance(true).then((offer) => {
      if (!offer) return;
      const role = dealRole(live, userId) === 'giver' ? 'giver' : 'taker';
      showToast('Включить уведомления по сделкам?', {
        variant: 'action',
        onPress: () => void askPushPrimer('second_chance', role),
      });
    });
  }, [deals, userId, showToast]);

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    getMyDeals('all')
      .then(setDeals)
      .catch(() => undefined)
      .finally(() => setRefreshing(false));
  }, []);

  // T1d (D-97): отзыв своей заявки до принятия — без последствий (холда не было, рейтинг цел).
  const onWithdraw = useCallback(
    (deal: Deal) => {
      void confirmDialog({
        title: 'Отменить заявку?',
        body: 'Вещь вернётся в ленту, баллы останутся при тебе.',
        confirmLabel: 'Отменить заявку',
        cancelLabel: 'Оставить',
      }).then((yes) => {
        if (yes) {
          withdrawDeal(deal.id)
            .then(() => {
              showToast('Заявка отменена.');
              loadDeals();
              // Копия алерта обещает «вещь вернётся в ленту» — без бампа лента (локальный
              // state FeedScreen) не узнала бы об этом до смены фильтра (паттерн Bug #4).
              useFeedSignal.getState().bump();
              // Пилюля «занято заявками» на карте баланса — освободили резерв (D-97).
              void usePoints.getState().refresh();
            })
            .catch((e: unknown) => {
              if (e instanceof ApiClientError && e.status === 409) {
                // Гонка: хозяйка успела принять — это уже сделка, отзыв не работает.
                showToast('Хозяйка уже приняла заявку, теперь это сделка.');
              } else {
                showToast('Не получилось. Попробуй ещё раз.');
              }
              loadDeals();
            });
        }
      });
    },
    [loadDeals, showToast],
  );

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

  const { dealRows, showRoleIn } = useMemo(() => groupDeals(deals, userId), [deals, userId]);

  const renderDealRow = useCallback(
    ({ item, index }: { item: DealListRow; index: number }) =>
      'header' in item ? (
        // Первый заголовок стоит вплотную к шапке — лишний воздух сверху только у следующих.
        // Детская секция подписана вордмарком: слой уже имеет свой визуал в ленте и на загрузке,
        // и подписывать его нейтральным серым — значит рассказать про слой, но не показать его.
        item.kids ? (
          <View style={[styles.dealHeaderKids, index > 0 && styles.dealHeaderNext]}>
            <KidsWordmark size={14} />
          </View>
        ) : (
          <Text style={[styles.dealHeader, index > 0 && styles.dealHeaderNext]}>{item.header}</Text>
        )
      ) : (
        <DealRow
          deal={item}
          userId={userId}
          showRole={showRoleIn(item)}
          onPress={openDeal}
          onPressPhoto={(d) => dealItemRef.current?.open(d)}
          onWithdraw={onWithdraw}
        />
      ),
    [userId, openDeal, showRoleIn, onWithdraw],
  );

  return (
    <Screen title="Свопы" onBack={() => nav.goBack()}>
      {deals === null ? (
        <View style={styles.loading}>
          <ActivityIndicator color={color.primary} />
        </View>
      ) : deals.length === 0 ? (
        <EmptyState
          title="Активных сделок пока нет"
          body="Когда договоришься о вещи, она появится здесь, с чатом и подтверждением передачи."
        />
      ) : (
        <FlatList
          data={dealRows}
          keyExtractor={dealRowKey}
          renderItem={renderDealRow}
          contentContainerStyle={styles.list}
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={color.primary} />
          }
        />
      )}

      <DealItemSheet ref={dealItemRef} />
      <AcceptCard
        ref={acceptRef}
        onResolved={loadDeals}
        onOpenProfile={(id) => nav.navigate('PublicProfile', { userId: id })}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  // Пушнутый экран: таб-бара под ним нет, нижний отступ только gutter.
  list: { padding: space.gutter, paddingTop: 4, gap: 12 },
  // Тонкая подпись группы, а не «бэнд» энтерпрайз-CRM: тот же вес, что был у B-37-разделителя.
  dealHeader: { fontFamily: font.medium, fontSize: 13, color: color.muted, paddingBottom: 2 },
  // Детская подпись — вордмарк вместо текста. Кегль 14 против 13 у соседей: держим ту же
  // тихую высоту строки, отличается только цвет. Громкость берём цветом, а не размером.
  dealHeaderKids: { alignSelf: 'flex-start', paddingBottom: 2 },
  dealHeaderNext: { paddingTop: 10 },
  loading: { flex: 1, alignItems: 'center', justifyContent: 'center' },
});
