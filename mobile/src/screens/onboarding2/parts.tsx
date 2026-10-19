/**
 * Общие куски экранов входа 2.0 (холст: `QuizSwipe`, `Photo`, `PhotoReject`, `WaitFigure`):
 * шапка с «Потом», заголовок Unbounded 26/30, подзаголовок 15/21, полоса прогресса без процентов.
 */
import { useEffect, useState } from 'react';
import { Animated, Easing, Pressable, StyleSheet, Text, View } from 'react-native';
import type { ReactNode } from 'react';
import { useReducedMotion } from 'react-native-reanimated';

import { color, font } from '../../theme';

export function OnbHeader({ left, onLater, laterLabel = 'Потом' }: {
  left?: ReactNode;
  onLater?: () => void;
  laterLabel?: string;
}) {
  return (
    <View style={styles.header}>
      <View style={styles.headerLeft}>{left}</View>
      {onLater ? (
        <Pressable
          onPress={onLater}
          hitSlop={8}
          accessibilityRole="button"
          style={({ pressed }) => [styles.later, pressed && styles.pressed]}
        >
          <Text style={styles.laterText}>{laterLabel}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

export function OnbTitle({ children }: { children: ReactNode }) {
  return (
    <Text style={styles.title} accessibilityRole="header">
      {children}
    </Text>
  );
}

export function OnbBody({ children }: { children: ReactNode }) {
  return <Text style={styles.body}>{children}</Text>;
}

/** Полоса без процентов: бегунок 48 по дорожке (холст `ob-run`); reduce motion — пульс. */
export function RunBar({ width = 120, label }: { width?: number; label: string }) {
  const reduce = useReducedMotion();
  const [t] = useState(() => new Animated.Value(0));
  useEffect(() => {
    const loop = Animated.loop(
      Animated.timing(t, {
        toValue: 1,
        duration: reduce ? 1400 : 1300,
        easing: reduce ? Easing.linear : Easing.inOut(Easing.quad),
        useNativeDriver: true,
      }),
    );
    loop.start();
    return () => loop.stop();
  }, [reduce, t]);
  const runner = reduce
    ? { opacity: t.interpolate({ inputRange: [0, 0.5, 1], outputRange: [0.35, 1, 0.35] }) }
    : { transform: [{ translateX: t.interpolate({ inputRange: [0, 1], outputRange: [-48, width] }) }] };
  return (
    <View
      style={[styles.track, { width }]}
      accessibilityRole="progressbar"
      accessibilityLabel={label}
    >
      <Animated.View style={[styles.runner, reduce && styles.runnerStill, runner]} />
    </View>
  );
}

const styles = StyleSheet.create({
  header: {
    marginTop: 4,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  headerLeft: { flexShrink: 1 },
  later: { minHeight: 44, justifyContent: 'center' },
  laterText: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
  pressed: { opacity: 0.6 },
  title: {
    marginTop: 12,
    fontFamily: font.display,
    fontSize: 26,
    lineHeight: 30,
    letterSpacing: -0.5,
    color: color.ink,
  },
  body: {
    marginTop: 8,
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
  },
  track: {
    height: 4,
    borderRadius: 2,
    backgroundColor: '#e0cfd6',
    overflow: 'hidden',
  },
  runner: {
    position: 'absolute',
    left: 0,
    top: 0,
    width: 48,
    height: 4,
    borderRadius: 2,
    backgroundColor: color.primaryDeep,
  },
  runnerStill: { width: '100%' },
});
