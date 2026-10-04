/* eslint-disable react-hooks/immutability -- Reanimated shared value (`reveal`) мутируется из
   обработчика и layout-эффекта по замыслу; правило immutability не умеет моделировать значения
   UI-потока (тот же дисклеймер, что у `BannerSlot` и `AxisReveal`). */
import { Ionicons } from '@expo/vector-icons';
import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import {
  Keyboard,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  type TextInput,
  useWindowDimensions,
  View,
} from 'react-native';
import Animated, {
  Easing,
  FadeInDown,
  FadeOut,
  interpolate,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from 'react-native-reanimated';

import { getShopFilters, parseShopSearch } from '../../api/shop';
import { windowFit } from '../../lib/narrowLayout';
import { shopFiltersActive, shopFiltersEqual } from '../../lib/shopScreen';
import type { ShopFilterState } from '../../lib/shopScreen';
import {
  clearDimension,
  colorFamily,
  filtersScope,
  negatedWords,
  parsedRows,
  productsWord,
  SEARCH_COPY,
  stripChips,
} from '../../lib/shopSearch';
import type { DimensionKind, ParsedRow } from '../../lib/shopSearch';
import { color, easeOut, font, radius, space } from '../../theme';
import type { CategoryGroup } from '../../types/category';
import type { ShopFilters, ShopPosition, ShopSearchParsed } from '../../types/shopApi';
import { Button } from '../ui/Button';
import { AxisReveal } from './AxisReveal';
import { RefineChips } from './RefineChips';
import { ShopAxisEditor } from './ShopAxisEditor';
import { ShopSearchField } from './ShopSearchField';

const EASE = Easing.bezier(...easeOut);
/**
 * Вход и уход экрана поиска. Он смонтирован заранее и анимируется на UI-потоке: монтаж панели и
 * подмена шапки на каждое открытие давали заметный тормоз (владелец 03.10).
 *
 * Движение настоящее, а не одна прозрачность: содержимое подъезжает снизу и проявляется, на
 * выходе уезжает вниз и гаснет. Первая версия (150/110 мс на ease-out-expo) проходила 90 % пути
 * за первые сорок миллисекунд и читалась как «без анимации»: вход теперь тормозит к концу
 * (ease-out), уход разгоняется (ease-in), и то и другое видно глазом.
 */
const SHOW_MS = 280;
const HIDE_MS = 220;
const SHOW_EASE = Easing.out(Easing.cubic);
const HIDE_EASE = Easing.in(Easing.cubic);
/** На сколько точек содержимое съезжает вниз в закрытом положении. */
const CONTENT_SHIFT = 28;
/** Фокус в поле после въезда: клавиатура не едет одновременно с ним. */
const FOCUS_DELAY_MS = 300;
/** Высота шапки ленты: поля `Screen.titleRow` 16 + 16 и строка 40 (её держит коробка лупы).
 *  Поле стоит по центру той же строки, что имена лент и лупа, а тело начинается там же, где
 *  у ленты начинаются плашки и колода. */
const HEADER_H = 72;
/** Кнопка «Показать» выезжает снизу, когда появилось что применять. */
const CTA_ENTERING = FadeInDown.duration(240)
  .easing(EASE)
  .withInitialValues({ opacity: 0, transform: [{ translateY: 16 }] });
const CTA_EXITING = FadeOut.duration(140);

/** Пауза между буквой и разбором: короче клавиатурного ритма, но не на каждую букву. */
const PARSE_DEBOUNCE_MS = 250;
/** Пауза между правкой черновика и запросом фасетов по нему. */
const FACETS_DEBOUNCE_MS = 300;

export interface ParseState {
  /** Для какого текста разбор (trim); `''` — ещё ничего не разбирали. */
  forQuery: string;
  value: ShopSearchParsed | null;
  /** Разбор в пути для текущего текста. */
  pending: boolean;
}

/**
 * Разбор запроса по мере набора (`GET /shop/search/parse`, экран 03 холста). Ответ на устаревший
 * текст отбрасывается по поколению; отказ (сеть, лимит) это «не поняли», не ошибка на экране:
 * искать по словам можно и без разбора.
 */
export function useShopSearchParse(query: string, position: ShopPosition): ParseState {
  // Состояние пишется только из ответа сети; «в пути» и «для какого текста» выводятся из него,
  // чтобы эффект не звал setState синхронно (react-hooks/set-state-in-effect).
  const [done, setDone] = useState<{ forQuery: string; value: ShopSearchParsed | null }>({
    forQuery: '',
    value: null,
  });
  const gen = useRef(0);
  const text = query.trim();
  useEffect(() => {
    const seq = ++gen.current;
    if (!text) return;
    const t = setTimeout(() => {
      parseShopSearch(text, position)
        .then((parsed) => {
          if (seq === gen.current) setDone({ forQuery: text, value: parsed });
        })
        .catch(() => {
          if (seq === gen.current) setDone({ forQuery: text, value: null });
        });
    }, PARSE_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [text, position]);
  const ready = text.length > 0 && done.forQuery === text;
  return { forQuery: ready ? text : '', value: ready ? done.value : null, pending: text.length > 0 && !ready };
}

/**
 * Фасеты по черновику (`GET /shop/filters?scoped`): «Показать N», счётчики цвета и деталей.
 * Первый запрос после включения идёт сразу, следующие с паузой; ответ на устаревший черновик
 * отбрасывается. Прежние фасеты остаются на экране, пока едут новые (счётчики не мигают), а
 * число на кнопке показывается только свежее.
 */
function useScopedFacets(
  position: ShopPosition,
  draft: ShopFilterState,
  enabled: boolean,
): { facets: ShopFilters | null; total: number | null; failed: boolean } {
  const key = JSON.stringify(filtersScope(draft));
  const [got, setGot] = useState<{ key: string; value: ShopFilters } | null>(null);
  // Для какого скоупа запрос упал: редактор тогда не висит на «Считаем…» (tester 04.10).
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const gen = useRef(0);
  const fetchedOnce = useRef(false);
  useEffect(() => {
    if (!enabled) {
      fetchedOnce.current = false;
      return;
    }
    const seq = ++gen.current;
    const run = (): void => {
      getShopFilters(position, JSON.parse(key) as ReturnType<typeof filtersScope>)
        .then((f) => {
          if (seq === gen.current) setGot({ key, value: f });
        })
        .catch(() => {
          if (seq === gen.current) setFailedKey(key);
        });
    };
    if (!fetchedOnce.current) {
      fetchedOnce.current = true;
      run();
      return;
    }
    const t = setTimeout(run, FACETS_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [enabled, key, position]);
  return {
    facets: got?.value ?? null,
    total: got?.key === key ? got.value.total : null,
    failed: failedKey === key && got?.key !== key,
  };
}

export interface ShopSearchPanelHandle {
  /** Запустить проявление или уход сразу из обработчика тапа, не дожидаясь рендера экрана. */
  reveal: (on: boolean) => void;
}

interface Props {
  /** Экран поиска открыт. Он смонтирован всегда; закрытый прозрачен и не ловит касаний. */
  open: boolean;
  /** Сервер умеет поиск (`ShopFilters.search`). Без него экран работает одними чипами:
   *  категория, размер, цена, магазины; поля, цвета и деталей нет. */
  searchEnabled: boolean;
  /** Safe-area сверху и поле под таб-бар снизу: оверлей стоит абсолютом в корне `Screen`. */
  topInset: number;
  bottomInset: number;
  position: ShopPosition;
  query: string;
  onQuery: (text: string) => void;
  onCancel: () => void;
  parse: ParseState;
  catalog: ShopFilters | null;
  /** Справочник тип-групп (`GET /categories`) для строк категорий. */
  groups: readonly CategoryGroup[];
  recents: readonly string[];
  /** Что сейчас применено к колоде. */
  applied: ShopFilterState;
  /** Черновик уточнений: чипы и редакторы осей правят его, колода меняется по «Показать». */
  draft: ShopFilterState;
  onDraft: (next: ShopFilterState) => void;
  /** Тап по «Искать «…»» или по недавнему: применить запрос поверх черновика. */
  onSubmit: (q: string) => void;
  onRemoveRecent: (q: string) => void;
  /** Чип остатка слов: вернуть текст в поле. */
  onEditQuery: () => void;
  /** «Показать N товаров»: применить черновик и закрыть поиск. */
  onApply: () => void;
  onReset: () => void;
  /** Раскрыли редактор оси (телеметрия). */
  onAxisOpen?: (dim: DimensionKind) => void;
}

/**
 * Экран поиска под полем в шапке (холст, экраны 02 и 03; правки владельца 03.10). Всё на одном
 * экране, без шторок:
 *
 * - пустое поле: ряд чипов осей («Сейчас ищем» под активным запросом, иначе «Или выбери»), тап
 *   по чипу раскрывает редактор оси прямо под рядом, выбор копится черновиком; затем недавние
 *   запросы с устройства;
 * - с текстом: строка «Искать «…»» с числом найденного и «Так тебя поняли» чипами осей, которые
 *   разбор вытащил из слов;
 * - черновик отличается от применённого — внизу кнопка «Показать N товаров».
 *
 * Оверлей поверх всей ленты вместе с её шапкой: поле стоит на месте имён лент и лупы, но шапку
 * под ним никто не перестраивает. Смонтирован всегда, закрытый прозрачен и не ловит касаний:
 * открытие и уход это одна короткая смена прозрачности на UI-потоке, без монтажа и без подмены
 * шапки (с ними анимация заметно тормозила).
 */
export const ShopSearchPanel = forwardRef<ShopSearchPanelHandle, Props>(function ShopSearchPanel(
  {
    open,
    searchEnabled,
    topInset,
    bottomInset,
    position,
    query,
    onQuery,
    onCancel,
    parse,
    catalog,
    groups,
    recents,
    applied,
    draft,
    onDraft,
    onSubmit,
    onRemoveRecent,
    onEditQuery,
    onApply,
    onReset,
    onAxisOpen,
  },
  ref,
) {
  const fit = windowFit(useWindowDimensions().width);
  const input = useRef<TextInput>(null);
  const scroll = useRef<ScrollView>(null);
  const reveal = useSharedValue(open ? 1 : 0);
  // Куда анимация уже едет: быстрый путь из обработчика и страховочный layout-эффект зовут одно
  // и то же, второй вызов не должен перезапускать кривую с середины.
  const target = useRef(open);
  const animate = useCallback(
    (on: boolean) => {
      if (target.current === on) return;
      target.current = on;
      reveal.value = withTiming(on ? 1 : 0, {
        duration: on ? SHOW_MS : HIDE_MS,
        easing: on ? SHOW_EASE : HIDE_EASE,
        reduceMotion: ReduceMotion.System,
      });
    },
    [reveal],
  );
  useImperativeHandle(ref, () => ({ reveal: animate }), [animate]);
  // Страховка к быстрому пути из обработчика: прозрачность всегда приходит к состоянию `open`.
  useLayoutEffect(() => animate(open), [open, animate]);
  // Фокус после проявления; на закрытии список возвращается к началу для следующего захода.
  useEffect(() => {
    if (!open) {
      scroll.current?.scrollTo({ y: 0, animated: false });
      return;
    }
    if (!searchEnabled) return;
    const t = setTimeout(() => input.current?.focus(), FOCUS_DELAY_MS);
    return () => clearTimeout(t);
  }, [open, searchEnabled]);
  // Два слоя на одном значении. Фон проявляется на месте и успевает стать плотным раньше
  // содержимого; содержимое (поле и всё под ним) проявляется вслед и едет одной плитой. Одним
  // общим кроссфейдом текст поиска просвечивал бы сквозь карточку: выглядело грязно. На выходе
  // порядок обратный: сначала уходит содержимое, последним растворяется фон.
  const bgStyle = useAnimatedStyle(() => ({
    opacity: interpolate(reveal.value, [0, 0.55], [0, 1], 'clamp'),
  }));
  const sheetStyle = useAnimatedStyle(() => ({
    opacity: interpolate(reveal.value, [0.25, 1], [0, 1], 'clamp'),
    transform: [{ translateY: interpolate(reveal.value, [0, 1], [CONTENT_SHIFT, 0]) }],
  }));

  const text = query.trim();
  const parsed = parse.forQuery === text ? parse.value : null;
  const rows = parsedRows(text, parsed, catalog);
  const searchRow = rows.find((r) => r.kind === 'search');
  const understood = rows.filter((r) => r.kind !== 'search');
  const stale = text.length > 0 && parse.forQuery !== text;

  const [openDim, setOpenDim] = useState<DimensionKind | null>(null);
  // Раскрытая ось сворачивается на закрытии экрана (подстройка состояния под проп в рендере):
  // к следующему открытию ряд чипов стоит свёрнутым, а схлопывание не играет на глазах.
  const [prevOpen, setPrevOpen] = useState(open);
  if (open !== prevOpen) {
    setPrevOpen(open);
    if (!open) setOpenDim(null);
  }
  const active = shopFiltersActive(draft);
  const changed = open && !shopFiltersEqual(draft, applied);
  // Фасеты нужны, когда раскрыт редактор (счётчики цвета и деталей) или есть что применять.
  // Без поиска на сервере скоупных фасетов нет: кнопка «Показать» остаётся без числа.
  const { facets, total, failed: facetsFailed } = useScopedFacets(
    position,
    draft,
    open && searchEnabled && (openDim != null || changed),
  );
  const negated = negatedWords(parsed, catalog);

  const patch = useCallback((p: Partial<ShopFilterState>) => onDraft({ ...draft, ...p }), [draft, onDraft]);
  const onChip = useCallback(
    (dim: DimensionKind | 'query') => {
      if (dim === 'query') {
        onEditQuery();
        return;
      }
      // Редактор встаёт под чипами: клавиатура его закрыла бы.
      Keyboard.dismiss();
      const next = openDim === dim ? null : dim;
      if (next) onAxisOpen?.(next);
      setOpenDim(next);
    },
    [openDim, onEditQuery, onAxisOpen],
  );
  const onChipClear = useCallback(
    (dim: DimensionKind | 'query') => {
      // С клавиатурой кнопка «Показать» на iOS уходила под неё: правка чипа её убирает.
      Keyboard.dismiss();
      onDraft(clearDimension(draft, dim));
    },
    [draft, onDraft],
  );

  return (
    // Модальная для скринридера, пока открыта: лента под оверлеем не видна, читать её незачем.
    // Закрытая спрятана от него целиком и не ловит касаний.
    <Animated.View
      style={[styles.root, { paddingTop: topInset, bottom: bottomInset }]}
      pointerEvents={open ? 'auto' : 'none'}
      accessibilityViewIsModal={open}
      accessibilityElementsHidden={!open}
      importantForAccessibility={open ? 'yes' : 'no-hide-descendants'}
      accessibilityLabel={SEARCH_COPY.a11ySearch}
    >
      <Animated.View style={[styles.bg, bgStyle]} />
      <Animated.View style={[styles.sheet, sheetStyle]}>
        <View style={[styles.header, { paddingHorizontal: fit.gutter }]}>
          {searchEnabled ? (
            <ShopSearchField
              inputRef={input}
              value={query}
              onChange={onQuery}
              onSubmit={() => onSubmit(query)}
              onCancel={onCancel}
            />
          ) : (
            // Сервер поиска не умеет: вместо поля заголовок, экран работает одними чипами.
            <View style={styles.titleRow}>
              <Text style={styles.title} numberOfLines={1}>
                {SEARCH_COPY.filtersTitle}
              </Text>
              <Pressable
                onPress={onCancel}
                hitSlop={{ top: 12, bottom: 12, left: 8, right: 12 }}
                accessibilityRole="button"
                accessibilityLabel={SEARCH_COPY.cancel}
              >
                <Text style={styles.reset}>{SEARCH_COPY.cancel}</Text>
              </Pressable>
            </View>
          )}
        </View>
        <View style={styles.body}>
          <ScrollView
            ref={scroll}
            style={styles.scroll}
            contentContainerStyle={[styles.content, changed && styles.contentWithCta]}
            keyboardShouldPersistTaps="handled"
            keyboardDismissMode="on-drag"
            showsVerticalScrollIndicator={false}
          >
            {text.length === 0 ? (
              <>
                <View style={styles.block}>
                  <View style={styles.labelRow}>
                    <Text style={styles.label}>{active ? SEARCH_COPY.refineTitle : SEARCH_COPY.orPick}</Text>
                    {active ? (
                      <Pressable
                        onPress={onReset}
                        hitSlop={{ top: 14, bottom: 14, left: 12, right: 8 }}
                        accessibilityRole="button"
                        accessibilityLabel={SEARCH_COPY.resetAll}
                      >
                        <Text style={styles.reset}>{SEARCH_COPY.resetAll}</Text>
                      </Pressable>
                    ) : null}
                  </View>
                  {/* Чипы и слот редактора без зазора между собой: отступ живёт внутри слота, иначе
                      он оставался бы под чипами, пока слот схлопывается, и снимался бы рывком. */}
                  <View>
                    <RefineChips
                      chips={stripChips(draft, catalog, searchEnabled)}
                      openDim={openDim}
                      onOpen={onChip}
                      onClear={onChipClear}
                    />
                    {/* Редактор оси раздвигает слот под чипами; недавнее ниже съезжает вместе с ним. */}
                    <AxisReveal
                      openKey={openDim}
                      render={(dim) => (
                        <View style={styles.editor}>
                          <ShopAxisEditor
                            kind={dim}
                            catalog={catalog}
                            groups={groups}
                            facets={facets}
                            facetsFailed={facetsFailed}
                            details={searchEnabled}
                            draft={draft}
                            patch={patch}
                          />
                        </View>
                      )}
                    />
                  </View>
                </View>
                {recents.length > 0 && searchEnabled ? (
                  <View style={styles.block}>
                    <Text style={styles.label}>{SEARCH_COPY.recents}</Text>
                    {recents.map((q) => (
                      <View key={q} style={styles.recent}>
                        <Pressable
                          onPress={() => onSubmit(q)}
                          style={({ pressed }) => [styles.recentBody, pressed && styles.pressed]}
                          accessibilityRole="button"
                          accessibilityLabel={SEARCH_COPY.searchFor(q)}
                        >
                          <Ionicons name="time-outline" size={18} color={color.muted} />
                          <Text style={styles.recentText} numberOfLines={1}>
                            {q}
                          </Text>
                        </Pressable>
                        <Pressable
                          onPress={() => onRemoveRecent(q)}
                          style={styles.recentX}
                          accessibilityRole="button"
                          accessibilityLabel={`Убрать из недавнего: ${q}`}
                        >
                          <Ionicons name="close" size={18} color={color.muted} />
                        </Pressable>
                      </View>
                    ))}
                  </View>
                ) : null}
              </>
            ) : (
              <>
                <Pressable
                  onPress={() => onSubmit(text)}
                  style={({ pressed }) => [styles.searchRow, pressed && styles.pressed]}
                  accessibilityRole="button"
                  accessibilityLabel={searchRow?.label ?? SEARCH_COPY.searchFor(text)}
                >
                  <Ionicons name="search" size={20} color={color.ink} />
                  <Text style={styles.searchText} numberOfLines={2}>
                    {SEARCH_COPY.searchFor(text)}
                  </Text>
                  {/* Число только когда запрос применится как есть: поверх выбранных чипов оно
                      было бы числом без них и обещало больше, чем придёт (гейты 04.10). */}
                  {parsed && !stale && !active ? (
                    <Text style={styles.searchCount}>{productsWord(parsed.result_count)}</Text>
                  ) : null}
                </Pressable>
                {parsed && !stale ? (
                  <View style={styles.block}>
                    <Text style={styles.label}>{SEARCH_COPY.understood}</Text>
                    {understood.length > 0 ? (
                      <View style={styles.chips}>
                        {understood.map((row, i) => (
                          <UnderstoodChip key={`${row.kind}:${i}`} row={row} />
                        ))}
                      </View>
                    ) : (
                      <Text style={styles.note}>{SEARCH_COPY.nothingParsed}</Text>
                    )}
                    {/* Отрицание честной строкой, а не чипом среди понятого: исключать по нему
                        лента не умеет (гейты 04.10). */}
                    {negated ? <Text style={styles.note}>{SEARCH_COPY.notApplied(negated)}</Text> : null}
                  </View>
                ) : null}
              </>
            )}
          </ScrollView>
          {/* Одна кнопка на весь черновик: с текстом в поле её нет, там применяет «Искать «…»». */}
          {changed && text.length === 0 ? (
            <Animated.View style={styles.cta} entering={CTA_ENTERING} exiting={CTA_EXITING}>
              <Button label={SEARCH_COPY.show(total)} onPress={onApply} disabled={total === 0} />
            </Animated.View>
          ) : null}
        </View>
      </Animated.View>
    </Animated.View>
  );
});

function UnderstoodChip({ row }: { row: ParsedRow }) {
  return (
    <View style={styles.chip} accessible accessibilityLabel={row.label}>
      {row.kind === 'color' ? (
        <View style={[styles.swatch, { backgroundColor: colorFamily(row.key).hex }]} />
      ) : null}
      <Text style={styles.chipText} numberOfLines={1}>
        {row.label}
      </Text>
      {row.kind === 'category' && row.count != null ? (
        <Text style={styles.chipCount}>{row.count}</Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  // Абсолют считается от края корня `Screen`, его поля не в счёт: safe-area приходит пропом.
  root: { position: 'absolute', top: 0, left: 0, right: 0 },
  bg: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: color.bg },
  // Строка поля на месте шапки ленты: та же высота, поле по центру строки имён лент.
  header: { height: HEADER_H, justifyContent: 'center' },
  // Плита содержимого: поле и всё под ним едут вместе поверх проявляющегося фона.
  sheet: { flex: 1 },
  body: { flex: 1 },
  scroll: { flex: 1 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, paddingBottom: space.xl, gap: 20 },
  // Хвост под кнопку «Показать»: последняя строка редактора не прячется за ней.
  contentWithCta: { paddingBottom: space.xl + 72 },
  block: { gap: 10 },
  label: { fontFamily: font.semibold, fontSize: 13, color: color.muted },
  labelRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  // Режим без поиска: заголовок на месте поля.
  titleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.5, color: color.ink, flexShrink: 1 },
  reset: { fontFamily: font.semibold, fontSize: 14, color: color.accentDeep },
  // Редактор оси под рядом чипов: чуть больше воздуха, чем между чипами, чтобы читался отдельно.
  // Отступом внутри слота, а не зазором снаружи: он схлопывается вместе со слотом.
  editor: { paddingTop: 16 },
  cta: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: space.gutter,
    paddingTop: 10,
    paddingBottom: 12,
    backgroundColor: color.bg,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },
  recent: { flexDirection: 'row', alignItems: 'center' },
  recentBody: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 44 },
  recentText: { flex: 1, fontFamily: font.regular, fontSize: 16, color: color.ink },
  recentX: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center', marginRight: -12 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  searchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 52,
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  searchText: { flex: 1, fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  searchCount: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  chip: {
    height: 32,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    borderRadius: radius.pill,
    backgroundColor: color.ink,
  },
  chipText: { fontFamily: font.semibold, fontSize: 13, color: color.white, maxWidth: 200 },
  chipCount: { fontFamily: font.regular, fontSize: 12, color: 'rgba(255,255,255,0.7)' },
  swatch: { width: 12, height: 12, borderRadius: 6, borderWidth: 1, borderColor: 'rgba(255,255,255,0.4)' },
  note: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  pressed: { opacity: 0.6 },
});
