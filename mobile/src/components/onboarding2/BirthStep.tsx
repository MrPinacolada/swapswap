/**
 * 6б «Когда у тебя день рождения?» (холст `OnbStars`, `08-wave1-spec.md` §3): ночное полотно,
 * три ленты (день, месяц, год с «без года»), живая строка знака, «Знаю знак, выберу сама».
 * Необязательно: «Потом» и «Готово» без касания лент ничего не сохраняют. Младше 18 — сервер
 * отвечает `too_young` и дату не хранит; экран ведёт это как «не указывать» (владелец 19.10).
 */
import { StatusBar } from 'expo-status-bar';
import { memo, useCallback, useMemo, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { putBirth } from '../../api/onboarding';
import { track } from '../../lib/telemetry';
import { daysIn, MONTHS_SHORT, SIGNS, signLine, signOf } from '../../lib/zodiac';
import type { SignKey } from '../../lib/zodiac';
import { font } from '../../theme';
import { NightSky } from './NightSky';
import { NIGHT, Reel } from './Wheel';

const THIS_YEAR = new Date().getFullYear();
const YEARS: readonly (number | null)[] = [
  null,
  ...Array.from({ length: THIS_YEAR - 18 - 1940 + 1 }, (_, i) => THIS_YEAR - 18 - i),
];
const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1);

const renderDay = (d: number) => String(d);
const renderMonth = (m: number) => MONTHS_SHORT[m - 1] ?? '';
// «без года», а не «не указывать»: длинная подпись в Unbounded 20 наезжала на соседний год.
const renderYear = (y: number | null) => (y == null ? 'без года' : String(y));
/** Небо не перерисовывается от каждого деления ленты: его меняет только список знаков. */
const Sky = memo(NightSky);

export function BirthStep({
  topInset,
  bottomInset,
  status,
  onDone,
}: {
  topInset: number;
  bottomInset: number;
  /** Плашка сверху: «Примеряю на тебе» или «Образ готов»; `null` — вход без примерки. */
  status: React.ReactNode | null;
  onDone: () => void;
}) {
  const [day, setDay] = useState(1);
  const [month, setMonth] = useState(1);
  const [year, setYear] = useState<number | null>(null);
  const [touched, setTouched] = useState(false);
  const [pickSign, setPickSign] = useState(false);
  const [busy, setBusy] = useState(false);

  const days = useMemo(
    () => Array.from({ length: daysIn(month, year) }, (_, i) => i + 1),
    [month, year],
  );
  const sign = signOf(Math.min(day, days.length), month);

  const save = async (body: Parameters<typeof putBirth>[0]) => {
    if (busy) return;
    setBusy(true);
    try {
      await putBirth(body);
      track('client:stars_set', { has_year: 'year' in body && body.year != null });
    } catch {
      // `too_young` — как «не указывать»: без ошибки на экране. Сеть — тоже дальше: шаг
      // необязательный, держать на нём человека незачем.
    } finally {
      setBusy(false);
      onDone();
    }
  };

  const done = () => {
    if (!touched) {
      onDone();
      return;
    }
    void save({ day: Math.min(day, days.length), month, year });
  };

  // Стабильные обработчики и подписи: ленты не перерисовываются от соседних лент и строки знака.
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

  return (
    <View style={[styles.root, { paddingTop: topInset + 4, paddingBottom: bottomInset + 16 }]}>
      {/* Ночь требует светлых часов и батареи; компонент стековый, на уходе стиль вернётся. */}
      <StatusBar style="light" />
      <Sky quiet={pickSign} />
      <ScrollView contentContainerStyle={styles.scroll} showsVerticalScrollIndicator={false}>
        <View style={styles.header}>
          {status ?? <View />}
          <Pressable onPress={onDone} hitSlop={8} accessibilityRole="button" style={styles.later}>
            <Text style={styles.laterText}>Потом</Text>
          </Pressable>
        </View>
        <Text style={styles.title} accessibilityRole="header">
          Когда у тебя день рождения?
        </Text>
        <Text style={styles.body}>
          {status != null ? 'Пока образ примеряется. ' : ''}Необязательно: соберу образы и в духе твоего знака.
        </Text>

        {pickSign ? (
          <View style={styles.signs} accessibilityRole="radiogroup" accessibilityLabel="Знак">
            {SIGNS.map((s) => (
              <Pressable
                key={s.key}
                onPress={() => void save({ sun_sign: s.key as SignKey })}
                disabled={busy}
                accessibilityRole="radio"
                accessibilityState={{ checked: false }}
                style={({ pressed }) => [styles.signRow, pressed && styles.pressed]}
              >
                <Text style={styles.glyph}>{s.glyph}</Text>
                <Text style={styles.signName}>{s.name}</Text>
              </Pressable>
            ))}
          </View>
        ) : (
          <>
            <View style={styles.reels}>
              <Reel
                label="День"
                values={days}
                value={Math.min(day, days.length)}
                render={renderDay}
                onChange={onDay}
                step={44}
              />
              <Reel
                label="Месяц"
                values={MONTHS}
                value={month}
                render={renderMonth}
                onChange={onMonth}
                step={60}
              />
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
              <Text style={styles.signText}>{touched ? signLine(sign) : ' '}</Text>
            </View>
            <Text style={styles.note}>
              Дату используем только для расчёта знаков. Удалить можно на вкладке «Стиль», в «Что учитываю в образах».
            </Text>
            <Pressable
              onPress={() => setPickSign(true)}
              accessibilityRole="button"
              style={styles.linkRow}
              hitSlop={6}
            >
              <Text style={styles.link}>Знаю знак, выберу сама ›</Text>
            </Pressable>
          </>
        )}
      </ScrollView>
      <Pressable
        onPress={pickSign ? () => setPickSign(false) : done}
        disabled={busy}
        accessibilityRole="button"
        style={({ pressed }) => [styles.cta, pressed && styles.pressed]}
      >
        <Text style={styles.ctaText}>{pickSign ? 'Назад к дате' : 'Готово'}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: NIGHT.bg, paddingHorizontal: 24 },
  scroll: { paddingBottom: 12 },
  header: {
    marginTop: 4,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  later: { minHeight: 44, justifyContent: 'center' },
  laterText: { fontFamily: font.semibold, fontSize: 14, color: NIGHT.muted },
  title: {
    marginTop: 12,
    fontFamily: font.display,
    fontSize: 28,
    lineHeight: 32,
    letterSpacing: -0.5,
    color: NIGHT.ink,
  },
  body: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: NIGHT.muted },
  reels: { marginTop: 10, marginHorizontal: 0 },
  signLine: { marginTop: 18, minHeight: 32, flexDirection: 'row', alignItems: 'center', gap: 10 },
  signGlyph: { fontSize: 26, color: NIGHT.gold },
  signText: { flex: 1, fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: NIGHT.gold },
  note: { marginTop: 12, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: NIGHT.muted },
  linkRow: { minHeight: 44, marginTop: 2, justifyContent: 'center' },
  link: { fontFamily: font.semibold, fontSize: 14, color: NIGHT.ink },
  signs: { marginTop: 16 },
  signRow: {
    minHeight: 48,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    borderBottomWidth: 1,
    borderBottomColor: 'rgba(244,234,235,0.12)',
  },
  glyph: { width: 28, fontSize: 22, color: NIGHT.gold, textAlign: 'center' },
  signName: { fontFamily: font.semibold, fontSize: 16, color: NIGHT.ink },
  pressed: { opacity: 0.7 },
  cta: {
    marginTop: 12,
    height: 56,
    borderRadius: 13,
    backgroundColor: NIGHT.ink,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: NIGHT.bg },
});
