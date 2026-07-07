import { useEffect } from 'react';
import { StyleSheet, TextInput, type StyleProp, type TextInputProps, type TextStyle } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedProps,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

const AnimatedTextInput = Animated.createAnimatedComponent(TextInput);

interface Props {
  value: number;
  style?: StyleProp<TextStyle>;
  /** Roll duration in ms; snapped under reduce-motion. */
  duration?: number;
}

/**
 * #15: an odometer balance — the number rolls from its previous value to the new one whenever
 * `value` changes (a deal credits points, a hold releases). Text content isn't a style, so it
 * can't ride useAnimatedStyle; this is the Reanimated animated-TextInput idiom — drive the native
 * `text` prop from the UI thread. No roll on mount (it starts AT the first value); reduce-motion
 * snaps straight to the target.
 */
export function AnimatedNumber({ value, style, duration = 650 }: Props) {
  const shown = useSharedValue(value);

  useEffect(() => {
    shown.value = withTiming(value, {
      duration,
      easing: Easing.out(Easing.cubic),
      reduceMotion: ReduceMotion.System,
    });
  }, [value, duration, shown]);

  const animatedProps = useAnimatedProps<TextInputProps & { text?: string }>(() => ({
    text: String(Math.round(shown.value)),
  }));

  return (
    <AnimatedTextInput
      editable={false}
      // `text` is driven imperatively via animatedProps; defaultValue paints the first frame.
      defaultValue={String(Math.round(value))}
      underlineColorAndroid="transparent"
      style={[styles.base, style]}
      animatedProps={animatedProps}
      accessibilityLabel={String(Math.round(value))}
    />
  );
}

const styles = StyleSheet.create({
  base: { padding: 0, margin: 0, includeFontPadding: false },
});
