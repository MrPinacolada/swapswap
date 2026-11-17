import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Image, Linking, Modal, Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { BottomSheetModalProvider } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';

import { ApiClientError } from '../../api/client';
import { deleteModelPhoto } from '../../api/style';
import { grantTryonConsent } from '../../api/users';
import { setTryOnModelPhoto } from '../../api/wardrobe';
import { track } from '../../lib/telemetry';
import { pickItemPhotos, shootItemPhoto } from '../../lib/pickItemPhotos';
import type { PhotoFile } from '../../types/photo';
import { useToast } from '../../store/toast';
import { color, font, radius, space, type } from '../../theme';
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
  /** Волна 3 (5.7): у неё своё фото — внизу «Удалить фото» с подтверждением. Фигура после
   *  удаления — готовая по размеру; новая модель приходит сюда. */
  canDelete?: boolean;
  onDeleted?: (model: TryOnModel) => void;
  /** Ушли из инструкции, ничего не сняв. Инструкция теперь шаг ВНУТРИ выбора модели, поэтому
   *  крестик обязан вернуть к фигурам, а не высадить в гардероб: иначе передумать стоит двух
   *  тапов и догадки, что приглашение в ленте откроет тот же экран. */
  onBack: () => void;
  /** Фото для примерки (не для лица на коллаже): на шторке строка о получателе, после загрузки —
   *  явное согласие «Примерять образы на моём фото» (security 17.11, H-1). */
  forTryon?: boolean;
}

export const ModelPhotoSheet = forwardRef<ModelPhotoHandle, Props>(function ModelPhotoSheet(
  { exampleGoodUri, exampleBadUri, onSaved, onBack, canDelete = false, onDeleted, forTryon = false },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  // Кандидат в модели: ЛОКАЛЬНЫЙ кадр до какой-либо загрузки. Снимок один и живёт дальше —
  // по нему человек увидит все свои образы, поэтому предпросмотр обязателен (owner 2026-08-25).
  // Сохранение — ТОЛЬКО по «Подходит» (owner 2026-08-27): раньше кадр уезжал на бэк прямо при
  // выборе, и «Переснять» + закрытие всё равно оставляли его моделью — а отменить нельзя, бэк
  // удаляет прежний кадр при заливке нового. Отсюда же и локальность превью: серверный результат
  // показывать нечего, пока не подтверждено; бэк лишь ресайзит и чистит EXIF, картинка та же.
  // Источник помним, чтобы «переснять» вело в камеру, а «выбрать другое» — в галерею: это два
  // разных пути исправления, и слепить их в одну кнопку — заставить галерейного человека идти
  // через камеру (owner 2026-08-27).
  const [pending, setPending] = useState<{ photo: PhotoFile; source: 'camera' | 'gallery' } | null>(
    null,
  );
  // Пропорция кандидата и размер зоны предпросмотра — чтобы посчитать рамку ТОЧНО по кадру.
  // Радиус обязан скруглять само фото (owner 2026-08-27): и «радиус на Img», и «рамка с фоном»
  // оставляли прямые углы либо серые поля, потому что contain-кадр не совпадает с вьюхой. Точная
  // подгонка убирает сам зазор, вместе с которым исчезают обе проблемы.
  const [photoRatio, setPhotoRatio] = useState<number | null>(null);
  const [previewBox, setPreviewBox] = useState<{ w: number; h: number } | null>(null);

  useEffect(() => {
    if (pending == null) {
      setPhotoRatio(null);
      return;
    }
    let dead = false;
    Image.getSize(
      pending.photo.uri,
      (w, h) => {
        if (!dead && w > 0 && h > 0) setPhotoRatio(w / h);
      },
      () => {
        if (!dead) setPhotoRatio(3 / 4); // кадр не измерился — портретный дефолт, не блокируем
      },
    );
    return () => {
      dead = true;
    };
  }, [pending]);
  const showToast = useToast((s) => s.show);
  // Две статичные шторки вместо одной с состоянием: present() не ждёт ре-рендера, и кадра со
  // старым текстом не существует.
  const permOnceSheet = useRef<BottomSheetModal>(null);
  const permBlockedSheet = useRef<BottomSheetModal>(null);
  const deleteSheet = useRef<BottomSheetModal>(null);
  const [deleting, setDeleting] = useState(false);

  // «Удалить моё фото» (волна 3, 5.7, legal 20.10): фото тела, кадры кэша и кадры примерок на
  // нём уходят сразу; образы остаются без кадра; идущая примерка на нём останавливается.
  const removePhoto = useCallback(async () => {
    setDeleting(true);
    try {
      const model = (await deleteModelPhoto()) as TryOnModel;
      track('client:tryon_photo_delete', {});
      deleteSheet.current?.dismiss();
      setVisible(false);
      onDeleted?.(model);
      showToast('Фото удалено');
    } catch {
      showToast('Не получилось удалить фото. Попробуй ещё раз.');
    } finally {
      setDeleting(false);
    }
  }, [onDeleted, showToast]);

  useImperativeHandle(ref, () => ({ open: () => setVisible(true) }), []);

  const confirm = useCallback(async () => {
    if (pending == null) return;
    setBusy(true);
    try {
      const model = await setTryOnModelPhoto(pending.photo);
      if (forTryon) {
        // Фото уже сохранено: сбой согласия не повод показывать ошибку и грузить фото повторно с
        // новой платной проверкой — включить примерку можно в «Данных и приватности» (tester 17.11).
        await grantTryonConsent(Platform.OS).catch(() => undefined);
      }
      onSaved(model);
      setPending(null);
      setVisible(false);
      showToast('Готово, образы будут на тебе');
    } catch (e) {
      // Причину показываем, а не глотаем: бэк отвечает человеческим текстом (квота загрузок,
      // размер, гейт согласия), и общая фраза вместо него превращала каждую ошибку в загадку
      // (B-74/B-75: диагноз «почему не сохранилось» пришлось собирать по логам сервера).
      showToast(
        e instanceof ApiClientError && e.message
          ? e.message
          : 'Не получилось сохранить фото. Попробуй ещё раз.',
      );
    } finally {
      setBusy(false);
    }
  }, [pending, onSaved, showToast, forTryon]);

  const onShoot = useCallback(async () => {
    const shot = await shootItemPhoto();
    if (shot.denied) {
      // Отказ объясняем шторкой ВНУТРИ этого окна (см. оконное правило в докстринге) и даём
      // выход, а не только объяснение — зеркало проверенного флоу AddWardrobeSheet: из тупика
      // «система больше не спросит» ведут настройки, из мягкого отказа — галерея.
      (shot.denied === 'blocked' ? permBlockedSheet : permOnceSheet).current?.present();
      return;
    }
    if (shot.failed) {
      // Камера не открылась вовсе. Молчать тут нельзя: тап по «Снять фото» выглядел бы сломанной
      // кнопкой. Выход рядом — кнопка галереи стоит в этом же окне.
      showToast('Камера не открылась. Можно выбрать фото из галереи');
      return;
    }
    if (shot.tooBig) {
      showToast('Кадр слишком тяжёлый. Попробуй ещё раз.');
      return;
    }
    if (shot.photo) setPending({ photo: shot.photo, source: 'camera' });
  }, [showToast]);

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
    setPending({ photo, source: 'gallery' });
  }, [showToast]);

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
              // До «Подходит» ничего не сохранено, поэтому закрытие — всегда отмена: кандидат
              // выбрасывается, человек возвращается к фигурам. Раньше кадр к этому моменту уже
              // был моделью, и «закрыл = применилось» ловилось как баг (owner 2026-08-27).
              setVisible(false);
              onBack();
              setPending(null);
            }}
            disabled={busy}
            style={styles.iconBtn}
            accessibilityRole="button"
            accessibilityLabel="Закрыть"
          >
            <Ionicons name="close" size={22} color={color.ink} />
          </Pressable>
          <Text style={styles.title}>{pending ? 'Как получилось' : 'Своё фото'}</Text>
          <View style={styles.iconBtn} />
        </View>
        {pending ? (
          <View style={styles.preview}>
            {/* Кадр во всю доступную высоту: смотреть надо именно на него, а решение «подходит
                или переснять» принимается глазами, а не по подписи. */}
            {/* Рамка считается ровно по кадру (см. комментарий у photoRatio): никаких полей,
                радиус скругляет углы самой фотографии. До замера кадра и лейаута — пусто, это
                единицы миллисекунд. */}
            <View
              style={styles.previewBox}
              onLayout={(e) => {
                const { width, height } = e.nativeEvent.layout;
                setPreviewBox({ w: width, h: height });
              }}
            >
              {photoRatio != null && previewBox != null ? (
                <View
                  style={[
                    styles.previewFrame,
                    {
                      width: Math.min(previewBox.w, previewBox.h * photoRatio),
                      height: Math.min(previewBox.h, previewBox.w / photoRatio),
                    },
                  ]}
                >
                  <Img uri={pending.photo.uri} style={styles.previewImg} contentFit="cover" />
                </View>
              ) : null}
            </View>
            <View style={[styles.previewBar, { paddingBottom: insets.bottom + space.md }]}>
              {forTryon ? (
                <Text style={styles.recipient}>
                  Фото уходит в fashn.ai (США) только для примерки, просим не учить на нём модели.
                </Text>
              ) : null}
              <Button
                label="Подходит"
                onPress={() => void confirm()}
                loading={busy}
                disabled={busy}
              />
              {/* Вторая кнопка ведёт ТУДА, ОТКУДА кадр пришёл: галерейному человеку нечего
                  делать в камере — у него уже есть фото, просто не это. */}
              <Pressable
                onPress={pending.source === 'camera' ? onShoot : () => void onPickFromGallery()}
                disabled={busy}
                style={({ pressed }) => [styles.retake, pressed || busy ? styles.pressed : null]}
                accessibilityRole="button"
                accessibilityLabel={
                  pending.source === 'camera' ? 'Сфотографироваться заново' : 'Выбрать другое фото'
                }
              >
                <Text style={styles.retakeText}>
                  {pending.source === 'camera' ? 'Переснять' : 'Выбрать другое'}
                </Text>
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
        {canDelete && pending == null ? (
          <Pressable
            onPress={() => deleteSheet.current?.present()}
            style={[styles.delete, { marginBottom: insets.bottom + space.sm }]}
            accessibilityRole="button"
          >
            <Text style={styles.deleteText}>Удалить фото</Text>
          </Pressable>
        ) : null}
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
      <ConfirmSheet
        ref={deleteSheet}
        title="Удалить твоё фото?"
        body={
          // Волна 7 (холст v111): видео и одиночные примерки тоже уходят; фигура — силуэтом.
          'Удалю фото, кадры и видео примерок на нём. Образы останутся, будут на готовой фигуре ' +
          'по твоему силуэту.'
        }
        note="Примерка, которая идёт, остановится. Новое фото можно добавить в любой момент."
        primaryLabel="Удалить фото"
        onConfirm={() => void removePhoto()}
        busy={deleting}
        cancelLabel="Оставить"
        quietCancel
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
  recipient: { marginBottom: 10, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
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
  previewBox: {
    flex: 1,
    marginHorizontal: space.gutter,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Радиус — тот же, что у карточек фигур и героя примерки. Размер приходит инлайном: рамка
  // всегда совпадает с кадром, cover здесь эквивалентен contain и ничего не режет.
  previewFrame: { borderRadius: radius.lg, overflow: 'hidden' },
  previewImg: { width: '100%', height: '100%' },
  previewBar: { paddingHorizontal: space.gutter, paddingTop: space.md, gap: space.sm },
  // «Переснять» — не мелкая ссылка: промах кадра здесь стоит дороже лишнего тапа, и уйти назад
  // должно быть так же легко, как согласиться.
  retake: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  delete: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  deleteText: { fontFamily: font.regular, fontSize: 14, color: color.muted },
  retakeText: { ...type.label, color: color.primaryDeep },
  pressed: { opacity: 0.6 },
});
