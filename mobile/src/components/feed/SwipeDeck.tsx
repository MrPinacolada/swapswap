import * as Haptics from 'expo-haptics';
import { useState } from 'react';
import { Animated, Dimensions, PanResponder, Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius, shadow } from '../../theme';
import type { FeedItem } from '../../types/item';
import { SwipeCard } from './SwipeCard';

const SCREEN_W = Dimensions.get('window').width;
const THRESHOLD = SCREEN_W * 0.28;

type Direction = 'take' | 'skip';

interface Props {
  items: FeedItem[];
  onSwipe?: (item: FeedItem, dir: Direction) => void;
}

export function SwipeDeck({ items, onSwipe }: Props) {
  const [index, setIndex] = useState(0);
  const [position] = useState(() => new Animated.ValueXY());

  const rotate = position.x.interpolate({
    inputRange: [-SCREEN_W, 0, SCREEN_W],
    outputRange: ['-9deg', '0deg', '9deg'],
  });
  const takeOpacity = position.x.interpolate({
    inputRange: [0, THRESHOLD],
    outputRange: [0, 1],
    extrapolate: 'clamp',
  });
  const skipOpacity = position.x.interpolate({
    inputRange: [-THRESHOLD, 0],
    outputRange: [1, 0],
    extrapolate: 'clamp',
  });

  const commit = (dir: Direction) => {
    const item = items[index];
    if (item) onSwipe?.(item, dir);
    position.setValue({ x: 0, y: 0 });
    setIndex((i) => i + 1);
  };

  const fling = (dir: Direction, dy = 0) => {
    if (index >= items.length) return;
    void Haptics.impactAsync(
      dir === 'take' ? Haptics.ImpactFeedbackStyle.Medium : Haptics.ImpactFeedbackStyle.Light,
    );
    Animated.timing(position, {
      toValue: { x: dir === 'take' ? SCREEN_W * 1.4 : -SCREEN_W * 1.4, y: dy },
      duration: 220,
      useNativeDriver: false,
    }).start(() => commit(dir));
  };

  const pan = PanResponder.create({
    onMoveShouldSetPanResponder: (_, g) => Math.abs(g.dx) > 6,
    onPanResponderMove: (_, g) => position.setValue({ x: g.dx, y: g.dy }),
    onPanResponderRelease: (_, g) => {
      if (g.dx > THRESHOLD) fling('take', g.dy);
      else if (g.dx < -THRESHOLD) fling('skip', g.dy);
      else Animated.spring(position, { toValue: { x: 0, y: 0 }, friction: 6, useNativeDriver: false }).start();
    },
  });

  if (index >= items.length) {
    return (
      <View style={styles.end}>
        <Text style={styles.endTitle}>Пока всё</Text>
        <Text style={styles.endBody}>Новые вещи появляются каждый день. Загляни позже.</Text>
      </View>
    );
  }

  const top = items[index];
  if (!top) return null; // unreachable (index < items.length above), but narrows the type
  const next = items[index + 1];
  const peek = items[index + 2];
  // Anti-flicker rules, all load-bearing:
  //  1. Every card is the SAME element type (Animated.View) keyed by item.id, so a promoted
  //     card's host view + already-decoded photo are REUSED, not remounted. (A View→Animated.View
  //     type change on promotion was remounting the image every swipe — that was the flicker.)
  //  2. SwipeCard stays the FIRST child of each card; the badges come after, so the photo node
  //     keeps its child slot across promotion and isn't remounted either.
  //  3. The next card rests at the top card's exact transform (no scale/offset), so promotion
  //     has nothing to "pop" from.
  return (
    <View style={styles.root}>
      <View style={styles.deck}>
        {peek ? (
          <Animated.View key={peek.id} pointerEvents="none" style={[styles.cardWrap, styles.peek]}>
            <SwipeCard item={peek} />
          </Animated.View>
        ) : null}
        {next ? (
          <Animated.View key={next.id} pointerEvents="none" style={styles.cardWrap}>
            <SwipeCard item={next} />
          </Animated.View>
        ) : null}
        <Animated.View
          key={top.id}
          {...pan.panHandlers}
          style={[
            styles.cardWrap,
            { transform: [{ translateX: position.x }, { translateY: position.y }, { rotate }] },
          ]}
        >
          <SwipeCard item={top} />
          <Animated.View style={[styles.badge, styles.take, { opacity: takeOpacity }]}>
            <Text style={[styles.badgeText, styles.takeText]}>БЕРУ</Text>
          </Animated.View>
          <Animated.View style={[styles.badge, styles.skip, { opacity: skipOpacity }]}>
            <Text style={[styles.badgeText, styles.skipText]}>МИМО</Text>
          </Animated.View>
        </Animated.View>
      </View>

      <View style={styles.controls}>
        <Pressable
          onPress={() => fling('skip')}
          style={({ pressed }) => [styles.action, styles.skipBtn, pressed && styles.pressed]}
          accessibilityLabel="Пропустить вещь"
        >
          <CrossGlyph />
        </Pressable>
        <Text style={styles.hint}>смахни или нажми</Text>
        <Pressable
          onPress={() => fling('take')}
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
  cardWrap: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, margin: 6 },
  peek: { transform: [{ scale: 0.95 }, { translateY: 14 }] },
  badge: {
    position: 'absolute',
    top: 30,
    zIndex: 2,
    borderWidth: 4,
    borderRadius: radius.md,
    paddingVertical: 7,
    paddingHorizontal: 16,
    transform: [{ rotate: '-11deg' }],
  },
  take: { right: 22, borderColor: color.accent, backgroundColor: 'rgba(210,113,142,0.16)' },
  skip: { left: 22, borderColor: color.ink, backgroundColor: 'rgba(39,33,40,0.12)' },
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
  end: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, gap: 8 },
  endTitle: { fontSize: 22, fontFamily: font.display, letterSpacing: -0.5, color: color.ink },
  endBody: { fontSize: 15, fontFamily: font.regular, color: color.muted, textAlign: 'center', lineHeight: 22, maxWidth: 260 },
});
