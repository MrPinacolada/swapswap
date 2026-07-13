import { createNavigationContainerRef } from '@react-navigation/native';

import type { RootStackParamList } from './types';

/** App-level navigation ref. The global <SignatureMomentHost/> is mounted as a sibling of
 * RootNavigator (so its native <Modal> floats above the tab bar AND any open bottom sheet), which
 * puts it OUTSIDE every navigator → `useNavigation` can't reach it. This ref lets the #37
 * «Написать {имя}» CTA still deep-link into DealChat (and #13 «Отдать ещё» into the Give tab).
 * Attached in App.tsx via <NavigationContainer ref={navigationRef}>. */
export const navigationRef = createNavigationContainerRef<RootStackParamList>();
