import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, FlatList, Pressable, StyleSheet, Text, View } from 'react-native';

import type { UserReportReason } from '../../api/users';
import {
  blockUser,
  getPublicProfile,
  getPublicProfileItems,
  reportUser,
} from '../../api/users';
import { FeedCard } from '../../components/feed/FeedCard';
import { ServiceBadge } from '../../components/ui/ServiceBadge';
import { ItemPreviewSheet } from '../../components/items/ItemPreviewSheet';
import type { ItemPreviewHandle } from '../../components/items/ItemPreviewSheet';
import { ReportUserSheet } from '../../components/profile/ReportUserSheet';
import { EmptyState } from '../../components/ui/EmptyState';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { trustLine } from '../../lib/format';
import type { RootStackParamList } from '../../navigation/types';
import { useFeedSignal } from '../../store/feed';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { FeedItem } from '../../types/item';
import type { PublicProfile } from '../../types/user';

type Nav = NativeStackNavigationProp<RootStackParamList, 'PublicProfile'>;

/** #41: another participant's public profile — «зайти в профиль человека, увидеть что ещё отдаёт».
 * Header (avatar · name · ★rating·N сделок, newcomer framed warmly) + a 2-col grid of their ACTIVE
 * items. Strict-whitelist data (no bio/geo/phone). A hidden/deleted profile → the «недоступен» state. */
export function PublicProfileScreen() {
  const nav = useNavigation<Nav>();
  const { userId } = useRoute<RouteProp<RootStackParamList, 'PublicProfile'>>().params;
  const [profile, setProfile] = useState<PublicProfile | null>(null);
  const [items, setItems] = useState<FeedItem[] | null>(null);
  const [notFound, setNotFound] = useState(false);
  const previewRef = useRef<ItemPreviewHandle>(null);
  // Play-P0 (D-63): жалоба/блокировка — Google Play UGC-требование, живут на профиле.
  const reportRef = useRef<BottomSheetModal>(null);
  const [reportBusy, setReportBusy] = useState(false);
  const showToast = useToast((s) => s.show);
  const bumpFeed = useFeedSignal((s) => s.bump);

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

  const confirmBlock = useCallback(() => {
    Alert.alert(
      'Заблокировать?',
      'Вы перестанете видеть вещи и профили друг друга. Текущие сделки и их чаты продолжат работать. Разблокировать можно в своём профиле.',
      [
        { text: 'Отмена', style: 'cancel' },
        {
          text: 'Заблокировать',
          style: 'destructive',
          onPress: () => {
            blockUser(userId)
              .then(() => {
                bumpFeed(); // его вещи должны уйти из ленты без ручного рефреша
                showToast('Пользователь заблокирован.');
                nav.goBack();
              })
              .catch(() => showToast('Не получилось. Попробуй ещё раз.'));
          },
        },
      ],
    );
  }, [userId, showToast, bumpFeed, nav]);

  useEffect(() => {
    let alive = true;
    getPublicProfile(userId)
      .then((p) => alive && setProfile(p))
      .catch(() => alive && setNotFound(true)); // 404 = hidden (opt-out) or nonexistent
    getPublicProfileItems(userId)
      .then((it) => alive && setItems(it))
      .catch(() => alive && setItems([]));
    return () => {
      alive = false;
    };
  }, [userId]);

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

  const deleted = profile?.is_deleted ?? false;
  const name = deleted ? 'Участник удалён' : (profile?.name ?? 'Без имени');

  const header = (
    <View style={styles.head}>
      {profile?.avatar_url && !deleted ? (
        <Img uri={profile.avatar_url} style={styles.avatar} recyclingKey={String(profile.id)} />
      ) : (
        <View style={[styles.avatar, styles.avatarFallback]}>
          <Text style={styles.avatarText}>{name.slice(0, 1).toUpperCase()}</Text>
        </View>
      )}
      <Text style={styles.name} numberOfLines={1}>
        {name}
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
      {!deleted && (items?.length ?? 0) > 0 ? <Text style={styles.section}>Отдаёт сейчас</Text> : null}
    </View>
  );

  return (
    <Screen title="Профиль" onBack={() => nav.goBack()}>
      {profile === null && items === null ? (
        <View style={styles.center}>
          <ActivityIndicator color={color.primary} />
        </View>
      ) : (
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
          ListEmptyComponent={
            items !== null && !deleted ? <Text style={styles.empty}>Пока нечего отдать.</Text> : null
          }
          ListFooterComponent={
            // Play-P0 (D-63): тихие safety-действия в самом низу (не конкурируют с гридом).
            <View style={styles.safetyRow}>
              <Pressable onPress={() => reportRef.current?.present()} hitSlop={10}>
                <Text style={styles.safetyLink}>Пожаловаться</Text>
              </Pressable>
              <Text style={styles.safetyDot}>·</Text>
              <Pressable onPress={confirmBlock} hitSlop={10}>
                <Text style={[styles.safetyLink, styles.safetyDanger]}>Заблокировать</Text>
              </Pressable>
            </View>
          }
        />
      )}
      <ItemPreviewSheet ref={previewRef} />
      <ReportUserSheet ref={reportRef} busy={reportBusy} onSubmit={submitReport} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  list: { padding: space.gutter, gap: 12 },
  rowGap: { gap: 12 },
  cell: { flex: 1, maxWidth: '50%' },
  head: { alignItems: 'center', gap: 4, paddingBottom: 16 },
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
  empty: { fontFamily: font.regular, fontSize: 15, color: color.muted, textAlign: 'center', marginTop: 12 },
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
