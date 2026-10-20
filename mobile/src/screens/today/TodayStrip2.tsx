/**
 * Полоса «Что на тебе ›» под кадром «Сегодня» (холст `Today`, top 656 — 104 pt над таб-баром):
 * миниатюры вещей, своя вещь — в графитовой обводке, пунктир на месте вещи магазина, подпись
 * состава. Тап — «В образе» (9б). Обводка и пунктир — на обёртке, а не на картинке: на самой
 * картинке они не рисовались (владелец 19.10: «сверься с макетами»).
 */
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Img } from '../../components/ui/Img';
import { color, font } from '../../theme';
import type { TodayShopSlot } from '../../types/today';
import type { WardrobeItem } from '../../types/wardrobe';
import { isCutout } from './ItemsGrid';

/** Видимая высота полосы над таб-баром — STRIP_H + 24 = 104, как на холсте (656 → 760). */
export const STRIP_H = 80;
/** Холст `Today`: не больше четырёх миниатюр вместе с пунктиром. Пятая сжимала подпись до «4 вещи из
 * отмеченно…» (19.10); остальное видно в «В образе» по тапу. */
const MAX_THUMBS = 4;

export function TodayStrip2({
  items,
  slot,
  title,
  sub,
  loading = false,
  ringed = true,
  photos,
  onPress,
}: {
  items: WardrobeItem[];
  slot: TodayShopSlot | null;
  title: string;
  sub: string;
  loading?: boolean;
  /** Обводка своих вещей (README: «своя вещь в обводке»). Под кадром другого образа (стена) — без. */
  ringed?: boolean;
  /** 8а: миниатюры другого сочетания (пэкшоты товаров) вместо вещей образа. */
  photos?: string[];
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
        : photos
          ? photos.slice(0, MAX_THUMBS).map((uri) => (
              <View key={uri} style={styles.thumb}>
                <Img uri={uri} style={styles.fill} contentFit="cover" />
              </View>
            ))
          : items.slice(0, slot ? MAX_THUMBS - 1 : MAX_THUMBS).map((it) => {
            const cut = isCutout(it);
            return (
              <View
                key={it.id}
                style={[styles.thumb, cut && styles.thumbCut, ringed && it.source_type === 'OWN' && styles.ring]}
              >
                {/* Вырезанную вещь не кадрируем: целиком на светлой подложке, как в сетке образа. */}
                <Img uri={it.photo} style={styles.fill} contentFit={cut ? 'contain' : 'cover'} />
              </View>
            );
          })}
      {!loading && slot && !photos ? (
        <View style={[styles.thumb, styles.dashed]}>
          {slot.role === 'missing' ? null : (
            <Img uri={slot.product.pictures[0]} style={styles.fill} contentFit="cover" />
          )}
        </View>
      ) : null}
      <View style={styles.text}>
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.sub} numberOfLines={2}>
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
  thumb: { width: 44, height: 56, borderRadius: 8, overflow: 'hidden' },
  fill: { width: '100%', height: '100%' },
  thumbCut: { backgroundColor: color.surface },
  // Кольцо графитом через зазор цвета полосы (холст: 0 0 0 2px bg, 0 0 0 4px ink).
  ring: { overflow: 'visible', boxShadow: `0 0 0 2px ${color.bg}, 0 0 0 4px ${color.ink}` },
  ghost: { backgroundColor: color.surfaceSunk },
  dashed: { borderWidth: 1.5, borderStyle: 'dashed', borderColor: '#b9a6ae' },
  text: { flex: 1, minWidth: 0, marginLeft: 6 },
  title: { fontFamily: font.bold, fontSize: 14, lineHeight: 19, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted },
});
