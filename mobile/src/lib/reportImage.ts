import { Platform } from 'react-native';

import { submitFeedback } from '../api/feedback';
import { confirmDialog } from '../store/dialog';
import { useToast } from '../store/toast';
import { haptics } from './haptics';

/**
 * «Пожаловаться на картинку» — долгое нажатие на кадр примерки (раскрытие 7 и «Сегодня»,
 * `08-wave1-spec.md` §4): требование Google Play к приложениям с ИИ-генерацией. Уходит нынешним
 * `POST /feedback` видом `AI_IMAGE`; поля образа у обращения нет, поэтому номер образа — в тексте.
 */
export async function reportLookImage(lookId: number): Promise<void> {
  haptics.tick();
  const ok = await confirmDialog({
    title: 'Пожаловаться на картинку?',
    body: 'Если на ней что-то не так, посмотрим и поправим.',
    confirmLabel: 'Пожаловаться',
    cancelLabel: 'Отмена',
    danger: false,
  });
  if (!ok) return;
  try {
    await submitFeedback({
      kind: 'AI_IMAGE',
      text: `Жалоба на картинку примерки, образ ${lookId}`,
      platform: Platform.OS === 'ios' ? 'IOS' : 'ANDROID',
    });
    useToast.getState().show('Спасибо, посмотрим');
  } catch {
    useToast.getState().show('Не отправилось. Попробуй ещё раз.');
  }
}
