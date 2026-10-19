import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font } from '../../theme';

/**
 * Вкладка «Стиль» в волне 1 — заглушка без кнопок (`08-wave1-spec.md` §6). Мудборд, звёзды и Нить
 * встают сюда волнами 3–4.
 */
export function StylePlaceholderScreen() {
  const insets = useSafeAreaInsets();
  return (
    <View style={[styles.root, { paddingTop: insets.top + 24 }]}>
      <Text style={styles.title} accessibilityRole="header">
        Стиль
      </Text>
      <View style={styles.center}>
        <Text style={styles.body}>Скоро здесь будет твой стиль</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg, paddingHorizontal: 24 },
  title: {
    fontFamily: font.display,
    fontSize: 30,
    lineHeight: 34,
    letterSpacing: -0.6,
    color: color.ink,
  },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingBottom: 48 },
  body: {
    fontFamily: font.regular,
    fontSize: 16,
    lineHeight: 24,
    color: color.muted,
    textAlign: 'center',
  },
});
