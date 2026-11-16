import { notePushRow } from '../../api/today';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useRef, useState } from 'react';

import { runPrimerAllow } from '../../lib/pushPrimerFlow';
import { registerForPush, requestPushPermission } from '../../lib/registerForPush';
import { track } from '../../lib/telemetry';
import { fullScreenBusy, onFullScreenFree } from '../../store/fullScreen';
import { pushNativeAvailable } from '../../lib/pushNative';
import { usePushPrimer, type PrimerPending } from '../../store/push';
import { PushPrePrompt } from './PushPrePrompt';

/**
 * Хост праймера уведомлений — сосед навигатора в `App.tsx`, а не житель экрана.
 *
 * ПОЧЕМУ СОСЕД. Триггеров два, и они на РАЗНЫХ экранах: ожидание примерки входа (`OnbWaitScreen`)
 * и сборка коллажа мудборда (`MoodBuildScreen`).
 *
 * ПОЧЕМУ УСТУПАЕТ ПОЛНОЭКРАННЫМ. Шторка поверх нативной модалки (объявление события, стена
 * обновления) — не «два показа», а сломанный экран: верхняя перехватывает тапы, нижняя молча
 * остаётся под ней. Ждём освобождения через реестр занятости (`store/fullScreen.ts`).
 */
export function PushPrimerHost() {
  const pending = usePushPrimer((s) => s.pending);
  const markShown = usePushPrimer((s) => s.markShown);
  const markOutcome = usePushPrimer((s) => s.markOutcome);
  const hydrate = usePushPrimer((s) => s.hydrate);

  const sheetRef = useRef<BottomSheetModal>(null);
  // Что сейчас НА ЭКРАНЕ. Отдельно от `pending` в сторе: исход обнуляет `pending`, и если рисовать
  // из него, текст успел бы смениться прямо во время анимации закрытия.
  const [shown, setShown] = useState<PrimerPending | null>(null);
  const settled = useRef(false);
  const [busy, setBusy] = useState(false);

  // Читаем сохранённое состояние один раз на старте: до этого `consider()` отвечает «нет»
  // намеренно — показать «на всякий случай» значит сжечь единственную попытку у того, кто уже
  // отказал (на iOS системный диалог показывается ровно один раз за установку).
  useEffect(() => {
    void hydrate();
  }, [hydrate]);

  useEffect(() => {
    if (!pending) return;

    const show = () => {
      settled.current = false;
      setShown(pending);
      sheetRef.current?.present();
      markShown();
    };

    if (!fullScreenBusy()) {
      show();
      return;
    }
    return onFullScreenFree(show);
  }, [pending, markShown]);

  const trigger = shown?.trigger ?? 'onboarding_wait';

  const onAllow = useCallback(() => {
    if (busy) return;
    setBusy(true);
    void (async () => {
      // Шаги — в `lib/pushPrimerFlow.ts`, там же они и под тестом. Согласия среди них больше нет:
      // оно одно на все трансграничные цели и берётся на экране согласий при регистрации
      // (D-129, владелец 31.08). Осталось поднять системный диалог и, при гранте, зарегистрировать
      // токен.
      const { outcome } = await runPrimerAllow({
        requestPermission: requestPushPermission,
        register: () => void registerForPush({ force: true }),
        supported: pushNativeAvailable,
      });
      settled.current = true;
      markOutcome(outcome);
      track('client:push_permission', { granted: outcome === 'granted', trigger });
      // Шторка после «Нравится» обещает утренний образ: согласие ставит тот же флаг, что строка
      // «Утренний образ пушем?» на «Сегодня» (SPEC-0-1, 4.7).
      if (outcome === 'granted' && trigger === 'today_first_like') {
        void notePushRow('enabled').catch(() => undefined);
      }
      setBusy(false);
      sheetRef.current?.dismiss();
    })();
  }, [busy, markOutcome, trigger]);

  const onNotNow = useCallback(() => {
    settled.current = true;
    markOutcome('postponed');
    sheetRef.current?.dismiss();
  }, [markOutcome]);

  // Свайп по шторке — тоже «не сейчас», а не «ничего не было»: без записи состояние осталось бы
  // пустым, и праймер вернулся бы на следующем же триггере, то есть стал бы назойливостью.
  const onDismiss = useCallback(() => {
    if (settled.current) return;
    settled.current = true;
    markOutcome('postponed');
  }, [markOutcome]);

  return (
    <PushPrePrompt
      ref={sheetRef}
      onAllow={onAllow}
      onNotNow={onNotNow}
      onDismiss={onDismiss}
      busy={busy}
      trigger={trigger}
    />
  );
}
