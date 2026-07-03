/**
 * ItemsIcon — a 2×2 grid drawn with Views (your small collection), used on the profile «Мои вещи»
 * entry. The tab-bar icons moved to `@expo/vector-icons` (Ionicons) in TabNavigator (B-33 — the
 * owner asked for a proper icon set over hand-drawn glyphs); this is the last View-drawn one, kept
 * where a small themed accent reads fine.
 */
import { StyleSheet, View } from 'react-native';

const S = 24;
const W = 2; // stroke

/** My items («Мои вещи») — a 2×2 grid: your small collection. */
export function ItemsIcon({ color }: { color: string }) {
  const cell = { borderColor: color };
  return (
    <View style={styles.box}>
      <View style={styles.grid}>
        <View style={[styles.gridCell, cell]} />
        <View style={[styles.gridCell, cell]} />
        <View style={[styles.gridCell, cell]} />
        <View style={[styles.gridCell, cell]} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  box: { width: S, height: S, alignItems: 'center', justifyContent: 'center' },
  grid: {
    width: 18,
    height: 18,
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignContent: 'space-between',
  },
  gridCell: { width: 7.5, height: 7.5, borderRadius: 2.5, borderWidth: W },
});
