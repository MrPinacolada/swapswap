import { Pressable, StyleSheet, Text, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';
import Animated, { FadeIn, FadeOut, ReduceMotion } from 'react-native-reanimated';

import { color, dur, font, radius, z } from '../../theme';

/**
 * Разовая подсказка чернилами (кадр 8 и тултип диска): плашка `ink` с белым текстом и носиком.
 * Носик сверху слева указывает на заголовок ленты (`placement="below"`), носик снизу по центру
 * указывает на диск «Отдать» в баре (`placement="above"`). Тап по плашке закрывает её; появление
 * и уход кроссфейдом `dur.d2`, под reduce-motion мгновенно.
 *
 * Флаг показа серверный (`hint_*_seen` в `/users/me`), решает экран; компонент только рисует.
 */
interface Props {
  text: string;
  placement: 'below' | 'above';
  /** Смещение носика от левого края (для `below`); для `above` носик по центру. */
  arrowLeft?: number;
  /** Потолок ширины плашки: короткой подсказке над диском хватает одной строки. */
  maxWidth?: number;
  onDismiss: () => void;
  style?: StyleProp<ViewStyle>;
}

const ARROW = 12;

export function HintTooltip({
  text,
  placement,
  arrowLeft = 38,
  maxWidth = 260,
  onDismiss,
  style,
}: Props) {
  return (
    <Animated.View
      entering={FadeIn.duration(dur.d2).reduceMotion(ReduceMotion.System)}
      exiting={FadeOut.duration(dur.d1).reduceMotion(ReduceMotion.System)}
      style={[styles.wrap, style]}
      pointerEvents="box-none"
    >
      <Pressable
        onPress={onDismiss}
        style={({ pressed }) => [styles.bubble, { maxWidth }, pressed && styles.pressed]}
        accessibilityRole="button"
        accessibilityLabel={text}
        accessibilityHint="Закрывает подсказку"
      >
        <Text style={styles.text}>{text}</Text>
        <View
          style={[
            styles.arrow,
            placement === 'below'
              ? { top: -ARROW / 2, left: arrowLeft }
              : { bottom: -ARROW / 2, alignSelf: 'center' },
          ]}
        />
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: 'absolute', zIndex: z.hint },
  bubble: {
    backgroundColor: color.ink,
    borderRadius: radius.sm,
    paddingVertical: 10,
    paddingHorizontal: 14,
  },
  pressed: { opacity: 0.85 },
  text: { fontFamily: font.medium, fontSize: 13, lineHeight: 17, color: color.white },
  arrow: {
    position: 'absolute',
    width: ARROW,
    height: ARROW,
    backgroundColor: color.ink,
    transform: [{ rotate: '45deg' }],
  },
});
