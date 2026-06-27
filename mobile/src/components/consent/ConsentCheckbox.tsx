import * as Haptics from 'expo-haptics';
import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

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
 * label + sublabel + inline legal-doc links. Pressing the row text toggles the box; the links
 * inside `links` intercept their own taps (they navigate instead). Unchecked by default —
 * the gate is explicit opt-in per 152-ФЗ.
 */
export function ConsentCheckbox({ checked, onToggle, label, sublabel, links, optional }: Props) {
  const toggle = () => {
    void Haptics.selectionAsync();
    onToggle(!checked);
  };

  return (
    <Pressable
      onPress={toggle}
      style={styles.row}
      accessibilityRole="checkbox"
      accessibilityState={{ checked }}
      accessibilityLabel={label}
      accessibilityHint={sublabel}
    >
      <View style={[styles.box, checked ? styles.boxChecked : null]}>{checked ? <Check /> : null}</View>
      <View style={styles.text}>
        <View style={styles.labelRow}>
          <Text style={styles.label}>{label}</Text>
          {optional ? <Text style={styles.optional}>по желанию</Text> : null}
        </View>
        {sublabel ? <Text style={styles.sublabel}>{sublabel}</Text> : null}
        {links ? <View style={styles.links}>{links}</View> : null}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', gap: 14, alignItems: 'flex-start', minHeight: 44, paddingVertical: 4 },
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
