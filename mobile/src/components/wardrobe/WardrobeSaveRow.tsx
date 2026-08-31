import { Ionicons } from '@expo/vector-icons';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';
import type { WardrobeRowState } from './wardrobeRow';

interface Props {
  /** Состояние из `wardrobeRowState` — единственное правило на обе шторки (см. ./wardrobeRow). */
  state: WardrobeRowState;
  onPress: () => void;
}

/**
 * D-66 «В гардероб» — снимок кадра чужой вещи как референса для образов.
 *
 * B-83: ОДИН рендер на обе шторки — избранного (`FavoriteDetailSheet`) и вещи из чужого профиля
 * (`ItemPreviewSheet`). Для человека это одна и та же вещь и одно и то же действие: увидел строку
 * в сохранённом, зашёл в профиль хозяйки — увидел её же. Копия разметки во второй шторке была бы
 * вторым визуальным языком для одного смысла, и разъехались бы они молча (продуктовый запрет
 * impeccable: «если кнопка „сохранить“ выглядит по-разному в двух местах, одна из них неправа»).
 *
 * Это СОХРАНЕНИЕ, а не заявка → строка НЕЙТРАЛЬНАЯ (`surfaceSunk`): ни розового «беру», ни
 * зелёного «отдаю». Она стоит рядом с первичным «Хочу забрать» и не должна с ним конкурировать —
 * развязка идёт по стилю (утопленный блок против заполненной кнопки), а не по порядку блоков.
 */
export function WardrobeSaveRow({ state, onPress }: Props) {
  if (state === 'hidden') return null;

  // B-80: СТАТУС, а не кнопка. Строка остаётся на месте (спрятать её значило бы на повторном
  // открытии не сказать про вещь ничего — а человек помнит, что что-то с ней делал, и пропажа
  // читается как «не сохранилось»), но перестаёт быть Pressable: раньше здесь стоял
  // disabled-Pressable с accessibilityRole="button", и скринридер объявлял кнопку, которая ничего
  // не делает.
  if (state === 'saved') {
    return (
      <View
        style={styles.row}
        accessible
        accessibilityLabel="Вещь уже в гардеробе. Сохранили как референс для образов"
      >
        <View style={styles.icon}>
          <Ionicons name="checkmark" size={20} color={color.primaryDeep} />
        </View>
        <View style={styles.label}>
          <Text style={styles.title}>В гардеробе</Text>
          <Text style={styles.sub}>Сохранили как референс для образов</Text>
        </View>
      </View>
    );
  }

  const saving = state === 'saving';
  return (
    <Pressable
      style={styles.row}
      onPress={onPress}
      disabled={saving}
      accessibilityRole="button"
      accessibilityLabel="Добавить в гардероб"
      accessibilityState={{ disabled: saving, busy: saving }}
    >
      <View style={styles.icon}>
        <Ionicons name="file-tray-stacked-outline" size={20} color={color.primaryDeep} />
      </View>
      <View style={styles.label}>
        <Text style={styles.title}>В гардероб</Text>
        <Text style={styles.sub}>Сохранить фото как референс</Text>
      </View>
      {saving ? (
        <ActivityIndicator color={color.muted} />
      ) : (
        <Ionicons name="chevron-forward" size={20} color={color.muted} />
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // Структурный близнец `tryonRow` в шторке избранного (ряд + круглая иконка + заголовок/подпись).
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.lg,
    padding: 14,
  },
  icon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
  },
  label: { flex: 1, gap: 2 },
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
});
