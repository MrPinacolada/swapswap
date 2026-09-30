/**
 * Айдентика слоя SWAP Kids (D-83 §5.2) — вордмарк и фон-паттерн.
 *
 * Жила внутри FeedScreen, пока Kids был режимом ОДНОГО экрана. Слой — это уже не один экран:
 * те же два элемента носят «Отдать» и «Мою одежду», и именно повторение делает ощущение
 * другого места. Копипаста букв по трём файлам развалилась бы на первом же тюнинге палитры,
 * поэтому идентичность живёт в одном модуле.
 *
 * Оба элемента — ХРОМ, а не данные. Ни один из них ничего не гейтит и ничего не прячет:
 * баланс, сделки, бейджи и рейтинг общие для обоих слоёв (D-83 §5.4).
 */
import { useEffect } from 'react';
import { StyleSheet, Text } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { dur, easeOut, font } from '../../theme';

// Owner: не чип, а текст размером заголовка, каждая буква — свой цвет ИЗ фонового паттерна
// (палитра сэмплирована с ассета PIL'ом). Пер-буквенная раскраска — owner-тюнинг: горчичный
// только на S и i, в WAP не использовать (сливается). Тона — палитра фона, но углублённые
// (owner: пастель для текста «блеклая»): тот же хью, больше насыщенности, меньше светлоты.
// Экспорт — для переключателя лент (`feed/FeedSwitcher`, D-169): там «SWAP» и «Kids» стоят
// отдельными элементами, а буквы обязаны остаться теми же.
export const KIDS_LETTERS: [string, string | null][] = [
  ['S', '#C7901B'], // горчичный
  ['W', '#F4707E'], // лосось
  ['A', '#3FAEB0'], // мята
  ['P', '#6F6E6C'], // серый
  [' ', null],
  ['K', '#F4707E'],
  ['i', '#C7901B'], // горчичный
  ['d', '#3FAEB0'],
  ['s', '#6F6E6C'],
];

/** Размер по умолчанию = `type.screen`: на ленте вордмарк САМ является заголовком экрана.
 * На вторичных экранах он идёт приложением к их собственному заголовку и должен быть тише —
 * там вызывающий передаёт size меньше. */
const WORDMARK_SIZE = 21;

interface WordmarkProps {
  /** Кегль в pt. 21 = заголовок экрана (лента); 16 — приложение к чужому заголовку. */
  size?: number;
}

export function KidsWordmark({ size = WORDMARK_SIZE }: WordmarkProps) {
  const scale = size / WORDMARK_SIZE;
  return (
    <Text
      style={[
        styles.wordmark,
        // Межбуквенное и интерлиньяж тянутся за кеглем, иначе на 16pt буквы расползаются.
        { fontSize: size, lineHeight: Math.round(26 * scale), letterSpacing: -0.6 * scale },
      ]}
      numberOfLines={1}
      // Экранному диктору незачем читать вордмарк по буквам-спанам.
      accessibilityLabel="SWAP Kids"
    >
      {KIDS_LETTERS.map(([ch, c], i) => (
        <Text key={i} style={c ? { color: c } : undefined}>
          {ch}
        </Text>
      ))}
    </Text>
  );
}

// Owner-ассет фона детской ленты (Rainbow_Space_Pattern_01 — бесшовный тайл, ужат до 1600px и
// объявлен @2x → тайл 800pt). resizeMode="repeat" — бесшовная укладка без масштабирования.
const KIDS_BG = require('../../assets/kids-bg.jpg');
const EASE = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);

interface BackdropProps {
  /** Слой активен. Картинка ВСЕГДА в дереве, анимируется только opacity — иначе на входе в
   * режим кадр моргает белым, пока декодируется JPEG. */
  active: boolean;
  /** Непрозрачность в активном состоянии. 1 — лента: паттерн виден целиком, поверх него лежат
   * непрозрачные карточки. Меньше — экраны, где текст лежит ПРЯМО на фоне («Отдать», «Моя
   * одежда»): там паттерн на полную съедает контраст подписей (`color.muted` — 4.6:1 на bg,
   * запаса почти нет). */
  strength?: number;
  /** С какой непрозрачности начать при монтировании. Лента монтируется заново при переходе между
   * экранами (Shop или Kids ↔ Даром, D-169): без этого паттерн включался и выключался рывком, а
   * так он перетекает из того, что было на прошлом экране. */
  from?: number;
}

export function KidsBackdrop({ active, strength = 1, from }: BackdropProps) {
  const opacity = useSharedValue(from ?? (active ? strength : 0));
  useEffect(() => {
    opacity.value = withTiming(active ? strength : 0, {
      duration: dur.d3,
      easing: EASE,
      reduceMotion: ReduceMotion.System,
    });
  }, [active, strength, opacity]);
  const style = useAnimatedStyle(() => ({ opacity: opacity.value }));
  return <Animated.Image source={KIDS_BG} resizeMode="repeat" style={[styles.bg, style]} />;
}

const styles = StyleSheet.create({
  // Цвета букв задаются пер-спаном выше; здесь только гарнитура.
  wordmark: { fontFamily: font.display },
  bg: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    // width/height undefined + resizeMode="repeat": RN тайлит исходный размер, а не растягивает.
    width: undefined,
    height: undefined,
    pointerEvents: 'none',
  },
});
