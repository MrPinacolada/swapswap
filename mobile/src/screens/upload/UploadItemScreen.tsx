import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

import { getCategories } from '../../api/categories';
import { ApiClientError } from '../../api/client';
import { createItem, getItem, resubmitItem } from '../../api/items';
import { getWardrobeItem } from '../../api/wardrobe';
import type { PhotoFile } from '../../api/items';
import { detectVision } from '../../api/vision';
import { updateDistrict } from '../../api/users';
import { CategoryPicker } from '../../components/category/CategoryPicker';
import { GeoPicker } from '../../components/feed/GeoPicker';
import { KidsBackdrop, KidsWordmark } from '../../components/kids/KidsIdentity';
// Type-only import (erased at runtime → does NOT load the map module). The component itself is
// required lazily below so Expo Go never imports react-native-yamap-plus (which crashes on import).
import type { PickupPoint } from '../../components/upload/PickupLocationPicker';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { reportAppMetricaEvent } from '../../lib/appMetrica';
import { cityCenter, resolveCity } from '../../lib/cityCenters';
import { conditionOptions } from '../../lib/itemText';
import { MAPS_ENABLED } from '../../lib/maps';
import { haptics } from '../../lib/haptics';
import { MAX_PHOTOS, pickItemPhotos, rotateJpeg } from '../../lib/pickItemPhotos';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog, notifyDialog, showDialog } from '../../store/dialog';
import { useFeedMode } from '../../store/feedMode';
import { holdReload } from '../../store/fullScreen';
import { askPushPrimer } from '../../lib/pushPrimer';
import { useItemSent } from '../../store/itemSent';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { CategoryCatalog } from '../../types/category';
import type { ItemCondition } from '../../types/item';
import { useTabBarInset } from '../../navigation/FloatingTabBar';

// B-55: lazy — PickupLocationPicker statically imports react-native-yamap-plus, whose barrel
// crashes Expo Go on import. Require it only when maps are enabled (dev-client + key); null in Expo
// Go, where the «Место передачи» row is hidden anyway.
const PickupLocationPicker: typeof import('../../components/upload/PickupLocationPicker').PickupLocationPicker | null =
  MAPS_ENABLED
    ? // eslint-disable-next-line @typescript-eslint/no-require-imports
      require('../../components/upload/PickupLocationPicker').PickupLocationPicker
    : null;

/**
 * D-114: экран работает в ДВУХ режимах — загрузка новой вещи и правка уже существующей. Разводит
 * их единственный параметр роута `itemId`, который приходит только с `EditItem`.
 *
 * Почему один экран, а не копия: форма отдачи — это и есть полный набор полей вещи, и вторая её
 * версия разъехалась бы с первой на первой же правке (так уже было с `resubmit` на бэке). Но
 * роут ОТДЕЛЬНЫЙ, а не тот же инстанс таба «Отдать»: иначе открытая правка молча затирала бы
 * недописанный черновик новой вещи, а это потеря данных без единой ошибки на экране.
 *
 * Чего в режиме правки нет намеренно: рамки «что можно отдавать» (человек уже опубликовал вещь,
 * объяснять заново — значит держать его за новичка), автоопределения по фото (категория уже
 * выбрана, подсказка поверх верного выбора только путает), точки передачи (её правит своя ручка, а
 * подставить в форму нечем — бэкенд не отдаёт настоящие координаты никому, включая владелицу) и
 * церемонии «Спасибо, что отдаёшь» (она про отдачу, а не про исправленную запятую).
 */
export function UploadItemScreen() {
  const tabBarInset = useTabBarInset(); // бар лежит поверх экрана стеклом
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const route = useRoute<RouteProp<RootStackParamList, 'EditItem' | 'WardrobeGive'>>();
  // Три роута — один экран, и различают их только параметры: таб «Отдать» (params нет вовсе),
  // `EditItem` (itemId) и `WardrobeGive` (wardrobeItemId). Каст к пересечению, потому что
  // `RouteProp` над объединением отдаёт объединение параметров, а читать их надо по одному.
  const params = route.params as
    | Partial<RootStackParamList['EditItem'] & RootStackParamList['WardrobeGive']>
    | undefined;
  const editItemId = params?.itemId ?? null;
  const editing = editItemId != null;
  /**
   * FR-1: черновик из гардероба. Форма та же, но фото у неё СЕРВЕРНОЕ: `photo` вещи — display-ключ,
   * при `AUTO + DONE` это вырезка с альфой, и публиковать её нельзя (единственный BLOCK гейта BA).
   * Оригинал в ленту копирует сервер по `wardrobe_item_id`; экрану оригинал нужен только на превью.
   */
  const wardrobeGiveId = params?.wardrobeItemId ?? null;
  const fromWardrobe = wardrobeGiveId != null;
  /** Остальная стопка «отдаю» из сессии разбора: закончив карточку, открываем следующую. */
  const giveQueue = useMemo(() => params?.queue ?? [], [params?.queue]);
  /** Экран открыт пушем (есть «назад»), а не как корень таба. */
  const pushed = editing || fromWardrobe;
  // B-55: anchor the pickup map on the user's own city (not a hardcoded Moscow) when no pin is set.
  const district = useProfile((s) => s.district);
  const setDistrict = useProfile((s) => s.setDistrict);
  const profileName = useProfile((s) => s.name);
  const geoRef = useRef<BottomSheetModal>(null);
  // D-83 §5.2/§5.4: загрузка ОБЩАЯ, разный только вход. Слой красит хром и открывает пикер на
  // детской группе — он ничего не запрещает: «разбираю шкаф целиком» остаётся главным сценарием,
  // и там в одной стопке и своё, и детское.
  const kids = useFeedMode((s) => s.kids);
  const showToast = useToast((s) => s.show);
  const [photos, setPhotos] = useState<PhotoFile[]>([]);
  // uri кадра, который сейчас поворачивается (или null). Строка, а не boolean: спиннер должен
  // висеть на СВОЁМ превью, а не на всех сразу.
  const [rotating, setRotating] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [catalog, setCatalog] = useState<CategoryCatalog | null>(null);
  const [catId, setCatId] = useState<number | null>(null);
  const [catOpen, setCatOpen] = useState(false);
  // D-67 photo auto-detect (feed flow). `detecting` drives the transient «определяем…» hint;
  // `detectedGroup` pre-positions the CategoryPicker on the detected type-group (atomic is NEVER
  // auto-picked — the price safety-gate). titleTouched (a ref, not state — read inside async
  // callbacks) blocks overwriting anything the user typed; detectSeq invalidates a stale in-flight
  // result (only the first photo triggers, but this also cancels on form reset).
  const [detecting, setDetecting] = useState(false);
  const [detectedGroup, setDetectedGroup] = useState<string | null>(null);
  const titleTouched = useRef(false);
  const detectSeq = useRef(0);
  // B-05: user-declared condition (no default — forces a deliberate choice, UX-1) + optional note.
  const [condition, setCondition] = useState<ItemCondition | null>(null);
  const [note, setNote] = useState('');
  const [size, setSize] = useState<string | null>(null); // D-52: optional, category-conditional
  // B-55: optional precise pickup point + the full-screen map picker's visibility.
  const [pin, setPin] = useState<PickupPoint | null>(null);
  /** Где открыть карту: своя булавка, иначе центр города. `null` = города нет, и тогда карту
   * открывать нельзя — вместо неё поднимается выбор города (молчаливый дефолт «Москва» убран). */
  const mapInitial = pin ?? cityCenter(district);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  // D-114 (правка). `kept` — уже загруженные кадры, которые остаются: {url — чтобы показать,
  // idx — чтобы назвать бэкенду позицию}. Ключей у клиента нет, в `Item.photos` лежат URL'ы.
  // Держим отдельным списком от `photos`, а не пытаемся выдать удалённый кадр за локальный файл:
  // у него нет ни файла для отправки, ни возможности повернуть его на устройстве.
  const [kept, setKept] = useState<{ url: string; idx: number }[]>([]);
  /** FR-1: превью кадра вещи из шкафа. Файла на устройстве нет и не будет — это ссылка, и
   *  единственное, что с ней можно сделать, это показать. Отсюда и отдельный стейт: в `kept`
   *  лежат кадры УЖЕ ОПУБЛИКОВАННОЙ вещи, у которых есть позиция на бэке, а тут её нет. */
  const [wardrobePhoto, setWardrobePhoto] = useState<string | null>(null);
  const [loading, setLoading] = useState(editing || fromWardrobe);
  // Снимок «как было» для гарда несохранённого. Сравниваем ЗНАЧЕНИЯ, а не факт касания полей:
  // человек, открывший правку и передумавший, ничего не терял и вопроса заслуживать не должен.
  // Стейтом, а не ref'ом: снимок читается ПРИ РЕНДЕРЕ (из него считается `dirty`), а ref для
  // этого не годится — его изменение не вызывает перерисовку, и кнопка отставала бы на шаг.
  const [baseline, setBaseline] = useState<string | null>(null);
  // А вот «выпусти без вопросов» — ровно ref: читается только внутри обработчика ухода, и
  // обязан быть виден СРАЗУ, до следующего рендера, иначе gоBack сразу после сохранения снова
  // упрётся в вопрос «сохранить изменения?».
  const bypassGuard = useRef(false);

  // Reset to a blank form — supports batch decluttering («Добавить ещё вещь»), the core upload
  // journey the UX gate flagged (people empty a wardrobe in one sitting, not one item per session).
  const resetForm = () => {
    setPhotos([]);
    setTitle('');
    setCatId(null);
    setCondition(null);
    setNote('');
    setSize(null);
    setPin(null);
    // D-67: invalidate any in-flight detect + clear its transient state for the next item.
    detectSeq.current += 1;
    setDetecting(false);
    setDetectedGroup(null);
    titleTouched.current = false;
  };

  // D-67: one auto-detect on the FIRST photo of a fresh form. Fill-only-if-empty — applies the
  // title only to an untouched, empty field (functional setState reads the live value, not a stale
  // closure) and remembers the group to pre-open the picker. Any failure is swallowed (the endpoint
  // fails-to-empty).
  //
  // Раньше у спиннера был отдельный потолок в 6с «чтобы медленный вызов не запер подсказку». Он
  // врал: индикатор гас, а запрос шёл дальше (у apiForm было 120с), и название появлялось в поле
  // секундами позже, будто само по себе — owner 2026-08-21: «лоадер пропадает сильно раньше, чем
  // в инпуте появится название». Теперь индикатор привязан к запросу, а от зависания защищает
  // сам запрос (DETECT_TIMEOUT_MS в api/vision.ts). Подсказка не блокирует форму, так что честное
  // ожидание ничего не стоит: остальные поля заполняются параллельно.
  const runDetect = (photo: PhotoFile) => {
    const seq = (detectSeq.current += 1);
    setDetecting(true);
    detectVision(photo, 'feed')
      .then((res) => {
        if (detectSeq.current !== seq) return; // superseded (reset / newer trigger)
        const suggestedTitle = res.title;
        if (suggestedTitle) {
          setTitle((prev) => (!titleTouched.current && prev.trim() === '' ? suggestedTitle : prev));
        }
        if (res.group_key) setDetectedGroup(res.group_key);
      })
      .catch(() => undefined) // best-effort: no suggestion, user fills manually
      .finally(() => {
        if (detectSeq.current === seq) setDetecting(false);
      });
  };

  useEffect(() => {
    getCategories()
      .then(setCatalog)
      .catch(() => undefined);
  }, []);

  // D-114: подтягиваем вещь и раскладываем её по полям формы. Состояние кладём в стейт, хотя
  // менять его нельзя: оно показывается выбранным (человек должен видеть, из чего посчитана цена).
  useEffect(() => {
    if (editItemId == null) return;
    let alive = true;
    getItem(editItemId)
      .then((it) => {
        if (!alive) return;
        setKept(it.photos.map((url, idx) => ({ url, idx })));
        setTitle(it.title);
        setCatId(it.category_id);
        // Показываем ДЕЙСТВУЮЩЕЕ состояние — то, из которого посчитаны баллы. Заявленное наружу
        // не отдаётся вовсе, да и менять его нельзя: оно якорь анти-фарма (B-05).
        setCondition(it.condition);
        setNote(it.condition_note ?? '');
        setSize(it.size ?? null);
        titleTouched.current = true; // подсказка автоопределения тут не работает вовсе
        setBaseline(JSON.stringify({
          title: it.title,
          catId: it.category_id,
          note: it.condition_note ?? '',
          size: it.size ?? null,
          keep: it.photos.map((_, idx) => idx),
          added: 0,
        }));
      })
      .catch(() => {
        if (!alive) return;
        void notifyDialog({
          title: 'Не получилось открыть вещь',
          body: 'Попробуй ещё раз чуть позже.',
        }).then(() => nav.goBack());
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [editItemId, nav]);

  /**
   * FR-1: подтягиваем вещь из шкафа и раскладываем в форму. Список целиком, а не ручка на одну
   * вещь: такой ручки в контракте гардероба нет вовсе, шкаф капнут полусотней своих вещей, и
   * лишний запрос тут дешевле лишнего эндпоинта.
   *
   * КАТЕГОРИЯ ОСТАЁТСЯ ПУСТОЙ. Это не забывчивость: цена вещи считается из категории и состояния
   * (D-02), поэтому атомик не автоселектится нигде и никогда — ни по детекту, ни по шкафу. Шкаф
   * гардероба («Верх») и категория ленты («Рубашки») — разные таксономии, и подставить одну в
   * другую значит подсунуть человеку цену, которую он не выбирал.
   */
  useEffect(() => {
    if (wardrobeGiveId == null) return;
    let alive = true;
    // D-142: вещь по id, а не поиск в полном списке. Со страницами такой поиск находил бы её
    // через раз — вещь просто не попала бы в первую страницу. Заодно ответ стал в разы легче:
    // черновик тянул ВЕСЬ гардероб с подписанной ссылкой на каждое фото, и делал это на каждую
    // вещь стопки разбора.
    getWardrobeItem(wardrobeGiveId)
      .then((wi) => {
        if (!alive) return;
        // D-0.47, страховка: товар магазина отдать нельзя (бэк ответит 422
        // `wardrobe_item_from_shop`). Входа сюда для таких вещей нет — шторка «Отдать даром» им не
        // показывает, — но маршрут открывается по id, и разворачиваем мы человека ДО формы, а не
        // после заполненной карточки.
        if (wi.source_type === 'SHOP_PRODUCT') {
          void notifyDialog({
            title: 'Это товар магазина',
            body: 'Его нет у тебя на руках. Отдавать можно только свои вещи.',
          }).then(() => nav.goBack());
          return;
        }
        // Оригинал, а не `photo`: display-кадр при `AUTO + DONE` — вырезка с альфой. Нет
        // оригинала (старый бэк поля не шлёт) — показываем что есть; в ленту сервер всё равно
        // копирует оригинал сам.
        setWardrobePhoto(wi.original_photo_url ?? wi.photo);
        if (wi.title) {
          setTitle((prev) => (!titleTouched.current && prev.trim() === '' ? wi.title! : prev));
        }
      })
      .catch((e: unknown) => {
        if (!alive) return;
        // 404 — вещь убрали из шкафа, пока человек шёл сюда: отдельный честный текст вместо
        // общего «проверь связь». Раньше этот случай ловился отсутствием вещи в списке.
        const gone = e instanceof ApiClientError && e.status === 404;
        void notifyDialog(
          gone
            ? { title: 'Вещь не нашлась', body: 'Похоже, её убрали из гардероба.' }
            : {
                title: 'Не получилось открыть вещь',
                body: 'Проверь связь и попробуй ещё раз.',
              },
        ).then(() => nav.goBack());
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [wardrobeGiveId, nav]);

  // Что сейчас в форме — в том же виде, в каком снят `initial`. Строкой, а не объектом: сравнение
  // должно быть по значению, иначе любой ререндер выглядел бы как правка.
  const snapshot = JSON.stringify({
    title,
    catId,
    note,
    size,
    keep: kept.map((k) => k.idx),
    added: photos.length,
  });
  const dirty = editing && baseline != null && snapshot !== baseline;
  // Пустая форма — тот же снимок, снятый с нулей. Литерал стоит вплотную к `snapshot` НАМЕРЕННО:
  // сравнение идёт по строке, то есть поле, добавленное в один объект и забытое в другом, тихо
  // сделало бы форму «всегда непустой». Что оба литерала перечисляют одни и те же ключи, держит
  // тест (`lib/__tests__/otaReload.test.ts`).
  const BLANK_SNAPSHOT = JSON.stringify({
    title: '',
    catId: null,
    note: '',
    size: null,
    keep: [],
    added: 0,
  });
  /**
   * Занятость для автоприменения OTA (`lib/otaReload.ts` → `store/fullScreen.ts`): экран открыт и
   * в форме уже что-то есть. Перезагрузка стирает недозаполненную вещь целиком — вместе с
   * выбранными кадрами, которые придётся переснимать.
   *
   * Считаем по ТОМУ ЖЕ снимку, которым живёт гард несохранённого, а не разбираем поля по одному:
   * список из восьми `useState` разъехался бы на первой же правке формы. `condition` и `pin`
   * добавлены отдельно ровно потому, что снимок их не покрывает сознательно (в режиме правки
   * первое менять нельзя, у второго своя ручка).
   */
  const formHasInput = editing
    ? dirty
    : snapshot !== BLANK_SNAPSHOT || condition != null || pin != null;
  useEffect(() => (formHasInput ? holdReload('item-form') : undefined), [formHasInput]);
  // Правку можно сохранить не всегда: можно убрать все кадры и не добавить ни одного, или
  // стереть название. Тогда на выходе предлагать «Сохранить» нечестно — кнопка была бы мёртвой.
  const savable = photos.length + kept.length > 0 && title.trim().length > 0 && catId != null;

  // D-67: on unmount, invalidate any in-flight detect (его результат уже некуда применять).
  useEffect(
    () => () => {
      detectSeq.current += 1;
    },
    [],
  );

  /** Кадр из шкафа занимает слот: сервер подставит его в набор сам (FR-2), и без учёта человек
   *  собрал бы шесть фото на пятиместную вещь и получил 422 после заполненной формы. */
  const usedSlots = photos.length + kept.length + (wardrobePhoto != null ? 1 : 0);

  const pick = async () => {
    const remaining = MAX_PHOTOS - usedSlots;
    if (remaining <= 0) {
      void notifyDialog({ title: 'Уже 5 фото', body: 'Можно прикрепить до 5 фото — этого достаточно.' });
      return;
    }
    // B-29 multi-select + HEIC→JPEG encode live in the shared helper (reused by B-39 resubmit).
    const { photos: added, skippedBig, canceled } = await pickItemPhotos(remaining);
    if (canceled) return;
    if (added.length) {
      const wasEmpty = usedSlots === 0;
      const first = added[0];
      setPhotos((prev) =>
        [...prev, ...added].slice(0, MAX_PHOTOS - kept.length - (wardrobePhoto != null ? 1 : 0)),
      );
      // D-67: автоопределение только на ПЕРВОМ кадре чистой формы. В правке его нет вовсе —
      // категория уже выбрана, и подсказка поверх верного выбора только сбивает. В черновике из
      // шкафа тоже нет: название пришло из вещи, а вызов зрения стоит денег и дневной квоты.
      if (wasEmpty && first && !editing && !fromWardrobe) runDetect(first);
    }
    if (skippedBig) {
      void notifyDialog({
        title: 'Некоторые фото слишком большие',
        body: 'Каждое фото — до 8 МБ, крупные пропущены.',
      });
    } else if (!added.length) {
      void notifyDialog({ title: 'Не получилось открыть фото', body: 'Попробуй другие фото.' });
    }
  };

  // Owner 2026-07-25 (#2): убрать уже добавленное фото (крестик на превью). Просто фильтруем —
  // detect повторно не гоняем (он best-effort и уже отработал / не нужен для удаления).
  const removePhoto = (uri: string) => {
    setPhotos((prev) => prev.filter((p) => p.uri !== uri));
  };

  // Owner 2026-08-01: снятое боком нечем было поправить — приходилось перефотографировать.
  // Поворот на 90° по часовой, кадр заменяется НА СВОЁМ МЕСТЕ: первое фото идёт обложкой, и
  // подмена порядка утащила бы вещь в ленту не тем кадром.
  const rotatePhoto = async (uri: string) => {
    if (rotating) return; // перекодирование не мгновенное; второй тап дал бы гонку и дубль
    setRotating(uri);
    try {
      const turned = await rotateJpeg(uri);
      setPhotos((prev) => prev.map((p) => (p.uri === uri ? turned : p)));
    } catch {
      // Не вышло повернуть — оставляем как было. Кадр валиден, вещь публикуется, ругаться не на что.
    } finally {
      setRotating(null);
    }
  };

  const promptForName = () => {
    void confirmDialog({
      title: 'Как тебя зовут?',
      body: 'Получатели должны видеть, кто отдаёт вещь. Добавь имя в профиле — и возвращайся.',
      confirmLabel: 'В профиль',
      danger: false, // переход в профиль — не деструктив
    }).then((go) => {
      if (go) nav.navigate('Tabs', { screen: 'Profile' });
    });
  };

  // The actual publish. Callable straight from «Отдать даром» (user already has a city) or right
  // after the city sheet resolves one. The form is validated by `ready` before either path fires.
  const publish = async () => {
    if (catId == null || condition == null) return;
    setBusy(true);
    try {
      const created = await createItem({
        categoryId: catId,
        title: title.trim(),
        declaredCondition: condition,
        conditionNote: note.trim() || undefined,
        size: size ?? undefined, // D-52: optional
        photos,
        pinLat: pin?.lat,
        pinLon: pin?.lon,
        wardrobeItemId: wardrobeGiveId ?? undefined,
        wardrobeGiveSource: fromWardrobe ? (params?.source ?? 'sheet') : undefined,
      });
      reportAppMetricaEvent('item_uploaded'); // D-165: линия Даром, для сравнения кампаний
      /**
       * FR-1: черновик из шкафа кончается иначе, чем обычная отдача.
       *
       * Ни благодарности во весь экран, ни ухода в «Мои вещи»: у сессии разбора стопка бывает из
       * нескольких вещей, и полноэкранная церемония между каждой парой карточек превратила бы
       * «заполнить и отдать» в полосу препятствий. Ответ на действие даёт тост, а следующая
       * вещь открывается на месте текущей (`replace` — возвращаться в отправленный черновик
       * не к чему).
       */
      if (fromWardrobe) {
        track('client:tap', { target: 'wardrobe_sort_give' });
        haptics.commit();
        showToast(`«${created.title}» на проверке, скоро появится в ленте`);
        const [nextId, ...rest] = giveQueue;
        if (nextId != null) {
          nav.replace('WardrobeGive', {
            wardrobeItemId: nextId,
            queue: rest,
            source: params?.source,
          });
        } else {
          // D-129: праймер уведомлений спрашиваем только у последней вещи стопки — иначе он
          // ляжет поверх следующего черновика.
          void askPushPrimer('first_item', 'giver');
          nav.goBack();
        }
        return;
      }
      // Owner-directed (#5): без промежуточного экрана «Проверяем» — сразу в «Мои вещи», где
      // карточка PENDING уже живёт и сама обновится вердиктом (WS item:moderated / focus-refetch).
      // Хаптику даёт сам экран благодарности — здесь она была бы вторым ударом подряд.
      // peak `moment` остаётся зарезервирован за двумя социальными пиками.
      useItemSent.getState().show({ title: title.trim() || null, photo: photos[0]?.uri ?? null });
      // D-129: праймер уведомлений, роль «отдаю». Момент выбран не за красоту: вещь ушла на
      // проверку, ответ придёт минутами позже и почти наверняка при закрытом приложении, а следом
      // за ним придёт заявка с шестичасовым окном на ответ. Раньше отдающая праймера не видела
      // вовсе — он жил внутри «Избранного» и был написан под получательницу.
      // Шторка сама уступит благодарности за отданную вещь (PushPrimerHost ждёт освобождения
      // полноэкранного места) — две модалки стопкой были бы сломанным экраном, а не двумя показами.
      void askPushPrimer('first_item', 'giver');
      nav.navigate('MyItems');
      resetForm();
    } catch (e) {
      // Backend rejects publishing if the user never agreed to trans-border photo moderation.
      // Grant is normally given at registration; explain how to fix it if it ever fires here.
      if (e instanceof ApiClientError && e.code === 'profile_name_required') {
        promptForName(); // серверный бэкстоп пре-флайта (имя могли стереть с другого устройства)
      } else if (e instanceof ApiClientError && e.code === 'wardrobe_item_from_shop') {
        // D-0.47: последний рубеж. Свой заголовок, а не общее «Не получилось загрузить»: дело не
        // в загрузке и не в связи, а в том, что этой вещи у человека нет, и повторять попытку
        // бессмысленно. Форму закрываем — исправлять в ней нечего.
        void notifyDialog({
          title: 'Это товар магазина',
          body: 'Его нет у тебя на руках. Отдавать можно только свои вещи.',
        }).then(() => nav.goBack());
      } else if (e instanceof ApiClientError && e.code === 'trans_border_consent_required') {
        // Ничего не показываем: карточку согласия уже поднял <TransBorderConsentHost/> (её
        // открывает api/client по коду ошибки). Здесь раньше был алерт, звавший «включить в
        // настройках профиля» — экрана с таким переключателем не существует, и человек,
        // снявший галку на гейте, запирался без единого пути назад (owner 2026-08-06).
      } else if (e instanceof ApiClientError && e.code === 'geo_consent_required') {
        // The pin is optional — drop it and let the user publish with a city-level location instead.
        setPin(null);
        void notifyDialog({
          title: 'Нужно согласие на геолокацию',
          body: 'Чтобы отметить место на карте, включи согласие на геолокацию в настройках. Пока опубликуем вещь без точки — она привяжется к твоему городу.',
        });
      } else {
        void notifyDialog({
          title: 'Не получилось загрузить',
          body: e instanceof Error ? e.message : 'Попробуй ещё раз.',
        });
      }
    } finally {
      setBusy(false);
    }
  };

  // D-114: сохранение правки. Отдельно от `publish` намеренно — общего у них только форма:
  // тут нет ни города, ни имени профиля (вещь уже опубликована), ни церемонии, ни сброса формы.
  const save = async () => {
    if (editItemId == null || catId == null || !savable) return;
    setBusy(true);
    try {
      await resubmitItem(editItemId, {
        photos: photos.length ? photos : undefined,
        title: title.trim(),
        conditionNote: note.trim(),
        categoryId: catId,
        size: size ?? undefined,
        keepPhotoIdx: kept.map((k) => k.idx),
      });
      bypassGuard.current = true; // правка сохранена — гард на выходе больше не нужен
      showToast('Сохранили. Проверим и вернём в ленту.');
      nav.goBack();
    } catch (e) {
      if (e instanceof ApiClientError && e.code === 'item_not_editable') {
        // Второй тап на плохой сети либо заявка, прилетевшая, пока экран был открыт. И то и
        // другое — не сбой: правка уже уехала или вещь занята, а не «попробуй ещё раз».
        void notifyDialog({
          title: 'Эту вещь сейчас не изменить',
          body: e.message || 'Возможно, правка уже отправлена или вещь ждёт ответа.',
        });
      } else if (e instanceof ApiClientError && e.code === 'trans_border_consent_required') {
        // Карточку согласия уже поднял <TransBorderConsentHost/> (её открывает api/client).
      } else {
        void notifyDialog({
          title: 'Не получилось сохранить',
          body: e instanceof Error ? e.message : 'Попробуй ещё раз.',
        });
      }
    } finally {
      setBusy(false);
    }
  };

  // Гард на выход с несохранённым — тот же паттерн, что в конструкторе образов: две кнопки,
  // без третьей «Отмена» (свайп и «назад» уже значат «остаться», третья строка дублировала бы жест).
  useEffect(() => {
    if (!editing) return;
    const unsub = nav.addListener('beforeRemove', (e) => {
      if (bypassGuard.current || !dirty || busy) return;
      e.preventDefault();
      // ВАЖНО: не `confirmDialog`. Тот сводит всё, кроме подтверждения, к `false` — и свайп по
      // шторке стал бы неотличим от нажатия «Не сохранять», то есть жест закрытия ВЫБРАСЫВАЛ бы
      // правки. Здесь три исхода: сохранить, уйти, остаться; закрытие жестом — всегда «остаться».
      void showDialog(
        savable
          ? {
              title: 'Сохранить изменения?',
              body: 'Есть несохранённые правки.',
              actions: [
                { id: 'save', label: 'Сохранить' },
                { id: 'discard', label: 'Не сохранять', tone: 'danger' },
              ],
            }
          : {
              // Сохранять нечего: без фото или без названия вещь не примут. Предлагать
              // «Сохранить» здесь значит подсунуть кнопку, которая ничего не сделает.
              title: 'Уйти без сохранения?',
              body: 'Вещь осталась без фото или без названия — так её не сохранить.',
              actions: [{ id: 'discard', label: 'Уйти', tone: 'danger' }],
            },
      ).then((id) => {
        if (id === 'save') {
          void save();
          return;
        }
        if (id === 'discard') {
          bypassGuard.current = true;
          nav.dispatch(e.data.action);
        }
        // null — закрыли жестом или «назад»: остаёмся на экране, правки целы.
      });
    });
    return unsub;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- save/dirty пересоздаются каждый рендер
  }, [nav, editing, dirty, busy, savable]);

  // B-55 (owner-directed): giving needs a city — the item inherits it, and without one it lands in
  // no feed. If the user has no city yet: derive it from the map pin they dropped (its city becomes
  // theirs), else open the city sheet and publish once they pick. The feed gates on a city too.
  const submit = async () => {
    if (catId == null || condition == null) return;
    // Owner 2026-07-24: публикация требует имени (получатели видят, кто отдаёт). Пре-флайт до
    // тяжёлого multipart-POST; бэк всё равно авторитетен (403 profile_name_required в catch).
    if (!profileName?.trim()) {
      promptForName();
      return;
    }
    if (district == null) {
      const derived = pin ? resolveCity(pin.lat, pin.lon) : null;
      if (derived != null) {
        try {
          await updateDistrict(derived);
          setDistrict(derived);
        } catch {
          geoRef.current?.present();
          return;
        }
      } else {
        geoRef.current?.present(); // no city + no usable pin → pick one, then publish
        return;
      }
    }
    await publish();
  };

  // В правке состояние не выбирают — требовать его в готовности формы значит запереть «Сохранить»
  // на вещи, которую ещё не оценила модерация (у PENDING/REJECTED состояния попросту нет).
  // Кадр из шкафа считается за фото: своих кадров у человека тут может не быть вовсе, и требовать
  // их значило бы заставить переснимать вещь, которая уже сфотографирована (FR-2 — фото копирует
  // сервер). Досняла — уедут и её кадры тоже.
  const ready =
    (photos.length + kept.length > 0 || wardrobePhoto != null) &&
    title.trim().length > 0 &&
    catId != null &&
    (editing || condition != null);
  // D-52: the chosen category's size axis (null = one-size → no step). `size` stays OUT of `ready`
  // — it's optional (ux: forcing it kills upload conversion); «Не важно» is a valid end state.
  const sizeScale = catalog?.categories.find((c) => c.id === catId)?.size_scale ?? null;
  const sizeOptions = sizeScale ? (catalog?.size_scales[sizeScale] ?? []) : [];
  // D-67: name of the auto-detected type-group — a nudge toward the pre-positioned picker, shown
  // only until the user actually picks a category (atomic is never auto-selected: price safety-gate).
  const detectedGroupName =
    detectedGroup != null
      ? (catalog?.groups.find((g) => g.key === detectedGroup)?.name ?? null)
      : null;
  return (
    <Screen
      title={editing ? 'Редактировать вещь' : 'Отдать вещь'}
      onBack={pushed ? () => nav.goBack() : undefined}
      // Паттерн приглушён: здесь текст лежит ПРЯМО на фоне (подписи формы — `color.muted`,
      // запас по контрасту небольшой), в отличие от ленты, где поверх лежат непрозрачные карточки.
      background={<KidsBackdrop active={kids} strength={0.4} />}
      titleAccessory={kids ? <KidsWordmark size={16} /> : null}
    >
      {/* D-114: пока вещь едет с сервера, показываем ожидание, а не пустую форму: пустые поля
          на экране «Редактировать» читаются как «правки уже потерялись». */}
      {loading ? (
        <View style={styles.loading}>
          <ActivityIndicator size="large" color={color.primary} />
        </View>
      ) : (
      <>
      {/* automaticallyAdjustKeyboardInsets — iOS-only: клавиатура не накрывает инпуты формы
          (Android ужимается сам через adjustResize). */}
      <ScrollView
        contentContainerStyle={[styles.scroll, { paddingBottom: space.gutter + tabBarInset }]}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
      >
        {/* Owner 2026-07-24: рамка ожиданий ДО съёмки — что сюда несут и каким должно быть фото
            (в паре с хард-баром нейромодерации по качеству кадра). */}
        {/* В черновике из шкафа рамки нет по той же причине, по какой её нет в правке: кадр уже
            снят и уже прошёл нашу же обработку, а требования к съёмке поверх готового фото — это
            инструкция к работе, которую делать не надо. Обещание модерации при этом никуда не
            девается, оно стоит подписью под кнопкой. */}
        {editing || fromWardrobe ? null : (
        <View style={styles.guide}>
          <Text style={styles.guideTitle}>Что можно отдавать</Text>
          {/* D-83: в детском слое едут ещё игрушки и книги — «постиранные» про них не работает. */}
          <Text style={styles.guideBody}>
            {kids
              ? 'Чистую одежду, целые игрушки и книги в хорошем состоянии.'
              : 'Чистые, постиранные вещи в хорошем состоянии.'}
          </Text>
          {/* Требования к кадру вынесены под свой заголовок (owner 2026-08-01): раньше они шли
              одной строкой в общем списке и читались как пожелание, а не как условие. */}
          <Text style={[styles.guideTitle, styles.guideTitleNext]}>Фото</Text>
          <Text style={styles.guideBody}>
            Только один предмет в кадре · вещь целиком · простой светлый фон · хороший свет
          </Text>
        </View>
        )}

        {photos.length === 0 && kept.length === 0 && wardrobePhoto == null ? (
          <Pressable onPress={pick} style={styles.drop}>
            <View style={styles.dropPlus}>
              <View style={styles.plusH} />
              <View style={styles.plusV} />
            </View>
            <Text style={styles.dropTitle}>Добавить фото</Text>
            <Text style={styles.hint}>до 5 фото, каждое до 8 МБ</Text>
          </Pressable>
        ) : (
          <>
            <View style={styles.thumbs}>
              {/* FR-1: кадр из шкафа. Без крестика и без поворота — файла на устройстве нет,
                  убирать и крутить нечего; заменить его можно, досняв свои кадры. */}
              {wardrobePhoto != null ? (
                <View style={styles.thumbWrap}>
                  <Image source={{ uri: wardrobePhoto }} style={styles.thumb} />
                </View>
              ) : null}
              {/* D-114: уже загруженные кадры идут первыми — первый из них обложка, и порядок
                  на экране обязан совпадать с тем, что уедет на бэк. Поворота у них нет: файла
                  на устройстве не существует, крутить нечего. */}
              {kept.map((k) => (
                <View key={k.url} style={styles.thumbWrap}>
                  <Image source={{ uri: k.url }} style={styles.thumb} />
                  <Pressable
                    onPress={() => setKept((prev) => prev.filter((x) => x.idx !== k.idx))}
                    hitSlop={8}
                    style={styles.thumbRemove}
                    accessibilityRole="button"
                    accessibilityLabel="Убрать фото"
                  >
                    <Ionicons name="close" size={15} color={color.white} />
                  </Pressable>
                </View>
              ))}
              {photos.map((p) => (
                <View key={p.uri} style={styles.thumbWrap}>
                  <Image source={{ uri: p.uri }} style={styles.thumb} />
                  <Pressable
                    onPress={() => removePhoto(p.uri)}
                    hitSlop={8}
                    style={styles.thumbRemove}
                    accessibilityRole="button"
                    accessibilityLabel="Удалить фото"
                  >
                    <Ionicons name="close" size={15} color={color.white} />
                  </Pressable>
                  {/* Поворот — в НИЖНЕМ углу, по диагонали от крестика: две кнопки в одном углу
                      превью 84px попадают под один палец, и вместо поворота человек удалит кадр. */}
                  <Pressable
                    onPress={() => void rotatePhoto(p.uri)}
                    hitSlop={8}
                    disabled={rotating != null}
                    style={styles.thumbRotate}
                    accessibilityRole="button"
                    accessibilityLabel="Повернуть фото на 90 градусов"
                  >
                    {rotating === p.uri ? (
                      <ActivityIndicator size="small" color={color.white} />
                    ) : (
                      <Ionicons name="refresh" size={15} color={color.white} />
                    )}
                  </Pressable>
                </View>
              ))}
              {usedSlots < MAX_PHOTOS ? (
                <Pressable onPress={pick} style={styles.addTile}>
                  <View style={styles.plusH} />
                  <View style={styles.plusV} />
                </Pressable>
              ) : null}
            </View>
            <Text style={styles.hint}>
              {fromWardrobe
                ? 'Фото из твоего гардероба. Можно добавить ещё кадры.'
                : `${photos.length + kept.length} из ${MAX_PHOTOS} · до 8 МБ каждое`}
            </Text>
          </>
        )}

        {/* D-67: transient hint while the first photo is auto-detecting category + title. */}
        {detecting ? (
          <View style={styles.detectRow}>
            <ActivityIndicator size="small" color={color.primary} />
            <Text style={styles.hint}>Определяем категорию и название…</Text>
          </View>
        ) : null}

        {/* B-34: «Название» first — «назови → опиши» (ux gate). Own labelled section, kept distinct
            from the condition note below (B-21: they used to read as unlabeled twins). */}
        <Text style={styles.label}>Название</Text>
        <View style={styles.inputBox}>
          <TextInput
            style={styles.inputText}
            placeholder={kids ? 'Например: комбинезон Reima, 92 см' : 'Например: джинсы Zara, тёмно-синие'}
            placeholderTextColor={color.muted}
            value={title}
            onChangeText={(t) => {
              titleTouched.current = true; // D-67: правка руками → подсказка её не перезатрёт
              setTitle(t);
            }}
            maxLength={60}
          />
        </View>

        {/* B-05/B-34: condition after the title; the note stays glued directly under it. Photos
            remain visible above (ScrollView), so condition is still judged while the image is fresh
            (UX-2). Always-visible criteria, no default selection. */}
        <Text style={styles.label}>Состояние</Text>
        {/* D-114: в правке состояние ТОЛЬКО показываем. Заявленное состояние — якорь анти-фарма
            (B-05: модель сверяет его со снимком и умеет понизить), а через него — цена вещи.
            Дать его перебирать значит дать подбирать баллы, пока не выпадет цифра побольше;
            это отдельное решение по экономике, и в этот эпик оно не входит. */}
        {editing ? (
          <View style={styles.condStatic}>
            <Ionicons name="pricetag-outline" size={18} color={color.muted} />
            <Text style={styles.condStaticText}>
              {conditionOptions.find((o) => o.value === condition)?.title ??
                'Определим по фото после проверки'}
            </Text>
          </View>
        ) : (
        <View style={styles.conditions}>
          {conditionOptions.map((opt) => {
            const selected = condition === opt.value;
            return (
              <Pressable
                key={opt.value}
                onPress={() => setCondition(opt.value)}
                style={[styles.condRow, selected ? styles.condRowOn : null]}
                accessibilityRole="radio"
                accessibilityState={{ selected }}
              >
                <View style={[styles.radio, selected ? styles.radioOn : null]}>
                  {selected ? <View style={styles.radioDot} /> : null}
                </View>
                <View style={styles.condTextWrap}>
                  <Text style={[styles.condTitle, selected ? styles.condTitleOn : null]}>
                    {opt.title}
                  </Text>
                  <Text style={styles.condHint}>{opt.hint}</Text>
                </View>
              </Pressable>
            );
          })}
        </View>
        )}
        {/* Optional note — a sub-field of «Состояние», directly under the criteria (kept glued).
            B-28: dropped the «(необязательно)» suffix — it overflowed the input + ellipsised. */}
        <View style={styles.inputBox}>
          <TextInput
            style={styles.inputText}
            placeholder="Добавить заметку о состоянии"
            placeholderTextColor={color.muted}
            value={note}
            onChangeText={setNote}
            maxLength={80}
          />
        </View>

        <Text style={styles.label}>Категория</Text>
        <Pressable
          style={styles.catField}
          onPress={() => setCatOpen(true)}
          accessibilityRole="button"
          accessibilityLabel="Выбрать категорию"
        >
          <Text
            style={[styles.catFieldText, catId == null && styles.catFieldPlaceholder]}
            numberOfLines={1}
          >
            {catalog?.categories.find((c) => c.id === catId)?.name ?? 'Выбери категорию'}
          </Text>
          <Ionicons name="chevron-forward" size={20} color={color.muted} />
        </Pressable>
        {/* D-67: nudge toward the pre-positioned picker while no category is chosen yet. */}
        {catId == null && detectedGroupName && !detecting ? (
          <Text style={styles.hint}>Похоже, это {detectedGroupName} — открой и выбери категорию.</Text>
        ) : null}

        {/* D-52: size — appears only when the chosen category has a size axis (one-size categories
            show nothing). Optional & item-centric copy («размер вещи», never «твой»): the leading
            «Не важно» chip is a valid one-tap end state (ux: don't force it → don't kill supply). */}
        {sizeScale ? (
          <>
            <Text style={styles.label}>Размер</Text>
            <View style={styles.sizeChips}>
              <Pressable
                onPress={() => setSize(null)}
                style={[styles.sizeChip, size == null ? styles.sizeChipOn : null]}
                accessibilityRole="button"
                accessibilityState={{ selected: size == null }}
              >
                <Text style={[styles.sizeChipText, size == null ? styles.sizeChipTextOn : null]}>
                  Не важно
                </Text>
              </Pressable>
              {sizeOptions.map((o) => {
                const on = size === o.code;
                return (
                  <Pressable
                    key={o.code}
                    onPress={() => setSize(on ? null : o.code)}
                    style={[styles.sizeChip, on ? styles.sizeChipOn : null]}
                    accessibilityRole="button"
                    accessibilityState={{ selected: on }}
                  >
                    <Text style={[styles.sizeChipText, on ? styles.sizeChipTextOn : null]}>
                      {o.label}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
            <Text style={styles.sizeHint}>
              Если знаешь размер вещи — так она быстрее найдёт своего человека.
            </Text>
          </>
        ) : null}

        {/* B-55: optional pickup point. Hidden until the Yandex MapKit key is configured (Expo Go
            has no native map). Label is «Место передачи», never «адрес» — we never show an address. */}
        {MAPS_ENABLED && !editing ? (
          <>
            <Text style={styles.label}>Место передачи</Text>
            <Pressable
              style={styles.geoRow}
              onPress={() => {
                // Без города карту не открываем. Раньше она молча падала на дефолтную Москву:
                // человек в Казани видел чужой город, дёргал булавку и делал вывод, что
                // сломано. Решение принимает экран, который знает контекст, а не карта.
                if (mapInitial == null) {
                  geoRef.current?.present();
                  return;
                }
                setPickerOpen(true);
              }}
              accessibilityRole="button"
            >
              <View style={styles.geoIcon}>
                <Ionicons
                  name={pin ? 'location' : 'location-outline'}
                  size={20}
                  color={color.giveDeep}
                />
              </View>
              <View style={styles.geoLabel}>
                <Text style={styles.geoTitle}>{pin ? 'Место отмечено' : 'Указать на карте'}</Text>
                <Text style={styles.geoSub}>
                  {pin
                    ? 'Другие увидят примерную зону, не адрес'
                    : 'По желанию · покажем район, не точку'}
                </Text>
              </View>
              {pin ? (
                <Pressable
                  onPress={() => setPin(null)}
                  hitSlop={10}
                  accessibilityRole="button"
                  accessibilityLabel="Убрать место передачи"
                >
                  <Ionicons name="close-circle" size={24} color={color.muted} />
                </Pressable>
              ) : (
                <Ionicons name="chevron-forward" size={20} color={color.muted} />
              )}
            </Pressable>
          </>
        ) : null}

        <Text style={styles.framing}>
          {editing
            ? 'Пока проверяем правки, вещь ненадолго пропадёт из ленты. Обычно это меньше минуты.'
            : fromWardrobe
              ? // Два страха разом: «меня будут судить строже, раз вещь из шкафа» и «вещь пропадёт
                // из гардероба». Оба снимаются одной строкой; второе — правда контракта: строка
                // шкафа остаётся, она референс для образов (wardrobe.md §1).
                'Вещь пройдёт модерацию как любая другая. Из шкафа она не пропадёт.'
              : 'Категорию и баллы посчитает приложение по фото — оно же перепроверит состояние. Обычно меньше минуты.'}
        </Text>
        <Button
          label={editing ? 'Сохранить' : 'Отдать даром'}
          onPress={editing ? save : submit}
          disabled={!ready}
          loading={busy}
        />
      </ScrollView>
      <CategoryPicker
        visible={catOpen}
        catalog={catalog}
        selectedId={catId}
        // D-67: land straight on the auto-detected group until a category is chosen (then the
        // picker uses the selected category's own group). Reuses the D-44 recovery prop.
        scrollToGroup={catId == null ? detectedGroup : null}
        // D-83: домашняя группа слоя — пикер открывается на «Детском», и «назад» оттуда
        // закрывает пикер, а не высыпает список всех групп. Остальные категории на месте, вход
        // к ним явный («Все категории» в конце списка).
        rootGroup={kids ? 'KIDS' : null}
        onSelect={(c) => {
          setCatId(c.id);
          setSize(null); // D-52: the size scale changes with the category → clear the pick
        }}
        onClose={() => setCatOpen(false)}
      />
      {PickupLocationPicker ? (
        <PickupLocationPicker
          visible={pickerOpen && mapInitial != null}
          initial={mapInitial ?? { lat: 0, lon: 0 }}
          // Живой GPS не должен перебивать уже поставленную булавку: если человек открыл карту,
          // чтобы поправить свою точку, увозить его на текущее местоположение — значит стереть
          // ровно то, ради чего он пришёл.
          pinned={pin != null}
          onCancel={() => setPickerOpen(false)}
          onConfirm={(p) => {
            setPin(p);
            setPickerOpen(false);
          }}
        />
      ) : null}
      {/* B-55: shown only when a city-less user hits «Отдать даром» without a pin. GeoPicker persists
          the choice (updateDistrict) itself; we mirror it locally and publish immediately after. */}
      <GeoPicker
        ref={geoRef}
        onPicked={(c) => {
          setDistrict(c);
          void publish();
        }}
      />
      </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  scroll: { padding: space.gutter, gap: 14 },
  guide: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 12,
    gap: 4,
  },
  guideTitle: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  /* Отбивка второго заголовка от абзаца выше: в контейнере gap 4, и без неё «Фото» слипалось
     с предыдущей строкой в сплошной блок. */
  guideTitleNext: { marginTop: 6 },
  guideBody: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.ink },
  drop: {
    minHeight: 168,
    borderRadius: radius.lg,
    borderWidth: 2,
    borderColor: color.primarySoft,
    borderStyle: 'dashed',
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    paddingHorizontal: 24,
  },
  dropPlus: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 2,
  },
  dropTitle: { fontSize: 16, fontFamily: font.semibold, color: color.ink },
  plusH: { position: 'absolute', width: 16, height: 2.5, borderRadius: 2, backgroundColor: color.accentDeep },
  plusV: { position: 'absolute', width: 2.5, height: 16, borderRadius: 2, backgroundColor: color.accentDeep },
  thumbs: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, alignItems: 'center' },
  thumbWrap: { width: 88, height: 88 },
  thumb: { width: 88, height: 88, borderRadius: radius.lg },
  // #2: крестик в углу превью — тёмный кружок с белым ×, поверх фото (не вылезает за плитку).
  /* Тот же кружок, что у крестика, но в НИЖНЕМ ЛЕВОМ углу: по диагонали, чтобы удаление и
     поворот не ловились одним пальцем на превью 84px. */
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
  thumbRemove: {
    position: 'absolute',
    top: 4,
    right: 4,
    width: 24,
    height: 24,
    borderRadius: 12,
    backgroundColor: 'rgba(31,25,30,0.78)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  addTile: {
    width: 88,
    height: 88,
    borderRadius: radius.lg,
    borderWidth: 2,
    borderColor: color.primarySoft,
    borderStyle: 'dashed',
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  hint: { fontSize: 13, fontFamily: font.regular, color: color.muted },
  detectRow: { flexDirection: 'row', alignItems: 'center', gap: 8 }, // D-67 «определяем…» row
  // Коробка инпута — на ОБЁРТКЕ, а не на самом TextInput. Когда рамка, фон и вертикальные
  // отступы висели на инпуте, плейсхолдер на iOS уезжал вниз и обрезался рамкой: iOS кладёт
  // плейсхолдер по метрикам шрифта внутрь фрейма, и на кастомном шрифте (Golos) с 14pt
  // вертикального падинга он не помещался. Замеряно: текст сидел на 91% высоты бокса вместо
  // 50%, нижняя половина букв срезана. Тот же приём уже работает у поиска в CategoryPicker.
  inputBox: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
  },
  // Инпут внутри коробки — голая строка текста: своих отступов нет, дрейфовать плейсхолдеру
  // некуда. `padding: 0` обязателен — иначе iOS добавляет собственные инсеты.
  inputText: {
    padding: 0,
    fontSize: 16,
    lineHeight: 20,
    fontFamily: font.regular,
    letterSpacing: 0, // RN iOS: кастомный fontFamily без явного letterSpacing раздувает трекинг
    color: color.ink,
  },
  label: { fontSize: 14, fontFamily: font.semibold, color: color.ink },
  // D-52 size chips (single-select pill row + escape chip)
  sizeChips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  sizeChip: {
    minHeight: 44, // touch target
    justifyContent: 'center',
    paddingVertical: 9,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  sizeChipOn: { backgroundColor: color.primaryDeep, borderColor: color.primaryDeep },
  sizeChipText: { fontFamily: font.medium, fontSize: 14, color: color.ink },
  sizeChipTextOn: { fontFamily: font.semibold, color: color.onAccent },
  sizeHint: { fontFamily: font.regular, fontSize: 13, color: color.muted, marginTop: 2 },
  loading: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  conditions: { gap: 8 },
  // Состояние в режиме правки: строка-факт, а не выбор. Приглушённая, без рамки-радио — иначе
  // читалась бы как выключенный переключатель, то есть как «сломалось».
  condStatic: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    minHeight: 48,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.surfaceSunk,
  },
  condStaticText: { fontFamily: font.medium, fontSize: 15, color: color.ink },
  condRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 56,
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    borderWidth: 1.5,
    borderColor: color.line,
    backgroundColor: color.surface,
  },
  condRowOn: { borderColor: color.accentDeep, backgroundColor: color.accentTint },
  radio: {
    width: 22,
    height: 22,
    borderRadius: 11,
    borderWidth: 2,
    borderColor: color.primarySoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  radioOn: { borderColor: color.accentDeep },
  radioDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: color.accentDeep },
  condTextWrap: { flex: 1 },
  condTitle: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  condTitleOn: { color: color.accentDeep },
  condHint: { fontFamily: font.regular, fontSize: 13, color: color.muted, marginTop: 1, lineHeight: 17 },
  // D-44: category field-row → opens the full-screen searchable picker (chips didn't scale to ~40).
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
  // B-55 pickup row — give-green side (part of the «отдаю» flow), mirrors the tap-through row idiom.
  geoRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 56,
    paddingVertical: 10,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.giveTint,
  },
  geoIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
  },
  geoLabel: { flex: 1, gap: 2 },
  geoTitle: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  geoSub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  framing: { fontSize: 14, fontFamily: font.regular, color: color.muted, lineHeight: 20, marginTop: 2 },
  confirm: { padding: space.gutter, gap: 12, alignItems: 'flex-start' },
  verdict: { alignItems: 'flex-start', gap: 12 },
  // #12: the give-green «+N баллов» reveal — big Unbounded number, the moment the item's worth lands.
  revealNum: { fontFamily: font.display, fontSize: 44, letterSpacing: -1, color: color.giveDeep, marginVertical: 2 },
  confirmTitle: { fontSize: 20, fontFamily: font.bold, color: color.ink },
  confirmActions: { alignSelf: 'stretch', gap: 10, marginTop: 8 },
  confirmBtn: { alignSelf: 'stretch' },
});
