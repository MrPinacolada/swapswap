/**
 * Карточка образа на полке Шкафа 2.0 и в «Все образы» (холст `Wardrobe`, `WardrobeFirst`,
 * `AllLooks`): кадр на ней (`frame = tryon`) или раскладка пэкшотами на светлой плите (`flat`).
 * Метка сверху («Сегодня», «Новый») или дата снизу, знак сумки — в образе есть вещь магазина,
 * под карточкой только её название (решение 14.10). Плюс плитка «Собрать свой образ».
 */
import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Img } from '../../components/ui/Img';
import { LookStage } from '../../components/wardrobe/LookStage';
import { shelfLabel } from '../../lib/wardrobe2';
import { color, font } from '../../theme';
import type { Look } from '../../types/wardrobe';

interface CardProps {
  look: Look;
  width: number;
  height: number;
  now: Date;
  onPress: (look: Look) => void;
}

export function LookShelfCard({ look, width, height, now, onPress }: CardProps) {
  const label = shelfLabel(look, now);
  const onPhoto = look.frame === 'tryon' && look.tryon_result_url != null;
  // На кадре метка — пилюлей сверху («Сегодня», «Новый»); на раскладке дата стоит текстом снизу.
  const topBadge = onPhoto || look.kind === 'onboarding' || label === 'Сегодня' ? label : null;
  const bottomDate = topBadge == null ? label : null;
  return (
    <Pressable
      onPress={() => onPress(look)}
      accessibilityRole="button"
      accessibilityLabel={look.title ?? (label ? `Образ, ${label}` : 'Образ')}
      style={({ pressed }) => [{ width }, pressed && styles.pressed]}
    >
      <View style={[styles.frame, { width, height }, onPhoto ? styles.photoFrame : styles.flatFrame]}>
        {onPhoto ? (
          <Img uri={look.tryon_result_url} style={StyleSheet.absoluteFill} contentFit="cover" contentPosition="top" />
        ) : (
          <View style={styles.stage} pointerEvents="none">
            <LookStage items={look.items} compact width={width - 16} mannequin={false} />
          </View>
        )}
        {topBadge ? (
          <View style={styles.badge}>
            <Text style={styles.badgeText}>{topBadge}</Text>
          </View>
        ) : null}
        {bottomDate ? <Text style={styles.date}>{bottomDate}</Text> : null}
        {look.has_shop ? (
          <View style={styles.bag} accessibilityLabel="Есть вещи из магазина">
            <Ionicons name="bag-handle-outline" size={15} color={color.accentDeep} />
          </View>
        ) : null}
      </View>
      {look.title ? (
        <Text style={styles.title} numberOfLines={1}>
          {look.title}
        </Text>
      ) : null}
    </Pressable>
  );
}

interface ComposeProps {
  width: number;
  height: number;
  onPress: () => void;
}

export function ComposeTile({ width, height, onPress }: ComposeProps) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel="Собрать свой образ"
      style={({ pressed }) => [styles.compose, { width, height }, pressed && styles.pressed]}
    >
      <View style={styles.plus}>
        <Ionicons name="add" size={24} color={color.white} />
      </View>
      <Text style={styles.composeText}>{'Собрать\nсвой образ'}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  pressed: { opacity: 0.8 },
  frame: { borderRadius: 20, overflow: 'hidden' },
  photoFrame: { backgroundColor: '#141113' },
  flatFrame: { backgroundColor: color.surface, borderWidth: 1, borderColor: color.line },
  stage: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 8 },
  badge: {
    position: 'absolute',
    left: 8,
    top: 8,
    paddingHorizontal: 8,
    paddingTop: 2,
    paddingBottom: 3,
    borderRadius: 999,
    backgroundColor: 'rgba(20,17,19,0.5)',
  },
  badgeText: { fontFamily: font.semibold, fontSize: 12, lineHeight: 16, color: color.white },
  date: {
    position: 'absolute',
    left: 10,
    bottom: 8,
    fontFamily: font.semibold,
    fontSize: 12,
    lineHeight: 16,
    color: color.muted,
  },
  bag: {
    position: 'absolute',
    right: 8,
    bottom: 8,
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: 'rgba(253,247,249,0.94)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  title: { marginTop: 6, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.ink },
  compose: {
    borderRadius: 20,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.muted,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  plus: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  composeText: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink, textAlign: 'center' },
});
