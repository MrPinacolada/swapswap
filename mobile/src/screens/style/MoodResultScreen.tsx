/**
 * M11 «Твой мудборд» и M11‴ (волна 3, `14-wave3-spec.md` 3.3; холст `MoodResult`,
 * `MoodResultBottom`, `MoodMeh`, `MoodWordsSheet`). Решение владельца 20.10: на месте коллажа до
 * волны 5 — заглушка из её досок, всё уходит одним релизом.
 *
 * Три слова (каждое можно заменить словом её досок или своим — M11б), палитра, «Не очень ·
 * Нравится» («Не очень» — M11а «Что не так?» → «Пересобрать с учётом»), строка «Вещи в твоём
 * направлении · из магазинов ›» с двумя тихими плитками без цены, «Уточнить» (ещё 4 доски,
 * растение, место, «Пересобрать»), «Сбросить мудборд». «Своё фото» и «Поделиться» — волна 5.
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError, apiUrl } from '../../api/client';
import { completeStyle, getStyle, getStyleShop, putStyleAnswers, resetStyle } from '../../api/style';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog } from '../../store/dialog';
import { useToast } from '../../store/toast';
import { useStyleTab } from '../../store/styleTab';
import { color, font } from '../../theme';
import type { StyleShopRow, StyleState } from '../../types/style';

type Nav = NativeStackNavigationProp<RootStackParamList>;
const PAPER = '#F3EEE7';
const INK = '#272128';
const MUTED = '#6b5e64';
const LINE = '#e6d6dc';
const DARK = '#232323';

export function MoodResultScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const showToast = useToast((s) => s.show);
  const [state, setState] = useState<StyleState | null>(null);
  const [shop, setShop] = useState<StyleShopRow | null>(null);
  // Свежее состояние — и экрану, и вкладке «Стиль»: вернувшись, она не покажет старое.
  const keep = (fresh: StyleState) => {
    setState(fresh);
    useStyleTab.getState().setStyle(fresh);
  };
  const [busy, setBusy] = useState(false);
  const [slot, setSlot] = useState<1 | 2 | 3>(1);
  const [own, setOwn] = useState('');
  const [ownOpen, setOwnOpen] = useState(false);
  const scrollRef = useRef<ScrollView>(null);
  // Где на странице блок «Уточнить»: туда ведёт «Не очень».
  const refineY = useRef(0);
  const wordSheet = useRef<BottomSheetModal>(null);

  const load = useCallback(() => {
    getStyle()
      .then((s) => {
        if (s.stage !== 'built') nav.replace('Mood');
        else keep(s);
      })
      .catch(() => undefined);
    getStyleShop()
      .then(setShop)
      .catch(() => undefined);
  }, [nav]);
  useFocusEffect(load);

  const backdrop = useCallback(
    (props: BottomSheetBackdropProps) => <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />,
    [],
  );

  const rebuild = async (body?: Parameters<typeof putStyleAnswers>[0]) => {
    setBusy(true);
    try {
      if (body) await putStyleAnswers(body);
      const s = await completeStyle();
      keep(s);
      haptics.moment();
      getStyleShop()
        .then(setShop)
        .catch(() => undefined);
    } catch {
      showToast('Не получилось пересобрать. Ответы сохранены.');
    } finally {
      setBusy(false);
    }
  };

  const like = async () => {
    haptics.commit();
    track('client:mood_reaction', { value: 'like' });
    try {
      const s = await putStyleAnswers({ reaction: 'like' });
      keep(s);
    } catch {
      showToast('Не получилось. Попробуй ещё раз.');
    }
  };

  // «Не очень» ведёт в «Уточнить», а не пересобирает молча (владелец 21.10): реакция пишется,
  // экран доезжает до блока, где она сама поправит профиль ответами.
  const meh = () => {
    haptics.tick();
    track('client:mood_reaction', { value: 'meh' });
    scrollRef.current?.scrollTo({ y: Math.max(0, refineY.current - 12), animated: true });
    putStyleAnswers({ reaction: 'meh' })
      .then(keep)
      .catch(() => undefined);
  };

  const openWord = (n: 1 | 2 | 3) => {
    setSlot(n);
    setOwn('');
    setOwnOpen(false);
    wordSheet.current?.present();
  };

  const replaceWord = async (word: string, isOwn: boolean) => {
    const key = String(slot) as '1' | '2' | '3';
    const overrides = { ...(state?.answers.words_override ?? {}), [key]: word };
    try {
      const s = await putStyleAnswers({ words_override: overrides });
      keep(s);
      wordSheet.current?.dismiss();
      track('client:mood_word_change', { slot, own: isOwn });
    } catch (e) {
      showToast(e instanceof ApiClientError && e.message ? e.message : 'Не получилось сохранить слово.');
    }
  };

  const reset = async () => {
    const ok = await confirmDialog({
      title: 'Сбросить мудборд?',
      body: 'Ответы и профиль сотрутся. Образы, которые уже собраны, останутся.',
      confirmLabel: 'Сбросить',
    });
    if (!ok) return;
    try {
      await resetStyle();
      void useStyleTab.getState().refresh();
      track('client:mood_reset', {});
      nav.goBack();
    } catch {
      showToast('Не получилось. Попробуй ещё раз.');
    }
  };

  if (state?.profile == null) {
    return (
      <View style={[styles.root, styles.center]}>
        <ActivityIndicator color={MUTED} />
      </View>
    );
  }
  const profile = state.profile;
  const boards = profile.boards.slice(0, 3);
  const current = profile.words[slot - 1] ?? '';
  const alts = profile.alternatives?.[String(slot) as '1' | '2' | '3'] ?? [];
  const refineLeft = state.refine_deck.filter((b) => state.answers.boards?.[String(b.n)] == null).length;

  return (
    // Отдельная страница — шапка как у профиля: «‹» и заголовок (владелец 21.10), бумага фоном.
    <Screen title="Твой мудборд" onBack={() => nav.goBack()} background={<View style={styles.paper} />}>
      <StatusBar style="dark" />
      <ScrollView
        ref={scrollRef}
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 24 }]}
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.collage} accessibilityLabel="Твои доски">
          {boards[0] ? (
            <Img uri={apiUrl(boards[0].img)} style={boards.length > 1 ? styles.tileBig : styles.tileFull} contentFit="cover" />
          ) : null}
          {boards.length > 1 ? (
            <View style={styles.tileCol}>
              {boards.slice(1).map((b) => (
                <Img key={b.n} uri={apiUrl(b.img)} style={styles.tileSmall} contentFit="cover" />
              ))}
            </View>
          ) : null}
          {busy ? (
            <View style={styles.busy}>
              <ActivityIndicator color={INK} />
            </View>
          ) : null}
        </View>

        {/* «изменить» и точки палитры владелец 21.10 убрал; слово по тапу меняется (M11б). */}
        <Text style={styles.words}>
          {profile.words.map((w, i) => (
            <Text key={`${i}-${w}`} onPress={() => openWord((i + 1) as 1 | 2 | 3)} accessibilityRole="button">
              {i ? ' · ' : ''}
              {w}
            </Text>
          ))}
        </Text>

        <View style={styles.reactions}>
          <Pressable
            onPress={meh}
            disabled={busy}
            accessibilityRole="button"
            accessibilityState={{ selected: profile.reaction === 'meh' }}
            style={[styles.react, styles.reactMeh]}
          >
            <Text style={styles.reactMehText}>{profile.reaction === 'meh' ? 'Не очень ✓' : 'Не очень'}</Text>
          </Pressable>
          <Pressable
            onPress={() => void like()}
            disabled={busy}
            accessibilityRole="button"
            accessibilityState={{ selected: profile.reaction === 'like' }}
            style={[styles.react, styles.reactLike]}
          >
            <Ionicons name="heart" size={18} color="#ffffff" />
            <Text style={styles.reactLikeText}>{profile.reaction === 'like' ? 'Нравится ✓' : 'Нравится'}</Text>
          </Pressable>
        </View>

        <View style={styles.rule} />
        <Pressable
          onPress={() => {
            track('client:mood_shop_tap', {});
            nav.navigate('Tabs', { screen: 'Shops', params: { style: { seq: Date.now() } } });
          }}
          accessibilityRole="button"
          style={styles.shopHead}
        >
          <Text style={styles.shopTitle}>Вещи в твоём направлении · из магазинов</Text>
          <Ionicons name="chevron-forward" size={16} color={MUTED} />
        </Pressable>
        <View style={styles.tiles}>
          {(shop?.items ?? []).slice(0, 2).map((p) => (
            <Pressable
              key={p.id}
              onPress={() => nav.navigate('ShopProduct', { id: p.id, source: 'mood', outEntry: 'mood' })}
              accessibilityRole="button"
              accessibilityLabel={p.title}
              style={styles.tile}
            >
              {p.pictures[0] ? <Img uri={p.pictures[0]} style={styles.tileImg} contentFit="contain" /> : null}
            </Pressable>
          ))}
        </View>

        <Text
          style={styles.refineTitle}
          onLayout={(e) => {
            refineY.current = e.nativeEvent.layout.y;
          }}
        >
          Уточнить
        </Text>
        <Text style={styles.refineBody}>По желанию. Каждый ответ делает коллаж точнее.</Text>
        <View style={styles.refine}>
          {refineLeft > 0 ? (
            <RefineRow title={`Ещё ${refineLeft} доски`} sub="Минута свайпов" onPress={() => nav.navigate('Mood', { refine: 'boards' })} />
          ) : null}
          <RefineRow title="Растение" sub="Какое про тебя" onPress={() => nav.navigate('Mood', { refine: 'plant' })} />
          <RefineRow title="Место" sub="Где тебе хорошо" onPress={() => nav.navigate('Mood', { refine: 'place' })} last />
        </View>
        <Pressable onPress={() => void rebuild()} disabled={busy} accessibilityRole="button" style={styles.rebuild}>
          <Text style={styles.rebuildText}>Пересобрать</Text>
        </Pressable>
        <Pressable onPress={() => void reset()} accessibilityRole="button" style={styles.resetBtn}>
          <Text style={styles.resetText}>Сбросить мудборд</Text>
        </Pressable>
      </ScrollView>


      <BottomSheetModal
        ref={wordSheet}
        enableDynamicSizing
        backdropComponent={backdrop}
        backgroundStyle={styles.sheetBg}
        handleIndicatorStyle={styles.sheetHandle}
        keyboardBehavior="interactive"
      >
        <BottomSheetView style={[styles.sheet, { paddingBottom: insets.bottom + 16 }]}>
          <Text style={styles.sheetTitle}>Вместо «{current}»</Text>
          <Text style={styles.sheetBody}>Слова из твоих досок. Или своё.</Text>
          <View style={styles.chips}>
            <View style={[styles.chip, styles.chipOn]}>
              <Text style={[styles.chipText, styles.chipOnText]}>{current}</Text>
            </View>
            {alts.map((w) => (
              <Pressable key={w} onPress={() => void replaceWord(w, false)} accessibilityRole="button" style={styles.chip}>
                <Text style={styles.chipText}>{w}</Text>
              </Pressable>
            ))}
            <Pressable onPress={() => setOwnOpen(true)} accessibilityRole="button" style={styles.chip}>
              <Text style={styles.chipText}>Своё слово…</Text>
            </Pressable>
          </View>
          {ownOpen ? (
            <BottomSheetTextInput
              value={own}
              onChangeText={setOwn}
              maxLength={24}
              autoFocus
              placeholder="Одно-два слова"
              placeholderTextColor={MUTED}
              style={styles.input}
              returnKeyType="done"
              onSubmitEditing={() => own.trim() && void replaceWord(own.trim(), true)}
            />
          ) : null}
          <Pressable
            onPress={() => (ownOpen && own.trim() ? void replaceWord(own.trim(), true) : wordSheet.current?.dismiss())}
            accessibilityRole="button"
            style={styles.cta}
          >
            <Text style={styles.ctaText}>Готово</Text>
          </Pressable>
        </BottomSheetView>
      </BottomSheetModal>
    </Screen>
  );
}

function RefineRow({ title, sub, onPress, last = false }: { title: string; sub: string; onPress: () => void; last?: boolean }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" style={[styles.refineRow, !last && styles.refineLine]}>
      <View style={styles.flex}>
        <Text style={styles.refineRowTitle}>{title}</Text>
        <Text style={styles.refineRowSub}>{sub}</Text>
      </View>
      <Ionicons name="chevron-forward" size={18} color={MUTED} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: PAPER, paddingHorizontal: 24 },
  center: { alignItems: 'center', justifyContent: 'center' },
  flex: { flex: 1 },
  paper: { ...StyleSheet.absoluteFill, backgroundColor: PAPER },
  scroll: { paddingHorizontal: 24 },
  collage: {
    marginTop: 12,
    flexDirection: 'row',
    gap: 8,
    padding: 8,
    aspectRatio: 2 / 3,
    borderRadius: 20,
    backgroundColor: '#f4f1ec',
    borderWidth: 1,
    borderColor: LINE,
    overflow: 'hidden',
  },
  tileFull: { flex: 1, borderRadius: 10 },
  tileBig: { flex: 1.1, borderRadius: 10 },
  tileCol: { flex: 1, gap: 8 },
  tileSmall: { flex: 1, borderRadius: 10 },
  busy: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(243,238,231,0.6)', alignItems: 'center', justifyContent: 'center' },
  words: { marginTop: 14, fontFamily: font.bold, fontSize: 22, lineHeight: 26, color: INK },
  reactions: { marginTop: 16, flexDirection: 'row', gap: 10 },
  react: { height: 56, borderRadius: 13, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 8 },
  reactMeh: { flex: 1, borderWidth: 1.5, borderColor: LINE },
  reactMehText: { fontFamily: font.semibold, fontSize: 16, color: INK },
  reactLike: { flex: 1.6, backgroundColor: DARK },
  reactLikeText: { fontFamily: font.semibold, fontSize: 16, color: '#ffffff' },
  // Холст `MoodResultBottom`: строка магазина тихая, «Уточнить» списком 56, «Пересобрать» ссылкой.
  rule: { marginTop: 22, height: 1, backgroundColor: LINE },
  shopHead: { marginTop: 12, minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  shopTitle: { flex: 1, fontFamily: font.semibold, fontSize: 14, lineHeight: 18, color: MUTED },
  tiles: { marginTop: 2, flexDirection: 'row', gap: 10 },
  tile: {
    width: 88,
    height: 110,
    borderRadius: 14,
    backgroundColor: '#fdf7f9',
    borderWidth: 1,
    borderColor: LINE,
    padding: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tileImg: { width: '100%', height: '100%' },
  refineTitle: { marginTop: 24, fontFamily: font.bold, fontSize: 18, lineHeight: 23, color: INK },
  refineBody: { marginTop: 4, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: MUTED },
  refine: { marginTop: 10, borderRadius: 16, backgroundColor: '#fdf7f9', borderWidth: 1, borderColor: LINE, overflow: 'hidden' },
  refineRow: { minHeight: 56, paddingHorizontal: 14, flexDirection: 'row', alignItems: 'center', gap: 10 },
  refineLine: { borderBottomWidth: 1, borderBottomColor: LINE },
  refineRowTitle: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: INK },
  refineRowSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 17, color: MUTED },
  rebuild: { marginTop: 16, minHeight: 44, alignSelf: 'center', justifyContent: 'center' },
  rebuildText: { fontFamily: font.semibold, fontSize: 14, color: MUTED },
  resetBtn: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  resetText: { fontFamily: font.regular, fontSize: 13, color: MUTED },
  sheetBg: { backgroundColor: '#fdf7f9' },
  sheet: { paddingHorizontal: 24, paddingTop: 6 },
  sheetTitle: { fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: INK },
  sheetBody: { marginTop: 4, fontFamily: font.regular, fontSize: 14, color: MUTED },
  chips: { marginTop: 14, flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: { minHeight: 40, paddingHorizontal: 14, borderRadius: 13, borderWidth: 1, borderColor: LINE, backgroundColor: '#fdf7f9', justifyContent: 'center' },
  chipOn: { backgroundColor: DARK, borderColor: DARK },
  chipText: { fontFamily: font.semibold, fontSize: 14, color: INK },
  chipOnText: { color: '#fdf7f9' },
  // Холст `MoodWordsSheet`: ручка цвета линии, как у остальных шторок, а не системная серая.
  sheetHandle: { width: 36, height: 4, borderRadius: 2, backgroundColor: color.line },
  input: {
    marginTop: 12,
    height: 48,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: LINE,
    paddingHorizontal: 14,
    fontFamily: font.regular,
    fontSize: 16,
    color: INK,
    backgroundColor: '#ffffff',
  },
  cta: { marginTop: 16, height: 56, borderRadius: 13, backgroundColor: DARK, alignItems: 'center', justifyContent: 'center' },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: '#ffffff' },
});

