/**
 * Образ вещами (холст `TodayFlat`, `TodayNotQuite`, `RevealMeh`): первая вещь во всю высоту
 * слева, остальные столбиком справа. На холсте их две, но образ бывает из четырёх вещей: третья
 * справа лучше, чем обувь, которая пропала из кадра, пока подпись её перечисляет (19.10).
 * Без примерки на ней и в «Других сочетаниях».
 *
 * Плитка заполнена целиком (как на холсте, `cover`): без полей вокруг пэкшота, где фон снимка и
 * фон плитки не совпадают (владелец 19.10: «всё очень криво»). Вещь с готовым вырезанным фоном
 * стоит целиком на ровной плитке с отступом — её обрезать нельзя.
 */
import { StyleSheet, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';

import { Img } from '../../components/ui/Img';
import { color } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';

/** Показывается вырезанный фон (`photo` — вырезка): он, а не исходный снимок, при `AUTO`. */
export function isCutout(it: WardrobeItem): boolean {
  return it.has_cutout && it.bg_status === 'DONE' && it.display_mode === 'AUTO';
}

export function ItemsGrid({
  items,
  style,
  radius = 14,
  gap = 8,
  tile = color.surface,
  limit = 4,
}: {
  items: WardrobeItem[];
  /** Сколько плиток всего. В маленькой карточке сочетания (132 pt) четыре — уже мелочь, там три. */
  limit?: number;
  style?: StyleProp<ViewStyle>;
  radius?: number;
  gap?: number;
  tile?: string;
}) {
  const [first, ...rest] = items;
  if (!first) return <View style={style} />;
  const side = rest.slice(0, limit - 1);
  const cell = { borderRadius: radius, backgroundColor: tile };
  return (
    <View style={[styles.row, { gap }, style]}>
      <Tile item={first} style={[styles.big, cell]} />
      {side.length ? (
        <View style={[styles.col, { gap }]}>
          {side.map((it) => (
            <Tile key={it.id} item={it} style={[styles.small, cell]} />
          ))}
        </View>
      ) : null}
    </View>
  );
}

function Tile({ item, style }: { item: WardrobeItem; style: StyleProp<ViewStyle> }) {
  const cut = isCutout(item);
  return (
    <View style={[styles.tile, style]}>
      <Img
        uri={item.photo}
        style={cut ? styles.cutout : StyleSheet.absoluteFill}
        contentFit={cut ? 'contain' : 'cover'}
        accessibilityLabel={item.title ?? undefined}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row' },
  big: { flex: 1.2 },
  col: { flex: 1 },
  small: { flex: 1 },
  tile: { overflow: 'hidden' },
  cutout: { position: 'absolute', top: 10, right: 10, bottom: 10, left: 10 },
});
