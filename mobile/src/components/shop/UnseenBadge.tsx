import { StyleSheet, Text, View } from 'react-native';

import { SHOP_FEED } from '../../lib/shopFeed';
import { unseenBadgeLabel } from '../../lib/shopUnseen';
import { useShop } from '../../store/shop';
import { color, font } from '../../theme';

/**
 * Счётчик непросмотренных сохранённых товаров на сердце в баре (D-0.21, кадр 7: «2»). Число,
 * а не точка: точка на этом же сердце уже значит «непрочитанное сообщение сделки», и второй
 * смысл точкой не различить. Роза `primaryDeep` с окантовкой полотном, как у соседних точек.
 * Рисуется только под `SHOP_FEED` и только при счётчике больше нуля; гаснет входом на вкладку.
 */
export function UnseenBadge() {
  const count = useShop((s) => s.unseenCount);
  const label = SHOP_FEED ? unseenBadgeLabel(count) : null;
  if (label == null) return null;
  return (
    <View style={styles.badge} pointerEvents="none" accessibilityLabel={`Непросмотренных: ${label}`}>
      <Text style={styles.text} numberOfLines={1}>
        {label}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    position: 'absolute',
    top: -5,
    left: '50%',
    marginLeft: 4,
    minWidth: 16,
    height: 16,
    paddingHorizontal: 4,
    borderRadius: 8,
    backgroundColor: color.primaryDeep,
    borderWidth: 1.5,
    borderColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  text: { fontFamily: font.bold, fontSize: 9, lineHeight: 11, color: color.white, includeFontPadding: false },
});
