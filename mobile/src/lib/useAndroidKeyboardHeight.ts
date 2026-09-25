import { useEffect, useState } from 'react';
import { Keyboard, Platform } from 'react-native';

/**
 * Высота открытой клавиатуры на Android (0 — закрыта; на iOS всегда 0).
 *
 * Зачем свой хук: с Expo SDK 54 на Android принудительно включён edge-to-edge, окно под
 * клавиатуру больше НЕ ужимается (`adjustResize` игнорируется), а KeyboardAvoidingView и
 * `automaticallyAdjustKeyboardInsets` у ScrollView на Android не работают. Без поправки
 * клавиатура ложится поверх поля ввода, и человек не видит, что печатает (owner 2026-08-01 —
 * чат сделки; 2026-09-24 — «Написать нам»). На iOS то же делают штатные средства.
 *
 * Не через reanimated / react-native-keyboard-controller: там новая нативная зависимость, а
 * нативка по OTA не уезжает.
 */
export function useAndroidKeyboardHeight(): number {
  const [height, setHeight] = useState(0);
  useEffect(() => {
    if (Platform.OS !== 'android') return;
    const show = Keyboard.addListener('keyboardDidShow', (e) => setHeight(e.endCoordinates.height));
    const hide = Keyboard.addListener('keyboardDidHide', () => setHeight(0));
    return () => {
      show.remove();
      hide.remove();
    };
  }, []);
  return height;
}
