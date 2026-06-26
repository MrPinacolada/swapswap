import { StyleSheet, Text, View } from 'react-native';

import { color, font } from '../../theme';
import { Button } from './Button';

interface Props {
  title: string;
  body: string;
  cta?: string;
  onCta?: () => void;
}

export function EmptyState({ title, body, cta, onCta }: Props) {
  return (
    <View style={styles.root}>
      <Text style={styles.title}>{title}</Text>
      <Text style={styles.body}>{body}</Text>
      {cta && onCta ? <Button label={cta} onPress={onCta} style={styles.cta} /> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, gap: 8 },
  title: { fontSize: 20, fontFamily: font.bold, color: color.ink, textAlign: 'center' },
  body: { fontSize: 15, fontFamily: font.regular, color: color.muted, textAlign: 'center', lineHeight: 22, maxWidth: 290 },
  cta: { marginTop: 20, alignSelf: 'stretch' },
});
