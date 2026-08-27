import { useEffect, useState } from 'react';
import { AccessibilityInfo, StyleSheet, View } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';

import { color, radius } from '../../theme';

/**
 * Подсказка «этот ряд листается вбок»: точка едет по дорожке слева направо.
 *
 * **Почему отдельный значок, а не движение самого ряда.** Сначала подсказкой был сдвиг ленты:
 * она отъезжала на треть карточки и возвращалась. Владелец забраковал (2026-08-25) — и по делу.
 * Сдвинувшийся и вернувшийся ряд неотличим от подлагивания: движение произошло, а СМЫСЛА в нём
 * не прочитывается, потому что показывать было нечего, кроме самого факта смещения. Значок
 * читается как инструкция к жесту, а не как поведение интерфейса.
 *
 * Дорожка с бегунком, а не палец и не стрелка: палец на 12pt превращается в кляксу, стрелка
 * говорит «дальше», а не «проведи», и обе тянут внимание сильнее, чем заслуживает подсказка.
 * Точка в овале — знакомый по чужим приложениям жест-индикатор, и он тихий.
 *
 * **Цикл конечный, три прохода.** Вечная петля превращается в мигающий баннер: глаз цепляется за
 * неё всё время, что человек выбирает, и мешает делать ровно то, к чему звала.
 */

const TRACK_W = 56;
const TRACK_H = 18;

const DOT = 12;
const PAD = 3;
const TRAVEL = TRACK_W - DOT - PAD * 2;

const RUNS = 3;
const GO = 640;
const HOLD = 260;

interface Props {
  /** Показывать. Гаснет по первому касанию ряда и больше не возвращается. */
  visible: boolean;
}

export function SwipeHint({ visible }: Props) {
  const x = useSharedValue(0);
  const fade = useSharedValue(0);
  // Системная настройка «уменьшить движение»: неподвижная точка в дорожке читается как индикатор
  // загрузки, поэтому не рисуем ничего вовсе. Ряд от этого не перестаёт листаться.
  const [reduce, setReduce] = useState<boolean | null>(null);

  useEffect(() => {
    let alive = true;
    void AccessibilityInfo.isReduceMotionEnabled().then((v) => {
      if (alive) setReduce(v);
    });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!visible || reduce !== false) return;
    x.value = 0;
    // ОДНО присваивание на значение. Два подряд не складываются: второе отменяет первое. В
    // первой редакции проявление затиралось отложенным угасанием, и точка не появлялась вовсе.
    fade.value = withSequence(
      withTiming(1, { duration: 200, reduceMotion: ReduceMotion.System }),
      withDelay(
        RUNS * (GO + HOLD),
        withTiming(0, { duration: 260, reduceMotion: ReduceMotion.System }),
      ),
    );
    x.value = withDelay(
      200,
      withRepeat(
        withSequence(
          withTiming(TRAVEL, {
            duration: GO,
            easing: Easing.inOut(Easing.quad),
            reduceMotion: ReduceMotion.System,
          }),
          withTiming(TRAVEL, { duration: HOLD, reduceMotion: ReduceMotion.System }),
          withTiming(0, { duration: 0, reduceMotion: ReduceMotion.System }),
        ),
        RUNS,
        false,
        undefined,
        ReduceMotion.System,
      ),
    );
  }, [visible, reduce, x, fade]);

  const dot = useAnimatedStyle(() => ({ transform: [{ translateX: x.value }] }));
  const wrap = useAnimatedStyle(() => ({ opacity: fade.value }));

  const hidden = !visible || reduce !== false;

  // МЕСТО ПОД ПОДСКАЗКУ ЗАНЯТО ВСЕГДА, даже когда самой подсказки нет. Она пропадает дважды и оба
  // раза не вовремя: по первому касанию ряда — то есть ровно когда палец уже ведёт скролл — и на
  // старте, пока не приехала системная настройка «уменьшить движение». Если бы её высота уходила
  // из раскладки, соседи каждый раз прыгали бы: на выборе фигуры ряд центрирован в свободной
  // высоте, и пропажа 18pt сдвигала бы его на девять — посреди жеста, отбирая у скролла инерцию
  // (owner 2026-08-27: «анимация скролла пропадает и экран дрыгается»).
  //
  // Держать след — забота самой подсказки, а не тех, кто её ставит: снаружи об этом надо ЗНАТЬ,
  // а знание в чужой файл не переносится. Резерв высоты через экспортированную константу это же и
  // доказал — он ставил вычисление стилей соседа в зависимость от порядка вычисления модулей.
  return (
    <View style={styles.slot} pointerEvents="none">
      {hidden ? null : (
        <Animated.View
          style={[styles.track, wrap]}
          // Для скринридера подсказки нет: он и так объявляет ряд прокручиваемым, а лишний объект
          // без действия только удлиняет обход экрана.
          accessibilityElementsHidden
          importantForAccessibility="no-hide-descendants"
        >
          <Animated.View style={[styles.dot, dot]} />
        </Animated.View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  // Постоянный след подсказки: размер тот же, что у дорожки, и он есть всегда — см. комментарий
  // у разметки о том, почему это забота самой подсказки.
  slot: { width: TRACK_W, height: TRACK_H, alignSelf: 'center' },
  track: {
    width: TRACK_W,
    height: TRACK_H,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    justifyContent: 'center',
    paddingLeft: PAD,
    alignSelf: 'center',
  },
  dot: {
    width: DOT,
    height: DOT,
    borderRadius: radius.pill,
    backgroundColor: color.primaryDeep,
  },
});
