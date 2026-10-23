/**
 * Карта знака: Z2 (вещи под знак есть), Z2б (вещи есть, под знак ничего), Z2а (Шкаф пуст)
 * — волна 3, `14-wave3-spec.md` 1.6 и 5.6, холст `StarsCard`, `StarsCardNoMatch`, `StarsCardEmpty`.
 *
 * Только вкус и характер, без прогнозов; даты рождения на карте нет. «Не хватает …» — товар
 * из магазинов-партнёров (сервер выбрал: её размер, цвет знака, мимо её «не хочу»). «Примерить на
 * себе» примеряет эту вещь фоном (`POST /tryon/saved`, `surface=stars`): первая — бесплатно раз на
 * номер, дальше — по тарифу; кнопки нет, если примерка недоступна. «Поделиться» (волна 5) — Z4,
 * картинку для сторис рисует сервер.
 *
 * Нет сети — последняя карта с телефона.
 */
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { memo, useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getStarsCard } from '../../api/style';
import { getWardrobeItem } from '../../api/wardrobe';
import { getMe } from '../../api/users';
import { NightSky } from '../../components/onboarding2/NightSky';
import { NIGHT } from '../../components/onboarding2/Wheel';
import { Img } from '../../components/ui/Img';
import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { isDone, showNoCredits, startSaved, watchSaved } from '../../lib/tryonSaved';
import { glyphOf } from '../../lib/zodiac';
import type { RootStackParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { useStyleTab } from '../../store/styleTab';
import { font } from '../../theme';
import type { StarsCard, TryonSaved } from '../../types/style';
import { ItemCard2Sheet, type ItemCard2Handle } from '../wardrobe2/ItemCard2Sheet';
import { openAccess } from '../../lib/accessOpen';

const Sky = memo(NightSky);
type Nav = NativeStackNavigationProp<RootStackParamList>;
const CARD = '#232240';
const GLYPH_BG = '#2E2D4F';

export function StarsCardScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const from = useRoute<RouteProp<RootStackParamList, 'StarsCard'>>().params?.from ?? 'tab';
  const showToast = useToast((s) => s.show);
  // Коллаж на сервере выключен — ручки шеринга нет (404), кнопку не рисуем.
  const shareOn = useStyleTab((s) => s.collage != null && s.collage !== 'off');
  // Карта из общего стора (прогрета на входе): экран открывается сразу, без загрузчика.
  const [card, setCard] = useState<StarsCard | null>(() => {
    const known = useStyleTab.getState().stars;
    return known && known !== 'none' ? known : null;
  });
  const [failed, setFailed] = useState(false);
  const [run, setRun] = useState<TryonSaved | null>(null);
  const [starting, setStarting] = useState(false);
  const stopWatch = useRef<(() => void) | null>(null);
  const itemSheet = useRef<ItemCard2Handle>(null);

  // Запрос не трогает состояние синхронно — его можно звать прямо из эффекта
  // (react-hooks/set-state-in-effect); сброс «не открылась» живёт в обработчике «Повторить».
  const load = useCallback(() => {
    getStarsCard()
      .then((fresh) => {
        setCard(fresh);
        useStyleTab.getState().setStars(fresh);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiClientError && e.code === 'no_sign') {
          nav.replace('StarsDate', { then: 'card' });
          return;
        }
        // Нет сети — последняя известная карта (стор держит её и на телефоне).
        const known = useStyleTab.getState().stars;
        if (known && known !== 'none') setCard(known);
        else setFailed(true);
      });
  }, [nav]);

  useEffect(() => {
    track('client:stars_card_open', { from });
    return () => stopWatch.current?.();
  }, [from]);
  // На каждом заходе: «Изменить дату» и «Знаю знак» возвращаются сюда же (гейт tester 21.10, M-11).
  useFocusEffect(load);

  const changeDate = async () => {
    const me = await getMe().catch(() => null);
    const b = me?.birth;
    nav.navigate(
      'StarsDate',
      b?.source === 'date' ? { day: b.day, month: b.month, year: b.year, then: 'back' } : { then: 'back' },
    );
  };

  const tryOn = async () => {
    const hero = card?.missing?.product;
    if (!hero || starting) return;
    setStarting(true);
    track('client:stars_tryon', {});
    const out = await startSaved({ product_id: hero.id }, 'stars');
    setStarting(false);
    if (out.kind === 'no_credits') {
      void showNoCredits(() => void openAccess(nav, { trigger: 'tryon_out' }));
      return;
    }
    if (out.kind === 'busy') {
      showToast('Примерка уже идёт, покажу, как будет готово.');
      return;
    }
    if (out.kind === 'error') {
      showToast(out.message);
      return;
    }
    haptics.commit();
    setRun(out.run);
    stopWatch.current?.();
    stopWatch.current = watchSaved(out.run, (next) => {
      setRun(next);
      if (next.state === 'ready') haptics.moment();
    });
  };

  if (card == null) {
    return (
      <View style={[styles.root, styles.center, { paddingTop: insets.top }]}>
        <StatusBar style="light" />
        {failed ? (
          <>
            <Text style={styles.muted}>Карта не открылась.</Text>
            <Pressable
              onPress={() => {
                setFailed(false);
                load();
              }}
              style={styles.retry}
              accessibilityRole="button"
            >
              <Text style={styles.retryText}>Повторить</Text>
            </Pressable>
          </>
        ) : (
          <ActivityIndicator color={NIGHT.muted} />
        )}
      </View>
    );
  }

  const trying = run != null && !isDone(run.state);
  const ready = run?.state === 'ready' && run.result_url;
  const subtitle = card.venus ? `${card.dates} · ${card.venus}` : card.dates;
  // Лента «В духе знака» (владелец 21.10): профиль знака вверх, «не подходит» — фильтром.
  const openSignFeed = () =>
    nav.navigate('Tabs', { screen: 'Shops', params: { sign: { seq: Date.now(), name: card.name_gen, key: card.sign } } });

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <StatusBar style="light" />
      {/* То же живое небо, что на дате и в онбординге (владелец 21.10): звёзды и созвездия. */}
      <Sky />
      <Text style={styles.bgGlyph} aria-hidden>
        {glyphOf(card.sign)}
      </Text>
      <View style={styles.header}>
        <Pressable onPress={() => nav.goBack()} hitSlop={8} accessibilityRole="button" accessibilityLabel="Назад" style={styles.back}>
          <Ionicons name="chevron-back" size={24} color={NIGHT.ink} />
        </Pressable>
        <Pressable onPress={() => void changeDate()} hitSlop={8} accessibilityRole="button" style={styles.link}>
          <Text style={styles.linkText}>Изменить дату</Text>
        </Pressable>
      </View>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <View style={styles.kickerRow}>
          <Text style={styles.kicker}>ЗВЁЗДЫ · О ВКУСЕ, НЕ ПРОГНОЗ</Text>
        </View>
        <Text style={styles.name} accessibilityRole="header">
          {card.name}
        </Text>
        <Text style={styles.dates}>{subtitle}</Text>
        <Text style={styles.archetype}>{card.archetype}</Text>
        {card.venus_line ? <Text style={styles.venus}>{card.venus_line}</Text> : null}
        <View style={styles.paletteRow}>
          <View style={styles.dots}>
            {card.palette.map((hex) => (
              <View key={hex} style={[styles.dot, { backgroundColor: hex }]} />
            ))}
          </View>
          <Text style={styles.paletteWords}>{card.palette_words}</Text>
        </View>

        <Text style={styles.section}>
          {card.wardrobe_empty ? 'Из твоего' : `Из твоего, как любит ${card.name}`}
        </Text>
        {card.wardrobe_empty ? (
          <Pressable
            onPress={() => nav.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } })}
            accessibilityRole="button"
            style={({ pressed }) => [styles.shoot, pressed && styles.pressed]}
          >
            <View style={styles.shootIcon}>
              <Ionicons name="camera-outline" size={20} color={NIGHT.bg} />
            </View>
            <View style={styles.flex}>
              <Text style={styles.rowTitle}>Снять свою вещь</Text>
              <Text style={styles.rowSub}>Покажу, что в ней от {card.name_gen}</Text>
            </View>
          </Pressable>
        ) : card.items.length ? (
          <View style={styles.items}>
            {card.items.slice(0, 3).map((it) => (
              <View key={it.id} style={[styles.item, it.own && styles.itemOwn]}>
                <Img uri={it.image} style={styles.itemImg} contentFit="contain" />
                {it.own ? (
                  <View style={styles.badge}>
                    <Text style={styles.badgeText}>Твоя</Text>
                  </View>
                ) : null}
              </View>
            ))}
          </View>
        ) : (
          <>
            <Text style={styles.noMatch}>
              Пока в Шкафу нет вещей в этом духе. Это не про твой вкус, просто у знака свои любимые
              оттенки.
            </Text>
            {/* Волна 4, шаг 8 (холст v95, Z2б): своя вещь с лучшим счётом, если он не ниже `near`. */}
            {card.closest ? (
              <Pressable
                onPress={() => {
                  track('client:stars_closest_tap', {});
                  const id = card.closest!.id;
                  getWardrobeItem(id)
                    .then((it) => itemSheet.current?.open(it))
                    .catch(() => showToast('Вещи уже нет в Шкафу.'));
                }}
                accessibilityRole="button"
                style={({ pressed }) => [styles.missing, pressed && styles.pressed]}
              >
                <View style={styles.closestThumb}>
                  <Img uri={card.closest.image} style={styles.fillImg} contentFit="contain" />
                </View>
                <View style={styles.flex}>
                  <Text style={styles.rowTitle}>Покажу, что в твоих вещах ближе всего</Text>
                  <Text style={styles.rowSub}>ближе всего, но не совсем</Text>
                </View>
                <Ionicons name="chevron-forward" size={18} color={NIGHT.muted} />
              </Pressable>
            ) : null}
            <Pressable
              onPress={openSignFeed}
              accessibilityRole="button"
              style={styles.inlineLink}
            >
              <Text style={styles.inlineLinkText}>Что подойдёт из магазинов-партнёров ›</Text>
            </Pressable>
          </>
        )}

        {ready ? (
          <View style={styles.result}>
            <Img uri={run.result_url!} style={styles.resultImg} contentFit="cover" />
            <Text style={styles.resultCaption}>✓ На тебе · уже в Шкафу образом</Text>
          </View>
        ) : card.missing ? (
          <Pressable
            onPress={() => {
              track('client:stars_missing_tap', {});
              nav.navigate('ShopProduct', {
                id: card.missing!.product.id,
                source: 'stars',
                outEntry: 'stars',
              });
            }}
            accessibilityRole="button"
            style={({ pressed }) => [styles.missing, pressed && styles.pressed]}
          >
            {card.missing.product.pictures[0] ? (
              <Img uri={card.missing.product.pictures[0]} style={styles.missingImg} contentFit="cover" />
            ) : (
              <View style={styles.missingSlot} />
            )}
            <View style={styles.flex}>
              <Text style={styles.rowTitle}>{card.missing.caption}</Text>
              <Text style={styles.rowSub}>Есть в магазинах-партнёрах</Text>
            </View>
            <Ionicons name="chevron-forward" size={18} color={NIGHT.muted} />
          </Pressable>
        ) : null}
      </ScrollView>

      {card.wardrobe_empty ? (
        <Pressable
          onPress={openSignFeed}
          accessibilityRole="button"
          style={({ pressed }) => [styles.cta, pressed && styles.pressed]}
        >
          <Text style={styles.ctaText}>Подобрать базу в магазинах</Text>
        </Pressable>
      ) : (
        <View style={styles.actions}>
          {card.can_tryon && !ready ? (
            <Pressable
              onPress={() => void tryOn()}
              disabled={starting || trying}
              accessibilityRole="button"
              accessibilityState={{ busy: starting || trying }}
              style={({ pressed }) => [styles.ghost, styles.actionWide, pressed && styles.pressed]}
            >
              {starting || trying ? (
                <ActivityIndicator color={NIGHT.ink} />
              ) : (
                <Ionicons name="camera-outline" size={18} color={NIGHT.ink} />
              )}
              <Text style={styles.ghostText}>{starting || trying ? 'Примеряю…' : 'Примерить на себе'}</Text>
            </Pressable>
          ) : null}
          {/* Волна 5 (Z4): картинку для сторис рисует сервер; без коллажа на сервере ручки нет. */}
          {shareOn ? (
            <Pressable
              onPress={() => nav.navigate('MoodShare', { kind: 'stars' })}
              accessibilityRole="button"
              style={({ pressed }) => [styles.ghost, styles.actionNarrow, pressed && styles.pressed]}
            >
              <Ionicons name="share-outline" size={18} color={NIGHT.ink} />
              <Text style={styles.ghostText}>Поделиться</Text>
            </Pressable>
          ) : null}
        </View>
      )}
      <ItemCard2Sheet ref={itemSheet} onChanged={() => undefined} onDeleted={() => undefined} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: NIGHT.bg, paddingHorizontal: 24, overflow: 'hidden' },
  center: { alignItems: 'center', justifyContent: 'center' },
  bgGlyph: { position: 'absolute', right: -36, top: 184, fontSize: 300, lineHeight: 300, color: GLYPH_BG },
  header: {
    marginTop: 4,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  back: { width: 44, height: 44, marginLeft: -10, alignItems: 'center', justifyContent: 'center' },
  link: { minHeight: 44, justifyContent: 'center' },
  linkText: { fontFamily: font.semibold, fontSize: 14, color: NIGHT.muted },
  scroll: { paddingBottom: 12 },
  kickerRow: { marginTop: 8, flexDirection: 'row', alignItems: 'center', gap: 10 },
  kicker: { fontFamily: font.semibold, fontSize: 13, lineHeight: 17, letterSpacing: 0.5, color: NIGHT.muted },
  name: { marginTop: 14, fontFamily: font.display, fontSize: 32, lineHeight: 36, letterSpacing: -0.6, color: NIGHT.ink },
  dates: { marginTop: 2, fontFamily: font.regular, fontSize: 15, lineHeight: 20, color: NIGHT.muted },
  archetype: { marginTop: 14, maxWidth: 300, fontFamily: font.regular, fontSize: 16, lineHeight: 23, color: NIGHT.ink },
  venus: { marginTop: 10, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: NIGHT.muted },
  paletteRow: { marginTop: 14, flexDirection: 'row', alignItems: 'center', gap: 10 },
  dots: { flexDirection: 'row', gap: 6 },
  dot: { width: 24, height: 24, borderRadius: 12, borderWidth: 1, borderColor: 'rgba(244,234,235,0.4)' },
  paletteWords: { flexShrink: 1, fontFamily: font.regular, fontSize: 13, color: NIGHT.muted },
  section: { marginTop: 20, fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: NIGHT.ink },
  items: { marginTop: 10, flexDirection: 'row', gap: 8 },
  item: {
    flex: 1,
    height: 112,
    padding: 10,
    borderRadius: 14,
    backgroundColor: CARD,
    alignItems: 'center',
    justifyContent: 'center',
  },
  itemOwn: { borderWidth: 1.5, borderColor: NIGHT.ink },
  itemImg: { width: '100%', height: '100%' },
  badge: {
    position: 'absolute',
    left: 6,
    top: 6,
    paddingHorizontal: 6,
    paddingVertical: 1,
    borderRadius: 999,
    backgroundColor: NIGHT.ink,
  },
  badgeText: { fontFamily: font.bold, fontSize: 10, lineHeight: 14, color: NIGHT.bg },
  noMatch: { marginTop: 10, maxWidth: 310, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: '#D8CFD5' },
  inlineLink: { alignSelf: 'flex-start', minHeight: 44, justifyContent: 'center' },
  inlineLinkText: { fontFamily: font.semibold, fontSize: 14, lineHeight: 18, color: NIGHT.ink },
  shoot: {
    marginTop: 10,
    minHeight: 72,
    padding: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    borderRadius: 14,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: NIGHT.muted,
  },
  shootIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: NIGHT.ink,
    alignItems: 'center',
    justifyContent: 'center',
  },
  missing: {
    marginTop: 10,
    minHeight: 56,
    paddingHorizontal: 12,
    paddingVertical: 8,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    borderRadius: 14,
    backgroundColor: CARD,
  },
  missingImg: { width: 32, height: 40, borderRadius: 6 },
  closestThumb: { width: 40, height: 48, padding: 3, borderRadius: 8, backgroundColor: '#2E2D4F' },
  fillImg: { width: '100%', height: '100%' },
  missingSlot: { width: 32, height: 40, borderRadius: 6, borderWidth: 1.5, borderStyle: 'dashed', borderColor: NIGHT.muted },
  rowTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: NIGHT.ink },
  rowSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 17, color: NIGHT.muted },
  result: { marginTop: 12, borderRadius: 16, overflow: 'hidden', backgroundColor: CARD },
  resultImg: { width: '100%', aspectRatio: 3 / 4 },
  resultCaption: { padding: 12, fontFamily: font.semibold, fontSize: 14, color: NIGHT.ink },
  flex: { flex: 1 },
  pressed: { opacity: 0.75 },
  cta: {
    marginTop: 14,
    height: 56,
    borderRadius: 13,
    backgroundColor: NIGHT.ink,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: NIGHT.bg },
  ghost: {
    marginTop: 14,
    height: 56,
    borderRadius: 13,
    flexDirection: 'row',
    gap: 8,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(244,234,235,0.14)',
    borderWidth: 1,
    borderColor: 'rgba(244,234,235,0.35)',
  },
  ghostText: { fontFamily: font.semibold, fontSize: 16, color: NIGHT.ink },
  actions: { flexDirection: 'row', gap: 10 },
  actionWide: { flex: 1.6 },
  actionNarrow: { flex: 1 },
  muted: { fontFamily: font.regular, fontSize: 15, color: NIGHT.muted },
  retry: { marginTop: 12, minHeight: 44, paddingHorizontal: 16, justifyContent: 'center' },
  retryText: { fontFamily: font.semibold, fontSize: 15, color: NIGHT.ink },
});
