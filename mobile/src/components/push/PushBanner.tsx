import { Ionicons } from '@expo/vector-icons';
import { useCallback, useEffect, useState } from 'react';
import { AppState, Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import { decidePushBanner, pushBannerCopy } from '../../lib/pushBanner';
import { pushNativeAvailable } from '../../lib/pushNative';
import { demandPushPrimer } from '../../lib/pushPrimer';
import { getPushPermission, type PushPermission } from '../../lib/registerForPush';
import { track } from '../../lib/telemetry';
import { useAuth } from '../../store/auth';
import { usePushPrimer } from '../../store/push';
import { color, font, radius, space } from '../../theme';

/**
 * «Уведомления не работают» — плашка над лентой (D-129, owner 31.08.2026).
 *
 * Правила показа и тексты живут в `lib/pushBanner.ts` (чистые функции под тестом), здесь только
 * чтение состояния и отрисовка. Почему плашка, а не переключатель в профиле, и почему у неё нет
 * крестика — в шапке того же файла.
 *
 * ЧТО ЗДЕСЬ ВАЖНО НЕ СЛОМАТЬ.
 *
 * 1. **Разрешение перечитывается, а не запоминается.** Человек уходит в системные настройки и
 *    возвращается — плашка обязана исчезнуть сама. Отсюда три триггера: монтирование, каждый
 *    переход в форграунд и закрытие шторки праймера. Кэш на сессию давал бы ровно то ощущение
 *    «до сих пор пристаёт, хотя я уже включила», ради которого ux-гейт отдельно предупреждал.
 * 2. **Плашка пассивна.** Она ничего не открывает сама. Шторка выходит только по тапу — иначе
 *    честный постоянный сигнал превращается в назойливость, а выключателя, которым от неё можно
 *    было бы избавиться, по решению владельца нет.
 * 3. **Кант НЕ зелёный.** Зелёный в системе — строго «отдаю»/обновление (`UpdateBanner`
 *    сознательно взял `giveTint`). Два зелёных канта в одном слоте слипаются в один блок «что-то
 *    от системы», и вторую плашку глаз пропускает как дубль. Отличают колокольчик и нейтральный
 *    кант, а геометрия остаётся общей: это одна семья системных сообщений, а не два языка.
 */
export function PushBanner({
  onVisibleChange,
}: {
  /** Плашка появилась или ушла. Лента Shop держит разовую подсказку переключателя, пока плашка
   * видна: обе живут в одной полосе под шапкой, и подсказка ложилась прямо на неё (D-169). */
  onVisibleChange?: (visible: boolean) => void;
} = {}): React.JSX.Element | null {
  const signedIn = useAuth((s) => s.signedIn);
  // Открытая шторка праймера — заодно и сигнал «перечитай разрешение, когда закроется».
  const pending = usePushPrimer((s) => s.pending);
  const [permission, setPermission] = useState<PushPermission | null>(null);

  useEffect(() => {
    if (!pushNativeAvailable) return;
    let alive = true;
    const read = () => {
      void getPushPermission().then((p) => {
        if (alive) setPermission(p);
      });
    };
    read();
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') read();
    });
    return () => {
      alive = false;
      sub.remove();
    };
    // `pending` в зависимостях намеренно: шторка закрылась — разрешение могло измениться прямо
    // сейчас, и ждать следующего фореграунда, чтобы это заметить, значит оставить плашку висеть
    // над человеком, который её уже отработал.
  }, [pending]);

  const action =
    permission === null
      ? null
      : decidePushBanner({ supported: pushNativeAvailable, signedIn, permission });

  const onPress = useCallback(() => {
    if (!action) return;
    track('client:tap', { target: 'push_banner' });
    if (action === 'settings') {
      // Повторно поднять системный диалог нельзя: iOS показывает его ровно один раз за жизнь
      // установки, Android 13 перестаёт после двух отказов. Единственный оставшийся путь.
      void Linking.openSettings().catch(() => undefined);
      return;
    }
    // Роль «беру»: плашка живёт на ленте, а лента — сторона получателя. Отдающую свой текст
    // догонит в момент публикации (`first_item`), там роль известна точно.
    void demandPushPrimer('taker');
  }, [action]);

  const visible = action != null;
  useEffect(() => {
    onVisibleChange?.(visible);
  }, [visible, onVisibleChange]);

  if (!action) return null;
  const copy = pushBannerCopy(action);

  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.wrap, pressed && styles.wrapPressed]}
      accessibilityRole="button"
      accessibilityLabel={`${copy.title}. ${copy.body}`}
      accessibilityHint={
        action === 'settings'
          ? 'Откроет настройки уведомлений в системе'
          : 'Откроет включение уведомлений'
      }
    >
      <View style={styles.icon}>
        <Ionicons
          name={action === 'settings' ? 'notifications-off-outline' : 'notifications-outline'}
          size={18}
          color={color.ink}
        />
      </View>
      <View style={styles.body}>
        <Text style={styles.title}>{copy.title}</Text>
        {/* Две строки, хотя обе фразы рассчитаны на одну: страховка на узкий экран и на крупный
            системный шрифт. Обрезанное многоточием следствие («…придут поз…») читается хуже, чем
            перенос. */}
        <Text style={styles.text} numberOfLines={2}>
          {copy.body}
        </Text>
      </View>
      {/* Кнопка НАРИСОВАНА, но не нажимается отдельно: тапается вся плашка. Так тап-таргет — вся
          строка (48pt+), а не пилюля в 30pt, и человек не промахивается мимо единственного выхода
          из состояния. Отдельный Pressable внутри дал бы два разных исхода у одного жеста. */}
      <View style={styles.cta} pointerEvents="none">
        <Text style={styles.ctaText}>{copy.cta}</Text>
      </View>
    </Pressable>
  );
}

// Геометрия — ровно `UpdateBanner`: один слот, одна семья системных сообщений над лентой.
// Расходятся только кант и иконка (см. п.3 в шапке).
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
    borderWidth: 1.5,
    borderColor: color.surfaceSunk,
  },
  wrapPressed: { backgroundColor: color.surfaceSunk },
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
  ctaText: { fontFamily: font.semibold, fontSize: 13, color: color.white },
});
