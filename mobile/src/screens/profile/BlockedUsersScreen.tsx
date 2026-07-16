import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, StyleSheet, Text, View } from 'react-native';

import type { BlockedUser } from '../../api/users';
import { getBlockedUsers, unblockUser } from '../../api/users';
import { EmptyState } from '../../components/ui/EmptyState';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { useFeedSignal } from '../../store/feed';
import { useToast } from '../../store/toast';
import type { RootStackParamList } from '../../navigation/types';
import { color, font, radius, space } from '../../theme';

/** Play-P0 (D-63): минимальный список блокировок — имя + «Разблокировать». Без истории жалоб
 * и причин: это не журнал, а выход из случайного блока («заблокировала подругу — не вижу её
 * вещей»). Разблокировка идемпотентна; лента обновится через bump-сигнал. */
export function BlockedUsersScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const [rows, setRows] = useState<BlockedUser[] | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const showToast = useToast((s) => s.show);
  const bumpFeed = useFeedSignal((s) => s.bump);

  useEffect(() => {
    let alive = true;
    getBlockedUsers()
      .then((r) => alive && setRows(r))
      .catch(() => alive && setRows([]));
    return () => {
      alive = false;
    };
  }, []);

  const unblock = (u: BlockedUser) => {
    setBusyId(u.id);
    unblockUser(u.id)
      .then(() => {
        setRows((prev) => (prev ?? []).filter((r) => r.id !== u.id));
        bumpFeed(); // её вещи возвращаются в ленту
        showToast('Разблокировано.');
      })
      .catch(() => showToast('Не получилось. Попробуй ещё раз.'))
      .finally(() => setBusyId(null));
  };

  return (
    <Screen title="Заблокированные" onBack={() => nav.goBack()}>
      {rows === null ? (
        <View style={styles.center}>
          <ActivityIndicator color={color.primary} />
        </View>
      ) : (
        <FlatList
          data={rows}
          keyExtractor={(u) => String(u.id)}
          contentContainerStyle={styles.list}
          renderItem={({ item }) => (
            <View style={styles.row}>
              {item.avatar_url ? (
                <Img uri={item.avatar_url} style={styles.avatar} />
              ) : (
                <View style={[styles.avatar, styles.avatarEmpty]}>
                  <Text style={styles.initial}>
                    {(item.name ?? '?').slice(0, 1).toUpperCase()}
                  </Text>
                </View>
              )}
              <Text style={styles.name} numberOfLines={1}>
                {item.name ?? 'Без имени'}
              </Text>
              <Pressable
                onPress={() => unblock(item)}
                disabled={busyId === item.id}
                hitSlop={8}
                style={styles.unblockBtn}
              >
                {busyId === item.id ? (
                  <ActivityIndicator size="small" color={color.muted} />
                ) : (
                  <Text style={styles.unblockText}>Разблокировать</Text>
                )}
              </Pressable>
            </View>
          )}
          ListEmptyComponent={
            <EmptyState
              title="Никого нет"
              body="Заблокировать можно из профиля участника — вы перестанете видеть вещи друг друга."
            />
          }
        />
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  list: { padding: space.gutter, gap: 10, flexGrow: 1 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingVertical: 10,
    paddingHorizontal: 12,
  },
  avatar: { width: 40, height: 40, borderRadius: 20 },
  avatarEmpty: {
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  initial: { fontFamily: font.bold, fontSize: 16, color: color.accentDeep },
  name: { flex: 1, fontFamily: font.semibold, fontSize: 15, color: color.ink },
  unblockBtn: { paddingVertical: 6, paddingLeft: 8 },
  unblockText: { fontFamily: font.medium, fontSize: 14, color: color.muted },
});
