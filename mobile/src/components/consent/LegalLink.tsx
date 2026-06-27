import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { Pressable, StyleSheet, Text } from 'react-native';

import type { RootStackParamList } from '../../navigation/types';
import { color, font } from '../../theme';
import type { LegalSlug } from '../../types/legal';

interface Props {
  slug: LegalSlug;
  label: string;
}

/** A tappable legal-doc link — underlined rose text, opens the reader (LegalDocScreen).
 * Standalone meaning in the label (no «тут»/«здесь») so screen readers announce it in context. */
export function LegalLink({ slug, label }: Props) {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  return (
    <Pressable
      hitSlop={6}
      onPress={() => nav.navigate('LegalDoc', { slug })}
      accessibilityRole="link"
      accessibilityLabel={label}
    >
      {({ pressed }) => <Text style={[styles.link, pressed ? styles.pressed : null]}>{label}</Text>}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  link: {
    fontFamily: font.semibold,
    fontSize: 13,
    lineHeight: 19,
    color: color.primary,
    textDecorationLine: 'underline',
  },
  pressed: { color: color.primaryDeep },
});
