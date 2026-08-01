import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useState } from 'react';
import { FlatList, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getLooks } from '../../api/wardrobe';
import { Button } from '../../components/ui/Button';
import { LookStage } from '../../components/wardrobe/LookStage';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { haptics } from '../../lib/haptics';
import type { RootStackParamList } from '../../navigation/types';
import { color, font, radius, shadow, space } from '../../theme';
import type { Look } from '../../types/wardrobe';

function pluralItems(n: number): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return `${n} вещь`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return `${n} вещи`;
  return `${n} вещей`;
}

/** Лукбук (Ателье): 2-колоночная галерея плит с compact-сценами. «Собрать образ» НЕ создаёт лук на
 * сервере — композер открывается в draft-режиме и создаёт его лениво при первом размещении, так что
 * «трупов» (пустых безымянных луков) больше не рождается; старые прячем из выдачи. */
export function LooksScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const insets = useSafeAreaInsets();
  const [looks, setLooks] = useState<Look[] | null>(null);
  const [loadError, setLoadError] = useState(false);

  const load = useCallback(() => {
    setLoadError(false);
    getLooks()
      .then((ls) => setLooks(ls.filter((l) => l.items.length > 0 || (l.title ?? '') !== '')))
      // Честная ошибка вместо фальшивого «Собери образ» (critique P1); фейл рефетча — тихий.
      .catch(() => setLooks((prev) => (prev == null ? (setLoadError(true), null) : prev)));
  }, []);

  // Reload on focus — a look edited in the composer reflects its new items/title on return.
  useFocusEffect(load);

  const create = useCallback(() => {
    haptics.tick();
    nav.navigate('LookComposer', {}); // draft — сервер не трогаем до первой вещи
  }, [nav]);

  const empty = looks != null && looks.length === 0;

  return (
    <Screen title="Образы" onBack={() => nav.goBack()}>
      <View style={styles.body}>
        {looks == null && loadError ? (
          <View style={styles.emptyWrap}>
            <Text style={styles.emptyTitle}>Не получилось загрузить</Text>
            <Text style={styles.emptyBody}>Проверь связь и попробуй ещё раз.</Text>
            <View style={styles.retryWrap}>
              <Button label="Повторить" onPress={load} />
            </View>
          </View>
        ) : looks == null ? (
          <View style={styles.loading}>
            <View style={styles.loadRow}>
              <Skeleton height={168} rounded={radius.lg} style={styles.loadCell} />
              <Skeleton height={168} rounded={radius.lg} style={styles.loadCell} />
            </View>
          </View>
        ) : empty ? (
          <View style={styles.emptyWrap}>
            <Text style={styles.emptyTitle}>Собери образ</Text>
            <Text style={styles.emptyBody}>
              Составь наряд из вещей гардероба — верх, низ, обувь и аксессуары. Потом примеришь его
              целиком.
            </Text>
          </View>
        ) : (
          <FlatList
            data={looks}
            style={styles.list}
            keyExtractor={(l) => String(l.id)}
            numColumns={2}
            columnWrapperStyle={styles.column}
            contentContainerStyle={[styles.listContent, { paddingBottom: insets.bottom + 108 }]}
            showsVerticalScrollIndicator={false}
            renderItem={({ item, index }) => (
              <Pressable
                style={({ pressed }) => [
                  styles.card,
                  { transform: [{ rotate: `${index % 2 ? 1 : -1}deg` }] },
                  pressed ? styles.cardPressed : null,
                ]}
                onPress={() => nav.navigate('LookComposer', { lookId: item.id })}
                accessibilityRole="button"
                accessibilityLabel={item.title ?? 'Образ без названия'}
              >
                <View style={styles.cardStage}>
                  <LookStage items={item.items} compact />
                  {/* Метка купленной примерки. Поле tryon_result_url приходило с бэка и раньше,
                      но экран его не показывал: человек выходил из шторки и по списку не мог
                      понять, что оплаченный результат никуда не делся. В инциденте 2026-08-01
                      это стоило двух повторных попыток и испуга, что деньги пропали. */}
                  {item.tryon_result_url ? (
                    <View style={styles.doneBadge} pointerEvents="none">
                      <Ionicons name="sparkles" size={11} color={color.onAccent} />
                      <Text style={styles.doneBadgeText}>Примерен</Text>
                    </View>
                  ) : null}
                </View>
                <Text style={styles.cardTitle} numberOfLines={1}>
                  {item.title ?? 'Без названия'}
                </Text>
                <Text style={styles.cardCount}>{pluralItems(item.items.length)}</Text>
              </Pressable>
            )}
          />
        )}

        {/* Плавающая графит-пилюля — единый паттерн CTA гардероба (Ателье). */}
        <View
          style={[styles.pillWrap, { paddingBottom: Math.max(insets.bottom, space.md) }]}
          pointerEvents="box-none"
        >
          <Pressable
            onPress={create}
            style={({ pressed }) => [styles.pill, pressed ? styles.pillPressed : null]}
            accessibilityRole="button"
            accessibilityLabel="Собрать образ"
          >
            <Text style={styles.pillText}>+ Собрать образ</Text>
          </Pressable>
        </View>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { flex: 1 },
  loading: { paddingHorizontal: space.gutter, paddingTop: 8 },
  loadRow: { flexDirection: 'row', gap: 12 },
  loadCell: { flex: 1 },
  list: { flex: 1 },
  listContent: { padding: space.gutter, gap: 16 },
  column: { gap: 14 },
  card: {
    flex: 1,
    maxWidth: '48%',
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    padding: 10,
    gap: 6,
    ...shadow.card,
  },
  cardPressed: { opacity: 0.85 },
  cardStage: { alignItems: 'center', paddingVertical: 6, position: 'relative' },
  /* Метка на сцене образа, а не под названием: список — это стопка карточек с наклоном, и
     значок ищут глазом на самой картинке. Роза-заливка с ink-текстом, как чип «Примерка» в
     шторке вещи, чтобы одно и то же состояние выглядело одинаково в двух местах. */
  doneBadge: {
    position: 'absolute',
    top: 2,
    right: 2,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    paddingHorizontal: 7,
    paddingVertical: 3,
    borderRadius: radius.pill,
    backgroundColor: color.accent,
  },
  doneBadgeText: { fontFamily: font.semibold, fontSize: 11, color: color.onAccent },
  cardTitle: { fontFamily: font.bold, fontSize: 15, color: color.ink, paddingHorizontal: 4 },
  cardCount: {
    fontFamily: font.regular,
    fontSize: 13,
    color: color.muted,
    paddingHorizontal: 4,
    paddingBottom: 2,
  },
  emptyWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 10,
  },
  emptyTitle: {
    fontFamily: font.display,
    fontSize: 22,
    letterSpacing: -0.5,
    color: color.ink,
    textAlign: 'center',
  },
  emptyBody: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
  },
  retryWrap: { alignSelf: 'stretch', marginTop: 12 },
  pillWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
  },
  pill: {
    minHeight: 52,
    paddingHorizontal: 28,
    borderRadius: radius.pill,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.float,
  },
  pillPressed: { backgroundColor: color.btnBgHover },
  pillText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
});
