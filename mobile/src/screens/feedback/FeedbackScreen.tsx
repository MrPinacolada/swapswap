import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import Constants from 'expo-constants';
import { useState } from 'react';
import { Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { submitFeedback } from '../../api/feedback';
import type { FeedbackKind } from '../../api/feedback';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import type { RootStackParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';

// Diagnostic metadata (D-72): version + platform help reproduce a bug. Best-effort — never PD.
const APP_VERSION = Constants.expoConfig?.version ?? undefined;
const PLATFORM: 'IOS' | 'ANDROID' = Platform.OS === 'ios' ? 'IOS' : 'ANDROID';
const MAX = 2000;

const KINDS: { value: FeedbackKind; label: string }[] = [
  { value: 'BUG', label: 'Что-то сломалось' },
  { value: 'WISH', label: 'Пожелание' },
  { value: 'OTHER', label: 'Другое' },
];

/** D-72: «Написать нам» — the alpha bug/wish channel. Entry lives in Профиль (UX-gate). New UI →
 * built on the design system (Screen + chips + Button), no new primitives. */
export function FeedbackScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const showToast = useToast((s) => s.show);
  const [kind, setKind] = useState<FeedbackKind | null>(null);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);

  const ready = kind != null && text.trim().length > 0 && !busy;

  const send = async () => {
    if (kind == null || !text.trim()) return;
    setBusy(true);
    try {
      await submitFeedback({ kind, text: text.trim(), appVersion: APP_VERSION, platform: PLATFORM });
      showToast('Спасибо! Мы прочитаем каждое слово.');
      nav.goBack();
    } catch (e) {
      showToast(e instanceof ApiClientError ? e.message : 'Не отправилось. Попробуй ещё раз.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Screen title="Написать нам" onBack={() => nav.goBack()}>
      <ScrollView
        contentContainerStyle={styles.body}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
      >
        <Text style={styles.lead}>
          Мы в самом начале и правда читаем всё. Нашла баг, чего-то не хватает или просто идея —
          напиши, это очень помогает.
        </Text>

        <Text style={styles.label}>О чём это</Text>
        <View style={styles.kinds}>
          {KINDS.map((k) => {
            const on = kind === k.value;
            return (
              <Pressable
                key={k.value}
                onPress={() => setKind(k.value)}
                style={[styles.kindChip, on ? styles.kindChipOn : null]}
                accessibilityRole="radio"
                accessibilityState={{ selected: on }}
              >
                <Text style={[styles.kindText, on ? styles.kindTextOn : null]}>{k.label}</Text>
              </Pressable>
            );
          })}
        </View>

        <Text style={styles.label}>Сообщение</Text>
        <TextInput
          style={styles.input}
          value={text}
          onChangeText={setText}
          placeholder="Расскажи, что случилось или чего хочется…"
          placeholderTextColor={color.muted}
          multiline
          maxLength={MAX}
          textAlignVertical="top"
        />
        <Text style={styles.counter}>
          {text.length}/{MAX}
        </Text>

        <Button label="Отправить" onPress={() => void send()} disabled={!ready} loading={busy} />
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { padding: space.gutter, gap: 14 },
  lead: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  label: { fontFamily: font.semibold, fontSize: 14, color: color.ink, marginTop: 2 },
  kinds: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  kindChip: {
    minHeight: 44,
    justifyContent: 'center',
    paddingVertical: 9,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  kindChipOn: { backgroundColor: color.primaryDeep, borderColor: color.primaryDeep },
  kindText: { fontFamily: font.medium, fontSize: 14, color: color.ink },
  kindTextOn: { fontFamily: font.semibold, color: color.onAccent },
  input: {
    minHeight: 150,
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingTop: 14,
    paddingBottom: 14,
    fontSize: 16,
    fontFamily: font.regular,
    letterSpacing: 0,
    color: color.ink,
  },
  counter: { fontFamily: font.regular, fontSize: 12, color: color.muted, alignSelf: 'flex-end', marginTop: -6 },
});
