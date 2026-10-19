/**
 * Горизонтальная лента значений на ночном полотне (дата рождения 6б, холст `OnbStars`,
 * `08-wave1-spec.md` §3): выбранное — Unbounded 20 с розовой риской, соседи — 14 приглушённо,
 * края гаснут в фон. Без новых пакетов; для скринридера — `adjustable` с «больше / меньше».
 */
import { useEffect, useRef } from 'react';
import type { NativeScrollEvent, NativeSyntheticEvent } from 'react-native';
import { ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';

import { haptics } from '../../lib/haptics';
import { font } from '../../theme';

export const NIGHT = {
  bg: '#1C1B36',
  ink: '#F4EAEB',
  muted: '#B9AFB7',
  tick: '#6F6C8E',
  accent: '#D7406B',
  gold: '#E8D9B5',
} as const;

interface Props<T> {
  label: string;
  values: readonly T[];
  value: T;
  render: (v: T) => string;
  onChange: (v: T) => void;
  /** Шаг ленты: день 44, месяц 60, год 96 (холст). */
  step: number;
}

export function Reel<T>({ label, values, value, render, onChange, step }: Props<T>) {
  const ref = useRef<ScrollView>(null);
  const { width } = useWindowDimensions();
  const inner = width - 48;
  const index = Math.max(0, values.indexOf(value));
  const lastIndex = useRef(index);

  useEffect(() => {
    ref.current?.scrollTo({ x: index * step, animated: false });
    lastIndex.current = index;
    // Только на смену набора (31 → 30 дней): прокрутку пальцем не перебиваем.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [values.length]);

  const settle = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const i = Math.min(values.length - 1, Math.max(0, Math.round(e.nativeEvent.contentOffset.x / step)));
    if (i !== lastIndex.current) {
      lastIndex.current = i;
      haptics.tick();
      const v = values[i];
      if (v !== undefined) onChange(v);
    }
  };

  const nudge = (d: number) => {
    const i = Math.min(values.length - 1, Math.max(0, index + d));
    const v = values[i];
    if (v === undefined) return;
    ref.current?.scrollTo({ x: i * step, animated: true });
    lastIndex.current = i;
    onChange(v);
  };

  return (
    <View
      style={styles.box}
      accessible
      accessibilityRole="adjustable"
      accessibilityLabel={label}
      accessibilityValue={{ text: render(value) }}
      accessibilityActions={[{ name: 'increment' }, { name: 'decrement' }]}
      onAccessibilityAction={(e) => nudge(e.nativeEvent.actionName === 'increment' ? 1 : -1)}
    >
      <ScrollView
        ref={ref}
        horizontal
        showsHorizontalScrollIndicator={false}
        snapToInterval={step}
        decelerationRate="fast"
        onMomentumScrollEnd={settle}
        onScrollEndDrag={(e) => {
          if (Math.abs(e.nativeEvent.velocity?.x ?? 0) < 0.05) settle(e);
        }}
        contentContainerStyle={{ paddingHorizontal: inner / 2 - step / 2 }}
        importantForAccessibility="no-hide-descendants"
      >
        {values.map((v, i) => {
          const on = i === index;
          return (
            <View key={i} style={[styles.cell, { width: step }]}>
              <View style={[styles.tick, on && styles.tickOn]} />
              <Text style={on ? styles.textOn : styles.text} numberOfLines={1}>
                {render(v)}
              </Text>
            </View>
          );
        })}
      </ScrollView>
      <View pointerEvents="none" style={[styles.fade, styles.fadeLeft]} />
      <View pointerEvents="none" style={[styles.fade, styles.fadeRight]} />
    </View>
  );
}

const styles = StyleSheet.create({
  box: { height: 56, marginTop: 8, overflow: 'hidden' },
  cell: { alignItems: 'center', gap: 4, overflow: 'visible' },
  tick: { width: 1.5, height: 8, backgroundColor: NIGHT.tick },
  tickOn: { height: 14, backgroundColor: NIGHT.accent },
  text: { fontFamily: font.regular, fontSize: 14, lineHeight: 24, color: NIGHT.muted },
  textOn: {
    fontFamily: font.display,
    fontSize: 20,
    lineHeight: 24,
    letterSpacing: -0.4,
    color: NIGHT.ink,
  },
  // Края гаснут в ночь: две полупрозрачные шторки без градиентного пакета.
  fade: { position: 'absolute', top: 0, bottom: 0, width: 40, backgroundColor: NIGHT.bg, opacity: 0.55 },
  fadeLeft: { left: 0 },
  fadeRight: { right: 0 },
});
