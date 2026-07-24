import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, space, type as textStyle } from '../../theme';

interface Props {
  title?: string;
  /** Leading back affordance (drawn ‹). Pass on pushed screens, e.g. «Мои вещи». */
  onBack?: () => void;
  /** Trailing close affordance (drawn ✕). Pass on modally-presented screens, e.g. «Отдать». */
  onClose?: () => void;
  /** Trailing control in the title row (no onBack/onClose), e.g. the feed filter trigger (D-42). */
  headerRight?: ReactNode;
  /** Small node rendered right AFTER the title text (e.g. the SWAP Kids chip on the feed). */
  titleAccessory?: ReactNode;
  /** Full-bleed layer UNDER header + content (e.g. the Kids-mode backdrop image). */
  background?: ReactNode;
  children: ReactNode;
}

export function Screen({
  title,
  onBack,
  onClose,
  headerRight,
  titleAccessory,
  background,
  children,
}: Props) {
  const insets = useSafeAreaInsets();
  const hasNav = onBack != null || onClose != null;
  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      {background}
      {hasNav ? (
        <View style={styles.header}>
          {onBack != null ? (
            <Pressable
              onPress={onBack}
              hitSlop={12}
              style={styles.navBtn}
              accessibilityRole="button"
              accessibilityLabel="Назад"
            >
              <View style={styles.back} />
            </Pressable>
          ) : null}
          {title != null ? (
            <Text style={[styles.title, styles.titleInRow]} numberOfLines={1}>
              {title}
            </Text>
          ) : (
            <View style={styles.titleFill} />
          )}
          {onClose != null ? (
            <Pressable
              onPress={onClose}
              hitSlop={12}
              style={styles.navBtn}
              accessibilityRole="button"
              accessibilityLabel="Закрыть"
            >
              <View style={[styles.closeBar, styles.closeA]} />
              <View style={[styles.closeBar, styles.closeB]} />
            </Pressable>
          ) : (
            headerRight ?? null
          )}
        </View>
      ) : title != null ? (
        headerRight != null ? (
          <View style={styles.titleRow}>
            <View style={styles.titleCluster}>
              <Text style={[styles.title, styles.titleHug]} numberOfLines={1}>
                {title}
              </Text>
              {titleAccessory}
            </View>
            {headerRight}
          </View>
        ) : (
          <Text style={styles.title}>{title}</Text>
        )
      ) : null}
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  title: {
    ...textStyle.screen,
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
    paddingBottom: space.md,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
    paddingBottom: space.md,
    gap: 8,
  },
  // Title + a trailing control (e.g. the feed filter trigger). The gutter comes from the row.
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
    paddingBottom: space.md,
    gap: 12,
  },
  // The gutter comes from `header`, so the title drops its own padding inside the row.
  titleInRow: { flex: 1, paddingHorizontal: 0, paddingTop: 0, paddingBottom: 0 },
  // Title hugs its text so a titleAccessory (chip) can sit right next to it; the cluster flexes.
  titleHug: { paddingHorizontal: 0, paddingTop: 0, paddingBottom: 0, flexShrink: 1 },
  titleCluster: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 10 },
  titleFill: { flex: 1 },
  navBtn: { width: 32, height: 32, alignItems: 'center', justifyContent: 'center' },
  // ‹ — bottom+left borders on a square rotated 45° point the corner left.
  back: {
    width: 10,
    height: 10,
    borderBottomWidth: 2.5,
    borderLeftWidth: 2.5,
    borderColor: color.ink,
    transform: [{ rotate: '45deg' }],
    marginLeft: 3,
  },
  closeBar: { position: 'absolute', width: 18, height: 2.5, borderRadius: 2, backgroundColor: color.ink },
  closeA: { transform: [{ rotate: '45deg' }] },
  closeB: { transform: [{ rotate: '-45deg' }] },
});
