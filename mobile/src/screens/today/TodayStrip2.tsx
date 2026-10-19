/**
 * Полоса «Что на тебе ›» под кадром «Сегодня» (холст `Today`, top 656): пэкшоты вещей в кольце,
 * пунктир на месте вещи магазина, которой не хватает, подпись состава. Тап — «В образе» (9б).
 */
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Img } from '../../components/ui/Img';
import { color, font } from '../../theme';
import type { TodayShopSlot } from '../../types/today';
import type { WardrobeItem } from '../../types/wardrobe';

export const STRIP_H = 104;

export function TodayStrip2({
  items,
  slot,
  title,
  sub,
  loading = false,
  ringed = true,
  onPress,
}: {
  items: WardrobeItem[];
  slot: TodayShopSlot | null;
  title: string;
  sub: string;
  loading?: boolean;
  /** Графитовое кольцо = «это на тебе на фото». Под кадром другого образа (стена) — без кольца. */
  ringed?: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={`${title.replace(' ›', '')}: ${sub}`}
      style={styles.strip}
    >
      {loading
        ? [0, 1, 2].map((i) => <View key={i} style={[styles.thumb, styles.ghost]} />)
        : items.slice(0, 4).map((it) => (
            <Img key={it.id} uri={it.photo} style={[styles.thumb, ringed && styles.ring]} contentFit="cover" />
          ))}
      {!loading && slot ? (
        slot.role === 'missing' ? (
          <View style={[styles.thumb, styles.dashed]} />
        ) : (
          <Img uri={slot.product.pictures[0]} style={[styles.thumb, styles.dashedImg]} contentFit="cover" />
        )
      ) : null}
      <View style={styles.text}>
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.sub} numberOfLines={1}>
          {sub}
        </Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  strip: {
    height: STRIP_H + 24,
    marginTop: -24,
    paddingTop: 12,
    paddingHorizontal: 24,
    backgroundColor: color.bg,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 8,
  },
  thumb: { width: 44, height: 56, borderRadius: 8 },
  // Кольцо графитом через зазор цвета полосы (холст: 0 0 0 2px bg, 0 0 0 4px ink).
  ring: { borderWidth: 2, borderColor: color.bg, outlineWidth: 2, outlineColor: color.ink },
  ghost: { backgroundColor: color.surfaceSunk },
  dashed: { borderWidth: 1.5, borderStyle: 'dashed', borderColor: '#b9a6ae' },
  dashedImg: { borderWidth: 1.5, borderStyle: 'dashed', borderColor: '#b9a6ae', backgroundColor: color.surface },
  text: { flex: 1, minWidth: 0, marginLeft: 6 },
  title: { fontFamily: font.bold, fontSize: 14, lineHeight: 19, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted },
});
