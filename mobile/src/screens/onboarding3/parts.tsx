/**
 * Общие куски входа 3 (SPEC-3, шаг 13; холст v121–v122, артборды В1–В8): шапка «‹ n из N …
 * Пропустить», главная кнопка внизу, чипы и карточка-просьба на ожидании коллажа.
 */
import { Ionicons } from '@expo/vector-icons';
import type { ReactNode } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import type { Onboarding3ParamList } from '../../navigation/types';
import { useOnboarding2 } from '../../store/onboarding2';
import { color, font } from '../../theme';

export const PAPER = '#F3EEE7';

const ROUTE: Record<string, keyof Onboarding3ParamList> = {
  mood: 'Onb3Mood',
  photo: 'Onb3Photo',
  collage: 'Onb3Collage',
  nit: 'Onb3Nit',
};

/**
 * Шаг уже пройден (409 `onboarding_step`: ответ на переход потерялся, второе устройство, двойной
 * тап): не «Нет связи», а туда, где она по серверу (tester 17.11, находка 3). → `true`, если
 * разобрались.
 */
export async function resyncStep(e: unknown, replace: (route: keyof Onboarding3ParamList) => void): Promise<boolean> {
  if (!(e instanceof ApiClientError) || e.code !== 'onboarding_step') return false;
  const st = await useOnboarding2.getState().refresh();
  if (!st) return false;
  if (st.step === 'done') {
    await useOnboarding2.getState().finish();
    return true;
  }
  const route = ROUTE[st.step];
  if (route) replace(route);
  return true;
}

export function Onb3Bar({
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
      ) : null}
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

export function Onb3Title({ children }: { children: ReactNode }) {
  return (
    <Text style={styles.title} accessibilityRole="header">
      {children}
    </Text>
  );
}

export function Onb3Sub({ children }: { children: ReactNode }) {
  return <Text style={styles.sub}>{children}</Text>;
}

export function Onb3Main({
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
      style={({ pressed }) => [styles.main, (disabled || busy) && styles.dim, pressed && styles.pressed]}
    >
      {busy ? <ActivityIndicator color={color.white} /> : <Text style={styles.mainText}>{label}</Text>}
    </Pressable>
  );
}

export function Onb3Link({ label, onPress }: { label: string; onPress: () => void }) {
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

export function Onb3Chips({
  options,
  selected,
  onToggle,
}: {
  options: { key: string; label: string }[];
  selected: string[];
  onToggle: (key: string) => void;
}) {
  return (
    <View style={styles.chips}>
      {options.map((o) => {
        const on = selected.includes(o.key);
        return (
          <Pressable
            key={o.key}
            onPress={() => onToggle(o.key)}
            accessibilityRole="checkbox"
            accessibilityState={{ checked: on }}
            style={[styles.chip, on && styles.chipOn]}
          >
            <Text style={[styles.chipText, on && styles.chipOnText]}>{o.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

/** Одна просьба за раз поверх ожидания коллажа (гейт пути 17.11), у каждой — «Потом». */
export function AskCard({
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
  alt: string;
  onAlt: () => void;
  busy?: boolean;
}) {
  return (
    <View style={styles.ask} accessibilityRole="summary">
      <Text style={styles.askTitle}>{title}</Text>
      <Text style={styles.askBody}>{body}</Text>
      <Onb3Main label={main} onPress={onMain} busy={busy} />
      <Onb3Link label={alt} onPress={onAlt} />
    </View>
  );
}

const styles = StyleSheet.create({
  bar: { marginTop: 4, minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 4 },
  back: { width: 44, height: 44, marginLeft: -12, alignItems: 'center', justifyContent: 'center' },
  step: { flex: 1, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  right: { minHeight: 44, justifyContent: 'center' },
  rightText: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
  pressed: { opacity: 0.6 },
  dim: { opacity: 0.5 },
  title: {
    marginTop: 12,
    fontFamily: font.display,
    fontSize: 26,
    lineHeight: 30,
    letterSpacing: -0.5,
    color: color.ink,
  },
  sub: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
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
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12 },
  chip: {
    minHeight: 40,
    paddingHorizontal: 14,
    borderRadius: 20,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    justifyContent: 'center',
  },
  chipOn: { backgroundColor: color.ink, borderColor: color.ink },
  chipText: { fontFamily: font.medium, fontSize: 14, color: color.ink },
  chipOnText: { color: color.white },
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
});
