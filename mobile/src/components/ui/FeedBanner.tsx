import type { ReactNode } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';

/** Потолки масштаба системного шрифта: плашка растёт с ним, но не превращается в абзац. */
const TITLE_MAX_SCALE = 1.3;
const CTA_MAX_SCALE = 1.2;
/** Край плашки по кромке карточки колоды (`DECK_PAD_H` у обеих лент), а не по gutter 20. */
const EDGE = 12;

/**
 * Плашка над лентой — общая оболочка «Вышла новая версия» и «Уведомления выключены» (одна семья
 * системных сообщений, одна геометрия; D-172, спецификация impeccable 2026-10-01).
 *
 * КОМПАКТНОСТЬ (owner 01.10, Android: «какая-то широкая»). На экране 360 dp под текст оставалось
 * ~161 pt, «Уведомления выключены» в 14 semibold занимает ~166 — заголовок рвался уже при
 * обычном шрифте, при крупном плашка вырастала до четырёх строк. Отсюда:
 * · край по кромке карточки (12, а не 20) и поджатые поля — +20 pt под текст;
 * · вторая строка только там, где она что-то добавляет (у уведомлений она повторяла кнопку);
 * · потолки `maxFontSizeMultiplier` вместо отключения масштаба: шрифт растёт, но до 1.3;
 * · на Android без `includeFontPadding` — у каждой строки не прибавляется лишний воздух.
 *
 * Нажимается ВСЯ плашка, кнопка нарисованная: тап-таргет — вся строка (48pt+), а не пилюля в
 * 32pt, и у одного жеста один исход.
 */
export function FeedBanner({
  icon,
  title,
  body,
  cta,
  onPress,
  tone,
  accessibilityLabel,
  accessibilityHint,
}: {
  icon: ReactNode;
  title: string;
  body?: string;
  cta: string;
  onPress: () => void;
  /** Кант: `give` — зелёный «обновление/вторая жизнь», `neutral` — всё остальное. Два зелёных
   *  канта в одном слоте слиплись бы в один блок. */
  tone: 'give' | 'neutral';
  accessibilityLabel: string;
  accessibilityHint?: string;
}): React.JSX.Element {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [
        styles.wrap,
        tone === 'give' ? styles.wrapGive : styles.wrapNeutral,
        pressed && styles.wrapPressed,
      ]}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      accessibilityHint={accessibilityHint}
      // Плашка появляется посреди листания: вежливое объявление, а не `alert`, перебивающий
      // чтение карточки скринридером (ux-гейт 2026-10-01).
      accessibilityLiveRegion="polite"
    >
      <View style={styles.icon}>{icon}</View>
      <View style={styles.body}>
        <Text style={styles.title} numberOfLines={2} maxFontSizeMultiplier={TITLE_MAX_SCALE}>
          {title}
        </Text>
        {body ? (
          <Text style={styles.text} numberOfLines={2} maxFontSizeMultiplier={TITLE_MAX_SCALE}>
            {body}
          </Text>
        ) : null}
      </View>
      <View style={styles.cta} pointerEvents="none">
        <Text style={styles.ctaText} numberOfLines={1} maxFontSizeMultiplier={CTA_MAX_SCALE}>
          {cta}
        </Text>
      </View>
    </Pressable>
  );
}

const androidText = Platform.OS === 'android'
  ? ({ includeFontPadding: false, textAlignVertical: 'center' } as const)
  : null;

const styles = StyleSheet.create({
  wrap: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginHorizontal: EDGE,
    marginBottom: 8,
    minHeight: 48,
    paddingVertical: 8,
    paddingLeft: 12,
    paddingRight: 8,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1.5,
  },
  // Зелёный кант — семантика «обновление/вторая жизнь», а не тревога (красный тут врал бы).
  wrapGive: { borderColor: color.giveTint },
  wrapNeutral: { borderColor: color.surfaceSunk },
  wrapPressed: { backgroundColor: color.surfaceSunk },
  icon: { width: 20, alignItems: 'center' },
  body: { flex: 1, minWidth: 0 },
  title: {
    fontFamily: font.semibold,
    fontSize: 14,
    lineHeight: 18,
    color: color.ink,
    flexShrink: 1,
    ...androidText,
  },
  text: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted, ...androidText },
  cta: {
    flexShrink: 0,
    minHeight: 32,
    justifyContent: 'center',
    paddingHorizontal: 12,
    borderRadius: radius.btn,
    backgroundColor: color.btnBg,
  },
  ctaText: { fontFamily: font.semibold, fontSize: 13, color: color.white, ...androidText },
});
