import type { ReactNode } from 'react';
import type { StyleProp, ViewStyle } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  Easing,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { dur, easeOut } from '../../theme';

const MAX_SCALE = 4;
const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
// Сигналы ленты (§4.1): зум «состоялся», когда масштаб реально вырос, а не когда два пальца
// коснулись экрана — случайный микропинч при свайпе не должен красить карточку «рассматривала».
const ZOOM_SIGNAL_SCALE = 1.2;

interface Props {
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  /** Сигналы ленты (§4.1, `zoomed`): факт состоявшегося зума — раз на жест, после порога.
   * Опционален: остальные вьюеры (чат, гардероб) ничего не шлют. */
  onZoom?: () => void;
}

/**
 * Инстаграм-стиль pinch-to-peek: двумя пальцами фото зумится вокруг точки под пальцами
 * (и следует за ними, «как на карте»), отпустил — плавно возвращается к 1. Состояние зума
 * НЕ персистится — это осознанно: внутри свайп-деки и bottom-sheet'ов постоянный zoom-режим
 * дрался бы с их жестами. Родительские пан-жесты должны быть maxPointers(1), чтобы второй
 * палец доставался пинчу (SwipeDeck так и настроен).
 */
export function PinchZoom({ children, style, onZoom }: Props) {
  const scale = useSharedValue(1);
  const f0x = useSharedValue(0); // фокус на старте жеста — якорь зума
  const f0y = useSharedValue(0);
  const fx = useSharedValue(0); // текущий фокус — двухпальцевый drag двигает картинку
  const fy = useSharedValue(0);
  const w = useSharedValue(0);
  const h = useSharedValue(0);
  const zoomFired = useSharedValue(false); // раз на жест: порог мог пересекаться туда-сюда

  const pinch = Gesture.Pinch()
    .onStart((e) => {
      f0x.value = e.focalX;
      f0y.value = e.focalY;
      fx.value = e.focalX;
      fy.value = e.focalY;
      zoomFired.value = false;
    })
    .onUpdate((e) => {
      scale.value = Math.min(Math.max(e.scale, 1), MAX_SCALE);
      fx.value = e.focalX;
      fy.value = e.focalY;
      if (onZoom && !zoomFired.value && e.scale >= ZOOM_SIGNAL_SCALE) {
        zoomFired.value = true;
        runOnJS(onZoom)();
      }
    })
    .onEnd(() => {
      const cfg = { duration: dur.d2, easing: EASE, reduceMotion: ReduceMotion.System };
      scale.value = withTiming(1, cfg);
      fx.value = withTiming(f0x.value, cfg);
      fy.value = withTiming(f0y.value, cfg);
    });

  const zoom = useAnimatedStyle(() => {
    const s = scale.value;
    return {
      // порядок: translate (следование за пальцами + якорь фокуса), потом scale вокруг центра
      transform: [
        { translateX: fx.value - f0x.value + (w.value / 2 - f0x.value) * (s - 1) },
        { translateY: fy.value - f0y.value + (h.value / 2 - f0y.value) * (s - 1) },
        { scale: s },
      ],
    };
  });

  return (
    <GestureDetector gesture={pinch}>
      <Animated.View
        style={[style, zoom]}
        onLayout={(e) => {
          w.value = e.nativeEvent.layout.width;
          h.value = e.nativeEvent.layout.height;
        }}
      >
        {children}
      </Animated.View>
    </GestureDetector>
  );
}
