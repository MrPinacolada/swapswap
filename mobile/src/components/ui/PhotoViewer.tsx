import { Ionicons } from '@expo/vector-icons';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { Gesture, GestureDetector, GestureHandlerRootView } from 'react-native-gesture-handler';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, radius } from '../../theme';
import { Img } from './Img';
import { PinchZoom } from './PinchZoom';

interface Props {
  /** Кадр; `null` — просмотр закрыт. */
  uri: string | null;
  onClose: () => void;
  /** «Пожаловаться на картинку» (ИИ-кадры, требование Google Play): на полном экране её и
   *  рассматривают. Нет — кнопки нет. */
  onReport?: () => void;
  accessibilityLabel?: string;
  /** Подсказка внизу, мелко: «Щипок приближает» у досок мудборда (холст `MoodZoom`). */
  hint?: string;
}

/**
 * Кадр на весь экран с зумом: образ на ней со «Сегодня» (владелец 20.10: «по тапу на картинку
 * образа она должна открываться на весь экран»). Тот же жестовый стек, что у просмотра в чате и
 * шторки примерки (`PinchZoom`): разглядывают одинаково, где бы кадр ни открылся. Свайп вниз
 * закрывает — одним пальцем, чтобы не спорить с пинчем.
 */
export function PhotoViewer({ uri, onClose, onReport, accessibilityLabel, hint }: Props) {
  const insets = useSafeAreaInsets();
  const swipeDown = Gesture.Pan()
    .maxPointers(1)
    .onEnd((e) => {
      if (e.translationY > 90 && e.velocityY > 0) onClose();
    })
    .runOnJS(true);

  return (
    <Modal visible={uri != null} transparent={false} animationType="fade" statusBarTranslucent onRequestClose={onClose}>
      {/* Модалка — отдельное нативное окно: без своего корня жесты в нём на Android молчат. */}
      <GestureHandlerRootView style={styles.root}>
        <GestureDetector gesture={swipeDown}>
          <View style={styles.stage}>
            {uri ? (
              <PinchZoom style={styles.fill}>
                <Img uri={uri} contentFit="contain" style={styles.fill} accessibilityLabel={accessibilityLabel} />
              </PinchZoom>
            ) : null}
          </View>
        </GestureDetector>
        <View style={[styles.bar, { paddingTop: insets.top + 6 }]}>
          <Pressable onPress={onClose} hitSlop={12} style={styles.iconBtn} accessibilityRole="button" accessibilityLabel="Закрыть">
            <Ionicons name="close" size={22} color={color.white} />
          </Pressable>
          {onReport ? (
            <Pressable
              onPress={onReport}
              hitSlop={12}
              style={styles.reportBtn}
              accessibilityRole="button"
              accessibilityLabel="Пожаловаться на картинку"
            >
              <Ionicons name="flag-outline" size={15} color={color.white} />
              <Text style={styles.reportText}>Пожаловаться</Text>
            </Pressable>
          ) : null}
        </View>
        {hint ? (
          <Text style={[styles.hint, { bottom: Math.max(insets.bottom, 16) }]} pointerEvents="none">
            {hint}
          </Text>
        ) : null}
      </GestureHandlerRootView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.photoBackdrop },
  stage: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  fill: { width: '100%', height: '100%' },
  bar: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 12,
    paddingBottom: 8,
  },
  iconBtn: {
    width: 40,
    height: 40,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: `${color.ink}8C`,
  },
  reportBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    minHeight: 40,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    backgroundColor: `${color.ink}8C`,
  },
  reportText: { fontFamily: font.medium, fontSize: 14, color: color.white },
  hint: {
    position: 'absolute',
    left: 0,
    right: 0,
    textAlign: 'center',
    fontFamily: font.regular,
    fontSize: 13,
    color: 'rgba(253,247,249,0.8)',
  },
});
