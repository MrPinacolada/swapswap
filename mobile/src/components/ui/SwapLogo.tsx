import { StyleSheet, Text, useWindowDimensions, View } from 'react-native';

import { color, font, space } from '../../theme';

// B-43: static «swap swap» wordmark — two stacked SWAPs (ink + deep-rose), Unbounded (font.display),
// same as the landing. Bottom word nudged right by 0.16em (landing's sw--b margin-left). Unbounded
// ExtraBold is wide, so each word auto-fits the width MINUS the stagger — the shifted bottom «P» can
// never clip. LH above the cap height → no vertical clip; tight vertical stack via negative marginTop.
const SIZE = 60;
const LH_RATIO = 68 / 60; // line box above cap height — no vertical clip
const OVERLAP_RATIO = -18 / 60; // pull the 2nd SWAP up for a tight stacked wordmark
const STAGGER_RATIO = 0.16; // landing's sw--b margin-left: 0.16em
const TRACKING_RATIO = -2.7 / 60;
// Ширина слова «SWAP» этим шрифтом в долях кегля. ЗАМЕРЕНО по рендеру на симуляторе
// (225pt при кегле 60), а не прикинуто: именно прикидка ширины Unbounded ExtraBold уже
// однажды обрезала букву на баннере.
const WORD_RATIO = 3.75

/** `size` — кегль вордмарка явно; без него — по ширине экрана. `onDeep` — на глубокой розе (вход). */
export function SwapLogo({ size: fixed, onDeep }: { size?: number; onDeep?: boolean } = {}) {
  const { width } = useWindowDimensions();
  // Кегль СЧИТАЕМ, а не отдаём `adjustsFontSizeToFit`. Тот API на iOS схлопывал вордмарк до
  // нечитаемых пикселей — воспроизведено на экране кода 2026-08-18, снимок с симулятора: с ним
  // логотип в несколько пикселей, без него рисуется верно. Расчёт ещё и детерминирован: размер
  // не зависит от того, сколько раз экран перерисовался.
  const avail = Math.max(160, width - space.gutter * 2 - 2);
  const size = fixed ?? Math.min(SIZE, Math.floor(avail / (WORD_RATIO + STAGGER_RATIO)));
  const word = {
    fontSize: size,
    lineHeight: Math.round(size * LH_RATIO),
    letterSpacing: size * TRACKING_RATIO,
  };
  return (
    <View style={styles.wrap} accessibilityRole="image" accessibilityLabel="SWAP">
      <Text numberOfLines={1} style={[styles.word, styles.a, onDeep && styles.aDeep, word]}>
        SWAP
      </Text>
      <Text
        numberOfLines={1}
        style={[
          styles.word,
          styles.b,
          onDeep && styles.bDeep,
          word,
          { marginTop: Math.round(size * OVERLAP_RATIO), marginLeft: Math.round(size * STAGGER_RATIO) },
        ]}
      >
        SWAP
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { alignItems: 'flex-start' },
  word: { fontFamily: font.display, textTransform: 'uppercase' },
  a: { color: color.ink },
  b: { color: color.accentDeep },
  aDeep: { color: color.onDeep },
  bDeep: { color: color.onDeepAccent },
});
