import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import type { RootStackParamList } from '../navigation/types';
import type { AccessParams } from './access';

/**
 * Открыть доступ на 30 дней (волна 6). Android — экран оплаты в приложении (A1). На iOS Metro
 * берёт `accessOpen.ios.ts`: экрана нет, кнопка сама ведёт в Telegram (владелец 23.10).
 */
export function openAccess(
  nav: NativeStackNavigationProp<RootStackParamList>,
  params: AccessParams,
): void {
  nav.navigate('Access', params);
}
