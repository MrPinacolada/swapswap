import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';

import { requestCode } from '../../api/auth';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import type { RootStackParamList } from '../../navigation/types';
import { color, font, radius, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Phone'>;

export function PhoneScreen({ navigation }: Props) {
  const [phone, setPhone] = useState('+7');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await requestCode({ phone });
      navigation.navigate('Code', { phone, devCode: r.dev_code });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Не получилось. Попробуй ещё раз.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen>
      <View style={styles.body}>
        <Text style={styles.h1}>Вход по телефону</Text>
        <Text style={styles.sub}>Пришлём короткий код. Паролей нет.</Text>
        <TextInput
          style={styles.input}
          value={phone}
          onChangeText={setPhone}
          keyboardType="phone-pad"
          placeholder="+7 999 123 45 67"
          placeholderTextColor={color.muted}
        />
        {error ? <Text style={styles.error}>{error}</Text> : null}
        <Button label="Получить код" onPress={submit} loading={busy} />
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { flex: 1, justifyContent: 'center', padding: space.gutter, gap: 12 },
  h1: { fontSize: 26, fontFamily: font.bold, color: color.ink },
  sub: { fontSize: 15, fontFamily: font.regular, color: color.muted, marginBottom: 8 },
  input: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
    fontSize: 17,
    fontFamily: font.regular,
    letterSpacing: 0, // RN iOS placeholder-tracking fix (custom font needs explicit letterSpacing)
    color: color.ink,
  },
  error: { color: color.accentDeep, fontFamily: font.medium, fontSize: 14 },
});
