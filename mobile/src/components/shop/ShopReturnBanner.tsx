import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, { FadeIn, FadeOut, ReduceMotion } from 'react-native-reanimated';

import { returnBannerText } from '../../lib/shopScreen';
import { color, dur, font, radius, shadow, space } from '../../theme';
import { Img } from '../ui/Img';

/**
 * Кадр 9: тихая плашка над колодой после возврата с сайта магазина: «<Название> осталось в
 * сохранённых, если передумаешь». Один раз на уход (запись забирает `useShop.takeReturn`),
 * закрывается крестиком. Материал — `surface` с мягкой розовой тенью, как у соседних плашек
 * ленты; никакого accent: это напоминание, а не призыв.
 */
interface Props {
  title: string;
  photo: string | null;
  onClose: () => void;
}

export function ShopReturnBanner({ title, photo, onClose }: Props) {
  return (
    <Animated.View
      entering={FadeIn.duration(dur.d2).reduceMotion(ReduceMotion.System)}
      exiting={FadeOut.duration(dur.d1).reduceMotion(ReduceMotion.System)}
      style={styles.root}
      accessibilityRole="text"
    >
      {photo ? (
        <Img uri={photo} style={styles.thumb} recyclingKey={`return-${title}`} />
      ) : (
        <View style={[styles.thumb, styles.thumbEmpty]} />
      )}
      <Text style={styles.text} numberOfLines={2}>
        {returnBannerText(title)}
      </Text>
      <Pressable
        onPress={onClose}
        hitSlop={10}
        style={styles.close}
        accessibilityRole="button"
        accessibilityLabel="Закрыть"
      >
        <Ionicons name="close" size={18} color={color.muted} />
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  root: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    marginHorizontal: space.gutter - 6,
    marginBottom: 8,
    paddingVertical: 10,
    paddingLeft: 14,
    paddingRight: 10,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    ...shadow.card,
  },
  thumb: { width: 32, height: 40, borderRadius: 7, backgroundColor: color.surfaceSunk },
  thumbEmpty: { backgroundColor: color.surfaceSunk },
  text: { flex: 1, fontFamily: font.medium, fontSize: 13, lineHeight: 17, color: color.ink },
  close: { width: 28, height: 28, alignItems: 'center', justifyContent: 'center' },
});
