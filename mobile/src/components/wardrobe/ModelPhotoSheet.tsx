import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Linking, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { BottomSheetModalProvider } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';

import { ApiClientError } from '../../api/client';
import { setTryOnModelPhoto } from '../../api/wardrobe';
import { pickItemPhotos, shootItemPhoto } from '../../lib/pickItemPhotos';
import { useToast } from '../../store/toast';
import { color, font, space, type } from '../../theme';
import type { TryOnModel } from '../../types/wardrobe';
import { AppToast } from '../ui/AppToast';
import { Button } from '../ui/Button';
import { ConfirmSheet } from '../ui/ConfirmSheet';
import { Img } from '../ui/Img';
import { ModelPhotoGuide } from './ModelPhotoGuide';

/**
 * §3.3: загрузка СВОЕГО фото как постоянной модели примерки.
 *
 * Полноэкранный Modal, а не шторка — тем же приёмом, что `WardrobeCategoryPicker`: внутри
 * прокручиваемая инструкция с примерами, и жесты шторки конфликтовали бы со скроллом.
 *
 * Камера и галерея — равноправно. До этого во всём приложении путь был только через галерею, но
 * фотографии по такой инструкции там взяться неоткуда: единственным реальным путём было бы выйти
 * в системную камеру и вернуться (гейт UX 2026-08-25).
 *
 * ⚠️ Оконное правило (баг 2026-08-27): нативный `Modal` — ОТДЕЛЬНОЕ окно, корневые хосты
 * App.tsx (`AppToast`, `AppDialog`) рисуются ПОД ним. Каждый тост отсюда был невидим, а шторка
 * прав камеры всплывала только после закрытия экрана. Поэтому здесь СВОИ хосты внутри Modal:
 * `BottomSheetModalProvider` + `ConfirmSheet`-ы прав + второй `AppToast` (он чистый подписчик
 * стора, двойной монтаж безопасен — видимый экземпляр всегда один). Глобальный `notifyDialog`
 * из-под нативного Modal звать НЕЛЬЗЯ.
 */

export interface ModelPhotoHandle {
  open: () => void;
}

interface Props {
  /** Пара «так / не так» из `GET /wardrobe/model` → `photo_guide`. Прокидывается насквозь в гид;
   *  необязательна — без неё блок примеров не рисуется, а экран работает. */
  exampleGoodUri?: string;
  exampleBadUri?: string;
  onSaved: (model: TryOnModel) => void;
  /** Ушли из инструкции, ничего не сняв. Инструкция теперь шаг ВНУТРИ выбора модели, поэтому
   *  крестик обязан вернуть к фигурам, а не высадить в гардероб: иначе передумать стоит двух
   *  тапов и догадки, что приглашение в ленте откроет тот же экран. */
  onBack: () => void;
}

export const ModelPhotoSheet = forwardRef<ModelPhotoHandle, Props>(function ModelPhotoSheet(
  { exampleGoodUri, exampleBadUri, onSaved, onBack },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  // Загруженный кадр показывается ОБРАТНО перед тем, как уйти (owner 2026-08-25). Снимок один и
  // живёт дальше: по нему человек увидит все свои образы, и неудачный отравит фичу целиком, а не
  // одну примерку. Без предпросмотра о промахе он узнаёт только из готовой карточки образа —
  // когда рендер уже оплачен.
  const [preview, setPreview] = useState<string | null>(null);
  const showToast = useToast((s) => s.show);
  // Две статичные шторки вместо одной с состоянием: present() не ждёт ре-рендера, и кадра со
  // старым текстом не существует.
  const permOnceSheet = useRef<BottomSheetModal>(null);
  const permBlockedSheet = useRef<BottomSheetModal>(null);

  useImperativeHandle(ref, () => ({ open: () => setVisible(true) }), []);

  const upload = useCallback(
    async (uri: string, name: string, mime: string) => {
      setBusy(true);
      try {
        const model = await setTryOnModelPhoto({ uri, name, type: mime });
        onSaved(model);
        // Показываем то, что реально сохранилось на сервере, а не локальный кадр: обрезка и
        // сжатие происходят на бэке, и предпросмотр обязан показывать их результат.
        setPreview(model.chosen_url ?? uri);
      } catch (e) {
        // Причину показываем, а не глотаем: бэк отвечает человеческим текстом (квота загрузок,
        // размер, гейт согласия), и общая фраза вместо него превращала каждую ошибку в загадку
        // (B-74: диагноз «почему не сохранилось» пришлось собирать по логам сервера).
        showToast(
          e instanceof ApiClientError && e.message
            ? e.message
            : 'Не получилось сохранить фото. Попробуй ещё раз.',
        );
      } finally {
        setBusy(false);
      }
    },
    [onSaved, showToast],
  );

  const onShoot = useCallback(async () => {
    const shot = await shootItemPhoto();
    if (shot.denied) {
      // Отказ объясняем шторкой ВНУТРИ этого окна (см. оконное правило в докстринге) и даём
      // выход, а не только объяснение — зеркало проверенного флоу AddWardrobeSheet: из тупика
      // «система больше не спросит» ведут настройки, из мягкого отказа — галерея.
      (shot.denied === 'blocked' ? permBlockedSheet : permOnceSheet).current?.present();
      return;
    }
    if (shot.tooBig) {
      showToast('Кадр слишком тяжёлый. Попробуй ещё раз.');
      return;
    }
    if (shot.photo) await upload(shot.photo.uri, shot.photo.name, shot.photo.type);
  }, [showToast, upload]);

  const onPickFromGallery = useCallback(async () => {
    const res = await pickItemPhotos(1);
    if (res.skippedBig) {
      showToast('Фото слишком тяжёлое. Выбери другое.');
      return;
    }
    const photo = res.photos[0];
    if (!photo) {
      // Выбор был, а кадра нет (не прочитался/перекодирование упало) — раньше этот путь молчал,
      // и «выбрала фото — ничего не произошло» выглядело как сломанная кнопка (баг 2026-08-27).
      if (!res.canceled) showToast('Не получилось открыть фото. Выбери другое.');
      return;
    }
    await upload(photo.uri, photo.name, photo.type);
  }, [showToast, upload]);

  return (
    <Modal visible={visible} animationType="slide" onRequestClose={() => setVisible(false)}>
      {/* Свой gesture-root и провайдер шторок: нативный Modal — отдельное окно, и на Android
          жесты RNGH (свайп шторки, тап по бэкдропу) без ВНУТРЕННЕГО GestureHandlerRootView в нём
          глухи; gorhom-портал тоже обязан жить в этом окне, иначе шторки уедут в корневое и
          станут невидимыми (оконное правило в докстринге). */}
      <GestureHandlerRootView style={styles.gestureRoot}>
      <BottomSheetModalProvider>
      <View style={[styles.root, { paddingTop: insets.top + 4 }]}>
        <View style={styles.topBar}>
          <Pressable
            onPress={() => {
              setVisible(false);
              // Из предпросмотра назад к фигурам не отправляем: фото уже сохранено, и человек
              // просто закрывает готовый результат.
              if (!preview) onBack();
              setPreview(null);
            }}
            style={styles.iconBtn}
            accessibilityRole="button"
            accessibilityLabel="Закрыть"
          >
            <Ionicons name="close" size={22} color={color.ink} />
          </Pressable>
          <Text style={styles.title}>{preview ? 'Как получилось' : 'Своё фото'}</Text>
          <View style={styles.iconBtn} />
        </View>
        {preview ? (
          <View style={styles.preview}>
            {/* Кадр во всю доступную высоту: смотреть надо именно на него, а решение «подходит
                или переснять» принимается глазами, а не по подписи. */}
            <Img uri={preview} style={styles.previewImg} contentFit="contain" />
            <View style={[styles.previewBar, { paddingBottom: insets.bottom + space.md }]}>
              <Text style={styles.previewHint}>
                Вот так ты будешь видеть свои образы. Заменить можно когда угодно.
              </Text>
              <Button
                label="Подходит"
                onPress={() => {
                  setPreview(null);
                  setVisible(false);
                  showToast('Готово, образы будут на тебе');
                }}
              />
              <Pressable
                onPress={onShoot}
                disabled={busy}
                style={({ pressed }) => [styles.retake, pressed || busy ? styles.pressed : null]}
                accessibilityRole="button"
                accessibilityLabel="Сфотографироваться заново"
              >
                <Text style={styles.retakeText}>Переснять</Text>
              </Pressable>
            </View>
          </View>
        ) : (
          <ModelPhotoGuide
            exampleGoodUri={exampleGoodUri}
            exampleBadUri={exampleBadUri}
            bottomInset={insets.bottom}
            onShoot={onShoot}
            onPickFromGallery={onPickFromGallery}
            busy={busy}
          />
        )}
      </View>
      <ConfirmSheet
        ref={permBlockedSheet}
        title="Нет доступа к камере"
        body="Телефон больше не спросит про камеру — доступ включается в настройках. Или добавь фото из галереи."
        primaryLabel="Открыть настройки"
        onConfirm={() => {
          permBlockedSheet.current?.dismiss();
          void Linking.openSettings();
        }}
        busy={false}
        cancelLabel="Из галереи"
        onCancel={() => void onPickFromGallery()}
      />
      {/* Мягкий отказ: система спросит снова сама при следующем тапе. Переспрашивать вторым
          окном подряд — травля; предлагаем галерею одним тапом (паттерн AddWardrobeSheet). */}
      <ConfirmSheet
        ref={permOnceSheet}
        title="Нужен доступ к камере"
        body="Без него фото не снять. При следующей попытке телефон спросит ещё раз — или выбери фото из галереи."
        primaryLabel="Выбрать из галереи"
        onConfirm={() => {
          permOnceSheet.current?.dismiss();
          void onPickFromGallery();
        }}
        busy={false}
        cancelLabel="Не сейчас"
      />
      {/* Второй экземпляр тост-хоста: без него «не получилось сохранить» и «фото тяжёлое»
          рисовались под этим окном, то есть в никуда. */}
      <AppToast chipAware={false} />
      </BottomSheetModalProvider>
      </GestureHandlerRootView>
    </Modal>
  );
});

const styles = StyleSheet.create({
  gestureRoot: { flex: 1 },
  root: { flex: 1, backgroundColor: color.bg },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: space.gutter,
    paddingBottom: space.sm,
  },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  title: { flex: 1, textAlign: 'center', fontFamily: font.semibold, fontSize: 17, color: color.ink },

  preview: { flex: 1 },
  previewImg: { flex: 1, marginHorizontal: space.gutter },
  previewBar: { paddingHorizontal: space.gutter, paddingTop: space.md, gap: space.sm },
  previewHint: { ...type.micro, color: color.muted, textAlign: 'center' },
  // «Переснять» — не мелкая ссылка: промах кадра здесь стоит дороже лишнего тапа, и уйти назад
  // должно быть так же легко, как согласиться.
  retake: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  retakeText: { ...type.label, color: color.primaryDeep },
  pressed: { opacity: 0.6 },
});
