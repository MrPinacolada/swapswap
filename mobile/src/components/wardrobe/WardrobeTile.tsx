import { useEffect, useRef } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { color, dur, easeOut, font, radius } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';
import { Img } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';

interface Props {
  item: WardrobeItem;
  onPress: () => void;
}

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const PRESS_IN = { duration: 120, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const PRESS_OUT = { duration: dur.d1, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const CEREMONY = { duration: dur.d3, easing: EASING, reduceMotion: ReduceMotion.System } as const;

/** Ателье: вырезанные вещи висят чуть под углом — фиксированный per-item наклон, чтобы сетка
 * читалась как рейл с одеждой, а не таблица превью. Deterministic from id → стабильно между
 * рендерами и после recycle. */
const TILTS = [-1.8, 1.2, -0.9, 1.6] as const;

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

/** One garment in the wardrobe grid — TWO materials («Ателье»):
 *  - cutout (has_cutout + AUTO + DONE): БЕЗ коробки — прозрачный контейнер, силуэт `contain`
 *    прямо на бумаге экрана, лёгкий наклон + «земля» (тень-эллипс) под нижним краем;
 *  - original / PENDING / ORIGINAL-режим: «полароид» — surface-карточка с hairline-рамкой.
 * Переход PENDING→DONE — церемония dur.d3: коробка растворяется, силуэт оседает −8→0,
 * земля проявляется, в финале haptics.arrive. Reduced-motion: мгновенный свап + arrive.
 * A garment the owner GAVE away is washed with an «Отдана» band (wardrobe.md §7.4) — but stays
 * visible as a look reference. */
export function WardrobeTile({ item, onPress }: Props) {
  const showingCutout =
    item.has_cutout && item.display_mode === 'AUTO' && item.bg_status === 'DONE';
  const pending = item.bg_status === 'PENDING';
  const tilt = TILTS[item.id % 4] ?? TILTS[0];
  const reduceMotion = useReducedMotion();

  // reveal: 0 = полароид, 1 = свободный силуэт. Крутит сразу рамку, наклон и землю.
  const reveal = useSharedValue(showingCutout ? 1 : 0);
  // settle: разовый «осадок» силуэта при церемонии (−8 → 0); в покое всегда 0.
  const settle = useSharedValue(0);
  const pressed = useSharedValue(0);
  const prevBg = useRef(item.bg_status);

  useEffect(() => {
    const was = prevBg.current;
    prevBg.current = item.bg_status;
    const cutoutNow =
      item.has_cutout && item.display_mode === 'AUTO' && item.bg_status === 'DONE';
    if (was === 'PENDING' && cutoutNow) {
      // Церемония: фон убран прямо на глазах у владельца. Reduced-motion — структурная ветка:
      // без transforms, мгновенный свап материала, но arrive остаётся (это событие, не декор).
      if (reduceMotion) {
        reveal.value = 1;
        settle.value = 0;
        haptics.arrive();
      } else {
        settle.value = -8;
        settle.value = withTiming(0, CEREMONY);
        reveal.value = withTiming(1, CEREMONY, (finished) => {
          if (finished) runOnJS(haptics.arrive)();
        });
      }
      return;
    }
    // Пересинхронизация без церемонии (recycle в списке, тумблер «Оригинал», FAILED) — без motion.
    reveal.value = cutoutNow ? 1 : 0;
    settle.value = 0;
  }, [item.bg_status, item.has_cutout, item.display_mode, reduceMotion, reveal, settle]);

  // PRESS: вещь чуть «снимается с вешалки» — scale 1.04 + подъём −3, земля поджимается.
  // Reduced-motion: только приглушение opacity, никаких transforms.
  const handlePressIn = () => {
    haptics.tick();
    pressed.value = withTiming(1, PRESS_IN);
  };
  const handlePressOut = () => {
    pressed.value = withTiming(0, PRESS_OUT);
  };

  const pressStyle = useAnimatedStyle(() => {
    if (reduceMotion) return { opacity: 1 - pressed.value * 0.15 };
    return {
      transform: [{ scale: 1 + pressed.value * 0.04 }, { translateY: pressed.value * -3 }],
    };
  });

  // Полароидный материал (заливка снизу + hairline-кант сверху) растворяется при reveal→1.
  const frameStyle = useAnimatedStyle(() => ({ opacity: 1 - reveal.value }));

  // Свободный силуэт «отданной» вещи моем не прямоугольной плашкой (коробки больше нет),
  // а притушив сам силуэт до 0.45 — плашка осталась бы коробкой и сломала материал.
  const wash = showingCutout && item.given_away ? 0.45 : 1;
  const photoStyle = useAnimatedStyle(() => {
    if (reduceMotion) return { opacity: wash };
    return {
      opacity: wash,
      transform: [{ rotate: `${reveal.value * tilt}deg` }, { translateY: settle.value }],
    };
  });

  const groundStyle = useAnimatedStyle(() => ({
    opacity: reveal.value,
    transform: reduceMotion
      ? [{ scaleY: 0.5 }]
      : [{ scaleX: 1 - pressed.value * 0.1 }, { scaleY: 0.5 }],
  }));

  return (
    <AnimatedPressable
      style={[styles.tile, pressStyle]}
      onPress={onPress}
      onPressIn={handlePressIn}
      onPressOut={handlePressOut}
      accessibilityRole="button"
      accessibilityLabel={item.title ?? 'Вещь в гардеробе'}
    >
      <View style={styles.photoArea}>
        <Animated.View style={[styles.frameFill, frameStyle]} pointerEvents="none" />
        <Animated.View style={[styles.ground, groundStyle]} pointerEvents="none" />
        <Animated.View style={[styles.photoLayer, photoStyle]}>
          <Img
            uri={item.photo}
            style={StyleSheet.absoluteFill}
            contentFit={showingCutout ? 'contain' : 'cover'}
            // Вырез «стоит» на земле-эллипсе, а не плавает по центру плитки.
            contentPosition={showingCutout ? 'bottom center' : undefined}
            recyclingKey={`wardrobe-${item.id}-${item.photo}`}
          />
        </Animated.View>
        <Animated.View style={[styles.frameEdge, frameStyle]} pointerEvents="none" />
        {pending ? (
          <View style={styles.pending} pointerEvents="none">
            <View style={styles.pendingCaption}>
              <Text style={styles.pendingText}>убираем фон…</Text>
            </View>
            <Skeleton width="58%" height={8} rounded={radius.pill} style={styles.pendingShimmer} />
          </View>
        ) : null}
        {item.given_away ? (
          <View style={[styles.gone, showingCutout ? null : styles.goneWash]} pointerEvents="none">
            <View style={styles.goneBand}>
              <Text style={styles.goneText} numberOfLines={1}>
                Отдана
              </Text>
            </View>
          </View>
        ) : null}
      </View>
      {item.title ? (
        <Text style={styles.title} numberOfLines={1}>
          {item.title}
        </Text>
      ) : null}
    </AnimatedPressable>
  );
}

const styles = StyleSheet.create({
  // Ширину задаёт ячейка-обёртка в гриде (tileCell, там же кап нечётного последнего ряда).
  // Собственный maxWidth здесь считался бы от ПОЛОВИНЫ ряда → плитки в четверть экрана (баг).
  tile: { width: '100%', gap: 6 },
  // БЕЗ overflow:hidden — наклонённый силуэт и земля выглядывают за bounds намеренно.
  // Квадрат (не 0.8): меньше вертикального воздуха → ряды плотнее, сетка читается ровной.
  photoArea: { width: '100%', aspectRatio: 1 },
  // «Полароид»: surface-заливка ПОД фото + hairline-кант НАД ним (иначе cover-фото съест рамку).
  frameFill: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
  },
  frameEdge: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  photoLayer: {
    position: 'absolute',
    top: 6,
    left: 6,
    right: 6,
    bottom: 0,
    borderRadius: radius.lg,
    overflow: 'hidden',
  },
  // «Земля»: сплюснутый эллипс-тень под нижним краем силуэта (тон = shadow-роза #7c3350).
  ground: {
    position: 'absolute',
    bottom: -2,
    alignSelf: 'center',
    width: '70%',
    height: 10,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(124,51,80,0.14)',
  },
  pending: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    justifyContent: 'flex-end',
    alignItems: 'center',
  },
  pendingCaption: {
    marginBottom: 6,
    backgroundColor: 'rgba(39,33,40,0.55)',
    borderRadius: radius.pill,
    paddingVertical: 4,
    paddingHorizontal: 10,
  },
  pendingText: { color: color.white, fontFamily: font.medium, fontSize: 12 },
  pendingShimmer: { marginBottom: 12 },
  // «Отдана»: на полароиде — серый wash + диагональная плашка как раньше; на свободном силуэте
  // wash-слоя нет (см. photoStyle), остаётся только плашка поверх.
  gone: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  goneWash: { backgroundColor: 'rgba(39,33,40,0.42)', borderRadius: radius.lg },
  goneBand: {
    backgroundColor: 'rgba(39,33,40,0.82)',
    paddingVertical: 4,
    paddingHorizontal: 12,
    borderRadius: radius.sm,
    transform: [{ rotate: '-16deg' }],
  },
  goneText: {
    color: color.white,
    fontFamily: font.semibold,
    fontSize: 12,
    letterSpacing: 0.5,
  },
  // По центру под вещью — левое выравнивание при разноширинных силуэтах давало рваный край.
  // 12px: в 3-колоночном гриде плитка ~115pt, 13px резал подписи слишком жадно.
  title: {
    fontFamily: font.medium,
    fontSize: 12,
    color: color.ink,
    paddingHorizontal: 2,
    textAlign: 'center',
  },
});
