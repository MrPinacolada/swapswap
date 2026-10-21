/**
 * «Какие цвета твои?» рулеткой (владелец 21.10: веер неудобный, сетка скучная и не говорит, что
 * больше трёх нельзя). Механика та же, что у `SlotReel` в композере образов: что стоит в центре,
 * то и под пальцем, щелчок хаптики на каждом шаге. Второй жестовый словарь не заводим.
 *
 * Сверху — три слота: видно, сколько можно взять и что уже взято; тап по слоту снимает цвет. Под
 * рулеткой — «Взять» / «Убрать». Слоты заняты — кнопка так и говорит, а лишний тап встряхивает
 * слоты: снимать там.
 */
import { Ionicons } from '@expo/vector-icons';
import { memo, useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Extrapolation,
  interpolate,
  interpolateColor,
  ReduceMotion,
  runOnJS,
  type SharedValue,
  useAnimatedRef,
  useAnimatedScrollHandler,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withSequence,
  withTiming,
  ZoomIn,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { font } from '../../theme';
import type { StyleOption } from '../../types/style';

const ACCENT = '#9b3a57';
const INK = '#272128';
const MUTED = '#6b5e64';
const LINE = 'rgba(39,33,40,0.12)';
const TILE_W = 76;
const TILE_H = 104;
const GAP = 12;
const STEP = TILE_W + GAP;
const DETENT_DEADZONE = 0.15;
const TICK_THROTTLE_MS = 60;
/** Рулетка во всю ширину: экран мудборда держит поля по 24. */
const BLEED = 24;

interface Props {
  options: StyleOption[];
  selected: string[];
  max: number;
  onToggle: (key: string) => void;
}

export function ColorReel({ options, selected, max, onToggle }: Props) {
  const reduceMotion = useReducedMotion();
  const scrollRef = useAnimatedRef<Animated.ScrollView>();
  const scrollX = useSharedValue(0);
  const nearest = useSharedValue(0);
  const shake = useSharedValue(0);
  const [channelW, setChannelW] = useState(0);
  const [center, setCenter] = useState(0);
  const lastTickAt = useRef(0);
  const screenReader = useRef(false);

  useEffect(() => {
    let alive = true;
    void AccessibilityInfo.isScreenReaderEnabled().then((v) => {
      if (alive) screenReader.current = v;
    });
    const sub = AccessibilityInfo.addEventListener('screenReaderChanged', (v) => {
      screenReader.current = v;
    });
    return () => {
      alive = false;
      sub.remove();
    };
  }, []);

  const onDetent = (i: number) => {
    setCenter(i);
    const now = Date.now();
    if (now - lastTickAt.current >= TICK_THROTTLE_MS) {
      lastTickAt.current = now;
      haptics.tick();
    }
  };
  const last = options.length - 1;
  const onScroll = useAnimatedScrollHandler({
    onScroll: (e) => {
      scrollX.value = e.contentOffset.x;
      const raw = e.contentOffset.x / STEP;
      const cand = Math.round(raw);
      if (cand !== nearest.value && Math.abs(raw - cand) < 0.5 - DETENT_DEADZONE) {
        nearest.value = cand;
        runOnJS(onDetent)(Math.max(0, Math.min(cand, last)));
      }
    },
  });

  const full = selected.length >= max;
  const toggle = (key: string) => {
    if (!selected.includes(key) && full) {
      haptics.oops();
      if (!reduceMotion) {
        shake.value = withSequence(
          withTiming(-7, { duration: 50 }),
          withTiming(7, { duration: 80 }),
          withTiming(-5, { duration: 80 }),
          withTiming(0, { duration: 60 }),
        );
      }
      return;
    }
    haptics.commit();
    onToggle(key);
  };

  const current = options[center];
  const on = current != null && selected.includes(current.key);
  const press = (i: number) => {
    const o = options[i];
    if (!o) return;
    // Скринридер: крутить барабан вслепую бессмысленно — тап берёт сразу.
    if (i === center || screenReader.current) toggle(o.key);
    if (i !== center) scrollRef.current?.scrollTo({ x: i * STEP, animated: true });
  };

  const shakeStyle = useAnimatedStyle(() => ({ transform: [{ translateX: shake.value }] }));
  const sidePad = Math.max(0, (channelW - TILE_W) / 2);

  return (
    <View style={styles.root}>
      <Animated.View style={[styles.slots, shakeStyle]}>
        {Array.from({ length: max }, (_, i) => {
          const o = options.find((x) => x.key === selected[i]);
          if (!o) {
            return (
              <View key={`empty-${i}`} style={styles.slot}>
                <View style={[styles.slotSwatch, styles.slotEmpty]}>
                  <Text style={styles.slotNum}>{i + 1}</Text>
                </View>
                <Text style={[styles.slotName, styles.slotNameEmpty]}>свободно</Text>
              </View>
            );
          }
          return (
            <Animated.View
              key={o.key}
              entering={ZoomIn.duration(200).reduceMotion(ReduceMotion.System)}
              style={styles.slot}
            >
              <Pressable
                onPress={() => {
                  haptics.tick();
                  onToggle(o.key);
                }}
                hitSlop={6}
                accessibilityRole="button"
                accessibilityLabel={`Убрать ${o.label}`}
              >
                <View style={[styles.slotSwatch, { backgroundColor: o.hex ?? '#ccc' }]} />
                <View style={styles.slotX}>
                  <Ionicons name="close" size={12} color="#ffffff" />
                </View>
              </Pressable>
              <Text style={styles.slotName} numberOfLines={1}>
                {o.label}
              </Text>
            </Animated.View>
          );
        })}
      </Animated.View>

      <Text style={styles.centerName} numberOfLines={1} accessibilityLiveRegion="polite">
        {current?.label ?? ''}
      </Text>

      <View style={styles.channel} onLayout={(e) => setChannelW(Math.round(e.nativeEvent.layout.width))}>
        <Animated.ScrollView
          ref={scrollRef}
          horizontal
          showsHorizontalScrollIndicator={false}
          snapToInterval={STEP}
          decelerationRate="fast"
          onScroll={onScroll}
          scrollEventThrottle={16}
          contentContainerStyle={[styles.reelContent, { paddingHorizontal: sidePad }]}
        >
          {options.map((o, i) => (
            <ReelTile
              key={o.key}
              index={i}
              option={o}
              on={selected.includes(o.key)}
              scrollX={scrollX}
              reduceMotion={reduceMotion}
              onPress={press}
            />
          ))}
        </Animated.ScrollView>
      </View>

      <Pressable
        onPress={() => current && toggle(current.key)}
        accessibilityRole="button"
        style={({ pressed }) => [
          styles.take,
          on ? styles.takeOff : full ? styles.takeFull : null,
          pressed && styles.pressed,
        ]}
      >
        <Ionicons
          name={on ? 'remove' : full ? 'lock-closed-outline' : 'add'}
          size={18}
          color={on || full ? MUTED : '#ffffff'}
        />
        <Text style={[styles.takeText, (on || full) && styles.takeTextMuted]}>
          {on ? 'Убрать' : full ? 'Три выбраны · сними один' : 'Взять'}
        </Text>
      </Pressable>
    </View>
  );
}

const ReelTile = memo(function ReelTile({
  index,
  option,
  on,
  scrollX,
  reduceMotion,
  onPress,
}: {
  index: number;
  option: StyleOption;
  on: boolean;
  scrollX: SharedValue<number>;
  reduceMotion: boolean;
  onPress: (index: number) => void;
}) {
  const drum = useAnimatedStyle(() => {
    const d = Math.min(Math.abs(scrollX.value / STEP - index), 1);
    // Рамка лежит прямо на краю плитки, без зазора (владелец 21.10); у остальных — тонкая обводка,
    // чтобы светлые цвета не терялись на бумаге.
    const ring = interpolateColor(d, [0, 0.5], [ACCENT, LINE]);
    if (reduceMotion) return { borderColor: ring, transform: [] };
    return {
      borderColor: ring,
      opacity: interpolate(d, [0, 1], [1, 0.82], Extrapolation.CLAMP),
      transform: [{ scale: interpolate(d, [0, 1], [1.12, 0.9], Extrapolation.CLAMP) }],
    };
  });
  return (
    <Animated.View style={[styles.tile, { backgroundColor: option.hex ?? '#ccc' }, drum]}>
      <Pressable
        onPress={() => onPress(index)}
        accessibilityRole="checkbox"
        accessibilityState={{ checked: on }}
        accessibilityLabel={option.label}
        style={styles.tilePress}
      >
        {on ? (
          <View style={styles.tileCheck}>
            <Ionicons name="checkmark" size={14} color="#ffffff" />
          </View>
        ) : null}
      </Pressable>
    </Animated.View>
  );
});

const styles = StyleSheet.create({
  root: { marginTop: 18 },
  slots: { flexDirection: 'row', justifyContent: 'center', gap: 22 },
  slot: { width: 72, alignItems: 'center', gap: 6 },
  slotSwatch: { width: 56, height: 56, borderRadius: 28, borderWidth: 1, borderColor: LINE },
  slotEmpty: {
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: 'rgba(39,33,40,0.28)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  slotNum: { fontFamily: font.semibold, fontSize: 15, color: 'rgba(39,33,40,0.4)' },
  slotX: {
    position: 'absolute',
    top: -2,
    right: -2,
    width: 20,
    height: 20,
    borderRadius: 10,
    backgroundColor: INK,
    alignItems: 'center',
    justifyContent: 'center',
  },
  slotName: { fontFamily: font.semibold, fontSize: 12, color: INK },
  slotNameEmpty: { fontFamily: font.regular, color: MUTED },
  centerName: {
    marginTop: 26,
    textAlign: 'center',
    fontFamily: font.display,
    fontSize: 22,
    lineHeight: 26,
    letterSpacing: -0.3,
    color: INK,
  },
  channel: { marginTop: 10, marginHorizontal: -BLEED, height: TILE_H + 36, justifyContent: 'center' },
  reelContent: { alignItems: 'center', gap: GAP },
  tile: { width: TILE_W, height: TILE_H, borderRadius: 20, borderWidth: 2.5, overflow: 'hidden' },
  tilePress: { flex: 1, alignItems: 'flex-end', padding: 6 },
  tileCheck: {
    width: 22,
    height: 22,
    borderRadius: 11,
    backgroundColor: INK,
    alignItems: 'center',
    justifyContent: 'center',
  },
  take: {
    marginTop: 6,
    alignSelf: 'center',
    minHeight: 44,
    paddingHorizontal: 22,
    borderRadius: 999,
    backgroundColor: ACCENT,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  takeOff: { backgroundColor: 'transparent', borderWidth: 1.5, borderColor: 'rgba(39,33,40,0.2)' },
  takeFull: { backgroundColor: '#ece0e5' },
  takeText: { fontFamily: font.semibold, fontSize: 15, color: '#ffffff' },
  takeTextMuted: { color: MUTED },
  pressed: { opacity: 0.75 },
});
