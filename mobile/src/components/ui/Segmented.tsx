import { Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';

export interface SegmentOption<T extends string> {
  key: T;
  label: string;
}

/** Two-or-more-option segmented control in a sunk track. The active pill lifts to `surface`. */
export function Segmented<T extends string>({
  options,
  value,
  onChange,
}: {
  options: SegmentOption<T>[];
  value: T;
  onChange: (key: T) => void;
}) {
  return (
    <View style={styles.track}>
      {options.map((opt) => {
        const active = opt.key === value;
        return (
          <Pressable
            key={opt.key}
            onPress={() => onChange(opt.key)}
            style={[styles.seg, active ? styles.segActive : null]}
            accessibilityRole="tab"
            accessibilityState={{ selected: active }}
          >
            <Text numberOfLines={1} style={[styles.label, active ? styles.labelActive : null]}>
              {opt.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  track: {
    flexDirection: 'row',
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md,
    padding: 4,
    gap: 4,
  },
  seg: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingVertical: 9, borderRadius: radius.sm },
  segActive: { backgroundColor: color.surface },
  label: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  labelActive: { fontFamily: font.semibold, color: color.ink },
});
