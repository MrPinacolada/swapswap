/**
 * Общие куски анкеты «Твой мудборд» v4 (холст «Фаза 4», артборды Mb4*; система фазы 3: бумага
 * #F3EEE7, Unbounded/Golos, кнопки #232323, акцент #9b3a57): шапка «‹ шаг … справа», полоса
 * прогресса, чипы четырёх состояний, точки, главная кнопка и ссылка.
 */
import { Ionicons } from '@expo/vector-icons';
import type { ReactNode } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font } from '../../theme';

export const PAPER = '#F3EEE7';
export const ACCENT = '#9b3a57';
const DOT_OFF = '#d8c9cf';
const TRACK = '#e4d8dd';

export function M4Bar({
  step,
  onBack,
  right,
  onRight,
}: {
  step?: string;
  onBack?: () => void;
  right?: string;
  onRight?: () => void;
}) {
  return (
    <View style={styles.bar}>
      {onBack ? (
        <Pressable
          onPress={onBack}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel="Назад"
          style={({ pressed }) => [styles.back, pressed && styles.pressed]}
        >
          <Ionicons name="chevron-back" size={24} color={color.ink} />
        </Pressable>
      ) : (
        <View style={styles.noBack} />
      )}
      <Text style={styles.step}>{step ?? ''}</Text>
      {right && onRight ? (
        <Pressable
          onPress={onRight}
          hitSlop={8}
          accessibilityRole="button"
          style={({ pressed }) => [styles.right, pressed && styles.pressed]}
        >
          <Text style={styles.rightText}>{right}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

export function M4Progress({ frac }: { frac: number }) {
  return (
    <View
      style={styles.track}
      accessibilityRole="progressbar"
      accessibilityValue={{ min: 0, max: 100, now: Math.round(frac * 100) }}
    >
      <View style={[styles.fill, { width: `${Math.round(Math.min(1, Math.max(0, frac)) * 100)}%` }]} />
    </View>
  );
}

export function M4Title({ children, top = 12 }: { children: ReactNode; top?: number }) {
  return (
    <Text style={[styles.title, { marginTop: top }]} accessibilityRole="header">
      {children}
    </Text>
  );
}

export function M4Sub({ children, top = 8 }: { children: ReactNode; top?: number }) {
  return <Text style={[styles.sub, { marginTop: top }]}>{children}</Text>;
}

export function M4Q({ children, hint }: { children: ReactNode; hint?: string }) {
  return (
    <Text style={styles.q}>
      {children}
      {hint ? <Text style={styles.qHint}>{` ${hint}`}</Text> : null}
    </Text>
  );
}

export function M4Main({
  label,
  onPress,
  busy,
  disabled,
}: {
  label: string;
  onPress: () => void;
  busy?: boolean;
  disabled?: boolean;
}) {
  return (
    <Pressable
      onPress={onPress}
      disabled={busy || disabled}
      accessibilityRole="button"
      accessibilityState={{ disabled: !!(busy || disabled), busy: !!busy }}
      style={({ pressed }) => [styles.main, disabled && styles.off, pressed && styles.pressed]}
    >
      {busy ? <ActivityIndicator color={color.white} /> : <Text style={styles.mainText}>{label}</Text>}
    </Pressable>
  );
}

export function M4Link({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      hitSlop={6}
      accessibilityRole="button"
      style={({ pressed }) => [styles.link, pressed && styles.pressed]}
    >
      <Text style={styles.linkText}>{label}</Text>
    </Pressable>
  );
}

/** Затухание списка над закреплённой кнопкой (холст Mb4About, Mb4Limits): ставится сразу перед ней. */
export function M4Fade() {
  return <View style={styles.fade} pointerEvents="none" />;
}

/** `on` — слово «да» (акцент), `no` — «нет» (пунктир, зачёркнуто), `pick` — выбран ответ. */
export type ChipState = '' | 'on' | 'no' | 'pick';

export function M4Chip({
  label,
  state,
  onPress,
  role = 'checkbox',
  swatch,
}: {
  label: string;
  state: ChipState;
  onPress: () => void;
  role?: 'checkbox' | 'radio';
  swatch?: string;
}) {
  const checked = state !== '';
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole={role}
      accessibilityState={{ checked }}
      accessibilityHint={state === 'no' ? 'Отмечено «не моё»' : undefined}
      style={({ pressed }) => [
        styles.chip,
        swatch != null && styles.chipSwatch,
        state === 'on' && styles.chipOn,
        state === 'no' && styles.chipNo,
        state === 'pick' && styles.chipPick,
        pressed && styles.pressed,
      ]}
    >
      {swatch != null ? <View style={[styles.swatch, { backgroundColor: swatch }]} /> : null}
      <Text
        style={[
          styles.chipText,
          state === 'on' && styles.chipOnText,
          state === 'no' && styles.chipNoText,
          state === 'pick' && styles.chipOnText,
        ]}
      >
        {label}
      </Text>
    </Pressable>
  );
}

export function M4Chips({ children, top = 10, gap = 8 }: { children: ReactNode; top?: number; gap?: number }) {
  return <View style={[styles.chips, { marginTop: top, gap }]}>{children}</View>;
}

export function M4Dots({ n, cur, top = 10 }: { n: number; cur: number; top?: number }) {
  return (
    <View style={[styles.dots, { marginTop: top }]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      {Array.from({ length: n }, (_, i) => (
        <View key={i} style={[styles.dot, i === cur && styles.dotOn]} />
      ))}
    </View>
  );
}

/** Одна просьба за раз поверх ожидания (город, долго), у каждой — второй выход ссылкой. */
export function M4Ask({
  title,
  body,
  main,
  onMain,
  alt,
  onAlt,
  busy,
}: {
  title: string;
  body: string;
  main: string;
  onMain: () => void;
  alt?: string;
  onAlt?: () => void;
  busy?: boolean;
}) {
  return (
    <View style={styles.ask} accessibilityRole="summary">
      <Text style={styles.askTitle}>{title}</Text>
      <Text style={styles.askBody}>{body}</Text>
      <M4Main label={main} onPress={onMain} busy={busy} />
      {alt && onAlt ? <M4Link label={alt} onPress={onAlt} /> : <View style={styles.askEnd} />}
    </View>
  );
}

const styles = StyleSheet.create({
  ask: {
    position: 'absolute',
    left: 16,
    right: 16,
    bottom: 30,
    padding: 18,
    paddingBottom: 6,
    borderRadius: 22,
    backgroundColor: color.surface,
    shadowColor: '#2c2a26',
    shadowOpacity: 0.25,
    shadowRadius: 18,
    shadowOffset: { width: 0, height: 10 },
    elevation: 6,
  },
  askTitle: { fontFamily: font.semibold, fontSize: 18, lineHeight: 23, color: color.ink },
  askBody: {
    marginTop: 4,
    marginBottom: 14,
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 19,
    color: color.muted,
  },
  askEnd: { height: 12 },
  fade: {
    height: 48,
    marginTop: -48,
    experimental_backgroundImage: `linear-gradient(180deg, rgba(243,238,231,0) 0%, ${PAPER} 100%)`,
  },
  bar: { minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 4 },
  back: { width: 44, height: 44, marginLeft: -12, alignItems: 'center', justifyContent: 'center' },
  noBack: { width: 0 },
  step: { flex: 1, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  right: { minHeight: 44, justifyContent: 'center' },
  rightText: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
  pressed: { opacity: 0.6 },
  off: { opacity: 0.35 },
  track: { height: 4, borderRadius: 2, backgroundColor: TRACK, marginTop: 2, overflow: 'hidden' },
  fill: { height: 4, borderRadius: 2, backgroundColor: color.ink },
  title: {
    fontFamily: font.display,
    fontSize: 26,
    lineHeight: 30,
    letterSpacing: -0.5,
    color: color.ink,
  },
  sub: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  q: { marginTop: 16, fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  qHint: { fontFamily: font.regular, fontSize: 14, color: color.muted },
  main: {
    height: 56,
    borderRadius: 13,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  mainText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  link: { alignSelf: 'center', minHeight: 44, justifyContent: 'center', marginTop: 4 },
  linkText: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
  chips: { flexDirection: 'row', flexWrap: 'wrap' },
  chip: {
    minHeight: 36,
    paddingHorizontal: 13,
    borderRadius: 18,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    flexDirection: 'row',
    alignItems: 'center',
  },
  chipSwatch: { minHeight: 38, paddingLeft: 8, paddingRight: 12, gap: 6, borderRadius: 19 },
  chipOn: { backgroundColor: ACCENT, borderColor: ACCENT },
  chipNo: { backgroundColor: 'transparent', borderColor: color.ink, borderStyle: 'dashed', borderWidth: 1.5 },
  chipPick: { backgroundColor: color.ink, borderColor: color.ink },
  chipText: { fontFamily: font.regular, fontSize: 14, lineHeight: 18, color: color.ink },
  chipOnText: { fontFamily: font.semibold, color: color.white },
  chipNoText: { color: color.muted, textDecorationLine: 'line-through' },
  swatch: {
    width: 20,
    height: 20,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: 'rgba(39,33,40,0.2)',
  },
  dots: { flexDirection: 'row', justifyContent: 'center', gap: 6 },
  dot: { width: 6, height: 6, borderRadius: 3, backgroundColor: DOT_OFF },
  dotOn: { width: 18, backgroundColor: color.ink },
});
