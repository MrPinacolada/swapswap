import { Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';

export interface SegmentOption<T extends string> {
  key: T;
  label: string;
  /** Count pill next to the label (>0 → shown). Used for «N хотят забрать» on «Сделки» — the
   * push-less reminder the ux-gate asked for (D-39). */
  badge?: number;
  /** Сколько всего в разделе — тихим числом рядом с названием, а не пилюлей: бейдж значит «новое,
   * посмотри», а это просто размер (гардероб «Образы 6 · Вещи 23», D-170). */
  count?: number;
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
        const badge = opt.badge && opt.badge > 0 ? opt.badge : null;
        const count = opt.count != null && opt.count > 0 ? opt.count : null;
        return (
          <Pressable
            key={opt.key}
            onPress={() => onChange(opt.key)}
            style={[styles.seg, active ? styles.segActive : null]}
            accessibilityRole="tab"
            accessibilityState={{ selected: active }}
            accessibilityLabel={
              badge
                ? `${opt.label}, ${badge} новых`
                : count
                  ? `${opt.label}, ${count}`
                  : opt.label
            }
          >
            <Text numberOfLines={1} style={[styles.label, active ? styles.labelActive : null]}>
              {opt.label}
              {count ? <Text style={styles.count}>{`  ${count}`}</Text> : null}
            </Text>
            {badge ? (
              <View style={styles.badge}>
                <Text style={styles.badgeText}>{badge > 9 ? '9+' : badge}</Text>
              </View>
            ) : null}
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
  seg: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingVertical: 9,
    // B-47: inset the label inside each cell so a long inactive tab («Пропущенные») doesn't hug
    // the track's rounded edge — evens the perceived side padding vs the framed active pill.
    paddingHorizontal: 6,
    borderRadius: radius.sm,
  },
  segActive: { backgroundColor: color.surface },
  label: { fontFamily: font.medium, fontSize: 14, color: color.muted },
  labelActive: { fontFamily: font.semibold, color: color.ink },
  count: { fontFamily: font.medium, color: color.muted, fontVariant: ['tabular-nums'] },
  badge: {
    minWidth: 18,
    height: 18,
    borderRadius: 9,
    paddingHorizontal: 5,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgeText: { fontFamily: font.bold, fontSize: 11, color: color.onAccent },
});
