import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { reactivate, requestCode, verify } from '../../api/auth';
import { NEW_ACCENT } from '../../lib/newAccent';
import { useConsent } from '../../store/consent';
import { entryConsentPayload } from '../../store/entryConsent';
import { ApiClientError } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { SwapLogo } from '../../components/ui/SwapLogo';
import { useTelegramCodeFallback } from '../../lib/tgCodeFallback';
import type { RootStackParamList } from '../../navigation/types';
import { useAuth } from '../../store/auth';
import { confirmDialog } from '../../store/dialog';
import { color, font, radius, space } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Code'>;

function mmss(s: number): string {
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export function CodeScreen({ route }: Props) {
  const { phone, devCode, resendIn, channel } = route.params;
  // Номер в текстах — читаемым, а не «+79995553434» (вход 2.0).
  const shown = NEW_ACCENT ? prettyPhone(phone) : phone;
  const setSession = useAuth((s) => s.setSession);
  // D-11: voice = OTPcall (робот диктует код), flashcall = код в последних 6 цифрах номера.
  const voice = channel === 'voice';
  const flashcall = channel === 'flashcall';
  // Код не ушёл вовсе: провайдер был недоступен. Сессия кода в Valkey при этом ЖИВА — бэкенд
  // пишет её ДО вызова провайдера, — поэтому телеграм-тикет здесь сработает, а поле ввода уже
  // на экране. Ждать нечего, и звонка не будет: кнопку показываем сразу.
  //
  // СОСТОЯНИЕ, а не производное от параметра маршрута: канал ложится на секунды, и повторная
  // попытка вполне может пройти. Оставь мы вычисление от `channel`, экран после удачного
  // ресенда продолжал бы утверждать «звонок и СМС не проходят» — то есть врать ровно в тот
  // момент, когда всё заработало.
  const [channelDown, setChannelDown] = useState(channel === 'sms_failed');
  const [code, setCode] = useState(devCode ?? '');
  const [dev, setDev] = useState(devCode);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // B-42: cooldown (seconds) until «отправить код снова» unlocks; seeded from the server's resend_in.
  const [seconds, setSeconds] = useState(resendIn ?? 60);
  const [resending, setResending] = useState(false);
  // D-73: тот же флоу используется на экране НОМЕРА — там он нужен, когда код не ушёл вовсе
  // (инцидент 18.08: провайдер лёг, до этого экрана человек просто не доходил).
  const { tgBusy, askTgConsent, cooldownLeft } = useTelegramCodeFallback(phone, setError);

  useEffect(() => {
    const id = setInterval(() => setSeconds((s) => (s <= 1 ? 0 : s - 1)), 1000);
    return () => clearInterval(id);
  }, []);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      // B-08: старый путь — verify только phone+code, согласие на гейте после входа. SWAP 2.0,
      // волна 1 (§1.1): галки экрана номера едут сюда, и сервер пишет их при входе. Без обеих
      // галок (или вне 2.0) не шлём ничего — сервер оставит гейт, `consent_required` это скажет.
      const consent = NEW_ACCENT
        ? entryConsentPayload(useConsent.getState().version)
        : undefined;
      const token = await verify(consent ? { phone, code, consent } : { phone, code });
      // QS-L3 (D-33 gate): this number belongs to a soft-deleted account — no tokens were issued.
      // Legal requires an EXPLICIT «Восстановить аккаунт?» confirmation (no silent reactivation); on
      // confirm we redeem the one-shot ticket, which restores the account with forced re-consent.
      if (token.reactivation_required && token.reactivation_ticket) {
        const ticket = token.reactivation_ticket;
        void confirmDialog({
          title: 'Восстановить аккаунт?',
          body: 'Этот номер был привязан к удалённому аккаунту. Восстановим историю сделок и баллы — нужно будет заново принять условия.',
          confirmLabel: 'Восстановить',
          danger: false, // восстановление — созидательное действие, не удаление
        }).then((yes) => {
          if (!yes) return;
          return reactivate({ ticket })
            .then(setSession)
            .catch(() => setError('Не удалось восстановить аккаунт. Попробуй ещё раз.'));
        });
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
      setChannelDown(false);  // канал ожил — экран больше не должен обещать телеграм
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
        contentContainerStyle={NEW_ACCENT ? styles.body2 : styles.body}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
        showsVerticalScrollIndicator={false}
      >
        {/* Вход 2.0: та же раскладка, что у экрана номера (холст `Login`). */}
        <View style={NEW_ACCENT ? styles.logo2 : styles.logo}>
          <SwapLogo size={NEW_ACCENT ? 54 : undefined} />
        </View>
        <Text style={[styles.h1, NEW_ACCENT && styles.h1v2]}>
          {channelDown ? 'Код придёт в Telegram' : voice || flashcall ? 'Сейчас позвоним' : 'Код из SMS'}
        </Text>
        <Text style={styles.sub}>
          {channelDown
            ? `Звонок и СМС сейчас не проходят на ${shown}. Получи код в Telegram: это быстрее и не зависит от оператора.`
            : voice
              ? `Звоним на ${shown} — возьми трубку, робот продиктует код. Если звонка нет, через минуту придёт СМС с кодом.`
              : flashcall
                ? `Звоним на ${shown} — отвечать не нужно. Введи последние 4 цифры номера, с которого звонили. Если звонка нет, через минуту придёт СМС с кодом.`
                : `Отправили на ${shown}.`}
        </Text>
        {dev ? <Text style={styles.dev}>dev-код: {dev}</Text> : null}
        {/* В `sms_failed` кода у человека НЕТ, и поле ввода первым экраном — обещание, которое
            нечем исполнить. Поэтому здесь ведёт действие, которое код добывает, а поле идёт
            следом, для возвращения из Telegram. В остальных трёх состояниях код уже в пути
            (или показан над полем), и порядок остаётся прежним. */}
        {channelDown ? (
          <>
            {/* Пока идёт пауза — кнопка гаснет и показывает остаток. Без этого человек тапает
                её раз в четыре секунды и сжигает суточный лимит на канал, который у него,
                возможно, единственный (owner-инцидент 2026-08-24). */}
            <Button
              label={
                tgBusy
                  ? 'Открываем…'
                  : cooldownLeft > 0
                    ? `Можно снова через ${cooldownLeft} сек.`
                    : 'Получить код в Telegram'
              }
              onPress={askTgConsent}
              loading={tgBusy}
              disabled={cooldownLeft > 0}
              variant={code ? 'ghost' : 'primary'}
              style={styles.tgCta}
            />
            <Text style={styles.inputLabel}>Код из Telegram</Text>
          </>
        ) : null}
        <TextInput
          style={[styles.input, NEW_ACCENT && styles.input2]}
          value={code}
          onChangeText={setCode}
          keyboardType="number-pad"
          placeholder="0000"
          placeholderTextColor={color.muted}
        />
        {error ? <Text style={styles.error}>{error}</Text> : null}
        {/* Заливка всегда у той кнопки, которая реально двигает вперёд: пока кода нет — это
            Telegram, как только код введён — «Войти». Двух залитых кнопок на экране не бывает. */}
        <Button
          label="Войти"
          onPress={submit}
          loading={busy}
          variant={channelDown && !code ? 'ghost' : 'primary'}
        />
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
                : channelDown
                  ? 'Попробовать звонок ещё раз'
                  : 'Отправить код снова'}
          </Text>
        </Pressable>
        {/* D-73: фолбэк, когда код не доходит. Два РАЗНЫХ по силе сигнала, поэтому два момента
            показа. «Звонок не дошёл» (Sigma приняла задачу, но доставка у оператора не срослась)
            мы узнаём только постфактум — там ждём ~30с, потому что звонок правда может идти.
            `sms_failed` известен ДО отправки: ждать нечего, показываем сразу (инцидент 18.08). */}
        {!channelDown && (voice || flashcall) && seconds <= 30 ? (
          <Pressable
            onPress={askTgConsent}
            disabled={tgBusy || cooldownLeft > 0}
            hitSlop={8}
            accessibilityRole="button"
            style={styles.tgRow}
          >
            <Text style={[styles.tgText, cooldownLeft > 0 ? styles.tgTextMuted : null]}>
              {tgBusy
                ? 'Открываем…'
                : cooldownLeft > 0
                  ? `Можно снова через ${cooldownLeft} сек.`
                  : 'Не дошёл звонок? Получить код в Telegram'}
            </Text>
          </Pressable>
        ) : null}
      </ScrollView>
    </Screen>
  );
}

function prettyPhone(p: string): string {
  const d = p.replace(/\D/g, '').replace(/^7/, '');
  if (d.length !== 10) return p;
  return `+7 (${d.slice(0, 3)}) ${d.slice(3, 6)}-${d.slice(6, 8)}-${d.slice(8, 10)}`;
}

const styles = StyleSheet.create({
  // ── Вход 2.0 (как `PhoneScreen`, холст `Login`) ──
  body2: { flexGrow: 1, paddingHorizontal: space.gutter, paddingTop: 40, paddingBottom: 16, gap: 12 },
  logo2: { alignSelf: 'flex-start', marginBottom: 18, flexShrink: 0 },
  h1v2: { fontFamily: font.display, fontSize: 26, lineHeight: 30, letterSpacing: -0.52 },
  input2: { height: 56, paddingVertical: 0, borderRadius: 14, borderWidth: 1.5, borderColor: color.ink },
  body: { flexGrow: 1, justifyContent: 'center', padding: space.gutter, gap: 12 },
  // flexShrink: 0 обязателен. `SwapLogo` внутри тянет `adjustsFontSizeToFit`, а `body` —
  // flex-колонка: в самом длинном состоянии (`sms_failed`: три строки подзаголовка + кнопка +
  // поле + две ссылки) контент выдавливал вордмарк по высоте, и шрифт послушно схлопывался
  // до нечитаемых пикселей. На экране номера контент короче, поэтому там баг не проявлялся.
  logo: { alignItems: 'center', marginBottom: 12, flexShrink: 0 },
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
  resendRow: { alignSelf: 'center', paddingVertical: 4, marginTop: 2, minHeight: 44,
    justifyContent: 'center' },
  tgRow: { alignSelf: 'center', paddingVertical: 6, marginTop: 4, minHeight: 44, justifyContent: 'center' },
  tgTextMuted: { color: color.muted }, // пауза: строка гаснет, чтобы не звать тапать
  tgText: { fontSize: 14, fontFamily: font.semibold, color: color.primaryDeep },
  resendWait: { fontSize: 14, fontFamily: font.medium, color: color.muted, textAlign: 'center' },
  resendActive: {
    fontSize: 14,
    fontFamily: font.semibold,
    color: color.primaryDeep,
    textAlign: 'center',
  },
  // Ритм ГРУППАМИ, а не равными зазорами: у `body` общий gap 12, и на нём объяснение, действие,
  // поле и ретрай читались шестью равнозначными пунктами. Воздух перед кнопкой отделяет её от
  // текста (она — ответ на него), воздух перед подписью открывает блок «когда вернёшься».
  tgCta: { marginTop: 8 },
  // Подпись над полем: источник кода сменился, и безымянное поле «0 0 0 0» перестаёт быть
  // очевидным именно в этом состоянии.
  inputLabel: {
    fontSize: 14,
    fontFamily: font.medium,
    color: color.muted,
    marginTop: 8,
    marginBottom: -4,
  },
});
