/* eslint-disable react-hooks/immutability -- Reanimated shared values (tx/ty) мутируются в
   ворклетах по замыслу; правило immutability не умеет моделировать мутацию на UI-потоке
   (тот же дисклеймер, что у `feed/SwipeDeck`). */
import { Ionicons } from '@expo/vector-icons';
import type { ReactNode } from 'react';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  interpolate,
  ReduceMotion,
  runOnJS,
  type SharedValue,
  useAnimatedStyle,
  useSharedValue,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { bandThemeFor, blurhashBandLuma } from '../../lib/bandLuma';
import { DwellClock } from '../../lib/feedSignals';
import { haptics } from '../../lib/haptics';
import { deckControlsGap } from '../../lib/narrowLayout';
import { productBlurhashes } from '../../lib/shopCard';
import { formatRub } from '../../lib/shopScreen';
import { color, font, radius, shadow } from '../../theme';
import type { ShopProductCard } from '../../types/shop';
import { prefetchImages } from '../ui/Img';
import { ShopSwipeCard } from './ShopSwipeCard';

/**
 * Колода SWAP Shop (кадр 7). Та же механика, что у `feed/SwipeDeck` (пружина, порог коммита,
 * детент, стопка из двух карточек с общим `dragProgress`), но без всего, что в Shop не живёт:
 * корешка «Хочу забрать», нуджа бота, второго экрана карточки, примерки и чипа хозяйки. Правый
 * свайп = сохранить (бесплатно, без корешка, D-0.21), левый = скрыть на 7 дней (D-0.9).
 *
 * Тапы: по чипу магазина — экран магазина (фрейм из `SwipeCard.onStoreFrame`, проверяется ДО
 * инфо-полосы, как чип хозяйки в общей деке); по инфо-полосе карточки — экран товара (та же ручка
 * «подробнее», что у вещи; фрейм приходит из `SwipeCard.onInfoLayout`); по фото — листание
 * кадров, а при одном кадре тоже экран товара. Скринридер: действия «Сохранить», «Мимо»,
 * «Подробнее», «Магазин».
 *
 * Отдельная дека, а не `renderCard` в общей: у общей 800 строк логики вещи, а Shop нужны только
 * жесты. Карточку рисует `ShopSwipeCard` = `SwipeCard kind="product"`.
 */

export type ShopSwipeDirection = 'take' | 'skip';
type Frame = { x: number; y: number; w: number; h: number };

interface Props {
  products: ShopProductCard[];
  /** `dwellMs` — время видимости верхней карточки без пауз (для `client:shop_swipe_left`). */
  onSwipe?: (product: ShopProductCard, dir: ShopSwipeDirection, dwellMs: number) => void;
  onPress?: (product: ShopProductCard) => void;
  /** Тап по чипу магазина на карточке → экран магазина (`ShopStore {id: product.store.id}`). */
  onStorePress?: (product: ShopProductCard) => void;
  /** Колода близка к концу — экран догружает следующую страницу. */
  onNeedMore?: () => void;
  /** Что рисовать, когда карточки кончились (кадр 11). */
  endOverlay?: ReactNode;
  /** Внешняя пауза dwell-часов: фон приложения, лента не в фокусе, шторка поверх колоды. */
  paused?: boolean;
}

const SPRING = { damping: 18, stiffness: 170, reduceMotion: ReduceMotion.System };
const FLING_MS = 230;
const PREFETCH_AT = 5;
const PREFETCH_CARDS = 3;
const DECK_PAD_H = 12;
const INFO_SLOP = 6;
/** Слоп чипа магазина: как у чипа хозяйки в общей деке (28 pt + 2×9 ≈ 46, тап-таргет ≥ 44). */
const STORE_SLOP_X = 6;
const STORE_SLOP_Y = 9;

interface CardHandle {
  fling: (dir: ShopSwipeDirection) => void;
}

function inFrame(f: Frame, x: number, y: number, slopX: number, slopY: number = slopX): boolean {
  'worklet';
  return f.w > 0 && x >= f.x - slopX && x <= f.x + f.w + slopX && y >= f.y - slopY && y <= f.y + f.h + slopY;
}

const Card = forwardRef<
  CardHandle,
  {
    product: ShopProductCard;
    active: boolean;
    onSwiped: (d: ShopSwipeDirection) => void;
    onPress?: (p: ShopProductCard) => void;
    onStorePress?: (p: ShopProductCard) => void;
    dragProgress: SharedValue<number>;
  }
>(function Card({ product, active, onSwiped, onPress, onStorePress, dragProgress }, ref) {
  const { width } = useWindowDimensions();
  const offX = width * 1.4;
  const threshold = width * 0.25;
  const tx = useSharedValue(0);
  const ty = useSharedValue(0);
  const cardW = useSharedValue(width);
  const crossed = useSharedValue(false);
  const [photoIndex, setPhotoIndex] = useState(0);
  const photoCount = product.pictures.length;

  const stepPhoto = useCallback(
    (delta: number) => {
      setPhotoIndex((i) => Math.min(Math.max(i + delta, 0), Math.max(photoCount - 1, 0)));
    },
    [photoCount],
  );
  const open = useCallback(() => onPress?.(product), [onPress, product]);
  const detent = useCallback(() => haptics.tick(), []);

  const infoFrame = useSharedValue<Frame>({ x: 0, y: 0, w: 0, h: 0 });
  const onInfoLayout = useCallback(
    (f: Frame) => {
      infoFrame.value = f;
    },
    [infoFrame],
  );
  // Чип магазина — первый в нижнем ряду чипов карточки; его фрейм меряет `CardChrome` и отдаёт
  // через `SwipeCard.onStoreFrame`, тап по нему ловит жест деки (как чип хозяйки в общей деке).
  const hasStore = !!onStorePress;
  const openStore = useCallback(() => onStorePress?.(product), [onStorePress, product]);
  const storeFrame = useSharedValue<Frame>({ x: 0, y: 0, w: 0, h: 0 });
  const onStoreFrame = useCallback(
    (f: Frame) => {
      storeFrame.value = f;
    },
    [storeFrame],
  );

  // Тема подписи по blurhash'у текущего кадра — как в общей деке, один мемо на три тона.
  const { bandTheme, topTone, pillTone } = useMemo(() => {
    const hash = productBlurhashes(product)[photoIndex] ?? null;
    return {
      bandTheme: bandThemeFor(blurhashBandLuma(hash)),
      topTone: bandThemeFor(blurhashBandLuma(hash, 0, 1, 0.16)),
      pillTone: bandThemeFor(blurhashBandLuma(hash, 0.62, 1, 1, 0.7)),
    };
  }, [product, photoIndex]);

  const fling = useCallback(
    (dir: ShopSwipeDirection) => {
      dragProgress.value = withTiming(1, { duration: FLING_MS, reduceMotion: ReduceMotion.System });
      tx.value = withTiming(
        dir === 'take' ? offX : -offX,
        { duration: FLING_MS, reduceMotion: ReduceMotion.System },
        (finished) => {
          if (finished) runOnJS(onSwiped)(dir);
        },
      );
    },
    [tx, offX, onSwiped, dragProgress],
  );
  useImperativeHandle(ref, () => ({ fling }), [fling]);

  const pan = Gesture.Pan()
    .enabled(active)
    .maxPointers(1)
    .onBegin(() => {
      crossed.value = false;
    })
    .onUpdate((e) => {
      tx.value = e.translationX;
      ty.value = e.translationY;
      dragProgress.value = Math.min(Math.abs(e.translationX) / threshold, 1);
      const past = Math.abs(e.translationX) > threshold;
      if (past && !crossed.value) {
        crossed.value = true;
        runOnJS(detent)();
      } else if (!past && crossed.value && Math.abs(e.translationX) < threshold * 0.72) {
        crossed.value = false;
      }
    })
    .onEnd((e) => {
      const past = Math.abs(e.translationX) > threshold || Math.abs(e.velocityX) > 800;
      if (past) {
        const dir: ShopSwipeDirection = e.translationX > 0 ? 'take' : 'skip';
        dragProgress.value = withTiming(1, { duration: FLING_MS, reduceMotion: ReduceMotion.System });
        tx.value = withTiming(
          dir === 'take' ? offX : -offX,
          { duration: FLING_MS, reduceMotion: ReduceMotion.System },
          (finished) => {
            if (finished) runOnJS(onSwiped)(dir);
          },
        );
      } else {
        crossed.value = false;
        dragProgress.value = withSpring(0, SPRING);
        tx.value = withSpring(0, SPRING);
        ty.value = withSpring(0, SPRING);
      }
    });

  const tap = Gesture.Tap()
    .enabled(active)
    .maxDuration(250)
    .onEnd((e, success) => {
      if (!success) return;
      // Чип магазина — внутри инфо-полосы, поэтому проверяется ДО неё.
      if (hasStore && inFrame(storeFrame.value, e.x, e.y, STORE_SLOP_X, STORE_SLOP_Y)) {
        runOnJS(openStore)();
        return;
      }
      if (inFrame(infoFrame.value, e.x, e.y, INFO_SLOP) || photoCount <= 1) {
        runOnJS(open)();
        return;
      }
      runOnJS(stepPhoto)(e.x < cardW.value / 2 ? -1 : 1);
    });

  const cardStyle = useAnimatedStyle(() => {
    if (!active) {
      return {
        transform: [
          { translateY: withSpring(interpolate(dragProgress.value, [0, 1], [8, 2]), SPRING) },
          { scale: withSpring(interpolate(dragProgress.value, [0, 1], [0.96, 0.99]), SPRING) },
        ],
      };
    }
    return {
      transform: [
        { translateX: tx.value },
        { translateY: ty.value },
        { rotate: `${interpolate(tx.value, [-width, 0, width], [-10, 0, 10])}deg` },
        { scale: withSpring(1, SPRING) },
      ],
    };
  }, [active, width]);
  const takeOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [0, threshold], [0, 1], 'clamp') : 0,
  }));
  const skipOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [-threshold, 0], [1, 0], 'clamp') : 0,
  }));

  const a11yLabel = `${product.title}, ${formatRub(product.price)}, ${product.store.name}`;

  return (
    <GestureDetector gesture={Gesture.Race(pan, tap)}>
      <Animated.View
        style={[styles.cardSlot, cardStyle]}
        pointerEvents={active ? 'auto' : 'none'}
        onLayout={(e) => {
          cardW.value = e.nativeEvent.layout.width;
        }}
        accessible={active}
        accessibilityLabel={active ? a11yLabel : undefined}
        accessibilityActions={
          active
            ? [
                { name: 'take', label: 'Сохранить' },
                { name: 'skip', label: 'Мимо' },
                { name: 'open', label: 'Подробнее' },
                ...(hasStore ? [{ name: 'store', label: `Магазин ${product.store.name}` }] : []),
              ]
            : undefined
        }
        onAccessibilityAction={(e) => {
          switch (e.nativeEvent.actionName) {
            case 'take':
              fling('take');
              return;
            case 'skip':
              fling('skip');
              return;
            case 'open':
              open();
              return;
            case 'store':
              openStore();
              return;
            default:
              return;
          }
        }}
      >
        <ShopSwipeCard
          product={product}
          photoIndex={photoIndex}
          active={active}
          bandTheme={bandTheme}
          tone={topTone}
          pillTone={pillTone}
          onInfoLayout={onInfoLayout}
          onStoreFrame={hasStore ? onStoreFrame : undefined}
        />
        <Animated.View style={[styles.overlay, styles.overlayLeft, takeOpacity]} pointerEvents="none">
          <View style={[styles.badge, styles.take]}>
            <Text style={[styles.badgeText, styles.takeText]}>ХОЧУ</Text>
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
});

export function ShopSwipeDeck({
  products,
  onSwipe,
  onPress,
  onStorePress,
  onNeedMore,
  endOverlay,
  paused,
}: Props) {
  const [cursor, setCursor] = useState(0);
  const dragProgress = useSharedValue(0);
  const activeRef = useRef<CardHandle>(null);
  const current = products[cursor];
  const next = products[cursor + 1];
  const { width: winW } = useWindowDimensions();
  const controlsGap = deckControlsGap(winW);

  // Dwell верхней карточки с паузами: фон приложения / лента не в фокусе / шторка поверх.
  const clock = useRef<{ id: number; clock: DwellClock } | null>(null);
  const currentId = current?.id;
  const dwellPaused = paused ?? false;
  useEffect(() => {
    if (currentId != null && clock.current?.id !== currentId) {
      clock.current = { id: currentId, clock: new DwellClock(dwellPaused) };
    } else {
      clock.current?.clock.setPaused(dwellPaused);
    }
  }, [currentId, dwellPaused]);

  useEffect(() => {
    if (onNeedMore && products.length - cursor <= PREFETCH_AT) onNeedMore();
  }, [cursor, products.length, onNeedMore]);

  // Прогрев кэша: все кадры текущей и следующей, первый кадр ещё трёх.
  useEffect(() => {
    const warm = new Set<string>();
    for (const p of [products[cursor], products[cursor + 1]]) p?.pictures.forEach((u) => warm.add(u));
    for (let i = cursor + 1; i <= cursor + PREFETCH_CARDS && i < products.length; i++) {
      const first = products[i]?.pictures[0];
      if (first) warm.add(first);
    }
    prefetchImages([...warm]);
  }, [cursor, products]);

  const onSwiped = useCallback(
    (dir: ShopSwipeDirection) => {
      const product = products[cursor];
      if (product) {
        // Сохранить — решение с весом, мимо — без трения (та же грамматика, что у вещей).
        if (dir === 'take') haptics.commit();
        else haptics.tick();
        const rec = clock.current;
        const dwellMs = rec && rec.id === product.id ? rec.clock.elapsedMs() : 0;
        onSwipe?.(product, dir, dwellMs);
      }
      dragProgress.value = 0;
      setCursor((c) => c + 1);
    },
    [products, cursor, onSwipe, dragProgress],
  );

  if (!current) {
    return (
      <View style={styles.root}>
        <View style={styles.deck}>
          <View style={styles.cardArea}>{endOverlay}</View>
        </View>
      </View>
    );
  }

  return (
    <View style={styles.root}>
      <View style={styles.deck}>
        <View style={styles.cardArea}>
          {next ? (
            <Card key={next.id} product={next} active={false} onSwiped={onSwiped} dragProgress={dragProgress} />
          ) : null}
          <Card
            key={current.id}
            ref={activeRef}
            product={current}
            active
            onSwiped={onSwiped}
            onPress={onPress}
            onStorePress={onStorePress}
            dragProgress={dragProgress}
          />
        </View>
      </View>
      <View style={[styles.controls, { gap: controlsGap }]}>
        <Pressable
          onPress={() => activeRef.current?.fling('skip')}
          style={({ pressed }) => [styles.action, styles.skipBtn, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityLabel="Пропустить"
        >
          <Ionicons name="close" size={28} color={color.ink} />
        </Pressable>
        <Pressable
          onPress={() => activeRef.current?.fling('take')}
          style={({ pressed }) => [styles.action, styles.takeBtn, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityLabel="Сохранить"
        >
          <Ionicons name="heart" size={30} color={color.white} />
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingTop: 4, paddingBottom: 8 },
  deck: { flex: 1, paddingHorizontal: DECK_PAD_H, paddingBottom: 38 },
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
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 12,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 96,
    zIndex: 5,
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
  takeBtn: { width: 68, height: 68, borderRadius: 34, backgroundColor: color.accent },
  pressed: { transform: [{ scale: 0.92 }] },
});
