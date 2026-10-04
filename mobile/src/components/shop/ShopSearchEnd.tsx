import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { SEARCH_COPY } from '../../lib/shopSearch';
import type { SearchEndCopy } from '../../lib/shopSearch';
import type { ShopFilterWithout } from '../../types/shopApi';
import { color, font, radius } from '../../theme';
import { Button } from '../ui/Button';

interface Props {
  copy: SearchEndCopy;
  onDrop: (chip: ShopFilterWithout['chip']) => void;
  onReset: () => void;
}

/**
 * «Таких пока нет» (холст, экран 08): точный запрос пуст. Кадр в геометрии карточки, не
 * призраки пустой ленты: это не сбой, а честный ноль. У каждого чипа «без него N», кнопка на
 * первый чип, у которого есть что показать; «Сбросить всё» тихой строкой.
 */
export function ShopSearchEnd({ copy, onDrop, onReset }: Props) {
  return (
    <View style={styles.card} accessibilityRole="summary" accessibilityLabel={copy.title}>
      <Text style={styles.title}>{copy.title}</Text>
      <Text style={styles.body}>{copy.body}</Text>
      <View style={styles.list}>
        {copy.rows.map((row) => (
          <View key={row.chip} style={styles.item}>
            <View style={styles.chip}>
              <Text style={styles.chipText} numberOfLines={1}>
                {row.label}
              </Text>
              <Pressable
                onPress={() => onDrop(row.chip)}
                style={styles.x}
                accessibilityRole="button"
                accessibilityLabel={`Снять: ${row.label}`}
              >
                <Ionicons name="close" size={14} color={color.white} />
              </Pressable>
            </View>
            {row.count != null ? (
              <Text style={styles.gain}>{SEARCH_COPY.withoutIt(row.count)}</Text>
            ) : null}
          </View>
        ))}
      </View>
      {copy.button ? (
        <Button label={copy.button.label} onPress={() => onDrop(copy.button!.chip)} style={styles.btn} />
      ) : null}
      <Pressable
        onPress={onReset}
        style={({ pressed }) => [styles.reset, pressed && styles.pressed]}
        accessibilityRole="button"
      >
        <Text style={styles.resetText}>{SEARCH_COPY.resetAll}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    flex: 1,
    marginHorizontal: 12,
    marginBottom: 46,
    borderRadius: radius.xl,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 22,
    paddingVertical: 24,
    justifyContent: 'center',
    gap: 14,
  },
  title: { fontFamily: font.bold, fontSize: 22, lineHeight: 27, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  list: { gap: 10 },
  item: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  chip: {
    height: 36,
    flexDirection: 'row',
    alignItems: 'center',
    borderRadius: radius.pill,
    backgroundColor: color.ink,
    paddingLeft: 12,
    maxWidth: '70%',
  },
  chipText: { fontFamily: font.semibold, fontSize: 14, color: color.white, flexShrink: 1 },
  x: { width: 32, height: 36, alignItems: 'center', justifyContent: 'center' },
  gain: { fontFamily: font.regular, fontSize: 14, color: color.muted },
  btn: { marginTop: 4 },
  reset: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  resetText: { fontFamily: font.semibold, fontSize: 15, color: color.accentDeep },
  pressed: { opacity: 0.7 },
});
