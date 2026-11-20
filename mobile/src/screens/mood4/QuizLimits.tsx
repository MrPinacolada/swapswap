/**
 * Анкета v4, Г5 «Границы» (холст Mb4Limits; поля — как в тесте 4): длина юбок и платьев («не ношу»
 * — отдельно), каблук и украшения (один), цвета «хочу» и «не надену» (исключают друг друга),
 * «не надену» текстом, рост. Всё необязательно.
 */
import { useEffect, useRef, useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import { type LimitListKey, parseHeight, toggleLimit } from '../../lib/mood4';
import { useMood4 } from '../../store/mood4';
import { color, font } from '../../theme';
import { M4Bar, M4Chip, M4Chips, M4Fade, M4Main, M4Q, M4Sub, M4Title, PAPER } from './parts';

const NO_OWN_MAX = 200;
const TEXT_SAVE_MS = 600;

export function QuizLimits({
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
  const [noOwn, setNoOwn] = useState(state?.answers.lim.noOwn ?? '');
  const [height, setHeight] = useState(state?.answers.lim.height != null ? String(state.answers.lim.height) : '');
  const [heightBad, setHeightBad] = useState(false);
  const t = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (t.current) clearTimeout(t.current);
    },
    [],
  );

  if (!state) return <View style={[styles.root, { paddingTop: insets.top }]} />;
  const lim = state.answers.lim;
  const c = state.catalog;

  const tap = (key: LimitListKey, v: string, single = false) => {
    haptics.tick();
    patch({ lim: toggleLimit(lim, key, v, single) });
  };

  const onNoOwn = (v: string) => {
    setNoOwn(v);
    if (t.current) clearTimeout(t.current);
    t.current = setTimeout(() => patch({ lim: { noOwn: v } }), TEXT_SAVE_MS);
  };

  const commitHeight = (v: string) => {
    const h = parseHeight(v);
    setHeightBad(h === undefined);
    if (h !== undefined && h !== lim.height) patch({ lim: { height: h } });
  };

  const done = (then: () => void = onNext) => {
    if (t.current) clearTimeout(t.current);
    if (noOwn !== lim.noOwn) patch({ lim: { noOwn } });
    commitHeight(height);
    then();
  };

  const row = (title: string, key: LimitListKey, opts: string[], single = false) => (
    <View>
      <M4Q hint={single ? 'один' : undefined}>{title}</M4Q>
      <M4Chips top={8}>
        {opts.map((o) => (
          <M4Chip
            key={o}
            label={o}
            role={single ? 'radio' : 'checkbox'}
            state={lim[key].includes(o) ? 'pick' : ''}
            onPress={() => tap(key, o, single)}
          />
        ))}
      </M4Chips>
    </View>
  );

  const colors = (title: string, key: 'cwant' | 'cno') => (
    <View>
      <M4Q>{title}</M4Q>
      <M4Chips top={8}>
        {c.colors.map((cl) => (
          <M4Chip
            key={cl.name}
            label={cl.name}
            swatch={cl.hex}
            state={lim[key].includes(cl.name) ? (key === 'cno' ? 'no' : 'pick') : ''}
            onPress={() => tap(key, cl.name)}
          />
        ))}
      </M4Chips>
    </View>
  );

  return (
    <KeyboardAvoidingView
      style={[styles.root, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 12 }]}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <M4Bar step="Что ты носишь" onBack={onBack} right={onSave ? 'Готово' : undefined} onRight={onSave ? () => done(onSave) : undefined} />
      <ScrollView style={styles.flex} contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled" showsVerticalScrollIndicator={false}>
        <M4Title top={6}>Границы</M4Title>
        <M4Sub top={6}>Мудборды будут в этих рамках.</M4Sub>
        {row('Юбки какой длины носишь', 'skirt', c.lengths)}
        {row('Платья какой длины носишь', 'dress', c.lengths)}
        {row('Каблук', 'heel', c.heel, true)}
        {row('Украшения', 'metal', c.metal, true)}
        {colors('Цвета, которые хочешь видеть на себе', 'cwant')}
        {colors('Цвета, которые не наденешь', 'cno')}
        <M4Q>Чего ты точно не наденешь</M4Q>
        <Text style={styles.hint}>Необязательно. Например: «брюки», «ничего с открытой спиной»</Text>
        <TextInput
          value={noOwn}
          onChangeText={onNoOwn}
          maxLength={NO_OWN_MAX}
          multiline
          style={styles.input}
          accessibilityLabel="Чего ты точно не наденешь"
        />
        <M4Q>Рост, см</M4Q>
        <Text style={styles.hint}>Необязательно</Text>
        <TextInput
          value={height}
          onChangeText={(v) => {
            setHeight(v);
            setHeightBad(false);
          }}
          onEndEditing={() => commitHeight(height)}
          keyboardType="number-pad"
          maxLength={3}
          style={[styles.input, styles.height, heightBad && styles.bad]}
          accessibilityLabel="Рост в сантиметрах"
        />
        {heightBad ? <Text style={styles.badText}>От 130 до 210 см.</Text> : null}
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
    minHeight: 64,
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
  height: { minHeight: 48, width: 120 },
  bad: { borderColor: color.accentDeep },
  badText: { marginTop: 4, fontFamily: font.medium, fontSize: 13, color: color.accentDeep },
});
