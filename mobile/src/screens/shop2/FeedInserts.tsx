/**
 * Вставки вертикальной ленты 2.0 на весь экран (решение 20.10, холст 13т `FeedLookCard`, 13у
 * `FeedPushAsk`): «Собрали образ» и просьба включить уведомления по сохранённому. Содержимое — то
 * же, что у карточек колоды 1.x (`ShopLookCardView`, `ShopPushAskCard`), сцена тёмная, кнопка
 * одна, светлая, над баром. Пролистнула дальше — пропуск («не сейчас»), без сигнала по товару.
 */
import { Ionicons } from '@expo/vector-icons';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { ShopLookCollage } from '../../components/shop/ShopLookCardView';
import { Img } from '../../components/ui/Img';
import { ASK_COPY, type AskKind } from '../../lib/shopPushAsk';
import { glassScrimAlpha } from '../../lib/verticalFeed';
import { NOTCH_R } from '../../navigation/TabBar2';
import { color, font } from '../../theme';
import type { ShopProductCard } from '../../types/shop';
import type { ShopLookCard } from '../../types/shopApi';

const SCENE = '#141113';
const ACCENT_HEART = '#a8425f';
/** Кнопка над баром (холст: top 652 при карточке 760 → 52 снизу); вставка заходит под бар на
 *  глубину выемки под диском «+», отсчёт — от кромки бара. */
const CTA_BOTTOM = 52 + NOTCH_R;
const CTA_H = 56;

interface Frame {
  width: number;
  height: number;
  topInset: number;
}

export function FeedLookInsert({
  card,
  busy,
  onTry,
  width,
  height,
  topInset,
}: Frame & { card: ShopLookCard; busy: boolean; onTry: () => void }) {
  return (
    <View style={[styles.scene, { width, height }]}>
      {/* Под шапкой «Для тебя»: верх шапки top + 10, высота 44, отступ 14. */}
      <View style={[styles.lookBody, { top: topInset + 68 }]}>
        <View style={styles.lookTop}>
          <Text style={styles.kicker}>{card.kicker}</Text>
          {card.temp != null ? <Text style={styles.kicker}>{`${card.temp > 0 ? '+' : ''}${card.temp}°`}</Text> : null}
        </View>
        <Text style={styles.title} numberOfLines={3}>
          {card.title}
        </Text>
        <ShopLookCollage members={card.members} style={styles.panel} />
      </View>
      <Cta icon="body-outline" label="Примерить образ" busy={busy} onPress={onTry} />
    </View>
  );
}

export function FeedPushAskInsert({
  kind,
  product,
  busy,
  granted,
  onAccept,
  width,
  height,
  topInset,
}: Frame & { kind: AskKind; product: ShopProductCard; busy: boolean; granted: boolean; onAccept: () => void }) {
  const photo = product.pictures[0];
  const c = kind === 'settings' ? ASK_COPY.settings : ASK_COPY.ask;
  // Белая шапка «Для тебя» над светлым верхом фото — та же тень, что у карточки товара.
  const topShade = glassScrimAlpha(product.pictures_meta[0]?.blurhash, 'top');
  return (
    <View style={[styles.scene, { width, height }]}>
      {kind === 'ask' && photo ? (
        <View style={[styles.photo, { height: Math.round(height * 0.79) }]}>
          <Img uri={photo} style={StyleSheet.absoluteFill} contentFit="cover" contentPosition="top" />
          <View style={styles.photoFade} pointerEvents="none" />
          {topShade > 0 ? (
            <View
              pointerEvents="none"
              style={[
                styles.topShade,
                {
                  height: topInset + 130,
                  experimental_backgroundImage: `linear-gradient(rgba(20,17,19,${topShade}) 0%, rgba(20,17,19,${topShade}) 45%, rgba(20,17,19,0) 100%)`,
                },
              ]}
            />
          ) : null}
        </View>
      ) : null}
      <View style={styles.askBody}>
        {kind === 'ask' ? (
          <View style={styles.badge}>
            <Ionicons name="heart" size={13} color={color.white} />
            <Text style={styles.badgeText}>{ASK_COPY.ask.badge}</Text>
          </View>
        ) : (
          <View style={styles.bell}>
            <Ionicons name="notifications-off-outline" size={28} color={color.white} />
          </View>
        )}
        <Text style={styles.title}>{c.title}</Text>
        <Text style={styles.body}>{c.body}</Text>
      </View>
      {granted ? (
        <Cta icon="checkmark" label="Уведомления включены" busy={false} disabled />
      ) : (
        <Cta
          icon={kind === 'settings' ? 'settings-outline' : 'notifications-outline'}
          label={c.cta}
          a11yLabel={c.a11yCta}
          busy={busy}
          onPress={onAccept}
        />
      )}
    </View>
  );
}

function Cta({
  icon,
  label,
  a11yLabel,
  busy,
  disabled,
  onPress,
}: {
  icon: keyof typeof Ionicons.glyphMap;
  label: string;
  a11yLabel?: string;
  busy: boolean;
  disabled?: boolean;
  onPress?: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled || busy}
      accessibilityRole="button"
      accessibilityLabel={a11yLabel ?? label}
      accessibilityState={{ disabled: !!disabled, busy }}
      style={({ pressed }) => [styles.cta, (pressed || busy) && styles.pressed]}
    >
      {busy ? (
        <ActivityIndicator color={color.ink} />
      ) : (
        <>
          <Ionicons name={icon} size={22} color={color.ink} />
          <Text style={styles.ctaText}>{label}</Text>
        </>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  scene: { backgroundColor: SCENE },
  pressed: { opacity: 0.8 },
  lookBody: { position: 'absolute', left: 16, right: 16, bottom: CTA_BOTTOM + CTA_H + 16 },
  lookTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  kicker: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: 'rgba(255,255,255,0.66)' },
  title: { marginTop: 6, fontFamily: font.bold, fontSize: 26, lineHeight: 31, letterSpacing: -0.52, color: color.white },
  // Холст 13т: панель без рамки, радиус 24, от заголовка 16.
  panel: { marginTop: 16, borderWidth: 0, borderRadius: 24 },
  photo: { position: 'absolute', left: 0, right: 0, top: 0, overflow: 'hidden' },
  topShade: { position: 'absolute', top: 0, left: 0, right: 0 },
  photoFade: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    height: 260,
    experimental_backgroundImage: `linear-gradient(rgba(20,17,19,0), ${SCENE})`,
  },
  askBody: { position: 'absolute', left: 16, right: 16, bottom: CTA_BOTTOM + CTA_H + 16 },
  badge: {
    alignSelf: 'flex-start',
    height: 30,
    marginBottom: 6,
    paddingHorizontal: 12,
    borderRadius: 15,
    backgroundColor: ACCENT_HEART,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  badgeText: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.white },
  bell: {
    width: 64,
    height: 64,
    borderRadius: 32,
    marginBottom: 12,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255,255,255,0.12)',
  },
  body: { marginTop: 10, fontFamily: font.regular, fontSize: 16, lineHeight: 22, color: 'rgba(255,255,255,0.82)' },
  cta: {
    position: 'absolute',
    left: 16,
    right: 16,
    bottom: CTA_BOTTOM,
    height: CTA_H,
    borderRadius: CTA_H / 2,
    backgroundColor: color.surface,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  ctaText: { fontFamily: font.semibold, fontSize: 16, lineHeight: 20, color: color.ink },
});
