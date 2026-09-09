import { Ionicons } from '@expo/vector-icons';
import { useEffect, useState } from 'react';
import { Animated, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useConnectivity } from '../../store/connectivity';
import { useToast } from '../../store/toast';
import { OFFLINE_CHIP_H } from './OfflineChip';
import { color, font, radius, shadow, space, z } from '../../theme';

/** Single transient toast, mounted once at the tabs root. 'default' = error/confirmation (tap or
 * auto-dismiss). B-35 'action' variant = a distinct brand-rose nudge with a chevron; tapping runs
 * the stored `onPress` (navigate to «Сделки») instead of just dismissing, so the trained
 * tap-to-dismiss reflex doesn't swallow the one toast we want acted on. */
export function AppToast({ chipAware = true }: { chipAware?: boolean }) {
  const insets = useSafeAreaInsets();
  const message = useToast((s) => s.message);
  const tkey = useToast((s) => s.key);
  const variant = useToast((s) => s.variant);
  const onPress = useToast((s) => s.onPress);
  const durationMs = useToast((s) => s.durationMs);
  const clear = useToast((s) => s.clear);
  // Верхняя полоса — общая на троих (статус связи / тост / обучающая подсказка). Пока чип
  // «Нет связи» стоит, тост уезжает под него: иначе они физически накладываются, и переживает
  // наложение тот, у кого zIndex больше, — то есть сообщение съедает статус.
  // `chipAware={false}` — для экземпляров внутри нативных Modal-окон (B-74): OfflineChip там
  // не рисуется, и сдвиг «под чип» превращался в скачок тоста на ровном месте, когда
  // connectivity дёргался от неудачных запросов.
  const chipShown = useConnectivity((c) => c.offline || c.recovered) && chipAware;
  const [anim] = useState(() => new Animated.Value(0));

  // 'undo' ведёт себя как 'action' (тап зовёт `onPress`), отличается только материалом: графит и
  // стрелка отмены вместо розы и шеврона.
  const isUndo = variant === 'undo' && onPress != null;
  const isAction = (variant === 'action' && onPress != null) || isUndo;

  useEffect(() => {
    if (message == null) return;
    anim.setValue(0);
    Animated.timing(anim, { toValue: 1, duration: 200, useNativeDriver: true }).start();
    // Action toasts linger a touch longer so there's a beat to tap; the badge persists regardless.
    // `durationMs` перебивает дефолт там, где за окном стоит невозвратное решение (Undo-тосты).
    const t = setTimeout(() => clear(), durationMs ?? (isAction ? 4500 : 3200));
    return () => clearTimeout(t);
  }, [message, tkey, isAction, durationMs, clear, anim]);

  if (message == null) return null;

  const handlePress = () => {
    if (isAction) onPress?.();
    clear();
  };

  return (
    <Animated.View
      pointerEvents="box-none"
      style={[
        styles.wrap,
        {
          top: insets.top + 8 + (chipShown ? OFFLINE_CHIP_H + space.sm : 0),
          opacity: anim,
          transform: [{ translateY: anim.interpolate({ inputRange: [0, 1], outputRange: [-12, 0] }) }],
        },
      ]}
    >
      <Pressable
        style={[styles.toast, isAction && !isUndo && styles.toastAction]}
        onPress={handlePress}
      >
        {isAction ? (
          <View style={styles.actionRow}>
            <Text style={styles.text} numberOfLines={2}>
              {message}
            </Text>
            <Ionicons name={isUndo ? 'arrow-undo' : 'chevron-forward'} size={18} color={color.white} />
          </View>
        ) : (
          <Text style={styles.text}>{message}</Text>
        )}
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: 'absolute', left: space.gutter, right: space.gutter, alignItems: 'center', zIndex: z.toast },
  toast: {
    backgroundColor: color.ink,
    borderRadius: radius.lg,
    paddingVertical: 12,
    paddingHorizontal: 18,
    maxWidth: 460,
    ...shadow.float,
  },
  // B-35: brand-rose so the actionable request nudge reads distinctly from neutral ink toasts.
  toastAction: { backgroundColor: color.primaryDeep, paddingRight: 14 },
  actionRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  text: { color: color.white, fontFamily: font.medium, fontSize: 14, textAlign: 'center', flexShrink: 1 },
});
