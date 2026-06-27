import { useEffect, useState } from 'react';
import { Animated, Pressable, StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useToast } from '../../store/toast';
import { color, font, radius, shadow, space } from '../../theme';

/** Single transient error/confirmation toast (network, rate-limit, claim races). Mounted
 * once at the tabs root; reads the toast store. Tap or auto-dismiss after ~3s. */
export function AppToast() {
  const insets = useSafeAreaInsets();
  const message = useToast((s) => s.message);
  const tkey = useToast((s) => s.key);
  const clear = useToast((s) => s.clear);
  const [anim] = useState(() => new Animated.Value(0));

  useEffect(() => {
    if (message == null) return;
    anim.setValue(0);
    Animated.timing(anim, { toValue: 1, duration: 200, useNativeDriver: true }).start();
    const t = setTimeout(() => clear(), 3200);
    return () => clearTimeout(t);
  }, [message, tkey, clear, anim]);

  if (message == null) return null;
  return (
    <Animated.View
      pointerEvents="box-none"
      style={[
        styles.wrap,
        {
          top: insets.top + 8,
          opacity: anim,
          transform: [{ translateY: anim.interpolate({ inputRange: [0, 1], outputRange: [-12, 0] }) }],
        },
      ]}
    >
      <Pressable style={styles.toast} onPress={clear}>
        <Text style={styles.text}>{message}</Text>
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: 'absolute', left: space.gutter, right: space.gutter, alignItems: 'center', zIndex: 50 },
  toast: {
    backgroundColor: color.ink,
    borderRadius: radius.lg,
    paddingVertical: 12,
    paddingHorizontal: 18,
    maxWidth: 460,
    ...shadow.float,
  },
  text: { color: color.white, fontFamily: font.medium, fontSize: 14, textAlign: 'center' },
});
