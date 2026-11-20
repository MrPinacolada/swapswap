/**
 * Вход в приложение: анкета «Твой мудборд» v4 (SPEC мудборда v4, шаг 7). Шаг держит сервер
 * (`GET /onboarding/state?flow=4`), человек возвращается туда, где остановился, с любого
 * устройства. Прежние входы (колода 2.0, вход 3) сервер переводит на анкету, их экранов больше нет.
 */
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';

import { Button } from '../../components/ui/Button';
import { useOnboarding2 } from '../../store/onboarding2';
import { color, font } from '../../theme';
import { Onboarding4 } from '../mood4/Onboarding4';

export function Onboarding2Navigator() {
  const state = useOnboarding2((s) => s.state);
  const failed = useOnboarding2((s) => s.failed);
  const refresh = useOnboarding2((s) => s.refresh);
  const finish = useOnboarding2((s) => s.finish);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Шаг `done` с открытым входом (закончен на другом устройстве) — закрываем вход здесь.
  const step = state?.step ?? null;
  const [finishFailed, setFinishFailed] = useState(false);
  const closeDone = useCallback(() => {
    finish().then(
      () => setFinishFailed(false),
      () => setFinishFailed(true),
    );
  }, [finish]);
  useEffect(() => {
    if (step === 'done') closeDone();
  }, [step, closeDone]);

  if (state == null || step === 'done') {
    return (
      <View style={styles.center}>
        {failed || finishFailed ? (
          <>
            <Text style={styles.failTitle}>Нет связи</Text>
            <Text style={styles.failBody}>Проверь интернет и попробуй ещё раз.</Text>
            <Button
              label="Повторить"
              onPress={() => (finishFailed ? closeDone() : void refresh())}
              style={styles.retry}
            />
          </>
        ) : (
          <ActivityIndicator color={color.primaryDeep} />
        )}
      </View>
    );
  }

  return <Onboarding4 step={state.step} />;
}

const styles = StyleSheet.create({
  center: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.bg,
    paddingHorizontal: 24,
  },
  failTitle: { fontFamily: font.bold, fontSize: 18, color: color.ink },
  failBody: {
    marginTop: 6,
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
    textAlign: 'center',
  },
  retry: { marginTop: 20, alignSelf: 'stretch' },
});
