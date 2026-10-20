import { Ionicons } from '@expo/vector-icons';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';
import { Animated, AppState, Pressable, StyleSheet, Text, View } from 'react-native';

import { EVENT_WORDS, formatEventShort } from '../../lib/eventTime';
import type { RootStackParamList } from '../../navigation/types';
import { useEvents } from '../../store/events';
import { color, font, radius, space } from '../../theme';

/**
 * Feed-only announcement banner (D-49, ux-gate). A slim single-line row in the Feed's own layout
 * slot — NOT a floating card, and never in AppToast's top band (toast is transient/ink; this is
 * persistent/rose, they must not overlap). Tap → the detail screen.
 *
 * Self-syncing: mounting on Feed and returning to the foreground refetch /active AND (this is the
 * ONLY path that does) queue any unseen event for the first-time full-screen overlay — so the
 * takeover appears on Feed mount / foreground, never mid-gesture or over another flow (ux-gate).
 */
export function EventBanner() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const refresh = useEvents((s) => s.refresh);
  const event = useEvents((s) => s.active[0] ?? null);
  const [fade] = useState(() => new Animated.Value(0));

  useEffect(() => {
    void refresh(true); // Feed mount → refetch + enqueue first-time overlay
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active') void refresh(true);
    });
    return () => sub.remove();
  }, [refresh]);

  useEffect(() => {
    Animated.timing(fade, {
      toValue: event ? 1 : 0,
      duration: 220,
      useNativeDriver: true,
    }).start();
  }, [event, fade]);

  if (event == null) return null;

  return (
    <Animated.View style={{ opacity: fade }}>
      <Pressable
        style={styles.row}
        onPress={() => nav.navigate('EventDetail', { eventId: event.id })}
        accessibilityRole="button"
        accessibilityLabel={`${EVENT_WORDS.label}: ${event.title}. Открыть детали.`}
      >
        <View style={styles.icon}>
          <Ionicons name="calendar-outline" size={16} color={color.accentDeep} />
        </View>
        <Text style={styles.text} numberOfLines={1}>
          {event.title} · {formatEventShort(event.starts_at)}
        </Text>
        <Ionicons name="chevron-forward" size={18} color={color.accentDeep} />
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    marginHorizontal: space.gutter,
    marginBottom: space.sm,
    paddingVertical: 10,
    paddingHorizontal: 12,
    borderRadius: radius.md,
    backgroundColor: color.accentTint, // soft rose — reads as an invitation, distinct from ink toasts
  },
  icon: { width: 24, height: 24, alignItems: 'center', justifyContent: 'center' },
  text: { flex: 1, fontFamily: font.semibold, fontSize: 14, color: color.accentDeep },
});
