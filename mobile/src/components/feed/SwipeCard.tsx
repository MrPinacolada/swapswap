import { Ionicons } from '@expo/vector-icons';
import { useEffect, useRef, useState } from 'react';
import { Platform, StyleSheet, useWindowDimensions, View } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withSequence,
  withTiming,
} from 'react-native-reanimated';

import { cardPhotoFit, cardPhotoPosition } from '../../lib/glassBand';
import { photoRecyclingKey } from '../../lib/photoPager';
import { productBlurhashes, productPhotoUris, productPicture } from '../../lib/shopCard';
import { PinchZoom } from '../ui/PinchZoom';
import { color, dur, easeOut, radius, shadow } from '../../theme';
import { Img } from '../ui/Img';
import type { CardSubjectProps } from './CardChrome';
import { CardChrome } from './CardChrome';

// One-time per cold start (ux gate R-7): the first multi-photo card shows a faint left/right
// chevron hint that fades on its own. Module-scoped so it survives remounts but resets on relaunch.
let hintShown = false;
// Тот же приём для ручки «Подробнее»: на ПЕРВОЙ активной карточке холодного старта кольцо пилюли
// один раз пульсирует. Без единственного движения её читают как ещё один декоративный чип — а это
// единственная подсказка, что у карточки есть второй экран.
let handleHintShown = false;
const HANDLE_HINT_DELAY_MS = 900;
export { HANDLE_H } from './CardChrome';

/**
 * Привязка кадра к верху после ресайза карточки (2026-10-01, плашка над лентой).
 *
 * `expo-image` на iOS держит `contentPosition: 'top'` сдвигом слоя картинки и компенсирует этот
 * сдвиг на маске скругления. А React Native на КАЖДОМ обновлении раскладки пересоздаёт маску у
 * картинки с нулевым смещением (`RCTViewComponentView.invalidateLayer`), уже после того как
 * `expo-image` перечитал кадр под новый размер. Итог: картинка сдвинута, маска нет, и сверху
 * карточки полоса фона — «фотка ресайзнулась криво» (owner, симулятор 01.10, когда плашка
 * раздвинула слот и колода стала ниже). Касается любого ресайза уже показанной карточки.
 *
 * Лечение: когда размер карточки устоялся, один раз отдать картинке РАВНОЗНАЧНУЮ позицию
 * `{ top: 0 }` вместо `'top'` (та разворачивается в `{ top: 0, left: '50%' }`, а без `left` обе
 * платформы и так центрируют по горизонтали). Смена пропа без смены раскладки заставляет
 * `expo-image` пересчитать сдвиг, и маску после этого никто не сбрасывает.
 */
const TOP_POSITION_ALIAS = { top: 0 } as const;
const RESIZE_SETTLE_MS = 120;

type Frame = { x: number; y: number; w: number; h: number };

type Props = Extract<CardSubjectProps, { kind: 'product' }> & {
  /** Active photo (Tinder tap-nav, driven by the deck's tap gesture). Defaults to the first. */
  photoIndex?: number;
  /** True for the top card — gates the one-time tap hint. */
  active?: boolean;
  /** Фрейм чипа магазина в координатах карточки — деке для тап-зоны «в магазин». Ряд чипов плавает
      по высоте, поэтому меряем onLayout'ами, не константой. */
  onStoreFrame?: (frame: Frame) => void;
  /** Фрейм всего инфо-блока в координатах карточки — тап по нему открывает второй экран. */
  onInfoLayout?: (frame: Frame) => void;
  /** Сигналы ленты (§4.1): состоявшийся пинч-зум фото. */
  onZoom?: () => void;
  /** Колода входа 2.0 (`08-wave1-spec.md` §2.2): товар без магазина и цены. */
  anonymous?: boolean;
};

/** Большая карточка товара для колоды: фото во весь слот, одежда поверх (`./CardChrome`: полоска
 *  кадров, цена, чип магазина, инфо-полоса). Здесь — фотография с пинч-зумом, одноразовые подсказки
 *  и плечи для жестов деки. Информация о товаре живёт на экране товара (спек Shop §2.3, п. 12). */
export function SwipeCard(props: Props) {
  const {
    photoIndex = 0,
    active = false,
    onStoreFrame,
    onInfoLayout,
    onZoom,
  } = props;
  const subject: CardSubjectProps = { kind: 'product', product: props.product };
  const { width } = useWindowDimensions();
  void width; // ширина нужна только `CardChrome` — он читает её сам
  const photos = productPhotoUris(props.product);
  const blurhashes = productBlurhashes(props.product);
  const count = photos.length;
  const idx = Math.min(Math.max(photoIndex, 0), Math.max(count - 1, 0));
  const photo = photos[idx];
  const fit = cardPhotoFit('product', productPicture(props.product, idx));
  // Ресайз карточки → после успокоения одна смена позиции на равнозначную (см. TOP_POSITION_ALIAS).
  const [resizeEpoch, setResizeEpoch] = useState(0);
  const lastSize = useRef<{ w: number; h: number } | null>(null);
  const resizeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (resizeTimer.current) clearTimeout(resizeTimer.current);
    },
    [],
  );
  const basePosition = fit === 'contain' ? 'center' : cardPhotoPosition();
  const photoPosition =
    basePosition === 'top' && resizeEpoch % 2 === 1 ? TOP_POSITION_ALIAS : basePosition;

  // First-session hint: fade two chevrons in the tap zones, then out (R-7). No persistence.
  const hint = useSharedValue(0);
  useEffect(() => {
    if (active && count > 1 && !hintShown) {
      hintShown = true;
      hint.value = 0.72;
      hint.value = withDelay(
        700,
        withTiming(0, {
          duration: dur.d3,
          easing: Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]),
        }),
      );
    }
  }, [active, count, hint]);
  const hintStyle = useAnimatedStyle(() => ({ opacity: hint.value }));

  // Одноразовый пульс кольца пилюли «Подробнее». Ровно один раз на холодный старт, на первой же
  // активной карточке, с задержкой — чтобы движение попало на уже прочитанную карточку, а не
  // смешалось с её появлением. Reduced motion: без пульса (и флаг не жжём — вернуть нечего).
  //
  // Задержка — НАСТОЯЩИЙ таймер, а не `withDelay`, и флаг сгорает внутри него. С `withDelay`
  // единственный на весь холодный старт хинт сжигался в момент запуска: свайпнула карточку за
  // те же 900 мс — анимация уехала вместе с ней, флаг остался взведён, и пилюлю никто не показал
  // уже никогда. Таймер снимается на размонтировании, поэтому «не показали» = «не потратили».
  const reduceMotion = useReducedMotion();
  const handlePulse = useSharedValue(1);
  useEffect(() => {
    if (!active || handleHintShown || reduceMotion) return;
    const easing = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
    const timer = setTimeout(() => {
      handleHintShown = true;
      handlePulse.value = withSequence(
        withTiming(1.06, { duration: dur.d2 / 2, easing }),
        withTiming(1, { duration: dur.d2 / 2, easing }),
      );
    }, HANDLE_HINT_DELAY_MS);
    return () => clearTimeout(timer);
  }, [active, reduceMotion, handlePulse]);
  const handleStyle = useAnimatedStyle(() => ({ transform: [{ scale: handlePulse.value }] }));

  const photoNode = photo ? (
    // Пинч-зум «как на карте» (owner): peek-зум внутри окна карточки, отпустил — назад.
    <PinchZoom style={styles.photo} onZoom={onZoom}>
      {/* 28.09: квадратный кадр товара вписан целиком (`cardPhotoFit`), поля — фон карточки. */}
      {/* D-64 perf: blurhash — мгновенный размытый кадр до скачивания; активная карточка
          качается с приоритетом (сосед в деке подождёт). */}
      <Img
        uri={photo}
        style={StyleSheet.absoluteFill}
        contentFit={fit}
        // B-82: ключ вещи/товара, БЕЗ номера кадра. С номером expo-image на каждом тапе стирал
        // вьюху (ios/ImageView.swift:66, android/…Wrapper.kt:149) — кадр гас в фон карточки,
        // и оттуда новый проявлялся за transition 180 мс. Это и было моргание. Подробности
        // и почему TryOnSheet поступает наоборот — в lib/photoPager.
        recyclingKey={photoRecyclingKey(props.product.id, 'shop')}
        blurhash={blurhashes?.[idx] ?? null}
        priority={active ? 'high' : 'normal'}
        // D-0.20: кроп сверху (`top`): студийные пэкшоты держат голову у верхнего края.
        contentPosition={photoPosition}
      />
    </PinchZoom>
  ) : (
    <View style={[styles.photo, styles.photoEmpty]} />
  );
  // Скрима нет (owner, 2026-07-15): фото чистое. Читаемость текста держит text-shadow.
  const hintNode =
    count > 1 ? (
      <Animated.View pointerEvents="none" style={[styles.hint, hintStyle]}>
        <Ionicons name="chevron-back" size={30} color="rgba(255,255,255,0.82)" />
        <Ionicons name="chevron-forward" size={30} color="rgba(255,255,255,0.82)" />
      </Animated.View>
    ) : null;

  return (
    <View
      style={styles.card}
      onLayout={(e) => {
        const { width: w, height: h } = e.nativeEvent.layout;
        const prev = lastSize.current;
        lastSize.current = { w, h };
        if (prev && (Math.abs(prev.w - w) >= 0.5 || Math.abs(prev.h - h) >= 0.5)) {
          if (resizeTimer.current) clearTimeout(resizeTimer.current);
          resizeTimer.current = setTimeout(() => {
            resizeTimer.current = null;
            setResizeEpoch((n) => n + 1);
          }, RESIZE_SETTLE_MS);
        }
      }}
    >
      {photoNode}
      {hintNode}
      <CardChrome
        {...subject}
        photoIndex={idx}
        handleStyle={handleStyle}
        onStoreFrame={onStoreFrame}
        onInfoLayout={onInfoLayout}
        anonymous={props.anonymous}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    flex: 1,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.surface,
    ...shadow.float,
    // Android: без тени. Elevation рисует серую тень, и у задней карточки (сдвинута вниз на
    // 12) она вылезала серой полосой под белой полосой полароида (owner 2026-09-14, реальное
    // устройство). Белый полароид на розовой бумаге читается и без тени; iOS оставляет розовую.
    ...(Platform.OS === 'android' ? { elevation: 0 } : null),
  },
  photo: { flex: 1 },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  hint: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    left: 0,
    right: 0,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 18,
  },
});
