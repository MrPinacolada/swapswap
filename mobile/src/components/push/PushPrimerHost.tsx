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
 * ПОЧЕМУ СОСЕД. Триггеров два, и они на РАЗНЫХ экранах: публикация первой вещи уводит человека в
 * «Мои вещи» (`UploadItemScreen`), первая заявка живёт в «Избранном». Прежний праймер был
 * смонтирован внутри `FavoritesScreen` — из загрузки вещи его было не достать в принципе, поэтому
 * отдающая, ради которой половина текста и написана, не видела его в нужный момент никогда.
 *
 * ПОЧЕМУ УСТУПАЕТ ПОЛНОЭКРАННЫМ. Сразу после публикации показывается благодарность за отданную
 * вещь (`ItemSentHost`), а это нативная модалка. Шторка поверх неё — не «два показа», а сломанный
 * экран: верхняя перехватывает тапы, нижняя молча остаётся под ней. Ждём освобождения через тот же
 * реестр занятости, которым пользуется анонс образа дня (`store/fullScreen.ts`).
 */
export function PushPrimerHost() {
  const pending = usePushPrimer((s) => s.pending);
  const markShown = usePushPrimer((s) => s.markShown);
  const markOutcome = usePushPrimer((s) => s.markOutcome);
  const hydrate = usePushPrimer((s) => s.hydrate);

  const sheetRef = useRef<BottomSheetModal>(null);
  // Что сейчас НА ЭКРАНЕ. Отдельно от `pending` в сторе: исход обнуляет `pending`, и если рисовать
  // из него, роль и текст успели бы смениться прямо во время анимации закрытия.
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

  const trigger = shown?.trigger ?? 'first_request';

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
      role={shown?.role ?? 'taker'}
      onAllow={onAllow}
      onNotNow={onNotNow}
      onDismiss={onDismiss}
      busy={busy}
    />
  );
}
