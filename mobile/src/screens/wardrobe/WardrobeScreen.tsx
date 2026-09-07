import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import LottieView, { type AnimationObject } from 'lottie-react-native';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { BackHandler, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  FadeIn,
  FadeInDown,
  FadeInLeft,
  FadeInRight,
  FadeOut,
  ReduceMotion,
  useReducedMotion,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import {
  deleteWardrobeCategory,
  getDailySlate,
  getDrawerColors,
  getDrawerOrder,
  getLooks,
  hideDailyLook,
  unhideDailyLook,
  getWardrobe,
  getTryOnModel,
  getWardrobeCategories,
  setDrawerColors,
  setDrawerOrder,
  setWardrobeCustomCategory,
  setWardrobeGroup,
  setTryOnModelPreset,
  setWardrobeItemsOrder,
  saveDailyLook,
} from '../../api/wardrobe';
import { confirmDialog, notifyDialog } from '../../store/dialog';
import { ApiClientError } from '../../api/client';
import { useToast } from '../../store/toast';
import { CreateCategoryDialog } from '../../components/wardrobe/CreateCategoryDialog';
import type { DrawerColorHandle } from '../../components/wardrobe/DrawerColorSheet';
import { DrawerColorSheet } from '../../components/wardrobe/DrawerColorSheet';
import type { EditDrawer } from '../../components/wardrobe/DrawerEditGrid';
import { DrawerEditGrid } from '../../components/wardrobe/DrawerEditGrid';
import type { LookHint } from '../../components/wardrobe/TodayStrip';
import { TodayStrip } from '../../components/wardrobe/TodayStrip';
import { AnimatedNumber } from '../../components/points/AnimatedNumber';
import type { AddWardrobeHandle, BatchStub } from '../../components/wardrobe/AddWardrobeSheet';
import type { LookViewerHandle } from '../../components/wardrobe/LookViewer';
import { LookViewer } from '../../components/wardrobe/LookViewer';
import type { ModelPhotoHandle } from '../../components/wardrobe/ModelPhotoSheet';
import { ModelPhotoSheet } from '../../components/wardrobe/ModelPhotoSheet';
import type { ModelPickerHandle } from '../../components/wardrobe/ModelPickerScreen';
import { ModelPickerScreen } from '../../components/wardrobe/ModelPickerScreen';
import { AddWardrobeSheet } from '../../components/wardrobe/AddWardrobeSheet';
import type { AnimatedGridCell } from '../../components/wardrobe/WardrobeAnimatedGrid';
import { WardrobeAnimatedGrid } from '../../components/wardrobe/WardrobeAnimatedGrid';
import { WardrobeDrawerTile } from '../../components/wardrobe/WardrobeDrawerTile';
import type { ImportFavoritesHandle } from '../../components/wardrobe/ImportFavoritesSheet';
import { ImportFavoritesSheet } from '../../components/wardrobe/ImportFavoritesSheet';
import type { WardrobeItemHandle } from '../../components/wardrobe/WardrobeItemSheet';
import { WardrobeItemSheet } from '../../components/wardrobe/WardrobeItemSheet';
import { track } from '../../lib/telemetry';
import { WardrobeTile } from '../../components/wardrobe/WardrobeTile';
import { prefetchImages } from '../../components/ui/Img';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import batchLoaderAnim from '../../assets/lottie/wardrobe-loading.json';
import { DEFAULT_ART_ID } from '../../lib/stackArts';
import { haptics } from '../../lib/haptics';
import {
  BUCKET_LABEL,
  WARDROBE_BUCKETS,
  WARDROBE_PICKER_BUCKETS,
  bucketOf,
  collapseToBucket,
  wardrobeFetchFailure,
  type WardrobeBucket,
  type WardrobeFetchFailure,
  type WardrobePickerBucket,
} from '../../lib/wardrobe';
import type { RootStackParamList } from '../../navigation/types';
import { color, easeOut, font, radius, shadow, space } from '../../theme';
import type {
  DailySlate,
  Look,
  TryOnModel,
  WardrobeCustomCategory,
  WardrobeItem,
} from '../../types/wardrobe';

const POLL_MS = 4000; // gentle refetch while any garment's background is still being removed
const EASING_FN = Easing.bezierFn(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const BATCH_ANIM = batchLoaderAnim as unknown as AnimationObject;

/** Шимер-заглушка партии (owner 2026-08-15): без фото — мерцающая карточка + строка названия,
 *  лежит ПОД котом-прелоадером от тапа «Добавить все» до конца вырезки фона всей партии. */
function WardrobeStubTile() {
  return (
    <View style={styles.stubTile}>
      <Skeleton rounded={radius.lg} style={styles.stubPhoto} />
      <Skeleton height={10} rounded={5} width="62%" style={styles.stubTitleLine} />
    </View>
  );
}

function pluralThings(n: number): string {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return 'вещь';
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return 'вещи';
  return 'вещей';
}

/** D-95: ключ ящика комода — бакет или полка `c<id>`. */
type DrawerKey = WardrobeBucket | `c${number}`;
/** Ящик в сетке комода; count=null — ящик-действие «+» (новая полка). */
interface DrawerEntry {
  drawerKey: DrawerKey | 'create';
  label: string;
  count: number | null;
}

export function WardrobeScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const showToast = useToast((st) => st.show);
  const insets = useSafeAreaInsets();
  // Пока лукбук не загрузился, строка НЕ утверждает «пусто»: показывает нейтральное «Образы»
  // без счётчика и без подзаголовка-инструкции.
  const [items, setItems] = useState<WardrobeItem[] | null>(null);
  // null = ещё не знаем (не загрузились / упала сеть), [] = знаем, что пусто. Различать
  // обязательно: при инициализации пустым массивом первая же неудачная загрузка показывала
  // человеку с полным лукбуком «Собери первый образ» (impeccable 2026-08-17).
  const [looks, setLooks] = useState<Look[] | null>(null);
  // D-94: полки юзера — бирки фильтра + резолв имён; создаются из «+» в баре и из пикеров.
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [loadError, setLoadError] = useState(false);
  // D-95 (откат owner 2026-08-16): тап по ящику открывает ОТДЕЛЬНЫЙ вид с вещами только этого
  // ящика («‹ назад» → комод). Инлайн-раскладка «на одном экране» (мульти-открытие, вещи
  // вклиниваются за ящиком) ЗАКОМЕНЧЕНА ниже по файлу — вернуть по слову owner'а.
  const [view, setView] = useState<'drawers' | DrawerKey>('drawers');
  const viewRef = useRef<'drawers' | DrawerKey>('drawers');
  // Направление сценового перехода (push = в ящик, pop = назад к комоду) — грамматика
  // навигации: вперёд приезжает справа, назад — слева.
  const [sceneDir, setSceneDir] = useState<'push' | 'pop' | 'none'>('none');
  // // ИНЛАЙН-РАСКЛАДКА (закомментировано, owner 2026-08-16):
  // const [openKeys, setOpenKeys] = useState<ReadonlySet<DrawerKey>>(new Set());
  // const openRef = useRef<ReadonlySet<DrawerKey>>(new Set());
  // D-95 edit mode («как иконки на айфоне»): лонгтап → перестановка/удаление ящиков; порядок
  // хранится на сервере (PUT /wardrobe/drawer-order) и переживает переустановку.
  const [editMode, setEditMode] = useState(false);
  const editRef = useRef(false);
  const [drawerOrderState, setDrawerOrderState] = useState<string[]>([]);
  // D-99: расцветки ящиков {ключ: id расцветки}. Пишутся по «Готово» в шторке, читаются вместе
  // с порядком (обе — пользовательская раскладка комода, одна строка настроек на бэке).
  const [drawerColors, setDrawerColorsState] = useState<Record<string, string>>({});
  // §3.3: слейт дня. `null` — ещё не знаем; пустой слейт от «не загрузился» отличается именно
  // так, и лента в первом случае показывает скелет, а не пустоту.
  const [slate, setSlate] = useState<DailySlate | null>(null);
  // ...а вот «не загрузился» от «ещё не ответил» одним `null` не отличить, и это стоило ленте
  // вечного скелетона: любой отказ навсегда оставлял её в фальшивой загрузке. Ошибку по-прежнему
  // НЕ показываем на весь экран — гардероб работает и без образа дня, — но лента про отказ знать
  // обязана, и не «был ли он», а КАКОЙ: повтор помогает только моргнувшей сети.
  const [slateFailure, setSlateFailure] = useState<WardrobeFetchFailure | null>(null);
  /** Ответ пришёл: он же снимает признак отказа — иначе «Повторить» осталось бы висеть после
   *  удачного повтора. */
  const applySlate = useCallback((s: DailySlate) => {
    setSlate(s);
    setSlateFailure(null);
  }, []);
  /** Отказ на слейте: запоминаем не факт, а КОД. Все три места, где слейт запрашивается, обязаны
   *  разбирать его одинаково — иначе на одном экране за один и тот же 403 будет и «Повторить», и
   *  честное объяснение. Что показать из этого, решает уже лента (`dailyEmpty.ts`). */
  const failSlate = useCallback((e: unknown) => {
    setSlateFailure(wardrobeFetchFailure(e instanceof ApiClientError ? e.status : 0));
  }, []);
  // §3.3: на ком рендерить образы. Отдельно от слейта: слейт зависит от выбора, а не наоборот —
  // пока модель не выбрана, рендерить не на ком, и сервер её и не рендерит.
  const [model, setModel] = useState<TryOnModel | null>(null);
  const [modelBusy, setModelBusy] = useState(false);
  const looksKnown = looks != null;
  const lookCount = looks?.length ?? 0;
  const colorSheetRef = useRef<DrawerColorHandle>(null);
  const addRef = useRef<AddWardrobeHandle>(null);
  const modelGuideRef = useRef<ModelPhotoHandle>(null);
  const modelPickerRef = useRef<ModelPickerHandle>(null);
  const viewerRef = useRef<LookViewerHandle>(null);
  const detailRef = useRef<WardrobeItemHandle>(null);
  const importRef = useRef<ImportFavoritesHandle>(null);
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Ids deleted this session — filtered out of every (re)fetch so an in-flight poll that predates
  // the delete can't momentarily resurrect the row (the poll replaces the whole list wholesale).
  const deletedIds = useRef<Set<number>>(new Set());
  // §4.7: вход-анимация играет один раз, на первом наполнении сетки (лочится таймером эффекта
  // ниже) — и повторно на reveal после партии (сбрасывается в onBatchStart). Стейт, не ref:
  // значение читается в рендере (cells) — линт react-hooks/refs.
  const [introDone, setIntroDone] = useState(false);

  // Seq-гард поллинга (ревью 2026-08-15): in-flight рефетч, стартовавший ДО optimistic-мутации
  // шторки, мог лечь ПОСЛЕ её fresh-ответа и откатить сетку к до-PATCH снимку. Каждая мутация
  // (onChanged/onAdded/onDeleted/батч) поднимает seq — устаревший ответ уходит в мусор.
  const loadSeq = useRef(0);
  /** `withPrefs: false` — не трогать пользовательскую раскладку комода (порядок ящиков и
   * расцветки). Их пишет ТОЛЬКО этот экран, и до «Готово» они живут локально: рефетч на фокусе
   * мог бы принести лишь старое серверное значение и молча стереть незакоммиченную перестановку
   * (ревью 2026-08-16, HIGH: уйти из редактора в «Образы» и вернуться — работа терялась). */
  const load = useCallback((opts?: { withPrefs?: boolean }) => {
    const withPrefs = opts?.withPrefs ?? true;
    const seq = ++loadSeq.current;
    getWardrobe()
      .then((page) => {
        if (seq !== loadSeq.current) return; // после запроса была мутация — ответ устарел
        // Бирки продолжает считать экран, а не `page.counts`: сервер не знает про вещи партии,
        // которые ещё летят (герой-цифра обязана прыгнуть в момент тапа — owner 2026-08-15).
        // Серверные агрегаты станут источником правды вместе с пагинацией.
        setItems(page.items.filter((r) => !deletedIds.current.has(r.id)));
      })
      // Первая загрузка упала → ЧЕСТНАЯ ошибка с «Повторить», НЕ «Собери свой первый образ»
      // (critique P1: false-empty читается как «гардероб пропал»). Фейл рефетча — тихий (данные есть).
      .catch(() => setItems((prev) => (prev == null ? (setLoadError(true), null) : prev)));
    // Ошибку глотаем тихо (данные не критичны для экрана), но НЕ выдаём молчание за ответ:
    // `looks` остаётся null, и строка не утверждает «пусто», пока не узнала.
    getLooks()
      .then((ls) => setLooks(ls.filter((l) => l.items.length > 0 || (l.title ?? '') !== '')))
      .catch(() => undefined);
    // Слейт считается на сервере раз в день, поэтому повторный вызов дёшев и возвращает те же
    // образы — экран можно перезагружать без страха, что комплект «перекрутится» под рукой.
    // Отказ не роняет экран — гардероб работает и без образа дня, — но и не притворяется
    // загрузкой: лента узнаёт, ЧЕМ он кончился (`slateFailure`), и говорит своими словами.
    getDailySlate()
      .then(applySlate)
      .catch(failSlate);
    getTryOnModel()
      .then(setModel)
      .catch(() => undefined);
    // Полки могли создаться в пикерах шторок — каждый load синхронизирует список.
    getWardrobeCategories()
      .then(setCustoms)
      .catch(() => undefined);
    if (withPrefs) {
      getDrawerOrder()
        .then((r) => setDrawerOrderState(r.order))
        .catch(() => undefined);
      getDrawerColors()
        .then((r) => setDrawerColorsState(r.colors))
        .catch(() => undefined);
    }
  }, [applySlate, failSlate]);

  useEffect(() => {
    load();
    return () => {
      if (pollTimer.current) clearTimeout(pollTimer.current);
    };
  }, [load]);


  // Poll while any item is still PENDING bg-removal (no WS event for wardrobe) — stops once settled.
  useEffect(() => {
    if (pollTimer.current) clearTimeout(pollTimer.current);
    if (items?.some((i) => i.bg_status === 'PENDING')) {
      pollTimer.current = setTimeout(load, POLL_MS);
    }
    return () => {
      if (pollTimer.current) clearTimeout(pollTimer.current);
    };
  }, [items, load]);

  const onAdded = useCallback((wi: WardrobeItem) => {
    loadSeq.current += 1;
    deletedIds.current.delete(wi.id); // re-adding a previously-deleted id → allow it back
    setItems((prev) => [wi, ...(prev ?? []).filter((i) => i.id !== wi.id)]);
  }, []);
  // Батч §3.1, третья итерация (owner 2026-08-14). Слоты СТАБИЛЬНЫ на всю партию: ключ ячейки не
  // меняется от «заглушка» до «вещь с вырезанным фоном», поэтому грид не перестраивается между
  // стадиями детекта и вырезки (вторая итерация меняла ключ ph→id — ячейка пересоздавалась,
  // фото перекачивалось с сервера, грид моргал). Готовая вещь ложится В СВОЙ слот; в основной
  // список всё переливается одним обновлением в самом конце (onBatchEnd).
  // Четвёртая итерация (owner 2026-08-15): переливка тоже должна быть невидимой — слот-ключ
  // закрепляется за вещью навсегда (slotKeyById), слот и вещь рисуются одним компонентом, а
  // счётчик учитывает партию с момента тапа. См. keyExtractor / renderTile / counts.
  const [slots, setSlots] = useState<(BatchStub & { item: WardrobeItem | null })[]>([]);
  // Локальный кадр вещи (пока фон не вырезан — без перекачки с сервера) и вечный слот-ключ
  // (ячейка партии не пересоздаётся на переливке — D-93/D-94). Стейт-карты, не ref'ы: читаются
  // в рендере (cells), пишутся только в onBatchProgress.
  const [localUris, setLocalUris] = useState<ReadonlyMap<number, string>>(new Map());
  const [slotKeys, setSlotKeys] = useState<ReadonlyMap<number, string>>(new Map());
  // Вторая фаза партии: id вещей, у которых после onBatchEnd ещё вырезается фон. Сет только
  // ставится (onBatchEnd) и сбрасывается новой партией — «все вырезаны» не хранится, а
  // ВЫЧИСЛЯЕТСЯ из items (bgCutting ниже): линт запрещает setState в эффекте поллинга.
  const [batchBgIds, setBatchBgIds] = useState<Set<number> | null>(null);
  // uri стаба по слот-ключу — для onBatchProgress (апдейтеры setState должны быть чистыми).
  const stubUriByKey = useRef<Map<string, string>>(new Map());
  const onBatchStart = useCallback((ss: BatchStub[]) => {
    // Сброс §4.7-замка: на снятии прелоадера комод появляется каскадом FadeInDown. Партия
    // задвигает открытый ящик (D-95): под котом — транзитный плоский грид стабов.
    setIntroDone(false);
    setSceneDir('none');
    viewRef.current = 'drawers';
    setView('drawers'); // партия возвращает на комод
    editRef.current = false;
    setEditMode(false); // и закрывает редактор
    stubUriByKey.current = new Map(ss.map((s) => [s.key, s.uri]));
    setBatchBgIds(null); // хвост прошлой партии не должен стабить её вещи в новой
    setSlots(ss.map((s) => ({ ...s, item: null })));
  }, []);
  const onBatchProgress = useCallback((key: string, wi: WardrobeItem) => {
    loadSeq.current += 1;
    deletedIds.current.delete(wi.id);
    const uri = stubUriByKey.current.get(key);
    if (uri != null) setLocalUris((m) => new Map(m).set(wi.id, uri));
    setSlotKeys((m) => new Map(m).set(wi.id, key));
    setSlots((prev) => prev.map((s) => (s.key === key ? { ...s, item: wi } : s)));
  }, []);
  const onBatchFail = useCallback((key: string) => {
    setSlots((prev) => prev.filter((s) => s.key !== key));
  }, []);
  const onBatchEnd = useCallback(() => {
    setSlots((prev) => {
      const done = prev.map((s) => s.item).filter((w): w is WardrobeItem => w != null);
      if (done.length) {
        const ids = new Set(done.map((w) => w.id));
        setItems((old) => [...done, ...(old ?? []).filter((i) => !ids.has(i.id))]);
        // Аплоад кончился, но партия «в полёте», пока у всех не вырезан фон.
        setBatchBgIds(ids);
      }
      return [];
    });
  }, []);
  // Готовые вырезки греем в кэш картинок ЗАРАНЕЕ (по рефетчам поллинга), чтобы reveal не качал
  // их с сервера на глазах у юзера.
  useEffect(() => {
    if (batchBgIds == null || items == null) return;
    prefetchImages(
      items.filter((i) => batchBgIds.has(i.id) && i.bg_status !== 'PENDING').map((i) => i.photo),
    );
  }, [items, batchBgIds]);
  // Вторая фаза жива, пока у кого-то из партии фон ещё PENDING; вещь, пропавшая из рефетча
  // (удалена), считается завершённой.
  const bgCutting = useMemo(
    () =>
      batchBgIds != null &&
      (items ?? []).some((i) => batchBgIds.has(i.id) && i.bg_status === 'PENDING'),
    [items, batchBgIds],
  );
  // Партия в полёте — от тапа «Добавить все» до вырезанного фона у ВСЕЙ партии (детали — у
  // блока прелоадера ниже).
  const batchActive = slots.length > 0 || bgCutting;
  // Подпись прелоадера — по ФАЗЕ. Пока вещи ещё грузятся, «раскладываем»; когда все на месте и
  // осталось только убрать фон — вторая фраза. Фон теперь убирает fashn-пэкшот (вешалку и
  // комнату маска не умела), а это ~20–30 с на вещь, а не 1–2 с, как раньше: без своей подписи
  // человек читал бы полминуты кота как зависание. Слово «разглаживаем» — owner 2026-09-04:
  // оно про то, что видно на выходе (вещь выпрямлена), а не про технику.
  const batchCaption =
    slots.length === 0 && bgCutting ? 'Разглаживаем, подожди чуть-чуть' : 'Раскладываем по местам';

  // Возврат на экран → перечитываем данные (owner 2026-08-16: счётчик образов не рос после
  // создания образа). Экран уходит в «Образы»/композер, а там можно создать и удалить образ И
  // добавить вещь в гардероб (AddWardrobeSheet живёт и в композере) — поэтому обновляем весь
  // набор, а не один счётчик. Первый фокус пропускаем: он совпадает с монтированием, где load()
  // уже отработал. Пока партия в полёте — не трогаем: её слоты живут локальным состоянием.
  const focusedOnce = useRef(false);
  const batchRef = useRef(false);
  useEffect(() => {
    batchRef.current = batchActive;
  }, [batchActive]);
  useFocusEffect(
    useCallback(() => {
      if (!focusedOnce.current) {
        focusedOnce.current = true;
        return;
      }
      // В редакторе раскладки не рефетчим вовсе: там локальны И порядок, и расцветки, а из
      // редактора можно уйти в «Образы» (шапка кликабельна) и вернуться (ревью, HIGH).
      if (!batchRef.current && !editRef.current) load({ withPrefs: false });
    }, [load]),
  );

  const onChanged = useCallback((wi: WardrobeItem) => {
    loadSeq.current += 1;
    setItems((prev) => (prev ?? []).map((i) => (i.id === wi.id ? wi : i)));
  }, []);
  const onDeleted = useCallback((id: number) => {
    loadSeq.current += 1;
    deletedIds.current.add(id);
    setItems((prev) => (prev ?? []).filter((i) => i.id !== id));
  }, []);
  // D-94: полка, созданная из пикеров шторок, — сразу биркой в фильтр-бар (не ждём load()).
  const onCategoryCreated = useCallback((cat: WardrobeCustomCategory) => {
    setCustoms((prev) => (prev.some((c) => c.id === cat.id) ? prev : [...prev, cat]));
  }, []);

  const openAdd = useCallback(() => addRef.current?.open(), []);
  const openImport = useCallback(() => importRef.current?.open(), []);
  const openLooks = useCallback(() => nav.navigate('Looks'), [nav]);

  /** §3.3: выбор готовой фигуры. Слейт перечитываем СРАЗУ: сервер на первом же запросе после
   * выбора создаёт образы и ставит отрисовку — без рефетча человек остался бы смотреть на пикер,
   * хотя работа уже пошла. */
  const onPickPreset = useCallback(
    (presetId: string) => {
      setModelBusy(true);
      setTryOnModelPreset(presetId)
        .then((m: TryOnModel) => {
          setModel(m);
          return getDailySlate();
        })
        .then(applySlate)
        .catch(() => showToast('Не получилось выбрать. Попробуй ещё раз.'))
        .finally(() => setModelBusy(false));
    },
    [applySlate, showToast],
  );

  const openModelGuide = useCallback(() => modelGuideRef.current?.open(), []);
  const openModelPicker = useCallback(() => modelPickerRef.current?.open(), []);

  // §3.3: экран выбора модели показывается САМ, пока модель не выбрана — при КАЖДОМ входе в
  // гардероб (owner 2026-08-26), а не один раз за запуск, как было сутки назад.
  //
  // Почему развернули. Прежняя редакция берегла человека от «стены на каждом открытии»: закрыл
  // сознательно — значит не хочет, приглашение в ленте подождёт. На практике оказалось хуже:
  // пропустив экран один раз, вернуться к нему было НЕЧЕМ — приглашение в ленте маленькое и
  // теряется, а другого входа нет вовсе. То есть выбор модели, без которого не работает ни один
  // рендер, можно было потерять навсегда одним случайным тапом по крестику.
  //
  // Владелец предлагал и жёсткий вариант — не пускать в гардероб без выбора. Взят мягкий: экран
  // возвращается, но закрывается, и человек внутри гардероба всё-таки оказывается. Между «не даём
  // пользоваться шкафом» и «настойчиво предлагаем» выбрано второе.
  //
  // Ref сбрасывается на УХОД с экрана, а не по таймеру: пока человек здесь, закрытый им экран
  // обратно не выпрыгивает.
  const modelPickerShown = useRef(false);
  useFocusEffect(
    useCallback(() => {
      return () => {
        modelPickerShown.current = false;
      };
    }, []),
  );
  useEffect(() => {
    if (modelPickerShown.current) return;
    if (model == null || model.chosen_url != null) return;
    modelPickerShown.current = true;
    modelPickerRef.current?.open();
  }, [model]);

  /** Перечитать слейт — рендер образа доехал. Тихо: не получилось, значит карточка просто
   * останется в ожидании до следующего открытия, а не покажет ошибку из-за моргнувшей сети. */
  /** Тап по карточке образа дня. Рендер есть — показываем его во весь экран: человек нажал
   * ИМЕННО на картинку, и вести его туда, где её нет, значит отнять то, ради чего он нажал.
   * Рендера ещё нет — смотреть не на что, ведём сразу в конструктор. */
  const onOpenDailyLook = useCallback(
    (lookId: number, url: string | null, hint?: LookHint) => {
      if (url) viewerRef.current?.open(lookId, url, hint);
      else nav.navigate('LookComposer', { lookId });
    },
    [nav],
  );

  /** D-119: положить образ дня в «Мои образы» прямо из просмотра (owner 2026-08-26: кнопка должна
   *  быть здесь, а не за переходом в конструктор). Ошибку показываем тостом и НЕ закрываем
   *  просмотр: закрыть после неудачи значило бы сделать вид, что всё получилось. */
  const saveDailyFromViewer = useCallback(
    async (lookId: number) => {
      try {
        await saveDailyLook(lookId);
        haptics.commit();
        showToast('Образ сохранён в «Мои образы»');
      } catch (e) {
        haptics.oops();
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось сохранить.');
        throw e;
      }
    },
    [showToast],
  );

  const refreshSlate = useCallback(() => {
    getDailySlate()
      .then(applySlate)
      .catch(failSlate);
  }, [applySlate, failSlate]);

  /** «Повторить» из ленты. Признак отказа снимаем СРАЗУ, до ответа: карточка возвращается в
   *  скелетон, и тап получает видимый ответ вместо секунд тишины. Провалится ещё раз — строка с
   *  «Повторить» вернётся сама. Вечным этот скелетон не станет: у запроса есть потолок в
   *  пятнадцать секунд, после которого промис отвергается (`api` в `api/client.ts`). */
  const retrySlate = useCallback(() => {
    setSlateFailure(null);
    refreshSlate();
  }, [refreshSlate]);

  /** D-121: убрать сегодняшнее предложение из ленты (owner 2026-08-26: «главное, чтобы юзер мог
   *  убрать из ленты образ, который сделал не он»).
   *
   *  Без подтверждающей модалки: отмена ждёт в тосте, а тост живёт в корне табов и переживает
   *  уход с экрана — то есть Undo работает даже после того, как просмотр закрылся. Модальный
   *  вопрос на каждое «не понравилось» отвадил бы от самого действия. */
  const hideDailyFromViewer = useCallback(
    (lookId: number) => {
      void hideDailyLook(lookId)
        .then(() => {
          haptics.tick();
          refreshSlate();
          showToast('Образ скрыт из ленты', {
            variant: 'action',
            onPress: () => {
              void unhideDailyLook(lookId)
                .then(refreshSlate)
                .catch(() => showToast('Не получилось вернуть образ.'));
            },
          });
        })
        .catch((e: unknown) => {
          haptics.oops();
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось скрыть образ.');
        });
    },
    [refreshSlate, showToast],
  );

  // Counts drive the tag badges; the filtered `visible` list drives the grid. Партия входит в
  // total СРАЗУ: герой-цифра прыгает один раз в момент «Добавить все» (прямой ответ на тап) и
  // дальше не меняется ни на детекте, ни на переливке onBatchEnd — скачок счётчика на стыке
  // стадий выдавал внутреннюю кухню (owner 2026-08-15). Бирки тикают по мере детекта: это
  // прогресс без границы стадий; бакет слота известен только после ответа сервера.
  const { counts, customCounts, total } = useMemo(() => {
    const c = Object.fromEntries(WARDROBE_BUCKETS.map((b) => [b, 0])) as Record<
      WardrobeBucket,
      number
    >;
    // D-94: категория у вещи одна — полка ?? бакет; вещь на полке НЕ считается в бакете
    // (Σ бакетов ≠ total — осознанный слом старого инварианта, см. bucketOf).
    const cc: Record<number, number> = {};
    const tally = (it: WardrobeItem) => {
      if (it.custom_category_id != null) cc[it.custom_category_id] = (cc[it.custom_category_id] ?? 0) + 1;
      else c[bucketOf(it)] += 1;
    };
    const slotIds = new Set(
      slots.map((s) => s.item?.id).filter((id): id is number => id != null),
    );
    const rest = (items ?? []).filter((i) => !slotIds.has(i.id));
    for (const s of slots) if (s.item) tally(s.item);
    for (const it of rest) tally(it);
    return { counts: c, customCounts: cc, total: rest.length + slots.length };
  }, [items, slots]);

  // D-95: сетка комода — базовые ящики (список тот же, что в пикере категории: разъезд этих
  // двух списков означал бы ящик, в который нельзя положить, или категорию без ящика),
  // полки, «Другое» (только непустой) и «+».
  const drawers = useMemo<DrawerEntry[]>(() => {
    const base = WARDROBE_PICKER_BUCKETS.map((b) => ({
      drawerKey: b as DrawerKey,
      label: BUCKET_LABEL[b],
      count: counts[b] ?? 0,
    }));
    const shelves = customs.map((c) => ({
      drawerKey: `c${c.id}` as DrawerKey,
      label: c.name,
      count: customCounts[c.id] ?? 0,
    }));
    const other =
      (counts.OTHER ?? 0) > 0
        ? [{ drawerKey: 'OTHER' as DrawerKey, label: BUCKET_LABEL.OTHER, count: counts.OTHER }]
        : [];
    // D-95 edit mode: сохранённый юзером порядок; известные ключи по нему, новые — в конце в
    // дефолтном порядке (sort стабильный), «+» всегда последний.
    const rank = new Map(drawerOrderState.map((k, i) => [k, i]));
    const sortable = [...base, ...shelves, ...other];
    sortable.sort((a, b) => {
      const ai = rank.get(a.drawerKey as string);
      const bi = rank.get(b.drawerKey as string);
      if (ai != null && bi != null) return ai - bi;
      if (ai != null) return -1;
      if (bi != null) return 1;
      return 0;
    });
    return [...sortable, { drawerKey: 'create' as const, label: '', count: null }];
  }, [counts, customCounts, customs, drawerOrderState]);

  type GridEntry = WardrobeItem | (BatchStub & { item: WardrobeItem | null }) | DrawerEntry;
  // Партия — транзитный плоский грид стабов под котом; комод — только ящики; открытый ящик —
  // отдельный вид с вещами ТОЛЬКО его категории (`c<id>` — по полке; бакет ловит вещи БЕЗ полки,
  // категория у вещи одна — D-94).
  const data = useMemo<GridEntry[]>(() => {
    const slotIds = new Set(
      slots.map((s) => s.item?.id).filter((id): id is number => id != null),
    );
    if (batchActive)
      return [...slots, ...(items ?? []).filter((i) => !slotIds.has(i.id))];
    if (view === 'drawers') return drawers;
    const customId = /^c\d+$/.test(view) ? Number(view.slice(1)) : null;
    return (items ?? []).filter((i) => {
      if (slotIds.has(i.id)) return false;
      if (customId != null) return i.custom_category_id === customId;
      return i.custom_category_id == null && bucketOf(i) === view;
    });
  }, [items, view, slots, drawers, batchActive]);

  /* ИНЛАЙН-РАСКЛАДКА «на одном экране» (закомментировано по слову owner 2026-08-16 — вернуть,
     если решим снова раскладывать вещи прямо в гриде комода; мульти-открытие ящиков + вещи
     вклиниваются сразу за своим ящиком, соседи съезжают layout-анимацией):
  const data = useMemo<GridEntry[]>(() => {
    ...
    const itemsOf = (k: DrawerKey): WardrobeItem[] => { ...фильтр по полке/бакету... };
    const list: GridEntry[] = [];
    for (const d of drawers) {
      list.push(d);
      if (d.drawerKey !== 'create' && openKeys.has(d.drawerKey)) list.push(...itemsOf(d.drawerKey));
    }
    return list;
  }, [items, openKeys, slots, drawers, batchActive]);
  const toggleDrawer = useCallback((k: DrawerKey) => {
    const next = new Set(openRef.current);
    if (next.has(k)) next.delete(k);
    else next.add(k);
    openRef.current = next;
    setOpenKeys(next);
  }, []); */

  // Открытый вид: подпись для строки «‹ назад».
  const openLabel =
    view === 'drawers'
      ? ''
      : /^c\d+$/.test(view)
        ? (customs.find((c) => `c${c.id}` === view)?.name ?? 'Полка')
        : BUCKET_LABEL[view as WardrobeBucket];

  const goView = useCallback((v: 'drawers' | DrawerKey) => {
    // D-115: вход в ящик — шаг карты поведения между «открыл гардероб» и «что-то сделал с
    // вещью». Без него из 21% сессий с гардеробом не видно, дошли ли люди дальше комода.
    // Само название ящика не шлём: это уже профиль вкусов, а не навигация.
    if (v !== 'drawers') track('client:tap', { target: 'wardrobe_drawer_open' });
    setSceneDir(v === 'drawers' ? 'pop' : 'push');
    viewRef.current = v;
    setView(v);
  }, []);

  // ---- D-95 edit mode ----
  // Вход: лонгтап по ящику (только закрытый комод — открытые задвигаются здесь же).
  const enterEdit = useCallback(() => {
    setSceneDir('none'); // вход/выход редактора — fade, не направленный въезд
    viewRef.current = 'drawers';
    setView('drawers');
    editRef.current = true;
    setEditMode(true);
  }, []);
  // Актуальный порядок для exitEdit без пересоздания колбэка на каждый драг.
  const drawerOrderStateRef = useRef<string[]>([]);
  useEffect(() => {
    drawerOrderStateRef.current = drawerOrderState;
  }, [drawerOrderState]);
  const exitEdit = useCallback(() => {
    setSceneDir('none'); // fade-выход (залипший push/pop давал рывок вбок — owner 2026-08-16)
    editRef.current = false;
    setEditMode(false);
    // Контракт сохранения (гейт BA): PUT один раз на выходе из редактора (не на каждый драг);
    // локально порядок уже применён; фейл сети — честный диалог, порядок доедет со следующего
    // выхода из редактора.
    setDrawerOrder(drawerOrderStateRef.current).catch(() =>
      notifyDialog({
        title: 'Порядок не сохранился',
        body: 'Проверь связь — он применится в этой сессии, но не запомнится.',
      }),
    );
  }, []);
  // Живой реордер по ходу драга: полный порядок = текущая раскладка комода без «+».
  const onMoveDrawer = useCallback(
    (key: string, index: number) => {
      const keys = drawers
        .filter((d) => d.drawerKey !== 'create')
        .map((d) => d.drawerKey as string);
      const from = keys.indexOf(key);
      if (from < 0 || index === from) return;
      keys.splice(from, 1);
      keys.splice(Math.min(index, keys.length), 0, key);
      setDrawerOrderState(keys);
    },
    [drawers],
  );
  const onDeleteDrawer = useCallback(
    (key: string) => {
      const id = Number(key.slice(1));
      const name = customs.find((c) => c.id === id)?.name ?? 'шкаф';
      // Owner 2026-08-15: удаление ящика удаляет и его вещи — говорим об этом прямо.
      void confirmDialog({
        title: `Удалить «${name}»?`,
        body: 'Шкаф удалится вместе со всеми вещами в нём. Это не отменить.',
        confirmLabel: 'Удалить',
      }).then((yes) => {
        if (!yes) return;
        loadSeq.current += 1;
        return deleteWardrobeCategory(id)
          .then(() => {
            setCustoms((prev) => prev.filter((c) => c.id !== id));
            setItems((prev) => (prev ?? []).filter((i) => i.custom_category_id !== id));
            setDrawerOrderState((prev) => prev.filter((k) => k !== key));
          })
          .catch(() => notifyDialog({ title: 'Не получилось удалить', body: 'Попробуй ещё раз.' }));
      });
    },
    [customs],
  );
  const editDrawers = useMemo<EditDrawer[]>(
    () =>
      drawers
        .filter((d) => d.drawerKey !== 'create')
        .map((d) => ({
          key: d.drawerKey as string,
          label: d.label,
          count: d.count ?? 0,
          deletable: /^c\d+$/.test(d.drawerKey as string),
          colorway: drawerColors[d.drawerKey as string],
        })),
    [drawers, drawerColors],
  );

  // D-99: шестерёнка ящика → шторка расцветки. Коммит по «Готово»: оптимистично красим локально
  // и пишем словарь целиком (контракт как у порядка ящиков); фейл — честный откат и тост, иначе
  // юзер остался бы с цветом, которого на сервере нет.
  const openColorway = useCallback(
    (key: string) => {
      const d = editDrawers.find((x) => x.key === key);
      if (d == null) return;
      haptics.tick();
      colorSheetRef.current?.open({
        key,
        label: d.label,
        count: d.count,
        colorway: drawerColors[key] ?? DEFAULT_ART_ID,
      });
    },
    [editDrawers, drawerColors],
  );
  const onSaveColorway = useCallback(
    (key: string, colorway: string) => {
      const prev = drawerColors;
      const next = { ...prev, [key]: colorway };
      setDrawerColorsState(next);
      haptics.commit();
      setDrawerColors(next).catch(() => {
        setDrawerColorsState(prev);
        showToast('Расцветка не сохранилась — проверь связь.');
      });
    },
    [drawerColors, showToast],
  );
  // Android hardware/gesture back закрывает открытый ящик, а не выкидывает из таба (гейты BA+UX).
  useFocusEffect(
    useCallback(() => {
      const sub = BackHandler.addEventListener('hardwareBackPress', () => {
        if (editRef.current) {
          exitEdit(); // back выходит из редактора с сохранением порядка (единый контракт PUT)
          return true;
        }
        if (viewRef.current !== 'drawers') {
          setSceneDir('pop');
          viewRef.current = 'drawers';
          setView('drawers'); // back с открытого ящика — к комоду, из таба не выкидывает
          return true;
        }
        return false;
      });
      return () => sub.remove();
    }, [exitEdit]),
  );

  // Идущая партия — уже не пустой шкаф: empty-state сменяется прелоадером немедленно.
  const empty = items != null && items.length === 0 && slots.length === 0;
  // Прелоадер партии: зона комода/грида под котом, в гриде шимер-стабы, пилюля добавления
  // спрятана — второй батч поверх первого не стартануть. Состояние живёт здесь, а не в шторке,
  // поэтому уход на другой таб/экран и возврат прелоадер переживает: табы не размонтируются,
  // цикл загрузки в AddWardrobeSheet продолжает крутиться. Сам флаг batchActive — выше (нужен
  // data-свитчу).
  const reduceMotion = useReducedMotion();

  // §4.7 (гейты 2026-08-14): вход-анимация играет ОДИН раз, на первом наполнении сетки. Без
  // гейта FadeInDown перезапускался на каждой ячейке, которую виртуализация пересоздала при
  // скролле назад, и на каждой смене фильтра — постоянное мельтешение вместо приветствия.
  useEffect(() => {
    // Во время партии замок не защёлкиваем: каскад должен сыграть на reveal после прелоадера.
    if (items != null && items.length > 0 && !batchActive && !introDone) {
      // Даём каскаду доиграть (320 + 10*36 ≈ 700мс) и запираем (setState в таймере, не в теле).
      const t = setTimeout(() => {
        setIntroDone(true);
      }, 800);
      return () => clearTimeout(t);
    }
  }, [items, batchActive, introDone]);

  // Без шахматного сдвига (owner 2026-07-23): с обрезанными разнокалиберными силуэтами
  // дополнительный вертикальный сдвиг читался как бардак, а не ритм.
  // Тап по плитке — через стабильный колбэк: чтение detailRef внутри useMemo линт считает
  // рендер-чтением рефа, внутри useCallback — нет (тело исполняется только по событию).
  const openDetail = useCallback((wi: WardrobeItem) => detailRef.current?.open(wi), []);

  // D-95: перестановка вещи ВНУТРИ открытого шкафа (owner 2026-08-16): локальный reorder
  // подмножества вида внутри глобального списка + PUT нового порядка (sort_order на бэке).
  const onReorderItem = useCallback(
    (id: number, toIndex: number) => {
      const v = viewRef.current;
      if (v === 'drawers') return;
      const customId = /^c\d+$/.test(v) ? Number(v.slice(1)) : null;
      const inView = (i: WardrobeItem) =>
        customId != null
          ? i.custom_category_id === customId
          : i.custom_category_id == null && bucketOf(i) === v;
      const prev = items ?? [];
      const subsetIdx: number[] = [];
      const subset: WardrobeItem[] = [];
      prev.forEach((it, gi) => {
        if (inView(it)) {
          subsetIdx.push(gi);
          subset.push(it);
        }
      });
      const from = subset.findIndex((s) => s.id === id);
      if (from < 0) return;
      const to = Math.max(0, Math.min(toIndex, subset.length - 1));
      if (to === from) return;
      const arr = [...subset];
      const [moved] = arr.splice(from, 1);
      if (!moved) return;
      arr.splice(to, 0, moved);
      const next = [...prev];
      subsetIdx.forEach((gi, j) => {
        const val = arr[j];
        if (val) next[gi] = val;
      });
      loadSeq.current += 1;
      haptics.tick();
      setItems(next);
      // Молчать нельзя: порядок вещей приходит с сервера, и следующий рефетч откатит
      // перестановку — юзер должен знать, что она не сохранилась (ревью 2026-08-16).
      setWardrobeItemsOrder(arr.map((s) => s.id)).catch(() =>
        showToast('Порядок не сохранился — проверь связь.'),
      );
    },
    [items, showToast],
  );

  // D-95 drag (owner 2026-08-16): дроп вещи на ящик = смена категории, та же семантика, что в
  // пикере шторки: бакет сохраняет тонкую группу (collapse-guard), полка не трогает group_key.
  const onDropItem = useCallback(
    (id: number, drawerCellKey: string) => {
      const k = drawerCellKey.startsWith('d:') ? drawerCellKey.slice(2) : drawerCellKey;
      if (k === 'create') return;
      const it = (items ?? []).find((i) => i.id === id);
      if (!it) return;
      const ownKey = it.custom_category_id != null ? `c${it.custom_category_id}` : bucketOf(it);
      if (ownKey === k) return; // дроп в свой же ящик — no-op
      loadSeq.current += 1;
      haptics.tick();
      const rollback = () =>
        setItems((p) => (p ?? []).map((i) => (i.id === id ? it : i)));
      const applyFresh = (fresh: WardrobeItem) =>
        setItems((p) => (p ?? []).map((i) => (i.id === id ? fresh : i)));
      if (/^c\d+$/.test(k)) {
        const cid = Number(k.slice(1));
        setItems((p) =>
          (p ?? []).map((i) => (i.id === id ? { ...i, custom_category_id: cid } : i)),
        );
        setWardrobeCustomCategory(id, cid).then(applyFresh).catch(rollback);
      } else {
        const b = k as WardrobeBucket;
        const fineKept =
          it.group_key != null && collapseToBucket(it.group_key) === b ? it.group_key : b;
        setItems((p) =>
          (p ?? []).map((i) =>
            i.id === id ? { ...i, group_key: fineKept, custom_category_id: null } : i,
          ),
        );
        setWardrobeGroup(id, fineKept).then(applyFresh).catch(rollback);
      }
    },
    [items],
  );

  // D-95: ячейки анимированного грида. Ящики и стабы получают intro-drop (замок §4.7 у
  // introDone); вещи открытого ящика — spawnFromKey: грид сам «выдвигает» их из ящика и
  // «задвигает» обратно при закрытии, двигая соседей.
  const cells = useMemo<AnimatedGridCell[]>(
    () =>
      data.map((entry, i) => {
        const introDelayMs = introDone ? undefined : Math.min(i, 10) * 36;
        if ('drawerKey' in entry) {
          const k = entry.drawerKey;
          return {
            key: `d:${k}`,
            introDelayMs,
            element: (
              <WardrobeDrawerTile
                label={entry.label}
                count={entry.count}
                colorway={drawerColors[k]}
                open={false}
                // Ложная сработка refs-правила: onPress исполняется по тапу, не в рендере
                // (goView пишет viewRef только в обработчике; прецедент — RangeSlider).
                 
                onPress={() => (k === 'create' ? setCreateOpen(true) : goView(k))}
                onLongPress={k === 'create' ? undefined : enterEdit}
              />
            ),
          };
        }
        // Вся партия — от слота до вырезки фона — шимер-стаб БЕЗ фото под котом (D-93/D-94);
        // гейт batchActive обязателен: batchBgIds после конца фазы не чистится (см. bgCutting).
        const real = 'uri' in entry ? entry.item : entry;
        const stub =
          'uri' in entry || (batchActive && batchBgIds != null && batchBgIds.has(entry.id));
        const key =
          'uri' in entry ? entry.key : (slotKeys.get(entry.id) ?? String(entry.id));
        if (stub || real == null) return { key, introDelayMs, element: <WardrobeStubTile /> };
        // Свой ящик вещи выводится из неё самой (полка ?? бакет) — при нескольких открытых
        // каждая вещь помечена ящиком, из которого «выпала».
        const spawnFromKey = !batchActive
          ? `d:${real.custom_category_id != null ? `c${real.custom_category_id}` : bucketOf(real)}`
          : undefined;
        return {
          key,
          spawnFromKey,
          introDelayMs: spawnFromKey == null ? introDelayMs : undefined,
          dragId: batchActive ? undefined : real.id, // D-95 drag: вещь можно утащить на ящик
          element: (
            <WardrobeTile
              item={real}
              // Пока фон не вырезан (одиночные добавления) — локальный кадр вместо серверного.
              overrideUri={
                real.bg_status === 'PENDING' ? localUris.get(real.id) : undefined
              }
              // Ложная сработка refs-правила: тап-обработчик, не рендер-чтение (см. выше).
               
              onPress={() => openDetail(real)}
            />
          ),
        };
      }),
    [data, batchActive, batchBgIds, goView, enterEdit, introDone, slotKeys, localUris, openDetail, drawerColors],
  );

  // D-92-амендмент: гардероб стал корнем таба, а у корня таба нет «назад» — стрелка либо увела бы
  // из табов, либо висела мёртвой. Looks и LookComposer остаются пушами корневого стека и свои
  // стрелки сохраняют.
  return (
    <Screen title="Гардероб">
      <View style={styles.body}>
        {items == null && loadError ? (
          <View style={styles.errorWrap}>
            <Text style={styles.errorTitle}>Не получилось загрузить гардероб</Text>
            <Text style={styles.errorBody}>Проверь связь и попробуй ещё раз.</Text>
            <View style={styles.errorAction}>
              <Button
                label="Повторить"
                onPress={() => {
                  setLoadError(false); // сброс тут, не в load() (react-hooks/set-state-in-effect)
                  load();
                }}
              />
            </View>
          </View>
        ) : items == null ? (
          <View style={styles.gridPad}>
            <View style={styles.skelRow}>
              <Skeleton height={210} rounded={20} style={styles.skel} />
              <Skeleton height={210} rounded={20} style={styles.skel} />
            </View>
            <View style={styles.skelRow}>
              <Skeleton height={210} rounded={20} style={styles.skel} />
              <Skeleton height={210} rounded={20} style={styles.skel} />
            </View>
          </View>
        ) : empty ? (
          <View style={styles.emptyWrap}>
            {/* Рейл с тремя призрачными «вешалками» — санкционированная §5 иллюстрация из Views. */}
            <View style={styles.rail} />
            <View style={styles.hangerRow}>
              {[-2, 0, 2].map((deg, i) => (
                <Animated.View
                  key={deg}
                  entering={FadeInDown.duration(520)
                    .delay(i * 80)
                    .easing(EASING_FN)
                    .reduceMotion(ReduceMotion.System)}
                >
                  {/* Наклон — на внутреннем View: entering не должен делить transform (см. renderTile). */}
                  <View style={[styles.hanger, { transform: [{ rotate: `${deg}deg` }] }]}>
                    <Ionicons name="shirt-outline" size={30} color={color.muted} style={styles.hangerIcon} />
                  </View>
                </Animated.View>
              ))}
            </View>
            <Text style={styles.emptyTitle}>Собери свой первый образ</Text>
            <Text style={styles.emptyBody}>
              Добавь 3 вещи — свои или из ленты. Мы уберём фон, чтобы их было удобно примерять.
            </Text>
            <View style={styles.emptyActions}>
              {/* Честный лейбл (гейты §8): кнопка открывает ГАЛЕРЕЮ с мультивыбором, а не камеру —
                  «Сфотографировать» обещала не то, что происходило. */}
              <Button label="Добавить вещи" onPress={openAdd} />
              <Button label="Добавить из понравившегося" variant="ghost" onPress={openImport} />
            </View>
          </View>
        ) : (
          <>
            {/* D-95: обычный ScrollView + собственный анимированный грид (см. комментарий в
                WardrobeAnimatedGrid — FlatList не умеет layout-анимации в колонках; §4.7-контракт
                виртуализации для этого экрана снят осознанно). Машхед уезжает со скроллом. */}
            <Animated.ScrollView
              contentContainerStyle={[styles.grid, { paddingBottom: insets.bottom + 132 }]}
              showsVerticalScrollIndicator={false}
            >
              <View style={styles.masthead}>
                  <View style={styles.heroRow}>
                    <AnimatedNumber value={total} style={styles.heroNumber} />
                    {/* Герой считает ВЕЩИ, строка ниже считает ОБРАЗЫ: один датум — один
                        владелец. Раньше число образов печаталось дважды в пятидесяти точках друг
                        от друга (тут и счётчиком в плашке), причём в разных контейнерах: близость
                        говорила «связаны», рамка — «нет». */}
                    <Text style={styles.heroCaption}>{pluralThings(total)}</Text>
                  </View>
                  {/* §3.3: строку «Образы» ЗАМЕНИЛА лента «Сегодня» (2026-08-25). Не ради
                      высоты машхеда — хотя и она была на пределе, — а потому что строка и лента
                      про одно и то же: два входа в образы в сантиметре друг от друга дают ровно
                      ту путаницу, которую ресёрч назвал главным риском двух поверхностей (сбивают
                      не поверхности, а два похожих глагола рядом). Работа строки — счётчик и
                      проход в лукбук — переехала в ссылку заголовка ленты справа, а ручная сборка
                      стала на тап ближе: раньше до неё было два (строка → лукбук → пилюля).

                      ЗНАКА В ЭТОМ СЛОТЕ НЕТ СОЗНАТЕЛЬНО (owner 2026-08-17, после двух отказов:
                      веер из пользовательских фото — «кринжа», Lottie-клипарт — «фигня»). Прогон
                      impeccable + UX-гейта показал, что дело не в качестве ассета: иконки
                      «образа» не существует ни в одном доступном наборе, а близкие глифы заняты
                      (`hanger` — таб гардероба, `albums` — лента, `sparkles` — метка «Примерен»);
                      рисовать свой глиф запрещено (B-33). Теперь слот тем более занят: карточки
                      образов — сами по себе изображение, и знак рядом с ними лишний.
                      Не возвращать, не подобрав сначала ответ на всё перечисленное. */}
                  <TodayStrip
                    slate={slate}
                    slateFailure={slateFailure}
                    onRetrySlate={retrySlate}
                    looks={looks}
                    onOpenOwnLook={(lookId: number) => nav.navigate('LookComposer', { lookId })}
                    lookCount={lookCount}
                    looksKnown={looksKnown}
                    onOpenLooks={openLooks}
                    onOpenLook={onOpenDailyLook}
                    onCompose={() => nav.navigate('LookComposer', {})}
                    onAdd={(bucket?: WardrobePickerBucket) => addRef.current?.open(bucket)}
                    onRendered={refreshSlate}
                    model={model}
                    onPickModel={openModelPicker}
                  />
                {/* D-95: фильтр-бара нет; в виде категории тут строка «‹ Имя · N» (бар
                    редактора живёт ВНУТРИ edit-сцены — иначе его схлоп дёргал layout). */}
                {!editMode && !batchActive && view !== 'drawers' ? (
                  <Pressable
                    onPress={() => goView('drawers')}
                    style={styles.backRow}
                    hitSlop={6}
                    accessibilityRole="button"
                    accessibilityLabel={`Назад ко всем шкафам, открыт ${openLabel}`}
                  >
                    <Ionicons name="chevron-back" size={20} color={color.ink} />
                    <Text style={styles.backLabel} numberOfLines={1}>
                      {openLabel}
                    </Text>
                    <Text style={styles.backCount}> · {data.length}</Text>
                  </Pressable>
                ) : null}
              </View>
              {editMode ? (
                // Редактор — такая же СЦЕНА (fade-вход/выход через тот же key-механизм ниже
                // не нужен: свой ремаунт по editMode + entering).
                <Animated.View
                  key="edit"
                  entering={FadeIn.duration(180).delay(80).reduceMotion(ReduceMotion.System)}
                  exiting={FadeOut.duration(110).reduceMotion(ReduceMotion.System)}
                >
                  <View style={styles.editBar}>
                    <Text style={styles.editHint}>Перетащи шкафы как удобно</Text>
                    <Pressable
                      onPress={exitEdit}
                      hitSlop={8}
                      accessibilityRole="button"
                      accessibilityLabel="Готово"
                    >
                      <Text style={styles.editDone}>Готово</Text>
                    </Pressable>
                  </View>
                  <DrawerEditGrid
                    drawers={editDrawers}
                    onMove={onMoveDrawer}
                    onDelete={onDeleteDrawer}
                    onColorway={openColorway}
                  />
                </Animated.View>
              ) : (
                <>
                  {/* Сценовый переход (owner 2026-08-16, финал итераций): ДВЕ ФАЗЫ без
                      наложений — старая сцена целиком гаснет (exiting на ОБЁРТКЕ — один снапшот,
                      не по-ячейковый: тот дотаивал вещами поверх ящиков), новая въезжает следом
                      с задержкой, направленно: в ящик — справа (push), к комоду — слева (pop).
                      Мгновенный свап читался «морганием», одновременный кроссфейд — «поломкой». */}
                  <Animated.View
                    key={batchActive ? 'batch' : view}
                    exiting={FadeOut.duration(110).reduceMotion(ReduceMotion.System)}
                    entering={
                      sceneDir === 'push'
                        ? FadeInRight.duration(200)
                            .delay(110)
                            .easing(EASING_FN)
                            .reduceMotion(ReduceMotion.System)
                        : sceneDir === 'pop'
                          ? FadeInLeft.duration(200)
                              .delay(110)
                              .easing(EASING_FN)
                              .reduceMotion(ReduceMotion.System)
                          : FadeIn.duration(180).delay(80).reduceMotion(ReduceMotion.System)
                    }
                  >
                    <WardrobeAnimatedGrid
                      cells={cells}
                      onDropItem={view === 'drawers' ? onDropItem : undefined}
                      onReorderItem={view !== 'drawers' ? onReorderItem : undefined}
                    />
                  </Animated.View>
                  {!batchActive && view !== 'drawers' && data.length === 0 ? (
                    <View style={styles.catEmpty}>
                      <Text style={styles.catEmptyText}>В этом шкафу пока пусто.</Text>
                    </View>
                  ) : null}
                </>
              )}
            </Animated.ScrollView>

            {/* Кот-прелоадер (owner-supplied Lottie) ПОВЕРХ зоны бирок и грида — шимер-стабы
                видны под ним. pointerEvents none: скролл и жесты проходят сквозь. Reduce-motion →
                статичный кадр. */}
            {batchActive ? (
              <View
                style={styles.batchOverlay}
                pointerEvents="none"
                // `accessible`: без него роль progressbar на голом View не экспонируется, а
                // скринридер читал подпись дважды — как лейбл и как обычный текст (ревью 2026-09-04).
                accessible
                accessibilityRole="progressbar"
                accessibilityLabel={batchCaption}
              >
                <LottieView
                  source={BATCH_ANIM}
                  autoPlay={!reduceMotion}
                  loop
                  style={styles.batchLottie}
                />
                <Text style={styles.batchCaption}>{batchCaption}</Text>
              </View>
            ) : null}

            {/* Одна плавающая пилюля (owner 2026-07-23): оба пути добавления живут ВНУТРИ шторки —
                строка «Из „Мои вещи"» показывается там до выбора фото. Во время партии спрятана
                (owner 2026-08-15) — пока грузится, второй заход не нужен. */}
            {batchActive || editMode ? null : (
              <View
                style={[styles.pillsWrap, { paddingBottom: Math.max(insets.bottom, space.md) }]}
                pointerEvents="box-none"
              >
                <Pressable
                  onPress={openAdd}
                  style={({ pressed }) => [
                    styles.pillDark,
                    pressed ? styles.pillDarkPressed : null,
                  ]}
                  accessibilityRole="button"
                  accessibilityLabel="Добавить вещь"
                >
                  <Text style={styles.pillDarkText}>+ Добавить вещь</Text>
                </Pressable>
              </View>
            )}
          </>
        )}
      </View>

      <AddWardrobeSheet
        ref={addRef}
        onAdded={onAdded}
        onBatchStart={onBatchStart}
        onBatchProgress={onBatchProgress}
        onBatchFail={onBatchFail}
        onBatchEnd={onBatchEnd}
        onImportPress={openImport}
        onCategoryCreated={onCategoryCreated}
      />
      <LookViewer
        ref={viewerRef}
        onSaveDaily={saveDailyFromViewer}
        onHideDaily={hideDailyFromViewer}
        onOpenComposer={(lookId) => nav.navigate('LookComposer', { lookId })}
      />
      <ModelPickerScreen
        ref={modelPickerRef}
        presets={model?.presets ?? []}
        chosenPresetId={model?.chosen_preset_id ?? null}
        ownPhotoUri={model?.chosen_preset_id == null ? (model?.chosen_url ?? null) : null}
        onPickPreset={onPickPreset}
        onUseOwnPhoto={openModelGuide}
        busy={modelBusy}
      />
      <ModelPhotoSheet
        ref={modelGuideRef}
        exampleGoodUri={model?.photo_guide?.good_url}
        exampleBadUri={model?.photo_guide?.bad_url}
        onSaved={(m) => {
          setModel(m);
          // Слейт перечитываем сразу: сервер на первом же запросе после выбора создаёт образы и
          // ставит отрисовку. Без рефетча человек смотрел бы на пикер, хотя работа уже пошла.
          getDailySlate()
            .then(applySlate)
            .catch(failSlate);
        }}
        onBack={openModelPicker}
      />
      <WardrobeItemSheet
        ref={detailRef}
        onChanged={onChanged}
        onDeleted={onDeleted}
        onCategoryCreated={onCategoryCreated}
      />
      <ImportFavoritesSheet ref={importRef} onAdded={onAdded} />
      {/* D-99: расцветка одного ящика — открывается шестерёнкой из режима редактирования. */}
      <DrawerColorSheet ref={colorSheetRef} onSave={onSaveColorway} />
      {/* D-94: «+ Своя категория» из фильтр-бара — новая полка появляется биркой сразу. */}
      <CreateCategoryDialog
        visible={createOpen}
        onCreated={(cat) =>
          setCustoms((prev) => (prev.some((c) => c.id === cat.id) ? prev : [...prev, cat]))
        }
        onClose={() => setCreateOpen(false)}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { flex: 1 },
  gridPad: { padding: space.gutter, gap: 14 },
  skelRow: { flexDirection: 'row', gap: 12 },
  skel: { flex: 1 },
  // ---- masthead (шапка списка — уезжает со скроллом) ----
  masthead: { gap: 12, paddingBottom: 4, paddingTop: 2 },
  heroRow: { flexDirection: 'row', alignItems: 'baseline', gap: 10 },
  heroNumber: {
    fontFamily: font.display,
    fontSize: 56,
    lineHeight: 60,
    letterSpacing: -1.5,
    color: color.ink,
  },
  heroCaption: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
  // ---- grid (D-95: раскладку ячеек считает WardrobeAnimatedGrid, тут только рамка скролла) ----
  grid: { paddingHorizontal: space.gutter, gap: 14 },
  // D-95 edit mode: строка «Перетащи… · Готово» на месте бывшего фильтр-бара.
  editBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 12,
  },
  editHint: { fontFamily: font.regular, fontSize: 14, color: color.muted },
  editDone: { fontFamily: font.bold, fontSize: 16, color: color.primaryDeep },
  // D-95 (откат 2026-08-16): строка открытого ящика «‹ Имя · N».
  backRow: { flexDirection: 'row', alignItems: 'center', gap: 2, minHeight: 44 },
  backLabel: {
    flexShrink: 1,
    fontFamily: font.bold,
    fontSize: 17,
    letterSpacing: -0.3,
    color: color.ink,
  },
  backCount: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
  catEmpty: { paddingTop: 40, alignItems: 'center' },
  catEmptyText: { fontFamily: font.regular, fontSize: 15, color: color.muted },
  // ---- batch preloader (owner 2026-08-15): кот поверх зоны «бирки + грид», стабы под ним ----
  // paddingTop ≈ высота машхеда (герой-цифра + полка образов): кот висит по центру зоны грида.
  batchOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    paddingTop: 150,
    alignItems: 'center',
    justifyContent: 'center',
  },
  batchLottie: { width: 240, height: 240 },
  batchCaption: { fontFamily: font.semibold, fontSize: 15, color: color.muted, marginTop: -8 },
  // Шимер-стаб партии: та же геометрия, что у плитки (квадрат фото + строка названия).
  stubTile: { width: '100%', gap: 8 },
  stubPhoto: { height: 'auto', aspectRatio: 1 },
  stubTitleLine: { alignSelf: 'center' },
  // ---- floating pills ----
  pillsWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    flexDirection: 'row',
    justifyContent: 'center',
    gap: 10,
  },
  pillDark: {
    minHeight: 52,
    paddingHorizontal: 24,
    borderRadius: radius.pill,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.float,
  },
  pillDarkPressed: { backgroundColor: color.btnBgHover },
  pillDarkText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  // ---- empty state ----
  emptyWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 10,
  },
  rail: { alignSelf: 'stretch', height: 2, backgroundColor: color.ink, opacity: 0.18, borderRadius: 1 },
  hangerRow: { flexDirection: 'row', gap: 14, marginTop: -1, marginBottom: 14 },
  hanger: {
    width: 64,
    height: 80,
    borderRadius: radius.md,
    borderWidth: 1.5,
    borderColor: color.line,
    borderStyle: 'dashed',
    alignItems: 'center',
    justifyContent: 'center',
  },
  hangerIcon: { opacity: 0.35 },
  emptyTitle: {
    fontFamily: font.display,
    fontSize: 22,
    letterSpacing: -0.5,
    color: color.ink,
    textAlign: 'center',
  },
  emptyBody: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
  },
  emptyActions: { alignSelf: 'stretch', gap: 10, marginTop: 12 },
  // ---- error state (critique P1: never fake-empty on a failed fetch) ----
  errorWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 10,
  },
  errorTitle: {
    fontFamily: font.semibold,
    fontSize: 17,
    color: color.ink,
    textAlign: 'center',
  },
  errorBody: { fontFamily: font.regular, fontSize: 14, color: color.muted, textAlign: 'center' },
  errorAction: { alignSelf: 'stretch', marginTop: 12 },
});
