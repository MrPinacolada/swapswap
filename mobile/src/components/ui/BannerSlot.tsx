/* eslint-disable react-hooks/immutability -- Reanimated shared values (h/k) are mutated from
   effects and layout callbacks by design; the React-Compiler immutability rule can't model the
   UI-thread values (same waiver as SwipeDeck). */
import { type ReactNode, useLayoutEffect, useRef, useState } from 'react';
import type { LayoutChangeEvent } from 'react-native';
import Animated, {
  Easing,
  interpolate,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';

import { dur, easeOut } from '../../theme';

const EASE = Easing.bezier(...easeOut);
/** Въезд: слот раздвигается за d2, содержимое проявляется чуть позже и короче (impeccable). */
const ENTER_CONTENT_MS = 240;
const ENTER_CONTENT_DELAY_MS = 80;
/** Уход — пара 260/180, как у списков в DESIGN.md. */
const EXIT_SLOT_MS = 260;
const EXIT_SLOT_DELAY_MS = 60;
const EXIT_CONTENT_MS = 180;
const ENTER_SHIFT = -8;

/** static — естественная высота, без анимации; enter — въехала или въезжает; exit — уходит. */
type Phase = 'static' | 'enter' | 'exit';

/**
 * Слот плашки над лентой: въезд и уход (D-172, спецификация impeccable 2026-10-01).
 *
 * Плашка стоит в потоке над колодой, поэтому въезжает раздвижкой: высота слота 0 → H, колода
 * сжимается вместе с ним одним плавным движением, без прыжка. Оверлеем поверх колоды нельзя: он
 * закрыл бы чёрточки фото, пилюлю баллов и примерку. Когда въезжать, решает стор
 * (`store/bannerReveal.ts`): только в покое колоды, не под пальцем.
 *
 * Плашка, которая уже стояла к монтированию (вторая лента, возврат на таб), не въезжает заново:
 * въезд один на сессию, повтор на каждом заходе превратил бы его в мигание.
 *
 * Уход (уведомления включили, версию обновили) доигрывается с последним содержимым: оно
 * запоминается, пока `shown`, иначе плашка опустела бы на первом кадре ухода.
 *
 * Без анимаций (reduced motion) слот просто показывает и прячет.
 */
export function BannerSlot({ shown, children }: { shown: boolean; children: ReactNode }) {
  const reduceMotion = useReducedMotion();
  const [prevShown, setPrevShown] = useState(shown);
  const [phase, setPhase] = useState<Phase>('static');
  const [kept, setKept] = useState<ReactNode>(children);
  // Подстройка состояния под проп прямо в рендере (паттерн React «adjusting state on prop
  // change»): эффект с setState дал бы лишний кадр со старой фазой.
  if (shown && kept !== children) setKept(children);
  if (shown !== prevShown) {
    setPrevShown(shown);
    if (!reduceMotion) setPhase(shown ? 'enter' : 'exit');
  }
  const render = shown || phase === 'exit';

  const naturalH = useRef(0);
  const contentLaidOut = useRef(false);
  const waitingEnter = useRef(false);
  const h = useSharedValue(0);
  const k = useSharedValue(1);

  const onExited = () => {
    contentLaidOut.current = false;
    setPhase('static');
  };

  // Layout-эффект, а не обычный: фаза должна встать до первого onLayout смонтированного
  // содержимого, иначе замер застал бы слот «в покое» и раскрыл его без въезда.
  useLayoutEffect(() => {
    if (phase === 'enter') {
      if (contentLaidOut.current) {
        // Вернулась посреди ухода — разворачиваем с того места, где она сейчас.
        h.value = withTiming(naturalH.current, { duration: dur.d2, easing: EASE });
        k.value = withTiming(1, { duration: ENTER_CONTENT_MS, easing: EASE });
      } else {
        // Монтируется схлопнутой; раздвигаться до высоты, которую скажет onLayout.
        h.value = 0;
        k.value = 0;
        waitingEnter.current = true;
      }
    } else if (phase === 'exit') {
      waitingEnter.current = false;
      k.value = withTiming(0, { duration: EXIT_CONTENT_MS, easing: EASE });
      h.value = withDelay(
        EXIT_SLOT_DELAY_MS,
        withTiming(0, { duration: EXIT_SLOT_MS, easing: EASE }, (finished) => {
          if (finished) runOnJS(onExited)();
        }),
      );
    }
    // onExited пересоздаётся на каждом рендере и в зависимостях развернул бы начатый уход.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase]);

  const onLayout = (e: LayoutChangeEvent) => {
    const next = e.nativeEvent.layout.height;
    if (next <= 0) return;
    naturalH.current = next;
    contentLaidOut.current = true;
    if (waitingEnter.current) {
      waitingEnter.current = false;
      h.value = withTiming(next, { duration: dur.d2, easing: EASE });
      k.value = withDelay(
        ENTER_CONTENT_DELAY_MS,
        withTiming(1, { duration: ENTER_CONTENT_MS, easing: EASE }),
      );
    } else if (phase !== 'exit') {
      // В покое высота слота следует за содержимым (шрифт, текст), и уход стартует с неё.
      h.value = next;
    }
  };

  const slotStyle = useAnimatedStyle(() => ({ height: h.value }));
  const contentStyle = useAnimatedStyle(() => ({
    opacity: k.value,
    transform: [{ translateY: interpolate(k.value, [0, 1], [ENTER_SHIFT, 0]) }],
  }));

  if (!render) return null;
  const animated = phase !== 'static' && !reduceMotion;
  return (
    <Animated.View style={[{ overflow: 'hidden' }, animated ? slotStyle : null]}>
      {/* Пока слот анимируется, содержимое вынуто из потока: внутри схлопнутого слота высотой 0
          Yoga сжимает его до нуля, и замер возвращал 0 — раздвигаться было не до чего (проверено
          на симуляторе 2026-10-01). В покое оно снова в потоке и само задаёт высоту слота. */}
      <Animated.View
        onLayout={onLayout}
        style={animated ? [{ position: 'absolute', top: 0, left: 0, right: 0 }, contentStyle] : null}
      >
        {shown ? children : kept}
      </Animated.View>
    </Animated.View>
  );
}
