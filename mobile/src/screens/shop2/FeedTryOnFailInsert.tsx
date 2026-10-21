/**
 * 13е‴ — сбой фоновой примерки вставкой в ленту (волна 3, `14-wave3-spec.md` 5.5, холст
 * `FeedTryOnFailInsert`, дорисовка v94): она уже пролистнула вещь, а примерка не вышла. Тёмная
 * сцена, вещь приглушённо, «Не получилось примерить пальто», «Попытка не потратилась» —
 * списанное вернул сервер. «Закрыть» убирает вставку, «Повторить» запускает заново.
 */
import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Img } from '../../components/ui/Img';
import { NOTCH_R } from '../../navigation/TabBar2';
import { color, font } from '../../theme';

const SCENE = '#141113';
/** Кнопки и текст отсчитываются от кромки бара, как у карточки ленты. */
const LOW = 44 + NOTCH_R;

export function FeedTryOnFailInsert({
  width,
  height,
  photo,
  title,
  word,
  onClose,
  onRetry,
}: {
  width: number;
  height: number;
  photo: string | null;
  title: string;
  word: string | null;
  onClose: () => void;
  onRetry: () => void;
}) {
  return (
    <View style={[styles.root, { width, height }]}>
      <View style={[styles.stage, { height: height * 0.7 }]}>
        <View style={styles.plate}>
          {photo ? <Img uri={photo} style={styles.photo} contentFit="contain" accessibilityLabel={title} /> : null}
        </View>
      </View>
      <View style={[styles.text, { bottom: LOW + 56 + 28 }]}>
        <Text style={styles.title} accessibilityRole="header">
          Не получилось примерить {word ?? 'вещь'}
        </Text>
        <Text style={styles.body}>Попытка не потратилась. Можно попробовать ещё раз.</Text>
      </View>
      <View style={[styles.buttons, { bottom: LOW }]}>
        <Pressable onPress={onClose} accessibilityRole="button" style={({ pressed }) => [styles.close, pressed && styles.pressed]}>
          <Text style={styles.closeText}>Закрыть</Text>
        </Pressable>
        <Pressable onPress={onRetry} accessibilityRole="button" style={({ pressed }) => [styles.retry, pressed && styles.pressed]}>
          <Ionicons name="refresh" size={18} color={color.ink} />
          <Text style={styles.retryText}>Повторить</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { backgroundColor: SCENE },
  stage: { alignItems: 'center', justifyContent: 'center' },
  plate: {
    width: 250,
    height: 330,
    padding: 18,
    borderRadius: 22,
    backgroundColor: '#2a2428',
    opacity: 0.62,
    alignItems: 'center',
    justifyContent: 'center',
  },
  photo: { width: '100%', height: '100%' },
  text: { position: 'absolute', left: 16, right: 16, gap: 10 },
  title: { fontFamily: font.bold, fontSize: 26, lineHeight: 31, letterSpacing: -0.5, color: color.white },
  body: { fontFamily: font.regular, fontSize: 16, lineHeight: 22, color: 'rgba(255,255,255,0.82)' },
  buttons: { position: 'absolute', left: 16, right: 16, flexDirection: 'row', gap: 10 },
  close: {
    flex: 1,
    height: 56,
    borderRadius: 28,
    borderWidth: 1.5,
    borderColor: 'rgba(255,255,255,0.35)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  closeText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  retry: {
    flex: 1.6,
    height: 56,
    borderRadius: 28,
    backgroundColor: '#fdf7f9',
    flexDirection: 'row',
    gap: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  retryText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  pressed: { opacity: 0.75 },
});
