import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { requestCode } from '../../api/auth';
import { ApiClientError } from '../../api/client';
import { ConsentCheckbox, ConsentLine } from '../../components/consent/ConsentCheckbox';
import { LegalInline, LegalLink } from '../../components/consent/LegalLink';
import { grantAppMetricaConsent } from '../../lib/appMetrica';
import { haptics } from '../../lib/haptics';
import { NEW_ACCENT } from '../../lib/newAccent';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { SwapLogo } from '../../components/ui/SwapLogo';
import type { RootStackParamList } from '../../navigation/types';
import { useConsent } from '../../store/consent';
import { useEntryConsent } from '../../store/entryConsent';
import { color, font, radius, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Phone'>;

// B-41: RU phone mask. «+7» is fixed chrome the user can't erase; they only edit the 10 local
// digits, sent to the backend as E.164 «+7XXXXXXXXXX».
const LOCAL_LEN = 10;

function localDigits(text: string): string {
  // Drop the mask-owned "+7" prefix, keep digits only, cap at 10.
  // Tolerates pastes of «+7…», «8…» and 11-digit forms.
  let d = text.replace(/^\s*\+?7?/, '').replace(/\D/g, '');
  if (d.length === 11 && d.startsWith('8')) d = d.slice(1);
  return d.slice(0, LOCAL_LEN);
}

function formatPhone(d: string): string {
  const parts = ['+7'];
  if (d.length > 0) {
    parts.push(' (', d.slice(0, 3));
    if (d.length >= 3) parts.push(')');
    if (d.length > 3) parts.push(' ', d.slice(3, 6));
    if (d.length > 6) parts.push('-', d.slice(6, 8));
    if (d.length > 8) parts.push('-', d.slice(8, 10));
  }
  return parts.join('');
}

export function PhoneScreen({ navigation }: Props) {
  const [digits, setDigits] = useState('');
  const [busy, setBusy] = useState(false);
  const [focused, setFocused] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const phone = `+7${digits}`; // E.164, backend contract
  const valid = digits.length === LOCAL_LEN;
  // SWAP 2.0, волна 1 (§1.1): две неотмеченные галки, «Получить код» — когда отмечены обе.
  const pd = useEntryConsent((st) => st.pd);
  const terms = useEntryConsent((st) => st.terms);
  const setBox = useEntryConsent((st) => st.set);
  const boxesOk = !NEW_ACCENT || (pd && terms);
  const [nudge, setNudge] = useState(false);
  // Версия согласий нужна уже на экране кода (галки уходят в verify) — тянем заранее.
  useEffect(() => {
    if (NEW_ACCENT) void useConsent.getState().loadVersion();
  }, []);

  const submit = async () => {
    if (!valid) return;
    if (!boxesOk) {
      // ux 19.10: тап по неактивной кнопке не молчит — подсвечиваем неотмеченную галку.
      haptics.oops();
      setNudge(true);
      return;
    }
    // D-165: нажатие «Получить код» и есть принятие документов под кнопкой — с этого момента
    // установка видна рекламе (политика ПД, п. 3.14). До запроса кода: отказ SMS-канала согласия
    // не отменяет.
    grantAppMetricaConsent();
    setBusy(true);
    setError(null);
    try {
      const r = await requestCode({ phone });
      navigation.navigate('Code', {
        phone,
        devCode: r.dev_code,
        resendIn: r.resend_in,
        channel: r.channel,
      });
    } catch (e) {
      // D-73: код не ушёл, потому что лёг КАНАЛ (инцидент 18.08 — провайдер был недоступен
      // тридцать секунд). Ведём на экран кода отдельным состоянием, а не оставляем здесь:
      // телеграм-выход даст код, но вводить его нужно в поле, а поле живёт там. Сессия кода
      // в это время жива — бэкенд пишет её ДО вызова провайдера, — и кулдаун он же откатывает,
      // поэтому `resendIn: 0` не уловка, а правда.
      if (e instanceof ApiClientError && e.code === 'sms_send_failed') {
        navigation.navigate('Code', {
          phone,
          devCode: null,
          resendIn: 0,
          channel: 'sms_failed',
        });
        return;
      }
      // `phone_unroutable` (номер не мобильный) сюда попадает со своим текстом с бэка и НЕ
      // получает телеграм-выхода: он лечит недоступный канал, а не неверно введённый номер.
      // Сырую сетевую ошибку не показываем как есть — у неё английский текст «Network request
      // failed» (находка UX-гейта: этот catch единственный, кто её видит).
      setError(
        e instanceof ApiClientError
          ? e.message
          : 'Не получилось связаться с сервером. Проверь интернет и попробуй ещё раз.',
      );
    } finally {
      setBusy(false);
    }
  };

  if (NEW_ACCENT) {
    // Вход 2.0 по холсту `Login` (владелец 19.10: «проверять все против холста»): вордмарк 54 слева,
    // заголовок Unbounded, подпись над полем, две строки согласия со ссылками внутри фразы,
    // «Получить код» прижата книзу.
    return (
      <Screen>
        <ScrollView
          contentContainerStyle={styles.body2}
          keyboardShouldPersistTaps="handled"
          automaticallyAdjustKeyboardInsets
          showsVerticalScrollIndicator={false}
        >
          <View style={styles.logo2}>
            <SwapLogo size={54} />
          </View>
          <Text style={styles.h1v2} accessibilityRole="header">
            Вход по телефону
          </Text>
          <Text style={styles.sub2}>Позвоним или пришлём код. Паролей нет.</Text>
          <Text style={styles.label2}>Номер телефона</Text>
          <TextInput
            style={[styles.input2, focused && styles.input2Focus]}
            value={formatPhone(digits)}
            onChangeText={(t) => setDigits(localDigits(t))}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            keyboardType="phone-pad"
            textContentType="telephoneNumber"
            maxLength={18}
            accessibilityLabel="Номер телефона"
          />
          <View style={styles.lines}>
            <ConsentLine
              checked={pd}
              onToggle={(v) => setBox('pd', v)}
              invalid={nudge}
              label="Согласна на обработку персональных данных"
            >
              Согласна на <LegalInline slug="pd-consent" label="обработку персональных данных" />
            </ConsentLine>
            <ConsentLine
              checked={terms}
              onToggle={(v) => setBox('terms', v)}
              invalid={nudge}
              label="Принимаю условия и политику, мне есть 18"
            >
              Принимаю <LegalInline slug="tos" label="условия" /> и{' '}
              <LegalInline slug="privacy" label="политику" />, мне есть 18
            </ConsentLine>
          </View>
          <View style={styles.spacer} />
          {error ? <Text style={[styles.error, styles.error2]}>{error}</Text> : null}
          <Button
            label="Получить код"
            onPress={submit}
            loading={busy}
            disabled={!valid}
            looksDisabled={!boxesOk}
          />
        </ScrollView>
      </Screen>
    );
  }

  return (
    <Screen>
      {/* G4 (App Review, iPad-компат/короткое окно): контент обязан скроллиться, когда клавиатура
          ужимает вьюпорт — фиксированный centered-лейаут резал кнопку без возможности доскроллить.
          automaticallyAdjustKeyboardInsets поднимает контент над клавиатурой (iOS; Android — adjustResize). */}
      <ScrollView
        contentContainerStyle={styles.body}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.logo}>
          <SwapLogo />
        </View>
        <Text style={styles.h1}>Вход по телефону</Text>
        <Text style={styles.sub}>
          {NEW_ACCENT ? 'Позвоним или пришлём код. Паролей нет.' : 'Пришлём короткий код. Паролей нет.'}
        </Text>
        <TextInput
          style={styles.input}
          value={formatPhone(digits)}
          onChangeText={(t) => setDigits(localDigits(t))}
          keyboardType="phone-pad"
          textContentType="telephoneNumber"
          maxLength={18}
        />
        {NEW_ACCENT ? (
          <View style={styles.boxes}>
            <ConsentCheckbox
              checked={pd}
              onToggle={(v) => setBox('pd', v)}
              label="Согласна на обработку персональных данных"
              invalid={nudge}
              links={<LegalLink slug="pd-consent" label="Согласие на обработку" />}
            />
            <ConsentCheckbox
              checked={terms}
              onToggle={(v) => setBox('terms', v)}
              label="Принимаю условия и политику, мне есть 18"
              invalid={nudge}
              links={
                <>
                  <LegalLink slug="tos" label="Условия" />
                  <LegalLink slug="privacy" label="Политика" />
                </>
              }
            />
          </View>
        ) : null}
        {error ? <Text style={styles.error}>{error}</Text> : null}
        <Button
          label="Получить код"
          onPress={submit}
          loading={busy}
          disabled={!valid}
          looksDisabled={!boxesOk}
        />
        {/* Guideline 1.2: условия принимаются до входа; LegalDoc публичен (без авторизации).
            В 2.0 их принимает вторая галка выше, строка не нужна. */}
        {NEW_ACCENT ? null : (
        <View style={styles.terms}>
          <Text style={styles.termsText}>Продолжая, ты принимаешь</Text>
          <LegalLink slug="tos" label="Пользовательское соглашение" />
          {/* Без запятой: ссылки — отдельные элементы строки с columnGap, знак препинания
              отдельным <Text> встал бы через пробел. */}
          <Text style={styles.termsText}>и</Text>
          <LegalLink slug="community-rules" label="Правила сообщества" />
          <Text style={styles.termsText}>и</Text>
          {/* D-165: с этого нажатия работает AppMetrica, а она описана в политике (п. 3.14). */}
          <LegalLink slug="privacy" label="Политику конфиденциальности" />
        </View>
        )}
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  // ── Вход 2.0 (холст `Login`) ──
  body2: { flexGrow: 1, paddingHorizontal: space.gutter, paddingTop: 40, paddingBottom: 16 },
  logo2: { alignSelf: 'flex-start' },
  h1v2: {
    // 40 на холсте от глифов; у вордмарка строка выше глифов на ~10 — отсюда 30.
    marginTop: 30,
    fontFamily: font.display,
    fontSize: 26,
    lineHeight: 30,
    letterSpacing: -0.52,
    color: color.ink,
  },
  sub2: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  label2: { marginTop: 24, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  input2: {
    marginTop: 6,
    height: 56,
    paddingHorizontal: 16,
    backgroundColor: color.surface,
    borderWidth: 1.5,
    borderColor: color.line,
    borderRadius: 14,
    fontFamily: font.medium,
    fontSize: 18,
    letterSpacing: 0,
    color: color.ink,
  },
  input2Focus: { borderColor: color.ink },
  lines: { marginTop: 16, gap: 4 },
  spacer: { flex: 1, minHeight: 24 },
  error2: { marginBottom: 12 },
  body: { flexGrow: 1, justifyContent: 'center', padding: space.gutter, gap: 12 },
  logo: { alignItems: 'center', marginBottom: 12 },
  boxes: { gap: 4, marginTop: 4 },
  terms: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    alignItems: 'baseline',
    columnGap: 4,
    rowGap: 2,
    marginTop: 4,
  },
  termsText: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.muted },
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
