import { memo } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { hoursLeftInWindow } from '../../lib/missedWindow';
import { color, font, radius, space } from '../../theme';
import type { MissedTile } from '../../lib/missedTiles';
import { Img } from '../ui/Img';

/** Ширина плитки; фото 88×110, ниже название. */
const TILE_W = 88;

interface Props {
  /** Вещи Даром и товары Shop одной полкой (05.10, `lib/missedTiles`). */
  items: MissedTile[];
  onReclaim: (tile: MissedTile) => void;
}

/**
 * Полка «Мимо» в конце «Избранного» (favorites-2026-09-15 §4б): горизонтальный ряд снимков
 * пропущенных вещей внутри 72-часового окна (D-08). Тап по плитке возвращает вещь в ленту. Под
 * снимком только название (owner 2026-09-16: ярлык «Вернуть · N ч» под каждой плиткой снят, «не
 * очень нравятся подписи»); что тап возвращает, говорит подпись в заголовке полки (хост). Остаток
 * окна несёт само фото: гаснет ТОЛЬКО оно, не ниже 60 %, текст в полную силу.
 */
function MissedShelfBase({ items, onReclaim }: Props) {
  return (
    <ScrollView
      horizontal
      showsHorizontalScrollIndicator={false}
      contentContainerStyle={styles.row}
    >
      {items.map((item) => {
        const hoursLeft = hoursLeftInWindow(item.swiped_left_at);
        // 48 ч и дальше — фото в полную силу; к нулю гаснет до 0,6.
        const photoOpacity = 0.6 + 0.4 * Math.min(1, hoursLeft / 48);
        return (
          <Pressable
            key={item.key}
            onPress={() => onReclaim(item)}
            accessibilityRole="button"
            accessibilityLabel={`Вернуть «${item.title}» в ленту, осталось ${hoursLeft} ч`}
            style={({ pressed }) => [styles.tile, pressed && styles.pressed]}
          >
            {item.photo ? (
              <Img
                uri={item.photo}
                style={[styles.photo, { opacity: photoOpacity }]}
                recyclingKey={`missed-${item.key}`}
              />
            ) : (
              <View style={[styles.photo, styles.photoEmpty, { opacity: photoOpacity }]} />
            )}
            <Text style={styles.title} numberOfLines={2}>
              {item.title}
            </Text>
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

export const MissedShelf = memo(MissedShelfBase);

const styles = StyleSheet.create({
  row: { paddingHorizontal: space.gutter, gap: 10 },
  tile: { width: TILE_W, alignItems: 'center', gap: 4 },
  pressed: { opacity: 0.85 },
  photo: { width: TILE_W, height: 110, borderRadius: 12, marginBottom: 2 },
  photoEmpty: { backgroundColor: color.surfaceSunk, borderRadius: radius.sm },
  title: {
    fontFamily: font.medium,
    fontSize: 12,
    lineHeight: 15,
    color: color.ink,
    textAlign: 'center',
  },
});
