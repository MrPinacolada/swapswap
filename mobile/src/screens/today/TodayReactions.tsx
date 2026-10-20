/**
 * «Как тебе?» на «Сегодня»: «Не очень / ♥ Нравится» и ответ после тапа (холст `Today`, `TodayLiked`).
 *
 * Владелец 20.10: «тапы на Нравится и Не очень вообще без анимации — надо сделать красиво». Грамматика
 * та, что принята на ревью холста (README: у «Нравится» кольцо, тень и «вдох», свечение снято):
 * - нажатие — кнопка вдавливается;
 * - «Нравится» — сердце вспыхивает, от кнопки расходится кольцо, кнопка делает «вдох», и только потом
 *   блок сменяется строкой «♥ В Шкафу · Отменить»: сердце в строке проявляется из точки, где было;
 * - «Не очень» — короткое вдавливание и мягкая смена на «Учту. Завтра соберу другой» (шторку
 *   «Что не так?» открывает экран);
 * - «Отменить» — обратная смена.
 * Смена — expo ease-out (`easeOut`), без пружин. «Уменьшение движения»: только плавная смена.
 */
import { Ionicons } from '@expo/vector-icons';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Reanimated, {
  Easing,
  FadeIn,
  FadeInDown,
  FadeOut,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withSequence,
  withTiming,
  ZoomIn,
} from 'react-native-reanimated';

import { color, dur, easeOut, font } from '../../theme';

const EXPO = Easing.bezier(...easeOut);
/** Сколько длится «Нравится» до смены на строку: вспышка сердца и кольцо успевают дочитаться. */
const LIKE_HOLD_MS = 460;
/** Старое гаснет до того, как новое начнёт проявляться. */
const LEAVE_MS = 120;
/** «Как тебе?» (20 + 22) + отступ 12 + кнопки 56. */
const ASK_H = 110;
/** Строка ответа: отступ 4 + строка 56 (холст `TodayLiked`: 16 + 44). */
const ROW_H = 60;

interface Props {
  reaction: 'like' | 'meh' | null;
  reduce: boolean;
  onLike: () => void;
  onMeh: () => void;
  onUndo: () => void;
}

export function TodayReactions({ reaction, reduce, onLike, onMeh, onUndo }: Props) {
  // Пока «Нравится» играет, кнопки остаются на экране, хотя ответ уже сохранён.
  const [celebrating, setCelebrating] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  const likeScale = useSharedValue(1);
  const mehScale = useSharedValue(1);
  const heart = useSharedValue(1);
  const ring = useSharedValue(0);

  const likeStyle = useAnimatedStyle(() => ({ transform: [{ scale: likeScale.get() }] }));
  const mehStyle = useAnimatedStyle(() => ({ transform: [{ scale: mehScale.get() }] }));
  const heartStyle = useAnimatedStyle(() => ({ transform: [{ scale: heart.get() }] }));
  const ringStyle = useAnimatedStyle(() => ({
    opacity: ring.get() === 0 ? 0 : 0.55 * (1 - ring.get()),
    transform: [{ scaleX: 1 + 0.08 * ring.get() }, { scaleY: 1 + 0.32 * ring.get() }],
  }));

  const answered = reaction != null && !celebrating;
  const frameH = useSharedValue(answered ? ROW_H : ASK_H);
  useEffect(() => {
    const to = answered ? ROW_H : ASK_H;
    frameH.set(reduce ? to : withDelay(LEAVE_MS, withTiming(to, { duration: dur.d2, easing: EXPO })));
  }, [answered, reduce, frameH]);
  const frameStyle = useAnimatedStyle(() => ({ height: frameH.get() }));

  const press = (v: typeof likeScale, down: boolean) => {
    if (reduce) return;
    v.set(withTiming(down ? 0.96 : 1, { duration: down ? 90 : dur.d1, easing: EXPO }));
  };

  const like = () => {
    if (celebrating) return;
    onLike();
    if (reduce) return;
    setCelebrating(true);
    heart.set(
      withSequence(withTiming(1.45, { duration: 160, easing: EXPO }), withTiming(1, { duration: 260, easing: EXPO })),
    );
    // «Вдох» холста (`td-breath`): чуть больше и обратно.
    likeScale.set(
      withSequence(withTiming(1.04, { duration: 200, easing: EXPO }), withTiming(1, { duration: 260, easing: EXPO })),
    );
    ring.set(0);
    ring.set(withTiming(1, { duration: LIKE_HOLD_MS, easing: EXPO }));
    timer.current = setTimeout(() => setCelebrating(false), LIKE_HOLD_MS);
  };

  // Смена строго по очереди: старое гаснет за LEAVE_MS, новое проявляется только после — иначе на
  // долю секунды оба видны друг поверх друга (владелец 20.10: «моргает»).
  const enterRow = (reduce ? FadeIn.duration(dur.d1) : FadeInDown.duration(dur.d2).easing(EXPO)).delay(LEAVE_MS);
  const enterAsk = (reduce ? FadeIn.duration(dur.d1) : FadeIn.duration(dur.d2).easing(EXPO)).delay(LEAVE_MS);
  const leave = FadeOut.duration(LEAVE_MS);

  let body: ReactNode;
  if (reaction === 'like' && !celebrating) {
    body = (
      <Reanimated.View key="liked" entering={enterRow} exiting={leave} style={styles.liked}>
        <Reanimated.View entering={reduce ? undefined : ZoomIn.duration(dur.d2).easing(EXPO)}>
          <Ionicons name="heart" size={20} color={color.onDeepAccent} />
        </Reanimated.View>
        <Text style={styles.likedText}>В Шкафу</Text>
        <Pressable onPress={onUndo} accessibilityRole="button" hitSlop={6} style={styles.undo}>
          <Text style={styles.undoText}>Отменить</Text>
        </Pressable>
      </Reanimated.View>
    );
  } else if (reaction === 'meh') {
    body = (
      <Reanimated.View key="meh" entering={enterRow} exiting={leave} style={styles.liked}>
        <Text style={[styles.likedText, styles.mehDone]}>Учту. Завтра соберу другой</Text>
        <Pressable onPress={onUndo} accessibilityRole="button" hitSlop={6} style={styles.undo}>
          <Text style={styles.undoText}>Отменить</Text>
        </Pressable>
      </Reanimated.View>
    );
  } else {
    body = (
      <Reanimated.View key="ask" entering={enterAsk} exiting={leave}>
        <Text style={styles.ask}>Как тебе?</Text>
        <View style={styles.answers}>
          <Reanimated.View style={[styles.mehWrap, mehStyle]}>
            <Pressable
              onPress={onMeh}
              onPressIn={() => press(mehScale, true)}
              onPressOut={() => press(mehScale, false)}
              disabled={celebrating}
              accessibilityRole="button"
              style={({ pressed }) => [styles.meh, pressed && styles.mehPressed]}
            >
              <Text style={styles.mehText}>Не очень</Text>
            </Pressable>
          </Reanimated.View>
          <Reanimated.View style={[styles.likeWrap, likeStyle]}>
            {/* Кольцо: контур кнопки расходится и гаснет. Под кнопкой, чтобы не перекрывать надпись. */}
            <Reanimated.View pointerEvents="none" style={[styles.ring, ringStyle]} />
            <Pressable
              onPress={like}
              onPressIn={() => press(likeScale, true)}
              onPressOut={() => {
                if (!celebrating) press(likeScale, false);
              }}
              accessibilityRole="button"
              accessibilityLabel="Нравится"
              style={styles.like}
            >
              <Reanimated.View style={heartStyle}>
                <Ionicons name="heart" size={20} color={color.white} />
              </Reanimated.View>
              <Text style={styles.likeText}>Нравится</Text>
            </Pressable>
          </Reanimated.View>
        </View>
      </Reanimated.View>
    );
  }
  // Высота блока не прыгает, а плавно переходит к новой (вместе с проявлением): заголовок и текст
  // выше мягко съезжают, без скачка и без пустоты на месте «Как тебе?».
  return <Reanimated.View style={[styles.frame, frameStyle]}>{body}</Reanimated.View>;
}

const styles = StyleSheet.create({
  ask: { marginTop: 20, fontFamily: font.semibold, fontSize: 17, lineHeight: 22, color: color.white },
  answers: { marginTop: 12, flexDirection: 'row', gap: 10 },
  mehWrap: { flex: 1 },
  meh: {
    height: 56,
    borderRadius: 13,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255,255,255,0.12)',
    borderWidth: 1.5,
    borderColor: 'rgba(255,255,255,0.32)',
  },
  mehPressed: { backgroundColor: 'rgba(255,255,255,0.2)' },
  mehText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  likeWrap: { flex: 1.6 },
  like: {
    height: 56,
    borderRadius: 13,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: color.accentDeep,
    borderWidth: 1.5,
    borderColor: 'rgba(245,198,166,0.55)',
    // Тень холста: кнопка держится над кадром.
    boxShadow: '0 2px 6px rgba(0,0,0,0.2)',
  },
  ring: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    bottom: 0,
    borderRadius: 13,
    borderWidth: 2,
    borderColor: color.onDeepAccent,
  },
  likeText: { fontFamily: font.bold, fontSize: 17, color: color.white },
  frame: { justifyContent: 'flex-end' },
  liked: { minHeight: 56, flexDirection: 'row', alignItems: 'center', gap: 8 },
  likedText: { flex: 1, fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.white },
  mehDone: { fontFamily: font.regular, color: 'rgba(255,255,255,0.86)' },
  undo: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 4 },
  // Холст `TodayLiked`: «Отменить» подчёркнуто — без рамки текст на кадре не читается как кнопка.
  undoText: { fontFamily: font.semibold, fontSize: 14, color: color.white, textDecorationLine: 'underline' },
});
