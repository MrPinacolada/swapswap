import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { updateProfile } from '../../api/users';
import type { ProfilePatch } from '../../api/users';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import { Button } from '../ui/Button';

export type EditField = 'name' | 'bio';

export interface EditConfig {
  field: EditField;
  title: string;
  placeholder: string;
  value: string;
  maxLength: number;
  multiline?: boolean;
  hint?: string;
}

export interface EditFieldHandle {
  open: (config: EditConfig) => void;
}

// Soft-guard (UX R-3): WARN, never block, when a bio carries contacts/links that belong in the
// deal chat — phones, social handles, URLs. Минимизация овершеринга, не цензура.
const UNSAFE = /(https?:\/\/|www\.|t\.me\/|vk\.com|instagram|telegram|@[a-z0-9_]{3,}|\d[\d\s().-]{7,})/i;

/** Bottom-sheet editor for a single profile field (name / «о себе»), B-04. Imperative `open(cfg)`
 * seeds it and presents; on save it PATCHes /users/me and re-applies the returned user. */
export const EditFieldSheet = forwardRef<EditFieldHandle>(function EditFieldSheet(_props, ref) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const applyUser = useProfile((s) => s.applyUser);
  const showToast = useToast((s) => s.show);
  const [cfg, setCfg] = useState<EditConfig | null>(null);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);

  useImperativeHandle(
    ref,
    () => ({
      open: (c) => {
        setCfg(c);
        setText(c.value);
        setBusy(false);
        sheet.current?.present();
      },
    }),
    [],
  );

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );

  const save = async () => {
    if (cfg == null) return;
    setBusy(true);
    try {
      const trimmed = text.trim();
      const patch: ProfilePatch = cfg.field === 'bio' ? { bio: trimmed } : { name: trimmed };
      applyUser(await updateProfile(patch));
      sheet.current?.dismiss();
      showToast('Сохранено');
    } catch (e) {
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось сохранить');
    } finally {
      setBusy(false);
    }
  };

  const remaining = cfg != null ? cfg.maxLength - text.length : 0;
  const warn = cfg?.field === 'bio' && text.trim().length > 0 && UNSAFE.test(text);

  return (
    <BottomSheetModal
      ref={sheet}
      enableDynamicSizing
      keyboardBehavior="interactive"
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.title}>{cfg?.title ?? ''}</Text>
        <BottomSheetTextInput
          style={[styles.input, cfg?.multiline ? styles.inputMultiline : null]}
          placeholder={cfg?.placeholder}
          placeholderTextColor={color.muted}
          value={text}
          onChangeText={setText}
          maxLength={cfg?.maxLength}
          multiline={cfg?.multiline ?? false}
          autoFocus
        />
        <View style={styles.metaRow}>
          <Text style={[styles.hint, warn ? styles.warn : null]} numberOfLines={2}>
            {warn
              ? 'Лучше без телефона и ссылок — для этого есть чат сделки.'
              : (cfg?.hint ?? ' ')}
          </Text>
          {cfg != null && remaining <= 40 ? (
            <Text style={styles.counter}>{remaining}</Text>
          ) : null}
        </View>
        <Button label="Сохранить" onPress={save} loading={busy} disabled={busy} style={styles.cta} />
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 10 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  input: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
    fontSize: 16,
    fontFamily: font.regular,
    letterSpacing: 0,
    color: color.ink,
  },
  inputMultiline: { minHeight: 96, textAlignVertical: 'top' },
  metaRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, minHeight: 18 },
  hint: { flex: 1, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  warn: { color: color.accentDeep },
  counter: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  cta: { marginTop: 4 },
});
