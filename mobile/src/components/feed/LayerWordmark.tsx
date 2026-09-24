/**
 * Имя ленты одним модулем (D-0.27): SWAP Shop · SWAP Kids · SWAP Даром.
 *
 * Правило системы: «SWAP» всегда `ink` на бумаге, второе слово берёт цвет из материала ленты.
 * Kids — существующий `KidsWordmark` как есть (там меняется сама бумага, поэтому окрашены все
 * буквы; буквы не копируем). Даром — «Даром» в `accentDeep`, обычный `Text`-спан того же кегля.
 * Shop — «Shop» графитовым ЯРЛЫКОМ, не пилюлей: коробка высотой в капители SWAP, радиус 5, белый
 * Unbounded ≈0,62 кегля, на базовой линии. Пилюля выше капителей читалась кнопкой, а любая
 * плашка в строке заголовка — та же плашка вокруг шеврона, которую владелец снял 2026-08-06.
 *
 * Каретка `⌄` остаётся снаружи, в `Screen` (тап-цель — весь кластер заголовка). Слова, подписи
 * и метрики — в `lib/layerWordmark`, чтобы их можно было запереть тестом без рендера.
 */
import { StyleSheet, Text, View } from 'react-native';

import { layerWordmarkLabel, layerWordmarkMetrics, LAYER_WORDMARK_SIZE } from '../../lib/layerWordmark';
import type { FeedPosition } from '../../lib/shopFeed';
import { color, font } from '../../theme';
import { KidsWordmark } from '../kids/KidsIdentity';

interface Props {
  position: FeedPosition;
  /** Кегль в pt: 21 = заголовок ленты; 19 = строка шторки; 16 = приложение к чужому заголовку;
   * 14 = секции и `layerAcc` в избранном (`lib/layerWordmark.LAYER_SIZE`). */
  size?: number;
}

export function LayerWordmark({ position, size = LAYER_WORDMARK_SIZE }: Props) {
  if (position === 'kids') return <KidsWordmark size={size} />;

  const m = layerWordmarkMetrics(size);
  const label = layerWordmarkLabel(position);
  const wordStyle = {
    fontSize: m.fontSize,
    lineHeight: m.lineHeight,
    letterSpacing: m.letterSpacing,
  };

  if (position === 'free') {
    return (
      <Text
        style={[styles.word, wordStyle]}
        numberOfLines={1}
        // Диктору — одно имя, а не два спана.
        accessibilityLabel={label}
      >
        SWAP <Text style={styles.free}>Даром</Text>
      </Text>
    );
  }

  return (
    // `accessible` собирает слово и ярлык в один элемент диктора с одним именем.
    <View style={styles.row} accessible accessibilityLabel={label}>
      <Text style={[styles.word, wordStyle]} numberOfLines={1}>
        SWAP
      </Text>
      <View
        style={[
          styles.tag,
          {
            borderRadius: m.tag.borderRadius,
            paddingHorizontal: m.tag.paddingHorizontal,
            marginLeft: m.tag.marginLeft,
            transform: [{ translateY: m.tag.translateY }],
          },
        ]}
      >
        {/* Высоту коробки задаёт интерлиньяж текста, а не фиксированная `height`: при системном
            укрупнении шрифта ярлык растёт вместе со словом «SWAP», а не режет «Shop» по кромке. */}
        <Text
          style={[styles.tagText, { fontSize: m.tag.fontSize, lineHeight: m.tag.height }]}
          numberOfLines={1}
        >
          Shop
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  word: { fontFamily: font.display, color: color.ink },
  free: { color: color.accentDeep },
  // Слово и ярлык по базовой линии, как слова кластера в `Screen.titleWords`.
  row: { flexDirection: 'row', alignItems: 'baseline' },
  // Графит primary-кнопок (`btnBg`), не бренд-цвет: тот же материал, что цена и «В магазин».
  tag: { backgroundColor: color.btnBg },
  tagText: { fontFamily: font.display, color: color.white, letterSpacing: 0 },
});
