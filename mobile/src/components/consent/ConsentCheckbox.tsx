import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { haptics } from '../../lib/haptics';
import { color, font, radius } from '../../theme';

interface Props {
  checked: boolean;
  onToggle: (next: boolean) => void;
  label: string;
  sublabel?: string;
  /** Inline links rendered after the sublabel (tappable «Политика…», «Правила…»). */
  links?: ReactNode;
  /** Optional «по желанию» tag for recommended-but-not-required rows (geo / trans-border). */
  optional?: boolean;
  /** SWAP 2.0, волна 1 (ux): подсветить неотмеченную обязательную галку после тапа по неактивной
   * кнопке. Рамка цвета ошибки, без текста: что отметить, видно по самой строке. */
  invalid?: boolean;
}

/**
 * Строка согласия входа 2.0 (холст `Login`): галка 22, фраза 14/20 со ссылками внутри
 * (`LegalInline`). Тап по фразе переключает галку, тап по ссылке открывает документ.
 */
export function ConsentLine({
  checked,
  onToggle,
  label,
  invalid,
  children,
}: {
  checked: boolean;
  onToggle: (next: boolean) => void;
  /** Для скринридера — фраза без ссылок. */
  label: string;
  invalid?: boolean;
  children: ReactNode;
}) {
  const toggle = () => {
    haptics.tick();
    onToggle(!checked);
  };
  return (
    <View style={styles.line}>
      <Pressable
        onPress={toggle}
        hitSlop={11}
        accessibilityRole="checkbox"
        accessibilityState={{ checked }}
        accessibilityLabel={label}
      >
        <View style={[styles.lineBox, checked ? styles.boxChecked : null, invalid && !checked ? styles.boxInvalid : null]}>
          {checked ? <Check /> : null}
        </View>
      </Pressable>
      <Text style={styles.lineText} onPress={toggle} suppressHighlighting>
        {children}
      </Text>
    </View>
  );
}

/** Drawn checkmark — no icon-font dependency (matches src/components/ui/icons.tsx). */
function Check() {
  return (
    <View style={styles.check}>
      <View style={styles.checkShort} />
      <View style={styles.checkLong} />
    </View>
  );
}

/**
 * One consent row: a real checkbox affordance (drawn check, not emoji), a ≥44px touch target,
 * label + sublabel + inline legal-doc links. Unchecked by default — explicit opt-in per 152-ФЗ.
 * Owner-баг 2026-07-27: links живут ВНЕ тогл-Pressable — вложенный Pressable-в-Pressable на
 * ссылках глотал тапы («не тыкаются»), сам ряд при этом тоглился нормально.
 */
export function ConsentCheckbox({
  checked,
  onToggle,
  label,
  sublabel,
  links,
  optional,
  invalid,
}: Props) {
  const toggle = () => {
    haptics.tick();
    onToggle(!checked);
  };

  return (
    <View style={styles.row}>
      <Pressable
        onPress={toggle}
        style={styles.pressArea}
        accessibilityRole="checkbox"
        accessibilityState={{ checked }}
        accessibilityLabel={label}
        accessibilityHint={sublabel}
      >
        <View
          style={[
            styles.box,
            checked ? styles.boxChecked : null,
            invalid && !checked ? styles.boxInvalid : null,
          ]}
        >
          {checked ? <Check /> : null}
        </View>
        <View style={styles.text}>
          <View style={styles.labelRow}>
            <Text style={styles.label}>{label}</Text>
            {optional ? <Text style={styles.optional}>по желанию</Text> : null}
          </View>
          {sublabel ? <Text style={styles.sublabel}>{sublabel}</Text> : null}
        </View>
      </Pressable>
      {links ? <View style={[styles.links, styles.linksIndent]}>{links}</View> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { paddingVertical: 4 },
  line: { flexDirection: 'row', alignItems: 'flex-start', gap: 12, minHeight: 44 },
  lineBox: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: color.muted,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  lineText: { flex: 1, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.ink },
  pressArea: { flexDirection: 'row', gap: 14, alignItems: 'flex-start', minHeight: 44 },
  // Выравнивание ссылок под текстовой колонкой: ширина чекбокса 26 + gap 14.
  linksIndent: { marginLeft: 40 },
  box: {
    width: 26,
    height: 26,
    borderRadius: 8,
    borderWidth: 2,
    borderColor: color.primarySoft,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 1,
  },
  boxChecked: { backgroundColor: color.primaryDeep, borderColor: color.primaryDeep },
  boxInvalid: { borderColor: color.accentDeep },
  check: { width: 14, height: 12, alignItems: 'center', justifyContent: 'center' },
  // A tick built from two bars meeting at the heel — short up-left, long up-right.
  checkShort: {
    position: 'absolute',
    width: 6,
    height: 2.5,
    borderRadius: 2,
    backgroundColor: color.white,
    left: 0,
    bottom: 3,
    transform: [{ rotate: '45deg' }],
  },
  checkLong: {
    position: 'absolute',
    width: 11,
    height: 2.5,
    borderRadius: 2,
    backgroundColor: color.white,
    right: -1,
    bottom: 5,
    transform: [{ rotate: '-50deg' }],
  },
  text: { flex: 1, gap: 3, paddingTop: 1 },
  labelRow: { flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  label: { fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  optional: {
    fontFamily: font.medium,
    fontSize: 11,
    color: color.muted,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingHorizontal: 8,
    paddingVertical: 2,
    overflow: 'hidden',
  },
  sublabel: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.muted },
  links: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6, marginTop: 3 },
});
