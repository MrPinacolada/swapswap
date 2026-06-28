import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';

import { verify } from '../../api/auth';
import { ApiClientError } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import type { RootStackParamList } from '../../navigation/types';
import { useAuth } from '../../store/auth';
import { color, font, radius, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Code'>;

export function CodeScreen({ route }: Props) {
  const { phone, devCode } = route.params;
  const setSession = useAuth((s) => s.setSession);
  const [code, setCode] = useState(devCode ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      // B-08: verify carries only phone+code. Consent is captured after login on the ConsentGate;
      // RootNavigator routes there when the token reports consent_required.
      const token = await verify({ phone, code });
      setSession(token);
    } catch (e) {
      setError(e instanceof ApiClientError ? e.message || 'Неверный код.' : 'Неверный код.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen>
      <View style={styles.body}>
        <Text style={styles.h1}>Код из SMS</Text>
        <Text style={styles.sub}>Отправили на {phone}.</Text>
        {devCode ? <Text style={styles.dev}>dev-код: {devCode}</Text> : null}
        <TextInput
          style={styles.input}
          value={code}
          onChangeText={setCode}
          keyboardType="number-pad"
          placeholder="0000"
          placeholderTextColor={color.muted}
        />
        {error ? <Text style={styles.error}>{error}</Text> : null}
        <Button label="Войти" onPress={submit} loading={busy} />
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { flex: 1, justifyContent: 'center', padding: space.gutter, gap: 12 },
  h1: { fontSize: 26, fontFamily: font.bold, color: color.ink },
  sub: { fontSize: 15, fontFamily: font.regular, color: color.muted },
  dev: { fontSize: 14, color: color.accentDeep, fontFamily: font.semibold },
  input: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
    fontSize: 22,
    letterSpacing: 6,
    fontFamily: font.semibold,
    color: color.ink,
  },
  error: { color: color.accentDeep, fontFamily: font.medium, fontSize: 14, lineHeight: 20 },
});
