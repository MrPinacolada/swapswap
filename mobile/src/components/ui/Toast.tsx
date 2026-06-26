import { useEffect, useState } from 'react';
import { Animated, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useNotifications } from '../../store/notifications';
import { color, font, radius, shadow } from '../../theme';

/** Transient top banner for `interest:created` (giver side). Slides in, auto-dismisses. */
export function InterestToast() {
  const toast = useNotifications((s) => s.toast);
  const clear = useNotifications((s) => s.clearToast);
  const insets = useSafeAreaInsets();
  const [anim] = useState(() => new Animated.Value(0));

  useEffect(() => {
    if (!toast) return;
    Animated.spring(anim, { toValue: 1, friction: 8, useNativeDriver: true }).start();
    const t = setTimeout(() => {
      Animated.timing(anim, { toValue: 0, duration: 220, useNativeDriver: true }).start(() => clear());
    }, 3500);
    return () => clearTimeout(t);
  }, [toast, anim, clear]);

  if (!toast) return null;
  const label = toast.count > 1 ? `Твою вещь хотят ${toast.count}` : 'Кто-то хочет твою вещь';
  return (
    <Animated.View
      pointerEvents="box-none"
      style={[
        styles.wrap,
        {
          top: insets.top + 8,
          opacity: anim,
          transform: [{ translateY: anim.interpolate({ inputRange: [0, 1], outputRange: [-80, 0] }) }],
        },
      ]}
    >
      <Pressable style={styles.toast} onPress={clear} accessibilityLabel={label}>
        <View style={styles.dot} />
        <Text style={styles.text} numberOfLines={1}>
          {label}
        </Text>
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: 'absolute', left: 16, right: 16, alignItems: 'center', zIndex: 100 },
  toast: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    backgroundColor: color.surface,
    borderRadius: radius.pill,
    paddingVertical: 12,
    paddingHorizontal: 18,
    ...shadow.float,
  },
  dot: { width: 9, height: 9, borderRadius: 5, backgroundColor: color.accent },
  text: { color: color.ink, fontFamily: font.semibold, fontSize: 15 },
});
