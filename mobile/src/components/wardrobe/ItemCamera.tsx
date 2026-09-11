import { Ionicons } from '@expo/vector-icons';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import { nativeCamera } from '../../lib/nativeCamera';
import {
  assetToJpegFile,
  NO_SHOT,
  requestCameraAccess,
  type CameraShot,
} from '../../lib/pickItemPhotos';
import { color, font, radius, space, type } from '../../theme';

/**
 * Встроенная камера съёмки вещи (T-15).
 *
 * **Зачем своя, если системная работала.** Она работала не у всех. `IMAGE_CAPTURE` открывает
 * ЧУЖОЕ приложение камеры, у него свой доступ к железу и свои аварии: на MIUI владелец получил
 * «Can't connect to the camera» и пустые руки (2026-09-11). Хуже самой аварии то, что чужое окно
 * закрывается штатным «отменено» — из JS она неотличима от «человек передумал», и мы даже сказать
 * ничего не могли. Здесь сенсор открываем мы: `onMountError` приходит НАМ, и вместо тишины
 * человек видит, что случилось, и запасной путь.
 *
 * **Почему нативный `Modal`, а не шторка.** Открывается поверх `AddWardrobeSheet`, а шторки gorhom
 * рисуются порталом ПОД любым нативным Modal (см. `WardrobeSort` в `RootNavigator`). Тот же приём,
 * что у кроппера аватара, и та же утилитарная подложка `photoBackdrop`: любой тонированный фон
 * подкрашивает восприятие цвета вещи, а на этом экране кадр — единственное, что должно быть видно.
 *
 * **Ответ — тот же `CameraShot`, что у системной камеры.** Вызывающий разбирает ОДИН набор веток
 * (кадр / отмена / отказ в доступе / авария) и не знает, чья камера снимала. Разъехаться этим
 * двум путям нельзя: разойдутся ветки — разойдутся и тексты, которые человек увидит.
 *
 * ⚠️ `expo-camera` берётся ТОЛЬКО из `nativeCamera` (guard-загрузчик): на линии 0.1.0 нативной
 * части нет вовсе, и прямой импорт убил бы приложение на старте, а не «выключил камеру».
 */

/** Исход съёмки. `toGallery` — человек сам ушёл в галерею прямо с экрана камеры: для вызывающего
 *  это отмена, но с продолжением, а не тупик. */
export interface ItemCameraResult extends CameraShot {
  toGallery: boolean;
}

export interface ItemCameraHandle {
  /** Открыть камеру и дождаться исхода. Не бросает никогда. */
  capture: () => Promise<ItemCameraResult>;
}

const RESULT: Omit<ItemCameraResult, 'photo'> = { ...NO_SHOT, toGallery: false };

/** Диаметр затвора. 72 — не «покрупнее для красоты»: это единственная кнопка, по которой человек
 *  целится, держа телефон одной рукой и глядя не на неё, а на вещь в кадре. */
const SHUTTER = 72;

export const ItemCamera = forwardRef<ItemCameraHandle, object>(function ItemCamera(_props, ref) {
  const insets = useSafeAreaInsets();
  const reduceMotion = useReducedMotion();

  const [visible, setVisible] = useState(false);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [mountError, setMountError] = useState(false);
  const [facing, setFacing] = useState<'back' | 'front'>('back');
  const [flash, setFlash] = useState<'off' | 'on'>('off');

  const camRef = useRef<InstanceType<NonNullable<typeof nativeCamera>['CameraView']> | null>(null);
  const resolveRef = useRef<((r: ItemCameraResult) => void) | null>(null);

  // Вспышка кадра: белая пелена на 120 мс. Это подтверждение съёмки, а не украшение — между
  // нажатием и появлением превью проходит заметное время, и без отклика палец жмёт второй раз.
  const flashOpacity = useSharedValue(0);
  const flashStyle = useAnimatedStyle(() => ({ opacity: flashOpacity.value }));

  /** Единственный выход из экрана: закрывает окно и отдаёт исход ровно один раз. */
  const finish = useCallback((result: Omit<ItemCameraResult, 'photo'> & { photo?: null }) => {
    setVisible(false);
    setReady(false);
    setBusy(false);
    setMountError(false);
    const resolve = resolveRef.current;
    resolveRef.current = null;
    resolve?.({ photo: null, ...result });
  }, []);

  const capture = useCallback((): Promise<ItemCameraResult> => {
    const cam = nativeCamera;
    // Звать без нативной части нельзя, но если позвали — отвечаем аварией, а не исключением:
    // вызывающий уже умеет показать на неё галерею.
    if (!cam) return Promise.resolve({ photo: null, ...RESULT, failed: true });
    return new Promise<ItemCameraResult>((resolve) => {
      resolveRef.current = resolve;
      void requestCameraAccess().then((access) => {
        if (access === 'granted') {
          setFacing('back');
          setFlash('off');
          setVisible(true);
          return;
        }
        // Окно даже не показываем: без доступа показывать нечего, а объяснение и выход в
        // настройки уже живут в вызывающей шторке — вторая их копия разъехалась бы с первой.
        resolveRef.current = null;
        resolve({
          photo: null,
          ...RESULT,
          ...(access === 'unknown' ? { failed: true } : { denied: access }),
        });
      });
    });
  }, []);

  useImperativeHandle(ref, () => ({ capture }), [capture]);

  const shoot = useCallback(async () => {
    const view = camRef.current;
    if (!view || !ready || busy) return;
    setBusy(true);
    haptics.commit();
    if (!reduceMotion) {
      flashOpacity.value = withTiming(0.85, { duration: 60 });
      flashOpacity.value = withTiming(0, { duration: 160 });
    }
    try {
      const shot = await view.takePictureAsync({ quality: 0.9 });
      if (!shot?.uri) {
        setBusy(false);
        return;
      }
      // Проверки на 8 МБ здесь нет намеренно, в отличие от галереи. Там кадр приходит ЧУЖОЙ и
      // может быть каким угодно; наш собственный проходит через то же пере-кодирование (ширина
      // до 1600, качество 0.85) и в потолок не упирается — вводить флаг, который не может
      // подняться, значит заводить ветку, которую никто никогда не проверит.
      const photo = await assetToJpegFile(shot);
      setVisible(false);
      const resolve = resolveRef.current;
      resolveRef.current = null;
      setBusy(false);
      setReady(false);
      resolve?.({ ...RESULT, photo });
    } catch {
      // Съёмка упала на уже поднятом превью (сенсор отобрали, памяти нет). Экран не закрываем —
      // человек стоит с вещью в руках; показываем то же сообщение, что и при неподнявшемся
      // превью, и оттуда есть «Попробовать снова».
      setBusy(false);
      setMountError(true);
    }
  }, [ready, busy, reduceMotion, flashOpacity]);

  const cam = nativeCamera;
  if (!cam) return null;
  const CameraView = cam.CameraView;

  return (
    <Modal
      visible={visible}
      animationType="fade"
      statusBarTranslucent
      onRequestClose={() => finish({ ...RESULT, canceled: true })}
    >
      <View style={styles.root}>
        {mountError ? (
          // Превью не поднялось. Единственный экран, где мы можем сказать это вслух: у системной
          // камеры тот же случай выглядел как молчание.
          <View style={styles.errorWrap}>
            <Ionicons name="camera-outline" size={40} color={color.white} />
            <Text style={styles.errorTitle}>Камера не открылась</Text>
            <Text style={styles.errorBody}>
              Похоже, её держит другое приложение. Обычно помогает перезапуск телефона — а вещь
              можно добавить из галереи прямо сейчас.
            </Text>
            <Pressable
              onPress={() => finish({ ...RESULT, canceled: true, toGallery: true })}
              style={({ pressed }) => [styles.errorCta, pressed ? styles.pressed : null]}
              accessibilityRole="button"
            >
              <Text style={styles.errorCtaText}>Выбрать из галереи</Text>
            </Pressable>
            {/* Повтор стоит ВТОРЫМ, а не первым: сенсор освобождается сам, но когда — неизвестно,
                и предлагать первым действием то, что может снова не сработать, значит гонять
                человека по кругу. Галерея заканчивает дело сейчас, повтор ждёт того, кому нужна
                именно съёмка. Перемонтирует превью: новый заход к камере, а не тот же кадр. */}
            <Pressable
              onPress={() => {
                setReady(false);
                setMountError(false);
              }}
              hitSlop={10}
              accessibilityRole="button"
            >
              <Text style={styles.errorGhost}>Попробовать снова</Text>
            </Pressable>
            <Pressable
              onPress={() => finish({ ...RESULT, canceled: true })}
              hitSlop={10}
              accessibilityRole="button"
            >
              <Text style={styles.errorGhost}>Закрыть</Text>
            </Pressable>
          </View>
        ) : (
          <>
            <CameraView
              ref={camRef}
              style={StyleSheet.absoluteFill}
              facing={facing}
              flash={flash}
              onCameraReady={() => setReady(true)}
              onMountError={() => setMountError(true)}
            />
            <Animated.View pointerEvents="none" style={[styles.shutterFlash, flashStyle]} />

            <View style={[styles.topBar, { paddingTop: insets.top + space.sm }]}>
              <Pressable
                onPress={() => finish({ ...RESULT, canceled: true })}
                hitSlop={10}
                style={({ pressed }) => [styles.iconBtn, pressed ? styles.pressed : null]}
                accessibilityRole="button"
                accessibilityLabel="Закрыть камеру"
              >
                <Ionicons name="close" size={24} color={color.white} />
              </Pressable>
              <View style={styles.topRight}>
                <Pressable
                  onPress={() => setFlash((f) => (f === 'off' ? 'on' : 'off'))}
                  hitSlop={10}
                  style={({ pressed }) => [styles.iconBtn, pressed ? styles.pressed : null]}
                  accessibilityRole="button"
                  accessibilityState={{ selected: flash === 'on' }}
                  accessibilityLabel={flash === 'on' ? 'Выключить вспышку' : 'Включить вспышку'}
                >
                  <Ionicons
                    name={flash === 'on' ? 'flash' : 'flash-off'}
                    size={21}
                    color={color.white}
                  />
                </Pressable>
                <Pressable
                  onPress={() => setFacing((f) => (f === 'back' ? 'front' : 'back'))}
                  hitSlop={10}
                  style={({ pressed }) => [styles.iconBtn, pressed ? styles.pressed : null]}
                  accessibilityRole="button"
                  accessibilityLabel="Переключить камеру"
                >
                  <Ionicons name="camera-reverse-outline" size={23} color={color.white} />
                </Pressable>
              </View>
            </View>

            <View style={[styles.bottomBar, { paddingBottom: insets.bottom + space.lg }]}>
              <Text style={styles.hint}>
                {ready ? 'Вещь целиком, на ровном фоне — фон уберём сами' : 'Наводим камеру…'}
              </Text>
              <View style={styles.controls}>
                {/* Галерея стоит НА ЭКРАНЕ, а не в диалоге после аварии. Камера — самое хрупкое
                    место этого флоу, и запасной путь обязан быть виден до того, как что-то
                    сломается, а не после. */}
                <Pressable
                  onPress={() => finish({ ...RESULT, canceled: true, toGallery: true })}
                  hitSlop={10}
                  disabled={busy}
                  style={({ pressed }) => [styles.sideBtn, pressed ? styles.pressed : null]}
                  accessibilityRole="button"
                  accessibilityLabel="Выбрать фото из галереи"
                >
                  <Ionicons name="images-outline" size={22} color={color.white} />
                  <Text style={styles.sideText}>Галерея</Text>
                </Pressable>

                <Pressable
                  onPress={() => void shoot()}
                  disabled={!ready || busy}
                  style={({ pressed }) => [
                    styles.shutter,
                    !ready || busy ? styles.shutterOff : null,
                    pressed ? styles.shutterPressed : null,
                  ]}
                  accessibilityRole="button"
                  accessibilityLabel="Снять кадр"
                  accessibilityState={{ disabled: !ready || busy, busy }}
                >
                  <View style={styles.shutterCore} />
                </Pressable>

                {/* Зеркало галереи: держит затвор ровно по центру экрана, а не по центру
                    оставшегося места. Пустое намеренно — третьего действия здесь нет. */}
                <View style={styles.sideBtn} />
              </View>
            </View>
          </>
        )}
      </View>
    </Modal>
  );
});

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.photoBackdrop },
  shutterFlash: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: color.white,
  },

  topBar: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    paddingHorizontal: space.md,
    paddingBottom: space.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    // Лёгкая подложка: белые иконки на светлом кадре (окно, белая стена) иначе пропадают.
    backgroundColor: 'rgba(0,0,0,0.28)',
  },
  topRight: { flexDirection: 'row', gap: space.xs },
  iconBtn: {
    width: 44,
    height: 44,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  pressed: { opacity: 0.6 },

  bottomBar: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingTop: space.md,
    paddingHorizontal: space.md,
    backgroundColor: 'rgba(0,0,0,0.42)',
  },
  hint: {
    ...type.micro,
    color: color.white,
    textAlign: 'center',
    marginBottom: space.md,
    opacity: 0.92,
  },
  controls: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  sideBtn: { width: 76, alignItems: 'center', gap: 2 },
  sideText: { ...type.micro, color: color.white, opacity: 0.92 },

  shutter: {
    width: SHUTTER,
    height: SHUTTER,
    borderRadius: SHUTTER / 2,
    borderWidth: 3,
    borderColor: color.white,
    alignItems: 'center',
    justifyContent: 'center',
  },
  shutterCore: {
    width: SHUTTER - 16,
    height: SHUTTER - 16,
    borderRadius: (SHUTTER - 16) / 2,
    backgroundColor: color.white,
  },
  shutterPressed: { transform: [{ scale: 0.94 }] },
  shutterOff: { opacity: 0.45 },

  errorWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: space.md,
  },
  errorTitle: { ...type.h2, color: color.white, textAlign: 'center' },
  errorBody: {
    ...type.body,
    color: color.white,
    opacity: 0.82,
    textAlign: 'center',
  },
  errorCta: {
    marginTop: space.sm,
    height: 48,
    paddingHorizontal: space.lg,
    borderRadius: radius.btn,
    backgroundColor: color.white,
    alignItems: 'center',
    justifyContent: 'center',
  },
  errorCtaText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  errorGhost: { ...type.body, color: color.white, opacity: 0.75, paddingVertical: space.sm },
});
