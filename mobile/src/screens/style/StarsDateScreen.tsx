/**
 * Z1 / Z1′ «Когда у тебя день рождения?» и Z1а «Твой знак» (волна 3, `14-wave3-spec.md` 1.7,
 * холст `StarsDate`, `StarsDateYear`, `StarsSigns`). Ночное полотно и ленты — те же, что у шага
 * входа (`BirthStep`), только полноэкранный экран со «‹» и «Не сейчас».
 *
 * Живая строка знака — по клиентской таблице; с годом Венеру спрашиваем у сервера, когда лента
 * остановилась (не на каждом делении), пока ответа нет — «Венера …». «Готово»: граница Венеры →
 * Z1″, иначе карта знака. «Не сейчас» и «Готово» без касания лент ничего не сохраняют.
 */
import { Ionicons } from '@expo/vector-icons';
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { memo, useCallback, useEffect, useMemo, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { putBirth } from '../../api/onboarding';
import { getStarsPreview } from '../../api/style';
import { NightSky } from '../../components/onboarding2/NightSky';
import { NIGHT, Reel } from '../../components/onboarding2/Wheel';
import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { daysIn, MONTHS_SHORT, SIGNS, signLine, signOf } from '../../lib/zodiac';
import type { SignKey } from '../../lib/zodiac';
import type { RootStackParamList } from '../../navigation/types';
import { useStyleTab } from '../../store/styleTab';
import { useToast } from '../../store/toast';
import { font } from '../../theme';

const THIS_YEAR = new Date().getFullYear();
/** Только годы не позже «18 лет назад»: `too_young` с этого экрана не прилетает (сервер сверяет сам). */
const YEARS: readonly (number | null)[] = [
  null,
  ...Array.from({ length: THIS_YEAR - 18 - 1940 + 1 }, (_, i) => THIS_YEAR - 18 - i),
];
const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1);
const renderDay = (d: number) => String(d);
const renderMonth = (m: number) => MONTHS_SHORT[m - 1] ?? '';
// «без года»: длинная подпись в Unbounded 20 наезжает на соседний год (решение волны 1).
const renderYear = (y: number | null) => (y == null ? 'без года' : String(y));
/** Пауза после последнего деления, прежде чем спросить Венеру у сервера. */
const SETTLE_MS = 450;
const Sky = memo(NightSky);

type Nav = NativeStackNavigationProp<RootStackParamList>;

export function StarsDateScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const route = useRoute<RouteProp<RootStackParamList, 'StarsDate'>>();
  const showToast = useToast((st) => st.show);
  const init = route.params;
  const then = init?.then ?? 'card';

  const [day, setDay] = useState(init?.day ?? 1);
  const [month, setMonth] = useState(init?.month ?? 1);
  const [year, setYear] = useState<number | null>(init?.year ?? null);
  const [touched, setTouched] = useState(init?.day != null);
  const [pickSign, setPickSign] = useState(false);
  const [chosen, setChosen] = useState<SignKey | null>(null);
  const [busy, setBusy] = useState(false);

  const days = useMemo(
    () => Array.from({ length: daysIn(month, year) }, (_, i) => i + 1),
    [month, year],
  );
  const safeDay = Math.min(day, days.length);
  const sign = signOf(safeDay, month);

  // Венера по ответу сервера, когда лента встала. Ответ привязан к дате, на которую спрашивали:
  // другая дата на лентах — строка снова «Венера …», без синхронного сброса в эффекте.
  const dateKey = `${safeDay}.${month}.${year ?? ''}`;
  const [venusFor, setVenusFor] = useState<{ key: string; text: string | null; boundary: boolean } | null>(null);
  const venus = venusFor?.key === dateKey ? venusFor.text : null;
  // Дата на границе Венеры. Сервер повтор той же даты не переспрашивает (выбор переживает повтор),
  // поэтому выбор открываем по превью: иначе обещание «Поменять можно в карте знака» было ложным —
  // «Изменить дату» с той же датой просто закрывалось (сверка 25.10).
  const onBoundary = venusFor?.key === dateKey && venusFor.boundary;
  useEffect(() => {
    if (!touched || year == null) return undefined;
    const key = dateKey;
    const timer = setTimeout(() => {
      getStarsPreview(safeDay, month, year)
        .then((p) =>
          setVenusFor({
            key,
            text: p.venus_prep
              ? `Венера ${p.venus_prep}`
              : p.venus_candidates
                ? 'Венера на границе'
                : null,
            boundary: Boolean(p.venus_candidates?.length),
          }),
        )
        .catch(() => undefined);
    }, SETTLE_MS);
    return () => clearTimeout(timer);
  }, [safeDay, month, year, touched, dateKey]);

  const onDay = useCallback((v: number) => {
    setTouched(true);
    setDay(v);
  }, []);
  const onMonth = useCallback((v: number) => {
    setTouched(true);
    setMonth(v);
  }, []);
  const onYear = useCallback((v: number | null) => {
    setTouched(true);
    setYear(v);
  }, []);

  const finish = (boundary: boolean, saved: { day: number; month: number; year: number | null }) => {
    if (boundary && saved.year != null) {
      track('client:stars_boundary', {});
      nav.replace('StarsBoundary', { day: saved.day, month: saved.month, year: saved.year, then });
      return;
    }
    if (then === 'card') nav.replace('StarsCard', { from: 'after_set' });
    else nav.goBack();
  };

  const saveDate = async () => {
    if (busy) return;
    if (!touched) {
      nav.goBack();
      return;
    }
    setBusy(true);
    try {
      const birth = await putBirth({ day: safeDay, month, year });
      void useStyleTab.getState().refresh(); // вкладка «Стиль» — уже с новым знаком
      haptics.moment();
      track('client:stars_set', { has_year: year != null });
      finish(Boolean(birth.venus_candidates?.length) || onBoundary, { day: safeDay, month, year });
    } catch (e) {
      // `too_young` на этом экране не бывает (в ленте года только 18+), но сервер решает сам.
      showToast(e instanceof ApiClientError && e.message ? e.message : 'Не получилось сохранить.');
    } finally {
      setBusy(false);
    }
  };

  const saveSign = async () => {
    if (busy || chosen == null) return;
    setBusy(true);
    try {
      await putBirth({ sun_sign: chosen });
      void useStyleTab.getState().refresh();
      haptics.moment();
      track('client:stars_manual', {});
      track('client:stars_set', { has_year: false });
      finish(false, { day: 0, month: 0, year: null });
    } catch {
      showToast('Не получилось сохранить.');
    } finally {
      setBusy(false);
    }
  };

  // Сетка открывается с уже отмеченным знаком (холст `StarsSigns`): тем, что дали ленты, иначе
  // сохранённым. «Готово» тогда сразу живое — подтвердить знак одним касанием.
  const openGrid = () => {
    const saved = useStyleTab.getState().stars;
    const known = saved && saved !== 'none' ? SIGNS.find((s) => s.key === saved.sign)?.key : undefined;
    setChosen((prev) => prev ?? (touched ? sign.key : (known ?? null)));
    setPickSign(true);
  };

  const back = () => {
    if (pickSign) setPickSign(false);
    else nav.goBack();
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <StatusBar style="light" />
      <Sky quiet={pickSign} />
      <View style={styles.header}>
        <Pressable onPress={back} hitSlop={8} accessibilityRole="button" accessibilityLabel="Назад" style={styles.back}>
          <Ionicons name="chevron-back" size={24} color={NIGHT.ink} />
        </Pressable>
        <Pressable onPress={() => nav.goBack()} hitSlop={8} accessibilityRole="button" style={styles.later}>
          <Text style={styles.laterText}>Не сейчас</Text>
        </Pressable>
      </View>
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        {pickSign ? (
          <>
            <Text style={styles.title} accessibilityRole="header">
              Твой знак
            </Text>
            <Text style={styles.body}>
              Без даты посчитаю только Солнце. Венера появится, если укажешь дату с годом.
            </Text>
            <View style={styles.grid} accessibilityRole="radiogroup" accessibilityLabel="Знак">
              {SIGNS.map((s) => {
                const on = chosen === s.key;
                return (
                  <Pressable
                    key={s.key}
                    onPress={() => {
                      haptics.tick();
                      setChosen(s.key);
                    }}
                    accessibilityRole="radio"
                    accessibilityState={{ checked: on }}
                    style={({ pressed }) => [styles.tile, on && styles.tileOn, pressed && styles.pressed]}
                  >
                    <Text style={[styles.tileGlyph, on && styles.tileOnText]}>{s.glyph}</Text>
                    <Text style={[styles.tileName, on && styles.tileOnText]}>{s.name}</Text>
                  </Pressable>
                );
              })}
            </View>
          </>
        ) : (
          <>
            <Text style={styles.title} accessibilityRole="header">
              Когда у тебя день рождения?
            </Text>
            <Text style={styles.body}>Необязательно. Чтобы собрать образы в духе твоего знака.</Text>
            <View style={styles.reels}>
              <Reel label="День" values={days} value={safeDay} render={renderDay} onChange={onDay} step={44} />
              <Reel label="Месяц" values={MONTHS} value={month} render={renderMonth} onChange={onMonth} step={60} />
              <Reel
                label="Год, только для Венеры"
                values={YEARS}
                value={year}
                render={renderYear}
                onChange={onYear}
                step={104}
              />
            </View>
            <View style={styles.signLine} accessibilityLiveRegion="polite">
              <Text style={styles.signGlyph}>{touched ? sign.glyph : ''}</Text>
              <Text style={styles.signText}>
                {!touched
                  ? ' '
                  : year == null
                    ? signLine(sign)
                    : `${sign.name} · ${venus ?? 'Венера …'}`}
              </Text>
            </View>
            <Text style={styles.note}>
              Дату используем только для расчёта знаков. Удалить можно на вкладке «Стиль», в «Что учитываю в образах».
            </Text>
            <Pressable onPress={openGrid} accessibilityRole="button" style={styles.linkRow} hitSlop={6}>
              <Text style={styles.link}>Знаю знак, выберу сама ›</Text>
            </Pressable>
          </>
        )}
      </ScrollView>
      <Pressable
        onPress={pickSign ? () => void saveSign() : () => void saveDate()}
        disabled={busy || (pickSign && chosen == null)}
        accessibilityRole="button"
        accessibilityState={{ disabled: busy || (pickSign && chosen == null) }}
        style={({ pressed }) => [
          styles.cta,
          pickSign && chosen == null && styles.ctaOff,
          pressed && styles.pressed,
        ]}
      >
        <Text style={styles.ctaText}>Готово</Text>
      </Pressable>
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
  later: { minHeight: 44, justifyContent: 'center' },
  laterText: { fontFamily: font.semibold, fontSize: 14, color: NIGHT.muted },
  scroll: { paddingBottom: 12 },
  title: {
    marginTop: 12,
    fontFamily: font.display,
    fontSize: 28,
    lineHeight: 32,
    letterSpacing: -0.5,
    color: NIGHT.ink,
  },
  body: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: NIGHT.muted },
  reels: { marginTop: 10 },
  signLine: { marginTop: 18, minHeight: 32, flexDirection: 'row', alignItems: 'center', gap: 10 },
  signGlyph: { fontSize: 26, color: NIGHT.gold },
  signText: { flex: 1, fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: NIGHT.gold },
  note: { marginTop: 12, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: NIGHT.muted },
  linkRow: { minHeight: 44, marginTop: 2, justifyContent: 'center' },
  link: { fontFamily: font.semibold, fontSize: 14, color: NIGHT.ink },
  grid: { marginTop: 18, flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  tile: {
    width: '31%',
    flexGrow: 1,
    height: 84,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: 'rgba(244,234,235,0.18)',
    backgroundColor: '#232240',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  tileOn: { backgroundColor: NIGHT.ink, borderColor: NIGHT.ink },
  tileGlyph: { fontSize: 26, lineHeight: 28, color: NIGHT.ink },
  tileName: { fontFamily: font.semibold, fontSize: 13, lineHeight: 16, color: NIGHT.ink },
  tileOnText: { color: NIGHT.bg },
  pressed: { opacity: 0.7 },
  cta: {
    marginTop: 12,
    height: 56,
    borderRadius: 13,
    backgroundColor: NIGHT.ink,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ctaOff: { opacity: 0.5 },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: NIGHT.bg },
});
