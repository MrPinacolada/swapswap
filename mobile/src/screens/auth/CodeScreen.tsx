import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';
import { Alert, Linking, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { reactivate, requestCode, telegramTicket, verify } from '../../api/auth';
import { ApiClientError } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { SwapLogo } from '../../components/ui/SwapLogo';
import type { RootStackParamList } from '../../navigation/types';
import { useAuth } from '../../store/auth';
import { color, font, radius, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Code'>;

function mmss(s: number): string {
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export function CodeScreen({ route }: Props) {
  const { phone, devCode, resendIn, channel } = route.params;
  const setSession = useAuth((s) => s.setSession);
  // D-11: voice = OTPcall (робот диктует код), flashcall = код в последних 6 цифрах номера.
  const voice = channel === 'voice';
  const flashcall = channel === 'flashcall';
  const [code, setCode] = useState(devCode ?? '');
  const [dev, setDev] = useState(devCode);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // B-42: cooldown (seconds) until «отправить код снова» unlocks; seeded from the server's resend_in.
  const [seconds, setSeconds] = useState(resendIn ?? 60);
  const [resending, setResending] = useState(false);
  const [tgBusy, setTgBusy] = useState(false);

  useEffect(() => {
    const id = setInterval(() => setSeconds((s) => (s <= 1 ? 0 : s - 1)), 1000);
    return () => clearInterval(id);
  }, []);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      // B-08: verify carries only phone+code. Consent is captured after login on the ConsentGate;
      // RootNavigator routes there when the token reports consent_required.
      const token = await verify({ phone, code });
      // QS-L3 (D-33 gate): this number belongs to a soft-deleted account — no tokens were issued.
      // Legal requires an EXPLICIT «Восстановить аккаунт?» confirmation (no silent reactivation); on
      // confirm we redeem the one-shot ticket, which restores the account with forced re-consent.
      if (token.reactivation_required && token.reactivation_ticket) {
        const ticket = token.reactivation_ticket;
        Alert.alert(
          'Восстановить аккаунт?',
          'Этот номер был привязан к удалённому аккаунту. Восстановим историю сделок и баллы — нужно будет заново принять условия.',
          [
            { text: 'Отмена', style: 'cancel' },
            {
              text: 'Восстановить',
              onPress: () => {
                reactivate({ ticket })
                  .then(setSession)
                  .catch(() => setError('Не удалось восстановить аккаунт. Попробуй ещё раз.'));
              },
            },
          ],
        );
        return;
      }
      setSession(token);
    } catch (e) {
      setError(e instanceof ApiClientError ? e.message || 'Неверный код.' : 'Неверный код.');
    } finally {
      setBusy(false);
    }
  };

  // D-73: TG-фолбэк. Шаг согласия ДО deep-link обязателен (legal-гейт: трансграничка, pre-auth —
  // экран согласий ещё недоступен); Alert с явной кнопкой = conclusive action. Код бот пришлёт
  // только после сверки контакта, вводится здесь вручную (149-ФЗ: без авто-логина).
  const requestTgCode = async () => {
    setTgBusy(true);
    setError(null);
    try {
      const r = await telegramTicket({ phone });
      await Linking.openURL(r.deep_link);
    } catch (e) {
      setError(
        e instanceof ApiClientError ? e.message : 'Не получилось открыть Telegram. Попробуй ещё раз.',
      );
    } finally {
      setTgBusy(false);
    }
  };

  const askTgConsent = () => {
    Alert.alert(
      'Код в Telegram',
      'Откроем чат с ботом @swap_app_bot — он попросит поделиться номером, сверит его и пришлёт код.\n\nTelegram — зарубежный сервис: продолжая, ты соглашаешься на передачу номера для сверки (подробнее — в Политике конфиденциальности).',
      [
        { text: 'Отмена', style: 'cancel' },
        { text: 'Открыть Telegram', onPress: () => void requestTgCode() },
      ],
    );
  };

  // B-42: re-request the code once the cooldown elapses. The old code is invalidated server-side, so
  // we clear the input (and re-seed the dev code in SMS dev mode), then restart the timer.
  const resend = async () => {
    if (seconds > 0 || resending) return;
    setResending(true);
    setError(null);
    try {
      const r = await requestCode({ phone });
      setDev(r.dev_code);
      setCode(r.dev_code ?? '');
      setSeconds(r.resend_in || 60);
    } catch {
      setError('Не удалось отправить код. Попробуй ещё раз.');
    } finally {
      setResending(false);
    }
  };

  return (
    <Screen>
      {/* G4 (App Review, iPad-компат/Display Zoom): скролл вместо фиксированного centered-лейаута —
          иначе number-pad режет «Войти» без возможности доскроллить. */}
      <ScrollView
        contentContainerStyle={styles.body}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.logo}>
          <SwapLogo />
        </View>
        <Text style={styles.h1}>{voice || flashcall ? 'Сейчас позвоним' : 'Код из SMS'}</Text>
        <Text style={styles.sub}>
          {voice
            ? `Звоним на ${phone} — возьми трубку, робот продиктует код. Если звонка нет, через минуту придёт СМС с кодом.`
            : flashcall
              ? `Звоним на ${phone} — отвечать не нужно. Введи последние 4 цифры номера, с которого звонили. Если звонка нет, через минуту придёт СМС с кодом.`
              : `Отправили на ${phone}.`}
        </Text>
        {dev ? <Text style={styles.dev}>dev-код: {dev}</Text> : null}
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
        <Pressable
          onPress={resend}
          disabled={seconds > 0 || resending}
          hitSlop={8}
          accessibilityRole="button"
          style={styles.resendRow}
        >
          <Text style={seconds > 0 ? styles.resendWait : styles.resendActive}>
            {resending
              ? 'Отправляем…'
              : seconds > 0
                ? `Отправить код снова через ${mmss(seconds)}`
                : 'Отправить код снова'}
          </Text>
        </Pressable>
        {/* D-73: фолбэк, когда звонок/СМС не доходят (Sigma «Неудачно» у части операторов).
            Показываем через ~30с — юзер уже понял, что звонка нет. Только для боевых каналов. */}
        {(voice || flashcall) && seconds <= 30 ? (
          <Pressable
            onPress={askTgConsent}
            disabled={tgBusy}
            hitSlop={8}
            accessibilityRole="button"
            style={styles.tgRow}
          >
            <Text style={styles.tgText}>
              {tgBusy ? 'Открываем…' : 'Не дошёл звонок? Получить код в Telegram'}
            </Text>
          </Pressable>
        ) : null}
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { flexGrow: 1, justifyContent: 'center', padding: space.gutter, gap: 12 },
  logo: { alignItems: 'center', marginBottom: 12 },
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
  resendRow: { alignSelf: 'center', paddingVertical: 4, marginTop: 2 },
  tgRow: { alignSelf: 'center', paddingVertical: 6, marginTop: 4, minHeight: 44, justifyContent: 'center' },
  tgText: { fontSize: 14, fontFamily: font.semibold, color: color.primaryDeep },
  resendWait: { fontSize: 14, fontFamily: font.medium, color: color.muted },
  resendActive: { fontSize: 14, fontFamily: font.semibold, color: color.primaryDeep },
});
