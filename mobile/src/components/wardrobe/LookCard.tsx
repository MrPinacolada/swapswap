import { Ionicons } from '@expo/vector-icons';
import { memo } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import { layerWordmarkMetrics, LAYER_SIZE } from '../../lib/layerWordmark';
import { lookCaption, lookHasShop } from '../../lib/wardrobeLooks';
import { color, font, radius } from '../../theme';
import type { Look } from '../../types/wardrobe';
import { LookStage } from './LookStage';

/** Пропорция сцены `LookStage` (226×284): высота коллажа — из ширины колонки, как в лукбуке. */
const STAGE_RATIO = 284 / 226;
/** Ярлык Shop — тот же, что у имени ленты на 14 pt (секции), только отдельной коробкой. */
const TAG = layerWordmarkMetrics(LAYER_SIZE.section).tag;

/**
 * Карточка образа в сегменте «Образы» (D-170).
 *
 * Владелец 30.09 по референсу («My Outfits»): коллаж и подпись — один предмет, подпись на плашке
 * внутри карточки, а не текстом под ней на бумаге; число вещей значком на коллаже, а не словами.
 * Первая версия с подписью под коллажем была «скучновато».
 *
 * Что у референса НЕ взято: метки повода («Night out») — такого поля у образа нет, и заводить его
 * ради карточки значило бы заставить людей размечать образы. На их месте ярлык Shop: в образе есть
 * вещь из магазина, это правда из данных и работает на подачу Shop-first.
 *
 * Значок числа вещей стоит в ЛЕВОМ нижнем углу, а не в правом, как у референса: правый нижний угол
 * сцены всегда занят обувью (`LookStage`, поза обуви).
 */
export const LookCard = memo(function LookCard({
  look,
  width,
  tilt,
  onPress,
}: {
  look: Look;
  width: number;
  /** Наклон ±1°: жест шаг-карточек лендинга, сетка не читается стопкой одинаковых плиток. */
  tilt: 1 | -1;
  onPress: () => void;
}) {
  const stageH = Math.round(width * STAGE_RATIO);
  const { title, sub } = lookCaption(look);
  const shop = lookHasShop(look);
  const n = look.items.length;
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [
        styles.shadow,
        { width, transform: [{ rotate: `${tilt}deg` }] },
        pressed ? styles.pressed : null,
      ]}
      accessibilityRole="button"
      accessibilityLabel={`${title}. ${sub ? `${sub}. ` : ''}${n} ${n === 1 ? 'вещь' : n < 5 ? 'вещи' : 'вещей'}${shop ? ', есть вещь из Shop' : ''}`}
    >
      {/* Тень и обрезка — на разных коробках: `overflow: hidden` на iOS срезает собственную тень. */}
      <View style={styles.clip}>
        <View style={[styles.stage, { height: stageH }]}>
          <LookStage items={look.items} compact width={width} mannequin={look.mannequin} />
          {n > 0 ? (
            <View style={styles.count} pointerEvents="none">
              <Ionicons name="shirt-outline" size={14} color={color.ink} />
              <Text style={styles.countText} maxFontSizeMultiplier={1.3}>
                {n}
              </Text>
            </View>
          ) : null}
        </View>
        <View style={styles.panel}>
          <Text style={styles.title} numberOfLines={1} maxFontSizeMultiplier={1.3}>
            {title}
          </Text>
          <View style={styles.subRow}>
            <Text style={styles.sub} numberOfLines={1} maxFontSizeMultiplier={1.3}>
              {sub}
            </Text>
            {shop ? (
              <View style={styles.tag}>
                <Text style={styles.tagText} maxFontSizeMultiplier={1.2}>
                  Shop
                </Text>
              </View>
            ) : null}
          </View>
        </View>
      </View>
    </Pressable>
  );
});

const styles = StyleSheet.create({
  // Мягче `shadow.card`: карточек в сетке десяток, и полная тень на каждой превращала бы экран в
  // стопку парящих плиток. Цвет — тот же розовый системы.
  shadow: {
    borderRadius: radius.lg,
    ...Platform.select({
      ios: {
        shadowColor: '#7c3350',
        shadowOpacity: 0.09,
        shadowRadius: 12,
        shadowOffset: { width: 0, height: 6 },
      },
      android: { elevation: 2 },
      default: {},
    }),
  },
  pressed: { opacity: 0.85 },
  clip: {
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.white,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  // Подложка сцены того же цвета, что сама сцена: у `LookStage` свои скругления 16, и без неё в
  // углах карточки проступала бы белая плашка.
  stage: { backgroundColor: color.surface, alignItems: 'center', justifyContent: 'center' },
  count: {
    position: 'absolute',
    left: 9,
    bottom: 9,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingVertical: 3,
    paddingLeft: 7,
    paddingRight: 9,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(255,255,255,0.92)',
  },
  countText: {
    fontFamily: font.semibold,
    fontSize: 13,
    lineHeight: 18,
    color: color.ink,
    fontVariant: ['tabular-nums'],
  },
  panel: { paddingTop: 9, paddingHorizontal: 12, paddingBottom: 11, gap: 1 },
  title: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  // Высота строки держится и без текста: у образа из двух вещей второй строки нет, а ряд обязан
  // сходиться по низу.
  subRow: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 18 },
  sub: { flex: 1, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  tag: {
    height: TAG.height + 3,
    paddingHorizontal: TAG.paddingHorizontal,
    borderRadius: TAG.borderRadius,
    backgroundColor: color.btnBg,
    justifyContent: 'center',
  },
  tagText: { fontFamily: font.display, fontSize: TAG.fontSize, color: color.white, letterSpacing: 0 },
});
