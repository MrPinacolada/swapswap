import { Ionicons } from '@expo/vector-icons';
import type { ComponentProps } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import type { AccessibilityRole, StyleProp, ViewStyle } from 'react-native';

import { color, font, radius } from '../../theme';

interface Props {
  label: string;
  onPress: () => void;
  // 'give' = green filled (giveDeep) — reserved for the «отдаю» action, mirrors the «Отдать» tab
  // and the app's colour law (rose = беру, зелёный = отдаю). Filled → white label for contrast.
  variant?: 'primary' | 'ghost' | 'give';
  disabled?: boolean;
  /**
   * Выглядит неактивной, но тап доходит до `onPress` (SWAP 2.0, волна 1 §1.1, ux): «Получить
   * код» без отмеченных галок не должна молчать на тап — экран подсвечивает, чего не хватает.
   * Скринридер слышит её как недоступную.
   */
  looksDisabled?: boolean;
  loading?: boolean;
  style?: StyleProp<ViewStyle>;
  /**
   * A11y-проброс. Примитив НЕ проставляет роль сам: `Pressable` её не ставит, и включить её
   * разом для всех кнопок приложения — отдельный проход по всем экранам, а не побочный эффект
   * чужой правки. Ставим точечно там, где скринридеру мало одного лейбла кнопки (D-132).
   */
  accessibilityRole?: AccessibilityRole;
  accessibilityLabel?: string;
  /** Иконка слева от подписи (холст 2.0: камера у «Сфотографироваться»). */
  icon?: ComponentProps<typeof Ionicons>['name'];
}

export function Button({
  label,
  onPress,
  variant = 'primary',
  disabled,
  looksDisabled,
  loading,
  style,
  accessibilityRole,
  accessibilityLabel,
  icon,
}: Props) {
  const filled = variant !== 'ghost'; // primary + give both carry a white label
  const fill = variant === 'give' ? styles.give : variant === 'primary' ? styles.primary : styles.ghost;
  const dim = disabled || looksDisabled;
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled || loading}
      accessibilityRole={accessibilityRole}
      accessibilityLabel={accessibilityLabel}
      accessibilityState={looksDisabled ? { disabled: true } : undefined}
      style={({ pressed }) => [
        styles.base,
        fill,
        pressed && !dim ? styles.pressed : null,
        dim ? styles.disabled : null,
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={filled ? color.white : color.primaryDeep} />
      ) : (
        <View style={styles.row}>
          {icon ? <Ionicons name={icon} size={20} color={filled ? color.white : color.primaryDeep} /> : null}
          <Text style={[styles.label, { color: filled ? color.white : color.primaryDeep }]}>
            {label}
          </Text>
        </View>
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
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  label: { fontFamily: font.semibold, fontSize: 16 },
});
