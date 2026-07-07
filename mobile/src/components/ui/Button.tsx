import { ActivityIndicator, Pressable, StyleSheet, Text } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

import { color, font, radius } from '../../theme';

interface Props {
  label: string;
  onPress: () => void;
  // 'give' = green filled (giveDeep) — reserved for the «отдаю» action, mirrors the «Отдать» tab
  // and the app's colour law (rose = беру, зелёный = отдаю). Filled → white label for contrast.
  variant?: 'primary' | 'ghost' | 'give';
  disabled?: boolean;
  loading?: boolean;
  style?: StyleProp<ViewStyle>;
}

export function Button({ label, onPress, variant = 'primary', disabled, loading, style }: Props) {
  const filled = variant !== 'ghost'; // primary + give both carry a white label
  const fill = variant === 'give' ? styles.give : variant === 'primary' ? styles.primary : styles.ghost;
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled || loading}
      style={({ pressed }) => [
        styles.base,
        fill,
        pressed && !disabled ? styles.pressed : null,
        disabled ? styles.disabled : null,
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={filled ? color.white : color.primaryDeep} />
      ) : (
        <Text style={[styles.label, { color: filled ? color.white : color.primaryDeep }]}>
          {label}
        </Text>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    minHeight: 54,
    borderRadius: radius.btn,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 24,
  },
  primary: { backgroundColor: color.btnBg },
  give: { backgroundColor: color.giveDeep }, // green «отдаю» CTA — white label ≥6:1
  ghost: { backgroundColor: 'transparent', borderWidth: 1.5, borderColor: color.primaryDeep },
  pressed: { opacity: 0.85 },
  disabled: { opacity: 0.4 },
  label: { fontFamily: font.semibold, fontSize: 16 },
});
