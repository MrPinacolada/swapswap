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
  /** Высота мини-карты. По умолчанию 160. */
  height?: number;
  /** Подпись под мини-картой и на полноэкранной карте; тексты задаёт экран, который карту зовёт. */
  caption?: string;
  fullCaption?: string;
}

/**
 * Общая карта зоны «примерно здесь» (Yandex MapKit). Заводилась под точку передачи вещи Даром
 * (B-55); линия снята 25.10, карта оставлена на будущее без привязки к вещам (`29-darom-removal.md`).
 * Отдельный модуль, потому что статически импортирует `react-native-yamap-plus` (роняет Expo Go
 * на импорте): звать лениво через `require()` за MAPS_ENABLED (см. src/lib/maps.ts). Центр
 * передаёт вызывающий; точный адрес сюда класть нельзя.
 *
 * Owner-баг 2026-07-17: мини-карта была глухой (interactiveDisabled без обработчиков) — юзеру
 * нечем сориентироваться. Теперь тап открывает ПОЛНОЭКРАННУЮ интерактивную карту (RN Modal —
 * живёт над bottom-sheet'ом, жесты карты не дерутся с жестами шторки). Мини-карта остаётся
 * статичной картинкой-кнопкой: скролл шторки поверх неё не цепляет пан карты.
 */
export function ZoneMap({ approxLat, approxLon, radiusM, height, caption, fullCaption }: Props) {
  const [expanded, setExpanded] = useState(false);
  const insets = useSafeAreaInsets();

  return (
    <View style={styles.wrap}>
      <Pressable
        style={[styles.map, height != null ? { height } : null]}
        onPress={() => setExpanded(true)}
        accessibilityRole="button"
        accessibilityLabel="Открыть карту"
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
      {caption ? <Text style={styles.caption}>{caption}</Text> : null}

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
          {fullCaption ? (
            <View style={[styles.fullCaption, { bottom: Math.max(insets.bottom, 12) + 12 }]}>
              <Text style={styles.fullCaptionText}>{fullCaption}</Text>
            </View>
          ) : null}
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
