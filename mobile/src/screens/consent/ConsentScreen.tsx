import { useEffect, useState } from 'react';
import { Platform, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { submitConsent } from '../../api/users';
import { ConsentCheckbox } from '../../components/consent/ConsentCheckbox';
import { LegalLink } from '../../components/consent/LegalLink';
import { Button } from '../../components/ui/Button';
import { useAuth } from '../../store/auth';
import { useConsent } from '../../store/consent';
import { color, font, radius, space, type as textStyle } from '../../theme';
import type { ConsentIn } from '../../types/legal';
import { registerForPush } from '../../lib/registerForPush';

/** RN Platform.OS is broader than the API enum; only these three are valid consent platforms. */
function consentPlatform(): ConsentIn['platform'] {
  if (Platform.OS === 'android') return 'android';
  if (Platform.OS === 'ios') return 'ios';
  return 'web';
}

/**
 * 152-ФЗ consent gate — POST-login (B-08). RootNavigator shows it only while `consentRequired`,
 * so it survives reloads until consent is recorded and never re-appears for a consented user.
 * `age18` is the only checkbox that gates the CTA; `geo_pd` / `trans_border` are optional;
 * `phone_pd` stays visible for transparency but no longer gates (phone = contract basis); `tos`
 * уехал на экран входа (см. `submit`). On success it submits to POST /users/me/consent and clears
 * the gate via the auth store.
 */
export function ConsentGate() {
  const insets = useSafeAreaInsets();
  const flags = useConsent((s) => s.flags);
  const setFlag = useConsent((s) => s.setFlag);
  const loadVersion = useConsent((s) => s.loadVersion);
  const version = useConsent((s) => s.version);
  const setConsentRequired = useAuth((s) => s.setConsentRequired);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Resolve the live legal version once; the server validates it on submit.
  useEffect(() => void loadVersion(), [loadVersion]);

  const canContinue = flags.age18;

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await submitConsent({
        version,
        phone_pd: flags.phone_pd,
        geo_pd: flags.geo_pd,
        trans_border: flags.trans_border,
        age18: flags.age18,
        // Условия принимаются НА ЭКРАНЕ ВХОДА («Продолжая, ты принимаешь…», PhoneScreen), поэтому
        // отдельной галки здесь нет (owner 2026-08-06) — до этого экрана человек уже не дошёл бы,
        // не приняв их. Бэк по-прежнему требует tos=true (`tos_required`), и это правда: акцепт
        // состоялся действием, а не молчанием. Ссылки на оба документа живут на экране входа.
        tos: true,
        platform: consentPlatform(),
      });
      // Токен пушей без согласия сервер не хранит (волна 7): отправить его заново сейчас.
      if (flags.trans_border) void registerForPush({ force: true });
      setConsentRequired(false); // RootNavigator advances to Onboarding/Tabs reactively
    } catch (e) {
      if (e instanceof ApiClientError && e.code === 'consent_version_mismatch') {
        setError('Условия обновились. Обновляем версию — попробуй ещё раз.');
        void loadVersion();
      } else if (e instanceof ApiClientError && e.code === 'age_required') {
        setError('Для участия нужно быть старше 18 лет.');
      } else if (e instanceof ApiClientError && e.code === 'tos_required') {
        setError('Прими Пользовательское соглашение и Правила сообщества.');
      } else {
        setError('Не получилось сохранить согласие. Попробуй ещё раз.');
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <ScrollView
        contentContainerStyle={[styles.body, { paddingBottom: insets.bottom + space.md }]}
        showsVerticalScrollIndicator={false}
      >
        <Text style={styles.h1}>Прежде чем начать</Text>
        <Text style={styles.sub}>Мы не продаём данные и не спамим. Вот что нам нужно и зачем.</Text>

        <View style={styles.card}>
          <ConsentCheckbox
            checked={flags.phone_pd}
            onToggle={(v) => setFlag('phone_pd', v)}
            label="Телефон и аккаунт"
            sublabel="Создаём аккаунт по номеру телефона. Номер нужен только для входа."
            links={<LegalLink slug="pd-consent" label="Согласие на обработку персональных данных" />}
          />
          <View style={styles.divider} />

          <ConsentCheckbox
            checked={flags.geo_pd}
            onToggle={(v) => setFlag('geo_pd', v)}
            optional
            label="Геолокация"
            sublabel="Показываем вещи в твоём районе. Данные хранятся на серверах в России."
            links={<LegalLink slug="privacy" label="Политика конфиденциальности" />}
          />
          <View style={styles.divider} />

          <ConsentCheckbox
            checked={flags.trans_border}
            onToggle={(v) => setFlag('trans_border', v)}
            optional
            // D-129 (владелец 31.08): согласие на доставку уведомлений слито сюда — отдельной
            // галки на праймере больше нет. Значит эта строка обязана называть ОБЕ передачи, а не
            // одни фотографии: человек, у которого спросили про фото, про идентификатор своего
            // устройства не соглашался. Урезать её до «Проверка фото» нельзя — тогда согласие
            // перестанет покрывать пуши, а гейтить их будет продолжать (`push_service.notify`).
            label="Передача за пределы РФ"
            sublabel="Фото вещей и примерки обрабатывают автоматические сервисы за пределами РФ (США). Для доставки уведомлений в Google (США) и Apple (США) уходят идентификатор устройства, код события и типовая строка текста — без имени, телефона и названия вещи. Нужно, чтобы публиковать вещи, пользоваться примеркой и получать уведомления."
            links={<LegalLink slug="privacy" label="Политика конфиденциальности" />}
          />
          <View style={styles.divider} />

          <ConsentCheckbox
            checked={flags.age18}
            onToggle={(v) => setFlag('age18', v)}
            label="Мне исполнилось 18 лет"
          />
        </View>

        {/* Каналы отзыва — только реально существующие (pd-consent §7.2): email или удаление
            аккаунта. «В настройках» обещало несуществующий экран — юр-аудит 2026-07-16. */}
        <Text style={styles.footer}>
          Согласие можно отозвать: напиши на support@swapswap.ru или удали аккаунт в профиле.
        </Text>
      </ScrollView>

      <View style={[styles.dock, { paddingBottom: insets.bottom + space.md }]}>
        {error ? <Text style={styles.error}>{error}</Text> : null}
        <Button label="Продолжить" onPress={submit} disabled={!canContinue} loading={busy} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  body: { paddingHorizontal: space.gutter, paddingTop: space.md, gap: 8 },
  h1: { ...textStyle.h2, fontSize: 28, lineHeight: 32 },
  sub: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted, marginBottom: space.md },
  card: {
    backgroundColor: color.surface,
    borderRadius: radius.xl,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 18,
    paddingVertical: 6,
  },
  divider: { height: 1, backgroundColor: color.line, marginVertical: 6 },
  footer: {
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 19,
    color: color.muted,
    textAlign: 'center',
    marginTop: space.md,
  },
  error: {
    color: color.accentDeep,
    fontFamily: font.medium,
    fontSize: 14,
    lineHeight: 20,
    marginBottom: space.sm,
  },
  dock: {
    paddingHorizontal: space.gutter,
    paddingTop: space.sm,
    backgroundColor: color.bg,
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
});
