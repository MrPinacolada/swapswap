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
  OTA_HOLD_MS,
  OTA_HOLD_REDUCED_MS,
  OTA_LAST_RELOAD_KEY,
  OTA_OVERLAY_TEXT,
  OTA_WATCHDOG_MS,
  shouldApplyOtaUpdate,
  shouldCheckForOtaUpdate,
} from '../../lib/otaReload';
import { track } from '../../lib/telemetry';
import { isNewer } from '../../lib/version';
import { holdReloadOverlay, reloadBusy } from '../../store/fullScreen';
import { color, dur, easeOut, font, space } from '../../theme';

const MARK = require('../../../assets/splash-icon.png');

/** Линии 0.1.0 и 0.1.1 собраны со сплэшем прежнего цвета (`color.splashBgLegacy`), в 0.1.2 сплэш
 *  выровнен под `bg` (D-148). OTA один на все линии, а оверлей обязан повторять кадр СВОЕЙ
 *  сборки — иначе шов вернётся ровно там, где его убирали. В деве (runtimeVersion пуст) берём
 *  новый цвет. Снять вместе с токеном, когда старые линии перестанут получать OTA. */
const LEGACY_SPLASH =
  Updates.runtimeVersion != null && !isNewer(Updates.runtimeVersion, '0.1.1');

/**
 * Применение скачанного OTA-обновления, пока человека не было.
 *
 * ЧТО ЗДЕСЬ ПРОИСХОДИТ. `checkAutomatically: ON_LOAD` качает новый бандл в фоне на холодном
 * старте, но применяет его только на СЛЕДУЮЩЕМ холодном старте. Кто заходит раз в три дня и не
 * смахивает приложение из списка задач, живёт на старом коде трое суток. Этот хост ловит
 * возвращение из фона, где человека не было хотя бы минуту, и переигрывает старт сам.
 *
 * ОВЕРЛЕЙ — КОПИЯ НАТИВНОГО СПЛЭША И ОТЛИЧАЕТСЯ РОВНО ОДНОЙ СТРОКОЙ. Тот же файл марки, та же
 * ширина 160, тот же `contain`, тот же абсолютный центр — значит, на границе перезагрузки не
 * меняется ничего, кроме исчезающего текста, и шва не видно. Позиция марки поэтому
 * неприкосновенна: сдвинь её на пиксель — и появится прыжок, который читается как сбой.
 *
 * ⚠️ ФОН — `color.splashBg`, а НЕ `color.bg` (owner 2026-09-02: «на том же фоне и всё такое, как
 * оно на сплеше уже сейчас»). Смысл всей затеи в том, чтобы на стыке перезагрузки не менялось
 * ничего, кроме исчезающей строки. Возьми мы `bg` — на этом самом стыке поле дёрнулось бы из
 * тёплого в холодный, то есть ровно там, где мы шов и убираем. Токен зеркалит `app.json` и
 * обязан меняться вместе с ним; `app.json` отсюда трогать нельзя, фон сплэша впекается в сборку.
 *
 * ⚠️ Второй шов этим НЕ закрывается: дальше по цепочке идёт JS-сплэш на `color.bg`, и там
 * тёплый-к-холодному переход остаётся. Лечится не здесь, а выравниванием фона нативного сплэша
 * в ближайшей нативной сборке — тогда `splashBg` станет равен `bg` и цепочка станет одноцветной.
 *
 * ПОЧЕМУ `<Modal>`, А НЕ ABSOLUTE-СЛОЙ. Полноэкранных нативных модалок в приложении семь
 * (церемонии, анонсы, согласие). Absolute-слой соседа-навигатора их не перекроет, и перезагрузка
 * ушла бы из-под чужой модалки без всякого объяснения. Ровно тот же приём, что у
 * `SignatureMomentHost`.
 *
 * ЧЕГО НА ЭКРАНЕ НЕТ И НЕ ДОЛЖНО БЫТЬ: спиннера, прогресс-бара, «пожалуйста, подождите» и
 * хаптики. В `lib/haptics.ts` все пять глаголов отвечают на ДЕЙСТВИЕ человека, а перезагрузка —
 * не его действие; телефон, дёрнувшийся сам по себе, пугает (прецедент — `OfflineChip`, отказ по
 * той же причине).
 */
export function OtaReloadHost() {
  const reduceMotion = useReducedMotion();
  const { isUpdatePending } = Updates.useUpdates();
  const [visible, setVisible] = useState(false);
  const [fade] = useState(() => new Animated.Value(0));

  /** Момент ухода в фон. `null` — приложение с монтирования не уходило, значит и «возвращения»
   *  не было: первый же `active` после холодного старта перезагружать нечего. */
  const awaySince = useRef<number | null>(null);
  /** Отметка прошлой перезагрузки из хранилища. `undefined` — ещё не прочитали (тогда молчим:
   *  соврать «не перезагружались» значит проигнорировать потолок в шесть часов). */
  const lastCheckAt = useRef<number | null>(null);
  const lastReloadAt = useRef<number | null | undefined>(undefined);
  /** Попытка в этом запуске израсходована. Модульного флага не надо: перезагрузка уносит с собой
   *  весь рантайм, а без перезагрузки хост живёт ровно столько же, сколько приложение. */
  const attempted = useRef(false);
  /** Применение отменено (человек снова ушёл в фон, пока держали поле). */
  const cancelled = useRef(false);
  /** Снятие метки занятости в `store/fullScreen.ts`. */
  const release = useRef<(() => void) | null>(null);

  useEffect(() => {
    let alive = true;
    void AsyncStorage.getItem(OTA_LAST_RELOAD_KEY)
      .then((raw) => {
        if (!alive) return;
        const parsed = raw != null ? Number(raw) : NaN;
        lastReloadAt.current = Number.isFinite(parsed) ? parsed : null;
      })
      .catch(() => {
        if (alive) lastReloadAt.current = null; // хранилище недоступно — считаем, что не перезагружались
      });
    return () => {
      alive = false;
    };
  }, []);

  /** Гасим оверлей: обратный кроссфейд, под ним тот же экран в том же состоянии (навигатор под
   *  модалкой всё это время жив). МОЛЧА — ни тоста, ни «не удалось обновить»: человек обновления
   *  не просил и ничего не потерял, объяснять ему нечего. */
  const hide = useCallback(
    (reason: 'cancelled' | 'watchdog' | 'rejected', detail?: string) => {
      if (release.current == null) return; // уже погашено (сторож и `catch` могут прийти оба)
      release.current();
      release.current = null;
      if (reason !== 'cancelled') {
        // Молчим на экране, но не в логах: систематически падающий `reloadAsync` — это молча
        // застрявшая на старом коде база, и узнать об этом больше неоткуда. В телеметрию уезжает
        // ТОЛЬКО перечислимая причина: свободный текст туда не возят (D-60, legal-gate), а
        // подробность нужна человеку в логах, не в KPI.
        reportClient('warn', `ota reload failed: ${reason}${detail ? `: ${detail}` : ''}`);
        track('client:ota_reload_failed', { reason });
      }
      Animated.timing(fade, {
        toValue: 0,
        duration: dur.d2,
        easing: Easing.bezier(...easeOut),
        useNativeDriver: true,
      }).start(() => setVisible(false));
    },
    [fade],
  );

  const apply = useCallback(() => {
    if (cancelled.current) return hide('cancelled');
    // Отметку ставим ДО перезагрузки: после неё поставить её будет некому (рантайм уже мёртв), а
    // без неё потолок в шесть часов не переживёт то самое событие, которое считает.
    void AsyncStorage.setItem(OTA_LAST_RELOAD_KEY, String(Date.now()))
      .catch(() => undefined)
      .then(() => {
        if (cancelled.current) return hide('cancelled');
        // ПРЕДОХРАНИТЕЛЬ №1 — сторож, независимый от промиса. При УСПЕХЕ `reloadAsync()` не
        // резолвится никогда: рантайм умирает вместе с промисом. Значит, «мы всё ещё живы через
        // три секунды» — единственный надёжный признак проигрыша.
        const watchdog = setTimeout(() => hide('watchdog'), OTA_WATCHDOG_MS);
        // ПРЕДОХРАНИТЕЛЬ №2 — честный отказ промиса (нет разрешения, обновление отозвано,
        // нативный модуль недоступен). Приходит быстрее сторожа, поэтому он и первый на экране.
        Updates.reloadAsync().catch((e: unknown) => {
          clearTimeout(watchdog);
          hide('rejected', e instanceof Error ? e.message : String(e));
        });
      });
  }, [hide]);

  /** Возвращение из фона: единственная точка, где решается «пора или нет». */
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      if (next !== 'active') {
        // ПРЕДОХРАНИТЕЛЬ №3: ушли из `active`, пока держали поле, — применение отменяем.
        // Перезагрузка против чёрного экрана даёт холодный старт вообще без объяснения: человек
        // вернётся на «пустое» приложение и не свяжет это ни с чем.
        if (release.current != null) cancelled.current = true;
        // Запоминаем ПЕРВЫЙ уход из `active` и больше не трогаем. Безусловная запись здесь была бы
        // тихой поломкой на iOS: там `inactive` приходит не только по дороге в фон, но и по дороге
        // обратно (шторка уведомлений, переключатель приложений), то есть пауза обнулялась бы ровно
        // перед тем кадром, где её надо измерить, и порог в минуту не проходил бы никогда.
        awaySince.current ??= Date.now();
        return;
      }
      const away = awaySince.current;
      awaySince.current = null; // окно отсутствия закрыто — считаем его ровно один раз
      if (release.current != null) return; // оверлей уже на экране
      const awayMs = away == null ? 0 : Date.now() - away;
      // Спрашиваем сервер про обновление ДО гейта применения и независимо от него: applied-гейт
      // смотрит на занятость и потолок в шесть часов, а фоновому запросу это всё безразлично.
      // Скачанное применится не сейчас, а на СЛЕДУЮЩЕМ подходящем возвращении — качать и тут же
      // перезагружать значило бы ждать сеть неизвестно сколько и показать поле в непредсказуемый
      // момент, возможно посреди действия.
      if (
        shouldCheckForOtaUpdate({
          updatePending: isUpdatePending,
          awayMs,
          msSinceLastCheck: lastCheckAt.current == null ? null : Date.now() - lastCheckAt.current,
        })
      ) {
        lastCheckAt.current = Date.now();
        void Updates.checkForUpdateAsync()
          .then((r) => (r.isAvailable ? Updates.fetchUpdateAsync() : undefined))
          // В дев-клиенте и Expo Go обновления выключены, и обе ручки бросают. Это норма, а не
          // сбой: молчим, как молчит `checkAppUpdate` на любой сетевой ошибке.
          .catch(() => undefined);
      }
      const last = lastReloadAt.current;
      if (last === undefined) return; // хранилище ещё не ответило — потолок непроверяем
      const ok = shouldApplyOtaUpdate({
        updatePending: isUpdatePending,
        foreground: true,
        awayMs,
        busy: reloadBusy(),
        // Клавиатура на экране = человек на середине ввода, даже если поле формально пустое и
        // черновик занятостью не считается.
        textFieldFocused: TextInput.State.currentlyFocusedInput() != null,
        msSinceLastReload: last == null ? null : Date.now() - last,
        attempted: attempted.current,
      });
      if (!ok) return;
      // Попытка считается израсходованной УЖЕ ЗДЕСЬ, а не по итогу. Отказ `reloadAsync`
      // систематический (нет разрешения, обновление отозвано, эмердженси-лонч), и без отметки
      // поле поднималось бы на каждом возвращении из фона весь день. Отменённая попытка (человек
      // ушёл в фон, пока держали поле) тоже сгорает — сознательно: следующего повода придётся
      // подождать до следующего запуска, зато мигать полем приложение не начнёт ни при каких
      // условиях.
      attempted.current = true;
      cancelled.current = false;
      // Метка ставится ДО первого кадра: пока оверлей на экране, он и есть полноэкранный экран
      // приложения (см. `store/fullScreen.ts`), и чужая модалка поверх него легла бы зря.
      release.current = holdReloadOverlay();
      fade.setValue(reduceMotion ? 1 : 0);
      setVisible(true);
    });
    return () => sub.remove();
  }, [fade, isUpdatePending, reduceMotion]);

  /** Тайминг. `reloadAsync` вызывается ИЗ ЦЕПОЧКИ анимации, а не по таймеру от монтирования:
   *  иначе в момент смерти рантайма непрозрачность может быть ещё не 1, и из-под оверлея
   *  подсветит тёмное фото примерки. Reduced motion: проявления нет, поле встаёт мгновенно, а всё
   *  время (700мс вместо 180+520) отдаётся чтению строки. */
  useEffect(() => {
    if (!visible) return;
    AccessibilityInfo.announceForAccessibility(OTA_OVERLAY_TEXT);
    const run = reduceMotion
      ? Animated.delay(OTA_HOLD_REDUCED_MS)
      : Animated.sequence([
          Animated.timing(fade, {
            toValue: 1,
            duration: dur.d1,
            easing: Easing.bezier(...easeOut),
            useNativeDriver: true, // только opacity — кадры считает нативный поток
          }),
          Animated.delay(OTA_HOLD_MS),
        ]);
    run.start(({ finished }) => {
      if (finished) apply();
    });
    return () => run.stop();
  }, [visible, reduceMotion, fade, apply]);

  if (!visible) return null;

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
            строки (крупный системный шрифт), марка не должна сдвинуться ни на пиксель, иначе шов
            перестанет сходиться. */}
        <View style={styles.lineWrap} pointerEvents="none">
          <Text style={styles.line}>{OTA_OVERLAY_TEXT}</Text>
        </View>
      </Animated.View>
    </Modal>
  );
}

/** Ширина марки — та же, что у нативного сплэша (`expo-splash-screen`, `imageWidth: 160`).
 *  Файл тоже тот же. Меняется только вместе с `app.json`, и только новой сборкой. */
const MARK_SIZE = 160;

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
});
