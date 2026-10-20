import { Ionicons } from '@expo/vector-icons';
import { useNavigation, useRoute } from '@react-navigation/native';
import { Image } from 'expo-image';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Clipboard,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import type { NativeScrollEvent, NativeSyntheticEvent } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import {
  addProductToWardrobe,
  favoriteProduct,
  getShopProduct,
  productOut,
  removeProductFromWardrobe,
  unfavoriteProduct,
} from '../../api/shop';
import { swipeQueue } from '../../api/swipeQueue';
import { PhotoDashes } from '../../components/feed/PhotoDashes';
import { TryOnSheet } from '../../components/feed/TryOnSheet';
import type { TryOnSheetHandle } from '../../components/feed/TryOnSheet';
import { ShopTryOnRow } from '../../components/shop/ShopTryOnRow';
import { ShopWardrobeRow } from '../../components/shop/ShopWardrobeRow';
import { Button } from '../../components/ui/Button';
import { EmptyState } from '../../components/ui/EmptyState';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { reportAppMetricaEvent } from '../../lib/appMetrica';
import { OnceLatch, openKey, productOpenProps } from '../../lib/funnelEvents';
import { blurCacheKey } from '../../lib/glassBand';
import { haptics } from '../../lib/haptics';
import { NEW_ACCENT } from '../../lib/newAccent';
import { productBlurhashes, productPhotoCount, productRecyclingKey } from '../../lib/shopCard';
import {
  adMarkLine,
  attrsLine,
  colorsLine,
  descriptionText,
  formatRub,
  orderSkus,
  SHOP_COPY,
  toStoreLabel,
} from '../../lib/shopScreen';
import {
  shopWardrobeAddError,
  shopWardrobeRemoveError,
  shopWardrobeRowState,
} from '../../lib/shopWardrobe';
import { track } from '../../lib/telemetry';
import { WARDROBE_ENABLED } from '../../lib/wardrobe';
import type { RootStackParamList } from '../../navigation/types';
import { useShop } from '../../store/shop';
import { useToast } from '../../store/toast';
import { color, font, radius, shadow, space } from '../../theme';
import type { ShopProductDetail, ShopSku } from '../../types/shopApi';

type Nav = NativeStackNavigationProp<RootStackParamList, 'ShopProduct'>;

/** Кнопка «В магазин» (спек §2.3): 56 pt графитом. */
const CTA_H = 56;
/** «У меня есть похожий» — вторая, контурная кнопка дока (холст `RevealWhere`). */
const SIMILAR_H = 48;

/** `client:product_open` — один раз на маршрут и товар (см. `OnceLatch`). На модуле, а не в ref:
 * переживает и повторный монтаж того же маршрута. */
const productOpens = new OnceLatch();

/**
 * Экран товара (кадр 12): галерея с чёрточками, «‹» и сердце поверх фото, название, цена крупно
 * (только финальная, D-0.25), размеры в наличии как ссылки на размер у магазина, строка магазина
 * (→ экран магазина), «Цвета» у склеенной карточки (D-0.38), «Состав и сезон» из атрибутов и
 * «Описание» у магазинов, которые его отдают, кнопка «В магазин» и под ней одна строка
 * пометки рекламы 8,5 pt (D-0.31). Тап по кнопке или по размеру: `POST /out` → системный
 * браузер одним тапом, без шторки (D-0.22).
 *
 * Уход к магазину сохраняет товар (идемпотентно) и возвращает экран назад: вернувшись из
 * браузера, человек видит ленту на следующей карточке и плашку «осталось в сохранённых» (кадр 9).
 *
 * Сохранён ли товар, ручка карточки не говорит; знание приходит параметром роута `saved` от того,
 * кто открыл экран (из колоды — нет, из избранного — да). По умолчанию «нет».
 */
export function ShopProductScreen() {
  const nav = useNavigation<Nav>();
  const route = useRoute<RouteProp<RootStackParamList, 'ShopProduct'>>();
  const { id, saved: savedParam, from: entry, source } = route.params;
  const routeKey = route.key;
  const showToast = useToast((s) => s.show);
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const [product, setProduct] = useState<ShopProductDetail | null>(null);
  // Галерея почти квадратная, как была (владелец 22.09: контейнер не растить, тело экрана
  // должно оставаться на виду); кадр в ней целиком (`contain`), поля — размытая копия кадра.
  const heroH = Math.round(width * HERO_RATIO);
  // Выбранный размер (владелец 22.09: размеры — выбор, а не ссылки со стрелками). Только для
  // кнопки «В магазин · S»: она откроет страницу этого размера у магазина.
  const [pick, setPick] = useState<ShopSku | null>(null);
  const [gone, setGone] = useState(false);
  const [failed, setFailed] = useState(false);
  const [photoIndex, setPhotoIndex] = useState(0);
  const [saved, setSaved] = useState(savedParam === true);
  const [outBusy, setOutBusy] = useState(false);
  // D-0.47. Источник правды — сервер (`product.in_wardrobe`), но кнопка обязана ответить раньше
  // сетевого круга, поэтому состояние живёт здесь и переинициализируется каждой загрузкой
  // карточки. `null` — карточки ещё нет и сказать про шкаф нечего.
  const [inWardrobe, setInWardrobe] = useState<boolean | null>(null);
  const [wardrobeBusy, setWardrobeBusy] = useState(false);
  const dispatchUnseen = useShop((s) => s.dispatchUnseen);
  const noteOut = useShop((s) => s.noteOut);
  const noteWardrobe = useShop((s) => s.noteWardrobe);
  const seq = useRef(0);

  const fetchProduct = useCallback(() => {
    const mine = ++seq.current;
    getShopProduct(id)
      .then((p) => {
        if (mine !== seq.current) return;
        setProduct(p);
        setInWardrobe(p.in_wardrobe);
      })
      .catch((e: unknown) => {
        if (mine !== seq.current) return;
        // 404 — товар снят или магазин отключён (факт о товаре); остальное — о связи.
        if (e instanceof ApiClientError && e.status === 404) setGone(true);
        else setFailed(true);
      });
  }, [id]);
  useEffect(fetchProduct, [fetchProduct]);

  // Аналитика v2, волна 2: открытие товара с источником — одно на открытие, здесь, а не у
  // каждого, кто ведёт на экран (так ни один путь не забудет его прислать). Возврат «назад» с
  // магазина событие не повторяет; переход на этот же маршрут с другим товаром (пуш поверх
  // открытого товара обновляет параметры, а не кладёт экран заново) — новое открытие.
  // Источника нет — `deeplink`. Ни id товара, ни магазина в props нет: строка несёт человека.
  useEffect(() => {
    if (productOpens.take(openKey(routeKey, id))) {
      track('client:product_open', productOpenProps(source));
    }
  }, [routeKey, id, source]);

  const onScroll = useCallback(
    (e: NativeSyntheticEvent<NativeScrollEvent>) => {
      const idx = Math.round(e.nativeEvent.contentOffset.x / Math.max(width, 1));
      setPhotoIndex((cur) => (cur === idx ? cur : idx));
    },
    [width],
  );

  const toggleSaved = useCallback(() => {
    if (!product) return;
    haptics.tick();
    const next = !saved;
    setSaved(next);
    // L9: решение здесь новее ждущего повтора из колоды — повтор не должен его перевернуть.
    swipeQueue.drop(`shop:${product.id}`);
    (next ? favoriteProduct(product.id) : unfavoriteProduct(product.id))
      .then((count) => dispatchUnseen({ type: 'server', count }))
      .catch(() => {
        setSaved(!next);
        showToast('Нет связи. Попробуй ещё раз.');
      });
  }, [product, saved, dispatchUnseen, showToast]);

  /**
   * D-0.47: товар в гардероб и обратно одним тапом.
   *
   * Оптимистично, как сердце выше: состояние переключается сразу и откатывается на отказе. Обе
   * ручки идемпотентны, так что дабл-тап данным не вредит — но `wardrobeBusy` всё равно держит
   * второй тап, потому что добавление ставит в очередь платную вырезку фона, и гонять её дважды
   * незачем.
   *
   * Про результат не тостим: строка сама меняет слова и глиф, и тост поверх собственного отклика
   * интерфейса был бы вторым сообщением об одном и том же. Тост остаётся только для отказа.
   */
  const toggleWardrobe = useCallback(() => {
    if (!product || wardrobeBusy || inWardrobe == null) return;
    const next = !inWardrobe;
    // `commit`, а не `tick`: это решение, которое приземляется (на сервере заводится вещь), а не
    // детент вроде выбора размера. Снятие — `oops`, грамматика «мы это откатили» (lib/haptics).
    if (next) haptics.commit();
    else haptics.oops();
    setWardrobeBusy(true);
    setInWardrobe(next);
    const productId = product.id;
    (next ? addProductToWardrobe(productId, entry) : removeProductFromWardrobe(productId))
      .then((res) => {
        setInWardrobe(res.in_wardrobe);
        // Колода ленты живёт своим состоянием и на фокус не перечитывается: без этого эха человек
        // вернулся бы из карточки к той же карточке без метки (сохранённые перечитываются сами).
        noteWardrobe(productId, res.in_wardrobe);
      })
      .catch((e: unknown) => {
        setInWardrobe(!next);
        const err = e instanceof ApiClientError ? e : null;
        showToast(next ? shopWardrobeAddError(err) : shopWardrobeRemoveError(err));
      })
      .finally(() => setWardrobeBusy(false));
  }, [product, wardrobeBusy, inWardrobe, entry, noteWardrobe, showToast]);

  /** Уход к магазину: ссылка с subid → внешний браузер. Товар остаётся в сохранённых (кадр 9). */
  const goOut = useCallback(
    (sku: ShopSku | null) => {
      if (!product || outBusy) return;
      setOutBusy(true);
      haptics.commit();
      // `entry` — откуда открыт этот экран: уезжает меткой в событие ухода (05.10).
      productOut(product.id, sku?.id ?? null, entry)
        .then(({ url }) => {
          // Security 21.09 (M-2): ссылка приходит из фида магазина; в системный браузер только
          // http(s), никаких tel:/intent:/кастомных схем.
          if (!/^https?:\/\//i.test(url)) throw new Error('bad_scheme');
          return Linking.openURL(url);
        })
        .then(() => {
          reportAppMetricaEvent('shop_out'); // D-165: продуктовая конверсия Shop для рекламы
          if (!saved) {
            setSaved(true);
            favoriteProduct(product.id)
              .then((count) => dispatchUnseen({ type: 'server', count }))
              .catch(() => undefined);
          }
          noteOut({ id: product.id, title: product.title, photo: product.pictures[0] ?? null });
          // Браузер уже открыт: возвращаем стек к ленте, чтобы после сайта человек оказался на
          // следующей карточке, а не на юр-абзаце (обход, кадр 9).
          if (nav.canGoBack()) nav.goBack();
        })
        .catch(() => showToast(SHOP_COPY.openFailed))
        .finally(() => setOutBusy(false));
    },
    [product, outBusy, saved, entry, dispatchUnseen, noteOut, nav, showToast],
  );

  // Примерка с экрана товара (05.10): та же шторка, что открывает пилюля в колоде.
  const tryOnRef = useRef<TryOnSheetHandle>(null);
  const openTryOn = useCallback(() => {
    if (product) tryOnRef.current?.openProduct(product);
  }, [product]);
  // Ушли в магазин кнопкой под результатом примерки: товар лёг в сохранённые, сердце обязано
  // это показать.
  const onTryOnStoreOut = useCallback(() => setSaved(true), []);

  const copyErid = useCallback(() => {
    if (!product?.erid) return;
    Clipboard.setString(product.erid);
    haptics.tick();
    showToast(SHOP_COPY.eridCopied);
  }, [product, showToast]);

  if (gone) {
    return (
      <Screen title="Товар" onBack={() => nav.goBack()}>
        <EmptyState title={SHOP_COPY.productGone} body={SHOP_COPY.productGoneBody} />
      </Screen>
    );
  }
  if (failed) {
    return (
      <Screen title="Товар" onBack={() => nav.goBack()}>
        <EmptyState
          title="Не получилось загрузить"
          body={SHOP_COPY.loadFailedBody}
          cta={SHOP_COPY.retry}
          onCta={() => {
            setFailed(false);
            fetchProduct();
          }}
        />
      </Screen>
    );
  }

  const photos = product?.pictures ?? [];
  const blurhashes = product ? productBlurhashes(product) : [];
  const photoCount = product ? productPhotoCount(product) : 0;
  const attrs = attrsLine(product?.attrs);
  const colors = colorsLine(product?.attrs);
  const description = descriptionText(product?.description);
  // 7в (`08-wave1-spec.md`, холст `RevealWhere`): из образа рядом с магазином — «У меня есть похожий»:
  // своя похожая вещь вместо покупки ведёт в съёмку своей вещи. Только 2.0 и только из образа.
  const similarOwn = NEW_ACCENT && source === 'look' && WARDROBE_ENABLED;
  const dockH = CTA_H + 8 + 12 + insets.bottom + 12 + (similarOwn ? SIMILAR_H + 8 : 0);

  return (
    <View style={styles.root}>
      <ScrollView
        contentContainerStyle={{ paddingBottom: dockH + space.md }}
        showsVerticalScrollIndicator={false}
      >
        {/* ── Галерея ── */}
        <View style={[styles.hero, { height: heroH }]}>
          {product ? (
            <ScrollView
              horizontal
              pagingEnabled
              showsHorizontalScrollIndicator={false}
              onScroll={onScroll}
              scrollEventThrottle={32}
              style={StyleSheet.absoluteFill}
            >
              {photos.map((uri, i) => (
                <View key={uri} style={{ width, height: heroH }}>
                  {/* Кадр целиком, а поля — размытая копия того же кадра под плёнкой цвета
                      бумаги (владелец 22.09: «делать как все»): студийные кадры 2:3 в почти
                      квадратной галерее раньше резались `cover` по колено. Ключ кэша у
                      размытой копии свой: expo-image кэширует обработанный битмап, и с общим
                      ключом размытие подменяло бы само фото (симулятор 21.09). */}
                  <Image
                    source={{ uri, cacheKey: blurCacheKey(uri, HERO_FILL_BLUR) }}
                    style={StyleSheet.absoluteFill}
                    contentFit="cover"
                    blurRadius={HERO_FILL_BLUR}
                    cachePolicy="memory-disk"
                    transition={180}
                    recyclingKey={`${productRecyclingKey(product.id)}-fill`}
                    accessible={false}
                  />
                  <View style={[StyleSheet.absoluteFill, styles.heroFillScrim]} pointerEvents="none" />
                  <Img
                    uri={uri}
                    style={StyleSheet.absoluteFill}
                    contentFit="contain"
                    blurhash={blurhashes[i] ?? null}
                    recyclingKey={productRecyclingKey(product.id)}
                    priority={i === 0 ? 'high' : 'normal'}
                  />
                </View>
              ))}
            </ScrollView>
          ) : (
            <Skeleton height="100%" rounded={0} />
          )}
          {/* Чёрточки внизу кадра (кадр 12); при одном фото их нет. */}
          <View style={styles.dashesSlot} pointerEvents="none">
            <PhotoDashes count={photoCount} index={photoIndex} />
          </View>
          <View style={[styles.nav, { top: insets.top + 8 }]} pointerEvents="box-none">
            <Pressable
              onPress={() => nav.goBack()}
              style={({ pressed }) => [styles.navBtn, pressed && styles.navPressed]}
              hitSlop={8}
              accessibilityRole="button"
              accessibilityLabel="Назад"
            >
              <Ionicons name="chevron-back" size={20} color={color.ink} />
            </Pressable>
            <Pressable
              onPress={toggleSaved}
              disabled={!product}
              style={({ pressed }) => [styles.navBtn, pressed && styles.navPressed]}
              hitSlop={8}
              accessibilityRole="button"
              accessibilityLabel={saved ? 'Убрать из сохранённых' : 'Сохранить'}
              accessibilityState={{ selected: saved }}
            >
              <Ionicons
                name={saved ? 'heart' : 'heart-outline'}
                size={20}
                color={saved ? color.accentDeep : color.ink}
              />
            </Pressable>
          </View>
        </View>

        {/* ── Тело ── */}
        <View style={styles.body}>
          {product ? (
            <>
              <Text style={styles.name}>{product.title}</Text>
              <Text style={styles.price}>{formatRub(product.price)}</Text>

              {product.has_sizes ? (
                <View style={styles.block}>
                  <Text style={styles.label}>{SHOP_COPY.sizesLabel}</Text>
                  {/* Размеры как в любом магазине: плитки-выбор, без стрелок. Тап отмечает размер,
                      повторный снимает; уходит к магазину только кнопка внизу, и с выбранным
                      размером она открывает страницу этого размера (у Finn Flare — свой URL на
                      каждый размер). Распроданный — пунктир и зачёркнут, не нажимается. */}
                  <View style={styles.sizes}>
                    {orderSkus(product.skus).map((sku) => {
                      const out = sku.stock != null && sku.stock <= 0;
                      const on = pick?.id === sku.id;
                      return (
                        <Pressable
                          key={sku.id}
                          onPress={() => {
                            haptics.tick();
                            setPick((cur) => (cur?.id === sku.id ? null : sku));
                          }}
                          disabled={out}
                          style={({ pressed }) => [
                            styles.size,
                            out && styles.sizeOut,
                            on && styles.sizeOn,
                            pressed && !out && !on && styles.sizePressed,
                          ]}
                          accessibilityRole="button"
                          accessibilityState={{ selected: on, disabled: out }}
                          accessibilityLabel={
                            out ? `${sku.size_label}, нет в наличии` : `Размер ${sku.size_label}`
                          }
                        >
                          <Text style={[styles.sizeText, out && styles.sizeTextOut, on && styles.sizeTextOn]}>
                            {sku.size_label}
                          </Text>
                        </Pressable>
                      );
                    })}
                  </View>
                </View>
              ) : (
                <Text style={styles.label}>{SHOP_COPY.sizesOnSite}</Text>
              )}

              {/* D-0.47. Место выбрано, а не «куда влезло»: сверху экрана идут решения про сам
                  товар (название, цена, размер), ниже начинается справочная часть (магазин,
                  цвета, состав). «В гардероб» — действие над этим товаром, значит стоит в первой
                  группе, последней строкой. Под составом и описанием оно на телефоне уезжало бы
                  за нижнюю кромку, и единственное применение карточки ВНУТРИ приложения никто бы
                  не нашёл. Иерархию это не ломает: главный призыв прибит к доку и виден всегда. */}
              {/* Над «В гардероб»: оба действия про «посмотреть вещь на себе до покупки»,
                  примерка из них короче. Флаг с сервера тот же, по которому пилюля в ленте. */}
              {product.tryon_available ? <ShopTryOnRow onPress={openTryOn} /> : null}
              <ShopWardrobeRow
                state={shopWardrobeRowState({
                  enabled: WARDROBE_ENABLED,
                  status: product.status,
                  inWardrobe: inWardrobe === true,
                  busy: wardrobeBusy,
                })}
                onPress={toggleWardrobe}
              />

              <Pressable
                onPress={() => nav.navigate('ShopStore', { id: product.store.id })}
                style={({ pressed }) => [styles.store, pressed && styles.storePressed]}
                accessibilityRole="button"
                accessibilityLabel={`Магазин ${product.store.name}`}
                accessibilityHint="Откроет страницу магазина"
              >
                {/* Без логотипа и без буквы (владелец 22.09: раз на карточке от логотипа
                    отказались, здесь он тоже не нужен); широкий логотип живёт в шапке экрана
                    магазина. Шеврон иконкой, а не глифом «›»: глиф сидел выше середины строки. */}
                <View style={styles.storeText}>
                  <Text style={styles.storeName} numberOfLines={1}>
                    {product.store.name}
                  </Text>
                  <Text style={styles.storeSub} numberOfLines={1}>
                    {SHOP_COPY.storeSub}
                  </Text>
                </View>
                <Ionicons name="chevron-forward" size={18} color={color.muted} />
              </Pressable>

              {colors ? (
                <View style={styles.block}>
                  <Text style={styles.label}>{SHOP_COPY.colorsLabel}</Text>
                  <Text style={styles.attrs}>{colors}</Text>
                </View>
              ) : null}

              {attrs ? (
                <View style={styles.block}>
                  <Text style={styles.label}>{SHOP_COPY.attrsLabel}</Text>
                  <Text style={styles.attrs}>{attrs}</Text>
                </View>
              ) : null}

              {/* Описание есть у магазинов без параметров (Love Republic): у них это
                  единственный текст под фото, поэтому блок стоит рядом с «Составом». */}
              {description ? (
                <View style={styles.block}>
                  <Text style={styles.label}>{SHOP_COPY.descriptionLabel}</Text>
                  <Text style={styles.attrs}>{description}</Text>
                </View>
              ) : null}
            </>
          ) : (
            <>
              <Skeleton width="80%" height={22} rounded={8} />
              <Skeleton width={120} height={28} rounded={8} />
              <Skeleton width="100%" height={40} rounded={12} />
              <Skeleton width="100%" height={64} rounded={14} />
            </>
          )}
        </View>
      </ScrollView>

      {/* ── Док: «В магазин» + пометка рекламы одной строкой (D-0.31) ── */}
      <View style={[styles.dock, { paddingBottom: insets.bottom + 12 }]}>
        <Button
          label={toStoreLabel(pick?.size_label)}
          onPress={() => goOut(pick)}
          disabled={!product}
          loading={outBusy}
          style={styles.cta}
          accessibilityRole="link"
          accessibilityLabel={
            product?.destination_host
              ? `${toStoreLabel(pick?.size_label)}, откроет ${product.destination_host}`
              : toStoreLabel(pick?.size_label)
          }
        />
        {similarOwn ? (
          <Button
            label="У меня есть похожий"
            icon="camera-outline"
            variant="ghost"
            onPress={() => nav.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } })}
            style={styles.similar}
          />
        ) : null}
        {product ? (
          <Pressable
            onLongPress={copyErid}
            delayLongPress={400}
            accessibilityRole="text"
            accessibilityLabel={adMarkLine(product)}
            accessibilityHint={product.erid ? 'Долгое нажатие скопирует erid' : undefined}
          >
            <Text style={styles.ad} numberOfLines={1}>
              {adMarkLine(product)}
            </Text>
          </Pressable>
        ) : null}
      </View>
      <TryOnSheet ref={tryOnRef} onStoreOut={onTryOnStoreOut} />
    </View>
  );
}

/** Высота галереи в долях ширины: почти квадрат, как в макете (кадр 12). Растить её под
 *  вытянутые кадры нельзя — тело экрана уходит под скролл (владелец 22.09). */
const HERO_RATIO = 0.92;
/** Размытие подложки галереи, pt: кадр узнаётся как цвет и свет, но не как второе фото. */
const HERO_FILL_BLUR = 24;

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  hero: { width: '100%', backgroundColor: color.surfaceSunk, overflow: 'hidden' },
  // Плёнка цвета бумаги над размытой подложкой: поля сливаются с экраном, а резкий кадр над
  // ними выходит вперёд.
  heroFillScrim: { backgroundColor: color.bg, opacity: 0.35 },
  // `PhotoDashes` стоит на `top: 9` внутри своего родителя; слот высотой 21 у нижней кромки
  // ставит их на 12 от низа кадра (как в макете).
  dashesSlot: { position: 'absolute', left: 0, right: 0, bottom: 0, height: 21 },
  nav: {
    position: 'absolute',
    left: 14,
    right: 14,
    flexDirection: 'row',
    justifyContent: 'space-between',
  },
  navBtn: {
    width: 36,
    height: 36,
    borderRadius: 18,
    backgroundColor: 'rgba(255,255,255,0.9)',
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.card,
  },
  navPressed: { opacity: 0.8 },
  body: { paddingHorizontal: space.gutter, paddingTop: 14, gap: 12 },
  name: { fontFamily: font.bold, fontSize: 19, lineHeight: 23, color: color.ink },
  price: { fontFamily: font.display, fontSize: 24, lineHeight: 28, letterSpacing: -0.5, color: color.ink },
  block: { gap: 8 },
  label: { fontFamily: font.medium, fontSize: 13, lineHeight: 16, color: color.muted },
  sizes: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  size: {
    minWidth: 46,
    height: 40,
    paddingHorizontal: 12,
    borderRadius: radius.sm,
    borderWidth: 1.5,
    borderColor: color.line,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 4,
  },
  sizePressed: { backgroundColor: color.surfaceSunk },
  sizeOut: { borderStyle: 'dashed' },
  // Выбранный размер: графит, как кнопка «В магазин», которая его и откроет.
  sizeOn: { backgroundColor: color.btnBg, borderColor: color.btnBg },
  sizeText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  sizeTextOut: { color: color.muted, textDecorationLine: 'line-through' },
  sizeTextOn: { color: color.white },
  store: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 12,
    paddingLeft: 14,
    paddingRight: 10,
    borderRadius: radius.md - 2,
    backgroundColor: color.surfaceSunk,
  },
  storePressed: { opacity: 0.85 },
  storeText: { flex: 1, minWidth: 0 },
  storeName: { fontFamily: font.semibold, fontSize: 15, lineHeight: 18, color: color.ink },
  storeSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 16, color: color.muted },
  attrs: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.ink },
  dock: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingTop: 12,
    paddingHorizontal: space.gutter,
    backgroundColor: color.bg,
  },
  cta: { minHeight: CTA_H, ...shadow.float },
  similar: { marginTop: 8, minHeight: SIMILAR_H },
  // Одна строка 8,5 pt `muted` на 55 %, без переноса (D-0.31): пометка есть, но не спорит с кнопкой.
  ad: {
    marginTop: 8,
    textAlign: 'center',
    fontFamily: font.regular,
    fontSize: 8.5,
    lineHeight: 12,
    color: color.muted,
    opacity: 0.55,
  },
});
