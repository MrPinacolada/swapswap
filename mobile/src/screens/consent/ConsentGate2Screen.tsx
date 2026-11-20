import { useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { submitConsent } from '../../api/users';
import { ConsentCheckbox } from '../../components/consent/ConsentCheckbox';
import { LegalLink } from '../../components/consent/LegalLink';
import { Button } from '../../components/ui/Button';
import { haptics } from '../../lib/haptics';
import { useAuth } from '../../store/auth';
import { useConsent } from '../../store/consent';
import { entryPlatform } from '../../store/entryConsent';
import { color, font, space } from '../../theme';
import { registerForPush } from '../../lib/registerForPush';
import { track } from '../../lib/telemetry';

/**
 * SWAP 2.0, волна 1 (§1.2): гейт согласия для тех, кто уже вошёл. Сессия переживает обновление
 * приложения, поэтому человек из 0.1.x открывает 2.0 залогиненным и после бампа версии согласий
 * получает `consent_required`. Здесь те же две галки, что на экране номера, а отправка — нынешний
 * `POST /users/me/consent`: галка ПД ставит цели (ПД, гео, передача за рубеж, а с D-197 ещё
 * примерку на своём фото и фото в мудбордах) отдельными флагами журнала, вторая — условия, политику и 18+. Новые люди сюда не попадают: их галки сервер
 * записал при входе.
 */
export function ConsentGate2Screen() {
  const insets = useSafeAreaInsets();
  const loadVersion = useConsent((s) => s.loadVersion);
  const version = useConsent((s) => s.version);
  const setConsentRequired = useAuth((s) => s.setConsentRequired);
  const [pd, setPd] = useState(false);
  const [terms, setTerms] = useState(false);
  const [nudge, setNudge] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => void loadVersion(), [loadVersion]);

  const submit = async () => {
    if (!pd || !terms) {
      haptics.oops();
      setNudge(true);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await submitConsent({
        version,
        phone_pd: true,
        geo_pd: true,
        trans_border: true,
        age18: true,
        tos: true,
        // D-197: та же галка ПД — и «Примерка на моём фото», и «Моё фото в мудбордах».
        tryon: true,
        mood_face: true,
        platform: entryPlatform(),
      });
      // Токен пушей без согласия сервер не хранит (волна 7): отправить его заново сейчас.
      void registerForPush({ force: true });
      track('client:consent_renewed', {});
      setConsentRequired(false);
    } catch (e) {
      if (e instanceof ApiClientError && e.code === 'consent_version_mismatch') {
        setError('Условия обновились. Попробуй ещё раз.');
        void loadVersion();
      } else {
        setError('Не получилось сохранить. Проверь интернет и попробуй ещё раз.');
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
        <Text style={styles.h1}>Мы обновили приложение</Text>
        <Text style={styles.sub}>Отметь две галки, и продолжим.</Text>
        <View style={styles.boxes}>
          <ConsentCheckbox
            checked={pd}
            onToggle={setPd}
            label="Согласна на обработку персональных данных"
            invalid={nudge}
            links={<LegalLink slug="pd-consent" label="Согласие на обработку" />}
          />
          <ConsentCheckbox
            checked={terms}
            onToggle={setTerms}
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
        {error ? <Text style={styles.error}>{error}</Text> : null}
        <Button label="Продолжить" onPress={submit} loading={busy} looksDisabled={!pd || !terms} />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  body: { flexGrow: 1, justifyContent: 'center', padding: space.gutter, gap: 12 },
  h1: { fontSize: 26, fontFamily: font.bold, color: color.ink },
  sub: { fontSize: 15, fontFamily: font.regular, color: color.muted, marginBottom: 8 },
  boxes: { gap: 4, marginBottom: 8 },
  error: { color: color.accentDeep, fontFamily: font.medium, fontSize: 14 },
});
