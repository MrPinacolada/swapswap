import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useRef, useState } from 'react';
import { Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { submitFeedback } from '../../api/feedback';
import type { FeedbackKind } from '../../api/feedback';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { readAppVersion } from '../../lib/clientLog';
import { useAndroidKeyboardHeight } from '../../lib/useAndroidKeyboardHeight';
import type { RootStackParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';

import { FEEDBACK_KINDS as KINDS } from './feedbackThread';

// Diagnostic metadata (D-72): platform помогает воспроизвести баг (не ПД).
//
// app_version шлём с 07.09.2026. Прежний довод («не тянем expo-constants ради одного поля на
// альфе, одна сборка в обороте») умер дважды. Зависимости нет: `readAppVersion` уже живёт в
// `lib/clientLog` на expo-updates, который и так в бандле. А сборок в обороте больше одной с
// выпуска 0.1.1 — линии 0.1.0 и 0.1.1 живут одновременно, и OTA публикуется на обе. Цена пустого
// поля выяснилась на обращении #3 (06.09, «не вижу фото вещей»): в CRM у КАЖДОГО обращения стоит
// «версия —», и «баг текущего бандла» неотличим от «человек на старой сборке» — а это разные
// решения. Формат тот же, что у логов: `<runtimeVersion>+<8 символов updateId>`, ≤40 символов —
// ровно кап поля у бэка (`schemas/feedback.py`), так что 422 на обращении не будет.
const PLATFORM: 'IOS' | 'ANDROID' = Platform.OS === 'ios' ? 'IOS' : 'ANDROID';
const MAX = 2000;

/**
 * D-72: «Написать нам» — форма нового обращения. Entry lives in Профиль (UX-gate). Built on the
 * design system (Screen + chips + Button), no new primitives.
 *
 * Живёт отдельным файлом с тех пор, как у экрана появилась история обращений: форма показывается
 * в ДВУХ местах — как весь экран, пока обращений нет, и отдельным пушем по иконке «Написать нам»
 * в шапке списка. Оба входа обязаны показывать её без единого отличия, поэтому вилка ветвления
 * живёт в `FeedbackScreen`, а форма — здесь, ровно такой, какой была.
 */
export function FeedbackComposeScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const showToast = useToast((s) => s.show);
  const [kind, setKind] = useState<FeedbackKind | null>(null);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const scrollRef = useRef<ScrollView>(null);
  const kbHeight = useAndroidKeyboardHeight();

  const ready = kind != null && text.trim().length > 0 && !busy;

  const send = async () => {
    if (kind == null || !text.trim()) return;
    setBusy(true);
    try {
      await submitFeedback({
        kind,
        text: text.trim(),
        platform: PLATFORM,
        appVersion: readAppVersion(),
      });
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
        ref={scrollRef}
        // Android: поднимаем содержимое на высоту клавиатуры (edge-to-edge, см. хук), иначе она
        // закрывала поле и человек не видел, что печатает (owner 2026-09-24). iOS — штатно.
        contentContainerStyle={[styles.body, kbHeight > 0 ? { paddingBottom: kbHeight + 24 } : null]}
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
          onFocus={() => {
            // Клавиатура встаёт не мгновенно: докручиваем, когда высота уже учтена.
            setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 250);
          }}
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
