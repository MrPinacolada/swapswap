import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';

import { ApiClientError } from '../../api/client';
import { getIncomingRequests, getMyDeals, requestItem, withdrawDeal } from '../../api/deals';
import { getFavorites, removeFavorite } from '../../api/favorites';
import { getMissed, reclaimMissed } from '../../api/swipes';
import { AcceptCard } from '../../components/deals/AcceptCard';
import type { AcceptCardHandle } from '../../components/deals/AcceptCard';
import { DealItemSheet } from '../../components/deals/DealItemSheet';
import type { DealItemHandle } from '../../components/deals/DealItemSheet';
import { DealRow } from '../../components/deals/DealRow';
import { KidsWordmark } from '../../components/kids/KidsIdentity';
import { FavoriteCard } from '../../components/favorites/FavoriteCard';
import { FavoriteDetailSheet } from '../../components/favorites/FavoriteDetailSheet';
import type { FavoriteDetailHandle } from '../../components/favorites/FavoriteDetailSheet';
import { MissedRow } from '../../components/favorites/MissedRow';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { Segmented } from '../../components/ui/Segmented';
import { dealRole, isTerminalDeal } from '../../lib/deal';
import { askPushPrimer, canOfferSecondChance } from '../../lib/pushPrimer';
import type { RootStackParamList } from '../../navigation/types';
import { useChatBridge } from '../../store/chat';
import { confirmDialog } from '../../store/dialog';
import { useDeals } from '../../store/deals';
import { useFavoritesSignal } from '../../store/favorites';
import { useFeedSignal } from '../../store/feed';
import { usePoints } from '../../store/points';
import { useTabBarInset } from '../../navigation/FloatingTabBar';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { Deal } from '../../types/deal';
import type { FavoriteItem } from '../../types/favorite';
import type { MissedItem } from '../../types/missed';

type Nav = NativeStackNavigationProp<RootStackParamList>;

export function FavoritesScreen() {
  // Таб-бар лежит поверх экрана стеклом: список уезжает под него, последний ряд дочитывается над ним.
  const tabBarInset = useTabBarInset();
  const nav = useNavigation<Nav>();
  // B-35: the selected segment lives in the deals store so the incoming-request toast can jump
  // straight to «Сделки» from its tap handler (no setState-in-effect, no nav params).
  const tab = useDeals((s) => s.favTab);
  const setTab = useDeals((s) => s.setFavTab);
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
      { key: 'missed' as const, label: 'Мимо' },
    ],
    [pendingCount],
  );
  const detailRef = useRef<FavoriteDetailHandle>(null);
  const dealItemRef = useRef<DealItemHandle>(null); // #3: item sheet from a deal-row photo tap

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
      // D-89: юзер дошёл до избранного — пульс сердца на табе сделал своё, гасим насовсем.
      useFavoritesSignal.getState().stopHintPulse();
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
  // deal:requested / deal:accepted / deal:declined идут МИМО чат-бриджа — их бампает
  // useDeals.listRefreshAt (иначе: «чип есть — список пуст», «выбрали — строка не обновилась»).
  const dealsListAt = useDeals((s) => s.listRefreshAt);
  useEffect(() => {
    if (dealsListAt) loadDeals();
  }, [dealsListAt, loadDeals]);

  // D-129: праймер уведомлений больше НЕ живёт на этом экране и не стреляет по открытию сегмента.
  //
  // Прежняя редакция показывала шторку по входу в «Сделки», ставила флаг `push_primer_shown` ДО
  // показа и независимо от исхода — то есть вся база помечена «показан» при нулевом эффекте
  // (`POST_NOTIFICATIONS` был вырезан из манифеста, системный диалог не появлялся вообще). И
  // стреляла по неверной роли: текст написан под получательницу, а в сегмент чаще заходит
  // отдающая посмотреть свои заявки.
  //
  // Теперь триггер — СОВЕРШЁННОЕ действие с асинхронным ответом (первая заявка, см. `onRequest`),
  // хост живёт соседом навигатора (`PushPrimerHost`), флаг ставится по исходу, ключ новый.

  // D-129, второй шанс. Узкий по построению: только тем, кто отложил (не отказал в ОС), только
  // при живой сделке и не чаще раза в 30 дней, максимум дважды за жизнь — правила держит
  // `decidePrimer`, здесь только повод и форма.
  //
  // Форма — тост-действие, а не шторка. Шторка поверх экрана второй раз читается как «берут на
  // измор»; тост человек может просто не трогать, и тогда ничего не произойдёт вообще. Ни один
  // показ не тратится, пока он не нажал: `askPushPrimer` зовётся из обработчика тапа.
  const secondChanceOffered = useRef(false);
  useEffect(() => {
    if (tab !== 'deals' || secondChanceOffered.current || deals == null) return;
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
  }, [tab, deals, userId, showToast]);

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    Promise.all([
      getFavorites().then(setItems),
      getMyDeals('all').then(setDeals),
      getMissed().then(setMissed),
    ])
      .catch(() => undefined)
      .finally(() => setRefreshing(false));
  }, []);

  const onRequest = useCallback(
    (itemId: number) => {
      requestItem(itemId, 'favorites')
        .then(() => {
          // Первая заявка сделана: корешок в ленте больше не объясняет «хозяйка увидит профиль»
          // (сервер ставит request_hint_seen сам, здесь — защёлка на сессию против гонки refresh).
          useProfile.getState().markRequestHintSeen();
          // Feedback so «Хочу забрать» never feels like a no-op: the request is sent, the item
          // leaves «Сохранённые», and we wait on the owner to accept (then a deal + chat appear).
          showToast('Заявка отправлена. Когда хозяин подтвердит — появится сделка с чатом.');
          loadFavorites();
          loadDeals();
          void usePoints.getState().refresh(); // D-97: заявка заняла баллы → пилюля committed
          // D-129: момент, ради которого праймер и существует. Заявка отправлена, ответ придёт
          // не сейчас и почти наверняка при закрытом приложении — ровно тогда обещание «позовём»
          // и правдиво, и полезно. Роль здесь всегда «беру». Само решение о показе (первый раз,
          // не показывали ли уже, не отказали ли в ОС) принимает store/push.
          void askPushPrimer('first_request', 'taker');
        })
        .catch((e: unknown) => {
          if (e instanceof ApiClientError && e.code === 'profile_name_required') {
            // Owner 2026-07-24: «Хочу забрать» без имени — ведём в профиль, а не просто тостим.
            void confirmDialog({
              title: 'Как тебя зовут?',
              body: e.message,
              confirmLabel: 'В профиль',
              danger: false,
            }).then((go) => {
              if (go) nav.navigate('Tabs', { screen: 'Profile' });
            });
          } else {
            showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
          }
          loadFavorites();
        });
    },
    [loadFavorites, loadDeals, showToast, nav],
  );

  const onRemove = useCallback(
    (itemId: number) => {
      setItems((cur) => (cur ?? []).filter((f) => f.item_id !== itemId));
      removeFavorite(itemId).catch(() => loadFavorites());
    },
    [loadFavorites],
  );

  // B-80: вещь уехала в гардероб — чиним снимок в списке, из которого шторку и открывают.
  // Сервер уже знает (`in_wardrobe` приедет с ближайшим getFavorites), но до перечитывания списка
  // повторное открытие шторки показывало бы «В гардероб» у уже добавленной вещи — ровно тот баг.
  const onSavedToWardrobe = useCallback((itemId: number) => {
    // `null` — список ещё грузится; `?? []` подменил бы загрузку пустым состоянием.
    setItems((cur) =>
      cur == null ? cur : cur.map((f) => (f.item_id === itemId ? { ...f, in_wardrobe: true } : f)),
    );
  }, []);

  const onReclaim = useCallback(
    (itemId: number) => {
      // Optimistic: drop the row immediately, then un-skip on the server. On a race
      // (already taken / no longer available) re-sync from the server so the list is honest.
      setMissed((cur) => (cur ?? []).filter((m) => m.id !== itemId));
      reclaimMissed(itemId)
        .then(() => {
          showToast('Вещь вернулась в ленту.');
          // Bug #4: лента живёт локальным state'ом FeedScreen — без сигнала возвращённая вещь
          // не появлялась до смены фильтра/города, а «лента закончилась» не сбрасывался.
          useFeedSignal.getState().bump();
        })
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
                  showToast('Хозяйка уже приняла заявку — смотри в сделках.');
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

  const renderFavorite = useCallback(
    ({ item }: { item: FavoriteItem }) => (
      <FavoriteCard item={item} onPress={(it) => detailRef.current?.open(it)} />
    ),
    [],
  );

  // Владелец 2026-08-03: «в табе сделок свалены все сделки подряд… делить надо по Забираю и
  // Отдаю». Решение владельца против рекомендации ux-гейта (тот предлагал резать по срочности —
  // «Твой ход» / «Пока ждём»): роль — то, как владелец сам держит эти сделки в голове. Срочность
  // при этом не теряется, её несут чипы в строке («Твой ход», «Хотят забрать» + отсчёт).
  //
  // «Отдаю» первой: отдача — ядро продукта и она двигает главную метрику (вещь у нового хозяина
  // за 72 ч). Завершённые остаются ОТДЕЛЬНОЙ секцией, а не разъезжаются по ролям: истории
  // десятки строк, и раскиданная по двум группам она утопила бы живые сделки под своими хвостами.
  //
  // Осознанно НЕ SectionList и НЕ вложенный сегмент внутри вкладки: на экране уже висит
  // горизонтальный swipe между «Сохранённые/Сделки/Мимо» (B-48), второй конкурирующий жест его
  // сломает, а саб-таб с пустой половиной при 0–5 сделках выглядит поломкой. Поэтому расширяем
  // уже работавший приём с сентинелом (B-37): было 2 бакета, стало 3, теперь 4.
  //
  // D-83 §5.3: детские сделки идут ОДНОЙ своей секцией, а не удваивают «Отдаю»/«Забираю» по
  // слоям — 2×2 живых заголовка над четырьмя строками читаются как таблица, а не как список.
  // Роль внутри детской секции несёт пилюля в строке (тот же приём, что в «Завершённых»).
  //
  // ГРУППИРОВКА, А НЕ ФИЛЬТРАЦИЯ — это условие, а не стилистика. Сделка вне текущего слоя всё
  // равно тикает: AGREED без движения 72 ч гасится воркером, и получатель ловит −0.05 рейтинга
  // (D-22). Спрятать сделку = выписать человеку штраф за бездействие, которого он не совершал.
  const { dealRows, showRoleIn } = useMemo(() => {
    const all = deals ?? [];
    const live = all.filter((d) => !isTerminalDeal(d.status));
    const isKids = (d: Deal) => d.item_group_key === 'KIDS';
    // namesRole — называет ли заголовок роль сам. Где называет, пилюля в строке была бы
    // повтором и съела бы ширину у названия вещи.
    const groups = [
      {
        title: 'Отдаю',
        namesRole: true,
        rows: live.filter((d) => !isKids(d) && dealRole(d, userId) === 'giver'),
      },
      {
        title: 'Забираю',
        namesRole: true,
        rows: live.filter((d) => !isKids(d) && dealRole(d, userId) === 'receiver'),
      },
      { title: 'SWAP Kids', kids: true, namesRole: false, rows: live.filter(isKids) },
      { title: 'Завершённые', namesRole: false, rows: all.filter((d) => isTerminalDeal(d.status)) },
    ].filter((g) => g.rows.length > 0);
    // Заголовок — разделитель, а не украшение: пока группа одна, делить нечего и подписывать
    // нечего. Пустые группы не рендерятся — без заглушек вида «здесь пока пусто».
    const headed = groups.length >= 2;
    const roleIds = new Set(
      groups.filter((g) => !headed || !g.namesRole).flatMap((g) => g.rows.map((d) => d.id)),
    );
    return {
      dealRows: headed
        ? groups.flatMap<Deal | { header: string; kids?: boolean }>((g) => [
            { header: g.title, kids: g.kids },
            ...g.rows,
          ])
        : ((groups[0]?.rows ?? []) as (Deal | { header: string; kids?: boolean })[]),
      showRoleIn: (d: Deal) => roleIds.has(d.id),
    };
  }, [deals, userId]);

  const renderDealRow = useCallback(
    ({ item, index }: { item: Deal | { header: string; kids?: boolean }; index: number }) =>
      'header' in item ? (
        // Первый заголовок стоит вплотную к сегментам — лишний воздух сверху только у следующих.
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

  const renderMissed = useCallback(
    ({ item }: { item: MissedItem }) => <MissedRow item={item} onReclaim={onReclaim} />,
    [onReclaim],
  );

  const refreshControl = (
    <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={color.primary} />
  );

  // B-48: horizontal swipe anywhere on the screen switches segments (in addition to tapping the
  // tab). activeOffsetX → only a clearly-HORIZONTAL drag claims the gesture; failOffsetY → a
  // vertical drag yields to the list scroll / pull-to-refresh, so it never fights the FlatList.
  // runOnJS lets onEnd call the store setter directly. A switch needs a real fling (distance OR
  // speed); no-op past the edges. Depends on `tab` (recreates on change — only onEnd is used).
  const swipeTabs = useMemo(() => {
    const order = ['saved', 'deals', 'missed'] as const;
    const step = (dir: 1 | -1) => {
      const next = order[order.indexOf(tab) + dir];
      if (next) setTab(next);
    };
    return Gesture.Pan()
      .activeOffsetX([-20, 20])
      .failOffsetY([-15, 15])
      .runOnJS(true)
      .onEnd((e) => {
        if (e.translationX <= -40 || e.velocityX <= -500) step(1); // left → next
        else if (e.translationX >= 40 || e.velocityX >= 500) step(-1); // right → prev
      });
  }, [tab, setTab]);

  return (
    <Screen title="Избранное">
      <GestureDetector gesture={swipeTabs}>
        <View style={styles.body}>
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
            contentContainerStyle={[styles.list, { paddingBottom: space.gutter + tabBarInset }]}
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
            data={dealRows}
            keyExtractor={(item) => ('header' in item ? `h:${item.header}` : String(item.id))}
            renderItem={renderDealRow}
            contentContainerStyle={[styles.list, { paddingBottom: space.gutter + tabBarInset }]}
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
          contentContainerStyle={[styles.list, { paddingBottom: space.gutter + tabBarInset }]}
          refreshControl={refreshControl}
        />
      )}
        </View>
      </GestureDetector>

      <FavoriteDetailSheet
        ref={detailRef}
        onRequest={onRequest}
        onRemove={onRemove}
        onSavedToWardrobe={onSavedToWardrobe}
      />
      <DealItemSheet ref={dealItemRef} />
      <AcceptCard
        ref={acceptRef}
        onResolved={loadDeals}
        onOpenProfile={(userId) => nav.navigate('PublicProfile', { userId })}
      />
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
  // B-48: fills the Screen content area so the swipe gesture covers the whole screen and the
  // FlatList still gets its bounded height (same flex context it had directly under Screen).
  body: { flex: 1 },
  segmentWrap: { paddingHorizontal: space.gutter, paddingBottom: 12 },
  list: { padding: space.gutter, paddingTop: 4, gap: 12 },
  // Тонкая подпись группы, а не «бэнд» энтерпрайз-CRM: тот же вес, что был у B-37-разделителя.
  dealHeader: { fontFamily: font.medium, fontSize: 13, color: color.muted, paddingBottom: 2 },
  // Детская подпись — вордмарк вместо текста. Кегль 14 против 13 у соседей: держим ту же
  // тихую высоту строки, отличается только цвет. Громкость берём цветом, а не размером.
  dealHeaderKids: { alignSelf: 'flex-start', paddingBottom: 2 },
  dealHeaderNext: { paddingTop: 10 },
  loading: { flex: 1, alignItems: 'center', justifyContent: 'center' },
});
