import { Ionicons } from '@expo/vector-icons';
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { checkAppUpdate, openStore } from '../../lib/appUpdate';
import { color, font, radius, space } from '../../theme';

/**
 * «Вышла новая версия» — обе платформы, кнопка ведёт в магазин (owner 2026-07-30 → 2026-08-31).
 *
 * Тон осознанно тихий: это не авария и не блокер — приложение продолжает работать, просто
 * перестанет получать обновления по воздуху. Поэтому плашка, а не модалка: она не крадёт
 * первый экран и не требует реакции немедленно.
 *
 * ⚠️ ЗАКРЫТЬ ЕЁ НЕЛЬЗЯ (owner 2026-08-31), и это не недосмотр. Крестик тут был вреден: отложенное
 * обновление означает установку, отрезанную от OTA НАВСЕГДА — то есть человек одним касанием
 * убирал единственный сигнал о том, что его приложение больше не чинится. Плашка висит, пока
 * версия действительно старая; поставил новую — исчезла сама. Выключатель есть, но серверный:
 * пустой `APP_UPDATE_<PLATFORM>_VERSION` гасит её у всех разом.
 *
 * iOS теперь тоже показывает её: магазин про обновление знает, но человек об этом узнаёт, только
 * когда сам откроет App Store, а автообновление часто выключено или ограничено Wi-Fi.
 *
 * Текст («Данные и баллы сохранятся») остаётся верным и для магазина: обновление поверх
 * установки ничего не стирает.
 */
export function UpdateBanner(): React.JSX.Element | null {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    void checkAppUpdate().then((upd) => {
      if (alive && upd) setUrl(upd.url);
    });
    return () => {
      alive = false;
    };
  }, []);

  if (!url) return null;

  return (
    <View style={styles.wrap} accessibilityRole="alert">
      <View style={styles.icon}>
        <Ionicons name="arrow-down-circle-outline" size={18} color={color.giveDeep} />
      </View>
      <View style={styles.body}>
        <Text style={styles.title}>Вышла новая версия</Text>
        {/* Одна строка (owner 2026-08-31): длинный текст рвался на три и налезал на кнопку.
            Оставлено то единственное, что снимает страх ставить APK поверх — про сохранность. */}
        <Text style={styles.text} numberOfLines={1}>
          Данные и баллы сохранятся
        </Text>
      </View>
      <Pressable
        onPress={() => void openStore(url)}
        style={({ pressed }) => [styles.cta, pressed && styles.ctaPressed]}
        accessibilityRole="button"
        accessibilityLabel="Обновить приложение"
      >
        <Text style={styles.ctaText}>Обновить</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
    marginHorizontal: space.gutter,
    marginBottom: space.sm,
    paddingVertical: 10,
    paddingLeft: 12,
    paddingRight: 12,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    // Зелёный кант — семантика «обновление/вторая жизнь», а не тревога (красный тут врал бы).
    borderWidth: 1.5,
    borderColor: color.giveTint,
  },
  icon: { width: 26, alignItems: 'center' },
  body: { flex: 1, minWidth: 0 },
  title: { fontFamily: font.semibold, fontSize: 14, lineHeight: 18, color: color.ink },
  text: { fontFamily: font.regular, fontSize: 12, lineHeight: 16, color: color.muted },
  cta: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: radius.btn,
    backgroundColor: color.btnBg,
  },
  ctaPressed: { backgroundColor: color.btnBgHover },
  ctaText: { fontFamily: font.semibold, fontSize: 13, color: color.white },
});
