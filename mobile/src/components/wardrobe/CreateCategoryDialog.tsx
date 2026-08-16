import { useRef, useState } from 'react';
import {
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import { ApiClientError } from '../../api/client';
import { createWardrobeCategory } from '../../api/wardrobe';
import { color, font, radius, space } from '../../theme';
import type { WardrobeCustomCategory } from '../../types/wardrobe';
import { Button } from '../ui/Button';

interface Props {
  visible: boolean;
  /** Успешное создание (или идемпотентный дубль — сервер вернёт существующую полку). */
  onCreated: (cat: WardrobeCustomCategory) => void;
  onClose: () => void;
}

/**
 * D-94: единый диалог «Своя категория» для всех трёх точек входа (пикер шторки вещи, пикер
 * шторки добавления, «+» в фильтр-баре). RN-Modal (не bottom-sheet): открывается и ПОВЕРХ
 * полноэкранного пикера-Modal'а, где gorhom-шторка не отрисуется. POST делает сам: кап (8) и
 * кривое имя сервер отбивает 422 — показываем его сообщение тостом.
 */
export function CreateCategoryDialog({ visible, onCreated, onClose }: Props) {
  const [busy, setBusy] = useState(false);
  // Ошибка — ВНУТРИ диалога (ревью 2026-08-15): тост живёт в корне приложения и рисуется ПОД
  // нативным Modal'ом — из диалога (тем более поверх Modal-пикера) его не видно.
  const [error, setError] = useState<string | null>(null);
  const draft = useRef('');
  const inputRef = useRef<TextInput>(null);

  // Свежий заход — чистое поле. Ремаунт инпута по session (сброс на рендере — паттерн
  // CategoryPicker); черновик-ref чистится в close (в рендере ref писать нельзя, линт refs).
  const [session, setSession] = useState(0);
  const [wasVisible, setWasVisible] = useState(visible);
  if (visible !== wasVisible) {
    setWasVisible(visible);
    if (visible) {
      setSession((s) => s + 1);
      setBusy(false);
      setError(null);
    }
  }

  const close = () => {
    draft.current = '';
    onClose();
  };

  const submit = () => {
    const name = draft.current.trim();
    if (!name || busy) return;
    setBusy(true);
    setError(null);
    createWardrobeCategory(name)
      .then((cat) => {
        onCreated(cat);
        close();
      })
      .catch((e: unknown) => {
        setError(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
      })
      .finally(() => setBusy(false));
  };

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={close}>
      <KeyboardAvoidingView
        style={styles.backdropWrap}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <Pressable style={styles.backdrop} onPress={close} accessibilityRole="button" />
        <View style={styles.card}>
          <Text style={styles.title}>Свой шкаф</Text>
          <View style={styles.inputBox}>
            <TextInput
              key={session}
              ref={inputRef}
              style={styles.inputText}
              placeholder="Например: Сумки"
              placeholderTextColor={color.muted}
              defaultValue=""
              onChangeText={(t) => {
                draft.current = t;
              }}
              maxLength={24}
              autoFocus
              returnKeyType="done"
              onSubmitEditing={submit}
              accessibilityLabel="Название шкафа"
            />
          </View>
          {error ? <Text style={styles.error}>{error}</Text> : null}
          <View style={styles.actions}>
            <Button label="Создать" onPress={submit} disabled={busy} loading={busy} />
            <Button label="Отмена" variant="ghost" onPress={close} disabled={busy} />
          </View>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdropWrap: { flex: 1, justifyContent: 'center', paddingHorizontal: space.xl },
  backdrop: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(39,33,40,0.45)',
  },
  card: {
    backgroundColor: color.bg,
    borderRadius: radius.lg,
    padding: space.lg,
    gap: 12,
  },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  // Зеркало inputBox/inputText с аплоада (коробка на обёртке, голый инпут внутри).
  inputBox: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
  },
  inputText: {
    padding: 0,
    fontSize: 16,
    lineHeight: 20,
    fontFamily: font.regular,
    letterSpacing: 0,
    color: color.ink,
  },
  actions: { gap: 8 },
  error: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.danger },
});
