import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
  BottomSheetTextInput,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import {
  deleteWardrobeItem,
  getWardrobeCategories,
  retryWardrobeBgRemoval,
  setWardrobeCustomCategory,
  setWardrobeDisplayMode,
  setWardrobeGroup,
  setWardrobeTitle,
} from '../../api/wardrobe';
import {
  BUCKET_LABEL,
  bucketOf,
  collapseToBucket,
  type WardrobePickerBucket,
} from '../../lib/wardrobe';
import { PUBLICATION_LABEL, wardrobeGiveMode } from '../../lib/wardrobeHome';
import { haptics } from '../../lib/haptics';
import { SHOP_FEED } from '../../lib/shopFeed';
import { SHOP_WARDROBE_COPY, shopProductLine } from '../../lib/shopWardrobe';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog } from '../../store/dialog';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { WardrobeCustomCategory, WardrobeDisplayMode, WardrobeItem } from '../../types/wardrobe';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';
import { Segmented } from './Segmented';
import { WardrobeCategoryPicker } from './WardrobeCategoryPicker';

export interface WardrobeItemHandle {
  open: (item: WardrobeItem) => void;
}

interface Props {
  onChanged: (item: WardrobeItem) => void;
  onDeleted: (id: number) => void;
  /** D-94: полка создана из пикера шторки — экран дописывает её в свой фильтр-бар (ревью:
   * раньше бирка появлялась только после следующего load()). */
  onCategoryCreated?: (cat: WardrobeCustomCategory) => void;
}

/** Item detail (wardrobe.md §5): the «Без фона / Оригинал» toggle (only when a real cutout exists),
 * a 4-bucket re-tag, retry when bg-removal failed, and delete. Every mutation returns the fresh row
 * so the grid stays in sync. */
export const WardrobeItemSheet = forwardRef<WardrobeItemHandle, Props>(function WardrobeItemSheet(
  { onChanged, onDeleted, onCategoryCreated },
  ref,
) {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [item, setItem] = useState<WardrobeItem | null>(null);
  const [busy, setBusy] = useState(false);
  // Правка названия (owner 2026-08-15: haiku не всегда попадает). Инпут неконтролируемый —
  // черновик в ref (ре-рендер на каждый символ не нужен), сохранение читает его на submit/blur.
  const draftTitle = useRef('');
  // D-94: кастомные «полки» юзера — рефетч на каждое открытие (могли создаться в другой точке);
  // фейл тихий, пикер живёт на 4 базовых бакетах и том, что есть.
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [groupOpen, setGroupOpen] = useState(false);

  useImperativeHandle(
    ref,
    () => ({
      open: (next) => {
        setItem(next);
        setBusy(false);
        setGroupOpen(false);
        draftTitle.current = next.title ?? '';
        sheet.current?.present();
        getWardrobeCategories()
          .then(setCustoms)
          .catch(() => undefined);
      },
    }),
    [],
  );

  const dismiss = useCallback(() => sheet.current?.dismiss(), []);
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );

  // Optimistic-then-confirm: swap the local row immediately, roll back on failure.
  const run = useCallback(
    async (optimistic: WardrobeItem, call: () => Promise<WardrobeItem>) => {
      const prev = item;
      setItem(optimistic);
      onChanged(optimistic);
      setBusy(true);
      try {
        const fresh = await call();
        setItem(fresh);
        onChanged(fresh);
      } catch (e) {
        if (prev) {
          setItem(prev);
          onChanged(prev);
        }
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
      } finally {
        setBusy(false);
      }
    },
    [item, onChanged, showToast],
  );

  const onToggleDisplay = useCallback(
    (mode: WardrobeDisplayMode) => {
      if (!item || item.display_mode === mode) return;
      void run({ ...item, display_mode: mode }, () => setWardrobeDisplayMode(item.id, mode));
    },
    [item, run],
  );

  const onPickBucket = useCallback(
    (b: WardrobePickerBucket) => {
      setGroupOpen(false);
      if (!item) return;
      // Тап по «своему» бакету НЕ загрубляет тонкую группу (гейт BA 2026-08-15: OUTERWEAR под
      // «Верх» должен остаться OUTERWEAR — на нём живёт примерка); PATCH всё равно нужен, если
      // снимаем вещь с кастомной полки.
      const fineKept =
        item.group_key != null && collapseToBucket(item.group_key) === b ? item.group_key : b;
      if (item.custom_category_id == null && fineKept === item.group_key) return;
      void run({ ...item, group_key: fineKept, custom_category_id: null }, () =>
        setWardrobeGroup(item.id, fineKept),
      );
    },
    [item, run],
  );

  const onPickCustom = useCallback(
    (id: number) => {
      setGroupOpen(false);
      if (!item || item.custom_category_id === id) return;
      // group_key не трогаем: полка — поверх тонкой группы (D-94).
      void run({ ...item, custom_category_id: id }, () => setWardrobeCustomCategory(item.id, id));
    },
    [item, run],
  );

  const onCreatedCategory = useCallback(
    (cat: WardrobeCustomCategory) => {
      setCustoms((prev) => (prev.some((c) => c.id === cat.id) ? prev : [...prev, cat]));
      onCategoryCreated?.(cat); // бирка в фильтр-баре экрана — сразу, не после рефетча
      onPickCustom(cat.id); // создана в процессе категоризации → сразу кладём вещь на неё
    },
    [onPickCustom, onCategoryCreated],
  );

  /** §3.7: вторая точка входа в образ. До неё единственный путь в конструктор шёл через
   * «Образы» → «+ Собрать образ» → пустой драфт, то есть требовал заранее знать, что фича есть.
   *
   * Текст ПРО ОБРАЗ, а не про примерку, и это не осторожность: цепочка примерки не берёт сумки,
   * аксессуары и одинокую обувь (CHAIN_ORDER в LookComposerScreen), поэтому кнопка «Примерить»
   * на такой вещи привела бы в конструктор, где примерить нечем. «Собрать образ» честна для
   * любой вещи; примерку обещает подпись под кнопкой, а не сама кнопка.
   */
  const onBuildLook = useCallback(() => {
    if (item == null) return;
    track('client:tap', { target: 'look_build_from_item' });
    haptics.commit(); // решение, которое приземляется, а не детент — грамматика lib/haptics
    sheet.current?.dismiss();
    nav.navigate('LookComposer', { prefillItemId: item.id });
  }, [item, nav]);

  /**
   * Мост «не ношу → отдаю» (J2, единственный job гардероба, который двигает главную метрику).
   *
   * Это НЕ однотаповая публикация и не третий вход в отдачу. Диск «Отдать» в баре отвечает на «я
   * решила отдать — как опубликовать»; гардероб отвечает на «что мне вообще отдать», и его ответ —
   * предзаполненный черновик: категорию по-прежнему выбирает человек (price safety-gate), состояние
   * объявляется, модерация как у всех.
   */
  const onGive = useCallback(() => {
    if (item == null) return;
    haptics.commit();
    sheet.current?.dismiss();
    nav.navigate('WardrobeGive', { wardrobeItemId: item.id, source: 'sheet' });
  }, [item, nav]);

  /**
   * D-0.47: открыть карточку товара, из которого снята вещь.
   *
   * Наш экран товара, а не сайт магазина: партнёрская ссылка выдаётся только `POST /shop/…/out` и
   * обязана идти с пометкой рекламы и erid (D-0.31). Отсюда же человек увидит сегодняшние размеры
   * и сможет уйти в магазин одним тапом.
   */
  const openShopProduct = useCallback(() => {
    const productId = item?.shop_product?.id ?? item?.shop_product_id;
    if (productId == null) return;
    haptics.tick();
    sheet.current?.dismiss();
    // `source` — для `client:product_open`, его шлёт сам экран товара (аналитика v2, волна 2).
    nav.navigate('ShopProduct', { id: productId, from: 'wardrobe', source: 'wardrobe' });
  }, [item, nav]);

  /** D-142: увести чинить ОТКЛОНЁННУЮ публикацию. Тот же экран правки, что из «Моих вещей», —
   *  заводить для этого второй маршрут незачем. */
  const onFixPublication = useCallback(() => {
    if (item?.published_item_id == null) return;
    haptics.tick();
    sheet.current?.dismiss();
    nav.navigate('EditItem', { itemId: item.published_item_id });
  }, [item, nav]);

  const onSaveTitle = useCallback(() => {
    if (!item) return;
    const next = draftTitle.current.trim() || null;
    // Без изменений (в т.ч. второй вызов blur-после-submit) — не дёргаем сеть.
    if (next === (item.title ?? null)) return;
    void run({ ...item, title: next }, () => setWardrobeTitle(item.id, next));
  }, [item, run]);

  const onRetry = useCallback(() => {
    if (!item) return;
    void run({ ...item, bg_status: 'PENDING' }, () => retryWardrobeBgRemoval(item.id));
  }, [item, run]);

  const onDelete = useCallback(() => {
    if (!item) return;
    void confirmDialog({
      title: 'Убрать вещь из гардероба?',
      body: 'Фото будет удалено. Это не отменить.',
      confirmLabel: 'Убрать',
    }).then((yes) => {
      if (yes) {
          const id = item.id;
          setBusy(true);
          deleteWardrobeItem(id)
            .then(() => {
              onDeleted(id);
              dismiss();
            })
            .catch((e: unknown) =>
              showToast(e instanceof ApiClientError ? e.message : 'Не получилось убрать.'),
            )
            .finally(() => setBusy(false));
      }
    });
  }, [item, onDeleted, dismiss, showToast]);

  const showingCutout =
    item != null && item.has_cutout && item.display_mode === 'AUTO' && item.bg_status === 'DONE';
  // Что стоит на месте моста в ленту (порядок веток — в `wardrobeGiveMode`, под тестом).
  const giveMode = item != null ? wardrobeGiveMode(item) : 'give';
  const shopProduct = giveMode === 'shop' ? (item?.shop_product ?? null) : null;
  /**
   * D-0.47: подпись под ссылкой в магазин — сегодняшние магазин и цена.
   *
   * Ссылки нет, когда вести некуда: карточка уехала из каталога (`shop_product` пуст), товар
   * распродан или ленты магазинов в этой сборке нет вовсе. Последнее — не перестраховка: экраны
   * Shop монтируются только под `SHOP_FEED` (`RootNavigator`), и `navigate('ShopProduct')` без
   * флага уронил бы навигацию. Вещь в шкафу при этом живёт дольше флага.
   */
  const shopLink =
    SHOP_FEED && shopProduct != null && shopProduct.available
      ? shopProductLine(shopProduct)
      : null;
  // «Нет в продаже» говорим ТОЛЬКО про распроданное. Выключенный `SHOP_FEED` про продажу ничего не
  // сообщает — там просто некуда вести, и врать за магазин мы не станем: остаётся одно объяснение.
  const shopGoneLine =
    shopProduct != null && !shopProduct.available
      ? `${shopProduct.store_name}. ${SHOP_WARDROBE_COPY.sheetGone}`
      : null;
  // Видимая категория вещи = кастомная полка ?? бакет группы (D-94, приоритет полки).
  const categoryName =
    item != null
      ? (customs.find((c) => c.id === item.custom_category_id)?.name ??
        BUCKET_LABEL[bucketOf(item)])
      : '';
  const pickerBucket =
    item != null
      ? (() => {
          const b = collapseToBucket(item.group_key);
          return b != null && b !== 'OTHER' ? b : null;
        })()
      : null;

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={['82%']}
      enableDynamicSizing={false}
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + space.lg }]}
        showsVerticalScrollIndicator={false}
      >
        {item == null ? null : (
          <>
            <View style={styles.hero}>
              <Img
                uri={item.photo}
                style={StyleSheet.absoluteFill}
                // Only the cutout floats (contain); «Оригинал» fills the hero like the tile (cover).
                contentFit={showingCutout ? 'contain' : 'cover'}
                recyclingKey={`sheet-${item.id}-${item.photo}`}
              />
            </View>

            {/* Это НЕ кнопка формы, а вход во вторую фичу — и обе забракованные попытки
                провалились именно потому, что его верстали кнопкой (owner 2026-08-19: сначала
                «каша», потом «ещё хуже»). Первая разрезала блок правки пополам, вторая встречала
                человека чёрной плитой и зажимала форму двумя полноширинными кнопками с обоих
                концов — при том что шторку открывают ПОСМОТРЕТЬ вещь.
                Здесь строка-действие с шевроном, клон `looksRow` из WardrobeScreen: тот же
                смысловой класс («видимый, но не доминирующий вход»), уже принятый владельцем.
                Ведущей иконки нет сознательно — по тому же разбору, что и там: строка одна,
                сканировать не с чем, а плашка с шевроном и так говорит «нажимается и ведёт».
                Подпись не декоративная: кнопка называется «собрать», а не «примерить», потому что
                цепочка примерки не берёт сумки, аксессуары и одинокую обувь — примерку обещает
                именно она, поэтому уезжает и в accessibilityLabel. */}
            <Pressable
              onPress={onBuildLook}
              disabled={busy}
              style={({ pressed }) => [styles.buildRow, pressed ? styles.buildRowPressed : null]}
              accessibilityRole="button"
              accessibilityLabel="Собрать образ с этой вещью. Потом примеришь его на своём фото"
            >
              <View style={styles.buildInfo}>
                <Text style={styles.buildTitle} numberOfLines={1}>
                  Собрать образ с этой вещью
                </Text>
                <Text style={styles.buildSub}>Потом примеришь его на своём фото</Text>
              </View>
              <Ionicons name="chevron-forward" size={20} color={color.muted} />
            </Pressable>

            {/* Мост в ленту. Взаимоисключающие ветки, и разница между ними принципиальна: своя
                вещь без публикации — предложение; своя с живой публикацией — СТАТУС без действия
                (второй публикации одной вещи не бывает, FR-3, бэк отвечает 409, и звать в форму
                значило бы потратить минуту человека на заведомый отказ); чужая и товар магазина —
                прямое объяснение, почему отдать нельзя.

                Какая ветка чья, решает `wardrobeGiveMode` (под тестом): порядок здесь — правило, а
                не стилистика, и цепочкой тернарников в разметке его нельзя было проверить ничем,
                кроме глаз.

                Строка, а не кнопка, и это тот же разбор, что у «Собрать образ» выше: шторку
                открывают ПОСМОТРЕТЬ вещь, и два полноширинных призыва с обоих концов формы
                владелец уже забраковал (2026-08-19). Зелёный тут — не украшение: в приложении он
                значит ровно «отдаю» (DESIGN.md, диск в баре, `variant="give"`), и другого цвета у
                этого действия быть не может. */}
            {giveMode === 'shop' ? (
              /* D-0.47 (владелец 22.09). «Отдать даром» здесь НЕ показывается вовсе, а не
                 показывается и отказывает: вещи у человека физически нет, бэк отвечает 422
                 `wardrobe_item_from_shop`, и звать заполнять карточку ради отказа значит потратить
                 минуту на заведомо мёртвый путь (тот же разбор, что у живой публикации выше).

                 На месте действия — ссылка на карточку товара и объяснение. Ссылка ведёт на НАШ
                 экран товара, а не на сайт магазина: партнёрский переход обязан идти вместе с
                 пометкой рекламы и erid (D-0.31), а они живут там. Цена и наличие приезжают в
                 `shop_product` живыми — снимок в шкафу застыл на дне добавления, и вести за
                 товаром по вчерашней цене мы не вправе. */
              <>
                {shopLink != null ? (
                  <Pressable
                    onPress={openShopProduct}
                    disabled={busy}
                    style={({ pressed }) => [
                      styles.buildRow,
                      pressed ? styles.buildRowPressed : null,
                    ]}
                    accessibilityRole="button"
                    accessibilityLabel={`${SHOP_WARDROBE_COPY.sheetLinkTitle}. ${shopLink}`}
                  >
                    <View style={styles.buildInfo}>
                      <Text style={styles.buildTitle} numberOfLines={1}>
                        {SHOP_WARDROBE_COPY.sheetLinkTitle}
                      </Text>
                      <Text style={styles.buildSub} numberOfLines={1}>
                        {shopLink}
                      </Text>
                    </View>
                    <Ionicons name="chevron-forward" size={20} color={color.muted} />
                  </Pressable>
                ) : shopGoneLine != null ? (
                  /* Товар распродан или магазин выключен: ведём человека туда, где купить
                     нечего, только зря. Факт называем, строку оставляем неподвижной. */
                  <View style={styles.publishedRow}>
                    <Ionicons name="lock-closed-outline" size={18} color={color.muted} />
                    <Text style={styles.unavailableText} numberOfLines={1}>
                      {shopGoneLine}
                    </Text>
                  </View>
                ) : null}
                <Text style={styles.foreignNote}>{SHOP_WARDROBE_COPY.sheetNote}</Text>
              </>
            ) : giveMode === 'foreign' ? (
              <Text style={styles.foreignNote}>
                Эта вещь чужая, из твоего избранного. Отдавать можно только свои вещи.
              </Text>
            ) : giveMode === 'unavailable' ? (
              /* D-142 (владелец 2026-09-09): вещи фактически нет — отдана, забронирована,
                 попросили. Предлагать «Отдать даром» здесь значит звать человека заполнять
                 карточку ради отказа: сервер такую публикацию не примет, а на отданной вещи это
                 ещё и прямая неправда — шторка сама пишет, что вещь ушла.
                 Состояние снимается само: отменили сделку — строка пропадёт. */
              <View style={styles.publishedRow}>
                <Ionicons name="lock-closed-outline" size={18} color={color.muted} />
                <Text style={styles.unavailableText}>
                  {item.given_away
                    ? 'Эту вещь ты отдала'
                    : (PUBLICATION_LABEL[item.item_status ?? ''] ?? 'Сейчас недоступна')}
                </Text>
              </View>
            ) : giveMode === 'fix' ? (
              /* D-142: у отклонённой публикации ещё есть попытки — ведём чинить ЕЁ, а не заводить
                 вторую карточку на тот же предмет (так и предписывал FR-4). «Отдать даром» ниже
                 останется, когда попытки кончатся: тогда сервер закроет прошлую сам. */
              <Pressable
                onPress={onFixPublication}
                disabled={busy}
                style={({ pressed }) => [styles.giveRow, pressed ? styles.giveRowPressed : null]}
                accessibilityRole="button"
                accessibilityLabel="Не прошла проверку. Исправить карточку"
              >
                <View style={[styles.giveGlyph, styles.fixGlyph]}>
                  <Ionicons name="alert" size={18} color={color.white} />
                </View>
                <View style={styles.buildInfo}>
                  <Text style={styles.giveTitle} numberOfLines={1}>
                    Не прошла проверку
                  </Text>
                  <Text style={styles.buildSub}>Исправить карточку и отправить снова</Text>
                </View>
                <Ionicons name="chevron-forward" size={20} color={color.giveDeep} />
              </Pressable>
            ) : giveMode === 'published' ? (
              <View style={styles.publishedRow}>
                <Ionicons name="checkmark-circle-outline" size={18} color={color.giveDeep} />
                <Text style={styles.publishedText}>
                  {/* D-142: «В ленте» больше не значит «в любом живом статусе». Забронированную
                      под чужую сделку вещь так и подписывали, и после снятия таймаута (D-141) это
                      состояние стало вечным — человек читал «в ленте» про вещь, которой в ленте
                      нет уже неделю. */}
                  {PUBLICATION_LABEL[item.item_status ?? ''] ?? 'В ленте'}
                </Text>
              </View>
            ) : (
              <Pressable
                onPress={onGive}
                disabled={busy}
                style={({ pressed }) => [styles.giveRow, pressed ? styles.giveRowPressed : null]}
                accessibilityRole="button"
                accessibilityLabel="Отдать даром. Заполним карточку — и вещь появится в ленте"
              >
                {/* Знак — тот же плюс, что несёт диск «Отдать» в баре (гейт UX: крестик и любой
                    «минус»-глиф читались бы как «выбросить», а вещь идёт человеку). */}
                <View style={styles.giveGlyph}>
                  <Ionicons name="add" size={18} color={color.white} />
                </View>
                <View style={styles.buildInfo}>
                  <Text style={styles.giveTitle} numberOfLines={1}>
                    Отдать даром
                  </Text>
                  <Text style={styles.buildSub}>Заполним карточку — и вещь появится в ленте</Text>
                </View>
                <Ionicons name="chevron-forward" size={20} color={color.giveDeep} />
              </Pressable>
            )}

            {/* Граница «действие / правка», а не декор: ниже начинаются инструменты. */}
            <View style={styles.divider} />

            {/* Название — обычный инпут, как на аплоаде (owner 2026-08-15: «в других местах это
                просто инпут»); haiku не всегда попадает, правится тут. key={item.id}: инпут
                неконтролируемый, без ремаунта показывал бы название прошлой вещи. */}
            <Text style={styles.label}>Название</Text>
            <View style={styles.inputBox}>
              <BottomSheetTextInput
                key={item.id}
                defaultValue={item.title ?? ''}
                onChangeText={(t) => {
                  draftTitle.current = t;
                }}
                onSubmitEditing={onSaveTitle}
                onBlur={onSaveTitle}
                placeholder="Например: горчичное платье"
                placeholderTextColor={color.muted}
                maxLength={60}
                returnKeyType="done"
                style={styles.inputText}
                accessibilityLabel="Название вещи"
              />
            </View>

            {item.given_away ? (
              <Text style={styles.goneNote}>
                Эту вещь ты отдала — она осталась в гардеробе как референс для образов.
              </Text>
            ) : null}

            {/* Лейбл был только у «Название» и «Шкаф» — переключатель стоял безымянным. Один
                лейбл на обе ветки (тумблер и «не вышло»): поле вещи одно и то же. */}
            {item.has_cutout || item.bg_status === 'FAILED' ? (
              <Text style={styles.label}>Фон</Text>
            ) : null}
            {item.has_cutout ? (
              <Segmented<WardrobeDisplayMode>
                options={[
                  { value: 'AUTO', label: 'Без фона' },
                  { value: 'ORIGINAL', label: 'Оригинал' },
                ]}
                value={item.display_mode}
                onChange={onToggleDisplay}
              />
            ) : item.bg_status === 'FAILED' ? (
              <View style={styles.failRow}>
                <Text style={styles.failText}>Фон убрать не вышло — показываем оригинал.</Text>
                <Pressable onPress={onRetry} hitSlop={6} disabled={busy} accessibilityRole="button">
                  <Text style={styles.retry}>Попробовать ещё раз</Text>
                </Pressable>
              </View>
            ) : null}

            {/* Селект-строка как у категории на аплоаде (owner 2026-08-15) — открывает
                полноэкранный список групп. */}
            <Text style={styles.label}>Шкаф</Text>
            <Pressable
              style={styles.catField}
              onPress={() => setGroupOpen(true)}
              disabled={busy}
              accessibilityRole="button"
              accessibilityLabel="Выбрать шкаф"
            >
              <Text style={styles.catFieldText} numberOfLines={1}>
                {categoryName}
              </Text>
              <Ionicons name="chevron-forward" size={20} color={color.muted} />
            </Pressable>

            <View style={styles.actions}>
              <Button label="Убрать из гардероба" variant="ghost" onPress={onDelete} disabled={busy} />
            </View>
          </>
        )}
      </BottomSheetScrollView>
      <WardrobeCategoryPicker
        visible={groupOpen}
        customs={customs}
        selectedBucket={pickerBucket}
        selectedCustomId={item?.custom_category_id ?? null}
        onSelectBucket={onPickBucket}
        onSelectCustom={onPickCustom}
        onCreated={onCreatedCategory}
        onClose={() => setGroupOpen(false)}
      />
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 14 },
  hero: {
    width: '100%',
    aspectRatio: 1,
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  // Коробка на ОБЁРТКЕ, голый инпут внутри — тот же приём, что у аплоада/поиска категорий:
  // iOS кладёт плейсхолдер по метрикам кастомного шрифта и с падингами на инпуте срезает его.
  inputBox: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
  },
  inputText: {
    padding: 0,
    fontSize: 16,
    lineHeight: 20,
    fontFamily: font.regular,
    letterSpacing: 0,
    color: color.ink,
  },
  goneNote: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  failRow: { gap: 4 },
  failText: { fontFamily: font.regular, fontSize: 14, color: color.muted },
  retry: { fontFamily: font.semibold, fontSize: 15, color: color.primaryDeep },
  label: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  // Зеркало catField с аплоада — селект-строка «значение + шеврон».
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
  // Клон `looksRow` (WardrobeScreen): граница + заливка вместо тени — плитки этого экрана стоят
  // на голой бумаге, и левитирующий объект здесь был бы единственным.
  buildRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 56,
    paddingVertical: 12,
    paddingHorizontal: 16,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: color.line,
  },
  buildRowPressed: { backgroundColor: color.surfaceSunk },
  buildInfo: { flex: 1 },
  buildTitle: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  buildSub: { fontFamily: font.regular, fontSize: 13, color: color.muted, marginTop: 2 },
  // Мост в ленту — та же строка-действие, что `buildRow`, но в зелёной семье: тонкий кант
  // giveDeep + giveTint-заливка. Заливкой give она стала бы второй «главной кнопкой» шторки и
  // перебила бы «Собрать образ», а это НЕ иерархия экрана: гардероб про образы, отдача — второй
  // выход из него.
  giveRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 56,
    paddingVertical: 12,
    paddingHorizontal: 16,
    backgroundColor: color.giveTint,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: color.giveDeep,
  },
  giveRowPressed: { opacity: 0.72 },
  giveGlyph: {
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: color.give,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Отказ модерации — не «отдаю»: зелёный тут значил бы, что действие ведёт вещь к человеку, а
  // оно ведёт человека чинить карточку. Роза — тот же цвет, что у всех «требуется твоё внимание».
  fixGlyph: { backgroundColor: color.primaryDeep },
  giveTitle: { fontFamily: font.semibold, fontSize: 16, color: color.giveDeep },
  // Живая публикация: факт, а не действие — потому и без нажимаемости, канта и шеврона.
  publishedRow: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 24 },
  unavailableText: { fontFamily: font.medium, fontSize: 14, color: color.muted, flexShrink: 1 },
  publishedText: { fontFamily: font.medium, fontSize: 15, color: color.giveDeep },
  foreignNote: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  divider: { height: 1, backgroundColor: color.line },
  // 16 вместо 4: удаление обязано сесть в свою зону, а не читаться продолжением списка полей.
  actions: { marginTop: space.md },
});
