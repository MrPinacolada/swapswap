/**
 * Общие куски картинки для сторис (`MoodShareScreen`): цвета бумаги и палитра мягкими пятнами.
 */
import { StyleSheet, useWindowDimensions, View } from 'react-native';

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

const styles = StyleSheet.create({
  spot: { position: 'absolute' },
  mist: { ...StyleSheet.absoluteFill, overflow: 'hidden' },
});
