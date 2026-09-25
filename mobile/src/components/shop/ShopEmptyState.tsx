import { Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';
import { Button } from '../ui/Button';

/**
 * Пустые состояния ленты SWAP Shop (кадры 10, 11, 16). Два силуэта:
 * - `ghosts` (10, 16): три пунктирные карточки-призрака над заголовком, «магазинов ещё нет» /
 *   «по фильтру пусто»; кнопка графитом;
 * - без призраков (11, конец колоды): заголовок в Unbounded, как у конца ленты Даром, кнопка
 *   графитом и тихая ссылка «Заглянуть в сохранённые».
 *
 * Зелёного здесь нет ни в одном варианте (§0: зелёный только у «Отдать»).
 */
interface Props {
  title: string;
  body: string;
  cta: string;
  onCta: () => void;
  /** Тихая вторая строка под кнопкой (кадр 11). */
  secondary?: { label: string; onPress: () => void };
  /** Кадры 10/16: призраки карточек и заголовок в Golos; без них — конец колоды (11). */
  ghosts?: boolean;
}

export function ShopEmptyState({ title, body, cta, onCta, secondary, ghosts = false }: Props) {
  return (
    <View style={styles.root}>
      {ghosts ? (
        <View style={styles.ghosts} accessible={false}>
          <View style={[styles.ghost, styles.ghostLeft]} />
          <View style={styles.ghost} />
          <View style={[styles.ghost, styles.ghostRight]} />
        </View>
      ) : null}
      <Text style={[styles.title, !ghosts && styles.titleDisplay]}>{title}</Text>
      <Text style={styles.body}>{body}</Text>
      <Button label={cta} onPress={onCta} style={styles.cta} />
      {secondary ? (
        <Pressable
          onPress={secondary.onPress}
          hitSlop={10}
          style={({ pressed }) => [styles.secondary, pressed && styles.secondaryPressed]}
          accessibilityRole="button"
        >
          <Text style={styles.secondaryText}>{secondary.label}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 28, paddingBottom: 40, gap: 8 },
  ghosts: { flexDirection: 'row', justifyContent: 'center', gap: 10, marginBottom: 18 },
  ghost: {
    width: 88,
    height: 110,
    borderRadius: radius.md - 2,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.line,
    backgroundColor: 'rgba(255,255,255,0.4)',
  },
  ghostLeft: { transform: [{ rotate: '-5deg' }, { translateY: 8 }] },
  ghostRight: { transform: [{ rotate: '5deg' }, { translateY: 8 }] },
  title: { fontFamily: font.bold, fontSize: 20, lineHeight: 24, color: color.ink, textAlign: 'center' },
  titleDisplay: { fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.6 },
  body: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
    textAlign: 'center',
    maxWidth: 300,
    marginBottom: 10,
  },
  cta: { alignSelf: 'stretch', maxWidth: 320, minHeight: 52 },
  secondary: { marginTop: 6, minHeight: 44, justifyContent: 'center' },
  secondaryPressed: { opacity: 0.6 },
  secondaryText: { fontFamily: font.semibold, fontSize: 15, color: color.primaryDeep },
});
