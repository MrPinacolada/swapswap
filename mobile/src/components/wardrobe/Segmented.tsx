import { Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';

interface Option<T extends string> {
  value: T;
  label: string;
}

interface Props<T extends string> {
  options: Option<T>[];
  value: T;
  onChange: (value: T) => void;
}

/** A compact iOS-style segmented control (2–3 options). Used for the wardrobe «Без фона / Оригинал»
 * per-item toggle. The selected segment lifts to a light surface pill on the sunk track. */
export function Segmented<T extends string>({ options, value, onChange }: Props<T>) {
  return (
    <View style={styles.track}>
      {options.map((o) => {
        const on = o.value === value;
        return (
          <Pressable
            key={o.value}
            onPress={() => onChange(o.value)}
            style={[styles.seg, on ? styles.segOn : null]}
            accessibilityRole="button"
            accessibilityState={{ selected: on }}
            accessibilityLabel={o.label}
          >
            <Text style={[styles.segText, on ? styles.segTextOn : null]} numberOfLines={1}>
              {o.label}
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
    borderRadius: radius.pill,
    padding: 3,
    gap: 3,
  },
  seg: {
    flex: 1,
    minHeight: 40,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radius.pill,
    paddingHorizontal: 10,
  },
  segOn: { backgroundColor: color.surface },
  segText: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  segTextOn: { fontFamily: font.semibold, color: color.ink },
});
