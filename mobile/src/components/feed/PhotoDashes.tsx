import { StyleSheet, View } from 'react-native';

import type { BandTheme } from '../../lib/bandLuma';

interface Props {
  count: number;
  index: number;
  /** Тон верха кадра: на светлом фото чёрточки чернилами, на тёмном белым. */
  tone?: BandTheme;
}

/**
 * Короткие чёрточки-пагинация 16×3 по центру верха фото (принято владельцем с полароидом, D-144;
 * 2026-09-15 оставлены и в прежней раскладке карточки вместо длинных полос `SegmentBar`;
 * 2026-09-16 владелец: «в шторке остались старые полосы, поменять на те, что в ленте», с тех пор
 * это единственная пагинация фото в приложении, `SegmentBar` удалён). Для одного кадра не
 * рисуется ничего: одинокая чёрточка читалась бы как шум. Чисто презентационный: тапы по краям
 * кадра ловит жест деки (в шторках вещи тап по половинам кадра).
 */
export function PhotoDashes({ count, index, tone = 'dark' }: Props) {
  if (count < 2) return null;
  const idx = Math.min(Math.max(index, 0), count - 1);
  return (
    <View style={styles.dashes} pointerEvents="none">
      {Array.from({ length: count }).map((_, i) => (
        <View
          key={i}
          style={[
            styles.dash,
            tone === 'light' && styles.dashLight,
            i === idx && (tone === 'light' ? styles.dashOnLight : styles.dashOn),
          ]}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  dashes: {
    position: 'absolute',
    top: 9,
    left: 0,
    right: 0,
    flexDirection: 'row',
    justifyContent: 'center',
    gap: 5,
    zIndex: 2,
  },
  dash: { width: 16, height: 3, borderRadius: 2, backgroundColor: 'rgba(255,255,255,0.38)' },
  dashOn: { backgroundColor: 'rgba(255,255,255,0.95)' },
  dashLight: { backgroundColor: 'rgba(39,33,40,0.25)' },
  dashOnLight: { backgroundColor: 'rgba(39,33,40,0.85)' },
});
