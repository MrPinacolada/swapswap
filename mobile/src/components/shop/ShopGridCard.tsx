import { Pressable, StyleSheet, Text, View } from 'react-native';

import { haptics } from '../../lib/haptics';
import { productBlurhashes, productRecyclingKey } from '../../lib/shopCard';
import { formatRub } from '../../lib/shopScreen';
import { productFactChips } from '../../lib/shopWardrobe';
import { color, font, radius } from '../../theme';
import type { ShopProductCard } from '../../types/shop';
import { FEED_CARD_FACTS_LINE, FEED_CARD_PHOTO_RATIO, FEED_CARD_TITLE_LINE } from '../feed/FeedCard';
import { Img } from '../ui/Img';

/**
 * Карточка сетки магазина (кадр 14): та же форма, что `feed/FeedCard` в чужом профиле (кадр 4:5,
 * название одной строкой, строка меты одной строкой, волосяная рамка), но вместо фактов вещи
 * цена в рублях, чернилами. `FeedCard` принимает только `FeedItem` (союза `{kind: 'product'}` у
 * него, в отличие от `SwipeCard`, нет) и цены не рисует вовсе, поэтому своя карточка на едином
 * типе товара; размеры взяты из его экспортированных констант, чтобы `FeedCardSkeleton` подходил
 * и сюда. Кадр и ключ ресайкла — из `lib/shopCard`: тот же битмап, что в колоде и на экране товара.
 *
 * Метка «Уже в гардеробе» (D-0.47: одна и та же на всех четырёх поверхностях) — из того же
 * `productFactChips`, что у колоды и сохранённых, и стоит В СТРОКЕ ЦЕНЫ, а не третьей строкой и
 * не бейджем поверх кадра: мета остаётся двухстрочной, как у `FeedCard`, и общий скелет сетки
 * не расходится с живой карточкой по высоте.
 */
export function ShopGridCard({ product, onPress }: { product: ShopProductCard; onPress?: () => void }) {
  const facts = productFactChips(product);
  return (
    <Pressable
      style={({ pressed }) => [styles.card, pressed ? styles.pressed : null]}
      onPress={onPress}
      onPressIn={onPress ? haptics.tick : undefined}
      disabled={!onPress}
      accessibilityRole="button"
      accessibilityLabel={[product.title, formatRub(product.price), ...facts].join(', ')}
      accessibilityHint={onPress ? 'Откроет товар' : undefined}
    >
      <View style={styles.photo}>
        <Img
          uri={product.pictures[0]}
          style={StyleSheet.absoluteFill}
          contentPosition="top"
          blurhash={productBlurhashes(product)[0] ?? null}
          recyclingKey={productRecyclingKey(product.id)}
        />
      </View>
      <View style={styles.meta}>
        <Text style={styles.title} numberOfLines={1}>
          {product.title}
        </Text>
        <Text style={styles.price} numberOfLines={1}>
          {formatRub(product.price)}
          {facts.map((label) => (
            <Text key={label} style={styles.fact}>{` · ${label}`}</Text>
          ))}
        </Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    overflow: 'hidden',
  },
  pressed: { opacity: 0.9 },
  photo: { width: '100%', aspectRatio: FEED_CARD_PHOTO_RATIO, backgroundColor: color.surfaceSunk },
  meta: { paddingHorizontal: 12, paddingTop: 10, paddingBottom: 12, gap: 4 },
  title: { fontFamily: font.semibold, fontSize: 15, lineHeight: FEED_CARD_TITLE_LINE, color: color.ink },
  price: { fontFamily: font.bold, fontSize: 13, lineHeight: FEED_CARD_FACTS_LINE, color: color.ink },
  // Тон строки фактов `FeedCard`: цена остаётся чернилами и жирной, метка — тихая.
  fact: { fontFamily: font.regular, color: color.muted },
});
