import { useEffect, useRef, useState } from 'react';
import type { ComponentProps } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';
import Animated, {
  Easing,
  LinearTransition,
  ReduceMotion,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';
import type { EntryExitAnimationFunction } from 'react-native-reanimated';

import { color, dur, easeOut, font, radius, shadow } from '../../theme';
import type { LookItem, LookSlot, WardrobeItem } from '../../types/wardrobe';
import { Img } from '../ui/Img';

export interface LookStageProps {
  items: LookItem[];
  /** `compact` shrinks the stage to a list-card thumbnail (~86×108, no motion/ceremony). */
  compact?: boolean;
  /** Rising edge (false→true) triggers the «Образ собран» stamp ceremony. Full mode only. */
  stampVisible?: boolean;
}

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const T_ENTER = { duration: dur.d2, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const T_EXIT = { duration: 200, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const T_FADE = { duration: dur.d1, easing: EASING, reduceMotion: ReduceMotion.System } as const;

/** «Toss» landing: the garment drops onto the plate and settles — one-shot, no bounce.
 * D-98: задержка — стаггер слоёв «от тела наружу» (порядок = _CHAIN_ORDER примерки). */
const makeTossIn =
  (delay: number): EntryExitAnimationFunction =>
  () => {
    'worklet';
    return {
      initialValues: { opacity: 0, transform: [{ translateY: 36 }, { scale: 0.6 }] },
      animations: {
        opacity: withDelay(delay, withTiming(1, T_ENTER)),
        transform: [
          { translateY: withDelay(delay, withTiming(0, T_ENTER)) },
          { scale: withDelay(delay, withTiming(1, T_ENTER)) },
        ],
      },
    };
  };

const tossOut: EntryExitAnimationFunction = () => {
  'worklet';
  return {
    initialValues: { opacity: 1, transform: [{ translateY: 0 }, { scale: 1 }] },
    animations: {
      opacity: withTiming(0, T_EXIT),
      transform: [{ translateY: withTiming(24, T_EXIT) }, { scale: withTiming(0.85, T_EXIT) }],
    },
  };
};

/** Reduced-motion structural branch: transforms dropped, plain crossfade. Стаггер — хореография,
 * при reduce-motion её нет вовсе (delay игнорируется). */
const makeFadeIn =
  (_delay: number): EntryExitAnimationFunction =>
  () => {
    'worklet';
    return { initialValues: { opacity: 0 }, animations: { opacity: withTiming(1, T_FADE) } };
  };

const fadeOut: EntryExitAnimationFunction = () => {
  'worklet';
  return { initialValues: { opacity: 1 }, animations: { opacity: withTiming(0, T_FADE) } };
};

function bySlot(items: LookItem[], slot: LookSlot): WardrobeItem[] {
  return items.filter((i) => i.slot === slot).map((i) => i.item);
}

/** D-98: семантическая шкала слоёв. Порядок ровно как надевают: верхняя одежда под всем (она
 * выглядывает сбоку), низ под подолом, шов между низом и платьем, верх над низом, платье поверх
 * верха. Отрисовкой заведует ТОЛЬКО zIndex — поток в JSX идёт в другом порядке (см. column). */
const Z = { ground: 0, outer: 1, bottom: 2, seam: 3, top: 4, dress: 5 } as const;

/** Стаггер входа «от тела наружу» — тот же порядок, что у цепочки примерки (_CHAIN_ORDER). */
const LAYER_DELAY: Record<string, number> = {
  BOTTOM: 0,
  TOP: 50,
  DRESS: 100,
  OUTERWEAR: 145,
  FOOTWEAR: 185,
};

/** Preset corner scatter for BAG+ACCESSORY — deterministic, no randomness. Numbers ×k in compact. */
const ACC_POSE: { top?: number; bottom?: number; left?: number; right?: number; rotate: string }[] =
  [
    { top: 18, left: 16, rotate: '-12deg' },
    { top: 26, right: 18, rotate: '12deg' },
    { bottom: 24, left: 20, rotate: '12deg' },
    { bottom: 68, right: 14, rotate: '-12deg' },
  ];

interface GarmentProps {
  item: WardrobeItem;
  size: number;
  /** Static pose transform (rotate/translate) — lives on an INNER view so the enter/exit
   * layout animation (opacity/translateY/scale on the outer view) never fights it. */
  pose: ViewStyle;
  animated: boolean; // full mode only — compact thumbnails are static
  reduce: boolean;
  wrapStyle?: StyleProp<ViewStyle>;
  showGivenChip: boolean;
  /** D-98 стаггер: задержка входа по слою (0 = мгновенно). Ненулевая только на первом
   * наполнении сцены — при добавлении одной вещи задержка читалась бы лагом. */
  delay?: number;
  /** Слой едет под платьем → «Отдана» переезжает в видимую нижнюю полосу хвоста. */
  chipAnchor?: 'top' | 'bottom';
  /** D-98 R4: «+N» на последней нарисованной мелочи — остальные не исчезают молча. */
  badge?: string;
  /** Плавный сдвиг слоя при смене состава (платье приехало → низ съезжает вниз). */
  layout?: ComponentProps<typeof Animated.View>['layout'];
}

/** One garment on the stage: keyed Animated.View (toss in / drop out) around the posed cutout.
 * given_away → dimmed photo + a tiny «Отдана» chip stamped on its corner (full mode). */
function Garment({
  item,
  size,
  pose,
  animated,
  reduce,
  wrapStyle,
  showGivenChip,
  delay = 0,
  chipAnchor = 'top',
  badge,
  layout,
}: GarmentProps) {
  return (
    <Animated.View
      entering={animated ? (reduce ? makeFadeIn(delay) : makeTossIn(delay)) : undefined}
      exiting={animated ? (reduce ? fadeOut : tossOut) : undefined}
      layout={layout}
      style={wrapStyle}
    >
      <View style={pose}>
        <Img
          uri={item.photo}
          style={[{ width: size, height: size }, item.given_away ? styles.givenPhoto : null]}
          contentFit="contain"
          recyclingKey={`ls-${item.id}`}
        />
        {item.given_away && showGivenChip ? (
          <View style={chipAnchor === 'bottom' ? styles.givenChipLow : styles.givenChip}>
            <Text style={styles.givenChipText}>Отдана</Text>
          </View>
        ) : null}
        {badge != null ? (
          <View style={styles.plusBadge}>
            <Text style={styles.plusBadgeText}>{badge}</Text>
          </View>
        ) : null}
      </View>
    </Animated.View>
  );
}

/** Flat-lay soft shadow under a garment column — a squashed rose-tinted ellipse. */
function Ground({ width }: { width: number }) {
  return <View style={[styles.ground, { width }]} />;
}

/**
 * The «сцена»: garments composed into a deterministic flat-lay pose on a neutral surface plate —
 * колонна слоёв (низ → верх → платье поверх них, D-98), outerwear peeking from the left, footwear
 * kicked to the bottom-right corner, small pieces scattered at preset corners. Enter/exit is a toss
 * (reduced motion → crossfade); the «ОБРАЗ СОБРАН» stamp ceremony fires on the stampVisible
 * rising edge and never blocks touches.
 */
export function LookStage({ items, compact = false, stampVisible = false }: LookStageProps) {
  const reduce = useReducedMotion();

  // Стаггер — только на ПЕРВОМ наполнении сцены (открыли сохранённый образ). Дальше вещи
  // добавляют по одной, и задержка читалась бы лагом. setState в колбэке таймера — проектный
  // паттерн (прямой setState в теле эффекта запрещён линтом).
  const [settled, setSettled] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSettled(true), 0);
    return () => clearTimeout(t);
  }, []);
  const stagger = !settled && !reduce && !compact;
  // Слои теперь не размонтируются при добавлении платья, а меняют отступ — без layout-перехода
  // они бы щёлкнули. В compact и при reduce-motion не вешаем (спека: риск дрожания на слабых).
  const colLayout =
    compact || reduce ? undefined : LinearTransition.duration(220).easing(EASING);

  // ---- stamp ceremony (self-managed: rising edge → in → hold → out; cancel on unmount) ----
  const stampOpacity = useSharedValue(0);
  const stampScale = useSharedValue(1);
  const holdTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const prevStamp = useRef(false);

  useEffect(() => {
    const rising = stampVisible && !prevStamp.current;
    prevStamp.current = stampVisible;
    if (!rising || compact) return;
    if (holdTimer.current != null) clearTimeout(holdTimer.current);
    if (reduce) {
      // structural branch: no scale — fade in, hold longer, fade out
      stampScale.value = 1;
      stampOpacity.value = withTiming(1, T_FADE);
      holdTimer.current = setTimeout(() => {
        stampOpacity.value = withTiming(0, T_FADE);
      }, dur.d1 + 1200);
    } else {
      stampScale.value = 1.15;
      stampScale.value = withTiming(1, T_ENTER);
      stampOpacity.value = withTiming(1, T_ENTER);
      holdTimer.current = setTimeout(() => {
        stampOpacity.value = withTiming(0, T_ENTER);
      }, dur.d2 + 900);
    }
  }, [stampVisible, compact, reduce, stampOpacity, stampScale]);

  useEffect(
    () => () => {
      if (holdTimer.current != null) clearTimeout(holdTimer.current);
    },
    [],
  );

  const stampStyle = useAnimatedStyle(() => ({
    opacity: stampOpacity.value,
    transform: [{ scale: stampScale.value }],
  }));

  // ---- deterministic pose ----
  const k = compact ? 0.38 : 1; // compact = same composition, scaled down
  const dress = bySlot(items, 'DRESS')[0];
  const top = bySlot(items, 'TOP')[0];
  const bottom = bySlot(items, 'BOTTOM')[0];
  const outerwear = bySlot(items, 'OUTERWEAR')[0];
  const footwear = bySlot(items, 'FOOTWEAR')[0];
  const smallAll = [...bySlot(items, 'BAG'), ...bySlot(items, 'ACCESSORY')];
  const small = smallAll.slice(0, 4);

  const dressSize = Math.round(170 * k);
  const bodySize = Math.round(150 * k);
  const footSize = Math.round(92 * k);
  // D-98 R3: плотная сцена — мелочь мельче, иначе углы наезжают на колонну.
  const pieces =
    (top ? 1 : 0) + (dress ? 1 : 0) + (bottom ? 1 : 0) + (outerwear ? 1 : 0) + (footwear ? 1 : 0);
  const accSize = Math.round((pieces + small.length <= 4 ? 46 : pieces + small.length <= 6 ? 42 : 38) * k);

  /**
   * D-98: КОЛОННА СЛОЁВ вместо ветки «платье соло». Порядок в потоке — TOP → DRESS → BOTTOM
   * (платье надето поверх верха, но его подол закрывает пояс низа), порядок отрисовки — целиком
   * на zIndex. ЭТО НЕ ОПЕЧАТКА: поток и z намеренно расходятся, «наводить порядок» нельзя.
   * Раньше при наличии платья верх/низ/верхняя одежда не рисовались вовсе — с разрешёнными
   * слоистыми образами это молча прятало бы вещи образа.
   * Отступ начисляется члену колонны, только если сверху кто-то есть; сумма перекрытий держит
   * высоту колонны ≤ 272 при любом составе (= высота старого «верх+низ»).
   */
  const column: {
    slot: LookSlot;
    item: WardrobeItem;
    size: number;
    dx: number;
    rot: string;
    mt: number;
    z: number;
  }[] = [];
  if (top != null)
    column.push({
      slot: 'TOP',
      item: top,
      size: bodySize,
      dx: Math.round((dress != null ? -14 : -8) * k),
      rot: dress != null ? '-6deg' : '-4deg',
      mt: 0,
      z: Z.top,
    });
  if (dress != null)
    column.push({
      slot: 'DRESS',
      item: dress,
      size: dressSize,
      dx: 0,
      rot: '-2deg',
      mt: top != null ? Math.round(-100 * k) : 0,
      z: Z.dress,
    });
  if (bottom != null)
    column.push({
      slot: 'BOTTOM',
      item: bottom,
      size: bodySize,
      dx: Math.round((dress != null ? 16 : 10) * k),
      rot: dress != null ? '5deg' : '2.5deg',
      mt: Math.round((dress != null ? -98 : top != null ? -28 : 0) * k),
      z: Z.bottom,
    });

  const colWidth = dress != null ? dressSize : bodySize;
  const animated = !compact;
  const showChip = !compact;
  const empty = items.length === 0;
  // Шов-тень в месте контакта подола платья и хвоста низа: даже когда длинное платье закрывает
  // юбку целиком, глаз видит два объекта, а не один силуэт (спека impeccable §5).
  const seam = dress != null && bottom != null && !compact;
  const hiddenSmalls = smallAll.length - small.length;

  return (
    <View style={[styles.frame, compact ? styles.frameCompact : styles.frameFull]}>
      {empty ? (
        compact ? (
          <View style={styles.ghost} />
        ) : (
          <Text style={styles.hint}>Выбери вещи ниже — они соберутся в образ</Text>
        )
      ) : (
        <>
          {column.length > 0 || outerwear != null ? (
            <View style={{ width: colWidth, alignItems: 'center' }}>
              {!compact ? <Ground width={Math.round(colWidth * 0.7)} /> : null}
              {outerwear != null ? (
                // Верхняя одежда выглядывает слева и лежит под всеми слоями; если колонна пуста —
                // она и есть колонна. Рисуется ВСЕГДА, в том числе рядом с платьем (D-98).
                <Garment
                  key={`g-${outerwear.id}`}
                  item={outerwear}
                  size={bodySize}
                  pose={{ transform: [{ rotate: '-6deg' }] }}
                  animated={animated}
                  reduce={reduce}
                  delay={stagger ? LAYER_DELAY.OUTERWEAR : 0}
                  layout={colLayout}
                  wrapStyle={
                    column.length > 0
                      ? [
                          styles.outerWrap,
                          { left: Math.round(-34 * k), top: Math.round(-6 * k) },
                        ]
                      : styles.zOuterSolo
                  }
                  showGivenChip={showChip}
                />
              ) : null}
              {column.map((m) => (
                <Garment
                  key={`g-${m.item.id}`}
                  item={m.item}
                  size={m.size}
                  pose={{ transform: [{ translateX: m.dx }, { rotate: m.rot }] }}
                  animated={animated}
                  reduce={reduce}
                  delay={stagger ? (LAYER_DELAY[m.slot] ?? 0) : 0}
                  layout={colLayout}
                  wrapStyle={{ zIndex: m.z, marginTop: m.mt }}
                  chipAnchor={m.slot === 'BOTTOM' && dress != null ? 'bottom' : 'top'}
                  showGivenChip={showChip}
                />
              ))}
              {seam ? <View style={[styles.seam, { bottom: Math.round(46 * k) }]} /> : null}
            </View>
          ) : null}

          {footwear != null ? (
            <View
              style={[
                styles.footWrap,
                { right: Math.round(18 * k), bottom: Math.round(24 * k) },
              ]}
            >
              {!compact ? <Ground width={Math.round(footSize * 0.7)} /> : null}
              <Garment
                key={`g-${footwear.id}`}
                item={footwear}
                size={footSize}
                pose={{ transform: [{ rotate: '-10deg' }] }}
                animated={animated}
                reduce={reduce}
                delay={stagger ? LAYER_DELAY.FOOTWEAR : 0}
                showGivenChip={showChip}
              />
            </View>
          ) : null}

          {small.map((it, i) => {
            const preset = ACC_POSE[i];
            if (preset == null) return null; // slice(0,4) guarantees a preset, но TS этого не знает
            // D-98 R2: занятый угол выбывает из пула — верхний левый пресет лежит в боксе
            // верхней одежды, нижний правый — на обуви (конфликт был и до слоёв).
            const p =
              i === 0 && outerwear != null
                ? { top: 158, left: 12, rotate: '-9deg' }
                : i === 3 && footwear != null
                  ? { ...preset, bottom: 128 }
                  : preset;
            return (
              <Garment
                key={`g-${it.id}`}
                item={it}
                size={accSize}
                pose={{ transform: [{ rotate: p.rotate }] }}
                animated={animated}
                reduce={reduce}
                delay={stagger ? 220 + 24 * i : 0}
                // D-98 R4: то, что не поместилось, честно считается на последней мелочи —
                // молча съедать вещи образа нельзя (та же болезнь, что «платье соло»).
                badge={i === small.length - 1 && hiddenSmalls > 0 ? `+${hiddenSmalls}` : undefined}
                wrapStyle={{
                  position: 'absolute',
                  top: p.top != null ? Math.round(p.top * k) : undefined,
                  bottom: p.bottom != null ? Math.round(p.bottom * k) : undefined,
                  left: p.left != null ? Math.round(p.left * k) : undefined,
                  right: p.right != null ? Math.round(p.right * k) : undefined,
                }}
                showGivenChip={false}
              />
            );
          })}
        </>
      )}

      {!compact ? (
        // штамп-церемония: поверх всего, но никогда не перехватывает тач
        <Animated.View pointerEvents="none" style={[styles.stampOverlay, stampStyle]}>
          <View style={styles.stamp}>
            <Text style={styles.stampText}>ОБРАЗ СОБРАН</Text>
          </View>
        </Animated.View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  frame: {
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  frameFull: {
    borderRadius: radius.block,
    // D-98: 272 (максимальная колонна при любом составе) + 2×20 padding. Высота сцены стала
    // константой — раньше она прыгала 300↔312 между «платьем соло» и «верх+низ».
    minHeight: 312,
    paddingVertical: 20,
    ...shadow.card,
  },
  frameCompact: { borderRadius: radius.md, width: 86, height: 108 },
  // z-порядок — единая шкала Z (см. верх файла); поток в JSX намеренно другой.
  zOuterSolo: { zIndex: Z.outer },
  outerWrap: { position: 'absolute', zIndex: Z.outer },
  // Шов: контакт подола платья и хвоста низа. Обычная View с цветом, НЕ тень — elevation на
  // Android переопределил бы zIndex слоёв (спека, риск 3).
  seam: {
    position: 'absolute',
    alignSelf: 'center',
    width: 105,
    height: 12,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(124,51,80,0.10)',
    transform: [{ scaleY: 0.5 }, { rotate: '-2deg' }],
    zIndex: Z.seam,
  },
  footWrap: { position: 'absolute', alignItems: 'center' },
  ground: {
    position: 'absolute',
    bottom: 2,
    height: 10,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(124,51,80,0.14)',
    transform: [{ scaleY: 0.5 }],
    zIndex: Z.ground,
  },
  givenPhoto: { opacity: 0.45 },
  givenChip: {
    position: 'absolute',
    top: 2,
    right: -6,
    backgroundColor: 'rgba(39,33,40,0.82)', // ink @ 0.82
    borderRadius: radius.pill,
    paddingHorizontal: 7,
    paddingVertical: 3,
    transform: [{ rotate: '-16deg' }],
  },
  givenChipText: { fontFamily: font.semibold, fontSize: 10, color: color.white },
  // Низ под платьем: чип переезжает в видимую полосу хвоста, иначе его не видно вообще.
  givenChipLow: {
    position: 'absolute',
    bottom: 2,
    right: -6,
    backgroundColor: 'rgba(39,33,40,0.82)',
    borderRadius: radius.pill,
    paddingHorizontal: 7,
    paddingVertical: 3,
    transform: [{ rotate: '-16deg' }],
  },
  plusBadge: {
    position: 'absolute',
    bottom: -6,
    right: -8,
    backgroundColor: 'rgba(39,33,40,0.82)',
    borderRadius: radius.pill,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  plusBadgeText: { fontFamily: font.semibold, fontSize: 10, color: color.white },
  hint: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
    paddingHorizontal: 32,
  },
  // compact empty: пунктирный «силуэт платья» вместо текста
  ghost: {
    width: 34,
    height: 46,
    borderRadius: 12,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.line,
  },
  stampOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 10,
  },
  stamp: {
    backgroundColor: color.accentTint,
    borderColor: color.accentDeep,
    borderWidth: 1.5,
    borderRadius: radius.sm,
    paddingHorizontal: 18,
    paddingVertical: 10,
    transform: [{ rotate: '-8deg' }],
  },
  stampText: {
    fontFamily: font.bold,
    fontSize: 14,
    color: color.accentDeep,
    letterSpacing: 1,
  },
});
