/**
 * Поле ввода переписки: скрепка слева, растущий бублик, кнопка «↑». Вынесено из чата сделки без
 * смены поведения (волна 4, `18-wave4-spec.md` 6.1): им пользуются чат сделки и Нить.
 */
import { Ionicons } from '@expo/vector-icons';
import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { color, font, radius, space } from '../../theme';

/** Вертикальные поля бублика ввода — живут на обёртке (см. комментарий у inputWrap). */
const INPUT_PAD_V = 11;
/** Строка задана ЯВНО, а не отдана шрифту: от неё считаются обе границы роста, и без неё
 *  «сколько строк влезает» плавало бы между платформами и менялось от любой правки кегля. */
const INPUT_LINE_H = 20;
/** Максимум — пять строк; дальше поле не растёт, а текст внутри прокручивается. Больше отдавать
 *  нельзя: композер уже стоит над клавиатурой и съедает переписку, ради которой экран открыт. */
const INPUT_MAX_LINES = 5;
const INPUT_MIN_H = INPUT_LINE_H;
const INPUT_MAX_H = INPUT_LINE_H * INPUT_MAX_LINES;

interface Props {
  value: string;
  onChangeText: (text: string) => void;
  onSend: () => void;
  /** Кнопка «↑» погашена: пусто, идёт отправка или ответ ещё в работе. */
  sendDisabled: boolean;
  placeholder: string;
  maxLength: number;
  /** Скрепка слева; без обработчика её нет. */
  onAttach?: () => void;
  attachLabel?: string;
  bottomInset: number;
  /** Над полем внутри той же плашки (полоса контекста Нити). */
  top?: ReactNode;
  /** Поле закрыто для ввода, набранный текст остаётся виден (лимит Нити, Д1). */
  locked?: boolean;
  autoFocus?: boolean;
}

export function ChatComposer({
  value,
  onChangeText,
  onSend,
  sendDisabled,
  placeholder,
  maxLength,
  onAttach,
  attachLabel = 'Отправить фото',
  bottomInset,
  top,
  locked = false,
  autoFocus = false,
}: Props) {
  return (
    <View style={[styles.wrap, { paddingBottom: bottomInset + 8 }]}>
      {top}
      <View style={styles.inputRow}>
        {onAttach ? (
          <Pressable onPress={onAttach} style={styles.attach} accessibilityRole="button" accessibilityLabel={attachLabel}>
            <Ionicons name="image-outline" size={22} color={color.muted} />
          </Pressable>
        ) : null}
        {/* Бублик и его вертикальные поля живут на ОБЁРТКЕ, а не на самом TextInput.
            Высоту НЕ считаем вручную. Так было: `height` ставился на само поле из
            `onContentSizeChange` — и поле запирало само себя. У многострочного TextInput с
            жёсткой высотой iOS возвращает в `contentSize` высоту РАМКИ, а не текста, так
            что новое значение приходило равным старому и рост вставал на первой строке
            (owner на живом устройстве 2026-08-21: «он не растёт»).
            Теперь поле не ограничено ничем и растёт само, а границы держит обёртка. */}
        <View style={[styles.inputWrap, locked ? styles.inputLocked : null]}>
          <TextInput
            style={[styles.input, locked ? styles.inputLockedText : null]}
            editable={!locked}
            autoFocus={autoFocus}
            value={value}
            onChangeText={onChangeText}
            placeholder={placeholder}
            placeholderTextColor={color.muted}
            multiline
            maxLength={maxLength}
          />
        </View>
        <Pressable
          onPress={onSend}
          disabled={sendDisabled}
          style={[styles.send, sendDisabled ? styles.sendOff : null]}
          accessibilityRole="button"
          accessibilityLabel="Отправить"
        >
          <Text style={styles.sendGlyph}>↑</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    paddingTop: 8,
    borderTopWidth: 1,
    borderTopColor: color.line,
    backgroundColor: color.bg,
  },
  inputRow: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 8,
    paddingHorizontal: space.md,
  },
  inputWrap: {
    flex: 1,
    // Границы РОСТА живут здесь, а не на поле: `maxHeight` на самом TextInput раздувает пустое
    // многострочное поле до максимума на iOS (B-36), а `height` ломает его же contentSize.
    // На обёртке это обычное правило раскладки — никаких сюрпризов от текстового поля.
    minHeight: INPUT_MIN_H + INPUT_PAD_V * 2,
    maxHeight: INPUT_MAX_H + INPUT_PAD_V * 2,
    justifyContent: 'flex-start',
    overflow: 'hidden',
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: radius.lg,
    paddingHorizontal: 14,
    paddingVertical: INPUT_PAD_V,
  },
  inputLocked: { opacity: 0.8 },
  inputLockedText: { color: color.muted },
  input: {
    // Никаких ограничений высоты ЗДЕСЬ: поле растёт вслед за текстом само, а min/max держит
    // обёртка (см. её комментарий — оба способа задать высоту на самом TextInput ломаются на iOS
    // по-своему). Вертикальных полей здесь тоже нет: их рисует обёртка, иначе последняя строка
    // ложится на рамку.
    padding: 0,
    textAlignVertical: 'top', // Android: иначе многострочный текст жмётся к центру
    includeFontPadding: false, // Android: лишние поля строки сбивают выравнивание в бублике
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: INPUT_LINE_H,
    color: color.ink,
  },
  // Кнопка фото слева от поля: 44×44 — ровно высота кнопки отправки, поэтому ряд остаётся
  // однострочным, а авто-рост инпута (44–120) не съезжает.
  attach: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  send: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sendOff: { opacity: 0.35 },
  sendGlyph: { color: color.white, fontFamily: font.bold, fontSize: 20, lineHeight: 22 },
});
