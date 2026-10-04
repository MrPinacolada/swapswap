/* eslint-disable react-hooks/immutability -- Reanimated shared values (h/k) are mutated from
   effects and layout callbacks by design; the React-Compiler immutability rule can't model the
   UI-thread values (same waiver as BannerSlot / SwipeDeck). */
import { type ReactNode, useEffect, useRef, useState } from 'react';
import type { LayoutChangeEvent } from 'react-native';
import { StyleSheet } from 'react-native';
import Animated, {
  Easing,
  FadeIn,
  FadeOut,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';

import { dur, easeOut } from '../../theme';

const EASE = Easing.bezier(...easeOut);
// Та же пара, что у слота плашек над лентой (`ui/BannerSlot`, D-172): слот раздвигается за d2,
// содержимое проявляется чуть позже и короче; уход 260/180.
const ENTER_CONTENT_MS = 240;
const ENTER_CONTENT_DELAY_MS = 80;
const EXIT_SLOT_MS = 260;
const EXIT_SLOT_DELAY_MS = 60;
const EXIT_CONTENT_MS = 180;
/** Смена оси при открытом слоте: старое гаснет, новое проявляется, высота едет между ними. */
const SWAP_OUT_MS = 140;

interface Props<K extends string> {
  /** Что раскрыто; `null` — слот свёрнут. */
  openKey: K | null;
  /** Содержимое по ключу. Зовётся и для ключа, который уже закрывают: уход доигрывается с ним. */
  render: (key: K) => ReactNode;
}

/**
 * Раскрытие редактора оси под рядом чипов (владелец 03.10: «моргающая анимация … нужна
 * нормальная»). Простое появление по `FadeIn` моргало: блок вставал в поток рывком, сосед снизу
 * прыгал, а при смене оси всё перемонтировалось. Здесь слот едет высотой 0 → H → 0, соседи
 * сдвигаются вместе с ним, содержимое проявляется вслед за слотом; смена оси — кроссфейд внутри
 * слота, высота плавно переходит от одной к другой. Рост содержимого на месте (раскрыли группу
 * категорий) тоже едет, а не прыгает.
 *
 * Без анимаций (reduced motion) слот просто показывает и прячет.
 */
export function AxisReveal<K extends string>({ openKey, render }: Props<K>) {
  const reduceMotion = useReducedMotion();
  // Ключ держится после закрытия, пока слот не доехал до нуля: иначе содержимое пропало бы на
  // первом кадре ухода. Подстройка состояния под проп прямо в рендере, как в `BannerSlot`.
  const [keptKey, setKeptKey] = useState<K | null>(openKey);
  if (openKey != null && keptKey !== openKey) setKeptKey(openKey);
  const open = openKey != null;

  const h = useSharedValue(0);
  const k = useSharedValue(0);
  const natural = useRef(0);
  const openRef = useRef(open);

  const clear = (): void => {
    // Успели открыть снова, пока слот схлопывался: содержимое остаётся.
    if (!openRef.current) setKeptKey(null);
  };

  useEffect(() => {
    openRef.current = open;
    if (open) {
      if (reduceMotion) {
        k.value = 1;
        if (natural.current > 0) h.value = natural.current;
        return;
      }
      k.value = withDelay(ENTER_CONTENT_DELAY_MS, withTiming(1, { duration: ENTER_CONTENT_MS, easing: EASE }));
      // Вернулись посреди ухода: высота известна, разворачиваем с того места, где слот сейчас.
      if (natural.current > 0) h.value = withTiming(natural.current, { duration: dur.d2, easing: EASE });
      return;
    }
    if (reduceMotion) {
      k.value = 0;
      h.value = 0;
      setTimeout(clear, 0);
      return;
    }
    k.value = withTiming(0, { duration: EXIT_CONTENT_MS, easing: EASE });
    h.value = withDelay(
      EXIT_SLOT_DELAY_MS,
      withTiming(0, { duration: EXIT_SLOT_MS, easing: EASE }, (finished) => {
        if (finished) runOnJS(clear)();
      }),
    );
    // `clear` пересоздаётся на каждом рендере и в зависимостях развернул бы начатый уход.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, reduceMotion]);

  const onLayout = (e: LayoutChangeEvent): void => {
    const next = e.nativeEvent.layout.height;
    if (next <= 0) return;
    natural.current = next;
    if (!openRef.current) return;
    h.value = reduceMotion ? next : withTiming(next, { duration: dur.d2, easing: EASE });
  };

  const slotStyle = useAnimatedStyle(() => ({ height: h.value }));
  const contentStyle = useAnimatedStyle(() => ({ opacity: k.value }));

  if (keptKey == null) return null;
  return (
    <Animated.View style={[styles.slot, slotStyle]} pointerEvents={open ? 'auto' : 'none'}>
      <Animated.View style={[styles.content, contentStyle]}>
        {/* Ключ по оси: смена оси это новый редактор, старый гаснет призраком на своём месте. */}
        <Animated.View
          key={keptKey}
          onLayout={onLayout}
          entering={reduceMotion ? undefined : FadeIn.duration(ENTER_CONTENT_MS)}
          exiting={reduceMotion ? undefined : FadeOut.duration(SWAP_OUT_MS)}
        >
          {render(keptKey)}
        </Animated.View>
      </Animated.View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  slot: { overflow: 'hidden' },
  // Содержимое вынуто из потока слота: оно меряется в свою естественную высоту, какой бы ни была
  // высота слота в этот кадр.
  content: { position: 'absolute', top: 0, left: 0, right: 0 },
});
