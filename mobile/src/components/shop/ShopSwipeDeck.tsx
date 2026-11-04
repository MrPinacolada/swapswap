/* eslint-disable react-hooks/immutability -- Reanimated shared values (tx/ty) мутируются в
   ворклетах по замыслу; правило immutability не умеет моделировать мутацию на UI-потоке
   (тот же дисклеймер, что у `feed/SwipeDeck`). */
import { Ionicons } from '@expo/vector-icons';
import type { ReactNode } from 'react';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react';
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

import { prepareProductPhotos } from '../../api/shop';
import { deckNeedsMore, deckTailView, DECK_TAIL_COPY } from '../../lib/deckTail';
import type { DeckTail } from '../../lib/deckTail';
import { deckEndEdge } from '../../lib/feedEvents';
import { CardAttention, SHOP_INFO_OPENED_MIN_MS } from '../../lib/feedSignals';
import type { CardAttentionSnapshot } from '../../lib/feedSignals';
import { haptics } from '../../lib/haptics';
import { deckControlsGap, tryOnHitWidth } from '../../lib/narrowLayout';
import { SHOP_PREFETCH_FRAMES } from '../../lib/shopCard';
import { formatRub } from '../../lib/shopScreen';
import { bannerTouch } from '../../store/bannerReveal';
import { color, font, radius, shadow } from '../../theme';
import type { ShopProductCard } from '../../types/shop';
import { prefetchImages } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';
import { ShopEmptyState } from './ShopEmptyState';
import { ShopSwipeCard } from './ShopSwipeCard';

/**
 * Колода SWAP Shop (кадр 7). Та же механика, что у `feed/SwipeDeck` (пружина, порог коммита,
 * детент, стопка из двух карточек с общим `dragProgress`), но без всего, что в Shop не живёт:
 * корешка «Хочу забрать», нуджа бота, второго экрана карточки и чипа хозяйки. Правый
 * свайп = сохранить (бесплатно, без корешка, D-0.21), левый = скрыть на 7 дней (D-0.9).
 *
 * Тапы: по пилюле «Try on» — примерка товара (05.10; зона та же, что в общей деке: пилюлю рисует
 * общий `CardChrome`, и стоит она там же; проверяется первой, иначе тап по ней листал бы фото);
 * по строке бренда — экран магазина (фрейм из `SwipeCard.onStoreFrame`, проверяется ДО
 * инфо-полосы, как чип хозяйки в общей деке); по инфо-полосе карточки — экран товара (та же ручка
 * «подробнее», что у вещи; фрейм приходит из `SwipeCard.onInfoLayout`); по фото — листание
 * кадров, а при одном кадре тоже экран товара. Скринридер: действия «Сохранить», «Мимо»,
 * «Подробнее», «Примерить», «Магазин».
 *
 * Отдельная дека, а не `renderCard` в общей: у общей 800 строк логики вещи, а Shop нужны только
 * жесты. Карточку рисует `ShopSwipeCard` = `SwipeCard kind="product"`.
 */

export type ShopSwipeDirection = 'take' | 'skip';

/** S-LOG + волна C: что дека собрала по верхней карточке к моменту решения (то же, что у деки
 * Даром, `feed/SwipeDeck.CardSignals`): время видимости, реальные смены кадра, зум и открытие
 * экрана товара. Позицию, сессию и `explore` добирает экран. */
export type ShopCardSignals = CardAttentionSnapshot;
type Frame = { x: number; y: number; w: number; h: number };

interface Props {
  products: ShopProductCard[];
  /** Сигналы верхней карточки: время видимости без пауз, пролистанные кадры, зум (S-LOG). */
  onSwipe?: (
    product: ShopProductCard,
    dir: ShopSwipeDirection,
    signals: ShopCardSignals | null,
  ) => void;
  onPress?: (product: ShopProductCard) => void;
  /** Тап по строке бренда на карточке → экран магазина (`ShopStore {id: product.store.id}`). */
  onStorePress?: (product: ShopProductCard) => void;
  /** Тап по пилюле «Try on» → шторка примерки товара. Зона живёт только у карточек с
   * `tryon_available`: по этому же флагу пилюля нарисована. */
  onTryOn?: (product: ShopProductCard) => void;
  /** Колода близка к концу — экран догружает следующую страницу. */
  onNeedMore?: () => void;
  /** Хвост колоды (`lib/deckTail`): пустая дека при странице в пути рисует скелетон, при упавшей
   * догрузке — «Повторить», и только при подтверждённом конце — `endOverlay`. Без пропа — конец. */
  tail?: DeckTail;
  onRetry?: () => void;
  /** Что рисовать, когда карточки кончились (кадр 11). */
  endOverlay?: ReactNode;
  /** Колода долистана до подтверждённого конца: `endOverlay` на экране. Ровно один раз на
   * опустошение (аналитика v2, `client:deck_end`): не на скелетоне, не на упавшей догрузке. */
  onDeckEnd?: () => void;
  /** Внешняя пауза dwell-часов: фон приложения, лента не в фокусе, шторка поверх колоды. */
  paused?: boolean;
  /** Разделители стадий поиска (вариант Б): `index` — сколько карточек ПЕРЕД разделителем; когда
   * курсор доходит до него, вместо карточки стоит `node` (кнопки, не свайп), кнопки деки спрятаны.
   * Прошли разделитель — экран убирает его из списка, и курсор видит карточку под ним. */
  dividers?: readonly { index: number; node: ReactNode }[];
  /** Карточка-вставка в колоде (05.10: просьба об уведомлениях, дальше дуэль и образ). Лежит в
   * стопке на своём месте `index` (сколько товаров перед ней), как разделитель, но её свайпают,
   * как товар: за одну карточку до своей очереди она выглядывает из-под верхней, потом встаёт
   * наверх. Курсор колоды она не двигает: под ней лежит та же карточка товара, что лежала бы и
   * без неё. Свайп вставки не решение по товару — ни `onSwipe`, ни часов внимания. Кнопки «мимо /
   * сохранить» на время вставки гаснут, но место держат, чтобы колода не прыгала. */
  inserts?: readonly DeckInsert[];
  /** Колода входа 2.0 (`08-wave1-spec.md` §2.2): карточки без магазина и цены. */
  anonymous?: boolean;
}

export interface DeckInsert {
  /** Смена ключа — новая вставка (ремоунт карточки с нулевого смещения). */
  key: string;
  /** Сколько карточек товаров лежит перед вставкой. */
  index: number;
  node: ReactNode;
  a11yLabel: string;
  /** Скринридеру свайп недоступен: каждое действие вставки — отдельным действием. */
  actions: readonly { name: string; label: string }[];
  onAction: (name: string) => void;
  onSwipe: (dir: ShopSwipeDirection) => void;
  /** Увести карточку самой, без жеста (кнопка «Обе нравятся» на дуэли): улетает так же, как от
   * свайпа, и так же зовёт `onSwipe`. */
  leave?: ShopSwipeDirection | null;
}

const SPRING = { damping: 18, stiffness: 170, reduceMotion: ReduceMotion.System };
const FLING_MS = 230;
// Порог догрузки — `deckNeedsMore` (три карточки, общий с Даром): `lib/deckTail`.
const PREFETCH_CARDS = 3;
const DECK_PAD_H = 12;
const INFO_SLOP = 6;
/** Слоп строки бренда: фрейм строки уже раздат в `CardChrome` до 31 (15 + 2×8), с 2×9 = 49 ≥ 44. */
const STORE_SLOP_X = 6;
const STORE_SLOP_Y = 9;
/** Высота верхней полосы, в которой правый угол карточки отдан пилюле «Try on»: то же число,
 * что у общей деки (`feed/SwipeDeck.TRYON_HIT_H`), потому что пилюля одна и та же. */
const TRYON_HIT_H = 62;

interface CardHandle {
  fling: (dir: ShopSwipeDirection) => void;
}

function inFrame(f: Frame, x: number, y: number, slopX: number, slopY: number = slopX): boolean {
  'worklet';
  return f.w > 0 && x >= f.x - slopX && x <= f.x + f.w + slopX && y >= f.y - slopY && y <= f.y + f.h + slopY;
}

/**
 * Вставка в колоде (`Props.insert`). Жест тот же, что у товара: порог, пружина, улёт за край. Нет
 * тапа по фото, бейджей «ХОЧУ / МИМО» и зон магазина: смысл жеста несёт сама карточка. Пан
 * включается только после явного сдвига по горизонтали, иначе он съедал бы тапы по кнопкам
 * внутри карточки.
 */
function InsertCard({
  insert,
  dragProgress,
  onGone,
}: {
  insert: DeckInsert;
  dragProgress: SharedValue<number>;
  onGone: (dir: ShopSwipeDirection) => void;
}) {
  const { width } = useWindowDimensions();
  const offX = width * 1.4;
  const threshold = width * 0.25;
  const tx = useSharedValue(0);
  const ty = useSharedValue(0);
  const crossed = useSharedValue(false);
  const detent = useCallback(() => haptics.tick(), []);

  const fling = useCallback(
    (dir: ShopSwipeDirection) => {
      dragProgress.value = withTiming(1, { duration: FLING_MS, reduceMotion: ReduceMotion.System });
      tx.value = withTiming(
        dir === 'take' ? offX : -offX,
        { duration: FLING_MS, reduceMotion: ReduceMotion.System },
        (finished) => {
          if (finished) runOnJS(onGone)(dir);
        },
      );
    },
    [tx, offX, onGone, dragProgress],
  );

  // Уход по кнопке: тот же улёт, что от свайпа.
  const leave = insert.leave ?? null;
  useEffect(() => {
    if (leave) fling(leave);
  }, [leave, fling]);

  const pan = Gesture.Pan()
    .maxPointers(1)
    .activeOffsetX([-12, 12])
    .onBegin(() => {
      crossed.value = false;
      runOnJS(bannerTouch)(true);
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
        runOnJS(fling)(e.translationX > 0 ? 'take' : 'skip');
      } else {
        crossed.value = false;
        dragProgress.value = withSpring(0, SPRING);
        tx.value = withSpring(0, SPRING);
        ty.value = withSpring(0, SPRING);
      }
    })
    .onFinalize(() => {
      runOnJS(bannerTouch)(false);
    });

  const style = useAnimatedStyle(() => ({
    transform: [
      { translateX: tx.value },
      { translateY: ty.value },
      { rotate: `${interpolate(tx.value, [-width, 0, width], [-10, 0, 10])}deg` },
    ],
  }));

  return (
    <GestureDetector gesture={pan}>
      <Animated.View
        style={[styles.cardSlot, style]}
        accessible
        accessibilityLabel={insert.a11yLabel}
        accessibilityActions={insert.actions.map((a) => ({ name: a.name, label: a.label }))}
        onAccessibilityAction={(e) => insert.onAction(e.nativeEvent.actionName)}
      >
        {insert.node}
      </Animated.View>
    </GestureDetector>
  );
}

/** Вставка второй в стопке: та же посадка, что у следующей карточки товара (`Card`, не активная),
 * и так же подъезжает, пока верхнюю тянут. Касаний не ловит. */
function InsertPeek({
  dragProgress,
  children,
}: {
  dragProgress: SharedValue<number>;
  children: ReactNode;
}) {
  const style = useAnimatedStyle(() => ({
    transform: [
      { translateY: withSpring(interpolate(dragProgress.value, [0, 1], [8, 2]), SPRING) },
      { scale: withSpring(interpolate(dragProgress.value, [0, 1], [0.96, 0.99]), SPRING) },
    ],
  }));
  return (
    <Animated.View
      style={[styles.cardSlot, style]}
      pointerEvents="none"
      importantForAccessibility="no-hide-descendants"
      accessibilityElementsHidden
    >
      {children}
    </Animated.View>
  );
}

const Card = forwardRef<
  CardHandle,
  {
    product: ShopProductCard;
    active: boolean;
    onSwiped: (d: ShopSwipeDirection) => void;
    onPress?: (p: ShopProductCard) => void;
    onStorePress?: (p: ShopProductCard) => void;
    onTryOn?: (p: ShopProductCard) => void;
    dragProgress: SharedValue<number>;
    /** S-LOG: сменился кадр / был пинч-зум — сигналы верхней карточки. */
    onSignal?: (kind: 'photo' | 'zoom') => void;
    anonymous?: boolean;
  }
>(function Card(
  { product, active, onSwiped, onPress, onStorePress, onTryOn, dragProgress, onSignal, anonymous },
  ref,
) {
  const { width } = useWindowDimensions();
  // Ширина зоны пилюли считается от живой ширины карточки, как в общей деке (M-04).
  const tryOnHitW = tryOnHitWidth(width - DECK_PAD_H * 2);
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
      // Тап вперёд по фото — сигнал бэку «готовь остальные кадры» (владелец 21.09): человек
      // листает, значит скорее всего дойдёт до конца. Снятие фида готовит только первые
      // `SHOP_PREFETCH_FRAMES`, а пока полосы нет, её рисует сам клиент. Повторы отсекает
      // `prepareProductPhotos` (дедуп на сессию), поэтому здесь ни рефа, ни состояния.
      if (delta > 0 && photoCount > SHOP_PREFETCH_FRAMES) void prepareProductPhotos(product.id);
    },
    [photoCount, product.id],
  );
  // Сигнал photo_views: реальные смены кадра, а не тапы (упор в край индекс не меняет). Эффектом,
  // как в деке Даром: колбэк из апдейтера setState был бы побочным эффектом в чистой функции.
  const prevPhotoIndex = useRef(0);
  useEffect(() => {
    if (photoIndex === prevPhotoIndex.current) return;
    prevPhotoIndex.current = photoIndex;
    onSignal?.('photo');
  }, [photoIndex, onSignal]);
  const onZoom = useCallback(() => onSignal?.('zoom'), [onSignal]);
  const open = useCallback(() => onPress?.(product), [onPress, product]);
  const detent = useCallback(() => haptics.tick(), []);

  const infoFrame = useSharedValue<Frame>({ x: 0, y: 0, w: 0, h: 0 });
  const onInfoLayout = useCallback(
    (f: Frame) => {
      infoFrame.value = f;
    },
    [infoFrame],
  );
  // Строка бренда над названием (D-0.45, амендмент 2); её фрейм меряет `CardChrome` и отдаёт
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
  // Пилюля есть только при `tryon_available` (её рисует `CardChrome` по тому же флагу), и зона
  // живёт вместе с ней: без пилюли правый верхний угол остаётся обычным листанием фото.
  const canTryOn = !!onTryOn && product.tryon_available;
  const openTryOn = useCallback(() => onTryOn?.(product), [onTryOn, product]);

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
      // D-172: плашки над лентой не въезжают под пальцем — колода сдвинулась бы посреди жеста.
      runOnJS(bannerTouch)(true);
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
    })
    .onFinalize(() => {
      runOnJS(bannerTouch)(false);
    });

  const tap = Gesture.Tap()
    .enabled(active)
    .maxDuration(250)
    .onEnd((e, success) => {
      if (!success) return;
      if (canTryOn && e.y < TRYON_HIT_H && e.x > cardW.value - tryOnHitW) {
        runOnJS(openTryOn)();
        return;
      }
      // Строка бренда — внутри инфо-полосы, поэтому проверяется ДО неё.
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

  // У всех состояний один набор свойств и один порядок трансформаций, а поза идёт пружиной: задняя
  // карточка, став верхней, продолжает движение с того места, где была, а не прыгает (владелец
  // 04.11). Набор важен: Reanimated не сбрасывает пропавшее свойство (29.10: верхняя оставалась
  // полупрозрачной), а трансформации сопоставляет по индексу.
  const cardStyle = useAnimatedStyle(() => {
    const p = dragProgress.value;
    // Колода входа (холст `QuizSwipe`): следующая карточка выглядывает стопкой — выше передней,
    // повёрнута на 3°, полупрозрачная и чуть меньше; пока верхнюю тянут, выпрямляется и проявляется.
    const peek = !active && anonymous;
    const lift = active ? 0 : interpolate(p, [0, 1], peek ? [-26, 0] : [8, 0]);
    const scale = active ? 1 : interpolate(p, [0, 1], peek ? [0.95, 1] : [0.96, 1]);
    const opacity = peek ? interpolate(p, [0, 1], [0.5, 1]) : 1;
    const tilt = active
      ? interpolate(tx.value, [-width, 0, width], [-10, 0, 10])
      : peek
        ? interpolate(p, [0, 1], [3, 0])
        : 0;
    return {
      opacity: withSpring(opacity, SPRING),
      transform: [
        { translateX: active ? tx.value : 0 },
        { translateY: active ? ty.value : 0 },
        { translateY: withSpring(lift, SPRING) },
        { rotate: `${tilt}deg` },
        { scale: withSpring(scale, SPRING) },
      ],
    };
  }, [active, anonymous, width]);
  const takeOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [0, threshold], [0, 1], 'clamp') : 0,
  }));
  const skipOpacity = useAnimatedStyle(() => ({
    opacity: active ? interpolate(tx.value, [-threshold, 0], [1, 0], 'clamp') : 0,
  }));

  const a11yLabel = anonymous
    ? product.title
    : `${product.title}, ${formatRub(product.price)}, ${product.store.name}`;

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
                ...(canTryOn ? [{ name: 'tryon', label: 'Примерить' }] : []),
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
            case 'tryon':
              openTryOn();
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
          onInfoLayout={onInfoLayout}
          onStoreFrame={hasStore ? onStoreFrame : undefined}
          onZoom={onZoom}
          anonymous={anonymous}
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
  onTryOn,
  onNeedMore,
  tail,
  onRetry,
  endOverlay,
  onDeckEnd,
  paused,
  dividers,
  inserts,
  anonymous,
}: Props) {
  const [cursor, setCursor] = useState(0);
  const dragProgress = useSharedValue(0);
  const activeRef = useRef<CardHandle>(null);
  const divider = dividers?.find((d) => d.index === cursor) ?? null;
  const current = products[cursor];
  const next = products[cursor + 1];
  const { width: winW } = useWindowDimensions();
  const controlsGap = deckControlsGap(winW);

  // Dwell верхней карточки с паузами: фон приложения / лента не в фокусе / шторка поверх.
  // Рядом счётчик кадров, факт зума (S-LOG) и открытие экрана товара (волна C): запись
  // сверяется по id, как в деке Даром.
  //
  // «Описание» у товара — отдельный экран, и уход на него сам ставит деку на паузу. Поэтому часы
  // описания от паузы не зависят (`infoFollowsPause: false`), идут с тапа до возвращения фокуса
  // и засчитываются после `SHOP_INFO_OPENED_MIN_MS`: пуш и возврат экрана короче не бывают.
  const clock = useRef<CardAttention | null>(null);
  // Под разделителем карточка не видна: её часы не идут, пока разделитель не пройден.
  // Под вставкой тоже: карточку товара не видно, её время не идёт.
  const insert = (!divider && current && inserts?.find((i) => i.index === cursor)) || null;
  const showInsert = insert != null;
  // За одну карточку до своей очереди вставка лежит второй в стопке, вместо следующего товара.
  const peek =
    (!divider && current && !showInsert && inserts?.find((i) => i.index === cursor + 1)) || null;
  const currentId = divider || showInsert ? undefined : current?.id;
  const dwellPaused = paused ?? false;
  useEffect(() => {
    if (currentId != null && clock.current?.id !== currentId) {
      clock.current = new CardAttention(currentId, dwellPaused, {
        infoFollowsPause: false,
        infoMinMs: SHOP_INFO_OPENED_MIN_MS,
      });
    } else {
      clock.current?.setPaused(dwellPaused);
      // Лента снова в фокусе — с экрана товара вернулись.
      if (!dwellPaused) clock.current?.setInfoOpen(false);
    }
  }, [currentId, dwellPaused]);
  const onCardSignal = useCallback((kind: 'photo' | 'zoom') => {
    const rec = clock.current;
    if (!rec) return;
    if (kind === 'photo') rec.notePhoto();
    else rec.noteZoom();
  }, []);
  // Тап по карточке уводит на экран товара: отметка открытия описания — до навигации, в ref.
  const onCardPress = useCallback(
    (product: ShopProductCard) => {
      const rec = clock.current;
      if (rec && rec.id === product.id) rec.setInfoOpen(true);
      onPress?.(product);
    },
    [onPress],
  );

  useEffect(() => {
    if (onNeedMore && deckNeedsMore(products.length, cursor)) onNeedMore();
  }, [cursor, products.length, onNeedMore]);

  // Аналитика v2: конец колоды — тот кадр, где ниже рисуется `endOverlay`: карточек нет, перед
  // курсором не стоит разделитель стадии, хвост подтверждён сервером. Защёлка `deckEndEdge`
  // взводится заново только карточкой: скелетон фонового переопроса не делает конец вторым.
  const tailView = deckTailView(tail);
  const deckEndSent = useRef(false);
  useEffect(() => {
    const edge = deckEndEdge(deckEndSent.current, {
      hasCard: current != null,
      atEnd: divider == null && products.length > 0 && tailView === 'end',
    });
    deckEndSent.current = edge.sent;
    if (edge.send) onDeckEnd?.();
  }, [current, divider, products.length, tailView, onDeckEnd]);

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
        // Промах записи (гонка ремоунта) — честное «не знаем», а не правдоподобный ноль.
        const signals = rec != null && rec.id === product.id ? rec.snapshot() : null;
        onSwipe?.(product, dir, signals);
      }
      setCursor((c) => c + 1);
    },
    [products, cursor, onSwipe],
  );

  // Сброс — после смены верхней карточки, а не до: иначе задняя на пару кадров откатывалась в позу
  // стопки (наклон, съезд, прозрачность) и её дёргало обратно (владелец 04.11).
  useLayoutEffect(() => {
    dragProgress.value = 0;
  }, [cursor, dragProgress]);

  const onInsertGone = useCallback(
    (dir: ShopSwipeDirection) => {
      haptics.tick();
      dragProgress.value = 0;
      insert?.onSwipe(dir);
    },
    [insert, dragProgress],
  );

  if (divider) {
    // Граница стадии: та же геометрия карточки, без стопки и без кнопок «мимо / сохранить»:
    // у разделителя нет решения, и жест по нему ничего не должен значить для вкуса.
    return (
      <View style={styles.root}>
        <View style={styles.deck}>
          <View style={styles.cardArea}>{divider.node}</View>
        </View>
      </View>
    );
  }

  if (!current) {
    return (
      <View style={styles.root}>
        <View style={styles.deck}>
          <View style={styles.cardArea}>
            {tailView === 'loading' ? (
              // Страница в пути: силуэт карточки, а не «ты пересмотрела всё» (UX-гейт волны C).
              <View
                style={styles.cardSlot}
                accessible
                accessibilityRole="progressbar"
                accessibilityLabel={DECK_TAIL_COPY.loadingA11y}
              >
                <Skeleton width="100%" height="100%" rounded={radius.xl} />
              </View>
            ) : tailView === 'failed' && onRetry ? (
              <ShopEmptyState
                title={DECK_TAIL_COPY.failedTitle}
                body={DECK_TAIL_COPY.failedBody}
                cta={DECK_TAIL_COPY.retry}
                onCta={onRetry}
              />
            ) : (
              endOverlay
            )}
          </View>
        </View>
      </View>
    );
  }

  return (
    <View style={styles.root}>
      <View style={styles.deck}>
        <View style={styles.cardArea}>
          {peek ? (
            <InsertPeek key={peek.key} dragProgress={dragProgress}>
              {peek.node}
            </InsertPeek>
          ) : next && !showInsert ? (
            <Card
              key={next.id}
              product={next}
              active={false}
              onSwiped={onSwiped}
              dragProgress={dragProgress}
              anonymous={anonymous}
            />
          ) : null}
          <Card
            key={current.id}
            ref={activeRef}
            product={current}
            active={!showInsert}
            onSwiped={onSwiped}
            onPress={onCardPress}
            onStorePress={onStorePress}
            onTryOn={onTryOn}
            dragProgress={dragProgress}
            onSignal={onCardSignal}
            anonymous={anonymous}
          />
          {showInsert && insert ? (
            <InsertCard key={insert.key} insert={insert} dragProgress={dragProgress} onGone={onInsertGone} />
          ) : null}
        </View>
      </View>
      <View
        style={[styles.controls, { gap: controlsGap }, showInsert && styles.controlsAway]}
        pointerEvents={showInsert ? 'none' : 'auto'}
        importantForAccessibility={showInsert ? 'no-hide-descendants' : 'auto'}
        accessibilityElementsHidden={showInsert}
      >
        <Pressable
          onPress={() => {
            bannerTouch(false); // D-172: выброс кнопкой — тоже активность, плашка подождёт
            activeRef.current?.fling('skip');
          }}
          style={({ pressed }) => [styles.action, styles.skipBtn, pressed && styles.pressed]}
          accessibilityRole="button"
          accessibilityLabel="Пропустить"
        >
          <Ionicons name="close" size={28} color={color.ink} />
        </Pressable>
        <Pressable
          onPress={() => {
            bannerTouch(false);
            activeRef.current?.fling('take');
          }}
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
  // Под вставкой кнопки гаснут, но место держат: колода не прыгает при смене карточки (ux 05.10).
  controlsAway: { opacity: 0 },
  pressed: { transform: [{ scale: 0.92 }] },
});
