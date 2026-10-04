import { Ionicons } from '@expo/vector-icons';
import type { RefObject } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { MAX_QUERY_CHARS, SEARCH_COPY } from '../../lib/shopSearch';
import { color, font, radius } from '../../theme';

interface Props {
  /** Фокусом управляет экран поиска: поле смонтировано заранее и фокус берёт на открытии. */
  inputRef: RefObject<TextInput | null>;
  value: string;
  onChange: (text: string) => void;
  onSubmit: () => void;
  onCancel: () => void;
}

/**
 * Поле поиска в строке шапки экрана поиска (холст, экраны 02 и 03): поле на всю строку, справа
 * «Отмена». Стоит ровно там, где у ленты имена лент и лупа, но живёт в оверлее поиска, а не в
 * шапке ленты: шапку под ним никто не перестраивает.
 */
export function ShopSearchField({ inputRef, value, onChange, onSubmit, onCancel }: Props) {
  return (
    <View style={styles.row}>
      <View style={styles.box}>
        <Ionicons name="search" size={18} color={color.muted} />
        <TextInput
          ref={inputRef}
          style={styles.input}
          value={value}
          onChangeText={onChange}
          onSubmitEditing={onSubmit}
          placeholder={SEARCH_COPY.placeholder}
          placeholderTextColor={color.muted}
          autoCorrect={false}
          autoCapitalize="none"
          // Потолок бэка: длиннее лента отвечала 422, а экран читал это как отказ сети.
          maxLength={MAX_QUERY_CHARS}
          returnKeyType="search"
          blurOnSubmit
          accessibilityLabel={SEARCH_COPY.a11yField}
        />
        {value.length > 0 ? (
          <Pressable
            onPress={() => onChange('')}
            hitSlop={10}
            accessibilityRole="button"
            accessibilityLabel="Очистить"
          >
            <Ionicons name="close-circle" size={18} color={color.muted} />
          </Pressable>
        ) : null}
      </View>
      <Pressable
        onPress={onCancel}
        hitSlop={{ top: 12, bottom: 12, left: 8, right: 12 }}
        style={styles.cancel}
        accessibilityRole="button"
        accessibilityLabel={SEARCH_COPY.cancel}
      >
        <Text style={styles.cancelText}>{SEARCH_COPY.cancel}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  box: {
    flex: 1,
    height: 36,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 12,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  input: { flex: 1, fontFamily: font.regular, fontSize: 15, color: color.ink, padding: 0 },
  cancel: { height: 36, justifyContent: 'center' },
  cancelText: { fontFamily: font.semibold, fontSize: 15, color: color.accentDeep },
});
