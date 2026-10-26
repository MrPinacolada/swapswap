import { Ionicons } from '@expo/vector-icons';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Screen } from '../../components/ui/Screen';
import type { RootStackParamList } from '../../navigation/types';
import { color, font, space } from '../../theme';
import type { LegalSlug } from '../../types/legal';

/**
 * «Документы» профиля 2.0 (волна 7, холст `ProfileDocs`). Оферта (доступ на 30 дней и примерки) —
 * только там, где их продают в приложении: на iOS кассы нет (Apple 3.1.1), и договора о покупке там
 * тоже нет.
 */
const DOCS: { slug: LegalSlug; title: string }[] = [
  { slug: 'tos', title: 'Условия использования' },
  { slug: 'privacy', title: 'Политика обработки данных' },
  { slug: 'pd-consent', title: 'Согласие на обработку персональных данных' },
  ...(Platform.OS === 'ios' ? [] : [{ slug: 'oferta' as const, title: 'Оферта' }]),
  { slug: 'recsys', title: 'Как работают рекомендации' },
];

export function ProfileDocsScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  return (
    <Screen title="Документы" onBack={() => nav.goBack()}>
      <ScrollView contentContainerStyle={styles.body}>
        <View style={styles.group}>
          {DOCS.map((d, i) => (
            <Pressable
              key={d.slug}
              onPress={() => nav.navigate('LegalDoc', { slug: d.slug })}
              accessibilityRole="button"
              style={({ pressed }) => [styles.row, i > 0 && styles.rowNext, pressed && styles.pressed]}
            >
              <Text style={styles.title}>{d.title}</Text>
              <Ionicons name="chevron-forward" size={18} color={color.muted} />
            </Pressable>
          ))}
        </View>
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { paddingHorizontal: space.gutter, paddingTop: 12, paddingBottom: space.lg },
  group: {
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 16,
    overflow: 'hidden',
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 52, paddingHorizontal: 14 },
  rowNext: { borderTopWidth: 1, borderTopColor: color.line },
  title: { flex: 1, fontFamily: font.regular, fontSize: 16, lineHeight: 21, color: color.ink },
  pressed: { backgroundColor: color.surfaceSunk },
});
