/* eslint-disable react-hooks/immutability -- Reanimated shared values (tx/ty) are mutated inside
   worklets by design; the React-Compiler immutability rule can't model the UI-thread mutation. */
import * as Haptics from 'expo-haptics';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  interpolate,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useSharedValue,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { color, font, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';
import { SwipeCard } from './SwipeCard';

const PREFETCH_AT = 5; // pull the next page when this few cards remain

type Direction = 'take' | 'skip';

interface Props {
  items: FeedItem[];
  onSwipe?: (item: FeedItem, dir: Direction) => void;
  /** Fired as the deck nears its end so the screen can append the next cursor page. */
  onNeedMore?: () => void;
}

const SPRING = { damping: 18, stiffness: 170, reduceMotion: ReduceMotion.System };
const FLING_MS = 230;

interface CardHandle {
  fling: (dir: Direction) => void;
}

/**
 * One card. Rendered for BOTH the active (top, swipable) and the next (behind, peeking) slot —
 * keyed by `item.id` in the parent, so when a card moves from behind to active React reuses the
 * SAME instance: no remount, no <Image> reload, no flicker. Reanimated + gesture-handler drive
 * the drag on the UI thread; the parent advances the cursor on `onSwiped`.
 */
const Card = forwardRef<CardHandle, { item: FeedItem; active: boolean; onSwiped: (d: Direction) => void }>(
  function Card({ item, active, onSwiped }, ref) {
    const { width } = useWindowDimensions();
    const tx = useSharedValue(0);
    const ty = useSharedValue(0);
    const offX = width * 1.4; // how far off-screen a committed card flies
    const threshold = width * 0.25;

    // Button path (✕/✓): set from JS, commit when the fling finishes.
    const fling = useCallback(
      (dir: Direction) => {
        tx.value = withTiming(
          dir === 'take' ? offX : -offX,
          { duration: FLING_MS, reduceMotion: ReduceMotion.System },
          (finished) => {
            if (finished) runOnJS(onSwiped)(dir);
          },
        );
      },
      [tx, offX, onSwiped],
    );
    useImperativeHandle(ref, () => ({ fling }), [fling]);

    const pan = Gesture.Pan()
      .enabled(active)
      .onUpdate((e) => {
        tx.value = e.translationX;
        ty.value = e.translationY;
      })
      .onEnd((e) => {
        const past = Math.abs(e.translationX) > threshold || Math.abs(e.velocityX) > 800;
        if (past) {
          const dir: Direction = e.translationX > 0 ? 'take' : 'skip';
          tx.value = withTiming(
            dir === 'take' ? offX : -offX,
            { duration: FLING_MS, reduceMotion: ReduceMotion.System },
            (finished) => {
              if (finished) runOnJS(onSwiped)(dir);
            },
          );
        } else {
          tx.value = withSpring(0, SPRING);
          ty.value = withSpring(0, SPRING);
        }
      });

    const cardStyle = useAnimatedStyle(
      () => ({
        transform: [
          { translateX: tx.value },
          { translateY: ty.value },
          { rotate: `${interpolate(tx.value, [-width, 0, width], [-10, 0, 10])}deg` },
          { scale: withSpring(active ? 1 : 0.96, SPRING) }, // peek → grow when it becomes active
        ],
      }),
      [active, width],
    );
    const takeOpacity = useAnimatedStyle(() => ({
      opacity: active ? interpolate(tx.value, [0, threshold], [0, 1], 'clamp') : 0,
    }));
    const skipOpacity = useAnimatedStyle(() => ({
      opacity: active ? interpolate(tx.value, [-threshold, 0], [1, 0], 'clamp') : 0,
    }));

    return (
      <GestureDetector gesture={pan}>
        <Animated.View
          style={[styles.cardSlot, cardStyle]}
          pointerEvents={active ? 'auto' : 'none'}
        >
          <SwipeCard item={item} />
          <Animated.View style={[styles.overlay, styles.overlayLeft, takeOpacity]} pointerEvents="none">
            <View style={[styles.badge, styles.take]}>
              <Text style={[styles.badgeText, styles.takeText]}>СОХРАНИТЬ</Text>
            </View>
          </Animated.View>
          <Animated.View style={[styles.overlay, styles.overlayRight, skipOpacity]} pointerEvents="none">
            <View style={[styles.badge, styles.skip]}>
              <Text style={[styles.badgeText, styles.skipText]}>МИМО</Text>
            </View>
          </Animated.View>
        </Animated.View>
      </GestureDetector>
    );
  },
);

/** Tinder-style deck: active card on top, next card statically behind (same component, id-keyed). */
export function SwipeDeck({ items, onSwipe, onNeedMore }: Props) {
  const [cursor, setCursor] = useState(0);
  const activeRef = useRef<CardHandle>(null);
  const current = items[cursor];
  const next = items[cursor + 1];

  // Pull the next page as the deck nears its end (cursor-paginated, D-18).
  useEffect(() => {
    if (onNeedMore && items.length - cursor <= PREFETCH_AT) onNeedMore();
  }, [cursor, items.length, onNeedMore]);

  const onSwiped = useCallback(
    (dir: Direction) => {
      const item = items[cursor];
      if (item) {
        void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
        onSwipe?.(item, dir); // take = «в избранное» (D-18); skip = «мимо». Fire-and-forget.
      }
      setCursor((c) => c + 1);
    },
    [items, cursor, onSwipe],
  );

  if (!current) {
    return (
      <View style={styles.root}>
        <View style={styles.deck}>
          <View style={styles.endOverlay}>
            <Text style={styles.endTitle}>Пока всё</Text>
            <Text style={styles.endBody}>Новые вещи появляются каждый день. Загляни позже.</Text>
          </View>
        </View>
      </View>
    );
  }

  return (
    <View style={styles.root}>
      <View style={styles.deck}>
        <View style={styles.cardArea}>
          {/* `next` is rendered first (behind). When the cursor advances it keeps its id-key and
              becomes `current` → same instance, no remount, no flicker. */}
          {next ? <Card key={next.id} item={next} active={false} onSwiped={onSwiped} /> : null}
          <Card key={current.id} ref={activeRef} item={current} active onSwiped={onSwiped} />
        </View>
      </View>

      <View style={styles.controls}>
        <Pressable
          onPress={() => activeRef.current?.fling('skip')}
          style={({ pressed }) => [styles.action, styles.skipBtn, pressed && styles.pressed]}
          accessibilityLabel="Пропустить вещь"
        >
          <CrossGlyph />
        </Pressable>
        <Text style={styles.hint}>смахни или нажми</Text>
        <Pressable
          onPress={() => activeRef.current?.fling('take')}
          style={({ pressed }) => [styles.action, styles.takeBtn, pressed && styles.pressed]}
          accessibilityLabel="Беру вещь"
        >
          <CheckGlyph />
        </Pressable>
      </View>
    </View>
  );
}

/** ✕ drawn with two bars — crisp at any size, never an emoji glyph. */
function CrossGlyph() {
  return (
    <View style={glyph.box}>
      <View style={[glyph.bar, { backgroundColor: color.ink, transform: [{ rotate: '45deg' }] }]} />
      <View style={[glyph.bar, { backgroundColor: color.ink, transform: [{ rotate: '-45deg' }] }]} />
    </View>
  );
}

/** ✓ drawn with two bars on the rose action — "беру". */
function CheckGlyph() {
  return (
    <View style={glyph.checkBox}>
      <View style={glyph.checkShort} />
      <View style={glyph.checkLong} />
    </View>
  );
}

const glyph = StyleSheet.create({
  box: { width: 26, height: 26, alignItems: 'center', justifyContent: 'center' },
  bar: { position: 'absolute', width: 24, height: 3, borderRadius: 2 },
  checkBox: { width: 28, height: 28 },
  checkShort: {
    position: 'absolute',
    left: 4,
    top: 14,
    width: 11,
    height: 3.4,
    borderRadius: 2,
    backgroundColor: color.white,
    transform: [{ rotate: '52deg' }],
  },
  checkLong: {
    position: 'absolute',
    left: 9,
    top: 11,
    width: 18,
    height: 3.4,
    borderRadius: 2,
    backgroundColor: color.white,
    transform: [{ rotate: '-50deg' }],
  },
});

const styles = StyleSheet.create({
  root: { flex: 1, paddingTop: 4 },
  deck: { flex: 1, paddingHorizontal: 12 },
  cardArea: { flex: 1 },
  cardSlot: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  overlay: { position: 'absolute', top: 30 },
  overlayLeft: { left: 30 },
  overlayRight: { right: 30 },
  badge: {
    borderWidth: 4,
    borderRadius: radius.md,
    paddingVertical: 7,
    paddingHorizontal: 16,
    transform: [{ rotate: '-11deg' }],
  },
  take: { borderColor: color.accent, backgroundColor: 'rgba(210,113,142,0.16)' },
  skip: { borderColor: color.ink, backgroundColor: 'rgba(39,33,40,0.12)' },
  badgeText: { fontFamily: font.display, letterSpacing: -0.5, fontSize: 26 },
  takeText: { color: color.accentDeep },
  skipText: { color: color.ink },
  controls: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 22,
    paddingVertical: 16,
  },
  action: {
    width: 62,
    height: 62,
    borderRadius: 31,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.card,
  },
  skipBtn: { backgroundColor: color.surface, borderWidth: 1.5, borderColor: color.line },
  takeBtn: { backgroundColor: color.accent },
  pressed: { transform: [{ scale: 0.92 }] },
  hint: { fontFamily: font.medium, fontSize: 12, color: color.muted, minWidth: 110, textAlign: 'center' },
  endOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    padding: 32,
    gap: 8,
  },
  endTitle: { fontSize: 22, fontFamily: font.display, letterSpacing: -0.5, color: color.ink },
  endBody: {
    fontSize: 15,
    fontFamily: font.regular,
    color: color.muted,
    textAlign: 'center',
    lineHeight: 22,
    maxWidth: 260,
  },
});
