import { Ionicons } from '@expo/vector-icons';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Img } from '../ui/Img';
import { PinchZoom } from '../ui/PinchZoom';
import { color, font, radius } from '../../theme';
import type { ChatMessage } from '../../types/deal';

interface Props {
  msg: ChatMessage | null;
  onClose: () => void;
  onReport: (msg: ChatMessage) => void;
}

/**
 * Полноэкранный просмотр кадра из чата (D-80). Открывается ТОЛЬКО по явному тапу по плитке —
 * никогда сам.
 *
 * Зум обязателен, и это не украшение: главный сценарий — бирка с составом и дефект крупным
 * планом, без зума он не работает. Переиспользуем боевой `PinchZoom` (лента, примерка, шторка
 * вещи), а не заводим второй жестовый стек.
 *
 * Сохранения в галерею и шаринга нет сознательно: кнопка «сохранить чужое фото из личной
 * переписки» — это ровно тот аффорданс, который превращает «прислала, как платье сидит» в риск
 * распространения, и она требовала бы новой нативной пермишены (то есть новой сборки) ради
 * сценария, которого в чате почти нет. Скриншот остаётся, и мы его не детектим.
 */
export function ChatPhotoViewer({ msg, onClose, onReport }: Props) {
  const insets = useSafeAreaInsets();
  // Свайп вниз закрывает — привычный жест просмотрщика. Одним пальцем, чтобы не спорить с пинчем.
  const swipeDown = Gesture.Pan()
    .maxPointers(1)
    .onEnd((e) => {
      if (e.translationY > 90 && e.velocityY > 0) onClose();
    })
    .runOnJS(true);

  return (
    <Modal
      visible={msg != null}
      transparent={false}
      animationType="fade"
      statusBarTranslucent
      onRequestClose={onClose}
    >
      <View style={styles.root}>
        <GestureDetector gesture={swipeDown}>
          <View style={styles.stage}>
            {msg?.image_url ? (
              <PinchZoom style={styles.zoom}>
                <Img
                  uri={msg.image_url}
                  blurhash={msg.image_blurhash}
                  contentFit="contain"
                  style={styles.photo}
                />
              </PinchZoom>
            ) : null}
          </View>
        </GestureDetector>

        <View style={[styles.bar, { paddingTop: insets.top + 6 }]}>
          <Pressable
            onPress={onClose}
            hitSlop={12}
            style={styles.iconBtn}
            accessibilityRole="button"
            accessibilityLabel="Закрыть"
          >
            <Ionicons name="close" size={22} color={color.white} />
          </Pressable>
          {msg && msg.sender_id != null ? (
            <Pressable
              onPress={() => onReport(msg)}
              hitSlop={12}
              style={styles.reportBtn}
              accessibilityRole="button"
              accessibilityLabel="Пожаловаться на фото"
            >
              <Ionicons name="flag-outline" size={15} color={color.white} />
              <Text style={styles.reportText}>Пожаловаться</Text>
            </Pressable>
          ) : null}
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.photoBackdrop },
  stage: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  zoom: { width: '100%', height: '100%' },
  photo: { width: '100%', height: '100%' },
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
    backgroundColor: `${color.ink}8C`, // 55% — читается поверх любого кадра
  },
  // Жалоба доступна прямо здесь: именно на полном экране человек успевает рассмотреть и решить.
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
});
