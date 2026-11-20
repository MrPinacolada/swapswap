/**
 * Анкета v4, Г4 «О себе» (холст Mb4About): семь вопросов теста 4 чипами («до двух», у Q04 — один
 * ответ) и свободное «какой стороны вкуса здесь не было». Ответы необязательны, «Дальше» внизу
 * поверх затухания.
 */
import { useEffect, useRef, useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import { toggleChoice } from '../../lib/mood4';
import { useMood4 } from '../../store/mood4';
import { color, font } from '../../theme';
import { M4Bar, M4Chip, M4Chips, M4Fade, M4Main, M4Q, M4Title, PAPER } from './parts';

const OPEN_MAX = 300;
const TEXT_SAVE_MS = 600;

export function QuizAbout({
  onNext,
  onBack,
  nextLabel = 'Дальше',
  busy,
  onSave,
}: {
  onNext: () => void;
  onBack?: () => void;
  nextLabel?: string;
  busy?: boolean;
  /** Вкладка «Стиль»: «Готово» в шапке — сохранить и выйти. */
  onSave?: () => void;
}) {
  const insets = useSafeAreaInsets();
  const state = useMood4((s) => s.state);
  const patch = useMood4((s) => s.patch);
  const [open, setOpen] = useState(state?.answers.open ?? '');
  const t = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (t.current) clearTimeout(t.current);
    },
    [],
  );

  if (!state) return <View style={[styles.root, { paddingTop: insets.top }]} />;
  const q = state.answers.q;

  const onOpen = (v: string) => {
    setOpen(v);
    if (t.current) clearTimeout(t.current);
    t.current = setTimeout(() => patch({ open: v }), TEXT_SAVE_MS);
  };

  const done = (then: () => void = onNext) => {
    if (t.current) clearTimeout(t.current);
    if (open !== state.answers.open) patch({ open });
    then();
  };

  return (
    <KeyboardAvoidingView
      style={[styles.root, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 12 }]}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <M4Bar step="О себе" onBack={onBack} right={onSave ? 'Готово' : undefined} onRight={onSave ? () => done(onSave) : undefined} />
      <ScrollView style={styles.flex} contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
        <M4Title top={6}>Несколько вопросов</M4Title>
        {state.catalog.questions.map((qq) => (
          <View key={qq.id}>
            <M4Q hint={qq.max === 1 ? 'один ответ' : 'до двух'}>{qq.text}</M4Q>
            <M4Chips top={8}>
              {qq.options.map((o) => (
                <M4Chip
                  key={o}
                  label={o}
                  role={qq.max === 1 ? 'radio' : 'checkbox'}
                  state={(q[qq.id] ?? []).includes(o) ? 'pick' : ''}
                  onPress={() => {
                    haptics.tick();
                    patch({ q: { [qq.id]: toggleChoice(q[qq.id] ?? [], o, qq.max) } });
                  }}
                />
              ))}
            </M4Chips>
          </View>
        ))}
        <M4Q>Какой стороны твоего вкуса здесь не было?</M4Q>
        <Text style={styles.hint}>Необязательно. Например: «вестерн», «люблю шляпы», «всё в цветах и рюшах»</Text>
        <TextInput
          value={open}
          onChangeText={onOpen}
          maxLength={OPEN_MAX}
          multiline
          style={styles.input}
          placeholderTextColor={color.muted}
          accessibilityLabel="Какой стороны твоего вкуса здесь не было"
        />
      </ScrollView>
      <M4Fade />
      <M4Main label={nextLabel} onPress={() => done()} busy={busy} />
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  flex: { flex: 1 },
  body: { paddingBottom: 20 },
  hint: { marginTop: 4, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  input: {
    marginTop: 8,
    minHeight: 76,
    paddingHorizontal: 14,
    paddingTop: 10,
    paddingBottom: 10,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surface,
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 20,
    color: color.ink,
    textAlignVertical: 'top',
  },
});
