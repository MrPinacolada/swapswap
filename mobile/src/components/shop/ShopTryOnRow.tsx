import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { SHOP_COPY } from '../../lib/shopScreen';
import { color, font, radius } from '../../theme';

interface Props {
  onPress: () => void;
}

/**
 * «Примерить на себе» на экране товара (05.10, T-tryon-shop-4). В колоде примерку открывает
 * пилюля «Try on» на карточке; на экране товара пилюле места нет (в правом верхнем углу галереи
 * стоит сердце), а сама примерка здесь нужнее, чем в колоде: человек уже решает про эту вещь.
 *
 * Строка, а не кнопка, по той же причине, что `ShopWardrobeRow` рядом: залитая кнопка на экране
 * одна, «В магазин» в доке, и вторая разорвала бы иерархию. Материал и метрики взяты у соседних
 * строк («В гардероб», магазин) один в один, чтобы три утопленных блока читались как один ряд.
 *
 * Шеврона нет: строка открывает шторку, а не уводит на другой экран.
 *
 * Показывать её или нет, решает вызывающий экран по `tryon_available` с сервера: по этому же
 * флагу карточка в ленте рисует пилюлю.
 */
export function ShopTryOnRow({ onPress }: Props) {
  return (
    <Pressable
      style={({ pressed }) => [styles.row, pressed ? styles.pressed : null]}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={SHOP_COPY.tryOnTitle}
      accessibilityHint={SHOP_COPY.tryOnSub}
    >
      <View style={styles.icon}>
        <Ionicons name="sparkles-outline" size={18} color={color.primaryDeep} />
      </View>
      <View style={styles.label}>
        <Text style={styles.title} numberOfLines={1}>
          {SHOP_COPY.tryOnTitle}
        </Text>
        <Text style={styles.sub} numberOfLines={1}>
          {SHOP_COPY.tryOnSub}
        </Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // Те же числа, что у `ShopWardrobeRow` и строки магазина: цель касания 12 + 36 + 12.
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md - 2,
    paddingVertical: 12,
    paddingLeft: 14,
    paddingRight: 10,
  },
  pressed: { opacity: 0.85 },
  icon: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
  },
  label: { flex: 1, minWidth: 0 },
  title: { fontFamily: font.semibold, fontSize: 15, lineHeight: 18, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 13, lineHeight: 16, color: color.muted },
});
