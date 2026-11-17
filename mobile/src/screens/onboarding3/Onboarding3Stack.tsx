/**
 * Стек входа 3 (SPEC-3, шаг 13): вопросы мудборда → «Твоё фото» → коллаж → Нить и первый образ.
 * Возобновление — по шагу сервера, как у входа 2.0; жест назад выключен (назад — своей кнопкой
 * внутри вопросов).
 */
import { createNativeStackNavigator } from '@react-navigation/native-stack';

import type { Onboarding3ParamList } from '../../navigation/types';
import type { OnboardingStep } from '../../types/onboarding';
import { Onb3CollageScreen } from './Onb3CollageScreen';
import { Onb3MoodScreen } from './Onb3MoodScreen';
import { Onb3NitScreen } from './Onb3NitScreen';
import { Onb3PhotoScreen } from './Onb3PhotoScreen';

const Stack = createNativeStackNavigator<Onboarding3ParamList>();

const ROUTE_OF: Partial<Record<OnboardingStep, keyof Onboarding3ParamList>> = {
  mood: 'Onb3Mood',
  photo: 'Onb3Photo',
  collage: 'Onb3Collage',
  nit: 'Onb3Nit',
};

export function Onboarding3Stack({ step }: { step: OnboardingStep }) {
  return (
    <Stack.Navigator
      initialRouteName={ROUTE_OF[step] ?? 'Onb3Mood'}
      screenOptions={{ headerShown: false, gestureEnabled: false, animation: 'fade' }}
    >
      <Stack.Screen name="Onb3Mood" component={Onb3MoodScreen} />
      <Stack.Screen name="Onb3Photo" component={Onb3PhotoScreen} />
      <Stack.Screen name="Onb3Collage" component={Onb3CollageScreen} />
      <Stack.Screen name="Onb3Nit" component={Onb3NitScreen} />
    </Stack.Navigator>
  );
}
