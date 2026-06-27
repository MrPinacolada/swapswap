/**
 * Minimal geometric tab icons drawn with Views — no icon-font dependency (avoids a second
 * font-load race) and reads "графичнее" than emoji. Each takes the {color} React Navigation
 * passes (rose when active, muted when not). Stroke weight is fixed; meaning carried by shape.
 */
import { StyleSheet, View } from 'react-native';

const S = 24;
const W = 2; // stroke

/** Feed («Рядом») — a swipe deck: a front card with one peeking behind it. */
export function FeedIcon({ color }: { color: string }) {
  return (
    <View style={styles.box}>
      <View style={[styles.card, { borderColor: color, transform: [{ rotate: '-10deg' }], left: 6, top: 5, opacity: 0.5 }]} />
      <View style={[styles.card, { borderColor: color, left: 2, top: 4 }]} />
    </View>
  );
}

/** Favorites («Избранное») — a heart, filled with the active/inactive color.
 * (Geometry is approximate; fine-tune in the simulator pass.) */
export function FavoritesIcon({ color }: { color: string }) {
  return (
    <View style={styles.box}>
      <View style={[styles.heartSquare, { backgroundColor: color }]} />
      <View style={[styles.heartLobe, { backgroundColor: color, left: 3 }]} />
      <View style={[styles.heartLobe, { backgroundColor: color, right: 3 }]} />
    </View>
  );
}

/** Upload («Загрузить») — a plus in a rounded square. */
export function UploadIcon({ color }: { color: string }) {
  return (
    <View style={styles.box}>
      <View style={[styles.square, { borderColor: color }]} />
      <View style={[styles.bar, { backgroundColor: color, width: 11, height: W }]} />
      <View style={[styles.bar, { backgroundColor: color, width: W, height: 11 }]} />
    </View>
  );
}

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

/** Profile («Профиль») — head + shoulders. */
export function ProfileIcon({ color }: { color: string }) {
  return (
    <View style={styles.box}>
      <View style={[styles.head, { borderColor: color }]} />
      <View style={[styles.shoulders, { borderColor: color }]} />
    </View>
  );
}

const styles = StyleSheet.create({
  box: { width: S, height: S, alignItems: 'center', justifyContent: 'center' },
  card: { position: 'absolute', width: 15, height: 18, borderRadius: 4, borderWidth: W },
  square: { width: 19, height: 19, borderRadius: 6, borderWidth: W },
  bar: { position: 'absolute', borderRadius: 2 },
  grid: { width: 18, height: 18, flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignContent: 'space-between' },
  gridCell: { width: 7.5, height: 7.5, borderRadius: 2.5, borderWidth: W },
  heartSquare: { position: 'absolute', width: 12, height: 12, bottom: 4, transform: [{ rotate: '45deg' }] },
  heartLobe: { position: 'absolute', top: 4, width: 9.5, height: 9.5, borderRadius: 5 },
  head: { position: 'absolute', top: 2, width: 9, height: 9, borderRadius: 5, borderWidth: W },
  shoulders: { position: 'absolute', bottom: 2, width: 17, height: 10, borderTopLeftRadius: 9, borderTopRightRadius: 9, borderWidth: W, borderBottomWidth: 0 },
});
