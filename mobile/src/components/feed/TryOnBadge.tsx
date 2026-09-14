import { Ionicons } from '@expo/vector-icons';
import { Image } from 'expo-image';
import { StyleSheet, Text, View } from 'react-native';

import { CARD_CHIP_MAX_FONT_SCALE } from '../../lib/narrowLayout';
import { color, font, radius } from '../../theme';

/** Тон кадра под бейджем. Принимается ради общего интерфейса верхнего ряда (сегмент-бар красится
 *  по нему), но САМ бейдж от тона не зависит: белая пилюля с чернильным словом читается и на
 *  светлом, и на тёмном фото — ей не нужно переворачивать материал. */
export type TryOnTone = 'dark' | 'light';

/** Градиентное кольцо (бирюза → зелёный → фиолетовый → маджента) из трёх кусков: левая крышка,
 *  растяжимая середина, правая крышка. Внутри кольца прозрачно, поэтому заливка пилюли может быть
 *  стеклянной. Середина — две волосяные линии, растягивать её можно на любую ширину без
 *  искажений; крышки — полукруги радиусом в половину высоты, их не трогаем. Растр, потому что ни
 *  `react-native-svg`, ни `expo-linear-gradient` в сборке нет. Толщина 1 pt (owner: «бордер
 *  тоньше»), высота ровно `PILL_H`. */
const RING_L = require('../../assets/tryon-ring-l.png');
const RING_M = require('../../assets/tryon-ring-m.png');
const RING_R = require('../../assets/tryon-ring-r.png');
const RING_W = 1;
/** Высота пилюли — та же, что у пилюли баллов (~32 px); кольцо нарисовано ровно под неё. */
const PILL_H = 32;
const CAP_W = PILL_H / 2;

/**
 * «Try on» — белая пилюля в градиентной рамке с искрами слева (референс владельца 2026-09-14,
 * «Try It»). Слово по-английски намеренно, решение владельца.
 *
 * Как сделана рамка без градиентов в сборке: три картинки-куска кольца лежат под содержимым
 * (см. `RING_L/M/R`), заливка пилюли внутри них полупрозрачная. Никаких масок и SVG.
 *
 * Visual only (pointerEvents none): the tap is caught by the deck gesture (SwipeDeck try-on
 * hit-zone), so the badge never fights the swipe / photo-nav.
 *
 * M-04: раньше бейдж стоял абсолютом top/right, а слева, в такой же абсолютной пилюле, сидели
 * баллы — две абсолютные соседки не знают друг о друге и в узком окне наезжали одна на другую.
 * Теперь обе живут в одном ряду (`justifyContent: 'space-between'`), и наложение стало
 * невозможным как класс, а не маловероятным по арифметике. Координаты при этом те же: ряд стоит
 * на top 22 между полями 14.
 *
 * @param compact — без слова, только искры. Аффорданс держится ими: в окне шириной ~194 dp слово
 * физически не соседствует с пилюлей баллов.
 * @param tone — см. `TryOnTone`: принимается, на вид не влияет.
 */
export function TryOnBadge({
  compact = false,
  tone = 'dark',
}: {
  compact?: boolean;
  tone?: TryOnTone;
}) {
  void tone;
  return (
    <View style={styles.ring} pointerEvents="none">
      <View style={styles.ringArt}>
        <Image source={RING_L} style={styles.cap} contentFit="fill" />
        <Image source={RING_M} style={styles.mid} contentFit="fill" />
        <Image source={RING_R} style={styles.cap} contentFit="fill" />
      </View>
      <View style={[styles.pill, compact && styles.pillCompact]}>
        <Ionicons name="sparkles-outline" size={14} color={color.ink} />
        {compact ? null : (
          <Text
            style={styles.text}
            numberOfLines={1}
            maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
          >
            Try on
          </Text>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  ring: {
    height: PILL_H,
    borderRadius: radius.pill,
    overflow: 'hidden',
    padding: RING_W,
    // Ряд ужимает соседа, а не эту пилюлю: она и так на грани минимального тап-таргета.
    flexShrink: 0,
  },
  ringArt: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, flexDirection: 'row' },
  cap: { width: CAP_W, height: PILL_H },
  mid: { flex: 1, height: PILL_H },
  pill: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingLeft: 11,
    paddingRight: 13,
    borderRadius: radius.pill,
    // «Стекло» (owner 2026-09-14): полупрозрачная заливка, фото просвечивает. Настоящего блюра
    // нет: `expo-blur` — нативный модуль, его нет ни в зависимостях, ни в сборках 0.1.0/0.1.1
    // (проверено разбором APK), по OTA он не приедет. Когда появится в следующей нативной сборке,
    // сюда встаёт BlurView под тем же клипом, заливка остаётся его подложкой.
    backgroundColor: 'rgba(255,255,255,0.62)',
  },
  // Без слова пилюля становится круглой: боковые поля выравниваются под одни искры.
  pillCompact: { paddingLeft: 7, paddingRight: 7 },
  // Средний, не жирный (owner: «слишком жирное»); контур искр вместо заливки по той же причине.
  text: { color: color.ink, fontFamily: font.medium, fontSize: 14, lineHeight: 18 },
});
