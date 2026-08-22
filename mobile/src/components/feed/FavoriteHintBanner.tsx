import { Ionicons } from '@expo/vector-icons';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Animated, Pressable, StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useConnectivity } from '../../store/connectivity';
import { color, font, radius, shadow, space, z } from '../../theme';
import { OFFLINE_CHIP_H } from '../ui/OfflineChip';

/**
 * Обучающий баннер «сердечко ≠ заявка» (gates 2026-08-12). Показывается один раз в жизни —
 * после первого УСПЕШНОГО свайпа вправо (server-флаг favorite_hint_seen, store/profile):
 * воронка избранное→заявка проваливалась (39 сердечек → 1 заявка), люди считали свайп заявкой
 * и ждали. UX-гейт завернул блокирующий тур: этот баннер неблокирующий — плавает над декой,
 * свайпать можно дальше; уходит сам через 8с, по крестику или по CTA (переход в «Избранное»).
 *
 * НЕ AppToast (тот — однострочный транзиент) и НЕ layout-слот EventBanner (вставка в поток
 * посреди сессии дёргала бы деку) — floating-карточка в верхней полосе контента ленты.
 */
export function FavoriteHintBanner({
  visible,
  onClose,
  onOpenFavorites,
}: {
  visible: boolean;
  onClose: () => void;
  onOpenFavorites: () => void;
}) {
  const insets = useSafeAreaInsets();
  const [anim] = useState(() => new Animated.Value(0));
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // onClose снимает visible у родителя; уходим анимированно, а не выдёргиваем кадр.
  const hide = useCallback(
    (after?: () => void) => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
      Animated.timing(anim, { toValue: 0, duration: 160, useNativeDriver: true }).start(() => {
        onClose();
        after?.();
      });
    },
    [anim, onClose],
  );

  useEffect(() => {
    if (!visible) return;
    Animated.timing(anim, { toValue: 1, duration: 220, useNativeDriver: true }).start();
    // 8с: два предложения + решение тапнуть. Дольше — плашка начинает спорить с декой.
    timer.current = setTimeout(() => hide(), 8000);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [visible, anim, hide]);

  // Верхняя полоса общая: пока висит чип «Нет связи», подсказка уезжает под него.
  const chipShown = useConnectivity((c) => c.offline || c.recovered);

  if (!visible) return null;

  // От ВЕРХНЕЙ границы экрана + небольшой отступ, поверх шапки — та же полоса, что у AppToast
  // (owner 2026-08-12, после двух промахов: absolute в RN игнорирует padding родителя, так что
  // отсчёт — insets.top от физического верха, НЕ top:4 «под статус-бар» и НЕ якорь в потоке).
  return (
    <Animated.View
      style={[
        styles.wrap,
        {
          top: insets.top + 8 + (chipShown ? OFFLINE_CHIP_H + space.sm : 0),
          opacity: anim,
          transform: [
            { translateY: anim.interpolate({ inputRange: [0, 1], outputRange: [-12, 0] }) },
          ],
        },
      ]}
    >
      <Pressable
        style={styles.card}
        onPress={() => hide(onOpenFavorites)}
        accessibilityRole="button"
        accessibilityLabel="Вещь в избранном, но это ещё не заявка. Открыть избранное."
      >
        <Ionicons name="heart" size={20} color={color.accentDeep} style={styles.icon} />
        <Text style={styles.text}>
          <Text style={styles.title}>В избранном, но пока не твоя.{'\n'}</Text>
          Вещь бронирует только заявка: нажми на неё в избранном и потом «Хочу забрать».
          {'\n'}
          <Text style={styles.cta}>Открыть избранное</Text>
        </Text>
        <Pressable
          onPress={() => hide()}
          hitSlop={10}
          style={styles.close}
          accessibilityRole="button"
          accessibilityLabel="Скрыть подсказку"
        >
          <Ionicons name="close" size={16} color={color.muted} />
        </Pressable>
      </Pressable>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    position: 'absolute',
    left: space.gutter,
    right: space.gutter,
    zIndex: z.hint, // над шапкой и декой, ниже статуса связи и тоста (см. шкалу `z` в theme)
  },
  card: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space.sm,
    paddingVertical: 12,
    paddingLeft: 14,
    paddingRight: 10,
    borderRadius: radius.lg,
    backgroundColor: color.surface,
    borderWidth: 1.5,
    borderColor: color.accentTint, // rose-кант: приглашение стороны «беру», не тревога
    ...shadow.float,
  },
  icon: { marginTop: 1 },
  text: { flex: 1, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  title: { fontFamily: font.semibold, fontSize: 14, lineHeight: 20, color: color.ink },
  cta: { fontFamily: font.semibold, fontSize: 13, lineHeight: 22, color: color.accentDeep },
  close: { padding: 4, marginTop: -2 },
});
