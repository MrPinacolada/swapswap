/**
 * Общие куски экранов коллажа (волна 5, холст v97: `MoodBuild`, `MoodBuildLong`, `MoodError`).
 *
 * «Рецепт» — из чего рисую: животное, растение, место, палитра и её фото последним, карточки
 * появляются по одной; под ними три слова. Кадр 2:3 — её палитра мягкими пятнами: модель не
 * отдаёт картинку по частям, поэтому «проявление» наше — пятна резче к каждому шагу.
 */
import { useEffect } from 'react';
import { StyleSheet, Text, useWindowDimensions, View, type ViewStyle } from 'react-native';
import Animated, {
  Easing,
  FadeIn,
  ReduceMotion,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';

import { apiUrl } from '../../api/client';
import { font } from '../../theme';
import type { CollageStep, StylePaletteColor, StyleState } from '../../types/style';
import { Img } from '../ui/Img';

export const MOOD = {
  paper: '#F3EEE7',
  ink: '#272128',
  muted: '#6b5e64',
  line: '#e6d6dc',
  dark: '#232323',
  surface: '#fdf7f9',
  dim: '#b3a6ac',
  rose: '#9b3a57',
  pulse: '#a8425f',
} as const;

export const STEP_LABEL: Record<CollageStep, string> = {
  prompt: 'Пишу описание',
  draw: 'Рисую',
  check: 'Проверяю',
};

/** `#RRGGBB` → `rgba(…)`: градиенту нужна прозрачность цвета, а не слоя. */
function rgba(hex: string, a: number) {
  const n = /^#[0-9a-f]{6}$/i.test(hex) ? parseInt(hex.slice(1), 16) : 0x9b9590;
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

/** Пятна холста v97–v100 на 390×844: круг `s` с размытием 70 и прозрачностью .42, цвета палитры по порядку. */
const MIST: { x: number; y: number; s: number }[] = [
  { x: -90, y: 40, s: 300 },
  { x: 250, y: -60, s: 280 },
  { x: -40, y: 420, s: 260 },
  { x: 230, y: 330, s: 240 },
  { x: 90, y: 640, s: 300 },
  { x: 260, y: 600, s: 260 },
];

/**
 * Её палитра размытыми пятнами на бумаге экранов коллажа (M10⁰, M10, M11, шеринг). Без нативного блюра —
 * радиальным градиентом на круг плюс ореол 60, как пятна анкеты (`PaperSpots`). Палитры нет — одна бумага.
 */
export function PaletteMist({ palette }: { palette: string[] }) {
  const { width, height } = useWindowDimensions();
  if (!palette.length) return null;
  const kx = width / 390;
  const ky = height / 844;
  return (
    <View style={styles.mist} pointerEvents="none">
      {MIST.map((m, i) => {
        const hex = palette[i % palette.length] ?? '#CEC8C2';
        return (
          <View
            key={`${i}:${hex}`}
            style={[
              styles.spot,
              {
                left: m.x * kx - 60,
                top: m.y * ky - 60,
                width: m.s + 120,
                height: m.s + 120,
                experimental_backgroundImage: `radial-gradient(circle closest-side, ${rgba(hex, 0.42)} 0%, ${rgba(hex, 0.3)} 40%, ${rgba(hex, 0)} 100%)`,
              },
            ]}
          />
        );
      })}
    </View>
  );
}

export interface RecipeCard {
  key: string;
  uri?: string | null;
  palette?: string[];
  face?: boolean;
}

/** Карточки «рецепта» из ответов анкеты; её фото — последним, только когда рисуем с ней. */
export function recipeCards(state: StyleState | null, faceUri: string | null): RecipeCard[] {
  if (!state) return [];
  const a = state.answers;
  const pick = (list: { key: string; img?: string | null }[], key: string | null | undefined) => {
    const img = key ? list.find((o) => o.key === key)?.img : null;
    return img ? apiUrl(img) : null;
  };
  const cards: RecipeCard[] = [];
  const animal = pick(state.animals, a.animal);
  if (animal) cards.push({ key: 'animal', uri: animal });
  const plant = pick(state.plants, a.refine?.plant);
  if (plant) cards.push({ key: 'plant', uri: plant });
  const place = pick(state.places, a.refine?.place?.[0]);
  if (place) cards.push({ key: 'place', uri: place });
  const palette = (state.profile?.palette ?? []).map((c: StylePaletteColor) => c.hex).slice(0, 6);
  if (palette.length) cards.push({ key: 'palette', palette });
  if (faceUri) cards.push({ key: 'face', uri: faceUri, face: true });
  return cards;
}

export function Recipe({ cards, words }: { cards: RecipeCard[]; words: string[] }) {
  return (
    <View accessibilityLabel="Из чего рисую">
      <View style={styles.recipe}>
        {cards.map((c, i) => (
          <Animated.View
            key={c.key}
            entering={FadeIn.delay(i * 200).duration(260).reduceMotion(ReduceMotion.System)}
            style={[styles.card, c.face && styles.cardFace, c.palette && styles.cardPalette]}
          >
            {c.palette ? (
              <View style={styles.dots}>
                {c.palette.map((hex, j) => (
                  <View key={`${j}:${hex}`} style={[styles.dot, { backgroundColor: hex }]} />
                ))}
              </View>
            ) : (
              <Img uri={c.uri} style={styles.cardImg} contentFit="cover" contentPosition={c.face ? 'top' : 'center'} />
            )}
          </Animated.View>
        ))}
      </View>
      {words.length ? <Text style={styles.words}>{words.join(' · ')}</Text> : null}
    </View>
  );
}

const SPOTS: { pos: ViewStyle; size: number }[] = [
  { pos: { left: -70, top: -50 }, size: 260 },
  { pos: { right: -60, top: -20 }, size: 230 },
  { pos: { left: 20, top: 110 }, size: 200 },
  { pos: { right: -30, top: 170 }, size: 220 },
  { pos: { left: -50, bottom: -40 }, size: 240 },
  { pos: { right: -40, bottom: -50 }, size: 240 },
];

/**
 * Кадр 2:3 в её палитре. `step` резче к каждому шагу: мягкий слой всегда, резкий проявляется;
 * пятна медленно плывут. `step = null` — сборка встала, кадр неподвижный и мягкий.
 */
export function PaletteFrame({
  palette,
  step,
  label,
  width,
  height = Math.round(width * 1.5),
}: {
  palette: string[];
  step: CollageStep | null;
  label?: string | null;
  width: number;
  /** 2:3 по умолчанию; на сбое ниже (холст `MoodError`: 288×360) — под ним карточка и кнопка. */
  height?: number;
}) {
  const reduce = useReducedMotion();
  const sharp = useSharedValue(0);
  const drift = useSharedValue(0);
  const target = step === 'check' ? 1 : step === 'draw' ? 0.55 : step === 'prompt' ? 0.2 : 0;
  useEffect(() => {
    sharp.value = withTiming(target, { duration: reduce ? 0 : 900, easing: Easing.out(Easing.cubic) });
  }, [target, reduce, sharp]);
  useEffect(() => {
    if (reduce || step == null) {
      drift.value = 0;
      return;
    }
    drift.value = withRepeat(withTiming(1, { duration: 6000, easing: Easing.inOut(Easing.sin) }), -1, true);
  }, [reduce, step, drift]);
  const sharpStyle = useAnimatedStyle(() => ({ opacity: sharp.value }));
  const driftStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: drift.value * 14 - 7 }, { translateY: drift.value * -10 + 5 }],
  }));
  const tones = palette.length ? palette : ['#CEC8C2', '#686C70', '#B18C70'];
  const spot = (soft: boolean) =>
    SPOTS.map((s, i) => {
      const hex = tones[i % tones.length] ?? '#CEC8C2';
      const img = soft
        ? `radial-gradient(circle closest-side, ${rgba(hex, 0.75)} 0%, ${rgba(hex, 0.35)} 45%, ${rgba(hex, 0)} 100%)`
        : `radial-gradient(circle closest-side, ${rgba(hex, 0.95)} 0%, ${rgba(hex, 0.85)} 55%, ${rgba(hex, 0)} 100%)`;
      return (
        <View
          key={`${soft ? 's' : 'h'}${i}`}
          style={[styles.spot, s.pos, { width: s.size, height: s.size * 1.2, experimental_backgroundImage: img }]}
        />
      );
    });
  return (
    <View
      accessibilityRole="image"
      accessibilityLabel={label ? `Коллаж рисуется: ${label}` : 'Коллаж рисуется'}
      style={[styles.frame, { width, height }]}
    >
      <Animated.View style={[StyleSheet.absoluteFill, driftStyle]}>
        {spot(true)}
        <Animated.View style={[StyleSheet.absoluteFill, sharpStyle]}>{spot(false)}</Animated.View>
      </Animated.View>
      {label ? (
        <View style={styles.pill}>
          <View style={styles.pulse} />
          <Text style={styles.pillText}>{label}</Text>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  recipe: { marginTop: 16, flexDirection: 'row', gap: 8 },
  card: { width: 56, height: 72, borderRadius: 12, overflow: 'hidden', backgroundColor: '#ece0e5' },
  cardFace: { borderWidth: 2, borderColor: MOOD.ink },
  cardPalette: {
    backgroundColor: MOOD.surface,
    borderWidth: 1,
    borderColor: MOOD.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  cardImg: { width: '100%', height: '100%' },
  dots: { width: 32, flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  dot: { width: 12, height: 12, borderRadius: 6 },
  words: { marginTop: 8, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: MOOD.ink },
  frame: {
    alignSelf: 'center',
    marginTop: 14,
    borderRadius: 20,
    overflow: 'hidden',
    backgroundColor: '#E3DBD3',
    borderWidth: 1,
    borderColor: MOOD.line,
  },
  spot: { position: 'absolute' },
  mist: { ...StyleSheet.absoluteFill, overflow: 'hidden' },
  pill: {
    position: 'absolute',
    left: 12,
    bottom: 12,
    height: 32,
    paddingHorizontal: 12,
    borderRadius: 16,
    backgroundColor: 'rgba(253,247,249,0.9)',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  pulse: { width: 8, height: 8, borderRadius: 4, backgroundColor: MOOD.pulse },
  pillText: { fontFamily: font.semibold, fontSize: 14, color: MOOD.ink },
});
