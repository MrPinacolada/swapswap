/**
 * Колода досок мудборда — M1, M1′, M1″ (волна 3, `14-wave3-spec.md` 2.3, холст `MoodDeck`,
 * `MoodDeckStamp`, `MoodZoom`). Вправо — «моё» (штамп «МОЁ» под пальцем), влево — «не моё»,
 * «Пока не знаю» — кнопкой. Тап по доске — на весь экран со щипком (`PinchZoom`). Жест тот же,
 * что у колод магазинов: порог в четверть ширины, щелчок хаптики на пороге, улёт за край.
 *
 * Каждая доска — своя карточка со своим смещением и ключом по номеру доски. Улетевшая уходит
 * сама, а следующая к этому моменту уже на полном размере (`drag` = 1) и становится верхней тем
 * же экземпляром: без возврата старой доски в центр на кадр и без перезагрузки картинки. Иначе
 * доски дёргались на каждом свайпе (владелец 21.10).
 */
import { Ionicons } from '@expo/vector-icons';
import { forwardRef, memo, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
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

import { apiUrl } from '../../api/client';
import { haptics } from '../../lib/haptics';
import { font } from '../../theme';
import type { BoardVerdict, StyleBoard } from '../../types/style';
import { Img } from '../ui/Img';

const SPRING = {
  damping: 18,
  stiffness: 170,
  reduceMotion: ReduceMotion.System,
};
const FLING_MS = 230;
export const BOARD_ACCENT = '#9b3a57';
/** Пропорции досок (1024×1536, `backend/assets/style/img`): карточка принимает их, а не наоборот. */
const BOARD_RATIO = 2 / 3;

export interface BoardDeckHandle {
  decide: (verdict: BoardVerdict) => void;
}

interface Props {
  boards: StyleBoard[];
  onDecide: (board: StyleBoard, verdict: BoardVerdict) => void;
  onZoom: (board: StyleBoard) => void;
}

export const BoardDeck = forwardRef<BoardDeckHandle, Props>(function BoardDeck(
  { boards, onDecide, onZoom },
  ref,
) {
  const { width } = useWindowDimensions();
  // Насколько верхняя доска ушла к порогу, 0…1: по нему подрастает доска под ней.
  const drag = useSharedValue(0);
  const topRef = useRef<CardHandle>(null);
  const shown = boards.slice(0, 2);
  // Карточка по пропорциям доски, вписанная в свободное место: растянутая на всё место, она была уже
  // доски, и `cover` срезал края с заголовком и подписями (владелец 04.11).
  const [area, setArea] = useState<{ w: number; h: number } | null>(null);
  const fit =
    area == null
      ? null
      : area.w / area.h > BOARD_RATIO
        ? { width: area.h * BOARD_RATIO, height: area.h }
        : { width: area.w, height: area.w / BOARD_RATIO };

  useImperativeHandle(ref, () => ({ decide: (v) => topRef.current?.fling(v) }), []);
  const fling = (v: BoardVerdict) => topRef.current?.fling(v);

  return (
    <View style={styles.root}>
      <View
        style={styles.stack}
        onLayout={(e) => setArea({ w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height })}
      >
        {fit ? (
          <View style={fit}>
            {/* Верхняя — последней: она поверх. Ключ — номер доски, экземпляр переживает повышение. */}
            {shown
              .map((board, i) => (
                <DeckCard
                  key={board.n}
                  ref={i === 0 ? topRef : undefined}
                  board={board}
                  isTop={i === 0}
                  drag={drag}
                  width={width}
                  onDecide={onDecide}
                  onZoom={onZoom}
                />
              ))
              .reverse()}
          </View>
        ) : null}
      </View>
      <View style={styles.buttons}>
        <Pressable
          onPress={() => fling('no')}
          accessibilityRole="button"
          accessibilityLabel="Не моё"
          style={({ pressed }) => [styles.round, styles.no, pressed && styles.pressed]}
        >
          <Ionicons name="close" size={26} color="#272128" />
        </Pressable>
        <Pressable
          onPress={() => fling('unsure')}
          accessibilityRole="button"
          style={({ pressed }) => [styles.unsure, pressed && styles.pressed]}
        >
          <Text style={styles.unsureText}>Пока не знаю</Text>
        </Pressable>
        <Pressable
          onPress={() => fling('like')}
          accessibilityRole="button"
          accessibilityLabel="Нравится"
          style={({ pressed }) => [styles.round, styles.like, pressed && styles.pressed]}
        >
          <Ionicons name="heart" size={24} color="#ffffff" />
        </Pressable>
      </View>
    </View>
  );
});

interface CardHandle {
  fling: (verdict: BoardVerdict) => void;
}

interface CardProps {
  board: StyleBoard;
  isTop: boolean;
  drag: SharedValue<number>;
  width: number;
  onDecide: (board: StyleBoard, verdict: BoardVerdict) => void;
  onZoom: (board: StyleBoard) => void;
}

const DeckCard = memo(
  forwardRef<CardHandle, CardProps>(function DeckCard({ board, isTop, drag, width, onDecide, onZoom }, ref) {
    const offX = width * 1.4;
    const threshold = width * 0.25;
    const tx = useSharedValue(0);
    const ty = useSharedValue(0);
    const fade = useSharedValue(1);
    const crossed = useSharedValue(false);
    // Улетает — жесты по ней не трогают анимацию: палец, поймавший доску в полёте, отменял её, и
    // колода замерзала (гейт tester 21.10, M-14).
    const flying = useSharedValue(false);
    // Улетает: второй тап по кнопке во время полёта не решает ту же доску дважды.
    const gone = useRef(false);

    // Стала верхней — доска под ней снова начинает с малого. Новая нижняя монтируется в том же
    // коммите при `drag` = 1, но целиком закрыта верхней того же размера: сброс не виден.
    useEffect(() => {
      if (isTop) drag.value = 0;
    }, [isTop, drag]);

    const done = useCallback((verdict: BoardVerdict) => onDecide(board, verdict), [board, onDecide]);

    const fling = useCallback(
      (verdict: BoardVerdict) => {
        if (gone.current) return;
        gone.current = true;
        flying.value = true;
        const timing = {
          duration: FLING_MS,
          reduceMotion: ReduceMotion.System,
        };
        // Доска под ней дорастает до полного размера, пока эта улетает.
        drag.value = withTiming(1, timing);
        if (verdict === 'unsure') {
          haptics.tick();
          fade.value = withTiming(0, timing);
          ty.value = withTiming(-40, timing, (ok) => {
            if (ok) runOnJS(done)(verdict);
          });
          return;
        }
        haptics.commit();
        tx.value = withTiming(verdict === 'like' ? offX : -offX, timing, (ok) => {
          if (ok) runOnJS(done)(verdict);
        });
      },
      [drag, fade, ty, tx, offX, done, flying],
    );

    useImperativeHandle(ref, () => ({ fling }), [fling]);

    const detent = useCallback(() => haptics.tick(), []);
    const zoom = useCallback(() => onZoom(board), [board, onZoom]);

    const pan = Gesture.Pan()
      .enabled(isTop)
      .maxPointers(1)
      .activeOffsetX([-12, 12])
      .onBegin(() => {
        crossed.value = false;
      })
      .onUpdate((e) => {
        if (flying.value) return;
        tx.value = e.translationX;
        ty.value = e.translationY * 0.4;
        drag.value = Math.min(Math.abs(e.translationX) / threshold, 1);
        const past = Math.abs(e.translationX) > threshold;
        if (past && !crossed.value) {
          crossed.value = true;
          runOnJS(detent)();
        } else if (!past && crossed.value && Math.abs(e.translationX) < threshold * 0.72) {
          crossed.value = false;
        }
      })
      .onEnd((e) => {
        if (flying.value) return;
        const past = Math.abs(e.translationX) > threshold || Math.abs(e.velocityX) > 800;
        if (past) {
          runOnJS(fling)(e.translationX > 0 ? 'like' : 'no');
        } else {
          crossed.value = false;
          tx.value = withSpring(0, SPRING);
          ty.value = withSpring(0, SPRING);
          drag.value = withSpring(0, SPRING);
        }
      });
    const tap = Gesture.Tap()
      .enabled(isTop)
      .maxDuration(250)
      .onEnd(() => {
        if (flying.value) return;
        runOnJS(zoom)();
      });
    const gesture = Gesture.Exclusive(pan, tap);

    const cardStyle = useAnimatedStyle(() => {
      if (isTop) {
        return {
          opacity: fade.value,
          transform: [
            { translateX: tx.value },
            { translateY: ty.value },
            {
              rotate: `${interpolate(tx.value, [-width, 0, width], [-9, 0, 9])}deg`,
            },
            { scale: 1 },
          ],
        };
      }
      const p = drag.value;
      return {
        opacity: 0.7 + 0.3 * p,
        transform: [{ translateX: 0 }, { translateY: 0 }, { rotate: '0deg' }, { scale: 0.96 + 0.04 * p }],
      };
    });
    const stampStyle = useAnimatedStyle(() => ({
      opacity: interpolate(tx.value, [0, threshold], [0, 1], 'clamp'),
    }));

    return (
      <GestureDetector gesture={gesture}>
        <Animated.View
          style={[styles.card, cardStyle]}
          pointerEvents={isTop ? 'auto' : 'none'}
          accessible={isTop}
          importantForAccessibility={isTop ? 'yes' : 'no-hide-descendants'}
          accessibilityElementsHidden={!isTop}
          accessibilityRole="adjustable"
          accessibilityLabel={`${board.title}. Вправо нравится, влево не моё.`}
          accessibilityActions={[
            { name: 'like', label: 'Нравится' },
            { name: 'no', label: 'Не моё' },
            { name: 'unsure', label: 'Пока не знаю' },
            { name: 'activate', label: 'Увеличить' },
          ]}
          onAccessibilityAction={(e) => {
            const a = e.nativeEvent.actionName;
            if (a === 'activate') zoom();
            else fling(a as BoardVerdict);
          }}
        >
          <Img uri={apiUrl(board.img)} style={styles.img} contentFit="contain" recyclingKey={`board-${board.n}`} />
          <Animated.View style={[styles.stamp, stampStyle]} pointerEvents="none">
            <Text style={styles.stampText}>МОЁ</Text>
          </Animated.View>
        </Animated.View>
      </GestureDetector>
    );
  }),
);

const styles = StyleSheet.create({
  root: { flex: 1 },
  stack: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  card: {
    ...StyleSheet.absoluteFill,
    borderRadius: 24,
    overflow: 'hidden',
    backgroundColor: '#fdf7f9',
    // Холст `MoodDeck`: короткая тень у края и длинная тёплая снизу.
    boxShadow: '0 2px 6px rgba(44,42,38,0.06), 0 24px 50px -20px rgba(124,51,80,0.28)',
  },
  img: { width: '100%', height: '100%' },
  // Холст `MoodDeckStamp`: штамп залит акцентом, светлые буквы.
  stamp: {
    position: 'absolute',
    left: 18,
    top: 18,
    paddingHorizontal: 12,
    paddingVertical: 4,
    borderRadius: 10,
    borderWidth: 4,
    borderColor: BOARD_ACCENT,
    transform: [{ rotate: '-11deg' }],
    backgroundColor: BOARD_ACCENT,
  },
  stampText: {
    fontFamily: font.display,
    fontSize: 26,
    lineHeight: 30,
    letterSpacing: -0.5,
    color: '#fdf7f9',
  },
  buttons: {
    marginTop: 8,
    height: 56,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 24,
  },
  round: {
    width: 56,
    height: 56,
    borderRadius: 28,
    alignItems: 'center',
    justifyContent: 'center',
  },
  no: { backgroundColor: '#fdf7f9', borderWidth: 1.5, borderColor: '#e6d6dc' },
  like: { backgroundColor: BOARD_ACCENT },
  unsure: {
    height: 40,
    paddingHorizontal: 16,
    borderRadius: 999,
    backgroundColor: '#ece0e5',
    justifyContent: 'center',
  },
  unsureText: { fontFamily: font.semibold, fontSize: 14, color: '#6b5e64' },
  pressed: { opacity: 0.75 },
});
