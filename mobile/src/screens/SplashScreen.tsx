import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { color } from '../theme';

/** Shown briefly on cold start while the session is restored from the persisted refresh token
 * (B-07). Once `auth.hydrated` flips, RootNavigator swaps in the phone flow or the tabs. */
export function SplashScreen() {
  return (
    <View style={styles.root}>
      <ActivityIndicator color={color.primary} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: color.bg },
});
