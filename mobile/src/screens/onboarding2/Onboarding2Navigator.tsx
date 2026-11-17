/**
 * Вход SWAP 2.0 своим стеком (`08-wave1-spec.md` §2, §6): колода → фото → «Пока примеряю» →
 * раскрытие. Возобновление — по шагу сервера: человек возвращается туда, где остановился, с
 * любого устройства. Жест назад выключен: «Потом» на каждом шаге ведёт только вперёд.
 */
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';

import { Button } from '../../components/ui/Button';
import type { Onboarding2ParamList } from '../../navigation/types';
import { useOnboarding2 } from '../../store/onboarding2';
import { color, font } from '../../theme';
import { OnbDeckScreen } from './OnbDeckScreen';
import { OnbPhotoScreen } from './OnbPhotoScreen';
import { OnbRevealScreen } from './OnbRevealScreen';
import { OnbWaitScreen } from './OnbWaitScreen';
import { Onboarding3Stack } from '../onboarding3/Onboarding3Stack';

const Stack = createNativeStackNavigator<Onboarding2ParamList>();

const ROUTE_OF: Record<'deck' | 'photo' | 'wait' | 'reveal', keyof Onboarding2ParamList> = {
  deck: 'OnbDeck',
  photo: 'OnbPhoto',
  wait: 'OnbWait',
  reveal: 'OnbReveal',
};

export function Onboarding2Navigator() {
  const state = useOnboarding2((s) => s.state);
  const failed = useOnboarding2((s) => s.failed);
  const refresh = useOnboarding2((s) => s.refresh);
  const finish = useOnboarding2((s) => s.finish);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Шаг `done` с открытым входом (фото отложено на другом устройстве) — закрываем вход здесь.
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

  // Вход 3 через мудборд (SPEC-3): свой стек; начатый прежний вход доживает здесь.
  if (state.flow === 3) return <Onboarding3Stack step={state.step} />;

  return (
    <Stack.Navigator
      initialRouteName={ROUTE_OF[state.step as 'deck' | 'photo' | 'wait' | 'reveal'] ?? 'OnbDeck'}
      screenOptions={{ headerShown: false, gestureEnabled: false, animation: 'fade' }}
    >
      <Stack.Screen name="OnbDeck" component={OnbDeckScreen} />
      <Stack.Screen name="OnbPhoto" component={OnbPhotoScreen} />
      <Stack.Screen name="OnbWait" component={OnbWaitScreen} />
      <Stack.Screen name="OnbReveal" component={OnbRevealScreen} />
    </Stack.Navigator>
  );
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
