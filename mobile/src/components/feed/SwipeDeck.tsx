import * as Haptics from 'expo-haptics';
import { useCallback, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { Swiper, type SwiperCardRefType } from 'rn-swiper-list';

import { color, font, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';
import { SwipeCard } from './SwipeCard';

const PREFETCH_AT = 5; // pull the next page when this few cards remain

type Direction = 'take' | 'skip';

interface Props {
  items: FeedItem[];
  onSwipe?: (item: FeedItem, dir: Direction) => void;
  /** Right-swipe is gated on points: return false to bounce «беру» and surface the sheet. */
  canTake?: (item: FeedItem) => boolean;
  onInsufficient?: (item: FeedItem) => void;
  /** Fired as the deck nears its end so the screen can append the next cursor page. */
  onNeedMore?: () => void;
}

/**
 * Tinder-style deck on `rn-swiper-list` (Reanimated + gesture-handler → the whole gesture runs
 * on the UI thread, so fast swipes don't flicker). The ✕/✓ buttons drive the same ref methods;
 * an unaffordable «беру» swipes then springs back via `swipeBack()` + surfaces the sheet.
 */
export function SwipeDeck({ items, onSwipe, canTake, onInsufficient, onNeedMore }: Props) {
  const ref = useRef<SwiperCardRefType>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [done, setDone] = useState(false);
  const [doneAtLength, setDoneAtLength] = useState(0); // items.length when the deck was exhausted

  // The Swiper stays mounted; the end card is an overlay. If a new cursor page lands after we
  // hit the end (fast swipe outran the prefetch), items.length grows past doneAtLength and the
  // overlay hides — the deck resumes without remounting.
  const showEnd = done && items.length <= doneAtLength;

  const renderCard = useCallback((item: FeedItem) => <SwipeCard item={item} />, []);

  const onSwipeRight = useCallback(
    (index: number) => {
      const item = items[index];
      if (!item) return;
      if (canTake && !canTake(item)) {
        void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning);
        onInsufficient?.(item);
        ref.current?.swipeBack();
        return;
      }
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
      onSwipe?.(item, 'take');
    },
    [items, canTake, onInsufficient, onSwipe],
  );

  const onSwipeLeft = useCallback(
    (index: number) => {
      const item = items[index];
      if (!item) return;
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
      onSwipe?.(item, 'skip');
    },
    [items, onSwipe],
  );

  const onIndexChange = useCallback(
    (index: number) => {
      if (onNeedMore && items.length - index <= PREFETCH_AT) onNeedMore();
    },
    [items.length, onNeedMore],
  );

  const OverlayRight = useCallback(
    () => (
      <View style={[styles.overlay, styles.overlayRight]}>
        <View style={[styles.badge, styles.take]}>
          <Text style={[styles.badgeText, styles.takeText]}>БЕРУ</Text>
        </View>
      </View>
    ),
    [],
  );
  const OverlayLeft = useCallback(
    () => (
      <View style={[styles.overlay, styles.overlayLeft]}>
        <View style={[styles.badge, styles.skip]}>
          <Text style={[styles.badgeText, styles.skipText]}>МИМО</Text>
        </View>
      </View>
    ),
    [],
  );

  return (
    <View style={styles.root}>
      <View
        style={styles.deck}
        onLayout={(e) => setSize({ w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height })}
      >
        {size.h > 0 ? (
          <Swiper
            ref={ref}
            data={items}
            keyExtractor={(it) => it.id}
            renderCard={renderCard}
            cardStyle={{ width: size.w - 12, height: size.h - 12 }}
            onSwipeRight={onSwipeRight}
            onSwipeLeft={onSwipeLeft}
            onIndexChange={onIndexChange}
            onSwipedAll={() => {
              setDoneAtLength(items.length);
              setDone(true);
            }}
            disableTopSwipe
            disableBottomSwipe
            OverlayLabelRight={OverlayRight}
            OverlayLabelLeft={OverlayLeft}
          />
        ) : null}
        {showEnd ? (
          <View style={styles.endOverlay}>
            <Text style={styles.endTitle}>Пока всё</Text>
            <Text style={styles.endBody}>Новые вещи появляются каждый день. Загляни позже.</Text>
          </View>
        ) : null}
      </View>

      {showEnd ? null : (
        <View style={styles.controls}>
          <Pressable
            onPress={() => ref.current?.swipeLeft()}
            style={({ pressed }) => [styles.action, styles.skipBtn, pressed && styles.pressed]}
            accessibilityLabel="Пропустить вещь"
          >
            <CrossGlyph />
          </Pressable>
          <Text style={styles.hint}>смахни или нажми</Text>
          <Pressable
            onPress={() => ref.current?.swipeRight()}
            style={({ pressed }) => [styles.action, styles.takeBtn, pressed && styles.pressed]}
            accessibilityLabel="Беру вещь"
          >
            <CheckGlyph />
          </Pressable>
        </View>
      )}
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
  overlay: { flex: 1, padding: 30 },
  overlayRight: { alignItems: 'flex-start' },
  overlayLeft: { alignItems: 'flex-end' },
  badge: {
    borderWidth: 4,
    borderRadius: radius.md,
    paddingVertical: 7,
    paddingHorizontal: 16,
    transform: [{ rotate: '-11deg' }],
  },
  take: { borderColor: color.accent, backgroundColor: 'rgba(210,113,142,0.16)' },
  skip: { borderColor: color.ink, backgroundColor: 'rgba(39,33,40,0.12)' },
  badgeText: { fontSize: 28, fontFamily: font.display, letterSpacing: -0.5 },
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
    backgroundColor: color.bg,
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
