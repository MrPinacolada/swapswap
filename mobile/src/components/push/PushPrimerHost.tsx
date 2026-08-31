import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Platform } from 'react-native';

import { submitPushConsent } from '../../lib/pushConsent';
import { allowDisabled, runPrimerAllow } from '../../lib/pushPrimerFlow';
import { registerForPush, requestPushPermission } from '../../lib/registerForPush';
import { track } from '../../lib/telemetry';
import { fullScreenBusy, onFullScreenFree } from '../../store/fullScreen';
import { usePushPrimer, type PrimerRole, type PrimerTrigger } from '../../store/push';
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
  const [shown, setShown] = useState<{ trigger: PrimerTrigger; role: PrimerRole } | null>(null);
  const settled = useRef(false);
  const [consent, setConsent] = useState(false);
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
      setConsent(false);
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
      // Порядок шагов — в `lib/pushPrimerFlow.ts`, и он там не ради красоты: согласие обязано
      // уйти ДО системного диалога и ДО запроса токена, иначе передача случится раньше
      // основания, которым мы её оправдываем. В компоненте это не проверялось ничем.
      //
      // Недоставленное согласие БОЛЬШЕ НЕ ТЕРЯЕТСЯ: `submitPushConsent` кладёт его в очередь на
      // досыл при следующей регистрации токена. Раньше сбой сети здесь давал комбинацию, из
      // которой человек не мог выбраться: разрешение ОС есть, токен на сервере есть, согласия
      // нет навсегда — и каждый пуш умирает на серверном гарде, а поверхности, чтобы это
      // починить, в релизе 1 не существует.
      const { outcome, consentSynced } = await runPrimerAllow({
        submitConsent: submitPushConsent,
        requestPermission: requestPushPermission,
        register: () => void registerForPush({ force: true }),
        platform: Platform.OS,
      });
      settled.current = true;
      markOutcome(outcome);
      track('client:push_permission', {
        granted: outcome === 'granted',
        trigger,
        consent_synced: consentSynced,
      });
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
      consent={consent}
      onToggleConsent={setConsent}
      onAllow={onAllow}
      onNotNow={onNotNow}
      onDismiss={onDismiss}
      busy={busy}
      allowDisabled={allowDisabled({ consent, busy })}
    />
  );
}
