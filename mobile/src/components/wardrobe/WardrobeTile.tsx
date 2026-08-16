import { useEffect, useRef } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  cancelAnimation,
  Easing,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { color, dur, easeOut, font, radius } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';
import { Img } from '../ui/Img';

interface Props {
  /** null = слот партии (D-93): вещь ещё создаётся на сервере, плитка живёт на локальном кадре
   * (overrideUri). Компонент ОДИН на весь путь «заглушка → вещь → силуэт»: раньше слот рисовался
   * отдельным WardrobePendingVisual, и смена типа компонента на приходе вещи пересоздавала дерево
   * с перезапуском дыхания — стык стадий был виден (owner 2026-08-15). */
  item: WardrobeItem | null;
  onPress?: () => void;
  /** Батч (D-93): пока фон не вырезан, плитка показывает ЛОКАЛЬНЫЙ кадр из галереи, а не качает
   * оригинал с сервера — то же самое изображение уже на диске, а перезагрузка по сети давала
   * пустой кадр-моргание при переходе «заглушка → вещь» (owner 2026-08-14). */
  overrideUri?: string;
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

/** «Дыхание» ожидания: сам кадр мягко пульсирует прозрачностью — никакой мебели поверх фото
 *  (owner 2026-08-15: шиммер-бар не понравился). Общий диапазон для заглушки и плитки, чтобы
 *  переход между ними не менял картинку. Reduce-motion → статичные 0.7. */
const BREATH_LO = 0.55;
const BREATH_HI = 0.85;
const BREATH_MS = 900;

/** One garment in the wardrobe grid — TWO materials («Ателье»):
 *  - cutout (has_cutout + AUTO + DONE): БЕЗ коробки — прозрачный контейнер, силуэт `contain`
 *    прямо на бумаге экрана, лёгкий наклон + «земля» (тень-эллипс) под нижним краем;
 *  - original / PENDING / ORIGINAL-режим: «полароид» — surface-карточка с hairline-рамкой.
 * Переход PENDING→DONE — церемония dur.d3: коробка растворяется, силуэт оседает −8→0,
 * земля проявляется, в финале haptics.arrive. Reduced-motion: мгновенный свап + arrive.
 * A garment the owner GAVE away is washed with an «Отдана» band (wardrobe.md §7.4) — but stays
 * visible as a look reference. */
export function WardrobeTile({ item, onPress, overrideUri }: Props) {
  const showingCutout =
    item != null && item.has_cutout && item.display_mode === 'AUTO' && item.bg_status === 'DONE';
  const pending = item == null || item.bg_status === 'PENDING';
  const tilt = TILTS[(item?.id ?? 0) % 4] ?? TILTS[0];
  const reduceMotion = useReducedMotion();

  // reveal: 0 = полароид, 1 = свободный силуэт. Крутит сразу рамку, наклон и землю.
  const reveal = useSharedValue(showingCutout ? 1 : 0);
  // settle: разовый «осадок» силуэта при церемонии (−8 → 0); в покое всегда 0.
  const settle = useSharedValue(0);
  const pressed = useSharedValue(0);
  const prevBg = useRef(item?.bg_status);

  useEffect(() => {
    const was = prevBg.current;
    prevBg.current = item?.bg_status;
    // Только item?.-доступы: с голым `item` в deps эффект перезапускался бы на каждом рефетче
    // поллинга (новая ссылка при тех же значениях).
    const cutoutNow =
      !!item?.has_cutout && item?.display_mode === 'AUTO' && item?.bg_status === 'DONE';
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
  }, [item?.bg_status, item?.has_cutout, item?.display_mode, reduceMotion, reveal, settle]);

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

  // Дыхание ожидания — то же, что у заглушки партии: переход стаб → плитка не меняет картинку.
  const breath = useSharedValue(1);
  useEffect(() => {
    if (!pending) {
      cancelAnimation(breath);
      breath.value = 1;
      return;
    }
    if (reduceMotion) {
      breath.value = 0.7;
      return;
    }
    breath.value = BREATH_LO;
    breath.value = withRepeat(withTiming(BREATH_HI, { duration: BREATH_MS, easing: EASING }), -1, true);
    return () => cancelAnimation(breath);
  }, [pending, reduceMotion, breath]);

  // Полароидный материал (заливка снизу + hairline-кант сверху) растворяется при reveal→1.
  const frameStyle = useAnimatedStyle(() => ({ opacity: 1 - reveal.value }));

  // Свободный силуэт «отданной» вещи моем не прямоугольной плашкой (коробки больше нет),
  // а притушив сам силуэт до 0.45 — плашка осталась бы коробкой и сломала материал.
  const wash = showingCutout && item?.given_away ? 0.45 : 1;
  const photoStyle = useAnimatedStyle(() => {
    const o = pending ? breath.value : wash;
    if (reduceMotion) return { opacity: o };
    return {
      opacity: o,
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
      disabled={item == null}
      accessibilityRole="button"
      accessibilityLabel={item?.title ?? 'Вещь в гардеробе'}
    >
      {/* Полароидный материал ОБРЕЗАЕТСЯ по карточке (photoAreaClip): без обрезки фото и чип
          выходили за рамку (owner 2026-08-14). Свободный силуэт НЕ обрезается намеренно —
          наклон и земля выглядывают за bounds, это материал «Ателье». */}
      <View style={[styles.photoArea, showingCutout ? null : styles.photoAreaClip]}>
        <Animated.View style={[styles.frameFill, frameStyle]} pointerEvents="none" />
        <Animated.View style={[styles.ground, groundStyle]} pointerEvents="none" />
        {/* Коробка (воздух 6 со всех сторон + радиус меньше рамочного) — у ВСЕГО полароидного
            материала, не только у пендинга: готовый «оригинал» вылезал из рамки точно так же
            (owner 2026-08-15). Свободный силуэт остаётся на старой геометрии. */}
        <Animated.View
          style={[styles.photoLayer, !showingCutout && styles.photoLayerBoxed, photoStyle]}
        >
          <Img
            // Пока фон не вырезан — локальный кадр (см. overrideUri), никакой перекачки с сервера.
            uri={pending && overrideUri ? overrideUri : item?.photo}
            style={StyleSheet.absoluteFill}
            contentFit={showingCutout ? 'contain' : 'cover'}
            // Вырез «стоит» на земле-эллипсе, а не плавает по центру плитки.
            contentPosition={showingCutout ? 'bottom center' : undefined}
            // Ключ БЕЗ item.id: на переходе «слот → вещь» id появляется, и смена recyclingKey
            // сбрасывала бы картинку (кадр тот же, uri не меняется — менять нечего).
            recyclingKey={`wardrobe-${pending && overrideUri ? overrideUri : item?.photo}`}
          />
        </Animated.View>
        <Animated.View style={[styles.frameEdge, frameStyle]} pointerEvents="none" />
        {item?.given_away ? (
          <View style={[styles.gone, showingCutout ? null : styles.goneWash]} pointerEvents="none">
            <View style={styles.goneBand}>
              <Text style={styles.goneText} numberOfLines={1}>
                Отдана
              </Text>
            </View>
          </View>
        ) : null}
      </View>
      {/* Название придерживается до готовности: детект приносит его в середине пути, и его
          появление выдавало внутренние стадии (owner 2026-08-15). Призрак держит высоту ячейки. */}
      {pending ? (
        <Text style={[styles.title, styles.titleGhost]} numberOfLines={1}>
          {' '}
        </Text>
      ) : item?.title ? (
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
  // Полароид (пендинг/оригинал) режется по карточке: фото и чип не выходят за рамку.
  photoAreaClip: { borderRadius: radius.lg, overflow: 'hidden' },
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
  // Полароид: фото с воздухом СО ВСЕХ сторон и радиусом заметно меньше рамки — «выползание из
  // белого контейнера» (owner) шло от совпадающего радиуса при прижатом низе: кривая фото
  // визуально перекрывала кривую рамки, и белый кант читался нулевым.
  photoLayerBoxed: { top: 8, left: 8, right: 8, bottom: 8, borderRadius: radius.sm },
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
  titleGhost: { opacity: 0 },
});
