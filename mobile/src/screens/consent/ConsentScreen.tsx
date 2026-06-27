import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useEffect } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ConsentCheckbox } from '../../components/consent/ConsentCheckbox';
import { LegalLink } from '../../components/consent/LegalLink';
import { Button } from '../../components/ui/Button';
import type { RootStackParamList } from '../../navigation/types';
import { useConsent } from '../../store/consent';
import { color, font, radius, space, type as textStyle } from '../../theme';

type Props = NativeStackScreenProps<RootStackParamList, 'Consent'>;

/**
 * 152-ФЗ consent gate — sits between Onboarding/Phone in the stack (Phone → Code → Feed).
 * Explicit opt-in: `phone_pd`, `age18`, `tos` are required to register (CTA stays disabled
 * until all three are checked); `geo_pd` and `trans_border` are recommended-but-optional.
 * Chosen flags persist in the consent store so CodeScreen can send them in verify().
 */
export function ConsentScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const flags = useConsent((s) => s.flags);
  const setFlag = useConsent((s) => s.setFlag);
  const loadVersion = useConsent((s) => s.loadVersion);

  // Resolve the live legal version once; verify() compares it server-side.
  useEffect(() => void loadVersion(), [loadVersion]);

  const canContinue = flags.phone_pd && flags.age18 && flags.tos;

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
            label="Проверка фото"
            sublabel="Фото вещей проверяет автоматический сервис модерации (Google), данные могут обрабатываться за рубежом. Нужно, чтобы публиковать вещи."
            links={<LegalLink slug="privacy" label="Политика конфиденциальности" />}
          />
          <View style={styles.divider} />

          <ConsentCheckbox
            checked={flags.age18}
            onToggle={(v) => setFlag('age18', v)}
            label="Мне исполнилось 18 лет"
          />
          <View style={styles.divider} />

          <ConsentCheckbox
            checked={flags.tos}
            onToggle={(v) => setFlag('tos', v)}
            label="Принимаю условия"
            links={
              <>
                <LegalLink slug="tos" label="Пользовательское соглашение" />
                <Text style={styles.inlineSep}>и</Text>
                <LegalLink slug="community-rules" label="Правила сообщества" />
              </>
            }
          />
        </View>

        <Text style={styles.footer}>Согласие всегда можно отозвать в настройках.</Text>
      </ScrollView>

      <View style={[styles.dock, { paddingBottom: insets.bottom + space.md }]}>
        <Button label="Продолжить" onPress={() => navigation.navigate('Phone')} disabled={!canContinue} />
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
  inlineSep: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.muted },
  footer: {
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 19,
    color: color.muted,
    textAlign: 'center',
    marginTop: space.md,
  },
  dock: {
    paddingHorizontal: space.gutter,
    paddingTop: space.sm,
    backgroundColor: color.bg,
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
});
