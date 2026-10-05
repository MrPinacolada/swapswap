import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, Text, View } from 'react-native';

import { ASK_COPY, type AskKind } from '../../lib/shopPushAsk';
import { color, font, radius } from '../../theme';
import type { ShopProductCard } from '../../types/shop';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';

interface Props {
  kind: AskKind;
  /** Вещь, на сердечке которой встала карточка. */
  product: ShopProductCard;
  busy?: boolean;
  onAccept: () => void;
}

/**
 * Карточка-просьба об уведомлениях в колоде Shop (холст, кадры 05 и 06).
 *
 * Это карточка колоды, а не шторка поверх неё (владелец 05.10: «именно карточки, а не костыль»):
 * та же рамка, тот же свайп, следующая вещь лежит под ней. Свайп вправо значит то же, что кнопка,
 * влево — «не сейчас»; жест ловит дека (`ShopSwipeDeck.insert`), здесь только вид.
 *
 * Кнопок ✕ и ♥ под ней нет, подсказок про свайп тоже (владелец 05.10). Единственная кнопка —
 * действие, ради которого карточка стоит; без неё включить можно было бы только жестом, а
 * скринридеру жест недоступен.
 *
 * Фото — та вещь, которую только что сохранили: обещание «скажем, когда подешевеет» привязано к
 * конкретной вещи в руках, а не к абстрактным «уведомлениям».
 */
export function ShopPushAskCard({ kind, product, busy, onAccept }: Props) {
  const photo = product.pictures[0];
  if (kind === 'settings') {
    const c = ASK_COPY.settings;
    return (
      <View style={styles.card}>
        <View style={styles.bell}>
          <Ionicons name="notifications-off-outline" size={28} color={color.ink} />
        </View>
        <Text style={[styles.title, styles.titleAfterBell]}>{c.title}</Text>
        <Text style={styles.body}>{c.body}</Text>
        <View style={styles.grow} />
        <Button label={c.cta} onPress={onAccept} loading={busy} accessibilityLabel={c.a11yCta} />
      </View>
    );
  }
  const c = ASK_COPY.ask;
  return (
    <View style={styles.card}>
      <View style={styles.photo}>
        {photo ? (
          <Img uri={photo} style={StyleSheet.absoluteFill} contentPosition="top" />
        ) : null}
        <View style={styles.badge}>
          <Ionicons name="heart" size={13} color={color.white} />
          <Text style={styles.badgeText}>{c.badge}</Text>
        </View>
      </View>
      <Text style={[styles.title, styles.titleAfterPhoto]}>{c.title}</Text>
      <Text style={styles.body}>{c.body}</Text>
      <Button
        label={c.cta}
        onPress={onAccept}
        loading={busy}
        accessibilityLabel={c.a11yCta}
        style={styles.cta}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: radius.xl,
    backgroundColor: color.surface,
    paddingTop: 16,
    paddingHorizontal: 16,
    paddingBottom: 18,
  },
  // Фото забирает всё, что остаётся от текста и кнопки: на узком телефоне оно сжимается, а
  // заголовок и кнопка остаются целыми.
  photo: {
    flex: 1,
    minHeight: 160,
    borderRadius: radius.lg - 2,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  badge: {
    position: 'absolute',
    left: 12,
    top: 12,
    height: 30,
    paddingHorizontal: 12,
    borderRadius: radius.pill,
    backgroundColor: color.primaryDeep,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  badgeText: { fontFamily: font.semibold, fontSize: 13, color: color.white },
  bell: {
    width: 64,
    height: 64,
    borderRadius: 32,
    marginTop: 6,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surfaceSunk,
  },
  title: { fontFamily: font.bold, fontSize: 24, lineHeight: 28, letterSpacing: -0.4, color: color.ink },
  titleAfterPhoto: { marginTop: 16 },
  titleAfterBell: { marginTop: 18 },
  body: { marginTop: 10, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.ink },
  grow: { flex: 1 },
  cta: { marginTop: 16 },
});
