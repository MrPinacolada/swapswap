/**
 * Сцена ленты под шапкой (D-169): как одна лента сменяет другую.
 *
 * Раньше смена ленты была вспышкой: колода пропадала, на её месте мигал скелетон, потом так же
 * резко появлялась новая колода (владелец 30.09: «должна быть покрасивше, а не просто моргать»).
 * Теперь движение согласовано со свопом в шапке: выбранное имя едет справа налево на место
 * активного, и лента делает то же — уходящая уезжает влево и гаснет, новая въезжает справа.
 * Внутри одной ленты смена состояния (скелетон → колода, пусто по фильтру) — кроссфейд.
 *
 * Shop и Kids живут на одном экране, Даром на другом. Переход между ними идёт в два такта: пока
 * своп доигрывает в шапке старого экрана, эта лента уезжает влево и гаснет (`leaving`); потом
 * меняется экран, и новая лента въезжает справа. Смена экрана держит UI-поток, поэтому ничего
 * анимированного на неё не приходится. На холодном старте въезда нет: лента встаёт на место сразу.
 */
import type { ReactNode } from 'react';
import { useEffect, useState } from 'react';
import { StyleSheet } from 'react-native';
import Animated, {
  Easing,
  FadeIn,
  FadeInRight,
  FadeOut,
  FadeOutLeft,
  LayoutAnimationConfig,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { easeOut } from '../../theme';
import { feedSwitchCarry } from './FeedSwitcher';

const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
/** Новая лента въезжает справа чуть позже старта свопа в шапке: сначала глаз видит, куда нажал. */
const FEED_IN = FadeInRight.duration(380).delay(60).easing(EASE).reduceMotion(ReduceMotion.System);
const FEED_OUT = FadeOutLeft.duration(220).reduceMotion(ReduceMotion.System);
const STATE_IN = FadeIn.duration(240).easing(EASE).reduceMotion(ReduceMotion.System);
const STATE_OUT = FadeOut.duration(160).reduceMotion(ReduceMotion.System);

interface Props {
  /** Позиция ленты: её смена — переход между лентами. */
  feedKey: string;
  /** Грубое состояние ленты (загрузка, колода, пусто…): его смена — кроссфейд внутри ленты. */
  stateKey: string;
  /** Переход на ленту другого экрана начат: пока своп доигрывает в шапке, эта лента уезжает
   * влево и гаснет, а новая потом въедет справа уже на своём экране. */
  leaving?: boolean;
  children: ReactNode;
}

export function FeedStage({ feedKey, stateKey, leaving = false, children }: Props) {
  // Въезд при монтировании — только если это переход с другого экрана, а не открытие приложения.
  const [enterOnMount] = useState(() => feedSwitchCarry() != null);
  const leave = useSharedValue(0);
  useEffect(() => {
    leave.value = withTiming(leaving ? 1 : 0, {
      duration: 300,
      easing: EASE,
      reduceMotion: ReduceMotion.System,
    });
  }, [leaving, leave]);
  const leaveStyle = useAnimatedStyle(() => ({
    opacity: 1 - leave.value,
    transform: [{ translateX: -25 * leave.value }],
  }));
  return (
    <Animated.View style={[styles.fill, leaveStyle]}>
      <LayoutAnimationConfig skipEntering={!enterOnMount}>
        <Animated.View key={feedKey} style={styles.fill} entering={FEED_IN} exiting={FEED_OUT}>
          <Animated.View key={stateKey} style={styles.fill} entering={STATE_IN} exiting={STATE_OUT}>
            {children}
          </Animated.View>
        </Animated.View>
      </LayoutAnimationConfig>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
});
