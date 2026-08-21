import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import Animated, {
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useSharedValue,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { color, font, radius, shadow, space } from '../../theme';
import { Button } from '../ui/Button';

const SPRING = { damping: 18, stiffness: 180, reduceMotion: ReduceMotion.System } as const;
const FLING_MS = 180;

/**
 * D-55 PR-M1: нудж бота в деке, пока Telegram не подключён (после каждого 10-го свайпа).
 *
 * Это КАРТОЧКА, а не всплывашка (owner 2026-08-21: «хотел, чтобы просилка была карточкой как
 * шмотки»). Геометрия и жест — один в один со SwipeCard: занимает весь слот карточки, тот же
 * радиус и тень, таскается пальцем, за порогом улетает.
 *
 * ЧЕГО ОНА НАМЕРЕННО НЕ ДЕЛАЕТ: свайп вправо не подключает бота. Оба направления значат
 * «позже». Подключение — это согласие на передачу данных за рубеж (D-73), а согласие нельзя
 * получить смахиванием пальца: оно даётся осознанным тапом по кнопке, после которого человек
 * ещё раз видит текст про трансбордер в диалоге. Поэтому у карточки жест ОДНОЗНАЧНЫЙ —
 * убрать, — и никакой «take»-семантики, в отличие от вещей.
 *
 * В поток данных ленты карточка не попадает: `onSwiped` у настоящих карточек дёргает
 * /swipes/left|right с id вещи, а у ноджа id нет. Отсюда собственный жест вместо участия в
 * общей деке.
 */
export function TgNudgeCard({
  onConnect,
  onLater,
}: {
  onConnect: () => void;
  onLater: () => void;
}) {
  const { width } = useWindowDimensions();
  const threshold = width * 0.28;
  const offX = width * 1.15;
  const tx = useSharedValue(0);
  const ty = useSharedValue(0);

  const pan = Gesture.Pan()
    .maxPointers(1)
    .onUpdate((e) => {
      tx.value = e.translationX;
      ty.value = e.translationY;
    })
    .onEnd((e) => {
      const past = Math.abs(e.translationX) > threshold || Math.abs(e.velocityX) > 800;
      if (past) {
        tx.value = withTiming(
          e.translationX > 0 ? offX : -offX,
          { duration: FLING_MS, reduceMotion: ReduceMotion.System },
          (finished) => {
            if (finished) runOnJS(onLater)();
          },
        );
      } else {
        tx.value = withSpring(0, SPRING);
        ty.value = withSpring(0, SPRING);
      }
    });

  const anim = useAnimatedStyle(() => ({
    transform: [
      { translateX: tx.value },
      { translateY: ty.value },
      // Тот же наклон при уводе, что у карточки вещи — жест обязан ощущаться знакомым.
      { rotate: `${(tx.value / width) * 12}deg` },
    ],
  }));

  return (
    <View style={styles.root} accessibilityViewIsModal>
      <GestureDetector gesture={pan}>
        <Animated.View style={[styles.card, anim]}>
          <View style={styles.art}>
            <View style={styles.iconWrap}>
              <Ionicons name="paper-plane" size={34} color={color.accentDeep} />
            </View>
          </View>

          <View style={styles.body}>
            <Text style={styles.title}>Не пропусти свою вещь</Text>
            {/* Обещать «когда тебя выберут» и «ответят в сделке» — НЕПРАВДА: бот умеет ровно две
                нотификации, notify_credited и notify_no_credits (backend/app/services/
                tg_bot_service.py). Тот же текст правился в TgConnectSheet 21.08; здесь он остался
                незамеченным и всплыл при обходе на симуляторе. */}
            <Text style={styles.text}>
              Подключи Telegram — напишем, когда зачислится пополнение или закончатся примерки.
              И сразу подарим +2 примерки.
            </Text>
            <Button label="Подключить Telegram" onPress={onConnect} style={styles.cta} />
            <Pressable
              onPress={onLater}
              hitSlop={10}
              accessibilityRole="button"
              accessibilityLabel="Позже"
              style={styles.later}
            >
              <Text style={styles.laterText}>Позже</Text>
            </Pressable>
          </View>
        </Animated.View>
      </GestureDetector>
    </View>
  );
}

const styles = StyleSheet.create({
  // Слот карточки деки — те же координаты, что у `cardSlot` в SwipeDeck.
  // БЕЗ zIndex: кнопки «пропустить»/«беру» — сосед ниже по дереву и обязаны рисоваться ПОВЕРХ,
  // ровно как над карточкой вещи. С z-подъёмом карточка резала их пополам (owner 2026-08-21).
  root: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  card: {
    flex: 1,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.surface,
    ...shadow.float,
  },
  // Верх карточки живёт по законам фото у вещи: занимает основную площадь и держит взгляд.
  art: {
    flex: 1,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconWrap: {
    width: 84,
    height: 84,
    borderRadius: 42,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  body: { paddingHorizontal: space.gutter, paddingTop: 18, paddingBottom: 18, gap: 8 },
  title: {
    fontFamily: font.display,
    fontSize: 21,
    letterSpacing: -0.5,
    color: color.ink,
  },
  text: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  cta: { alignSelf: 'stretch', marginTop: 6 },
  later: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  laterText: { fontFamily: font.medium, fontSize: 14, color: color.muted },
});
