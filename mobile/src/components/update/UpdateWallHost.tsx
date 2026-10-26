import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Updates from 'expo-updates';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, AppState, Image, Modal, StyleSheet, Text, View } from 'react-native';
import { initialWindowMetrics } from 'react-native-safe-area-context';

import {
  WALL_KEY,
  checkUpdateWall,
  openStore,
  wallFromStored,
  wallStoreUrl,
} from '../../lib/appUpdate';
import { isOpening } from '../../lib/otaReload';
import { track } from '../../lib/telemetry';
import { color, font, space, type } from '../../theme';
import { Button } from '../ui/Button';

const MARK = require('../../../assets/splash-icon.png');

export const WALL_TITLE = 'Вышла SWAP 2.0';
export const WALL_BODY = 'Обнови приложение, чтобы продолжить.';

/**
 * Стена обновления (SWAP 2.0, волна 0, §1.3; владелец 19.10: «всех, кто до 2-й версии, насильно
 * отправить в 2.0»). JS версии 2.0 до старых сборок не доедет (`runtimeVersion = appVersion`),
 * поэтому этот хост уезжает OTA на старые линии ЗАРАНЕЕ и молчит, пока сервер отдаёт пустое
 * `min_supported`. В день релиза владелец ставит `APP_UPDATE_MIN_SUPPORTED=2.0.0`.
 *
 * Закрыть нельзя: линия Даром на сервере к этому моменту закрыта, и старое приложение без неё
 * не работает. Кнопка ведёт только в магазин своей платформы.
 *
 * Когда проверяем. Холодный старт и возвращение после долгого отсутствия (то же правило
 * «открытия», что у жёсткого OTA, `isOpening`). Решение хранится в AsyncStorage: без сети стена
 * стоит по последнему ответу сервера, а снимается только ответом «стены нет».
 *
 * Стоит НИЖЕ всех прочих хостов в `App.tsx`, после `OtaReloadHost`: его нативная модалка обязана
 * лечь поверх всего, включая экран применения OTA.
 */
export function UpdateWallHost() {
  const [wall, setWall] = useState<string | null>(null);
  const awaySince = useRef<number | null>(null);
  // Отступы экрана — снимком при запуске, а не хуком: стена смонтирована вне `SafeAreaProvider`
  // (вне ErrorBoundary), а без провайдера хук бросает.
  const insets = initialWindowMetrics?.insets ?? { top: 0, bottom: 0, left: 0, right: 0 };

  const refresh = useCallback(async () => {
    const next = await checkUpdateWall();
    if (next === undefined) return; // сеть не ответила — держим то, что знали
    try {
      if (next) await AsyncStorage.setItem(WALL_KEY, next);
      else await AsyncStorage.removeItem(WALL_KEY);
    } catch {
      // Память не записалась — стена всё равно отразит ответ сервера в этом запуске.
    }
    setWall(next);
  }, []);

  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const stored = await AsyncStorage.getItem(WALL_KEY);
        if (alive && wallFromStored(Updates.runtimeVersion, stored)) setWall(stored);
      } catch {
        // Нет памяти — решит сервер.
      }
      if (alive) await refresh();
    })();
    const sub = AppState.addEventListener('change', (state) => {
      if (state !== 'active') {
        awaySince.current ??= Date.now();
        return;
      }
      const away = awaySince.current == null ? 0 : Date.now() - awaySince.current;
      awaySince.current = null;
      if (isOpening('warm', away)) void refresh();
    });
    return () => {
      alive = false;
      sub.remove();
    };
  }, [refresh]);

  const shown = wall != null;
  useEffect(() => {
    if (shown) AccessibilityInfo.announceForAccessibility(`${WALL_TITLE}. ${WALL_BODY}`);
  }, [shown]);

  if (!shown) return null;
  const url = wallStoreUrl();
  return (
    <Modal
      visible
      transparent={false}
      statusBarTranslucent
      animationType="fade"
      // Android «назад» стену не закрывает: за ней приложение, которое уже не работает.
      onRequestClose={() => undefined}
    >
      <View
        style={[styles.field, { paddingTop: insets.top, paddingBottom: insets.bottom + space.lg }]}
        accessibilityViewIsModal
      >
        <View style={styles.center}>
          <Image source={MARK} style={styles.mark} accessibilityIgnoresInvertColors />
          <Text style={styles.title} accessibilityRole="header">
            {WALL_TITLE}
          </Text>
          <Text style={styles.body}>{WALL_BODY}</Text>
        </View>
        {url ? (
          <Button
            label="Обновить"
            style={styles.cta}
            accessibilityRole="button"
            accessibilityLabel="Обновить приложение в магазине"
            onPress={() => {
              track('client:tap', { target: 'update_wall' });
              void openStore(url);
            }}
          />
        ) : null}
      </View>
    </Modal>
  );
}

const MARK_SIZE = 120;

const styles = StyleSheet.create({
  field: { flex: 1, backgroundColor: color.bg, paddingHorizontal: space.gutter },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  mark: { width: MARK_SIZE, height: MARK_SIZE, marginBottom: space.lg },
  title: { ...type.screen, textAlign: 'center' },
  body: {
    fontFamily: font.regular,
    fontSize: 16,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
    marginTop: space.sm,
    maxWidth: 300,
  },
  cta: { alignSelf: 'stretch' },
});
