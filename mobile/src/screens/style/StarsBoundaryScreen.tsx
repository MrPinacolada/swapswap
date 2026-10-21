/**
 * Z1″ «Венера на границе» (волна 3, `14-wave3-spec.md` 1.7, холст `StarsBoundary`): в её день
 * Венера переходила из знака в знак, без времени рождения точнее не сказать — выбор из двух.
 * Тексты карточек и вступление — с сервера (`GET /stars/preview`), падежи там же. «Пропустить» —
 * Венера остаётся пустой, карта знака без строки Венеры.
 */
import { Ionicons } from '@expo/vector-icons';
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { memo, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getStarsPreview, putVenus } from '../../api/style';
import { NightSky } from '../../components/onboarding2/NightSky';
import { NIGHT } from '../../components/onboarding2/Wheel';
import { haptics } from '../../lib/haptics';
import { glyphOf } from '../../lib/zodiac';
import type { RootStackParamList } from '../../navigation/types';
import { useStyleTab } from '../../store/styleTab';
import { useToast } from '../../store/toast';
import { font } from '../../theme';
import type { StarsPreview } from '../../types/style';

const Sky = memo(NightSky);
type Nav = NativeStackNavigationProp<RootStackParamList>;

export function StarsBoundaryScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const { day, month, year, then = 'card' } =
    useRoute<RouteProp<RootStackParamList, 'StarsBoundary'>>().params;
  const showToast = useToast((s) => s.show);
  const [preview, setPreview] = useState<StarsPreview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    getStarsPreview(day, month, year)
      .then((p) => alive && setPreview(p))
      .catch(() => alive && setPreview(null));
    return () => {
      alive = false;
    };
  }, [day, month, year]);

  const next = () => {
    if (then === 'card') nav.replace('StarsCard', { from: 'after_set' });
    else nav.goBack();
  };

  const choose = async (sign: string) => {
    if (busy) return;
    setBusy(sign);
    try {
      await putVenus(sign);
      void useStyleTab.getState().refresh();
      haptics.moment();
      next();
    } catch {
      showToast('Не получилось сохранить.');
    } finally {
      setBusy(null);
    }
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <StatusBar style="light" />
      <Sky />
      <View style={styles.header}>
        <Pressable onPress={() => nav.goBack()} hitSlop={8} accessibilityRole="button" accessibilityLabel="Назад" style={styles.back}>
          <Ionicons name="chevron-back" size={24} color={NIGHT.ink} />
        </Pressable>
        <Pressable onPress={next} hitSlop={8} accessibilityRole="button" style={styles.skip}>
          <Text style={styles.skipText}>Пропустить</Text>
        </Pressable>
      </View>
      <Text style={styles.title} accessibilityRole="header">
        Венера на границе
      </Text>
      {preview?.boundary_lead ? (
        <Text style={styles.body}>
          {preview.boundary_lead} Без времени рождения точнее не скажу, выбери, что ближе.
        </Text>
      ) : null}
      {preview?.boundary ? (
        <View style={styles.cards}>
          {preview.boundary.map((c) => (
            <Pressable
              key={c.sign}
              onPress={() => void choose(c.sign)}
              disabled={busy != null}
              accessibilityRole="button"
              accessibilityLabel={`${c.title}. ${c.text}`}
              style={({ pressed }) => [styles.card, pressed && styles.pressed]}
            >
              <Text style={styles.glyph}>{glyphOf(c.sign)}</Text>
              <Text style={styles.cardTitle}>{c.title}</Text>
              <Text style={styles.cardText}>{c.text}</Text>
              {busy === c.sign ? <ActivityIndicator color={NIGHT.ink} style={styles.spin} /> : null}
            </Pressable>
          ))}
        </View>
      ) : (
        <ActivityIndicator color={NIGHT.muted} style={styles.loading} />
      )}
      <Text style={styles.foot}>Поменять можно в любой момент в карте знака</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: NIGHT.bg, paddingHorizontal: 24 },
  header: {
    marginTop: 4,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  back: { width: 44, height: 44, marginLeft: -10, alignItems: 'center', justifyContent: 'center' },
  skip: { minHeight: 44, justifyContent: 'center' },
  skipText: { fontFamily: font.semibold, fontSize: 14, color: NIGHT.muted },
  title: {
    marginTop: 12,
    fontFamily: font.display,
    fontSize: 28,
    lineHeight: 32,
    letterSpacing: -0.5,
    color: NIGHT.ink,
  },
  body: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: NIGHT.muted },
  cards: { marginTop: 20, flexDirection: 'row', gap: 10 },
  card: {
    flex: 1,
    gap: 8,
    padding: 16,
    borderRadius: 18,
    backgroundColor: '#232240',
    borderWidth: 1,
    borderColor: 'rgba(244,234,235,0.18)',
  },
  glyph: { fontSize: 30, lineHeight: 32, color: NIGHT.ink },
  cardTitle: { fontFamily: font.bold, fontSize: 17, lineHeight: 22, color: NIGHT.ink },
  cardText: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: NIGHT.muted },
  spin: { position: 'absolute', top: 16, right: 16 },
  loading: { marginTop: 40 },
  pressed: { opacity: 0.75 },
  foot: {
    marginTop: 'auto',
    paddingTop: 12,
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 18,
    color: NIGHT.muted,
    textAlign: 'center',
  },
});
