import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useState } from 'react';
import { Platform, StyleSheet, Text, TextInput, View } from 'react-native';

import { verify } from '../../api/auth';
import { ApiClientError } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import type { RootStackParamList } from '../../navigation/types';
import { useAuth } from '../../store/auth';
import { useConsent } from '../../store/consent';
import { color, font, radius, space } from '../../theme';
import type { ConsentIn } from '../../types/legal';

type Props = NativeStackScreenProps<RootStackParamList, 'Code'>;

/** Map the backend's consent 422 codes onto plain copy that points back to the gate. */
function consentErrorMessage(code: string): string | null {
  switch (code) {
    case 'consent_required':
      return 'Чтобы создать аккаунт, нужно согласие на обработку телефона. Вернись на шаг назад и поставь галочку.';
    case 'age_required':
      return 'Приложение для тех, кому есть 18. Отметь это на шаге согласий.';
    case 'tos_required':
      return 'Прими Пользовательское соглашение и Правила сообщества, чтобы продолжить.';
    case 'consent_version_mismatch':
      return 'Условия обновились. Вернись на шаг назад и подтверди их заново.';
    default:
      return null;
  }
}

/** RN Platform.OS is broader than the API enum; only these three are valid consent platforms. */
function consentPlatform(): ConsentIn['platform'] {
  if (Platform.OS === 'android') return 'android';
  if (Platform.OS === 'ios') return 'ios';
  return 'web';
}

export function CodeScreen({ route, navigation }: Props) {
  const { phone, devCode } = route.params;
  const setSession = useAuth((s) => s.setSession);
  const flags = useConsent((s) => s.flags);
  const version = useConsent((s) => s.version);
  const [code, setCode] = useState(devCode ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const consent: ConsentIn = {
        version,
        phone_pd: flags.phone_pd,
        geo_pd: flags.geo_pd,
        trans_border: flags.trans_border,
        age18: flags.age18,
        tos: flags.tos,
        platform: consentPlatform(),
      };
      const token = await verify({ phone, code, consent });
      setSession(token); // RootNavigator switches to the tabs
    } catch (e) {
      if (e instanceof ApiClientError) {
        const consentMsg = consentErrorMessage(e.code);
        if (consentMsg) {
          // A consent problem can only be fixed back on the gate — send the user there.
          setError(consentMsg);
          setBusy(false);
          navigation.navigate('Consent');
          return;
        }
        setError(e.message || 'Неверный код.');
      } else {
        setError('Неверный код.');
      }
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
