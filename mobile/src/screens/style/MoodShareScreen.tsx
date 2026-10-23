/**
 * M11г «Поделиться мудбордом» и Z4 «Поделиться картой знака» (волна 5, `21-wave5-spec.md` шаг 8;
 * холст v97 `MoodShare`, `MoodShareFace`, `StarsShare`).
 *
 * Картинку рисует сервер (сторис 1080×1920, ссылка `swapswap.ru/m` или `/z` напечатана на ней:
 * системный лист отдаёт только файл). Здесь — превью, честная строка о том, что на картинке, и
 * одна кнопка. Её лицо на коллаже — предупреждение «После публикации его не отозвать» (гейт legal).
 * Кнопки «в Instagram» нет: только системный лист.
 */
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Ionicons } from '@expo/vector-icons';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { shareStyle } from '../../api/style';
import { MOOD, PaletteMist } from '../../components/style/MoodParts';
import { Img } from '../../components/ui/Img';
import { haptics } from '../../lib/haptics';
import { shareImageFile } from '../../lib/nativeSharing';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useStyleTab } from '../../store/styleTab';
import { useToast } from '../../store/toast';
import { font, space, type as textStyle } from '../../theme';
import type { StyleShare } from '../../types/style';

type Nav = NativeStackNavigationProp<RootStackParamList>;

const NIGHT = '#1C1B36';
const NIGHT_INK = '#F4EAEB';
const NIGHT_MUTED = '#B9AFB7';

export function MoodShareScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const { kind } = useRoute<RouteProp<RootStackParamList, 'MoodShare'>>().params;
  const { width, height } = useWindowDimensions();
  const showToast = useToast((s) => s.show);
  const [share, setShare] = useState<StyleShare | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const stars = kind === 'stars';
  const style = useStyleTab((s) => s.style);
  const palette = stars ? [] : (style?.profile?.palette ?? []).map((c) => c.hex);

  useEffect(() => {
    let alive = true;
    shareStyle(kind)
      .then((s) => {
        if (alive) setShare(s);
      })
      .catch(() => {
        if (alive) setFailed(true);
      });
    return () => {
      alive = false;
    };
  }, [kind, attempt]);
  /** Ещё раз: не загрузилось или ссылка устарела (живёт 10 минут). */
  const load = useCallback(() => {
    setFailed(false);
    setShare(null);
    setAttempt((n) => n + 1);
  }, []);

  const send = async () => {
    if (!share) return;
    setBusy(true);
    haptics.commit();
    track('client:mood_share_open', { kind, face: share.face });
    try {
      const ok = await shareImageFile(share.url, stars ? 'Поделиться картой знака' : 'Поделиться мудбордом', stars ? 'swap-stars' : 'swap-mood');
      if (!ok) showToast('Поделиться получится в новой версии.');
    } catch (e) {
      // Ссылка живёт 10 минут: устарела — берём новую и просим нажать ещё раз.
      if (e instanceof ApiClientError || e instanceof Error) load();
      showToast('Не получилось. Попробуй ещё раз.');
    } finally {
      setBusy(false);
    }
  };

  const ink = stars ? NIGHT_INK : MOOD.ink;
  const muted = stars ? NIGHT_MUTED : MOOD.muted;
  // Превью 9:16 — сколько влезает между заголовком и кнопкой.
  const previewH = Math.min(448, Math.max(300, height - insets.top - insets.bottom - 330));
  const previewW = Math.min(Math.round((previewH * 9) / 16), width - 96);
  const note = stars
    ? 'Без имени, номера и даты рождения.'
    : share?.face
      ? 'На коллаже ты. После публикации его не отозвать.'
      : 'Без имени, номера и даты: слова, коллаж и знак SWAP.';

  return (
    <View
      style={[
        styles.root,
        { backgroundColor: stars ? NIGHT : MOOD.paper, paddingTop: insets.top, paddingBottom: insets.bottom + 16 },
      ]}
    >
      <StatusBar style={stars ? 'light' : 'dark'} />
      <PaletteMist palette={palette} />
      {/* Шапка как у `Screen` («‹ заголовок» одной строкой, владелец 23.10), но своего цвета:
          у карты знака ночная бумага, а `Screen` рисует шапку цветом текста дня. */}
      <View style={styles.header}>
        <Pressable
          onPress={() => nav.goBack()}
          hitSlop={{ top: 12, bottom: 12, left: 16, right: 12 }}
          accessibilityRole="button"
          accessibilityLabel="Назад"
          style={styles.back}
        >
          <View style={[styles.chevron, { borderColor: ink }]} />
        </Pressable>
        <Text style={[styles.title, { color: ink }]} numberOfLines={1} accessibilityRole="header">
          {stars ? 'Поделиться картой знака' : 'Поделиться мудбордом'}
        </Text>
      </View>
      {/* Холст `StarsShare`: у карты знака строка — подзаголовком, у мудборда — под превью. */}
      {stars ? <Text style={[styles.lead, { color: muted }]}>{note}</Text> : null}

      <View style={[styles.preview, { width: previewW, height: previewH }, stars && styles.previewNight]}>
        {share ? (
          <Img
            uri={share.url}
            style={styles.previewImg}
            contentFit="cover"
            accessibilityLabel={stars ? 'Картинка для сторис: знак, вкус, палитра' : 'Картинка для сторис: коллаж, три слова, палитра'}
          />
        ) : failed ? (
          <Pressable onPress={load} accessibilityRole="button" style={styles.retry}>
            <Text style={[styles.retryText, { color: muted }]}>Не загрузилось. Повторить</Text>
          </Pressable>
        ) : (
          <ActivityIndicator color={muted} />
        )}
      </View>
      {stars ? null : (
        <Text style={[styles.note, { color: share?.face ? ink : muted }, share?.face && styles.noteStrong]}>{note}</Text>
      )}

      <View style={styles.flex} />
      <Pressable
        onPress={() => void send()}
        disabled={!share || busy}
        accessibilityRole="button"
        accessibilityState={{ disabled: !share || busy, busy }}
        style={({ pressed }) => [
          styles.cta,
          { backgroundColor: stars ? NIGHT_INK : MOOD.dark },
          (!share || busy) && styles.ctaOff,
          pressed && styles.pressed,
        ]}
      >
        {busy ? (
          <ActivityIndicator color={stars ? NIGHT : '#ffffff'} />
        ) : (
          <>
            <Ionicons name="share-outline" size={18} color={stars ? NIGHT : '#ffffff'} />
            <Text style={[styles.ctaText, { color: stars ? NIGHT : '#ffffff' }]}>Поделиться</Text>
          </>
        )}
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: space.gutter },
  flex: { flex: 1 },
  // Как шапка `Screen`: поля 16 сверху и снизу, «‹» в коробке 24×32, заголовок 21/26.
  header: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingTop: space.md, paddingBottom: space.md },
  back: { width: 24, height: 32, alignItems: 'flex-start', justifyContent: 'center' },
  chevron: {
    width: 10,
    height: 10,
    borderBottomWidth: 2.5,
    borderLeftWidth: 2.5,
    transform: [{ rotate: '45deg' }],
    marginLeft: 2,
  },
  title: { ...textStyle.screen, flexShrink: 1 },
  lead: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21 },
  preview: {
    alignSelf: 'center',
    marginTop: 16,
    borderRadius: 16,
    overflow: 'hidden',
    backgroundColor: '#ece0e5',
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#2c2a26',
    shadowOpacity: 0.3,
    shadowRadius: 22,
    shadowOffset: { width: 0, height: 18 },
    elevation: 8,
  },
  previewNight: { backgroundColor: '#232240' },
  previewImg: { width: '100%', height: '100%' },
  retry: { minHeight: 44, paddingHorizontal: 16, justifyContent: 'center' },
  retryText: { fontFamily: font.semibold, fontSize: 14, textAlign: 'center' },
  note: { marginTop: 14, marginHorizontal: 8, textAlign: 'center', fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
  noteStrong: { fontFamily: font.semibold, fontSize: 15, lineHeight: 21 },
  cta: { height: 56, borderRadius: 13, flexDirection: 'row', gap: 8, alignItems: 'center', justifyContent: 'center' },
  ctaOff: { opacity: 0.6 },
  ctaText: { fontFamily: font.semibold, fontSize: 16 },
  pressed: { opacity: 0.85 },
});
