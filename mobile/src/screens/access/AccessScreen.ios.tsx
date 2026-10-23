/**
 * iOS: экрана доступа нет (владелец 23.10) — кнопки доступа сами ведут в Telegram
 * (`lib/accessOpen.ios.ts`). Файл-заглушка нужен, чтобы Metro не взял в iOS-бандл экран оплаты
 * Android (`AccessScreen.tsx`): маршрут `Access` зарегистрирован на обеих платформах. Попала сюда
 * по старой ссылке — сразу назад.
 */
import { useNavigation } from '@react-navigation/native';
import { useEffect } from 'react';

export function AccessScreen() {
  const nav = useNavigation();
  useEffect(() => {
    if (nav.canGoBack()) nav.goBack();
  }, [nav]);
  return null;
}
