/**
 * Горизонтальная лента значений на ночном полотне (дата рождения 6б, холст `OnbStars`,
 * `08-wave1-spec.md` §3): выбранное — Unbounded 20 с розовой риской, соседи — 14 приглушённо.
 * Живая (владелец 19.10): выбор, подсветка и щелчок хаптики идут под пальцем, а не после
 * отпускания; ячейки плавно перетекают из «соседа» в «выбранное» по позиции прокрутки; к краям
 * ленты ячейки сами гаснут (прозрачностью, а не накладкой цвета фона: под лентой живое небо).
 *
 * Останавливается только на значении: явные точки остановки плюс доводка на UI-потоке, если
 * лента всё же встала между ними. Начальная позиция задаётся один раз — смена значения под
 * пальцем не двигает ленту (иначе она дёргалась на каждом делении). Ячейки не перерисовываются от
 * смены значения: всё движение — на UI-потоке. Без новых пакетов; для скринридера — `adjustable`.
 */
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { StyleSheet, useWindowDimensions, View } from 'react-native';
import Animated, {
  runOnJS,
  scrollTo,
  useAnimatedRef,
  useAnimatedScrollHandler,
  useAnimatedStyle,
  useSharedValue,
} from 'react-native-reanimated';
import type { SharedValue } from 'react-native-reanimated';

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

/** Подпись шире ячейки: длинная подпись в Unbounded 20 не обрезается шагом ленты. */
const LABEL_W = 200;
/** Сосед — Golos 14, выбранное — Unbounded 20: при перетекании сосед растёт до 20/14. */
const GROW = 20 / 14;
/** Полоса угасания к краю ленты (холст: 56 px). */
const FADE = 56;

interface Props<T> {
  label: string;
  values: readonly T[];
  value: T;
  render: (v: T) => string;
  onChange: (v: T) => void;
  /** Шаг ленты: день 44, месяц 60, год 104 (холст 96; длинная подпись иначе наезжает на год). */
  step: number;
}

function ReelImpl<T>({ label, values, value, render, onChange, step }: Props<T>) {
  const ref = useAnimatedRef<Animated.ScrollView>();
  const { width } = useWindowDimensions();
  const inner = width - 48;
  const index = Math.max(0, values.indexOf(value));
  const last = values.length - 1;
  const x = useSharedValue(index * step);
  const at = useSharedValue(index);
  // Только первая позиция: дальше ленту двигает палец, а не проп.
  const [startOffset] = useState(() => ({ x: index * step, y: 0 }));
  const offsets = useMemo(() => values.map((_, i) => i * step), [values, step]);

  useEffect(() => {
    at.set(index);
    ref.current?.scrollTo({ x: index * step, animated: false });
    // Только на смену набора (31 → 30 дней): прокрутку пальцем не перебиваем.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [values.length]);

  // Обработчик прокрутки не пересоздаётся от смены значения (иначе посреди свайпа он
  // перерегистрировался бы на каждом делении): свежие значения и колбэк — через ref.
  const latest = useRef({ values, onChange });
  useEffect(() => {
    latest.current = { values, onChange };
  }, [values, onChange]);
  const pick = useCallback((i: number) => {
    haptics.tick();
    const v = latest.current.values[i];
    if (v !== undefined) latest.current.onChange(v);
  }, []);

  const onScroll = useAnimatedScrollHandler({
    // Выбор — под пальцем: ячейка у риски становится значением сразу, а не после отпускания.
    onScroll: (e) => {
      x.set(e.contentOffset.x);
      const i = Math.min(last, Math.max(0, Math.round(e.contentOffset.x / step)));
      if (i !== at.get()) {
        at.set(i);
        runOnJS(pick)(i);
      }
    },
    // Доводка: отпустили без разгона или инерция встала между значениями — доезжаем до ближайшего.
    onEndDrag: (e) => {
      if (Math.abs(e.velocity?.x ?? 0) > 0.05) return;
      const target = Math.min(last, Math.max(0, Math.round(e.contentOffset.x / step))) * step;
      if (Math.abs(target - e.contentOffset.x) > 0.5) scrollTo(ref, target, 0, true);
    },
    onMomentumEnd: (e) => {
      const target = Math.min(last, Math.max(0, Math.round(e.contentOffset.x / step))) * step;
      if (Math.abs(target - e.contentOffset.x) > 0.5) scrollTo(ref, target, 0, true);
    },
  });

  const nudge = (d: number) => {
    const i = Math.min(last, Math.max(0, index + d));
    if (i === index) return;
    at.set(i);
    ref.current?.scrollTo({ x: i * step, animated: true });
    const v = values[i];
    if (v !== undefined) onChange(v);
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
      <Animated.ScrollView
        ref={ref}
        horizontal
        showsHorizontalScrollIndicator={false}
        snapToOffsets={offsets}
        decelerationRate="fast"
        scrollEventThrottle={16}
        onScroll={onScroll}
        contentOffset={startOffset}
        contentContainerStyle={{ paddingHorizontal: inner / 2 - step / 2 }}
        importantForAccessibility="no-hide-descendants"
      >
        {values.map((v, i) => (
          <Cell key={i} i={i} step={step} half={inner / 2} x={x} text={render(v)} />
        ))}
      </Animated.ScrollView>
    </View>
  );
}

/** Лента перерисовывается только от своего значения или набора: подписи и обработчики снаружи
 *  стабильны (`BirthStep`). */
export const Reel = memo(ReelImpl) as typeof ReelImpl;

const Cell = memo(function Cell({
  i,
  step,
  half,
  x,
  text,
}: {
  i: number;
  step: number;
  /** Половина ширины ленты: на последних 56 px к краю ячейка гаснет. */
  half: number;
  x: SharedValue<number>;
  text: string;
}) {
  // t: 0 — ячейка у риски, 1 — на шаг и дальше. Далёкие ячейки отдают одно и то же значение
  // каждый кадр, и Reanimated не шлёт им обновлений.
  const cellStyle = useAnimatedStyle(() => {
    const d = Math.abs(x.get() - i * step);
    return { opacity: Math.max(0, Math.min(1, (half - d) / FADE)) };
  });
  const onStyle = useAnimatedStyle(() => {
    const t = Math.min(1, Math.abs(x.get() - i * step) / step);
    return { opacity: 1 - t, transform: [{ scale: 1 - (1 - 1 / GROW) * t }] };
  });
  const offStyle = useAnimatedStyle(() => {
    const t = Math.min(1, Math.abs(x.get() - i * step) / step);
    return { opacity: t, transform: [{ scale: GROW - (GROW - 1) * t }] };
  });
  const tickOn = useAnimatedStyle(() => ({
    opacity: 1 - Math.min(1, Math.abs(x.get() - i * step) / step),
  }));

  return (
    <Animated.View style={[styles.cell, { width: step }, cellStyle]}>
      <View style={styles.ticks}>
        <View style={styles.tick} />
        <Animated.View style={[styles.tick, styles.tickOn, tickOn]} />
      </View>
      <View style={styles.labels}>
        <Animated.Text style={[styles.label, styles.text, { left: (step - LABEL_W) / 2 }, offStyle]} numberOfLines={1}>
          {text}
        </Animated.Text>
        <Animated.Text style={[styles.label, styles.textOn, { left: (step - LABEL_W) / 2 }, onStyle]} numberOfLines={1}>
          {text}
        </Animated.Text>
      </View>
    </Animated.View>
  );
});

const styles = StyleSheet.create({
  box: { height: 56, marginTop: 8, overflow: 'hidden' },
  cell: { height: 56, alignItems: 'center', gap: 4, overflow: 'visible' },
  ticks: { width: 2, height: 14, alignItems: 'center' },
  tick: { position: 'absolute', top: 0, width: 1.5, height: 8, backgroundColor: NIGHT.tick },
  tickOn: { height: 14, backgroundColor: NIGHT.accent },
  labels: { alignSelf: 'stretch', height: 28 },
  label: { position: 'absolute', top: 0, width: LABEL_W, textAlign: 'center' },
  text: { fontFamily: font.regular, fontSize: 14, lineHeight: 28, color: NIGHT.muted },
  textOn: {
    fontFamily: font.display,
    fontSize: 20,
    lineHeight: 28,
    letterSpacing: -0.4,
    color: NIGHT.ink,
  },
});
