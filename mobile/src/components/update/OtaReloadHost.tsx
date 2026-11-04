import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Updates from 'expo-updates';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  Animated,
  AppState,
  Easing,
  Image,
  Modal,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';

import { reportClient } from '../../lib/clientLog';
import {
  OTA_APPLIED_KEY,
  OTA_BAR_DELAY_MS,
  OTA_COLD_LIMIT_MS,
  OTA_DECIDE_MS,
  OTA_FAIL_KEY,
  OTA_HOLD_MS,
  OTA_HOLD_REDUCED_MS,
  OTA_OVERLAY_TEXT,
  OTA_REFRESH_WAIT_MS,
  OTA_WARM_LIMIT_MS,
  OTA_WATCHDOG_MS,
  isOpening,
  nextOtaFail,
  otaPaused,
  parseOtaApplied,
  parseOtaFail,
  pendingWaitStep,
  shouldCheckForOtaUpdate,
  shouldForceUpdate,
  type OtaApplied,
  type OtaOpenKind,
  type OtaStage,
  type PendingWait,
} from '../../lib/otaReload';
import { trackWithId } from '../../lib/telemetry';
import { isNewer } from '../../lib/version';
import { holdRefreshForReload } from '../../store/auth';
import { holdReloadOverlay, reloadBusy } from '../../store/fullScreen';
import { color, dur, easeOut, font, space } from '../../theme';

const MARK = require('../../../assets/splash-icon.png');

/** Линии 0.1.0 и 0.1.1 собраны со сплэшем прежнего цвета (`color.splashBgLegacy`), в 0.1.2 сплэш
 *  выровнен под `bg` (D-148). OTA один на все линии, а оверлей обязан повторять кадр СВОЕЙ
 *  сборки — иначе шов вернётся ровно там, где его убирали. В деве (runtimeVersion пуст) берём
 *  новый цвет. Снять вместе с токеном, когда старые линии перестанут получать OTA. */
const LEGACY_SPLASH =
  Updates.runtimeVersion != null && !isNewer(Updates.runtimeVersion, '0.1.1');

/** Промис с потолком: `null`, если не уложился. Исходный промис не отменяется и дорабатывает
 *  в фоне — для скачивания это и нужно (докачка применится при следующем открытии). */
function within<T>(p: Promise<T>, ms: number): Promise<T | null> {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => resolve(null), Math.max(0, ms));
    p.then(
      (v) => {
        clearTimeout(t);
        resolve(v);
      },
      (e: unknown) => {
        clearTimeout(t);
        reject(e);
      },
    );
  });
}

const manifestId = (m: unknown): string | null => {
  const id = (m as { id?: unknown } | undefined)?.id;
  return typeof id === 'string' ? id : null;
};

const errText = (e: unknown): string => (e instanceof Error ? e.message : String(e));

/**
 * Жёсткое OTA-обновление (владелец 12.10, спека docs/research/analytics-v2-2026-10-12 §8).
 *
 * ГДЕ. Ровно в двух точках, когда человек и так ВХОДИТ в приложение: холодный старт и возвращение
 * из фона после `OTA_OPEN_AWAY_MS`. Есть новый бандл — поднимаем экран, качаем, перезапускаем.
 * Короткий выход и обратно — не открытие: там обновление тихо качается и ждёт следующего
 * открытия. Посреди использования приложение не перезапускается никогда.
 *
 * ПОТОЛОК. Ответ «есть ли обновление» ждём `OTA_DECIDE_MS`; позже экран не поднимаем, человек уже
 * листает. Скачивание ждём до `OTA_COLD_LIMIT_MS` / `OTA_WARM_LIMIT_MS`, дальше молча пускаем на
 * старом коде, а докачка идёт в фоне и применится при следующем открытии. Вечный экран загрузки
 * хуже старого кода.
 *
 * ОВЕРЛЕЙ — КОПИЯ НАТИВНОГО СПЛЭША. Тот же файл марки, та же ширина 160, тот же `contain`, тот же
 * абсолютный центр — на границе перезагрузки не меняется ничего, кроме строки и полоски. Позиция
 * марки поэтому неприкосновенна: сдвинь её на пиксель — и появится прыжок, который читается как
 * сбой. Фон — `color.splashBg`, а НЕ `color.bg` (owner 2026-09-02).
 *
 * ПОЛОСКА — неопределённая, без процентов (UX-гейт 12.10): честный на вид, но застрявший процент
 * хуже. Появляется только если ожидание дольше `OTA_BAR_DELAY_MS`, иначе мигала бы. Reduced
 * motion — статичная. Спиннера и хаптики нет: перезапуск — не действие человека.
 *
 * ПОЧЕМУ `<Modal>`, А НЕ ABSOLUTE-СЛОЙ. Полноэкранных нативных модалок в приложении семь
 * (церемонии, анонсы, согласие). Absolute-слой соседа-навигатора их не перекроет.
 *
 * СБОИ. Молча пускаем на старом коде (ни тоста, ни «не получилось»: человек обновления не просил и
 * ничего не потерял). Две неудачи подряд на одном бандле — пауза на сутки (`otaPaused`); таймаут
 * скачивания — тоже неудача (`giveUp`). В телеметрию уезжает только стадия (`client:ota_update`),
 * подробность — в лог клиента.
 */
export function OtaReloadHost() {
  const reduceMotion = useReducedMotion();
  const { isUpdatePending, isDownloading, downloadedUpdate, availableUpdate, downloadError } =
    Updates.useUpdates();
  const [visible, setVisible] = useState(false);
  const [barVisible, setBarVisible] = useState(false);
  const [fade] = useState(() => new Animated.Value(0));
  const [run] = useState(() => new Animated.Value(0));

  // Свежие значения хука для асинхронных цепочек (замыкание эффекта видело бы снимок старта).
  const pending = useRef(isUpdatePending);
  const downloading = useRef(isDownloading);
  const pendingId = useRef<string | null>(downloadedUpdate?.updateId ?? null);
  /** Бандл, который нашла проверка (и нативная на старте): пока он ещё качается, память о
   *  неудачах ведётся по этому id — иначе на медленной сети, где холодный старт и застаёт
   *  скачивание в процессе, пауза не включилась бы никогда. */
  const availableId = useRef<string | null>(availableUpdate?.updateId ?? null);
  /** Последняя ошибка скачивания (нативного или нашего): появилась, пока ждём, — ждать нечего. */
  const downloadErr = useRef<Error | undefined>(downloadError);
  useEffect(() => {
    pending.current = isUpdatePending;
    downloading.current = isDownloading;
    pendingId.current = downloadedUpdate?.updateId ?? null;
    availableId.current = availableUpdate?.updateId ?? null;
    downloadErr.current = downloadError;
  }, [isUpdatePending, isDownloading, downloadedUpdate, availableUpdate, downloadError]);

  /** Момент ухода в фон. `null` — приложение с монтирования не уходило. */
  const awaySince = useRef<number | null>(null);
  const lastCheckAt = useRef<number | null>(null);
  /** Экран в этом запуске уже поднимался: второй раз не пробуем даже после отказа. */
  const attempted = useRef(false);
  /** Человек снова ушёл в фон, пока держали экран, — перезапуск отменяется. */
  const cancelled = useRef(false);
  /** Снятие метки занятости в `store/fullScreen.ts`; `null` — экрана нет. */
  const release = useRef<(() => void) | null>(null);
  const barTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  /** Событие показа экрана этой попытки: едет в отметку перезапуска (см. `OtaApplied.shown`). */
  const shown = useRef<OtaApplied['shown']>(null);

  /** Возвращает id события — показ его запоминает для повтора из следующего бандла. */
  const report = useCallback(
    (stage: OtaStage, cold: boolean, startedAt: number) =>
      trackWithId('client:ota_update', { stage, cold, ms: Date.now() - startedAt }),
    [],
  );

  const rememberFail = useCallback(async (updateId: string | null) => {
    if (updateId == null) return;
    try {
      const prev = parseOtaFail(await AsyncStorage.getItem(OTA_FAIL_KEY));
      await AsyncStorage.setItem(OTA_FAIL_KEY, JSON.stringify(nextOtaFail(prev, updateId, Date.now())));
    } catch {
      // хранилище недоступно — без памяти о неудачах, но приложение живёт дальше
    }
  }, []);

  /** Гасим экран: обратный кроссфейд, под ним тот же живой экран. МОЛЧА — ни тоста, ни диалога. */
  const hide = useCallback(
    (reason: 'cancelled' | 'timeout' | 'watchdog' | 'rejected', detail?: string) => {
      if (release.current == null) return; // уже погашено (сторож и `catch` могут прийти оба)
      release.current();
      release.current = null;
      if (barTimer.current != null) clearTimeout(barTimer.current);
      if (reason !== 'cancelled') {
        // Молчим на экране, но не в логах: систематически падающий перезапуск — это молча
        // застрявшая на старом коде база, и узнать об этом больше неоткуда.
        reportClient('warn', `ota update ${reason}${detail ? `: ${detail}` : ''}`);
      }
      Animated.timing(fade, {
        toValue: 0,
        duration: dur.d2,
        easing: Easing.bezier(...easeOut),
        useNativeDriver: true,
      }).start(() => {
        setVisible(false);
        setBarVisible(false);
      });
    },
    [fade],
  );

  /** Поднять экран. Метка занятости ставится ДО первого кадра: пока экран на месте, он и есть
   *  полноэкранный экран приложения, и чужая модалка поверх него легла бы зря. */
  const show = useCallback(() => {
    attempted.current = true;
    cancelled.current = false;
    release.current = holdReloadOverlay();
    fade.setValue(reduceMotion ? 1 : 0);
    setVisible(true);
    barTimer.current = setTimeout(() => setBarVisible(true), OTA_BAR_DELAY_MS);
    if (!reduceMotion) {
      Animated.timing(fade, {
        toValue: 1,
        duration: dur.d1,
        easing: Easing.bezier(...easeOut),
        useNativeDriver: true, // только opacity — кадры считает нативный поток
      }).start();
    }
  }, [fade, reduceMotion]);

  /** Сдаёмся: гасим экран, пишем стадию и запоминаем неудачу этого бандла. Таймаут — тоже
   *  неудача (tester №5, 12.10): иначе на медленной сети каждый холодный старт стоил бы до восьми
   *  секунд экрана без суточной паузы. Один раз на попытку: сторож и отказ промиса могут прийти
   *  оба, а двойной счёт ставил бы бандл на паузу после первой же неудачи. */
  const giveUp = useCallback(
    (
      reason: 'timeout' | 'watchdog' | 'rejected',
      cold: boolean,
      startedAt: number,
      updateId: string | null,
      detail?: string,
    ) => {
      if (release.current == null) return; // экран уже погашен — эта попытка уже посчитана
      hide(reason, detail);
      report(reason === 'timeout' ? 'timeout' : 'failed', cold, startedAt);
      void rememberFail(updateId);
    },
    [hide, rememberFail, report],
  );

  /** Перезапуск. Отметка «ушёл» пишется ДО вызова: после успеха писать её будет некому, а события
   *  `applied` и повтор `shown` отправит уже новый бандл при следующем старте. */
  const restart = useCallback(
    async (kind: OtaOpenKind, startedAt: number, updateId: string | null) => {
      if (cancelled.current) return hide('cancelled');
      const cold = kind === 'cold';
      // D-188: сначала дать дописаться начатому обмену токена, иначе перезапуск выбрасывает на вход.
      // До сторожа: у ожидания свой потолок, а сторож мерит только сам перезапуск.
      const resumeRefresh = await holdRefreshForReload(OTA_REFRESH_WAIT_MS);
      // Перезапуска не было — отметка соврала бы следующему старту (`applied` с чужим временем).
      const forgetMark = () => {
        resumeRefresh();
        void AsyncStorage.removeItem(OTA_APPLIED_KEY).catch(() => undefined);
      };
      // ПРЕДОХРАНИТЕЛЬ №1 — сторож, независимый от промиса. При УСПЕХЕ `reloadAsync()` не
      // резолвится никогда: рантайм умирает вместе с промисом. «Мы всё ещё живы через три
      // секунды» — единственный надёжный признак проигрыша. Взводится ДО записи отметки
      // (security L-4, 12.10): зависни запись хранилища, экран без сторожа не закрыл бы никто.
      let lost = false;
      const watchdog = setTimeout(() => {
        lost = true;
        giveUp('watchdog', cold, startedAt, updateId);
        forgetMark();
      }, OTA_WATCHDOG_MS);
      const mark: OtaApplied = {
        from: Updates.updateId ?? null,
        cold,
        ms: Date.now() - startedAt,
        shown: shown.current,
      };
      try {
        await AsyncStorage.setItem(OTA_APPLIED_KEY, JSON.stringify(mark));
      } catch {
        // без отметки потеряются только `applied` и повтор `shown`, сам перезапуск важнее
      }
      // Сторож сдался, пока писали: экран погашен, неудача посчитана. Перезапуск поверх живого
      // приложения, в котором человек уже что-то делает, — ровно то, от чего всё это строилось.
      if (lost) return;
      if (cancelled.current) {
        clearTimeout(watchdog);
        forgetMark();
        return hide('cancelled');
      }
      // ПРЕДОХРАНИТЕЛЬ №2 — честный отказ промиса (обновление отозвано, нативный модуль
      // недоступен). Приходит быстрее сторожа.
      Updates.reloadAsync().catch((e: unknown) => {
        clearTimeout(watchdog);
        giveUp('rejected', cold, startedAt, updateId, errText(e));
        forgetMark();
      });
    },
    [giveUp, hide],
  );

  /** Ждём, пока уже идущее скачивание (нативная проверка на старте) положит бандл в слот. Упало
   *  оно, пока ждём, — выходим сразу (`pendingWaitStep`), а не через весь потолок. */
  const waitPending = useCallback(
    (ms: number) =>
      new Promise<PendingWait>((resolve) => {
        const until = Date.now() + ms;
        const errorAtStart = downloadErr.current;
        const tick = () => {
          const verdict = pendingWaitStep({
            pending: pending.current,
            error: downloadErr.current,
            errorAtStart,
            now: Date.now(),
            until,
          });
          if (verdict != null) return resolve(verdict);
          setTimeout(tick, 200);
        };
        tick();
      }),
    [],
  );

  /** Одно открытие: решить, показать экран, скачать, перезапустить. */
  const openUpdate = useCallback(
    async (kind: OtaOpenKind, awayMs: number) => {
      const startedAt = Date.now();
      const cold = kind === 'cold';
      // Скачивание идёт с нативного старта — бандл ещё не в слоте, его id знает только проверка.
      let updateId = pendingId.current ?? availableId.current;
      let mustFetch = false;
      if (!pending.current && !downloading.current) {
        let check: Awaited<ReturnType<typeof Updates.checkForUpdateAsync>> | null = null;
        try {
          check = await within(Updates.checkForUpdateAsync(), OTA_DECIDE_MS);
        } catch {
          return; // дев-клиент, нет сети — норма: проверим при следующем открытии
        }
        if (check == null || !check.isAvailable) return;
        updateId = manifestId(check.manifest);
        mustFetch = true;
      }
      let failMemory = null;
      try {
        failMemory = parseOtaFail(await AsyncStorage.getItem(OTA_FAIL_KEY));
      } catch {
        failMemory = null;
      }
      const ok = shouldForceUpdate({
        kind,
        awayMs,
        busy: reloadBusy(),
        // Клавиатура на экране = человек на середине ввода, даже если поле формально пустое.
        textFieldFocused: TextInput.State.currentlyFocusedInput() != null,
        attempted: attempted.current,
        paused: otaPaused(failMemory, updateId, Date.now()),
      });
      if (!ok) {
        // Экран не поднимаем, но бандл пусть лежит к следующему открытию.
        if (mustFetch) void Updates.fetchUpdateAsync().catch(() => undefined);
        return;
      }
      show();
      AccessibilityInfo.announceForAccessibility(OTA_OVERLAY_TEXT);
      const shownMs = Date.now() - startedAt;
      shown.current = { id: report('shown', cold, startedAt), ms: shownMs };
      const limit = (cold ? OTA_COLD_LIMIT_MS : OTA_WARM_LIMIT_MS) - (Date.now() - startedAt);
      if (mustFetch) {
        let fetched: Awaited<ReturnType<typeof Updates.fetchUpdateAsync>> | null = null;
        let fetchError: unknown = null;
        try {
          fetched = await within(Updates.fetchUpdateAsync(), limit);
        } catch (e: unknown) {
          fetchError = e;
        }
        if (fetchError != null) {
          // Отказ бывает и не сбоем: нативная проверка на старте уже качает тот же бандл, и второе
          // скачивание отбивается. Тогда дожидаемся её результата в том же потолке.
          const rest = (cold ? OTA_COLD_LIMIT_MS : OTA_WARM_LIMIT_MS) - (Date.now() - startedAt);
          if ((await waitPending(rest)) !== 'ready') {
            return giveUp('rejected', cold, startedAt, updateId, errText(fetchError));
          }
          updateId = pendingId.current ?? updateId;
        } else if (fetched == null) {
          // Докачка идёт в фоне и применится при следующем открытии, но попытка — неудачная.
          return giveUp('timeout', cold, startedAt, updateId);
        } else if (!fetched.isNew) {
          return hide('cancelled'); // отозвали или уже стоит — тихо отпускаем
        }
      } else if (!pending.current) {
        // Скачивание шло с нативного старта: ждём его в том же потолке.
        const waited = await waitPending(limit);
        if (waited === 'timeout') return giveUp('timeout', cold, startedAt, updateId);
        if (waited === 'failed') {
          return giveUp('rejected', cold, startedAt, updateId, errText(downloadErr.current));
        }
        updateId = pendingId.current ?? updateId;
      } else {
        // Бандл уже лежал в слоте: качать нечего, только дать прочитать строку.
        await new Promise((r) => setTimeout(r, reduceMotion ? OTA_HOLD_REDUCED_MS : dur.d1 + OTA_HOLD_MS));
      }
      if (cancelled.current) {
        hide('cancelled');
        return report('cancelled', cold, startedAt);
      }
      await restart(kind, startedAt, updateId);
    },
    [giveUp, hide, reduceMotion, report, restart, show, waitPending],
  );

  /** Холодный старт: события от прошлого перезапуска и первое открытие. */
  useEffect(() => {
    if (!Updates.isEnabled) return; // дев-клиент: обновлений нет
    void (async () => {
      try {
        const raw = await AsyncStorage.getItem(OTA_APPLIED_KEY);
        if (raw != null) {
          const mark = parseOtaApplied(raw);
          // Показ экрана прошлой попытки: до флаша очереди он почти никогда не доживал, рантайм
          // умирал раньше. Тот же id — если всё же доехал, дубль погасит сервер.
          if (mark?.shown != null) {
            trackWithId(
              'client:ota_update',
              { stage: 'shown', cold: mark.cold, ms: mark.shown.ms },
              mark.shown.id,
            );
          }
          // Отметка от перезапуска, который реально сменил бандл, — иначе это был откат.
          if (mark != null && mark.from !== (Updates.updateId ?? null)) {
            trackWithId('client:ota_update', { stage: 'applied', cold: mark.cold, ms: mark.ms });
          }
          // Стираем только ПОСЛЕ постановки в очередь (tester №2, 12.10): токена на холодном
          // старте ещё нет, и события ждут исхода восстановления сессии в телеметрии, а не
          // выбрасываются. Сотри раньше — и умерший в эту секунду процесс унёс бы их без следа.
          await AsyncStorage.removeItem(OTA_APPLIED_KEY);
        }
      } catch {
        // хранилище недоступно — просто без события
      }
      await openUpdate('cold', 0);
    })();
    // Один раз на запуск: перезапуск уносит с собой весь рантайм вместе с этим эффектом.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** Возвращение из фона: открытие (поднимаем экран) или короткий выход (тихо качаем). */
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      if (next !== 'active') {
        // ПРЕДОХРАНИТЕЛЬ №3: ушли из `active`, пока держали экран, — перезапуск отменяем.
        if (release.current != null) cancelled.current = true;
        // Запоминаем ПЕРВЫЙ уход из `active`: на iOS `inactive` приходит и по дороге обратно
        // (шторка уведомлений), безусловная запись обнуляла бы паузу перед самым замером.
        awaySince.current ??= Date.now();
        return;
      }
      const away = awaySince.current;
      awaySince.current = null; // окно отсутствия закрыто — считаем его ровно один раз
      if (release.current != null || !Updates.isEnabled) return;
      const awayMs = away == null ? 0 : Date.now() - away;
      if (isOpening('warm', awayMs)) {
        void openUpdate('warm', awayMs);
        return;
      }
      if (
        shouldCheckForOtaUpdate({
          updatePending: pending.current,
          awayMs,
          msSinceLastCheck: lastCheckAt.current == null ? null : Date.now() - lastCheckAt.current,
        })
      ) {
        lastCheckAt.current = Date.now();
        void Updates.checkForUpdateAsync()
          .then((r) => (r.isAvailable ? Updates.fetchUpdateAsync() : undefined))
          // В дев-клиенте обе ручки бросают. Это норма, а не сбой.
          .catch(() => undefined);
      }
    });
    return () => sub.remove();
  }, [openUpdate]);

  /** Бегущий блик полоски; при reduced motion полоска стоит. */
  useEffect(() => {
    if (!barVisible || reduceMotion) return;
    run.setValue(0);
    const loop = Animated.loop(
      Animated.timing(run, {
        toValue: 1,
        duration: 1_200,
        easing: Easing.inOut(Easing.quad),
        useNativeDriver: true,
      }),
    );
    loop.start();
    return () => loop.stop();
  }, [barVisible, reduceMotion, run]);

  if (!visible) return null;

  const runner = run.interpolate({ inputRange: [0, 1], outputRange: [-BAR_RUNNER, BAR_WIDTH] });

  return (
    <Modal transparent statusBarTranslucent animationType="none" visible onRequestClose={() => undefined}>
      {/* Поле НЕПРОЗРАЧНОЕ и на весь экран, включая статус-бар: сквозь него не должно просвечивать
          ничего — ни ленты, ни тёмного фото примерки. */}
      <Animated.View
        style={[styles.field, LEGACY_SPLASH && styles.fieldLegacy, { opacity: fade }]}
        accessibilityViewIsModal
      >
        <View style={styles.center} pointerEvents="none">
          <Image
            source={MARK}
            style={styles.mark}
            resizeMode="contain"
            accessibilityElementsHidden
            importantForAccessibility="no-hide-descendants"
          />
        </View>
        {/* Блок текста — АБСОЛЮТНЫЙ, с фиксированным верхним якорем: если строка уедет в две
            строки (крупный системный шрифт), марка не сдвинется ни на пиксель. */}
        <View style={styles.lineWrap} pointerEvents="none">
          <Text style={styles.line} accessibilityLiveRegion="polite">
            {OTA_OVERLAY_TEXT}
          </Text>
          <View
            style={[styles.track, !barVisible && styles.trackHidden]}
            accessibilityElementsHidden
            importantForAccessibility="no-hide-descendants"
          >
            {reduceMotion ? (
              <View style={[styles.runner, styles.runnerStill]} />
            ) : (
              <Animated.View style={[styles.runner, { transform: [{ translateX: runner }] }]} />
            )}
          </View>
        </View>
      </Animated.View>
    </Modal>
  );
}

/** Ширина марки — та же, что у нативного сплэша (`expo-splash-screen`, `imageWidth: 160`).
 *  Файл тоже тот же. Меняется только вместе с `app.json`, и только новой сборкой. */
const MARK_SIZE = 160;
/** Полоска: не шире марки, чтобы читалась частью той же композиции, а не системным индикатором. */
const BAR_WIDTH = 120;
const BAR_RUNNER = 40;

const styles = StyleSheet.create({
  field: { flex: 1, backgroundColor: color.splashBg }, // см. шапку: совпадение со сплэшем — суть приёма
  fieldLegacy: { backgroundColor: color.splashBgLegacy }, // линии до 0.1.2, см. LEGACY_SPLASH
  // Абсолютный центр ЭКРАНА, а не центр колонки с текстом: марка обязана стоять там же, где её
  // ставит нативный сплэш, иначе на границе перезагрузки появится прыжок.
  center: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  mark: { width: MARK_SIZE, height: MARK_SIZE },
  lineWrap: {
    position: 'absolute',
    top: '50%',
    left: 0,
    right: 0,
    alignItems: 'center',
    paddingHorizontal: space.gutter,
    // Якорь: половина марки вниз от центра экрана плюс воздух. Отступ ОТ марки, а не общий
    // вертикальный ритм — потому что держит их взаимное положение именно он.
    transform: [{ translateY: MARK_SIZE / 2 + space.lg }],
  },
  line: {
    fontFamily: font.medium,
    fontSize: 16,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
    maxWidth: 320,
  },
  // Полоска резервирует место всегда (прозрачная до `OTA_BAR_DELAY_MS`): появление не сдвигает строку.
  track: {
    width: BAR_WIDTH,
    height: 3,
    marginTop: space.md,
    borderRadius: 2,
    overflow: 'hidden',
    backgroundColor: color.line,
  },
  trackHidden: { opacity: 0 },
  runner: { width: BAR_RUNNER, height: '100%', borderRadius: 2, backgroundColor: color.primary },
  runnerStill: { width: BAR_WIDTH, opacity: 0.45 },
});
