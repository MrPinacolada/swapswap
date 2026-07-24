import { useEffect, useRef } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { StyleProp, ViewStyle } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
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

/** «Toss» landing: the garment drops onto the plate and settles — one-shot, no bounce. */
const tossIn: EntryExitAnimationFunction = () => {
  'worklet';
  return {
    initialValues: { opacity: 0, transform: [{ translateY: 36 }, { scale: 0.6 }] },
    animations: {
      opacity: withTiming(1, T_ENTER),
      transform: [{ translateY: withTiming(0, T_ENTER) }, { scale: withTiming(1, T_ENTER) }],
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

/** Reduced-motion structural branch: transforms dropped, plain crossfade. */
const fadeIn: EntryExitAnimationFunction = () => {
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
}

/** One garment on the stage: keyed Animated.View (toss in / drop out) around the posed cutout.
 * given_away → dimmed photo + a tiny «Отдана» chip stamped on its corner (full mode). */
function Garment({ item, size, pose, animated, reduce, wrapStyle, showGivenChip }: GarmentProps) {
  return (
    <Animated.View
      entering={animated ? (reduce ? fadeIn : tossIn) : undefined}
      exiting={animated ? (reduce ? fadeOut : tossOut) : undefined}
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
          <View style={styles.givenChip}>
            <Text style={styles.givenChipText}>Отдана</Text>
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
 * dress solo, or top tucked over bottom, outerwear peeking from the left, footwear kicked to the
 * bottom-right corner, small pieces scattered at preset corners. Enter/exit is a toss landing
 * (reduced motion → crossfade); the «ОБРАЗ СОБРАН» stamp ceremony fires on the stampVisible
 * rising edge and never blocks touches.
 */
export function LookStage({ items, compact = false, stampVisible = false }: LookStageProps) {
  const reduce = useReducedMotion();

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
  const small = [...bySlot(items, 'BAG'), ...bySlot(items, 'ACCESSORY')].slice(0, 4);

  const dressSize = Math.round(170 * k);
  const bodySize = Math.round(150 * k);
  const footSize = Math.round(92 * k);
  const accSize = Math.round(46 * k);

  const hasBody = dress != null || top != null || bottom != null;
  const colWidth = dress != null ? dressSize : bodySize;
  const animated = !compact;
  const showChip = !compact;
  const empty = items.length === 0;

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
          {hasBody || outerwear != null ? (
            <View style={{ width: colWidth, alignItems: 'center' }}>
              {!compact ? <Ground width={Math.round(colWidth * 0.7)} /> : null}
              {dress != null ? (
                // dress solo — centred large, a light tilt
                <Garment
                  key={`g-${dress.id}`}
                  item={dress}
                  size={dressSize}
                  pose={{ transform: [{ rotate: '-2deg' }] }}
                  animated={animated}
                  reduce={reduce}
                  wrapStyle={styles.zBody}
                  showGivenChip={showChip}
                />
              ) : (
                <>
                  {outerwear != null && hasBody ? (
                    // куртка выглядывает слева, z-под топом
                    <Garment
                      key={`g-${outerwear.id}`}
                      item={outerwear}
                      size={bodySize}
                      pose={{ transform: [{ rotate: '-6deg' }] }}
                      animated={animated}
                      reduce={reduce}
                      wrapStyle={[
                        styles.outerWrap,
                        { left: Math.round(-34 * k), top: Math.round(-6 * k) },
                      ]}
                      showGivenChip={showChip}
                    />
                  ) : null}
                  {outerwear != null && !hasBody ? (
                    // только верхняя одежда — она и есть колонна
                    <Garment
                      key={`g-${outerwear.id}`}
                      item={outerwear}
                      size={bodySize}
                      pose={{ transform: [{ rotate: '-6deg' }] }}
                      animated={animated}
                      reduce={reduce}
                      wrapStyle={styles.zBody}
                      showGivenChip={showChip}
                    />
                  ) : null}
                  {top != null ? (
                    <Garment
                      key={`g-${top.id}`}
                      item={top}
                      size={bodySize}
                      pose={{ transform: [{ translateX: Math.round(-8 * k) }, { rotate: '-4deg' }] }}
                      animated={animated}
                      reduce={reduce}
                      wrapStyle={styles.zTop}
                      showGivenChip={showChip}
                    />
                  ) : null}
                  {bottom != null ? (
                    // талия подворачивается ПОД подол топа: минус-отступ + z ниже топа
                    <Garment
                      key={`g-${bottom.id}`}
                      item={bottom}
                      size={bodySize}
                      pose={{
                        transform: [{ translateX: Math.round(10 * k) }, { rotate: '2.5deg' }],
                      }}
                      animated={animated}
                      reduce={reduce}
                      wrapStyle={[styles.zBottom, { marginTop: Math.round(-28 * k) }]}
                      showGivenChip={showChip}
                    />
                  ) : null}
                </>
              )}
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
                wrapStyle={styles.zBody}
                showGivenChip={showChip}
              />
            </View>
          ) : null}

          {small.map((it, i) => {
            const p = ACC_POSE[i];
            if (p == null) return null; // slice(0,4) guarantees a preset, но TS этого не знает
            return (
              <Garment
                key={`g-${it.id}`}
                item={it}
                size={accSize}
                pose={{ transform: [{ rotate: p.rotate }] }}
                animated={animated}
                reduce={reduce}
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
    minHeight: 300,
    paddingVertical: 20,
    ...shadow.card,
  },
  frameCompact: { borderRadius: radius.md, width: 86, height: 108 },
  // z-порядок колонны: топ над низом, верхняя одежда под топом, тень в самом низу
  zTop: { zIndex: 3 },
  zBottom: { zIndex: 2 },
  zBody: { zIndex: 2 },
  outerWrap: { position: 'absolute', zIndex: 1 },
  footWrap: { position: 'absolute', alignItems: 'center' },
  ground: {
    position: 'absolute',
    bottom: 2,
    height: 10,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(124,51,80,0.14)',
    transform: [{ scaleY: 0.5 }],
    zIndex: 0,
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
