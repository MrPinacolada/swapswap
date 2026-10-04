import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { SEARCH_COPY } from '../../lib/shopSearch';
import type { DividerCopy } from '../../lib/shopSearch';
import { color, font, radius } from '../../theme';

interface Props {
  copy: DividerCopy;
  /** «Дальше»: колода продолжается следующей стадией (она уже догружена за разделителем). */
  onMore: () => void;
  /** «Остаться только с точным запросом»: дальше не показывать, конец колоды. */
  onStay: () => void;
}

/**
 * Карточка-разделитель стадии (вариант Б, холст экран 07): точный запрос кончился, дальше та же
 * категория без снятого чипа. Стоит в колоде на месте карточки, в её геометрии и на утопленной
 * бумаге, чтобы читаться как граница, а не как товар. Кнопки, а не свайп: у разделителя нет
 * решения «нравится / мимо», и жест по нему ничего не должен значить для вкуса.
 */
export function ShopDividerCard({ copy, onMore, onStay }: Props) {
  return (
    <View style={styles.card} accessibilityRole="summary" accessibilityLabel={copy.title}>
      <View style={styles.dot} />
      <Text style={styles.done}>{copy.done}</Text>
      <Text style={styles.title}>{copy.title}</Text>
      <Text style={styles.body}>{copy.body}</Text>
      <Pressable
        onPress={onMore}
        style={({ pressed }) => [styles.more, pressed && styles.pressed]}
        accessibilityRole="button"
        accessibilityLabel={SEARCH_COPY.dividerMore}
      >
        <Text style={styles.moreText}>{SEARCH_COPY.dividerMore}</Text>
        <Ionicons name="arrow-forward" size={18} color={color.white} />
      </Pressable>
      <Pressable
        onPress={onStay}
        style={({ pressed }) => [styles.stay, pressed && styles.pressed]}
        accessibilityRole="button"
      >
        <Text style={styles.stayText}>{SEARCH_COPY.dividerStay}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: radius.xl,
    backgroundColor: color.surfaceSunk,
    paddingHorizontal: 22,
    justifyContent: 'center',
    gap: 14,
  },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: color.ink },
  done: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  title: { fontFamily: font.bold, fontSize: 22, lineHeight: 27, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  more: {
    marginTop: 6,
    height: 52,
    borderRadius: radius.btn,
    backgroundColor: color.btnBg,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  moreText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  stay: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  stayText: { fontFamily: font.semibold, fontSize: 15, color: color.accentDeep },
  pressed: { opacity: 0.7 },
});
