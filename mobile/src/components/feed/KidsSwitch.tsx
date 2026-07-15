import { Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';

interface Props {
  kids: boolean;
  onChange: (kids: boolean) => void;
}

/**
 * Компактный переключатель режима ленты «Всё · Kids» (ux-gate: сегмент, НЕ бинарная пилюля —
 * оба ярлыка видны одновременно, «как вернуться» не нужно вспоминать). Живёт в шапке ленты
 * рядом с триггером фильтров; активный сегмент — заливка существующим акцентом (не новый хью).
 */
export function KidsSwitch({ kids, onChange }: Props) {
  return (
    <View style={styles.wrap} accessibilityRole="tablist">
      <Seg label="Всё" active={!kids} onPress={() => onChange(false)} />
      <Seg label="Kids" active={kids} onPress={() => onChange(true)} />
    </View>
  );
}

function Seg({ label, active, onPress }: { label: string; active: boolean; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      style={[styles.seg, active ? styles.segOn : null]}
      accessibilityRole="tab"
      accessibilityState={{ selected: active }}
      accessibilityLabel={label === 'Kids' ? 'SWAP Kids — детская лента' : 'Общая лента'}
    >
      <Text style={[styles.segText, active ? styles.segTextOn : null]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flexDirection: 'row',
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: color.line,
    padding: 2,
  },
  seg: {
    paddingVertical: 5,
    paddingHorizontal: 12,
    borderRadius: radius.pill,
  },
  segOn: { backgroundColor: color.primaryDeep },
  segText: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  segTextOn: { color: color.onAccent, fontFamily: font.semibold },
});
