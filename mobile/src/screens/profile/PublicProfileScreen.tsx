import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, StyleSheet, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import type { UserReportReason } from '../../api/users';
import {
  blockUser,
  getPublicProfile,
  getPublicProfileItems,
  PROFILE_ITEMS_PAGE_SIZE,
  reportUser,
} from '../../api/users';
import { FeedCard } from '../../components/feed/FeedCard';
import { FeedCardSkeleton } from '../../components/feed/FeedCardSkeleton';
import { ServiceBadge } from '../../components/ui/ServiceBadge';
import { ItemPreviewSheet } from '../../components/items/ItemPreviewSheet';
import type { ItemPreviewHandle } from '../../components/items/ItemPreviewSheet';
import { ReportUserSheet } from '../../components/profile/ReportUserSheet';
import { EmptyState } from '../../components/ui/EmptyState';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { trustLine } from '../../lib/format';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog } from '../../store/dialog';
import { useFeedSignal } from '../../store/feed';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { FeedItem } from '../../types/item';
import type { PublicProfile } from '../../types/user';
import {
  appendUniquePage,
  canLoadMore,
  givingSectionLabel,
  isLastPage,
  profileGridState,
  profileHeadState,
} from './profileItems';

type Nav = NativeStackNavigationProp<RootStackParamList, 'PublicProfile'>;

/** #41: another participant's public profile — «зайти в профиль человека, увидеть что ещё отдаёт».
 * Header (avatar · name · ★rating·N сделок, newcomer framed warmly) + a 2-col grid of their ACTIVE
 * items. Strict-whitelist data (no bio/geo/phone). A hidden/deleted profile → the «недоступен» state.
 *
 * B-86: шапка и грид грузятся РАЗНЫМИ запросами и живут каждый в своём состоянии — правила в
 * ./profileItems (под тестом). Раньше состояние было одно на двоих, и из этого росли оба бага:
 * отказ сети выдавался за «у человека ничего нет», а быстрый ответ списка успевал мигнуть
 * «Без имени» вместо настоящего имени. */
export function PublicProfileScreen() {
  const nav = useNavigation<Nav>();
  const { userId } = useRoute<RouteProp<RootStackParamList, 'PublicProfile'>>().params;
  const [profile, setProfile] = useState<PublicProfile | null>(null);
  const [items, setItems] = useState<FeedItem[] | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [profileFailed, setProfileFailed] = useState(false);
  const [itemsFailed, setItemsFailed] = useState(false);
  // B-86: индикатор догрузки рисуется по СОСТОЯНИЮ, а отсечка «запрос уже летит» читается по
  // РЕФУ ниже: onEndReached стреляет пачкой за один импульс скролла, и setState к следующему
  // выстрелу применить не успевает.
  const [loadingMore, setLoadingMore] = useState(false);
  const previewRef = useRef<ItemPreviewHandle>(null);
  // Play-P0 (D-63): жалоба/блокировка — Google Play UGC-требование, живут на профиле.
  const reportRef = useRef<BottomSheetModal>(null);
  const [reportBusy, setReportBusy] = useState(false);
  const showToast = useToast((s) => s.show);
  const bumpFeed = useFeedSignal((s) => s.bump);

  // Поколения запросов: «Повторить» и смена профиля обесценивают всё, что уже летит (тот же
  // приём, что `loadSeq` в ленте). Без этого ответ старой попытки перезаписывал бы новую.
  const profileSeq = useRef(0);
  const itemsSeq = useRef(0);
  const nextPage = useRef(1);
  const exhausted = useRef(false);
  const fetchingMore = useRef(false);

  const submitReport = useCallback(
    (reason: UserReportReason, note?: string) => {
      setReportBusy(true);
      reportUser(userId, reason, note)
        .then(() => {
          reportRef.current?.dismiss();
          showToast('Жалоба отправлена модератору.');
        })
        .catch(() => showToast('Не получилось отправить. Попробуй ещё раз.'))
        .finally(() => setReportBusy(false));
    },
    [userId, showToast],
  );

  // B-83: вещь уехала в гардероб — чиним снимок в списке, из которого шторку и открывают. Сервер
  // уже знает (`in_wardrobe` приедет со следующим запросом профиля), но до перечитывания списка
  // повторное открытие показывало бы «В гардероб» у уже добавленной вещи — ровно баг B-80.
  const onSavedToWardrobe = useCallback((itemId: number) => {
    // `null` — список ещё грузится; `?? []` подменил бы загрузку пустым состоянием.
    setItems((cur) =>
      cur == null ? cur : cur.map((it) => (it.id === itemId ? { ...it, in_wardrobe: true } : it)),
    );
  }, []);

  const confirmBlock = useCallback(() => {
    void confirmDialog({
      title: 'Заблокировать?',
      body: 'Вы перестанете видеть вещи и профили друг друга. Текущие сделки и их чаты продолжат работать. Разблокировать можно в своём профиле.',
      confirmLabel: 'Заблокировать',
    }).then((yes) => {
      if (!yes) return;
      return blockUser(userId)
        .then(() => {
          bumpFeed(); // его вещи должны уйти из ленты без ручного рефреша
          showToast('Пользователь заблокирован.');
          nav.goBack();
        })
        .catch(() => showToast('Не получилось. Попробуй ещё раз.'));
    });
  }, [userId, showToast, bumpFeed, nav]);

  // Запрос и сброс состояния разведены нарочно: `fetch*` не трогает состояние синхронно, поэтому
  // его можно звать прямо из эффекта (react-hooks/set-state-in-effect), а обнуление живёт в
  // обработчиках «Повторить», где синхронный setState законен и уместен.
  const fetchProfile = useCallback(() => {
    const seq = ++profileSeq.current;
    getPublicProfile(userId)
      .then((p) => {
        if (seq === profileSeq.current) setProfile(p);
      })
      .catch((e: unknown) => {
        if (seq !== profileSeq.current) return;
        // B-86: 404 — профиль скрыт opt-out'ом (#41) или не существует; бэк отвечает одинаково
        // (анти-энумерация), и это факт О ЧЕЛОВЕКЕ. Таймаут и 500 — факт О СВЯЗИ, и выдавать их
        // за «участник скрыл профиль» значит приписывать чужому аккаунту решение, которого он не
        // принимал. Транспортные отказы приезжают из api-клиента со `status: 0`.
        if (e instanceof ApiClientError && e.status === 404) setNotFound(true);
        else setProfileFailed(true);
      });
  }, [userId]);

  const fetchItems = useCallback(() => {
    const seq = ++itemsSeq.current;
    nextPage.current = 1;
    exhausted.current = false;
    fetchingMore.current = false;
    getPublicProfileItems(userId, 1)
      .then((list) => {
        if (seq !== itemsSeq.current) return;
        exhausted.current = isLastPage(list.length, PROFILE_ITEMS_PAGE_SIZE);
        nextPage.current = 2;
        setItems(list);
      })
      .catch(() => {
        // B-86: раньше здесь стояло `setItems([])`, и любой сетевой сбой превращался в текст
        // «Пока нечего отдать» — приложение сообщало про другого человека факт, которого не знает.
        if (seq === itemsSeq.current) setItemsFailed(true);
      });
  }, [userId]);

  /** «Повторить» на гриде: список начинается заново, шапку не трогаем — она уже на экране. */
  const retryItems = useCallback(() => {
    setItemsFailed(false);
    setItems(null);
    setLoadingMore(false);
    fetchItems();
  }, [fetchItems]);

  /** «Повторить» на экране целиком: не приехал сам профиль, показывать нечего. */
  const retryAll = useCallback(() => {
    setProfileFailed(false);
    setNotFound(false);
    setProfile(null);
    setItemsFailed(false);
    setItems(null);
    setLoadingMore(false);
    fetchProfile();
    fetchItems();
  }, [fetchProfile, fetchItems]);

  useEffect(() => {
    fetchProfile();
    fetchItems();
  }, [fetchProfile, fetchItems]);

  /** B-86: догрузка по скроллу. Ручка страничная с самого начала, но `page` не рос, а
   *  `onEndReached` не был подключён вовсе: у человека с 50 вещами было видно 20 — без единого
   *  признака, что список обрезан. */
  const loadMore = useCallback(() => {
    if (
      !canLoadMore({
        loading: fetchingMore.current,
        exhausted: exhausted.current,
        loaded: items?.length ?? null,
      })
    ) {
      return;
    }
    const seq = itemsSeq.current;
    const page = nextPage.current;
    fetchingMore.current = true;
    setLoadingMore(true);
    getPublicProfileItems(userId, page)
      .then((more) => {
        if (seq !== itemsSeq.current) return; // список перезагрузили — страница уже не о том
        exhausted.current = isLastPage(more.length, PROFILE_ITEMS_PAGE_SIZE);
        if (more.length > 0) {
          nextPage.current = page + 1;
          setItems((cur) => appendUniquePage(cur, more));
        }
      })
      // Молча: список на экране остаётся, и следующий скролл попробует ту же страницу снова.
      // Экран ошибки поверх работающего грида был бы хуже самой ошибки.
      .catch(() => undefined)
      .finally(() => {
        if (seq !== itemsSeq.current) return;
        fetchingMore.current = false;
        setLoadingMore(false);
      });
  }, [userId, items]);

  if (notFound) {
    return (
      <Screen title="Профиль" onBack={() => nav.goBack()}>
        <EmptyState
          title="Профиль недоступен"
          body="Возможно, участник скрыл профиль или удалил аккаунт."
        />
      </Screen>
    );
  }

  // Профиль не приехал по сети: шапки нет, значит показывать поверх нечего — состояние на весь
  // экран. Копирайт тот же, что в «Моей одежде»: одна поломка — один текст.
  if (profileFailed) {
    return (
      <Screen title="Профиль" onBack={() => nav.goBack()}>
        <EmptyState
          title="Не получилось загрузить"
          body="Проверь связь и попробуй ещё раз."
          cta="Повторить"
          onCta={retryAll}
        />
      </Screen>
    );
  }

  const head = profileHeadState(profile);
  const deleted = head.kind === 'ready' && head.deleted;
  const gridState = profileGridState({ items, failed: itemsFailed });
  // B-86: число уже приезжало в профиле (`items_count`) и не читалось вовсе — а это единственный
  // признак того, что за первым экраном есть ещё вещи.
  const sectionLabel = givingSectionLabel({
    itemsCount: profile?.items_count,
    shown: items?.length ?? 0,
  });

  const header = (
    <View style={styles.head}>
      {head.kind === 'loading' ? (
        // B-86: пока профиля нет — заглушка, а НЕ «Без имени». «Без имени» это осмысленный ответ
        // (человек не заполнил имя), и подставлять его вместо «ещё не знаем» — врать на экране,
        // который читают ради доверия. Раньше при быстром ответе списка оно успевало мигнуть.
        <>
          <Skeleton width={84} height={84} rounded={42} />
          <Skeleton width={150} height={24} rounded={8} style={styles.headBar} />
          <Skeleton width={190} height={15} rounded={6} style={styles.headBarSub} />
        </>
      ) : (
        <>
          {profile?.avatar_url && !deleted ? (
            <Img uri={profile.avatar_url} style={styles.avatar} recyclingKey={String(profile.id)} />
          ) : (
            <View style={[styles.avatar, styles.avatarFallback]}>
              <Text style={styles.avatarText}>{head.name.slice(0, 1).toUpperCase()}</Text>
            </View>
          )}
          <Text style={styles.name} numberOfLines={1}>
            {head.name}
          </Text>
          {/* D-86: пометка ЗАМЕЩАЕТ строку доверия, а не встаёт рядом. Иначе под именем оказывались
              два meta-блока сразу — «Сервисный профиль SWAP» и «Новый участник», — и человеку
              предлагалось примирить две несовместимые модели того, с кем он имеет дело (ux-гейт).
              Рейтинг и счётчик сделок у профиля платформы не показываем: копирайт «Будь первой, кто
              оставит хорошее впечатление» написан голосом живого новичка и здесь просто нелеп. */}
          {profile?.is_seed ? (
            <ServiceBadge />
          ) : profile && !deleted ? (
            <Text style={styles.trust}>{trustLine(profile.rating, profile.deal_count)}</Text>
          ) : null}
        </>
      )}
      {!deleted && sectionLabel != null ? (
        <Text style={styles.section}>{sectionLabel}</Text>
      ) : null}
    </View>
  );

  return (
    <Screen title="Профиль" onBack={() => nav.goBack()}>
      <FlatList
        data={items ?? []}
        keyExtractor={(it) => String(it.id)}
        renderItem={({ item }) => (
          <View style={styles.cell}>
            <FeedCard item={item} onPress={() => previewRef.current?.open(item)} />
          </View>
        )}
        numColumns={2}
        columnWrapperStyle={styles.rowGap}
        contentContainerStyle={styles.list}
        ListHeaderComponent={header}
        // B-86: догрузка чуть раньше конца — карточки высокие, и «через полэкрана» ощущается как
        // «сразу», а не как рывок у самого дна.
        onEndReached={loadMore}
        onEndReachedThreshold={0.6}
        ListEmptyComponent={
          // Три РАЗНЫХ состояния вместо одного «пусто»: ждём / не смогли / у человека правда
          // ничего нет. Правило — profileGridState, чтобы «ошибка ≠ пустота» нельзя было
          // случайно склеить обратно в разметке.
          gridState === 'failed' ? (
            <EmptyState
              title="Не получилось загрузить"
              body="Проверь связь и попробуй ещё раз."
              cta="Повторить"
              onCta={retryItems}
            />
          ) : gridState === 'loading' ? (
            <View style={styles.skeletonGrid}>
              {[0, 1].map((row) => (
                <View key={row} style={styles.rowGap}>
                  <View style={styles.cell}>
                    <FeedCardSkeleton />
                  </View>
                  <View style={styles.cell}>
                    <FeedCardSkeleton />
                  </View>
                </View>
              ))}
            </View>
          ) : !deleted ? (
            <EmptyState
              title="Пока нечего отдать"
              body="Вещи появятся здесь, как только участник что-нибудь выложит."
            />
          ) : null
        }
        ListFooterComponent={
          <>
            {loadingMore ? (
              <View style={styles.moreRow}>
                <ActivityIndicator color={color.primary} />
              </View>
            ) : null}
            {/* Play-P0 (D-63): тихие safety-действия в самом низу (не конкурируют с гридом). */}
            <View style={styles.safetyRow}>
              <Pressable onPress={() => reportRef.current?.present()} hitSlop={10}>
                <Text style={styles.safetyLink}>Пожаловаться</Text>
              </Pressable>
              <Text style={styles.safetyDot}>·</Text>
              <Pressable onPress={confirmBlock} hitSlop={10}>
                <Text style={[styles.safetyLink, styles.safetyDanger]}>Заблокировать</Text>
              </Pressable>
            </View>
          </>
        }
      />
      <ItemPreviewSheet ref={previewRef} onSavedToWardrobe={onSavedToWardrobe} />
      <ReportUserSheet ref={reportRef} busy={reportBusy} onSubmit={submitReport} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: space.gutter, gap: 12 },
  rowGap: { flexDirection: 'row', gap: 12 },
  cell: { flex: 1, maxWidth: '50%' },
  head: { alignItems: 'center', gap: 4, paddingBottom: 16 },
  // Заглушки шапки стоят там же, где имя и строка доверия, с их же отступами — приход данных
  // не двигает аватар.
  headBar: { marginTop: 12 },
  headBarSub: { marginTop: 7 },
  avatar: { width: 84, height: 84, borderRadius: 42 },
  avatarFallback: { backgroundColor: color.accentTint, alignItems: 'center', justifyContent: 'center' },
  avatarText: { fontFamily: font.bold, fontSize: 34, color: color.accentDeep },
  name: { fontFamily: font.display, fontSize: 24, letterSpacing: -0.6, color: color.ink, marginTop: 6 },
  trust: { fontFamily: font.semibold, fontSize: 15, color: color.muted, marginTop: 2 },
  section: {
    alignSelf: 'flex-start',
    fontFamily: font.semibold,
    fontSize: 14,
    color: color.ink,
    marginTop: 18,
  },
  skeletonGrid: { gap: 12 },
  // Догрузка: индикатор в футере, ровно между последней карточкой и safety-строкой. Высота
  // фиксирована, чтобы появление и исчезновение спиннера не дёргало нижний край списка.
  moreRow: { height: 44, alignItems: 'center', justifyContent: 'center' },
  safetyRow: {
    flexDirection: 'row',
    justifyContent: 'center',
    alignItems: 'center',
    gap: 10,
    paddingVertical: 26,
  },
  safetyLink: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  safetyDanger: { color: color.danger },
  safetyDot: { color: color.line, fontSize: 14 },
});
