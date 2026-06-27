import { createNativeStackNavigator } from '@react-navigation/native-stack';

import { CodeScreen } from '../screens/auth/CodeScreen';
import { PhoneScreen } from '../screens/auth/PhoneScreen';
import { ConsentScreen } from '../screens/consent/ConsentScreen';
import { DealChatScreen } from '../screens/deal/DealChatScreen';
import { LegalDocScreen } from '../screens/legal/LegalDocScreen';
import { useAuth } from '../store/auth';
import { TabNavigator } from './TabNavigator';
import type { RootStackParamList } from './types';

const Stack = createNativeStackNavigator<RootStackParamList>();

export function RootNavigator() {
  const signedIn = useAuth((s) => s.signedIn);
  return (
    <Stack.Navigator screenOptions={{ headerShown: false }}>
      {signedIn ? (
        <>
          <Stack.Screen name="Tabs" component={TabNavigator} />
          <Stack.Screen name="DealChat" component={DealChatScreen} />
        </>
      ) : (
        // Onboarding → Consent (152-ФЗ gate) → Phone → Code → Feed. LegalDoc is reachable from
        // the consent links before login (public docs, no auth).
        <>
          <Stack.Screen name="Consent" component={ConsentScreen} />
          <Stack.Screen name="Phone" component={PhoneScreen} />
          <Stack.Screen name="Code" component={CodeScreen} />
          <Stack.Screen name="LegalDoc" component={LegalDocScreen} />
        </>
      )}
    </Stack.Navigator>
  );
}
