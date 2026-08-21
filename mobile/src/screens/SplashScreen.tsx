import { useEffect, useState } from 'react';
import { AccessibilityInfo, StyleSheet, View } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
} from 'react-native-reanimated';

import { color, easeOut, font } from '../theme';

/**
 * Холодный старт: держим экран, пока оживает сессия из сохранённого refresh-токена (B-07).
 *
 * Раньше здесь крутился голый `ActivityIndicator` на розовом фоне — владелец назвал это «розовым
 * лоадером» и справедливо: спиннер ничего не говорит о продукте и на медленной сети читается как
 * «сломалось». Теперь это открывашка лендинга (`frontend-landing/src/components/SplashScreen.vue`):
 * два `SWAP` друг под другом меняются местами. Тот же жест, что и на сайте, — первое, что человек
 * видит в приложении, узнаётся из рекламы.
 *
 * Отличие от лендинга: там анимация играет ОДИН раз и заканчивается разрезом со створками, потому
 * что длительность известна. Здесь длительность — это сеть, поэтому обмен зациклен, а ухода нет:
 * экран просто снимается, когда `auth.hydrated` переключается.
 *
 * Шрифт к этому моменту гарантированно загружен — App.tsx не рендерит дерево до `useFonts`.
 */

const SIZE = 46;
// Строка НАМЕРЕННО просторнее кегля. Тесные 0.84, как в CSS лендинга, в RN режут глифы: у Text
// строка — это ещё и клип, а прописные Unbounded ExtraBold выше своего line-box (owner: «буквы
// обрезаны»). Тесноту стопки даём отрицательным отступом ниже, а не удушением строки.
const LINE = Math.round(SIZE * 1.16);
// Насколько подтягиваем второе слово вверх, чтобы пара стояла так же плотно, как на сайте.
const TIGHTEN = Math.round(SIZE * 0.3);
// Видимый шаг между словами — на него они и меняются местами.
const STEP = LINE - TIGHTEN;

// Ритм — с лендинга (frontend-landing/src/components/SplashScreen.vue): там пауза DELAY_MS=1000,
// затем гэг SWAP_MS=900 с кейфреймами 0-18% покой, 50% полный сдвиг, 82-100% возврат. То есть
// само движение занимает 288мс в каждую сторону, а между проходами держится секундная пауза.
const PAUSE_MS = 1000;
const MOVE_MS = 288;

export function SplashScreen() {
  const shift = useSharedValue(0);
  const [reduceMotion, setReduceMotion] = useState<boolean | null>(null);

  useEffect(() => {
    let alive = true;
    void AccessibilityInfo.isReduceMotionEnabled().then((v) => {
      if (alive) setReduceMotion(v);
    });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (reduceMotion !== false) return; // ещё не знаем либо просили не двигать — вордмарк статичен
    shift.value = withRepeat(
      withSequence(
        // Пауза — ПЕРЕД обменом, как на сайте: вордмарк успевает прочитаться, и только потом
        // слова меняются местами. Возврат идёт сразу за уходом, без остановки в крайней точке.
        withDelay(PAUSE_MS, withTiming(1, { duration: MOVE_MS, easing: Easing.bezier(...easeOut) })),
        withTiming(0, { duration: MOVE_MS, easing: Easing.bezier(...easeOut) }),
      ),
      -1,
    );
  }, [reduceMotion, shift]);

  const topStyle = useAnimatedStyle(() => ({ transform: [{ translateY: shift.value * STEP }] }));
  const bottomStyle = useAnimatedStyle(() => ({ transform: [{ translateY: -shift.value * STEP }] }));

  return (
    <View style={styles.root} accessibilityRole="progressbar" accessibilityLabel="Загрузка SWAP">
      <View style={styles.mark} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
        <Animated.Text style={[styles.word, styles.wordTop, topStyle]}>SWAP</Animated.Text>
        <Animated.Text style={[styles.word, styles.wordBottom, bottomStyle]}>SWAP</Animated.Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: color.bg },
  // БЕЗ overflow: hidden. При тесной строке (0.84) глифы Unbounded выходят за line-box, и
  // клип срезал им макушки. На лендинге слой вордмарка тоже не обрезан — слова просто проезжают
  // друг сквозь друга, в этом и жест.
  mark: { alignItems: 'center' },
  word: {
    fontFamily: font.display,
    fontSize: SIZE,
    lineHeight: LINE,
    letterSpacing: -SIZE * 0.045,
    textTransform: 'uppercase',
    includeFontPadding: false, // Android: убирает лишние поля строки, иначе стопка разъезжается
    // Боковой воздух обязателен. Отрицательный трекинг укорачивает ИЗМЕРЕННУЮ ширину строки, а
    // чернила последнего глифа за неё выходят — и упираются в границу Text: у «P» срезало правый
    // край (owner 2026-08-21). Отступ одинаков с обеих сторон, поэтому центровка и сдвиг нижнего
    // слова не едут.
    paddingHorizontal: Math.round(SIZE * 0.1)
  },
  wordTop: { color: color.ink },
  // Сдвиг вправо и глубокая роза — как на лендинге: пара читается как одно клеймо, а не как
  // повтор. marginTop стягивает пару обратно после просторной строки.
  wordBottom: { color: color.accentDeep, marginLeft: SIZE * 0.16, marginTop: -TIGHTEN },
});
