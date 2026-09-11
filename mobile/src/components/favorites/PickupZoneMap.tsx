import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Modal, Pressable, StatusBar, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Circle, Yamap } from 'react-native-yamap-plus';

import { color, font, radius, shadow, space } from '../../theme';

interface Props {
  approxLat: number;
  approxLon: number;
  radiusM: number;
  /** Высота мини-карты. По умолчанию — прежние 160 (шторка избранного не меняется); детальный
   *  экран «дверей» просит вдвое больше (владелец 2026-09-10: на нём карта — не сноска). */
  height?: number;
}

/**
 * B-55: the receiver-side «примерно здесь» zone. Isolated in its own module because it statically
 * imports `react-native-yamap-plus` (which crashes Expo Go on import) — callers must `require()` it
 * lazily behind MAPS_ENABLED (see src/lib/maps.ts). The centre here is the SERVER-obfuscated point
 * (shifted off the true address), so this map never reveals the giver's exact spot.
 *
 * Owner-баг 2026-07-17: мини-карта была глухой (interactiveDisabled без обработчиков) — юзеру
 * нечем сориентироваться. Теперь тап открывает ПОЛНОЭКРАННУЮ интерактивную карту (RN Modal —
 * живёт над bottom-sheet'ом, жесты карты не дерутся с жестами шторки). Мини-карта остаётся
 * статичной картинкой-кнопкой: скролл шторки поверх неё не цепляет пан карты.
 */
export function PickupZoneMap({ approxLat, approxLon, radiusM, height }: Props) {
  const [expanded, setExpanded] = useState(false);
  const insets = useSafeAreaInsets();

  return (
    <View style={styles.wrap}>
      <Pressable
        style={[styles.map, height != null ? { height } : null]}
        onPress={() => setExpanded(true)}
        accessibilityRole="button"
        accessibilityLabel="Открыть карту зоны встречи"
      >
        <Yamap
          style={StyleSheet.absoluteFill}
          interactiveDisabled
          initialRegion={{ lat: approxLat, lon: approxLon, zoom: 14.5 }}
        >
          <Circle
            center={{ lat: approxLat, lon: approxLon }}
            radius={radiusM}
            fillColor="rgba(168,66,95,0.14)"
            strokeColor={color.accentDeep}
            strokeWidth={2}
          />
        </Yamap>
        {/* Аффорданс «это кнопка»: без него карта читается как картинка (owner-баг). */}
        <View style={styles.expandChip} pointerEvents="none">
          <Ionicons name="expand-outline" size={14} color={color.ink} />
          <Text style={styles.expandText}>Открыть</Text>
        </View>
      </Pressable>
      <Text style={styles.caption}>Примерно здесь · точный адрес договоритесь в чате</Text>

      <Modal
        visible={expanded}
        animationType="fade"
        onRequestClose={() => setExpanded(false)}
        statusBarTranslucent
      >
        <View style={styles.full}>
          <StatusBar barStyle="dark-content" />
          <Yamap
            style={StyleSheet.absoluteFill}
            initialRegion={{ lat: approxLat, lon: approxLon, zoom: 13.5 }}
          >
            <Circle
              center={{ lat: approxLat, lon: approxLon }}
              radius={radiusM}
              fillColor="rgba(168,66,95,0.14)"
              strokeColor={color.accentDeep}
              strokeWidth={2}
            />
          </Yamap>
          <Pressable
            style={[styles.close, { top: insets.top + 10 }]}
            onPress={() => setExpanded(false)}
            accessibilityRole="button"
            accessibilityLabel="Закрыть карту"
            hitSlop={8}
          >
            <Ionicons name="close" size={24} color={color.ink} />
          </Pressable>
          <View style={[styles.fullCaption, { bottom: Math.max(insets.bottom, 12) + 12 }]}>
            <Text style={styles.fullCaptionText}>
              Вещь примерно в этом круге. Точный адрес договоритесь в чате после взаимного выбора.
            </Text>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: 6 },
  map: {
    height: 160,
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  expandChip: {
    position: 'absolute',
    top: 10,
    right: 10,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    backgroundColor: color.surface,
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 10,
    ...shadow.card,
  },
  expandText: { fontFamily: font.semibold, fontSize: 12, color: color.ink },
  caption: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  full: { flex: 1, backgroundColor: color.surfaceSunk },
  close: {
    position: 'absolute',
    right: space.gutter,
    width: 44,
    height: 44,
    borderRadius: 22,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
    ...shadow.card,
  },
  fullCaption: {
    position: 'absolute',
    left: space.gutter,
    right: space.gutter,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    paddingVertical: 12,
    paddingHorizontal: 16,
    ...shadow.card,
  },
  fullCaptionText: {
    fontFamily: font.medium,
    fontSize: 14,
    lineHeight: 20,
    color: color.ink,
    textAlign: 'center',
  },
});
