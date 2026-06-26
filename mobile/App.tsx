import { StatusBar } from 'expo-status-bar';
import { StyleSheet, Text, View } from 'react-native';

import { color } from './src/theme';

// Sprint-1 placeholder. The wordmark + swap gag, splash, navigation and screens
// land in later sprints (see DESIGN.md + SPRINTS.md). This proves the theme wires up.
export default function App() {
  return (
    <View style={styles.root}>
      <Text style={[styles.word, { color: color.ink }]}>SWAP</Text>
      <Text style={[styles.word, { color: color.accentDeep }]}>SWAP</Text>
      <Text style={styles.tag}>Гардеробный своп · скоро</Text>
      <StatusBar style="dark" />
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: color.bg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  word: { fontSize: 64, fontWeight: '800', letterSpacing: -3, lineHeight: 60 },
  tag: { marginTop: 24, color: color.muted, fontSize: 14, fontWeight: '600' },
});
