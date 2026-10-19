import { Ionicons, MaterialCommunityIcons } from '@expo/vector-icons';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { useFocusEffect, useIsFocused, useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import LottieView, { type AnimationObject } from 'lottie-react-native';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  BackHandler,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  useWindowDimensions,
  View,
} from 'react-native';
import Animated, { FadeIn, FadeOut, ReduceMotion, useReducedMotion } from 'react-native-reanimated';

import {
  addFavoriteToWardrobe,
  deleteWardrobeItem,
  getDailySlate,
  getLooks,
  hideDailyLook,
  unhideDailyLook,
  getWardrobePage,
  getTryOnModel,
  getWardrobeCategories,
  setTryOnModelPreset,
  setWardrobeItemsOrder,
  saveDailyLook,
} from '../../api/wardrobe';
import { getFavoriteEntries } from '../../api/favorites';
import { ApiClientError } from '../../api/client';
import { useToast, UNDO_TOAST_MS } from '../../store/toast';
import { CreateCategoryDialog } from '../../components/wardrobe/CreateCategoryDialog';
import {
  DAILY_ABSENT_STATE,
  DAILY_EMPTY_STATE,
  dailyEmptyFailureReason,
  dailyEmptyNote,
  dailyEmptyReason,
} from '../../components/wardrobe/dailyEmpty';
import type { LookHint } from '../../components/wardrobe/TodayStrip';
import { TodayStrip } from '../../components/wardrobe/TodayStrip';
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
import {
  chipStillExists,
  WardrobeFilterChips,
} from '../../components/wardrobe/WardrobeFilterChips';
import type { ImportFavoritesHandle } from '../../components/wardrobe/ImportFavoritesSheet';
import { ImportFavoritesSheet } from '../../components/wardrobe/ImportFavoritesSheet';
import type { WardrobeItemHandle } from '../../components/wardrobe/WardrobeItemSheet';
import { WardrobeItemSheet } from '../../components/wardrobe/WardrobeItemSheet';
import { track } from '../../lib/telemetry';
import { WardrobeTile } from '../../components/wardrobe/WardrobeTile';
import { Img, prefetchImages } from '../../components/ui/Img';
import { Button } from '../../components/ui/Button';
import { Screen } from '../../components/ui/Screen';
import { Segmented } from '../../components/ui/Segmented';
import { Skeleton } from '../../components/ui/Skeleton';
import { LookCard } from '../../components/wardrobe/LookCard';
import { gridTileWidth } from '../../lib/narrowLayout';
import {
  defaultWardrobeSegment,
  LOOK_MIN_ITEMS,
  looksUnlock,
  type WardrobeSegment,
} from '../../lib/wardrobeLooks';
import batchLoaderAnim from '../../assets/lottie/wardrobe-loading.json';
import { haptics } from '../../lib/haptics';
import { NEW_ACCENT } from '../../lib/newAccent';
import {
  WARDROBE_BUCKETS,
  bucketOf,
  canImportFavorite,
  favoriteImportCandidates,
  favoriteImportRows,
  wardrobeFetchFailure,
  type FavoriteImportRow,
  type WardrobeBucket,
  type WardrobeFetchFailure,
  type WardrobePickerBucket,
} from '../../lib/wardrobe';
import {
  DEFICIT_LINE_OWN_MIN,
  SEED_OWN_MAX,
  SORT_ENTRY_OWN_MIN,
  WARDROBE_PAGE_SIZE,
  WARDROBE_CHIPS_FROM,
  WARDROBE_SEARCH_FROM,
  filterWardrobeItems,
  shopCount,
  wardrobeHomeState,
  wardrobeOwnedTotal,
  wardrobeSizeBucket,
  type WardrobeFilter,
} from '../../lib/wardrobeHome';
import type { RootStackParamList, TabParamList } from '../../navigation/types';
import { useTab2 } from '../../store/tab2';
import { color, font, radius, space, type } from '../../theme';
import { useTabBarInset } from '../../navigation/FloatingTabBar';
import type {
  DailySlate,
  Look,
  TryOnModel,
  WardrobeCustomCategory,
  WardrobeItem,
  WardrobePage,
} from '../../types/wardrobe';

/** 2.0: образ дня живёт на «Сегодня» (`08-wave1-spec.md` §5.1). Старая лента слейт не запрашивает:
 *  людям 2.0 сервер его не рендерит, а второй вход в образ дня обходил бы правила открытий. */
function loadSlate(): Promise<DailySlate | null> {
  return NEW_ACCENT ? Promise.resolve(null) : getDailySlate();
}

const POLL_MS = 4000; // gentle refetch while any garment's background is still being removed
const BATCH_ANIM = batchLoaderAnim as unknown as AnimationObject;
/** Сколько миниатюр избранного показываем в seed-полосе. Больше — горизонтальный скролл ради
 *  скролла: полоса тут не каталог, а материал для первого шкафа. */
const SEED_FAV_LIMIT = 12;

// ---- D-170: сегменты «Образы · Вещи» ----
/** Последний выбор сегмента живёт между запусками: человек, ушедший на «Вещи», не должен каждый
 *  раз получать «Образы» обратно (гейт ux 30.09). Модульная копия — чтобы ремаунт экрана не ждал
 *  диска. */
const SEGMENT_KEY = 'wardrobe.segment.v1';
let rememberedSegment: WardrobeSegment | null = null;
let rememberedRead = false;
/** Сколько ждать слейт, прежде чем решить сегмент без него. Нужен он только человеку без своих
 *  образов и без прошлого выбора: откроются ли «Образы», решает образ дня. Первый запрос дня
 *  собирает слейт на сервере вместе с погодой и может задуматься — держать шкаф скелетоном
 *  дольше полутора секунд ради этого нельзя. */
const SLATE_WAIT_MS = 1500;
/** Зазор колонок сетки образов — тот же, что был у лукбука. */
const LOOK_COLUMN_GAP = 14;
/** Сколько вещей показываем в полосе «собери вокруг своей вещи». */
const BUILD_ITEMS_LIMIT = 12;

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

/**
 * Гардероб, вариант A «Витрина» (docs/architecture/wardrobe-home-variants.md §5).
 *
 * **Что экран делает.** Показывает мои вещи и даёт решить, что с ними делать. Канон категории
 * (Whering, Indyx: главный экран — грид ВСЕХ вещей, категория — фильтр поверх, а не контейнер) и
 * ответ на диагноз D-108: шкаф не наполняется (медиана 2 вещи), а ни одной своей вещи на прежнем
 * экране не было видно без тапа — комод открывался отдельным видом.
 *
 * **Что с него снято и почему.** Комод-ящики, полки-контейнеры, расцветки, режим перестановки и
 * перетаскивание вещей между ящиками. Не потому, что плохо сделаны, — 0 вещей на пользовательских
 * полках при построенных полках, комоде, расцветках, порядке и drag'е (замер D-108): слой
 * организации не использовался вовсе. Полки остались ДАННЫМИ и живут биркой фильтра от ~12 вещей.
 * Файлы комода (`WardrobeDrawerTile`, `DrawerEditGrid`, `DrawerColorSheet`) законсервированы, не
 * удалены; серверные ручки `drawer-order` / `drawer-colors` продолжают звать старые бандлы (OTA
 * доезжает на второй холодный старт).
 *
 * **Герой-число снято тоже.** Число живёт подписью «N вещей», а не сорокапиксельной цифрой:
 * счётчик, который не растёт, — это счётчик невыполненной работы (§4 п.1 и п.8).
 *
 * **Порядок сверху вниз.** Подпись со счётчиками → материал (seed) ИЛИ полоса «Сегодня» → бирки от
 * 12 → заголовок сетки с тихой ссылкой «Разобрать» → одна сетка всех вещей. Материал и «Сегодня»
 * никогда не показываются вместе: у человека с двумя вещами образа дня не бывает, а у человека с
 * полным шкафом материал — шум.
 */
export function WardrobeScreen() {
  const tabBarInset = useTabBarInset();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const focused = useIsFocused();
  const showToast = useToast((st) => st.show);
  // Пока лукбук не загрузился, строка НЕ утверждает «пусто»: показывает нейтральное «Образы»
  // без счётчика и без подзаголовка-инструкции.
  const [items, setItems] = useState<WardrobeItem[] | null>(null);
  // null = ещё не знаем (не загрузились / упала сеть), [] = знаем, что пусто. Различать
  // обязательно: при инициализации пустым массивом первая же неудачная загрузка показывала
  // человеку с полным лукбуком «Собери первый образ» (impeccable 2026-08-17).
  const [looks, setLooks] = useState<Look[] | null>(null);
  // Образы не загрузились: без признака сегмент ждал бы их вечно (см. `segmentReady`).
  const [looksFailed, setLooksFailed] = useState(false);
  // ---- D-170: сегмент ----
  // `picked` — выбор человека на этом показе экрана; `remembered` — с прошлых запусков.
  const [picked, setPicked] = useState<WardrobeSegment | null>(null);
  const [remembered, setRemembered] = useState<WardrobeSegment | null>(rememberedSegment);
  const [prefRead, setPrefRead] = useState(rememberedRead);
  const [slateWaitOver, setSlateWaitOver] = useState(false);
  // Текущий сегмент для колбэков добавления (они стабильны и сегмент из рендера не видят).
  const segmentRef = useRef<WardrobeSegment | null>(null);
  const { width: winW, fontScale } = useWindowDimensions();
  const lookTileW = gridTileWidth(winW, space.gutter, LOOK_COLUMN_GAP, 2);
  useEffect(() => {
    if (prefRead) return;
    let alive = true;
    AsyncStorage.getItem(SEGMENT_KEY)
      .then((v) => {
        if (v !== 'looks' && v !== 'items') return;
        rememberedSegment = v;
        if (alive) setRemembered(v);
      })
      .catch(() => undefined)
      .finally(() => {
        rememberedRead = true;
        if (alive) setPrefRead(true);
      });
    return () => {
      alive = false;
    };
  }, [prefRead]);
  useEffect(() => {
    const t = setTimeout(() => setSlateWaitOver(true), SLATE_WAIT_MS);
    return () => clearTimeout(t);
  }, []);
  // D-94: полки юзера — бирки фильтра + резолв имён; создаются из «+» в баре и из пикеров.
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [loadError, setLoadError] = useState(false);
  // Один фильтр над ОДНОЙ сеткой (не контейнер): «Все» — состояние сброса, а не шестой шкаф.
  const [rawFilter, setFilter] = useState<WardrobeFilter>('ALL');
  // Seq-гард поллинга (ревью 2026-08-15): in-flight рефетч, стартовавший ДО optimistic-мутации
  // шторки, мог лечь ПОСЛЕ её fresh-ответа и откатить сетку к до-PATCH снимку. Каждая мутация
  // (onChanged/onAdded/onDeleted/батч) поднимает seq — устаревший ответ уходит в мусор.
  const loadSeq = useRef(0);
  // D-142: серверные агрегаты последней ЗАГРУЖЕННОЙ страницы (счётчики в них — про весь шкаф) и
  // курсор следующей. `null` — ещё не отвечали либо старый бэк отдал голый массив: тогда экран
  // считает всё сам по загруженным вещам, как считал раньше.
  const [agg, setAgg] = useState<WardrobePage | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const loadingMore = useRef(false);
  /** Сколько строк реально пришло с сервера за все загруженные страницы. Знаменатель поправки
   *  счётчиков: всё, что на экране сверх него, — оптимистичная мутация, ещё не доехавшая до
   *  агрегата. Состоянием, а не ref'ом: значение читается В РЕНДЕРЕ, а ref в рендере запрещён
   *  (React Compiler) и дал бы нестабильный результат при повторном рендере. */
  const [serverRows, setServerRows] = useState(0);
  /** Дочитать следующую страницу. Идемпотентна по in-flight и по концу списка. */
  const loadMore = useCallback(() => {
    if (cursor == null || loadingMore.current) return;
    loadingMore.current = true;
    const seq = loadSeq.current;
    getWardrobePage({ limit: WARDROBE_PAGE_SIZE, cursor })
      .then((page) => {
        // Мутация во время догрузки (добавили/удалили вещь) сдвигает список под курсором, и
        // дочитанная страница легла бы в него дырой. Ответ выбрасываем: следующий `load()`
        // перечитает с начала.
        if (seq !== loadSeq.current) return;
        setItems((prev) => {
          const seen = new Set((prev ?? []).map((i) => i.id));
          const fresh = page.items.filter(
            (r) => !seen.has(r.id) && !deletedIds.current.has(r.id),
          );
          return [...(prev ?? []), ...fresh];
        });
        setServerRows((n) => n + page.items.length);
        setAgg(page);
        setCursor(page.next_cursor);
      })
      // Тихо: данные на экране есть, а следующая страница дочитается на следующем скролле.
      .catch(() => undefined)
      .finally(() => {
        loadingMore.current = false;
      });
  }, [cursor]);
  const [query, setQuery] = useState('');
  // Поиск раскрывается в два шага: от 12 вещей — лупа в строке заголовка сетки (не новый ряд),
  // от 30 — поле развёрнуто сразу. Ниже 12 его нет вовсе: искать среди трёх вещей нечего.
  const [searchOpen, setSearchOpen] = useState(false);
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
  const applySlate = useCallback((s: DailySlate | null) => {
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

  const load = useCallback(() => {
    const seq = ++loadSeq.current;
    // D-142: первая страница, а не весь шкаф. Дальше дочитываем по скроллу — потолка размера
    // больше нет, и «отдать всё разом» перестало быть безопасным: тысяча вещей это тысяча
    // подписанных ссылок в одном ответе.
    getWardrobePage({ limit: WARDROBE_PAGE_SIZE })
      .then((page) => {
        if (seq !== loadSeq.current) return; // после запроса была мутация — ответ устарел
        setItems(page.items.filter((r) => !deletedIds.current.has(r.id)));
        setServerRows(page.items.length);
        setAgg(page);
        setCursor(page.next_cursor);
      })
      // Первая загрузка упала → ЧЕСТНАЯ ошибка с «Повторить», НЕ пустой шкаф (critique P1:
      // false-empty читается как «гардероб пропал»). Фейл рефетча — тихий (данные есть).
      .catch(() => setItems((prev) => (prev == null ? (setLoadError(true), null) : prev)));
    // Ошибку глотаем тихо (данные не критичны для экрана), но НЕ выдаём молчание за ответ:
    // `looks` остаётся null, и строка не утверждает «пусто», пока не узнала.
    getLooks()
      .then((ls) => {
        setLooks(ls.filter((l) => l.items.length > 0 || (l.title ?? '') !== ''));
        setLooksFailed(false);
      })
      .catch(() => setLooksFailed(true));
    // Слейт считается на сервере раз в день, поэтому повторный вызов дёшев и возвращает те же
    // образы — экран можно перезагружать без страха, что комплект «перекрутится» под рукой.
    loadSlate()
      .then(applySlate)
      .catch(failSlate);
    getTryOnModel()
      .then(setModel)
      .catch(() => undefined);
    // Полки могли создаться в пикерах шторок — каждый load синхронизирует список.
    getWardrobeCategories()
      .then(setCustoms)
      .catch(() => undefined);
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
    // D-170: диск добавляет вещь с любого сегмента, а видна она только в «Вещах». Показываем её
    // там, иначе добавление выглядело бы пропавшим. В память не пишем: это не выбор человека.
    if (segmentRef.current === 'looks') setPicked('items');
  }, []);
  // Батч §3.1, третья итерация (owner 2026-08-14). Слоты СТАБИЛЬНЫ на всю партию: ключ ячейки не
  // меняется от «заглушка» до «вещь с вырезанным фоном», поэтому грид не перестраивается между
  // стадиями детекта и вырезки. Готовая вещь ложится В СВОЙ слот; в основной список всё
  // переливается одним обновлением в самом конце (onBatchEnd).
  const [slots, setSlots] = useState<(BatchStub & { item: WardrobeItem | null })[]>([]);
  // Локальный кадр вещи (пока фон не вырезан — без перекачки с сервера) и вечный слот-ключ
  // (ячейка партии не пересоздаётся на переливке — D-93/D-94).
  const [localUris, setLocalUris] = useState<ReadonlyMap<number, string>>(new Map());
  const [slotKeys, setSlotKeys] = useState<ReadonlyMap<number, string>>(new Map());
  // Вторая фаза партии: id вещей, у которых после onBatchEnd ещё вырезается фон.
  const [batchBgIds, setBatchBgIds] = useState<Set<number> | null>(null);
  // uri стаба по слот-ключу — для onBatchProgress (апдейтеры setState должны быть чистыми).
  const stubUriByKey = useRef<Map<string, string>>(new Map());
  const onBatchStart = useCallback((ss: BatchStub[]) => {
    // Сброс §4.7-замка: на снятии прелоадера сетка появляется каскадом FadeInDown.
    setIntroDone(false);
    stubUriByKey.current = new Map(ss.map((s) => [s.key, s.uri]));
    setBatchBgIds(null); // хвост прошлой партии не должен стабить её вещи в новой
    setSlots(ss.map((s) => ({ ...s, item: null })));
    // D-170: партию видно только в «Вещах» (см. `onAdded`).
    if (segmentRef.current === 'looks') setPicked('items');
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
  // Партия в полёте — от тапа «Добавить все» до вырезанного фона у ВСЕЙ партии.
  const batchActive = slots.length > 0 || bgCutting;
  // Подпись прелоадера — по ФАЗЕ, и обе фазы называют, ЧТО происходит и СКОЛЬКО ждать. Пэкшот
  // fashn идёт ~20–30 с на вещь (D-135), а не 1–2 с, как старая маска: без честного «около
  // полминуты на вещь» человек читает полминуты кота как зависание. Слово «разглаживаем» —
  // owner 2026-09-04: оно про то, что видно на выходе, а не про технику.
  const batchCaption =
    slots.length === 0 && bgCutting
      ? 'Разглаживаем — около полминуты на вещь'
      : 'Раскладываем по местам';

  // Возврат на экран → перечитываем данные (owner 2026-08-16: счётчик образов не рос после
  // создания образа). Экран уходит в «Образы»/композер/разбор/черновик отдачи, и там можно
  // изменить всё сразу — поэтому обновляем весь набор. Первый фокус пропускаем: он совпадает с
  // монтированием, где load() уже отработал. Пока партия в полёте — не трогаем.
  const focusedOnce = useRef(false);
  const batchRef = useRef(false);
  useEffect(() => {
    batchRef.current = batchActive;
  }, [batchActive]);
  useFocusEffect(
    useCallback(() => {
      // 2.0: метка «1» на вкладке после «Нравится» на образе входа гаснет, когда Шкаф открыт.
      useTab2.getState().clearWardrobe();
      if (!focusedOnce.current) {
        focusedOnce.current = true;
        return;
      }
      if (!batchRef.current) load();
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

  // Диск «＋» в баре (owner 2026-09-08) — единственный вход в добавление с этого экрана; он живёт
  // вне экрана и шлёт запрос параметром роута. `handledSeq` отсекает повтор эффекта на ремаунте:
  // параметр в состоянии навигации переживает экран, а шторка второй раз открываться не должна.
  const route = useRoute<RouteProp<TabParamList, 'Wardrobe'>>();
  const addSeq = route.params?.addSeq;
  const handledSeq = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (addSeq == null || addSeq === handledSeq.current) return;
    handledSeq.current = addSeq;
    addRef.current?.open();
  }, [addSeq]);
  const openImport = useCallback(() => importRef.current?.open(), []);
  // D-170: лукбук больше не отдельный экран — его сетка живёт в сегменте «Образы». Все три входа в
  // конструктор шлют уже известные бэку таргеты с полем `source`: новый таргет без правки
  // allowlist'а дропается молча (`api/analytics.py`).
  const openCompose = useCallback(() => {
    haptics.tick();
    track('client:tap', { target: 'daily_compose', source: 'header' });
    nav.navigate('LookComposer', {});
  }, [nav]);
  const openOwnLook = useCallback(
    (lookId: number) => {
      haptics.tick();
      track('client:tap', { target: 'daily_own_open', source: 'looks_grid' });
      nav.navigate('LookComposer', { lookId });
    },
    [nav],
  );
  const buildFromItem = useCallback(
    (wi: WardrobeItem) => {
      haptics.tick();
      track('client:tap', { target: 'look_build_from_item', source: 'looks_empty' });
      nav.navigate('LookComposer', { prefillItemId: wi.id });
    },
    [nav],
  );

  /** §3.3: выбор готовой фигуры. Слейт перечитываем СРАЗУ: сервер на первом же запросе после
   * выбора создаёт образы и ставит отрисовку — без рефетча человек остался бы смотреть на пикер,
   * хотя работа уже пошла. */
  const onPickPreset = useCallback(
    (presetId: string) => {
      setModelBusy(true);
      setTryOnModelPreset(presetId)
        .then((m: TryOnModel) => {
          setModel(m);
          return loadSlate();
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
  // гардероб (owner 2026-08-26). Пропустив его один раз, вернуться к нему было нечем: приглашение
  // в ленте маленькое и теряется, а другого входа нет. Ref сбрасывается на УХОД с экрана, а не по
  // таймеру: пока человек здесь, закрытый им экран обратно не выпрыгивает.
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

  /** Тап по карточке образа дня. Рендер есть — показываем его во весь экран: человек нажал
   * ИМЕННО на картинку. Рендера ещё нет — смотреть не на что, ведём сразу в конструктор. */
  const onOpenDailyLook = useCallback(
    (lookId: number, url: string | null, hint?: LookHint) => {
      if (url) viewerRef.current?.open(lookId, url, hint);
      else nav.navigate('LookComposer', { lookId });
    },
    [nav],
  );

  /** D-119: положить образ дня в «Мои образы» прямо из просмотра. Ошибку показываем тостом и НЕ
   *  закрываем просмотр: закрыть после неудачи значило бы сделать вид, что всё получилось. */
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
    loadSlate()
      .then(applySlate)
      .catch(failSlate);
  }, [applySlate, failSlate]);

  /** «Повторить» из ленты. Признак отказа снимаем СРАЗУ, до ответа: карточка возвращается в
   *  скелетон, и тап получает видимый ответ вместо секунд тишины. */
  const retrySlate = useCallback(() => {
    setSlateFailure(null);
    refreshSlate();
  }, [refreshSlate]);

  /** D-121: убрать сегодняшнее предложение из ленты. Без подтверждающей модалки: отмена ждёт в
   *  тосте, а тост живёт в корне и переживает уход с экрана. */
  const hideDailyFromViewer = useCallback(
    (lookId: number) => {
      void hideDailyLook(lookId)
        .then(() => {
          haptics.tick();
          refreshSlate();
          showToast('Образ скрыт из ленты', {
            variant: 'action',
            durationMs: UNDO_TOAST_MS,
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

  // ---- состав шкафа ----
  // Вещи партии живут в `slots`, пока идёт заливка, и переливаются в `items` в самом конце.
  // Чтобы счётчики не двоились и не проседали на стыке стадий, весь экран считает по ОДНОМУ
  // списку — «готовые вещи» — собранному из обоих источников.
  const { ready, stubCount } = useMemo(() => {
    const fromSlots = slots
      .map((s) => s.item)
      .filter((w): w is WardrobeItem => w != null);
    const slotIds = new Set(fromSlots.map((w) => w.id));
    const rest = (items ?? []).filter((i) => !slotIds.has(i.id));
    return {
      ready: [...fromSlots, ...rest],
      stubCount: slots.filter((s) => s.item == null).length,
    };
  }, [items, slots]);

  // Своих вещей — БЕЗ заглушек партии. Именно это отличие держит правило «блок материала
  // сворачивается только после появления первой готовой вещи, а не по старту партии»: иначе
  // экран перестраивается под пальцем, ровно в тот момент, когда человек смотрит на прелоадер.
  // D-142: счётчики берутся с СЕРВЕРА — они про весь шкаф, а на экране лежит только загруженная
  // часть. Локальный подсчёт остаётся фолбэком: старый бэк отдаёт голый массив, и там он верен.
  //
  // Исключение — партия: её заглушки ещё не долетели до сервера, а счётчик обязан отвечать на
  // действие сразу (owner 2026-08-15). Поэтому серверное число складывается с локальными
  // заглушками, а не заменяет их.
  const ownLocal = useMemo(() => ready.filter((i) => i.source_type === 'OWN').length, [ready]);
  const feedLocal = useMemo(
    () => ready.filter((i) => i.source_type === 'FEED_ITEM').length,
    [ready],
  );
  const shopLocal = useMemo(() => shopCount(ready), [ready]);
  const ownReady = agg?.own_live_total ?? agg?.own_total ?? ownLocal;
  // D-0.47: товары магазина в шкафу. Серверный агрегат, локальный счёт — фолбэк старого бэка
  // (там таких вещей не бывает вовсе, так что ноль — правильный ответ).
  const shopTotal = agg?.shop_total ?? shopLocal;
  // Бирка «Избранное» считает СНИМКИ ИЗ ЛЕНТЫ, а не «всё чужое». До D-0.47 «не своё» и «из
  // избранного» совпадали, и разность двух агрегатов была верна; с товарами в шкафу она стала
  // считать и их — чип показывал бы число больше, чем плиток под ним.
  const feedCount =
    agg != null ? Math.max(agg.total - agg.own_total - shopTotal, 0) : feedLocal;
  // Всего вещей: заглушки партии считаются с момента тапа «Добавить все» — счётчик обязан
  // ответить на действие сразу и дальше не прыгать на стыке стадий (owner 2026-08-15).
  // D-142: агрегат приходит с сервера и устаревает в момент оптимистичной мутации — вещь уже
  // исчезла из сетки, а число ещё старое. Поправка на разницу между тем, что сервер прислал в
  // страницах, и тем, что реально лежит на экране: она равна ровно локальным добавлениям минус
  // удаления, и обнуляется на следующем ответе.
  const localDelta = agg == null ? 0 : ready.length - serverRows;
  // `total` — это ВСЁ, что лежит в сетке: по нему считаются пороги бирок и поиска (они про то,
  // сколько плиток человек листает) и им же подписан чип «Все», иначе чип врал бы про свой фильтр.
  const total = (agg?.total ?? ready.length) + localDelta + stubCount;
  // D-0.47: «сколько вещей в гардеробе» — без товаров магазина (разбор в `wardrobeOwnedTotal`).
  // По нему идут подпись в шапке и телеметрия: десяток примеренных товаров не должен изображать
  // полный шкаф ни человеку, ни нам.
  const ownedTotal = wardrobeOwnedTotal(total, shopTotal);

  const { counts: localCounts, customCounts: localCustomCounts } = useMemo(() => {
    const c = Object.fromEntries(WARDROBE_BUCKETS.map((b) => [b, 0])) as Record<
      WardrobeBucket,
      number
    >;
    // D-94: категория у вещи одна — полка ?? бакет; вещь на полке НЕ считается в бакете.
    const cc: Record<number, number> = {};
    for (const it of ready) {
      if (it.custom_category_id != null) {
        cc[it.custom_category_id] = (cc[it.custom_category_id] ?? 0) + 1;
      } else c[bucketOf(it)] += 1;
    }
    return { counts: c, customCounts: cc };
  }, [ready]);

  // Серверная разбивка приходит по СЫРЫМ group_key — сводим в бакеты тем же `bucketOf`, что и
  // локальная (D-94: полка приоритетнее группы, поэтому полки идут отдельным словарём).
  const { counts, customCounts } = useMemo(() => {
    if (agg == null) return { counts: localCounts, customCounts: localCustomCounts };
    const c = Object.fromEntries(WARDROBE_BUCKETS.map((b) => [b, 0])) as Record<
      WardrobeBucket,
      number
    >;
    for (const [key, n] of Object.entries(agg.counts.by_group)) {
      c[bucketOf({ group_key: key === '' ? null : key })] += n;
    }
    const cc: Record<number, number> = {};
    for (const [id, n] of Object.entries(agg.counts.by_category)) cc[Number(id)] = n;
    return { counts: c, customCounts: cc };
  }, [agg, localCounts, localCustomCounts]);

  const seed = items != null && ownReady <= SEED_OWN_MAX;
  const showChips = total >= WARDROBE_CHIPS_FROM && !batchActive;
  // D-142 (владелец 2026-09-09): лупа отвязана от бирок и появляется со своего порога, а строка
  // РАСКРЫВАЕТСЯ ТОЛЬКО ТАПОМ. Раньше от тридцати вещей поле было раскрыто всегда, и кнопка
  // превращалась в мёртвый переключатель: иконка постоянно «крестик», подпись постоянно «Закрыть
  // поиск», а первый тап не менял ничего видимого — он гасил невидимый флаг.
  const searchAffordance = total >= WARDROBE_SEARCH_FROM && !batchActive;
  const searchExpanded = searchAffordance && searchOpen;
  const canSort = ownReady >= SORT_ENTRY_OWN_MIN;

  // D-142: выбранная бирка могла исчезнуть — полку удалили, последнюю вещь из «Другого»
  // перенесли, последний импорт отдали. Сетка тогда пустела, и ни один чип не был подсвечен:
  // шкаф выглядел сломанным, а причина не читалась ниоткуда. Откатываемся на первую бирку ряда.
  //
  // ПРОИЗВОДНОЕ значение, а не откат состояния эффектом: setState в эффекте здесь запрещён
  // линтом, и не зря — лишний рендер плюс мигание сетки. Побочный плюс: если бирка вернётся
  // (человек снова лайкнул вещь), его выбор вернётся вместе с ней, а не потеряется навсегда.
  const filter =
    items != null && !chipStillExists(rawFilter, { counts, customs, feedCount })
      ? 'ALL'
      : rawFilter;

  // D-142: под НЕ-«Все» биркой видно только то, что успело загрузиться, а счётчик на бирке
  // считает весь шкаф — «Верх · 40» над тремя плитками читается как поломка. Дочитываем страницы,
  // пока бирка выбрана: за пару кадров список догоняет счётчик.
  useEffect(() => {
    if (filter !== 'ALL' && cursor != null) loadMore();
  }, [filter, cursor, loadMore]);

  const visible = useMemo(
    () => filterWardrobeItems(ready, filter, searchExpanded ? query : ''),
    [ready, filter, query, searchExpanded],
  );

  // Тип ячейки: живая вещь или слот партии (заглушка / уже созданная вещь в своём слоте).
  type GridEntry = WardrobeItem | (BatchStub & { item: WardrobeItem | null });
  const data = useMemo<GridEntry[]>(() => {
    if (!batchActive) return visible;
    // Во время партии фильтр и поиск не применяем: партия транзитна, и прятать её вещи за
    // выбранной биркой значило бы показать человеку пустой экран сразу после его тапа.
    const slotIds = new Set(
      slots.map((s) => s.item?.id).filter((id): id is number => id != null),
    );
    return [...slots, ...ready.filter((i) => !slotIds.has(i.id))];
  }, [batchActive, slots, ready, visible]);

  // ---- seed: материал для первого шкафа ----
  // Полоса реальных миниатюр из «Сохранённого». Лечение пустого шкафа чужим материалом —
  // схождение Cladwell + Whering + Alta (§3 спеки): первые вещи вообще не фотографируют.
  // С 28.09 (выкат Shop) — и сохранённые товары магазинов (`lib/wardrobe.FavoriteImportRow`).
  const [favs, setFavs] = useState<FavoriteImportRow[] | null>(null);
  const favsAsked = useRef(false);
  useEffect(() => {
    if (!seed || favsAsked.current) return;
    favsAsked.current = true;
    getFavoriteEntries()
      .then(favoriteImportRows)
      // Показываем ТОЛЬКО то, что реально забирается: полоса с мёртвыми плитками читается
      // сломанной, а гейт тапабельности один на всё приложение (`canImportFavorite`).
      .then((f) =>
        setFavs(favoriteImportCandidates(f).filter((x) => canImportFavorite(x.state))),
      )
      .catch(() => setFavs([]));
  }, [seed]);

  const [favBusy, setFavBusy] = useState<string | null>(null);
  /** «В шкаф» с миниатюры: одно касание — одна вещь, с окном отмены. */
  const addFav = useCallback(
    (f: FavoriteImportRow) => {
      if (favBusy != null) return;
      setFavBusy(f.key);
      addFavoriteToWardrobe(f)
        .then((wi) => {
          haptics.tick();
          setFavs((prev) => (prev ?? []).filter((x) => x.key !== f.key));
          if (wi == null) {
            // Старый бэк не назвал вещь гардероба: положили, но отменить отсюда нечем.
            showToast('Добавили в гардероб');
            return;
          }
          onAdded(wi);
          showToast('Добавили в гардероб · Отменить', {
            variant: 'action',
            durationMs: UNDO_TOAST_MS,
            onPress: () => {
              void deleteWardrobeItem(wi.id)
                .then(() => {
                  haptics.oops();
                  onDeleted(wi.id);
                  setFavs((prev) => [f, ...(prev ?? []).filter((x) => x.key !== f.key)]);
                })
                .catch(() => showToast('Не получилось убрать.'));
            },
          });
        })
        .catch((e: unknown) => {
          // Гонка: пока экран открыт, вещь могли забрать или снять — бэк отвечает 404.
          // Дословное «Вещь не найдена» про плитку перед глазами выглядит поломкой.
          if (e instanceof ApiClientError && e.code === 'item_not_found') {
            setFavs((prev) => (prev ?? []).filter((x) => x.key !== f.key));
            showToast('Эту вещь уже забрали.');
            return;
          }
          // Товар распродали или сняли: 422 `sold_out` / 404, текст — от бэка.
          if (
            f.kind === 'product' &&
            e instanceof ApiClientError &&
            (e.code === 'sold_out' || e.status === 404)
          ) {
            setFavs((prev) => (prev ?? []).filter((x) => x.key !== f.key));
            showToast(e.message);
            return;
          }
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось добавить.');
        })
        .finally(() => setFavBusy(null));
    },
    [favBusy, onAdded, onDeleted, showToast],
  );

  // ---- «Сегодня» и строка нехватки ----
  const dailyLooks = slate?.looks ?? [];
  const hasDaily = dailyLooks.length > 0;

  // ---- D-170: какой сегмент на экране ----
  // Решение принимается, когда известно всё, от чего оно зависит, и до этого экран держит
  // скелетон: иначе «Вещи» мигнули бы и сменились «Образами», когда доедет слейт.
  const looksSettled = looks != null || looksFailed;
  const slateSettled = slate != null || slateFailure != null;
  // Слейт нужен только человеку без прошлого выбора и без своих образов: откроются ли «Образы»,
  // решает образ дня. Остальным его не ждём вовсе.
  const needSlate = !seed && remembered == null && lookCount === 0;
  const segmentReady =
    items != null && prefRead && looksSettled && (!needSlate || slateSettled || slateWaitOver);
  // Шкаф из 0–2 вещей открывается на «Вещах» даже с запомненными «Образами»: там стартовый блок.
  const segment: WardrobeSegment =
    picked ?? (seed ? 'items' : (remembered ?? defaultWardrobeSegment({ seed, lookCount, hasDaily })));
  useEffect(() => {
    segmentRef.current = segment;
  }, [segment]);
  const pickSegment = useCallback(
    (next: WardrobeSegment) => {
      if (next === segment) return;
      haptics.tick();
      // Главный замер решения: как часто человек уходит с сегмента, открытого по умолчанию.
      track('client:tap', { target: 'wardrobe_segment', from: segment, to: next, looks: lookCount });
      setPicked(next);
      rememberedSegment = next;
      setRemembered(next);
      AsyncStorage.setItem(SEGMENT_KEY, next).catch(() => undefined);
    },
    [segment, lookCount],
  );
  // Пустые «Образы» в шкафу, где собирать не из чего: вместо пустоты — сколько вещей добавить.
  // Считается по `total` — все вещи, свои, из Shop и из ленты, — тем же числом, что и порог кнопки
  // «Собрать образ» (`canCompose`): подсказка и кнопка не могут разойтись.
  const unlock = lookCount === 0 ? looksUnlock(total) : null;
  // Полоса «На сегодня» живёт в сегменте «Образы» (D-170) — и в маленьком шкафу тоже: там она
  // прямо называет, каких вещей не хватает для образа дня. Нет её, только пока вещей меньше двух.
  const showToday = segment === 'looks' && unlock == null;
  // Единственное исключение из этого правила — нехватка КАТЕГОРИИ у человека, у которого шкаф
  // уже собирается: она называет конкретное действие и по замеру D-125 это самый конверсионный
  // призыв фичи (8%). Остальные причины пустоты действия не называют и остаются в ленте.
  const deficitNote = useMemo(() => {
    if (seed || hasDaily || slate == null || ownReady < DEFICIT_LINE_OWN_MIN) return null;
    const reason = dailyEmptyReason({
      hidden: slate.hidden,
      missingGroups: slate.missing_groups,
      varietyShort: slate.variety_short,
      rotationExhausted: slate.rotation_exhausted,
      hasWeather: slate.weather != null,
    });
    if (reason !== 'deficit') return null;
    const note = dailyEmptyNote(reason, slate.missing_groups);
    return note.kind === 'add' || note.kind === 'add-any' ? note : null;
  }, [seed, hasDaily, slate, ownReady]);

  /**
   * `client:daily_seen`, когда полосы «Сегодня» на экране нет.
   *
   * Событие шлёт сама полоса — но теперь она не рендерится, если показывать нечего, а именно эти
   * состояния и есть большинство: медиана шкафа две вещи. Без этой ветки в ряду остались бы одни
   * `ready`, то есть «доля ready» (вторичная метрика окна выката, §9) считалась бы от самой себя
   * и всегда равнялась единице. Тот же расчёт, что в `TodayStrip`, слово в слово — иначе два
   * источника одного ряда разъедутся: `ready` при живом образе дня, причина пустоты по флагам
   * слейта, `absent` при 404 (единственный след перекоса «OTA впереди бэкенда»).
   */
  const hiddenDailyState = useMemo(() => {
    if (showToday || items == null) return null;
    const reason = hasDaily
      ? null
      : slate != null
        ? dailyEmptyReason({
            hidden: slate.hidden,
            missingGroups: slate.missing_groups,
            varietyShort: slate.variety_short,
            rotationExhausted: slate.rotation_exhausted,
            hasWeather: slate.weather != null,
          })
        : dailyEmptyFailureReason(slateFailure);
    if (reason != null) return DAILY_EMPTY_STATE[reason];
    if (slate != null) return 'ready';
    return slateFailure === 'absent' ? DAILY_ABSENT_STATE : null;
  }, [showToday, items, hasDaily, slate, slateFailure]);
  const dailySeen = useRef<string | null>(null);
  useEffect(() => {
    if (hiddenDailyState == null || dailySeen.current === hiddenDailyState) return;
    dailySeen.current = hiddenDailyState;
    track('client:daily_seen', {
      state: hiddenDailyState,
      count: dailyLooks.length,
      own: lookCount,
    });
  }, [hiddenDailyState, dailyLooks.length, lookCount]);

  // ---- телеметрия показа ----
  // Одно событие на ПОКАЗ экрана, а не на рендер: экран перерисовывается часто. Ref снимается на
  // уходе с экрана, поэтому возврат из разбора/черновика даёт новое событие — а именно возвраты
  // и есть то, что фича обязана мерить (retention второй недели не читался ни разу, D-108).
  const homeSent = useRef(false);
  useEffect(() => {
    if (!focused) {
      homeSent.current = false;
      return;
    }
    if (!segmentReady || homeSent.current) return;
    homeSent.current = true;
    track('client:wardrobe_home', {
      // D-0.47: оба размерных ряда считаются БЕЗ товаров магазина. По `items_bucket` читается
      // наполняемость шкафа (замер первой недели: медиана 2 вещи), и карточки, которые человек
      // даже не купил, двигали бы её вверх, пока сам шкаф стоит пустой. `state` считается по тому
      // же числу — иначе «шкаф заводится» и размер ряда отвечали бы на разные вопросы.
      state: wardrobeHomeState(ownReady, ownedTotal),
      items_bucket: wardrobeSizeBucket(ownedTotal),
      own_bucket: wardrobeSizeBucket(ownReady),
      // Товары отдельным рядом, а не выкинуты: шкаф из одних товаров это осмысленное состояние
      // («примеряю, пока не купила»), и в данных оно обязано быть отличимо от пустого.
      shop_bucket: wardrobeSizeBucket(shopTotal),
      // D-170: вариант `b` — сегменты «Образы · Вещи». С какого сегмента открылся экран и сколько
      // у человека своих образов: без этого нельзя проверить, угадан ли первый экран.
      variant: 'b',
      segment,
      looks_bucket: wardrobeSizeBucket(lookCount),
    });
  }, [focused, segmentReady, ownReady, ownedTotal, shopTotal, segment, lookCount]);

  // Android back: сначала снимаем то, что человек сам включил на экране (поиск, бирку), и только
  // потом отдаём жест системе. Иначе back из отфильтрованного вида выкидывал бы из таба, хотя
  // видимое состояние экрана — не корневое.
  const searchOpenRef = useRef(false);
  const filterRef = useRef<WardrobeFilter>('ALL');
  useEffect(() => {
    searchOpenRef.current = searchExpanded && searchOpen;
  }, [searchExpanded, searchOpen]);
  useEffect(() => {
    filterRef.current = filter;
  }, [filter]);
  useFocusEffect(
    useCallback(() => {
      const sub = BackHandler.addEventListener('hardwareBackPress', () => {
        if (searchOpenRef.current) {
          setSearchOpen(false);
          setQuery('');
          return true;
        }
        if (filterRef.current !== 'ALL') {
          setFilter('ALL');
          return true;
        }
        return false;
      });
      return () => sub.remove();
    }, []),
  );

  const reduceMotion = useReducedMotion();

  // §4.7 (гейты 2026-08-14): вход-анимация играет ОДИН раз, на первом наполнении сетки. Без
  // гейта FadeInDown перезапускался на каждой ячейке, которую виртуализация пересоздала при
  // скролле назад, и на каждой смене фильтра — постоянное мельтешение вместо приветствия.
  useEffect(() => {
    if (items != null && items.length > 0 && !batchActive && !introDone) {
      // Даём каскаду доиграть (320 + 10*36 ≈ 700мс) и запираем (setState в таймере, не в теле).
      const t = setTimeout(() => {
        setIntroDone(true);
      }, 800);
      return () => clearTimeout(t);
    }
  }, [items, batchActive, introDone]);

  // Тап по плитке — через стабильный колбэк: чтение detailRef внутри useMemo линт считает
  // рендер-чтением рефа, внутри useCallback — нет (тело исполняется только по событию).
  const openDetail = useCallback((wi: WardrobeItem) => {
    track('client:tap', { target: 'wardrobe_item_open', source: 'grid' });
    detailRef.current?.open(wi);
  }, []);

  const openSort = useCallback(() => {
    track('client:tap', { target: 'wardrobe_sort_open' });
    haptics.tick();
    nav.navigate('WardrobeSort');
  }, [nav]);

  /**
   * Перестановка вещи внутри сетки. Работает ТОЛЬКО в неотфильтрованном виде, и это не
   * осторожность: `PUT /wardrobe/items-order` принимает порядок целиком, а под биркой человек
   * видит подмножество — «положить сюда» в нём значит не то, что уедет на сервер. Плюс легаси:
   * переставленные вещи сервер сортирует ПОД непереставленными, так что перестановка в неполном
   * списке утащила бы вниз и всё остальное.
   */
  // D-142: перетаскивание запрещено, пока шкаф не дочитан ЦЕЛИКОМ (`cursor == null`).
  //
  // `PUT /wardrobe/items-order` пишет порядок ТОЛЬКО присланным id, остальные остаются без него, а
  // сортировка кладёт вещи без порядка ПЕРВЫМИ. То есть одно перетаскивание на первой странице
  // утащило бы все шестьдесят загруженных вещей ПОД непрогруженные: человек двинул одну вещь, а
  // перевернулся весь шкаф. Дочитал до конца — перетаскивай.
  const reorderable =
    !batchActive && filter === 'ALL' && query.trim() === '' && cursor == null;
  const onReorderItem = useCallback(
    (id: number, toIndex: number) => {
      const prev = ready;
      const from = prev.findIndex((s) => s.id === id);
      if (from < 0) return;
      const to = Math.max(0, Math.min(toIndex, prev.length - 1));
      if (to === from) return;
      const arr = [...prev];
      const [moved] = arr.splice(from, 1);
      if (!moved) return;
      arr.splice(to, 0, moved);
      loadSeq.current += 1;
      haptics.tick();
      setItems(arr);
      // Молчать нельзя: порядок вещей приходит с сервера, и следующий рефетч откатит
      // перестановку — юзер должен знать, что она не сохранилась (ревью 2026-08-16).
      setWardrobeItemsOrder(arr.map((s) => s.id)).catch(() =>
        showToast('Порядок не сохранился — проверь связь.'),
      );
    },
    [ready, showToast],
  );

  const cells = useMemo<AnimatedGridCell[]>(
    () =>
      data.map((entry, i) => {
        const introDelayMs = introDone ? undefined : Math.min(i, 10) * 36;
        // Вся партия — от слота до вырезки фона — шимер-стаб БЕЗ фото под котом (D-93/D-94);
        // гейт batchActive обязателен: batchBgIds после конца фазы не чистится (см. bgCutting).
        const real = 'uri' in entry ? entry.item : entry;
        const stub =
          'uri' in entry || (batchActive && batchBgIds != null && batchBgIds.has(entry.id));
        const key = 'uri' in entry ? entry.key : (slotKeys.get(entry.id) ?? String(entry.id));
        if (stub || real == null) return { key, introDelayMs, element: <WardrobeStubTile /> };
        return {
          key,
          introDelayMs,
          dragId: reorderable ? real.id : undefined,
          element: (
            <WardrobeTile
              item={real}
              // Пока фон не вырезан (одиночные добавления) — локальный кадр вместо серверного.
              overrideUri={real.bg_status === 'PENDING' ? localUris.get(real.id) : undefined}
              // Ложная сработка refs-правила: тап-обработчик, не рендер-чтение.
              onPress={() => openDetail(real)}
            />
          ),
        };
      }),
    [data, batchActive, batchBgIds, introDone, slotKeys, localUris, openDetail, reorderable],
  );

  // Вещи, вокруг которых можно собрать первый образ (сегмент «Образы» без своих образов).
  const buildItems = useMemo(
    () =>
      ready.filter((i) => !i.given_away && i.bg_status !== 'PENDING').slice(0, BUILD_ITEMS_LIMIT),
    [ready],
  );
  // Узкое окно или крупный системный шрифт: «Гардероб» и «Собрать образ» в одну строку не встают,
  // и кнопка остаётся одной иконкой (подпись уходит диктору).
  const composeCompact = winW < 360 || fontScale > 1.2;
  // «Собрать образ» — как только в шкафу есть две вещи ЛЮБОГО происхождения (свои, из Shop, из
  // ленты): платье и туфли — уже образ. Первая версия прятала кнопку по порогу стартового блока
  // (`seed`, ≤ 2 СВОИХ вещей), и у человека с двумя вещами её не было вовсе (владелец 30.09).
  const canCompose = total >= LOOK_MIN_ITEMS;

  return (
    <Screen
      title="Гардероб"
      // D-170 (владелец 30.09): «Собрать образ» — в шапке справа, на обоих сегментах. Не карточкой
      // в сетке («не очень») и не диском: диск на этом табе по-прежнему добавляет вещь. Ссылки
      // «Все образы · N» больше нет — образы теперь сегмент этого же экрана.
      headerRight={
        segmentReady && canCompose ? (
          <Pressable
            onPress={openCompose}
            hitSlop={8}
            style={({ pressed }) => [
              styles.composeBtn,
              composeCompact ? styles.composeBtnCompact : null,
              pressed ? styles.pressed : null,
            ]}
            accessibilityRole="button"
            accessibilityLabel="Собрать образ"
          >
            <MaterialCommunityIcons name="view-dashboard-outline" size={18} color={color.ink} />
            {composeCompact ? null : (
              <Text style={styles.composeBtnText} maxFontSizeMultiplier={1.2}>
                Собрать образ
              </Text>
            )}
          </Pressable>
        ) : null
      }
    >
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
        ) : !segmentReady ? (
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
        ) : (
          <>
            {/* D-170: сегменты. Стоят над прокруткой, а не в ней: переключаться между образами и
                вещами надо и из середины длинной сетки. */}
            <View style={styles.segWrap}>
              <Segmented
                options={[
                  { key: 'looks', label: 'Образы', count: lookCount },
                  { key: 'items', label: 'Вещи', count: total },
                ]}
                value={segment}
                onChange={pickSegment}
              />
            </View>
            {/* Обычный ScrollView + собственный анимированный грид (WardrobeAnimatedGrid: FlatList
                не умеет layout-анимации в колонках).
                ⚠️ ВИРТУАЛИЗАЦИИ ЗДЕСЬ НЕТ, и это первый долг экрана при росте шкафа. Сегодня она
                не нужна (медиана 2 вещи, p90 — 9), но средний шкаф в категории ~166 вещей, а
                единственная воспроизведённая жалоба на лидеров — тормоза на 200+. Порог правки:
                как только p90 перевалит за полсотни, грид переезжает на FlatList numColumns={3}
                (тогда придётся отдать layout-анимации вставки — их FlatList в колонках не умеет). */}
            <ScrollView
              // Низ — под таб-бар, который лежит поверх экрана стеклом: высота бара плюс воздух,
              // чтобы последний ряд плиток дочитывался целиком.
              contentContainerStyle={[styles.grid, { paddingBottom: tabBarInset + space.md }]}
              showsVerticalScrollIndicator={false}
              keyboardShouldPersistTaps="handled"
              // D-142: подгрузка следующей страницы. Порог в один экран, а не «долистал до дна»:
              // страница должна прийти ДО того, как человек упрётся в пустоту. `scrollEventThrottle`
              // на 16 мс здесь не нужен — событие раз в 200 мс дешевле и решает ту же задачу.
              scrollEventThrottle={200}
              onScroll={({ nativeEvent: e }) => {
                if (segment !== 'items') return;
                const left =
                  e.contentSize.height - e.contentOffset.y - e.layoutMeasurement.height;
                if (left < e.layoutMeasurement.height) loadMore();
              }}
            >
              {segment === 'looks' ? (
                <View style={styles.looksPane}>
                  {unlock != null ? (
                    // Собирать не из чего: меньше двух вещей и своих образов нет. Пустое место под
                    // сегментом читалось как недогруженный экран (владелец 30.09: «кажется, что
                    // приложение лагает»), поэтому здесь шаги и число недостающих вещей.
                    <View style={styles.looksSeed}>
                      <View
                        style={styles.unlockSteps}
                        accessible
                        accessibilityLabel={`Вещей в шкафу: ${unlock.have} из ${LOOK_MIN_ITEMS}`}
                      >
                        {Array.from({ length: LOOK_MIN_ITEMS }, (_, i) => (
                          <View
                            key={i}
                            style={[styles.unlockStep, i < unlock.have ? styles.unlockStepDone : null]}
                          />
                        ))}
                      </View>
                      <Text style={styles.looksSeedTitle}>{unlock.title}</Text>
                      <Text style={styles.looksSeedBody}>{unlock.body}</Text>
                      <View style={styles.looksSeedAction}>
                        <Button label="Добавить вещь" onPress={() => addRef.current?.open()} />
                      </View>
                    </View>
                  ) : (
                    <>
                      {/* 2.0: образ дня — на «Сегодня» (§5.1); в Шкафу остаются свои образы. */}
                      {NEW_ACCENT ? null : (
                      <TodayStrip
                        layout="card"
                        title={null}
                        slate={slate}
                        slateFailure={slateFailure}
                        onRetrySlate={retrySlate}
                        looks={looks}
                        onOpenOwnLook={openOwnLook}
                        lookCount={lookCount}
                        looksKnown={looksKnown}
                        onOpenLook={onOpenDailyLook}
                        onCompose={openCompose}
                        onAdd={(bucket?: WardrobePickerBucket) => addRef.current?.open(bucket)}
                        onRendered={refreshSlate}
                        model={model}
                        onPickModel={openModelPicker}
                      />
                      )}
                      {looks != null && looks.length > 0 ? (
                        <View style={styles.lookGrid}>
                          {looks.map((lk, i) => (
                            <LookCard
                              key={lk.id}
                              look={lk}
                              width={lookTileW}
                              tilt={i % 2 ? 1 : -1}
                              onPress={() => openOwnLook(lk.id)}
                            />
                          ))}
                        </View>
                      ) : looks != null && buildItems.length > 0 ? (
                        // Своих образов нет: не пустой лист, а материал для первого (гейты 30.09).
                        <View style={styles.buildWrap}>
                          <View style={styles.buildHead}>
                            <Text style={styles.buildTitle}>Собери вокруг своей вещи</Text>
                            <Text style={styles.buildBody}>
                              Нажми на вещь, и она ляжет в новый образ
                            </Text>
                          </View>
                          <ScrollView
                            horizontal
                            showsHorizontalScrollIndicator={false}
                            contentContainerStyle={styles.buildRow}
                            style={styles.buildBleed}
                          >
                            {buildItems.map((wi) => (
                              <Pressable
                                key={wi.id}
                                onPress={() => buildFromItem(wi)}
                                style={({ pressed }) => [
                                  styles.buildTile,
                                  pressed ? styles.pressed : null,
                                ]}
                                accessibilityRole="button"
                                accessibilityLabel={`Собрать образ с вещью: ${wi.title ?? 'вещь из шкафа'}`}
                              >
                                <Img
                                  uri={wi.photo}
                                  style={styles.buildPhoto}
                                  contentFit="contain"
                                  recyclingKey={`build-${wi.id}`}
                                />
                              </Pressable>
                            ))}
                          </ScrollView>
                        </View>
                      ) : looks == null && looksFailed ? (
                        <View style={styles.looksFailed}>
                          <Text style={styles.looksFailedText}>Образы не загрузились.</Text>
                          <Pressable
                            onPress={() => {
                              setLooksFailed(false);
                              load();
                            }}
                            hitSlop={10}
                            accessibilityRole="button"
                            accessibilityLabel="Загрузить образы ещё раз"
                          >
                            <Text style={styles.deficitBtnText}>Повторить</Text>
                          </Pressable>
                        </View>
                      ) : null}
                    </>
                  )}
                </View>
              ) : (
              <>
              <View style={styles.masthead}>

                {/* Материал. Две плитки-источника открывают свой путь ОДНИМ тапом: человек уже
                    ответил на вопрос «откуда фото», и переспрашивать его внутри шторки — лишний
                    тап ровно там, где стоит единственный измеренный обрыв воронки (первая
                    вещь, 8,1%). */}
                {seed ? (
                  <View style={styles.seed}>
                    <Text style={styles.seedTitle}>
                      {ownReady === 0 ? 'Здесь будут твои вещи' : 'Продолжим'}
                    </Text>
                    <Text style={styles.seedBody}>
                      {ownReady === 0
                        ? 'Добавь то, что уже висит в шкафу. Уберём фон, чтобы вещь было удобно примерять и показывать.'
                        : 'Добавь ещё — из галереи можно сразу несколько'}
                    </Text>
                    <View style={styles.sourceRow}>
                      <Pressable
                        onPress={() => addRef.current?.open({ source: 'gallery' })}
                        style={({ pressed }) => [
                          styles.sourceTile,
                          pressed ? styles.sourceTilePressed : null,
                        ]}
                        accessibilityRole="button"
                        accessibilityLabel="Выбрать из галереи, сразу несколько фото"
                      >
                        <Ionicons name="images-outline" size={22} color={color.ink} />
                        <Text style={styles.sourceTitle}>Выбрать из галереи</Text>
                        <Text style={styles.sourceSub}>сразу несколько фото</Text>
                      </Pressable>
                      <Pressable
                        onPress={() => addRef.current?.open({ source: 'camera' })}
                        style={({ pressed }) => [
                          styles.sourceTile,
                          pressed ? styles.sourceTilePressed : null,
                        ]}
                        accessibilityRole="button"
                        accessibilityLabel="Снять фото, одну вещь"
                      >
                        <Ionicons name="camera-outline" size={22} color={color.ink} />
                        <Text style={styles.sourceTitle}>Снять фото</Text>
                        <Text style={styles.sourceSub}>одну вещь</Text>
                      </Pressable>
                    </View>

                    {favs != null && favs.length > 0 ? (
                      <View style={styles.favBlock}>
                        <View style={styles.favHead}>
                          <Text style={styles.favTitle}>Из твоего избранного</Text>
                          <Text style={styles.favHint}>для образов</Text>
                        </View>
                        <ScrollView
                          horizontal
                          showsHorizontalScrollIndicator={false}
                          contentContainerStyle={styles.favRow}
                          keyboardShouldPersistTaps="always"
                        >
                          {favs.slice(0, SEED_FAV_LIMIT).map((f) => (
                            // Тап по самой миниатюре кладёт вещь в шкаф (владелец 28.09: кнопки
                            // «В шкаф» под каждой — «кринж»). Знак «+» в углу — тот же, что у шторки
                            // «Из понравившегося». `Pressable` в горизонтальном скролле не съедает
                            // скролл: поехал палец — нажатие отменяется.
                            <Pressable
                              key={f.key}
                              onPress={() => addFav(f)}
                              disabled={favBusy != null}
                              style={({ pressed }) => [styles.favCard, pressed ? styles.favCardPressed : null]}
                              accessibilityRole="button"
                              accessibilityLabel={`В шкаф: ${f.title}`}
                            >
                              {/* `Img`, а не голый `Image`: кадр уже лежит в дисковом кэше после
                                  ленты, и второй раз по сети он не поедет. */}
                              <Img
                                uri={f.photos[0]}
                                style={styles.favPhoto}
                                recyclingKey={`seedfav-${f.key}`}
                              />
                              <View style={styles.favBadge} pointerEvents="none">
                                <Ionicons name="add" size={16} color={color.white} />
                              </View>
                              {favBusy === f.key ? (
                                <View style={styles.favBusy} pointerEvents="none">
                                  <ActivityIndicator color={color.white} />
                                </View>
                              ) : null}
                            </Pressable>
                          ))}
                        </ScrollView>
                      </View>
                    ) : null}
                  </View>
                ) : null}

                {showChips ? (
                  // Полоса чипов несёт свой гуттер (первый чип — ровно по полю экрана), поэтому
                  // из паддинга контейнера её вынимаем: иначе первый чип стоял на 40pt вместо 20
                  // (owner 2026-09-08: «отступ у первого чипа какой-то большой»).
                  <View style={styles.chipsBleed}>
                    <WardrobeFilterChips
                      counts={counts}
                      customs={customs}
                      customCounts={customCounts}
                      total={total}
                      feedCount={feedCount}
                      selected={filter}
                      onSelect={setFilter}
                      onCreate={() => setCreateOpen(true)}
                    />
                  </View>
                ) : null}

                {/* Заголовка «Вещи · 0» не бывает: считать нечего, и строка была бы подписью к
                    пустому месту. */}
                {total > 0 ? (
                  <View style={styles.gridHead}>
                    <Text style={styles.gridTitle}>Вещи · {visible.length}</Text>
                    <View style={styles.gridHeadRight}>
                      {searchAffordance ? (
                        <Pressable
                          onPress={() => {
                            haptics.tick();
                            setSearchOpen((v) => {
                              if (v) setQuery('');
                              return !v;
                            });
                          }}
                          hitSlop={10}
                          style={({ pressed }) => [styles.iconBtn, pressed ? styles.pressed : null]}
                          accessibilityRole="button"
                          accessibilityLabel={searchExpanded ? 'Закрыть поиск' : 'Искать по названию'}
                        >
                          <Ionicons
                            name={searchExpanded ? 'close' : 'search'}
                            size={18}
                            color={color.muted}
                          />
                        </Pressable>
                      ) : null}
                      {/* «Разобрать» — приглашение, не задание: тихая ссылка того же веса, что
                          «Образы» выше. Порог считается по СВОИМ вещам: колода из чужих снимков
                          спрашивала бы про имущество, которого у человека нет. */}
                      {canSort ? (
                        <Pressable
                          onPress={openSort}
                          hitSlop={10}
                          style={({ pressed }) => [
                            styles.quietLink,
                            pressed ? styles.pressed : null,
                          ]}
                          accessibilityRole="button"
                          accessibilityLabel="Разобрать шкаф: посмотрим вещи по одной"
                        >
                          <Text style={styles.quietLinkText}>Разобрать</Text>
                          <Ionicons name="chevron-forward" size={15} color={color.muted} />
                        </Pressable>
                      ) : null}
                    </View>
                  </View>
                ) : null}

                {searchExpanded ? (
                  <Animated.View
                    entering={
                      reduceMotion
                        ? undefined
                        : FadeIn.duration(140).reduceMotion(ReduceMotion.System)
                    }
                    exiting={
                      reduceMotion
                        ? undefined
                        : FadeOut.duration(110).reduceMotion(ReduceMotion.System)
                    }
                    style={styles.searchBox}
                  >
                    <Ionicons name="search" size={16} color={color.muted} />
                    <TextInput
                      style={styles.searchInput}
                      value={query}
                      onChangeText={setQuery}
                      placeholder="Найти по названию"
                      placeholderTextColor={color.muted}
                      // Автофокус только когда поле открыл человек: на большом шкафу оно стоит
                      // всегда, и клавиатура на каждый вход в гардероб — это стена.
                      autoFocus={searchOpen}
                      returnKeyType="search"
                      autoCorrect={false}
                      accessibilityLabel="Поиск по названию вещи"
                    />
                  </Animated.View>
                ) : null}

                {/* Нехватка категории — тихой строкой под заголовком сетки, со своей рабочей
                    кнопкой (D-125: самый конверсионный призыв фичи). Остальные причины пустого
                    слейта сюда не приходят: они не называют действия. */}
                {deficitNote != null ? (
                  <View style={styles.deficitRow}>
                    <Text style={styles.deficitText}>{deficitNote.text}</Text>
                    <Pressable
                      onPress={() => {
                        haptics.tick();
                        track('client:tap', { target: deficitNote.target });
                        addRef.current?.open(
                          deficitNote.kind === 'add'
                            ? (slate?.missing_groups[0] as WardrobePickerBucket | undefined)
                            : undefined,
                        );
                      }}
                      hitSlop={10}
                      style={({ pressed }) => [styles.deficitBtn, pressed ? styles.pressed : null]}
                      accessibilityRole="button"
                      accessibilityLabel={deficitNote.a11y}
                    >
                      <Text style={styles.deficitBtnText}>{deficitNote.action}</Text>
                    </Pressable>
                  </View>
                ) : null}
              </View>

              {total > 0 ? (
                <WardrobeAnimatedGrid
                  cells={cells}
                  onReorderItem={reorderable ? onReorderItem : undefined}
                />
              ) : null}

              {!batchActive && total > 0 && visible.length === 0 ? (
                <View style={styles.emptyFilter}>
                  <Text style={styles.emptyFilterText}>
                    {query.trim() !== '' ? 'Ничего не нашли.' : 'В этом шкафу пока пусто.'}
                  </Text>
                </View>
              ) : null}
              </>
              )}
            </ScrollView>

            {/* Кот-прелоадер (owner-supplied Lottie) ПОВЕРХ зоны грида — шимер-стабы видны под
                ним. pointerEvents none: скролл и жесты проходят сквозь. Reduce-motion →
                статичный кадр. Поздравления после партии нет: результат — сами вещи в сетке и
                выросшее число в заголовке. */}
            {batchActive ? (
              <View
                style={styles.batchOverlay}
                pointerEvents="none"
                // `accessible`: без него роль progressbar на голом View не экспонируется, а
                // скринридер читал подпись дважды (ревью 2026-09-04).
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

            {/* Плавающей пилюли «+ Добавить вещь» больше нет (owner 2026-09-08): она закрывала
                грид, а рядом в баре уже стоял второй «＋». Вход в добавление — диск в баре,
                который на этом табе перекрашивается в графит (TabNavigator → `addSeq`). */}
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
          loadSlate()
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
      {/* D-94: «+ Свой шкаф» из полосы бирок — новая полка появляется биркой сразу. */}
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
  // paddingTop — воздух между строкой заголовка и первой карточкой образа: без него ряд
  // прижимался к заголовку (owner 2026-09-08: «сильно прижато вверх»).
  // D-170: воздух под заголовком дают сегменты, поэтому у машхеда отступ сверху маленький.
  masthead: { gap: 14, paddingBottom: 2, paddingTop: 4 },
  chipsBleed: { marginHorizontal: -space.gutter },
  // ---- D-170: шапка, сегменты, сегмент «Образы» ----
  segWrap: { paddingHorizontal: space.gutter, paddingBottom: 10 },
  composeBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    minHeight: 38,
    paddingLeft: 11,
    paddingRight: 14,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
  },
  composeBtnCompact: { width: 38, paddingLeft: 0, paddingRight: 0, justifyContent: 'center' },
  composeBtnText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  looksPane: { gap: 16, paddingTop: 4 },
  lookGrid: { flexDirection: 'row', flexWrap: 'wrap', columnGap: LOOK_COLUMN_GAP, rowGap: 16 },
  looksSeed: { paddingTop: 72, paddingHorizontal: space.md, alignItems: 'center', gap: 10 },
  looksSeedTitle: {
    fontFamily: font.display,
    fontSize: 20,
    lineHeight: 26,
    letterSpacing: -0.5,
    color: color.ink,
    textAlign: 'center',
  },
  looksSeedBody: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
  },
  looksSeedAction: { alignSelf: 'stretch', marginTop: 12 },
  // Шаги до первого образа: сколько вещей уже есть из нужных двух.
  unlockSteps: { flexDirection: 'row', gap: 6, marginBottom: 6 },
  unlockStep: { width: 28, height: 6, borderRadius: radius.pill, backgroundColor: color.surfaceSunk },
  unlockStepDone: { backgroundColor: color.primaryDeep },
  buildWrap: { gap: 12 },
  buildHead: { gap: 3 },
  buildTitle: { fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  buildBody: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  // Полоса несёт свой гуттер, как бирки: первая плитка ровно по полю экрана, хвост уходит за край.
  buildBleed: { marginHorizontal: -space.gutter },
  buildRow: { gap: 10, paddingHorizontal: space.gutter },
  buildTile: {
    width: 84,
    height: 104,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  buildPhoto: { width: 70, height: 88 },
  looksFailed: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  looksFailedText: { flex: 1, fontFamily: font.regular, fontSize: 14, color: color.muted },
  quietLink: { flexDirection: 'row', alignItems: 'center', gap: 2, paddingVertical: 2 },
  quietLinkText: { fontFamily: font.semibold, fontSize: 14, color: color.muted },
  pressed: { opacity: 0.55 },
  iconBtn: { width: 28, height: 28, alignItems: 'center', justifyContent: 'center' },
  // ---- seed: материал для первого шкафа ----
  seed: { gap: 10 },
  seedTitle: { ...type.h3, fontFamily: font.bold },
  seedBody: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  sourceRow: { flexDirection: 'row', gap: 10 },
  // Две равные плитки: у галереи и камеры разные сценарии («вещи уже сняты» / «вещи передо
  // мной»), и предпочитать одну за человека тут нечем.
  sourceTile: {
    flex: 1,
    minHeight: 92,
    paddingVertical: 14,
    paddingHorizontal: 12,
    gap: 2,
    borderRadius: radius.lg,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    justifyContent: 'center',
  },
  sourceTilePressed: { backgroundColor: color.surfaceSunk },
  sourceTitle: { fontFamily: font.semibold, fontSize: 15, color: color.ink, marginTop: 6 },
  sourceSub: { fontFamily: font.regular, fontSize: 12, color: color.muted },
  favBlock: { gap: 8, marginTop: 4 },
  favHead: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between' },
  favTitle: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  favHint: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  favRow: { gap: 10, paddingRight: space.gutter },
  favCard: { width: 92, height: 92, borderRadius: radius.md, overflow: 'hidden' },
  favCardPressed: { opacity: 0.85 },
  favPhoto: {
    width: 92,
    height: 92,
    borderRadius: radius.md,
    backgroundColor: color.surfaceSunk,
  },
  // «+» в углу миниатюры — та же метка, что у шторки «Из понравившегося», под 92-pt плитку.
  favBadge: {
    position: 'absolute',
    top: 6,
    right: 6,
    width: 26,
    height: 26,
    borderRadius: 13,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  favBusy: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    backgroundColor: 'rgba(39,33,40,0.35)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  // ---- заголовок сетки ----
  gridHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: space.md,
    minHeight: 32,
  },
  gridTitle: { flexShrink: 1, fontFamily: font.bold, fontSize: 17, letterSpacing: -0.3, color: color.ink },
  gridHeadRight: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  searchBox: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    minHeight: 44,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  searchInput: {
    flex: 1,
    padding: 0,
    fontFamily: font.regular,
    fontSize: 15,
    color: color.ink,
  },
  // Строка нехватки: текст + рабочая кнопка, оба тихие — это приглашение, а не предупреждение.
  deficitRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingVertical: 2,
  },
  deficitText: { flex: 1, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  deficitBtn: { paddingVertical: 6, paddingHorizontal: 4 },
  deficitBtnText: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
  // ---- grid (раскладку ячеек считает WardrobeAnimatedGrid, тут только рамка скролла) ----
  grid: { paddingHorizontal: space.gutter, gap: 14 },
  emptyFilter: { paddingTop: 32, alignItems: 'center' },
  emptyFilterText: { fontFamily: font.regular, fontSize: 15, color: color.muted },
  // ---- batch preloader (owner 2026-08-15): кот поверх зоны грида, стабы под ним ----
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
  batchCaption: {
    fontFamily: font.semibold,
    fontSize: 15,
    color: color.muted,
    marginTop: -8,
    textAlign: 'center',
    paddingHorizontal: space.gutter,
  },
  // Шимер-стаб партии: та же геометрия, что у плитки (квадрат фото + строка названия).
  stubTile: { width: '100%', gap: 8 },
  stubPhoto: { height: 'auto', aspectRatio: 1 },
  stubTitleLine: { alignSelf: 'center' },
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
