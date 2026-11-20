/**
 * Профиль → «Фото для мудбордов» (SPEC мудборда v4, шаг 7): три слота, заменить или удалить.
 * Новые фото попадут в следующие мудборды. Выключить фото целиком — «Моё фото в мудбордах» в
 * «Данных и приватности» (отзыв удаляет и эти фото).
 */
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { RootStackParamList } from '../../navigation/types';
import { useMood4 } from '../../store/mood4';
import { color, font } from '../../theme';
import { M4Bar, M4Link, M4Sub, M4Title, PAPER } from './parts';
import { PhotoSlots } from './PhotoSlots';

export function Mood4PhotosScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const load = useMood4((s) => s.load);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <View style={[styles.root, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 10 }]}>
      <M4Bar onBack={() => nav.goBack()} />
      <M4Title top={4}>Фото для мудбордов</M4Title>
      <M4Sub>По ним нарисую тебя на следующих мудбордах. Нажми на фото, чтобы заменить или удалить.</M4Sub>
      <PhotoSlots />
      <Text style={styles.tips}>Дневной свет, без очков и фильтров. На фото только ты.</Text>
      <View style={styles.flex} />
      <M4Link label="Данные и приватность" onPress={() => nav.navigate('Privacy2')} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  flex: { flex: 1 },
  tips: { marginTop: 10, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
});
