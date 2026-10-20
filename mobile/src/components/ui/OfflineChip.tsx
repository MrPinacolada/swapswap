import { Ionicons } from '@expo/vector-icons';
import { useEffect, useState } from 'react';
import { AccessibilityInfo, Animated, Easing, StyleSheet, Text, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useConnectivity } from '../../store/connectivity';
import { color, dur, easeOut, font, radius, shadow, space, z } from '../../theme';

/** Высота чипа. Её же занимают у себя тост и подсказка, чтобы не наложиться. */
export const OFFLINE_CHIP_H = 34;

/**
 * «Нет связи» — фоновый СТАТУС, а не сообщение (owner-фидбэк 2026-08-22: «юзеры не понимают,
 * почему профиль пустой и типа грузится при плохом инете»).
 *
 * Три решения, каждое против соблазна сделать иначе:
 *
 * 1. Чип ОБНИМАЕТ контент (`alignSelf` через центрирование обёртки), а не тянется от края до
 *    края. Растянутая полоса — грамматика тоста и обучающей подсказки, наших соседей по верхней
 *    полосе; повтори её здесь, и человек прочитает статус как третий тост и будет ждать, когда
 *    он сам исчезнет.
 * 2. Чип НЕ ТАПАЕТСЯ. Глобальное «Повторить» бессмысленно: что перезагружать — ленту, баланс,
 *    чат? Повтор принадлежит экрану, который знает, что он грузил (эталон — WardrobeScreen с
 *    его честной ошибкой). Кнопка здесь только делала бы вид, что чинит.
 * 3. Цвет приглушённый, НЕ `danger`. Красный сказал бы «приложение сломалось», а сломалось
 *    окружение. Роза и зелёный заняты единственным законом бренда (беру / отдаю).
 *
 * Хаптики нет намеренно: по грамматике `lib/haptics` все пять глаголов отвечают на ДЕЙСТВИЕ
 * человека. Потеря связи действием не является, и телефон, дёрнувшийся сам по себе, пугает.
 */
export function OfflineChip() {
  const insets = useSafeAreaInsets();
  const reduceMotion = useReducedMotion();
  const offline = useConnectivity((s) => s.offline);
  const recovered = useConnectivity((s) => s.recovered);
  const muted = useConnectivity((s) => s.chipMuted);
  const visible = (offline && !muted) || recovered;
  // `useState`, а не `useRef` — так же, как в AppToast: значение читается прямо в разметке,
  // и ref там линтер справедливо запрещает.
  const [anim] = useState(() => new Animated.Value(0));

  useEffect(() => {
    const run = Animated.timing(anim, {
      toValue: visible ? 1 : 0,
      duration: reduceMotion ? dur.d1 : dur.d2,
      easing: Easing.bezier(...easeOut),
      useNativeDriver: true,
    });
    run.start();
    return () => run.stop();
  }, [visible, reduceMotion, anim]);

  // Без этого человек со скринридером не узнает, ПОЧЕМУ экран пустой: он слышит бесконечный
  // «загружается» и не получает ни одного сигнала, что дело в связи.
  useEffect(() => {
    if (offline) AccessibilityInfo.announceForAccessibility('Нет связи');
    else if (recovered) AccessibilityInfo.announceForAccessibility('Связь вернулась');
  }, [offline, recovered]);

  // Компонент смонтирован всегда: снимать его по флагу пришлось бы состоянием из эффекта, а
  // уход тогда обрывается на середине — «Связь вернулась» никто не успевает прочитать. Пустой
  // absolute-слой с opacity 0 и pointerEvents none не стоит ничего.
  return (
    <Animated.View
      pointerEvents="none"
      accessibilityLiveRegion="polite"
      style={[
        styles.wrap,
        {
          top: insets.top + space.sm,
          opacity: anim,
          transform: reduceMotion
            ? []
            : [{ translateY: anim.interpolate({ inputRange: [0, 1], outputRange: [-10, 0] }) }],
        },
      ]}
    >
      <View style={styles.chip}>
        <Ionicons
          name={offline ? 'cloud-offline-outline' : 'checkmark-circle-outline'}
          size={15}
          color={color.muted}
        />
        <Text style={styles.text}>{offline ? 'Нет связи' : 'Связь вернулась'}</Text>
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: 'absolute', left: 0, right: 0, alignItems: 'center', zIndex: z.connectivity },
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    height: OFFLINE_CHIP_H,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
    ...shadow.card,
  },
  text: { fontFamily: font.semibold, fontSize: 13, color: color.ink },
});
