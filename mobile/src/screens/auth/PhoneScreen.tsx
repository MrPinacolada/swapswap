import { useIsFocused } from '@react-navigation/native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import {
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { requestCode } from '../../api/auth';
import { ApiClientError } from '../../api/client';
import { ConsentLine } from '../../components/consent/ConsentCheckbox';
import { LegalInline } from '../../components/consent/LegalLink';
import { grantAppMetricaConsent } from '../../lib/appMetrica';
import { pluralRu } from '../../lib/format';
import { haptics } from '../../lib/haptics';
import { useAndroidKeyboardHeight } from '../../lib/useAndroidKeyboardHeight';
import { Button } from '../../components/ui/Button';
import { SwapLogo } from '../../components/ui/SwapLogo';
import type { RootStackParamList } from '../../navigation/types';
import { useConsent } from '../../store/consent';
import { useEntryConsent } from '../../store/entryConsent';
import { color, font, space } from '../../theme';

/** Высота розы, с которой вордмарк крупный; ниже — мельче, а совсем без места его нет. */
const ROSE_ROOMY = 200;
const ROSE_MIN_LOGO = 64;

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
  const input = useRef<TextInput>(null);
  const insets = useSafeAreaInsets();
  const focusedScreen = useIsFocused();
  const androidKb = useAndroidKeyboardHeight();
  const [iosKb, setIosKb] = useState(false);
  const kbOpen = iosKb || androidKb > 0;
  const [roseH, setRoseH] = useState(0);
  const phone = `+7${digits}`; // E.164, backend contract
  const valid = digits.length === LOCAL_LEN;
  // Одна галка на всё (владелец 04.11, юр-риск принят им; было две, §1.1 волны 1). На сервер
  // по-прежнему уходят обе отметки: контракт `/auth/verify` не меняется.
  const pd = useEntryConsent((st) => st.pd);
  const terms = useEntryConsent((st) => st.terms);
  const setBox = useEntryConsent((st) => st.set);
  const boxesOk = pd && terms;
  const [nudge, setNudge] = useState(false);
  const left = LOCAL_LEN - digits.length;
  const [askedDigits, setAskedDigits] = useState(false);
  const showHint = !valid && (digits.length > 0 || askedDigits);

  // Android считает `useAndroidKeyboardHeight`; на iOS поднимает KeyboardAvoidingView, здесь только
  // признак: при открытой клавиатуре нижний отступ под жест не нужен и подпись убирается.
  useEffect(() => {
    if (Platform.OS !== 'ios') return;
    const show = Keyboard.addListener('keyboardWillShow', () => setIosKb(true));
    const hide = Keyboard.addListener('keyboardWillHide', () => setIosKb(false));
    return () => {
      show.remove();
      hide.remove();
    };
  }, []);

  // Версия согласий нужна уже на экране кода (галки уходят в verify) — тянем заранее.
  useEffect(() => {
    void useConsent.getState().loadVersion();
  }, []);

  const submit = async () => {
    // Кнопка всегда тёмная (ux-гейт 04.11): серая не объясняла, чего не хватает. Тап отвечает сам.
    if (!valid) {
      haptics.oops();
      setAskedDigits(true);
      input.current?.focus();
      return;
    }
    if (!boxesOk) {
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

  // Раскладка C (макет 04.11): свободную высоту занимает роза с вордмарком, поэтому пустоты нет на
  // любом экране; форма одной колонкой ниже, кнопка сразу под галкой.
  return (
    <KeyboardAvoidingView
      style={[styles.root, androidKb > 0 && { paddingBottom: androidKb }]}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      {focusedScreen ? <StatusBar style="light" /> : null}
      <View
        style={[styles.rose, { paddingTop: insets.top, minHeight: insets.top + 8 }]}
        onLayout={(e) => setRoseH(e.nativeEvent.layout.height - insets.top)}
      >
        {roseH >= ROSE_MIN_LOGO ? (
          <View style={styles.logo}>
            <SwapLogo size={roseH >= ROSE_ROOMY ? 40 : 30} onDeep />
          </View>
        ) : null}
      </View>
      <ScrollView
        style={styles.formScroll}
        contentContainerStyle={[styles.form, { paddingBottom: kbOpen ? 10 : insets.bottom + 12 }]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        <Text style={styles.h1} accessibilityRole="header">
          Вход по телефону
        </Text>
        {kbOpen ? null : <Text style={styles.sub}>Позвоним или пришлём код. Паролей нет.</Text>}
        <View style={[styles.field, kbOpen && styles.fieldTight]}>
          <TextInput
            ref={input}
            autoFocus
            style={[styles.input, focused && styles.inputFocus]}
            value={formatPhone(digits)}
            onChangeText={(t) => setDigits(localDigits(t))}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            keyboardType="phone-pad"
            textContentType="telephoneNumber"
            maxLength={18}
            accessibilityLabel="Номер телефона"
          />
          {/* Подсказка внутри поля (подпись над полем убрана, 04.11): форма не двигается при вводе. */}
          <Text style={styles.hint} pointerEvents="none" accessibilityLiveRegion="polite">
            {showHint ? `Ещё ${left} ${pluralRu(left, 'цифра', 'цифры', 'цифр')}` : ''}
          </Text>
        </View>
        <View style={styles.consent}>
          <ConsentLine
            checked={boxesOk}
            onToggle={(v) => {
              setBox('pd', v);
              setBox('terms', v);
            }}
            invalid={nudge}
            label="Согласна на обработку персональных данных, принимаю условия и политику. Мне есть 18"
          >
            Согласна на <LegalInline slug="pd-consent" label="обработку персональных данных" />, принимаю{' '}
            <LegalInline slug="tos" label="условия" /> и <LegalInline slug="privacy" label="политику" />. Мне есть 18
          </ConsentLine>
        </View>
        {nudge && !boxesOk ? (
          <Text style={styles.warn} accessibilityLiveRegion="polite">
            Отметь, что согласна, чтобы продолжить
          </Text>
        ) : null}
        {error ? <Text style={styles.error}>{error}</Text> : null}
        <View style={styles.cta}>
          <Button label="Получить код" onPress={submit} loading={busy} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  rose: { flexGrow: 1, flexBasis: 0, backgroundColor: color.primaryDeep, justifyContent: 'flex-end', overflow: 'hidden' },
  logo: { paddingHorizontal: space.gutter, paddingBottom: 16 },
  formScroll: { flexGrow: 0, flexShrink: 1 },
  form: { paddingHorizontal: space.gutter, paddingTop: 20 },
  h1: { fontFamily: font.display, fontSize: 24, lineHeight: 28, letterSpacing: -0.48, color: color.ink },
  sub: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  field: { marginTop: 20, justifyContent: 'center' },
  fieldTight: { marginTop: 12 },
  input: {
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
  inputFocus: { borderColor: color.ink },
  hint: { position: 'absolute', right: 16, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  consent: { marginTop: 16 },
  // 34 = галка 22 + зазор 12: строка встаёт под текстом согласия, а не под галкой.
  warn: { marginTop: 4, marginLeft: 34, fontFamily: font.medium, fontSize: 13, lineHeight: 18, color: color.accentDeep },
  error: { marginTop: 12, fontFamily: font.medium, fontSize: 14, lineHeight: 20, color: color.accentDeep },
  cta: { marginTop: 12 },
});
