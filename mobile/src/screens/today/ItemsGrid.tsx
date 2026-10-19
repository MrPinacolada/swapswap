/**
 * Образ вещами (холст `TodayFlat`, `TodayNotQuite`, `RevealMeh`): первая вещь во всю высоту
 * слева, следующие две — столбиком справа. Без примерки на ней и в «Других сочетаниях».
 */
import { StyleSheet, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

import { Img } from '../../components/ui/Img';
import { color } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';

export function ItemsGrid({
  items,
  style,
  radius = 14,
  gap = 8,
  tile = color.surface,
}: {
  items: WardrobeItem[];
  style?: StyleProp<ViewStyle>;
  radius?: number;
  gap?: number;
  tile?: string;
}) {
  const [first, ...rest] = items;
  if (!first) return <View style={style} />;
  const side = rest.slice(0, 2);
  const cell = { borderRadius: radius, backgroundColor: tile };
  return (
    <View style={[styles.row, { gap }, style]}>
      <Img uri={first.photo} style={[styles.big, cell]} contentFit="contain" accessibilityLabel={first.title ?? undefined} />
      {side.length ? (
        <View style={[styles.col, { gap }]}>
          {side.map((it) => (
            <Img key={it.id} uri={it.photo} style={[styles.small, cell]} contentFit="contain" accessibilityLabel={it.title ?? undefined} />
          ))}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row' },
  big: { flex: 1.2 },
  col: { flex: 1 },
  small: { flex: 1 },
});
