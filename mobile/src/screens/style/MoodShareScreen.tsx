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
import { MOOD } from '../../components/style/MoodParts';
import { Img } from '../../components/ui/Img';
import { haptics } from '../../lib/haptics';
import { shareImageFile } from '../../lib/nativeSharing';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { font } from '../../theme';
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
        { backgroundColor: stars ? NIGHT : MOOD.paper, paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 },
      ]}
    >
      <StatusBar style={stars ? 'light' : 'dark'} />
      <View style={styles.header}>
        <Pressable onPress={() => nav.goBack()} hitSlop={8} accessibilityRole="button" accessibilityLabel="Назад" style={styles.back}>
          <Ionicons name="chevron-back" size={24} color={ink} />
        </Pressable>
        <Pressable onPress={() => nav.goBack()} hitSlop={8} accessibilityRole="button" style={styles.close}>
          <Text style={[styles.closeText, { color: muted }]}>Закрыть</Text>
        </Pressable>
      </View>
      <Text style={[styles.title, { color: ink }]} accessibilityRole="header">
        {stars ? 'Поделиться картой знака' : 'Поделиться мудбордом'}
      </Text>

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
      <Text style={[styles.note, { color: share?.face ? ink : muted }, share?.face && styles.noteStrong]}>{note}</Text>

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
  root: { flex: 1, paddingHorizontal: 24 },
  flex: { flex: 1 },
  header: { minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  back: { width: 44, height: 44, marginLeft: -10, alignItems: 'center', justifyContent: 'center' },
  close: { minHeight: 44, justifyContent: 'center' },
  closeText: { fontFamily: font.semibold, fontSize: 15 },
  title: { marginTop: 4, fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.5 },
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
