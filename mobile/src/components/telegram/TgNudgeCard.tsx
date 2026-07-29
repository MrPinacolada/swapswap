import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { color, font, radius, shadow, space } from '../../theme';
import { Button } from '../ui/Button';

/**
 * D-55 PR-M1 (owner-размещение): карточка-нудж бота, встающая ПОВЕРХ деки после каждого
 * 5-го свайпа, пока бот не подключён. Копия — про уведомления и бонус, никогда про оплату
 * (одинаковая для всех сборок, iOS-safe by design). «Позже» — обычная кнопка: карточка не
 * элемент ленты, свайпать её не нужно (и она не съедает жест деки).
 */
export function TgNudgeCard({
  onConnect,
  onLater,
}: {
  onConnect: () => void;
  onLater: () => void;
}) {
  return (
    <View style={styles.root} accessibilityViewIsModal>
      <View style={styles.card}>
        <View style={styles.iconWrap}>
          <Ionicons name="paper-plane" size={30} color={color.accentDeep} />
        </View>
        <Text style={styles.title}>Не пропусти свою вещь</Text>
        <Text style={styles.body}>
          Подключи Telegram — сообщим, когда тебя выберут или ответят в сделке. И сразу
          подарим +5 примерок.
        </Text>
        <Button label="Подключить Telegram" onPress={onConnect} style={styles.cta} />
        <Pressable
          onPress={onLater}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel="Позже"
          style={styles.later}
        >
          <Text style={styles.laterText}>Позже</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 10,
  },
  card: {
    alignSelf: 'stretch',
    borderRadius: radius.lg,
    backgroundColor: color.surface,
    paddingHorizontal: space.gutter,
    paddingVertical: 28,
    alignItems: 'center',
    gap: 10,
    ...shadow.card,
  },
  iconWrap: {
    width: 64,
    height: 64,
    borderRadius: 32,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 4,
  },
  title: {
    fontFamily: font.display,
    fontSize: 21,
    letterSpacing: -0.5,
    color: color.ink,
    textAlign: 'center',
  },
  body: {
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 20,
    color: color.muted,
    textAlign: 'center',
    maxWidth: 280,
  },
  cta: { alignSelf: 'stretch', marginTop: 8 },
  later: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  laterText: { fontFamily: font.medium, fontSize: 14, color: color.muted },
});
