import { Ionicons } from '@expo/vector-icons';
import { memo, useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Extrapolation,
  interpolate,
  interpolateColor,
  runOnJS,
  useAnimatedRef,
  useAnimatedScrollHandler,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  type SharedValue,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { color, font, radius, space } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';
import { Img, prefetchImages } from '../ui/Img';

export interface SlotReelProps {
  label: string; // «Верх»
  items: WardrobeItem[]; // eligible garments of this bucket
  selectedId: number | null; // garment currently occupying the slot (parent-owned local state)
  emptyAction?: { label: string; onPress: () => void } | null; // ghost chip when items is empty
  /** Fired when the centered cell changes: item, or null for the «пусто» cell. LOCAL only —
   * nothing hits the server until the explicit «Сохранить образ» button (owner 2026-07-23). */
  onSelect: (item: WardrobeItem | null) => void;
}

const TILE_W = 88;
const TILE_H = 110;
const GAP = 10;
const STEP = TILE_W + GAP; // 98 — snap interval
const CHANNEL_H = 128;
const DETENT_DEADZONE = 0.15;
const TICK_THROTTLE_MS = 60;

/** Рулетка «позиция = выбор» (owner 2026-07-23, замена окна-пейлайна): что стоит в центре —
 * то и в слоте. Позиция 0 — «пусто». Скролл двигает выбор локально (сцена обновляется вживую);
 * сервер трогает только кнопка «Сохранить образ» на экране. Подсветка центра — рамка на САМОЙ
 * ячейке (масштабируется вместе с ней — фото не может вылезти за границу, прошлый баг окна). */

interface CellProps {
  index: number;
  item: WardrobeItem | null; // null → «пусто»-ячейка (позиция 0)
  scrollX: SharedValue<number>;
  reduceMotion: boolean;
  onPress: (index: number) => void;
}

const ReelCell = memo(function ReelCell({ index, item, scrollX, reduceMotion, onPress }: CellProps) {
  const drum = useAnimatedStyle(() => {
    const d = Math.min(Math.abs(scrollX.value / STEP - index), 1);
    if (reduceMotion) {
      return {
        opacity: 1,
        transform: [],
        borderColor: interpolateColor(d, [0, 0.5], [color.accentDeep, 'rgba(168,66,95,0)']),
      };
    }
    return {
      opacity: interpolate(d, [0, 1], [1, 0.78], Extrapolation.CLAMP),
      borderColor: interpolateColor(d, [0, 0.5], [color.accentDeep, 'rgba(168,66,95,0)']),
      transform: [
        { scale: interpolate(d, [0, 1], [1.04, 0.92], Extrapolation.CLAMP) },
        { translateY: interpolate(d, [0, 1], [-2, 0], Extrapolation.CLAMP) },
      ],
    };
  });

  return (
    <Animated.View style={[styles.cell, drum]}>
      <Pressable
        onPress={() => onPress(index)}
        style={styles.cellPress}
        accessibilityRole="button"
        accessibilityLabel={item == null ? 'Оставить слот пустым' : `Выбрать: ${item.title ?? 'вещь'}`}
      >
        {item == null ? (
          <View style={styles.emptyCell}>
            <Ionicons name="close-circle-outline" size={20} color={color.muted} />
            <Text style={styles.emptyCellText}>без вещи</Text>
          </View>
        ) : (
          <View style={styles.garmentCell}>
            <Img
              uri={item.photo}
              style={[styles.photo, item.given_away ? styles.photoGiven : null]}
              contentFit={item.has_cutout ? 'contain' : 'cover'}
              recyclingKey={`reel-${item.id}-${item.photo}`}
            />
            {item.given_away ? (
              <View style={styles.givenChip} pointerEvents="none">
                <Text style={styles.givenChipText}>Отдана</Text>
              </View>
            ) : null}
          </View>
        )}
      </Pressable>
    </Animated.View>
  );
});

export function SlotReel({ label, items, selectedId, emptyAction, onSelect }: SlotReelProps) {
  const reduceMotion = useReducedMotion();
  const scrollRef = useAnimatedRef<Animated.ScrollView>();
  const scrollX = useSharedValue(0);
  const [channelW, setChannelW] = useState(0);
  const [centeredIdx, setCenteredIdx] = useState(() => {
    const i = items.findIndex((it) => it.id === selectedId);
    return i >= 0 ? i + 1 : 0;
  });
  const lastTickAt = useRef(0);
  const suppressUntil = useRef(0); // programmatic scrolls (mount/resync) must not tick/select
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

  useEffect(() => {
    prefetchImages(items.map((i) => i.photo));
  }, [items]);

  // Detent: nearest index with a deadzone; the centered cell IS the selection.
  const onDetent = (idx: number) => {
    const now = Date.now();
    if (now < suppressUntil.current) {
      setCenteredIdx(idx);
      return;
    }
    setCenteredIdx(idx);
    if (now - lastTickAt.current >= TICK_THROTTLE_MS) {
      lastTickAt.current = now;
      haptics.tick();
    }
    onSelect(idx === 0 ? null : (items[idx - 1] ?? null));
  };

  const nearest = useSharedValue(0);
  const onScroll = useAnimatedScrollHandler({
    onScroll: (e) => {
      scrollX.value = e.contentOffset.x;
      const raw = e.contentOffset.x / STEP;
      const cand = Math.round(raw);
      if (cand !== nearest.value && Math.abs(raw - cand) < 0.5 - DETENT_DEADZONE) {
        nearest.value = cand;
        runOnJS(onDetent)(Math.max(0, Math.min(cand, items.length)));
      }
    },
  });

  // Initial position: stand on the selected garment once BOTH the channel and the content are
  // measured. Mid-life resync не нужен: selectedId меняет только сама рулетка (mode-свап
  // пересоздаёт её через key).
  //
  // Раньше `scrollTo` шёл по одному `onLayout` канала. На Android прокрутка до раскладки
  // содержимого молча игнорируется, а паддинги канала (`sidePad` зависит от `channelW`) приходят
  // следующим проходом раскладки, и цель в конце длинной полки была недостижима: рулетка стояла
  // на «пусто», хотя состояние уже держало вещь, и в шапке стояло её имя (владелец 08.10,
  // «Примерить в гардеробе» с образа канала: новые вещи ложатся в хвост полок). Повторяем, пока
  // цель не станет достижимой по ширине содержимого.
  const initialIdx = useRef(centeredIdx);
  const positioned = useRef(false);
  const [contentW, setContentW] = useState(0);
  useEffect(() => {
    if (positioned.current || channelW === 0 || contentW === 0) return;
    const x = initialIdx.current * STEP;
    if (x > contentW - channelW + 1) return; // содержимое ещё без паддингов: ждём следующий размер
    positioned.current = true;
    if (x === 0) return; // «пусто» и так в центре
    suppressUntil.current = Date.now() + 400;
    scrollRef.current?.scrollTo({ x, animated: false });
  }, [channelW, contentW, scrollRef]);

  const assistScroll = (index: number) => {
    if (screenReader.current) {
      // Discrete a11y path: a tap selects outright (spinning a reel blind is meaningless).
      setCenteredIdx(index);
      onSelect(index === 0 ? null : (items[index - 1] ?? null));
    }
    scrollRef.current?.scrollTo({ x: index * STEP, animated: true });
  };

  const sidePad = Math.max(0, (channelW - TILE_W) / 2);
  const centeredItem = centeredIdx > 0 ? items[centeredIdx - 1] : null;

  return (
    <View style={styles.block}>
      <View style={styles.head}>
        <Text style={styles.label}>{label}</Text>
        <Text style={styles.centeredTitle} numberOfLines={1}>
          {centeredItem ? (centeredItem.title ?? '') : 'пусто'}
        </Text>
      </View>

      {items.length === 0 ? (
        <View style={styles.emptyChannel}>
          <View style={styles.emptyDashTile}>
            <Ionicons name="shirt-outline" size={22} color={color.muted} style={styles.ghostIcon} />
          </View>
          {emptyAction ? (
            <Pressable
              onPress={emptyAction.onPress}
              style={styles.ghostChip}
              accessibilityRole="button"
              accessibilityLabel={emptyAction.label}
            >
              <Text style={styles.ghostChipText}>{emptyAction.label}</Text>
            </Pressable>
          ) : (
            <Text style={styles.emptyHint}>Нет вещей в этой категории</Text>
          )}
        </View>
      ) : (
        <View
          style={styles.channel}
          onLayout={(e) => setChannelW(Math.round(e.nativeEvent.layout.width))}
        >
          <Animated.ScrollView
            ref={scrollRef}
            horizontal
            showsHorizontalScrollIndicator={false}
            snapToInterval={STEP}
            decelerationRate="fast"
            onScroll={onScroll}
            scrollEventThrottle={16}
            onContentSizeChange={(w) => setContentW(Math.round(w))}
            contentContainerStyle={[styles.reelContent, { paddingHorizontal: sidePad }]}
          >
            <ReelCell
              index={0}
              item={null}
              scrollX={scrollX}
              reduceMotion={reduceMotion}
              onPress={assistScroll}
            />
            {items.map((it, i) => (
              <ReelCell
                key={it.id}
                index={i + 1}
                item={it}
                scrollX={scrollX}
                reduceMotion={reduceMotion}
                onPress={assistScroll}
              />
            ))}
          </Animated.ScrollView>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  block: { gap: 8 },
  head: {
    flexDirection: 'row',
    alignItems: 'baseline',
    gap: 10,
    paddingHorizontal: space.gutter,
  },
  label: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  centeredTitle: { flex: 1, fontFamily: font.regular, fontSize: 13, color: color.muted },
  channel: {
    height: CHANNEL_H,
    borderRadius: radius.md,
    backgroundColor: color.surfaceSunk,
    marginHorizontal: space.gutter,
    justifyContent: 'center',
  },
  reelContent: { alignItems: 'center', gap: GAP },
  cell: {
    width: TILE_W,
    height: TILE_H,
    borderRadius: radius.md,
    borderWidth: 2,
    overflow: 'hidden',
    backgroundColor: color.surface,
  },
  cellPress: { flex: 1 },
  emptyCell: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    backgroundColor: color.surfaceSunk,
  },
  emptyCellText: { fontFamily: font.medium, fontSize: 11, color: color.muted },
  garmentCell: { flex: 1 },
  photo: { width: '100%', height: '100%' },
  photoGiven: { opacity: 0.45 },
  givenChip: {
    position: 'absolute',
    bottom: 4,
    alignSelf: 'center',
    backgroundColor: 'rgba(39,33,40,0.82)',
    borderRadius: radius.sm,
    paddingVertical: 2,
    paddingHorizontal: 8,
    transform: [{ rotate: '-12deg' }],
  },
  givenChipText: { color: color.white, fontFamily: font.semibold, fontSize: 9, letterSpacing: 0.4 },
  emptyChannel: {
    height: CHANNEL_H,
    borderRadius: radius.md,
    backgroundColor: color.surfaceSunk,
    marginHorizontal: space.gutter,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 14,
  },
  emptyDashTile: {
    width: TILE_W,
    height: TILE_H,
    borderRadius: radius.md,
    borderWidth: 1.5,
    borderColor: color.line,
    borderStyle: 'dashed',
    alignItems: 'center',
    justifyContent: 'center',
  },
  ghostIcon: { opacity: 0.35 },
  ghostChip: {
    paddingVertical: 8,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: color.line,
  },
  ghostChipText: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
  emptyHint: { fontFamily: font.regular, fontSize: 14, color: color.muted },
});
