/**
 * «Все образы» Шкафа 2.0 (11в, холст `AllLooks`): «‹ Образы», «4 образа · новые сверху», сетка в
 * две колонки — «Собрать свой образ» первой, дальше образы как на полке. Страницами по 20
 * (`GET /wardrobe/looks?limit&cursor`, волна 2).
 */
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useRef, useState } from 'react';
import { FlatList, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getLooksPage, getWardrobeHome } from '../../api/wardrobe';
import { Skeleton } from '../../components/ui/Skeleton';
import { haptics } from '../../lib/haptics';
import { pluralRu } from '../../lib/format';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { color, font } from '../../theme';
import type { Look } from '../../types/wardrobe';
import { ComposeTile, LookShelfCard } from './LookShelfCard';

const PAGE = 20;
const PAD = 24;
const GAP = 12;

type Cell = { kind: 'compose' } | { kind: 'look'; look: Look } | { kind: 'skeleton'; key: string };

export function AllLooks2Screen() {
  const insets = useSafeAreaInsets();
  const { width: winW } = useWindowDimensions();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const [looks, setLooks] = useState<Look[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [done, setDone] = useState(false);
  // Число и образы — только с ответа сервера (владелец 05.11), до него скелетоны, а не «0 образов».
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const loading = useRef(false);
  const [now, setNow] = useState(() => new Date());

  const loadFirst = useCallback(() => {
    loading.current = true;
    setFailed(false);
    Promise.all([getLooksPage({ limit: PAGE }), getWardrobeHome().catch(() => null)])
      .then(([page, home]) => {
        setNow(new Date());
        setLoaded(true);
        setLooks(page);
        setDone(page.length < PAGE);
        setTotal(home?.looks_total ?? null);
      })
      .catch(() => setFailed(true))
      .finally(() => {
        loading.current = false;
      });
  }, []);
  useFocusEffect(loadFirst);

  const loadMore = useCallback(() => {
    if (done || loading.current || looks.length === 0) return;
    loading.current = true;
    getLooksPage({ limit: PAGE, cursor: looks[looks.length - 1]?.id })
      .then((page) => {
        setLooks((prev) => [...prev, ...page.filter((l) => !prev.some((p) => p.id === l.id))]);
        setDone(page.length < PAGE);
      })
      .catch(() => undefined)
      .finally(() => {
        loading.current = false;
      });
  }, [done, looks]);

  const cardW = Math.floor((winW - PAD * 2 - GAP) / 2);
  const cardH = Math.round(cardW * (220 / 165));
  const cells: Cell[] = [
    { kind: 'compose' },
    ...(loaded
      ? looks.map((look) => ({ kind: 'look' as const, look }))
      : failed
        ? []
        : [0, 1, 2].map((i) => ({ kind: 'skeleton' as const, key: `s${i}` }))),
  ];
  const n = total ?? looks.length;

  return (
    <View style={styles.screen}>
      <FlatList
        data={cells}
        numColumns={2}
        keyExtractor={(c) => (c.kind === 'look' ? `l${c.look.id}` : c.kind === 'skeleton' ? c.key : 'compose')}
        renderItem={({ item }) =>
          item.kind === 'skeleton' ? (
            <Skeleton width={cardW} height={cardH} rounded={20} />
          ) : item.kind === 'compose' ? (
            <ComposeTile
              width={cardW}
              height={cardH}
              onPress={() => {
                haptics.tick();
                track('client:wardrobe_compose_start', { from: 'all' });
                nav.navigate('LookComposer', {});
              }}
            />
          ) : (
            <LookShelfCard
              look={item.look}
              width={cardW}
              height={cardH}
              now={now}
              onPress={(look) => nav.navigate('LookCard2', { lookId: look.id })}
            />
          )
        }
        columnWrapperStyle={styles.cols}
        contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}
        ListHeaderComponent={
          <View style={styles.head}>
            <Pressable
              onPress={() => nav.goBack()}
              accessibilityRole="button"
              accessibilityLabel="Назад"
              style={styles.back}
            >
              <Ionicons name="chevron-back" size={24} color={color.ink} />
            </Pressable>
            <View>
              <Text style={styles.title} accessibilityRole="header">
                Образы
              </Text>
              {loaded ? (
                <Text style={styles.sub}>{`${n} ${pluralRu(n, 'образ', 'образа', 'образов')} · новые сверху`}</Text>
              ) : failed ? (
                <Pressable onPress={loadFirst} accessibilityRole="button" hitSlop={12}>
                  <Text style={styles.retryText}>Не загрузилось · Повторить</Text>
                </Pressable>
              ) : (
                <Skeleton width={130} height={13} style={styles.skeletonSub} />
              )}
            </View>
          </View>
        }
        onEndReached={loadMore}
        onEndReachedThreshold={0.6}
        showsVerticalScrollIndicator={false}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: color.bg },
  content: { paddingHorizontal: PAD },
  head: { flexDirection: 'row', alignItems: 'center', gap: 4, marginTop: 8, marginLeft: -12, marginBottom: 2 },
  back: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  title: { fontFamily: font.display, fontSize: 22, lineHeight: 26, letterSpacing: -0.44, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  cols: { gap: GAP, marginTop: GAP },
  skeletonSub: { marginTop: 4 },
  retryText: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.primaryDeep },
});
