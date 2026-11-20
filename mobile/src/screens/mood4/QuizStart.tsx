/**
 * Анкета v4, Г1 «Мудборд, в котором хочется оказаться» (холст Mb4Start): веер из трёх мудбордов,
 * что будет и сколько займёт, «Начать». Картинки веера — мудборды без людей из прогона 18.11.
 */
import { Image } from 'expo-image';
import { StyleSheet, Text, View, useWindowDimensions } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font } from '../../theme';
import { M4Main, M4Sub, M4Title, PAPER } from './parts';

const FAN = [
  { src: require('../../../assets/mood4/n2.jpg'), dx: -85, top: 46, rot: '-8deg' },
  { src: require('../../../assets/mood4/n3.jpg'), dx: 85, top: 46, rot: '8deg' },
  { src: require('../../../assets/mood4/n1.jpg'), dx: 0, top: 24, rot: '0deg' },
] as const;
const CARD_W = 176;
const CARD_H = 220;

export function QuizStart({ onStart, label = 'Начать' }: { onStart: () => void; label?: string }) {
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <View style={[styles.fan, { width }]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
        {FAN.map((f, i) => (
          <Image
            key={i}
            source={f.src}
            contentFit="cover"
            style={[
              styles.card,
              { left: width / 2 - CARD_W / 2 + f.dx, top: f.top, transform: [{ rotate: f.rot }] },
            ]}
          />
        ))}
      </View>
      <M4Title top={6}>Мудборд, в котором хочется оказаться</M4Title>
      <M4Sub>
        Покажу стили по одному: название и несколько слов. Скажи, твой ли это стиль. Слова можно отметить: одно
        нажатие «да», второе «нет».
      </M4Sub>
      <Text style={styles.small}>
        28 стилей, пара вопросов о себе и что ты носишь, около 6 минут. В конце три фото, их можно пропустить.
      </Text>
      <View style={styles.flex} />
      <M4Main label={label} onPress={onStart} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  flex: { flex: 1 },
  fan: { height: 330, marginLeft: -24, marginTop: 14 },
  card: {
    position: 'absolute',
    width: CARD_W,
    height: CARD_H,
    borderRadius: 16,
    shadowColor: '#272128',
    shadowOpacity: 0.4,
    shadowRadius: 17,
    shadowOffset: { width: 0, height: 16 },
  },
  small: { marginTop: 12, fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.muted },
});
