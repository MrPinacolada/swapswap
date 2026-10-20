import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { ActivityIndicator, Image, Linking, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import type { PhotoFile } from '../../api/items';
import { detectVision } from '../../api/vision';
import type { VisualAttrs } from '../../api/vision';
import { getFavoriteEntries } from '../../api/favorites';
import { NEW_ACCENT } from '../../lib/newAccent';
import { track } from '../../lib/telemetry';
import { addOwnWardrobeItem, getWardrobeCategories } from '../../api/wardrobe';
import { nativeCameraAvailable } from '../../lib/nativeCamera';
import {
  cameraAccess,
  NO_SHOT,
  pickItemPhotos,
  rotateJpeg,
  shootItemPhoto,
} from '../../lib/pickItemPhotos';
import {
  BUCKET_LABEL,
  collapseToBucket,
  favoriteImportCandidates,
  favoriteImportRows,
  type WardrobePickerBucket,
} from '../../lib/wardrobe';
import { confirmDialog, notifyDialog } from '../../store/dialog';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type {
  WardrobeCustomCategory,
  WardrobeItem,
  WardrobeWarmth,
} from '../../types/wardrobe';
import { Button } from '../ui/Button';
import { ItemCamera, type ItemCameraHandle } from './ItemCamera';
import { WardrobeCategoryPicker } from './WardrobeCategoryPicker';

/** Чем открывают шторку. `bucket` — предвыбор категории в пикере, `source` — сразу запустить
 *  нужный путь выбора кадра, минуя вопрос «галерея или камера». */
export interface AddWardrobeOpenOpts {
  bucket?: WardrobePickerBucket;
  source?: 'gallery' | 'camera';
}

/** Как запущен выбор кадра. `auto` — шторку открыли СРАЗУ на источнике (плитка пустого шкафа), и
 *  сама по себе она человеку не нужна: она лишь довозит до галереи или камеры. Отсюда разное
 *  поведение на пустых руках — см. `pick`. */
interface SourceRun {
  auto?: boolean;
}

export interface AddWardrobeHandle {
  /** §3.3: `bucket` предвыбирает категорию в пикере. Нужен приглашению «не хватает вещей
   * в категории „Низ"»: назвать группу и открыть общую шторку без прицела — это микро-версия
   * того же обмана, что обещание, которое система не выполняет (гейт UX 2026-08-25).
   *
   * Голый бакет строкой принимается по-прежнему — так зовут приглашения из ленты «Сегодня»;
   * объект добавлен «Витриной» (§5): плитки-источника на пустом шкафу открывают галерею или
   * камеру ОДНИМ тапом. */
  open: (arg?: WardrobePickerBucket | AddWardrobeOpenOpts) => void;
}

/** Заглушка партии: локальное фото уже на руках — сетка показывает его сразу, не дожидаясь
 *  сервера (owner 2026-08-14: «сразу показывать гардероб со stub-карточками»). */
export interface BatchStub {
  key: string;
  uri: string;
}

interface Props {
  /** Called with each freshly-added garment so the grid can prepend it (batch-friendly). */
  onAdded: (item: WardrobeItem) => void;
  /** Батч §3.1: партия стартовала — сетка НЕМЕДЛЕННО показывает заглушки с локальными фото.
   * Одним обновлением: первая версия батча копила всё до конца, и на пустом шкафу человек
   * смотрел на empty-state с тостом «Добавляем: 8…» — «не прикольно» (owner). */
  onBatchStart: (stubs: BatchStub[]) => void;
  /** Вещь партии создана — её заглушка превращается в настоящую плитку НА СВОЁМ МЕСТЕ.
   * Позиции стабильны (заглушки расходуются с головы), сетка не перестраивается — рябь
   * первой версии шла именно от восьми prepend'ов подряд. */
  onBatchProgress: (key: string, item: WardrobeItem) => void;
  /** Вещь партии не создалась — заглушка тихо уходит, итог скажет тост. */
  onBatchFail: (key: string) => void;
  /** Партия завершена: экран переливает вещи из слотов в основной список одним обновлением.
   * До этого момента ключи ячеек НЕ меняются — грид не перестраивается между стадиями
   * «запрос к детекту» и «вырезка фона» (owner 2026-08-14: «начал грид перестраиваться»). */
  onBatchEnd: () => void;
  /** Optional «Из „Мои вещи"» switch: dismisses this sheet and hands over to the import flow.
   * Rendered only until a photo is picked (owner 2026-07-23: ONE entry button, both paths inside). */
  onImportPress?: () => void;
  /** D-94: полка создана из пикера этой шторки — экран дописывает её в свой фильтр-бар. */
  onCategoryCreated?: (cat: WardrobeCustomCategory) => void;
}

/** Потолок одного захода мультивыбора. Не лимит шкафа (его держит сервер), а размер партии:
 *  больше десяти вещей за проход — это уже очередь детект-вызовов на минуту с лишним. */
const BATCH_CAP = 10;

/** Коды, на которых партию надо ОБОРВАТЬ, а не доедать: следующие кадры упрутся в то же самое.
 *  Каждая лишняя итерация — это ещё и vision-вызов из дневной квоты детекта ради вещи, которую
 *  сервер всё равно не примет (security review 2026-08-19). Текст причины берём серверный: он
 *  знает фактические числа («уже 50 своих вещей») и формулировку, согласованную с бэком. */
const BATCH_STOP_CODES: ReadonlySet<string> = new Set([
  // D-142: `wardrobe_full` убран — потолка размера шкафа больше нет, сервер этот код не шлёт.
  // Единственный стоп-код размера теперь дневная квота ниже.
  'account_banned', // D-22: временный бан закрывает ручку загрузки целиком (403)
  'wardrobe_upload_quota_exceeded', // дневной кап загрузок в гардероб исчерпан (429)
  // Аккаунт удалён (403). Клиент на этом коде и так разлогинивает глобально (api/client.ts), но
  // без остановки цикл успевал добить оставшиеся кадры в уже мёртвую сессию (ревью 2026-08-20).
  'account_deleted',
]);

/**
 * Quick-add an OWN garment (wardrobe.md §5): photo → 4-bucket tag → title, with «Добавить и ещё»
 * for the batch loop. D-67 auto-detect (flow='wardrobe') prefills the EMPTY untouched title and
 * pre-highlights a chip; the stored group_key keeps the fine 10-value when auto-detect is confident
 * (a dress keeps its identity) — a manual chip tap overrides down to the coarse bucket.
 *
 * §3.1 ядра (гейты 2026-08-14): пикер отдаёт до BATCH_CAP кадров. Один кадр — прежний одиночный
 * флоу с чипами и названием. Несколько — БАТЧ: грид-превью и одна кнопка «Добавить все», после
 * которой шторка закрывается, а вещи по одной приземляются на сетку гардероба со своей
 * PENDING-церемонией вырезки фона — никакого блокирующего экрана. Категорию и название каждой
 * пытается угадать детект; промах падает в «Другое», поправить можно чипом в карточке вещи.
 */
export const AddWardrobeSheet = forwardRef<AddWardrobeHandle, Props>(function AddWardrobeSheet(
  { onAdded, onBatchStart, onBatchProgress, onBatchFail, onBatchEnd, onImportPress, onCategoryCreated },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const cameraRef = useRef<ItemCameraHandle>(null);
  const showToast = useToast((s) => s.show);

  const [photo, setPhoto] = useState<PhotoFile | null>(null);
  // Батч §3.1: два и больше кадров из одного захода пикера. Взаимоисключим с `photo`.
  const [batch, setBatch] = useState<PhotoFile[]>([]);
  const [title, setTitle] = useState('');
  const [detected, setDetected] = useState<string | null>(null); // fine D-67 group (10-value)
  // D-94: полка, которую предложил детект (Haiku сматчил по смыслу).
  const [detectedCustom, setDetectedCustom] = useState<number | null>(null);
  // D-118: утепление из того же ответа детекта. Экранного элемента у него пока нет намеренно —
  // ось едет с распознавания, а ручная правка это отдельный кусок UI (wardrobe-core.md §3.2).
  const [detectedWarmth, setDetectedWarmth] = useState<WardrobeWarmth | null>(null);
  // B-77 этап 2: атомик из того же ответа детекта. Сервер сверяет его с итоговой группой сам
  // (ручная правка группы поверх детекта роняет атомик там, а не 422-ит запрос).
  const [detectedCategory, setDetectedCategory] = useState<string | null>(null);
  // §12.2: визуальные оси из того же ответа. Шторка их придерживает НЕПРОЗРАЧНО (ни UI, ни
  // разбора) и эхом отправляет при создании — сервер перевалидирует блок сам.
  const [detectedAttrs, setDetectedAttrs] = useState<VisualAttrs | null>(null);
  // Ручной выбор в пикере: бакет ИЛИ полка. null = верим детекту.
  // §3.3: подсказка от приглашения «не хватает Низа». Слабее и детекта, и ручного выбора —
  // работает только когда сказать нечего ни тому, ни другому.
  const [suggested, setSuggested] = useState<WardrobePickerBucket | null>(null);
  const [override, setOverride] = useState<
    { bucket: WardrobePickerBucket } | { customId: number } | null
  >(null);
  const [detecting, setDetecting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [rotating, setRotating] = useState(false);
  /** D-115: источник ОДИНОЧНОГО кадра. Батч всегда 'batch', его помнить незачем. */
  const [photoSource, setPhotoSource] = useState<'camera' | 'gallery_single'>('gallery_single');
  // D-94: полки юзера — для пикера и подписи селекта; рефетч на каждое открытие шторки.
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  // 2.0 («+ Вещь», холст `AddSheet`): сколько сохранённого можно перенести в Шкаф.
  const [savedCount, setSavedCount] = useState<number | null>(null);
  const titleTouched = useRef(false);
  const detectSeq = useRef(0);
  const detectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Эффективная категория: ручной выбор > полка от детекта > бакет от детекта. Бакет может быть
  // и sentinel-OTHER (промах детекта, напр. сумка без полки) — выбрать его руками нельзя, но
  // добавить вещь с ним можно, как раньше.
  const selCustomId =
    override != null
      ? 'customId' in override
        ? override.customId
        : null
      : detectedCustom;
  const selBucket =
    override != null
      ? 'bucket' in override
        ? override.bucket
        : null
      : detectedCustom != null
        ? null
        : (collapseToBucket(detected) ?? suggested);
  const selLabel =
    selCustomId != null
      ? (customs.find((c) => c.id === selCustomId)?.name ?? null)
      : selBucket != null
        ? BUCKET_LABEL[selBucket]
        : null;

  const reset = useCallback(() => {
    setPhoto(null);
    setBatch([]);
    setTitle('');
    setDetected(null);
    setDetectedCustom(null);
    setDetectedWarmth(null);
    setDetectedCategory(null);
    setDetectedAttrs(null);
    setOverride(null);
    setSuggested(null);
    setDetecting(false);
    setBusy(false);
    setPickerOpen(false);
    titleTouched.current = false;
    detectSeq.current += 1;
    if (detectTimer.current) clearTimeout(detectTimer.current);
  }, []);

  const dismiss = useCallback(() => sheet.current?.dismiss(), []);

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );

  const runDetect = useCallback((p: PhotoFile) => {
    const seq = (detectSeq.current += 1);
    setDetecting(true);
    if (detectTimer.current) clearTimeout(detectTimer.current);
    detectTimer.current = setTimeout(() => {
      if (detectSeq.current === seq) setDetecting(false);
    }, 6000);
    detectVision(p, 'wardrobe')
      .then((res) => {
        if (detectSeq.current !== seq) return;
        if (res.group_key) setDetected(res.group_key);
        if (res.custom_category_id != null) setDetectedCustom(res.custom_category_id);
        if (res.warmth) setDetectedWarmth(res.warmth);
        if (res.category_key) setDetectedCategory(res.category_key);
        // §12.2: пустой блок не придерживаем (и старый бэк без поля — тоже): слать нечего.
        if (res.visual_attrs && Object.keys(res.visual_attrs).length > 0) {
          setDetectedAttrs(res.visual_attrs);
        }
        const suggested = res.title;
        if (suggested) {
          setTitle((prev) => (!titleTouched.current && prev.trim() === '' ? suggested : prev));
        }
      })
      .catch(() => undefined) // best-effort: server fails-to-empty, user fills manually
      .finally(() => {
        if (detectSeq.current === seq) setDetecting(false);
      });
  }, []);

  const pick = useCallback(
    async (opts?: SourceRun) => {
      const { photos, skippedBig, canceled } = await pickItemPhotos(BATCH_CAP);
      if (canceled) {
        // Шторку в этом заходе открыли ТОЛЬКО чтобы довести до галереи — вопрос «откуда кадр» был
        // задан и отвечен ещё плиткой на пустом шкафу. Вернуться из галереи с пустыми руками и
        // упереться в шторку с тремя кнопками значит получить тот же вопрос второй раз, уже после
        // отказа на него отвечать (owner 2026-09-11: «наверное не надо открывать шторку»).
        // Ручной заход (кнопка ВНУТРИ шторки) закрывать нельзя: там шторка — исходная точка,
        // человек в ней стоял до галереи и должен остаться после.
        if (opts?.auto) dismiss();
        return;
      }
      if (photos.length === 0) {
        void notifyDialog({
          title: skippedBig ? 'Фото слишком большие' : 'Не получилось открыть фото',
          body: skippedBig ? 'Нужны фото до 8 МБ.' : 'Попробуй другие.',
        });
        return;
      }
      if (skippedBig) showToast('Кадры больше 8 МБ пропущены');
      const single = photos.length === 1 ? photos[0] : null;
      // Источник разводим на три значения, а не два: партия из галереи и одиночный кадр — разные
      // пути в коде и разное поведение, под одним ярлыком «галерея» число не прочитать.
      track('client:tap', {
        target: 'wardrobe_add_photo',
        source: single ? 'gallery_single' : 'batch',
      });
      if (single) {
        // Одиночный флоу: селект категории, название, детект на выбранном кадре. «Заменить фото»
        // сбрасывает подсказки ПРОШЛОГО кадра (ревью: детект нового мог fail-to-empty, и старая
        // категория/название прилипали к чужому фото); руками введённое название сохраняем.
        setBatch([]);
        setPhotoSource('gallery_single');
        setPhoto(single);
        setDetected(null);
        setDetectedCustom(null);
        setDetectedWarmth(null);
        setDetectedCategory(null);
        setDetectedAttrs(null);
        setOverride(null);
        if (!titleTouched.current) setTitle('');
        runDetect(single); // D-67 on the picked photo
      } else {
        setPhoto(null);
        setBatch(photos);
      }
    },
    [runDetect, showToast, dismiss],
  );

  /** Один кадр камерой (D-115). Дальше — тот же одиночный флоу, что у выбранного из галереи:
   *  детект, шкаф, название. Отдельной формы у камеры нет намеренно — быстрый ввод не должен
   *  превращаться в анкету. */
  const shoot = useCallback(
    async (opts?: SourceRun) => {
      // Чья камера снимает — решает СБОРКА, а не человек и не настройка. Есть нативная часть
      // (линия 0.1.1) — снимаем сами и видим свои ошибки; нет (0.1.0) — уходим в системную, как
      // жили раньше. Ветка ровно одна на сборку: два пути съёмки, доступные одновременно, — это
      // два набора текстов и состояний, которые неизбежно разъедутся (T-15).
      const { photo: shot, denied, tooBig, canceled, failed, toGallery } = nativeCameraAvailable
        ? await (cameraRef.current?.capture() ??
            Promise.resolve({ photo: null, ...NO_SHOT, failed: true, toGallery: false }))
        : { ...(await shootItemPhoto()), toGallery: false };
      // Исход камеры — отдельным событием. Успех и так виден по `wardrobe_add_photo`, а вот отказы
      // и аварии запуска до сих пор не считались нигде: жалоба «камера не открывается» приходила
      // словами одного человека, и понять, это одно устройство или каждый десятый, было нечем.
      track('client:wardrobe_add_camera', {
        // Какая камера снимала — часть исхода, а не деталь реализации: без этого нельзя будет
        // сказать, стало ли на 0.1.1 лучше, чем на системной.
        own: nativeCameraAvailable,
        outcome: failed
          ? 'failed'
          : denied != null
            ? `denied_${denied}`
            : toGallery
              ? 'to_gallery'
              : canceled
                ? 'canceled'
                : tooBig
                  ? 'too_big'
                  : shot
                    ? 'shot'
                    : 'unreadable',
      });
      // Человек сам ушёл в галерею с экрана камеры. Это не отмена: он продолжает заводить вещь,
      // просто другим путём, и шторку в авто-заходе закрывать нельзя — она ему сейчас нужна.
      if (toGallery) {
        void pick(opts);
        return;
      }
      if (canceled) {
        if (opts?.auto) dismiss(); // см. тот же разбор в `pick`
        return;
      }
      // Авария запуска — ещё не диагноз. Между нашим запросом доступа и запуском камеры разрешение
      // могло уйти: его отзывают руками, Android снимает его сам у давно не открывавшихся
      // приложений, прошивка держит свой слой поверх системного. Поэтому перед тем, как сказать
      // «камера занята», спрашиваем систему заново — и если доступа нет, ведём в настройки, а не
      // советуем перезагрузить телефон, который тут ни при чём (owner 2026-09-11).
      const access = failed ? await cameraAccess() : 'granted';
      const gate = access === 'granted' || access === 'unknown' ? denied : access;
      if (gate === 'blocked') {
        // Тупик: система больше не спросит. Единственный выход — настройки, и его надо ДАТЬ,
        // а не сообщить о проблеме и оставить человека с ней наедине.
        const go = await confirmDialog({
          title: 'Нет доступа к камере',
          body: 'Телефон больше не спросит про камеру — доступ включается в настройках. Или добавь фото из галереи.',
          confirmLabel: 'Открыть настройки',
          cancelLabel: 'Из галереи',
          danger: false,
        });
        // В настройки уходим — шторку ОСТАВЛЯЕМ открытой даже в авто-заходе: человек вернётся из
        // системного экрана с включённым доступом, и ему нужна кнопка под пальцем, а не пустой шкаф.
        if (go) void Linking.openSettings();
        else void pick(opts);
        return;
      }
      if (gate === 'once') {
        // Отказ, который система разрешает переспросить (Android до «больше не спрашивать»).
        // Переспрашивать тут же, вторым системным окном подряд, — травля: человек только что
        // сказал «нет». Система спросит СНОВА сама, при следующем тапе по «Снять фото», — и это
        // и есть «переспрашивать, когда надо». А прямо сейчас человеку нужен не спор о доступе,
        // а способ всё-таки завести вещь, поэтому предлагаем галерею одним тапом.
        const toGallery = await confirmDialog({
          title: 'Нужен доступ к камере',
          body: 'Без него снять вещь не получится. Можно добавить фото из галереи.',
          confirmLabel: 'Выбрать из галереи',
          cancelLabel: 'Не сейчас',
          danger: false,
        });
        if (toGallery) void pick(opts);
        else if (opts?.auto) dismiss();
        return;
      }
      if (failed) {
        // Доступ есть (только что переспросили), а камера всё равно не поднялась. Человеку тут
        // нужен не диагноз, а способ всё-таки завести вещь.
        const toGallery = await confirmDialog({
          title: 'Камера не открылась',
          body: 'Похоже, её держит другое приложение или она недоступна прямо сейчас. Обычно помогает перезапуск телефона. А вещь можно добавить из галереи.',
          confirmLabel: 'Выбрать из галереи',
          cancelLabel: 'Не сейчас',
          danger: false,
        });
        if (toGallery) void pick(opts);
        else if (opts?.auto) dismiss();
        return;
      }
      if (tooBig || !shot) {
        void notifyDialog({
          title: tooBig ? 'Кадр слишком большой' : 'Не получилось снять',
          body: tooBig ? 'Нужен кадр до 8 МБ.' : 'Попробуй ещё раз.',
        });
        return;
      }
      track('client:tap', { target: 'wardrobe_add_photo', source: 'camera' });
      setBatch([]);
      setPhotoSource('camera');
      setPhoto(shot);
      setDetected(null);
      setDetectedCustom(null);
      setDetectedWarmth(null);
      setDetectedCategory(null);
      setDetectedAttrs(null);
      setOverride(null);
      if (!titleTouched.current) setTitle('');
      runDetect(shot);
    },
    [runDetect, pick, dismiss],
  );

  // Хэндл стоит ПОСЛЕ `pick`/`shoot` намеренно: «Витрина» открывает шторку сразу на нужном
  // источнике, и вызывать их отсюда надо напрямую. Прокладка через стейт+эффект работала бы
  // так же, но платила лишним рендером и ставила setState в эффект (линт).
  useImperativeHandle(
    ref,
    () => ({
      open: (arg?: WardrobePickerBucket | AddWardrobeOpenOpts) => {
        const opts: AddWardrobeOpenOpts = typeof arg === 'string' ? { bucket: arg } : (arg ?? {});
        // D-115: знаменатель воронки заведения. Без него «сняли камерой N раз» не с чем
        // сравнить: непонятно, это N из N открывших шторку или N из тысячи.
        track('client:tap', { target: 'wardrobe_add_open' });
        reset();
        // ПОСЛЕ reset(), иначе он же и сотрёт предвыбор.
        //
        // ⚠️ НЕ через `setOverride`, хотя туда напрашивается. `override` — это ЯВНЫЙ выбор
        // человека, и он перебивает ответ зрения (см. `selBucket` и сборку `groupKey` в
        // `submit`). Предвыбор от приглашения таким правом не обладает: человек его не делал.
        // Положить его в `override` значило бы записать в базу «Низ» для вещи, которую зрение
        // уверенно распознало как пальто, — ровно та порча `group_key`, из-за которой 2026-08-25
        // заводили строку «Верхняя одежда». Приглашение говорит, чего не хватает В ШКАФУ; фото
        // говорит, что человек реально принёс. Второе сильнее.
        if (opts.bucket != null) setSuggested(opts.bucket);
        sheet.current?.present();
        getWardrobeCategories()
          .then(setCustoms)
          .catch(() => undefined);
        if (NEW_ACCENT && onImportPress != null) {
          getFavoriteEntries()
            .then((e) => setSavedCount(favoriteImportCandidates(favoriteImportRows(e)).length))
            .catch(() => setSavedCount(null));
        }
        // Плитка-источник на пустом шкафу («Витрина», §5): человек уже ответил на вопрос «откуда
        // фото», и переспрашивать его тем же вопросом внутри шторки — лишний тап ровно там, где
        // стоит единственный измеренный обрыв воронки (первая вещь, 8,1%). Шторка при этом
        // остаётся: в ней живут превью, категория и название.
        if (opts.source === 'gallery') void pick({ auto: true });
        else if (opts.source === 'camera') void shoot({ auto: true });
      },
    }),
    [reset, pick, shoot, onImportPress],
  );

  /** Поворот кадра на 90°. В ленте он есть с августа («снятое боком нечем было поправить»), в
   *  гардеробе его не было — при галерее это не болело, человек видел превью до выбора. С
   *  камерой кривой кадр становится обычным делом, а переснимать ради поворота — то самое, на
   *  что владелец уже жаловался. */
  const rotate = useCallback(async () => {
    if (!photo || rotating) return;
    setRotating(true);
    try {
      setPhoto(await rotateJpeg(photo.uri));
    } catch {
      // Не вышло повернуть — кадр валиден, вещь добавляется, ругаться не на что.
    } finally {
      setRotating(false);
    }
  }, [photo, rotating]);

  /**
   * Батч: шторка закрывается СРАЗУ, вещи приземляются на сетку по одной (PENDING-церемония
   * вырезки фона у каждой), никакого блокирующего прогресс-экрана. Детект бежит по каждому кадру:
   * в гардеробе каждый кадр — ОТДЕЛЬНАЯ вещь, так что норма D-67 «триггер на первом фото вещи»
   * по смыслу сохраняется (амендмент D-67 в DECISIONS); промах детекта падает в «Другое», иначе
   * вещь без бакета не пройдёт создание.
   *
   * Уход с экрана посреди партии обрывает хвост (компонент размонтируется) — уже добавленное
   * остаётся; для альфы принято, отметка в DECISIONS.
   */
  const submitBatch = useCallback(async () => {
    const photos = batch;
    if (photos.length === 0 || busy) return;
    setBusy(true);
    dismiss();
    // Заглушки на сетку немедленно: локальные фото уже на руках, ждать сервер незачем.
    const stubs = photos.map((p, i) => ({ key: `stub-${Date.now()}-${i}`, uri: p.uri }));
    onBatchStart(stubs);
    let ok = 0;
    // Причина остановки партии (см. BATCH_STOP_CODES) — дословный текст сервера. Без него цикл
    // молча доедал все кадры и показывал «Добавлено 0 из 10 — остальные не получилось»: человек
    // не понимал ни что случилось, ни что делать — ждать завтра, чистить шкаф или писать в
    // поддержку. Причина в тосте и есть ответ на этот вопрос.
    let stopReason: string | null = null;
    for (let i = 0; i < photos.length; i++) {
      const p = photos[i];
      const stub = stubs[i];
      if (!p || !stub) continue;
      try {
        // Детект с потолком ожидания: медленный ответ не должен стопорить всю партию — вещь
        // уезжает в «Другое» без названия, а не висит.
        const hint = await Promise.race([
          detectVision(p, 'wardrobe').catch(() => null),
          new Promise<null>((resolve) => setTimeout(() => resolve(null), 6000)),
        ]);
        const created = await addOwnWardrobeItem(p, {
          groupKey: hint?.group_key ?? 'OTHER',
          title: hint?.title ?? null,
          // D-94: Haiku мог положить вещь сразу на полку юзера.
          customCategoryId: hint?.custom_category_id ?? null,
          // D-118: утепление приезжает тем же ответом; не разобрали — вещь считается по группе.
          warmth: hint?.warmth ?? null,
          // B-77 этап 2: атомик из того же хинта — в батче группу никто руками не правит.
          categoryKey: hint?.category_key ?? null,
          // §12.2: визуальные оси тем же хинтом — эхо, сервер перевалидирует сам.
          visualAttrs: hint?.visual_attrs ?? null,
          source: 'batch',
        });
        onBatchProgress(stub.key, created);
        ok += 1;
      } catch (e) {
        onBatchFail(stub.key); // одна сорвавшаяся вещь не роняет партию — итог скажет тост
        if (e instanceof ApiClientError && BATCH_STOP_CODES.has(e.code)) {
          stopReason = e.message;
          for (const rest of stubs.slice(i + 1)) onBatchFail(rest.key);
          break;
        }
      }
    }
    onBatchEnd();
    setBusy(false);
    reset();
    // Формулировка обрыва нейтральная: причин теперь три (полный шкаф, бан, дневной кап), и
    // прежнее «дальше не поместилось» верно только для первой. Что успело загрузиться — уже на
    // сетке и никуда не откатывается (onBatchEnd переливает готовые слоты), поэтому счётчик
    // называем как есть.
    showToast(
      stopReason != null
        ? ok > 0
          ? `Добавлено ${ok} из ${photos.length}. ${stopReason}`
          : stopReason
        : ok === photos.length
          ? `Добавлено вещей: ${ok}`
          : `Добавлено ${ok} из ${photos.length} — остальные не получилось`,
    );
  }, [batch, busy, dismiss, onBatchStart, onBatchProgress, onBatchFail, onBatchEnd, reset, showToast]);

  const submit = useCallback(
    async (keepOpen: boolean) => {
      if (!photo || (selCustomId == null && selBucket == null) || busy) return;
      setBusy(true);
      try {
        // group_key ВСЕГДА пишется (гейт BA 2026-08-15: вещь без группы выпадает из слотов
        // примерки): явный бакет → он; иначе тонкая группа детекта; полка без детекта → OTHER.
        const groupKey =
          override != null && 'bucket' in override
            ? override.bucket
            : (detected ?? selBucket ?? 'OTHER');
        const created = await addOwnWardrobeItem(photo, {
          groupKey,
          title: title.trim() || null,
          customCategoryId: selCustomId,
          // D-118: утепление из детекта. Пользователь мог переопределить ГРУППУ руками, а
          // утепление при этом осталось от распознавания — это не рассинхрон: оси независимы,
          // «свитер» остаётся тёплым, даже если человек переложил его из «Верх» в свою полку.
          warmth: detectedWarmth,
          // B-77 этап 2: атомик как есть — рассогласование с ручной группой уронит сервер.
          categoryKey: detectedCategory,
          // §12.2: визуальные оси детекта эхом. Оси независимы от ручной правки группы (цвет
          // остаётся синим, куда бы человек вещь ни переложил) — шлём без оглядки на override.
          visualAttrs: detectedAttrs,
          source: photoSource,
        });
        onAdded(created);
        // Срок — в тосте, а не в плитке: фон теперь убирает пэкшот (вешалку и комнату маска не
        // умела), это ~20–30 с, а не 1–2, и плитка всё это время «дышит» без единого слова. Без
        // срока полминуты дыхания читались бы как зависание (owner 2026-09-04).
        if (keepOpen) {
          reset();
          showToast('Вещь добавлена, разглаживаем');
        } else {
          dismiss();
          showToast('Разглаживаем, подожди чуть-чуть');
        }
      } catch (e) {
        showToast(
          e instanceof ApiClientError ? e.message : 'Не получилось добавить. Попробуй ещё раз.',
        );
      } finally {
        setBusy(false);
      }
    },
    [
      photo,
      photoSource,
      selCustomId,
      selBucket,
      busy,
      override,
      detected,
      detectedWarmth,
      detectedCategory,
      detectedAttrs,
      title,
      onAdded,
      reset,
      showToast,
      dismiss,
    ],
  );

  const canSubmit = photo != null && (selCustomId != null || selBucket != null) && !busy;

  // Пикер: явный бакет чистит полку-подсказку детекта (юзер сказал своё слово); тап по бакету,
  // который детект и так предлагал, = подтверждение → тонкая группа детекта сохраняется.
  const onPickBucket = useCallback(
    (b: WardrobePickerBucket) => {
      setPickerOpen(false);
      setDetectedCustom(null);
    setDetectedWarmth(null);
      setDetectedCategory(null);
      setOverride(detected != null && collapseToBucket(detected) === b ? null : { bucket: b });
    },
    [detected],
  );
  const onPickCustom = useCallback((id: number) => {
    setPickerOpen(false);
    setOverride({ customId: id });
  }, []);
  const onCreatedCategory = useCallback(
    (cat: WardrobeCustomCategory) => {
      setCustoms((prev) => (prev.some((c) => c.id === cat.id) ? prev : [...prev, cat]));
      onCategoryCreated?.(cat); // бирка в фильтр-баре экрана — сразу, не после рефетча
      setPickerOpen(false);
      setOverride({ customId: cat.id });
    },
    [onCategoryCreated],
  );

  return (
    <>
      {/* Своя камера — СОСЕДОМ шторки, а не внутри неё: нативный Modal обязан жить вне портала
          gorhom, иначе он унаследует его слой. На сборке без нативной части (0.1.0) компонент
          рисует `null`, и съёмка молча остаётся системной. */}
      <ItemCamera ref={cameraRef} />
    <BottomSheetModal
      ref={sheet}
      enableDynamicSizing
      keyboardBehavior="interactive"
      keyboardBlurBehavior="restore"
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={NEW_ACCENT ? styles.bg2 : styles.bg}
    >
      {/* 2.0 (холст `AddSheet`): заголовок Golos, как у остальных шторок; снизу ровно безопасная зона. */}
      <BottomSheetView
        style={[
          styles.content,
          { paddingBottom: NEW_ACCENT ? Math.max(insets.bottom, 16) : insets.bottom + space.lg },
        ]}
      >
        <Text style={NEW_ACCENT ? styles.title2 : styles.title}>
          {batch.length > 1 ? 'Добавить вещи' : 'Добавить вещь'}
        </Text>
        {NEW_ACCENT && photo == null && batch.length <= 1 ? (
          <Text style={styles.sub2}>Уберу фон и подпишу вещь, поправить можно потом.</Text>
        ) : null}

        {batch.length > 1 ? (
          // §3.1 батч: лёгкий грид-превью + одна кнопка. Ни чипов, ни названий по каждой вещи —
          // категории угадает детект, поправить можно потом в карточке.
          <>
            <View style={styles.batchGrid}>
              {batch.map((p) => (
                <Image key={p.uri} source={{ uri: p.uri }} style={styles.batchThumb} />
              ))}
            </View>
            <Text style={styles.photoHint}>
              Категории и названия определим сами, фон уберём. Поправить можно в карточке вещи.
            </Text>
            <View style={styles.actions}>
              <Button
                label={`Добавить все (${batch.length})`}
                onPress={() => void submitBatch()}
                disabled={busy}
                loading={busy}
              />
              <Button label="Выбрать заново" variant="ghost" onPress={() => void pick()} disabled={busy} />
            </View>
          </>
        ) : (
          <View style={photo ? styles.photoRow : styles.photoCol}>
            {photo ? (
              <View style={styles.thumbWrap}>
                <Image source={{ uri: photo.uri }} style={styles.thumb} />
                {/* Поворот — на самом превью, как в ленте: кадр с камеры часто выходит боком. */}
                <Pressable
                  onPress={() => void rotate()}
                  hitSlop={8}
                  disabled={rotating || busy}
                  style={styles.thumbRotate}
                  accessibilityRole="button"
                  accessibilityLabel="Повернуть фото на 90 градусов"
                >
                  {rotating ? (
                    <ActivityIndicator size="small" color={color.white} />
                  ) : (
                    <Ionicons name="refresh" size={15} color={color.white} />
                  )}
                </Pressable>
              </View>
            ) : null}
            <View style={styles.photoMeta}>
              {photo ? (
                <>
                  <Text style={styles.photoHint}>Фон уберём автоматически.</Text>
                  {/* Стрелка, а не голый `pick`: обработчик нажатия первым аргументом отдал бы
                      сюда событие, и оно прочиталось бы как опции запуска. */}
                  <Pressable onPress={() => void pick()} hitSlop={6} accessibilityRole="button">
                    <Text style={styles.replace}>Заменить фото</Text>
                  </Pressable>
                </>
              ) : (
                <>
                  {/* Один явный путь плюс две тихие двери — а НЕ три равновесных варианта.
                      Три захода в это упирались: стопка широких кнопок, сетка плиток, список
                      строк-карточек. Форма менялась, ошибка оставалась одна: три элемента
                      одинакового веса читаются как нерешённый вопрос, а человек уже ответил на
                      него тапом по «Добавить вещь». Шторке нечего переспрашивать — ей надо
                      назвать один очевидный ответ.

                      Главная — галерея: она берёт до десяти кадров одним заходом, а наполнение
                      шкафа и есть узкое место продукта (медиана 2 вещи на человека). Камера
                      добавляет по одной и служит другому сценарию — «вещи передо мной, фото
                      ещё нет», поэтому стоит рядом, а не вместо.

                      Первой редакцией альтернативы были текстовыми ссылками, и владелец
                      справедливо сказал: «веса совсем нет». Камера у нас не сноска. Контурные
                      кнопки в половину ширины дают ей настоящий тач-таргет и настоящий вес, но
                      иерархию не ломают: заливка против контура читается мгновенно и
                      однозначно. */}
                  {NEW_ACCENT ? (
                    <View>
                      <SourceRow icon="camera-outline" label="Снять" strong onPress={() => void shoot()} />
                      <SourceRow icon="image-outline" label="Из галереи" onPress={() => void pick()} />
                      {onImportPress != null ? (
                        <SourceRow
                          icon="heart-outline"
                          label="Из сохранённого"
                          count={savedCount}
                          onPress={() => {
                            dismiss();
                            onImportPress();
                          }}
                        />
                      ) : null}
                    </View>
                  ) : (
                  <>
                  <Button label="Выбрать из галереи" onPress={() => void pick()} />
                  <View style={styles.altRow}>
                    <Button
                      label="Снять фото"
                      variant="ghost"
                      onPress={() => void shoot()}
                      style={styles.altBtn}
                    />
                    {onImportPress != null ? (
                      <Button
                        label="Из ленты"
                        variant="ghost"
                        onPress={() => {
                          dismiss();
                          onImportPress();
                        }}
                        style={styles.altBtn}
                      />
                    ) : null}
                  </View>
                  </>
                  )}
                </>
              )}
            </View>
          </View>
        )}


        {/* Форма показывается ТОЛЬКО когда кадр есть. Пустые «Шкаф», «Название» и две
            неактивные кнопки под ними висели тут и раньше, но с появлением второго источника
            экран стал столбиком из шести кнопок подряд. Заполнять форму всё равно нечего:
            `canSubmit` требует фото. Сначала кадр — потом всё остальное. */}
        {batch.length > 1 || photo == null ? null : (
          <>
        {detecting ? (
          <View style={styles.detectRow}>
            <ActivityIndicator size="small" color={color.primary} />
            <Text style={styles.hint}>Определяем категорию и название…</Text>
          </View>
        ) : null}

        {/* D-94: селект вместо чипов (owner 2026-08-15) — 4 бакета + свои полки в пикере. */}
        <Text style={styles.label}>Шкаф</Text>
        <Pressable
          style={styles.catField}
          onPress={() => setPickerOpen(true)}
          disabled={busy}
          accessibilityRole="button"
          accessibilityLabel="Выбрать шкаф"
        >
          <Text
            style={[styles.catFieldText, selLabel == null ? styles.catFieldPlaceholder : null]}
            numberOfLines={1}
          >
            {selLabel ?? 'Выбери шкаф'}
          </Text>
          <Ionicons name="chevron-forward" size={20} color={color.muted} />
        </Pressable>

        <Text style={styles.label}>Название</Text>
        <BottomSheetTextInput
          style={styles.input}
          placeholder="Например: синие джинсы"
          placeholderTextColor={color.muted}
          value={title}
          onChangeText={(t) => {
            titleTouched.current = true; // user edited → a later suggestion must not overwrite
            setTitle(t);
          }}
          maxLength={60}
        />

        <View style={styles.actions}>
          <Button label="Добавить" onPress={() => void submit(false)} disabled={!canSubmit} loading={busy} />
          <Button
            label="Добавить и ещё"
            variant="ghost"
            onPress={() => void submit(true)}
            disabled={!canSubmit}
          />
        </View>
          </>
        )}
      </BottomSheetView>
      <WardrobeCategoryPicker
        visible={pickerOpen}
        customs={customs}
        selectedBucket={selBucket !== 'OTHER' ? selBucket : null}
        selectedCustomId={selCustomId}
        onSelectBucket={onPickBucket}
        onSelectCustom={onPickCustom}
        onCreated={onCreatedCategory}
        onClose={() => setPickerOpen(false)}
      />
</BottomSheetModal>
    </>
  );
});

/** Строка источника в шторке 2.0 (холст `AddSheet`): квадрат-иконка 40, подпись, число справа. */
function SourceRow({
  icon,
  label,
  count,
  strong = false,
  onPress,
}: {
  icon: keyof typeof Ionicons.glyphMap;
  label: string;
  count?: number | null;
  strong?: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={count != null ? `${label}, ${count}` : label}
      style={({ pressed }) => [styles.srcRow, pressed && styles.srcPressed]}
    >
      <View style={[styles.srcIcon, strong && styles.srcIconStrong]}>
        <Ionicons name={icon} size={20} color={strong ? color.surface : color.ink} />
      </View>
      <Text style={[styles.srcLabel, strong && styles.srcLabelStrong]}>{label}</Text>
      {count != null ? <Text style={styles.srcCount}>{count}</Text> : null}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  bg2: { backgroundColor: color.surface },
  sub2: { marginTop: -6, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  srcRow: {
    minHeight: 60,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  srcPressed: { opacity: 0.7 },
  srcIcon: {
    width: 40,
    height: 40,
    borderRadius: 12,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
  },
  srcIconStrong: { backgroundColor: color.btnBg },
  srcLabel: { flex: 1, fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  srcLabelStrong: { fontFamily: font.bold },
  srcCount: { fontFamily: font.semibold, fontSize: 14, lineHeight: 20, color: color.muted },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 12 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  title2: { fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink },
  photoRow: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  photoCol: { gap: 10 },
  thumbWrap: { width: 96, height: 120 },
  thumb: { width: 96, height: 120, borderRadius: radius.md, backgroundColor: color.surfaceSunk },
  // Кружок поворота в нижнем левом углу превью — та же геометрия, что у кадра в ленте, чтобы
  // жест не пришлось выучивать заново.
  thumbRotate: {
    position: 'absolute',
    bottom: 4,
    left: 4,
    width: 24,
    height: 24,
    borderRadius: 12,
    backgroundColor: 'rgba(31,25,30,0.78)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  photoMeta: { flex: 1, gap: 8 },
  // Плитка источника: та же высота, что у превью кадра (120), поэтому смена состояния
  // «выбери источник» → «кадр выбран» не двигает ничего ниже.
  // Альтернативы — контурные кнопки в половину ширины под залитой главной. Вес есть, иерархия
  // цела: заливка против контура читается однозначно, и ряд из двух не спорит с одной широкой.
  altRow: { flexDirection: 'row', gap: 10 },
  altBtn: { flex: 1 },
  // §3.1 батч-превью: плитки в поток, пять в ряд при десяти кадрах — этого достаточно, превью
  // здесь подтверждение «выбралось то», а не редактор.
  batchGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  batchThumb: {
    width: 56,
    height: 70,
    borderRadius: radius.sm,
    backgroundColor: color.surfaceSunk,
  },
  photoHint: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  replace: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
  detectRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  hint: { fontSize: 13, fontFamily: font.regular, color: color.muted },
  label: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  // Зеркало catField с аплоада — селект-строка «значение + шеврон» (та же, что в шторке вещи).
  catField: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    minHeight: 52,
    paddingHorizontal: 16,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  catFieldText: { flex: 1, fontFamily: font.medium, fontSize: 16, color: color.ink },
  catFieldPlaceholder: { fontFamily: font.regular, color: color.muted },
  input: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
    fontSize: 16,
    fontFamily: font.regular,
    letterSpacing: 0,
    color: color.ink,
  },
  actions: { gap: 10, marginTop: 4 },
});
