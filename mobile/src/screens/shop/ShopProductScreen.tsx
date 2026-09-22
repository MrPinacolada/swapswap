import { Ionicons } from '@expo/vector-icons';
import { useNavigation, useRoute } from '@react-navigation/native';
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
import { favoriteProduct, getShopProduct, productOut, unfavoriteProduct } from '../../api/shop';
import { PhotoDashes } from '../../components/feed/PhotoDashes';
import { Button } from '../../components/ui/Button';
import { EmptyState } from '../../components/ui/EmptyState';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { haptics } from '../../lib/haptics';
import { productBlurhashes, productPhotoCount, productRecyclingKey } from '../../lib/shopCard';
import {
  adMarkLine,
  attrsLine,
  colorsLine,
  descriptionText,
  formatRub,
  orderSkus,
  SHOP_COPY,
  storeInitial,
} from '../../lib/shopScreen';
import type { RootStackParamList } from '../../navigation/types';
import { useShop } from '../../store/shop';
import { useToast } from '../../store/toast';
import { color, font, radius, shadow, space } from '../../theme';
import type { ShopProductDetail, ShopSku } from '../../types/shopApi';

type Nav = NativeStackNavigationProp<RootStackParamList, 'ShopProduct'>;

/** Кнопка «В магазин» (спек §2.3): 56 pt графитом. */
const CTA_H = 56;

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
  const { id, saved: savedParam } = useRoute<RouteProp<RootStackParamList, 'ShopProduct'>>().params;
  const showToast = useToast((s) => s.show);
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const heroH = Math.round(width * 0.92);
  const [product, setProduct] = useState<ShopProductDetail | null>(null);
  const [gone, setGone] = useState(false);
  const [failed, setFailed] = useState(false);
  const [photoIndex, setPhotoIndex] = useState(0);
  const [saved, setSaved] = useState(savedParam === true);
  const [outBusy, setOutBusy] = useState(false);
  const dispatchUnseen = useShop((s) => s.dispatchUnseen);
  const noteOut = useShop((s) => s.noteOut);
  const seq = useRef(0);

  const fetchProduct = useCallback(() => {
    const mine = ++seq.current;
    getShopProduct(id)
      .then((p) => {
        if (mine === seq.current) setProduct(p);
      })
      .catch((e: unknown) => {
        if (mine !== seq.current) return;
        // 404 — товар снят или магазин отключён (факт о товаре); остальное — о связи.
        if (e instanceof ApiClientError && e.status === 404) setGone(true);
        else setFailed(true);
      });
  }, [id]);
  useEffect(fetchProduct, [fetchProduct]);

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
    (next ? favoriteProduct(product.id) : unfavoriteProduct(product.id))
      .then((count) => dispatchUnseen({ type: 'server', count }))
      .catch(() => {
        setSaved(!next);
        showToast('Нет связи. Попробуй ещё раз.');
      });
  }, [product, saved, dispatchUnseen, showToast]);

  /** Уход к магазину: ссылка с subid → внешний браузер. Товар остаётся в сохранённых (кадр 9). */
  const goOut = useCallback(
    (sku: ShopSku | null) => {
      if (!product || outBusy) return;
      setOutBusy(true);
      haptics.commit();
      productOut(product.id, sku?.id ?? null)
        .then(({ url }) => {
          // Security 21.09 (M-2): ссылка приходит из фида магазина; в системный браузер только
          // http(s), никаких tel:/intent:/кастомных схем.
          if (!/^https?:\/\//i.test(url)) throw new Error('bad_scheme');
          return Linking.openURL(url);
        })
        .then(() => {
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
    [product, outBusy, saved, dispatchUnseen, noteOut, nav, showToast],
  );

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
  const dockH = CTA_H + 8 + 12 + insets.bottom + 12;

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
                  <Img
                    uri={uri}
                    style={StyleSheet.absoluteFill}
                    contentPosition="top"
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
                  <View style={styles.sizes}>
                    {orderSkus(product.skus).map((sku) => {
                      const out = sku.stock != null && sku.stock <= 0;
                      return (
                        <Pressable
                          key={sku.id}
                          onPress={() => goOut(sku)}
                          disabled={out || outBusy}
                          style={({ pressed }) => [
                            styles.size,
                            out && styles.sizeOut,
                            pressed && !out && styles.sizePressed,
                          ]}
                          accessibilityRole="link"
                          accessibilityLabel={
                            out ? `${sku.size_label}, нет в наличии` : `Размер ${sku.size_label} у магазина`
                          }
                        >
                          <Text style={[styles.sizeText, out && styles.sizeTextOut]}>{sku.size_label}</Text>
                          {out ? null : <Text style={styles.sizeChevron}>›</Text>}
                        </Pressable>
                      );
                    })}
                  </View>
                </View>
              ) : (
                <Text style={styles.label}>{SHOP_COPY.sizesOnSite}</Text>
              )}

              <Pressable
                onPress={() => nav.navigate('ShopStore', { id: product.store.id })}
                style={({ pressed }) => [styles.store, pressed && styles.storePressed]}
                accessibilityRole="button"
                accessibilityLabel={`Магазин ${product.store.name}`}
                accessibilityHint="Откроет страницу магазина"
              >
                {product.store.logo_url ? (
                  <Img
                    uri={product.store.logo_url}
                    style={styles.storeLogo}
                    recyclingKey={`store-${product.store.id}`}
                  />
                ) : (
                  <View style={[styles.storeLogo, styles.storeLogoEmpty]}>
                    <Text style={styles.storeInitial}>{storeInitial(product.store.name)}</Text>
                  </View>
                )}
                <View style={styles.storeText}>
                  <Text style={styles.storeName} numberOfLines={1}>
                    {product.store.name}
                  </Text>
                  <Text style={styles.storeSub} numberOfLines={1}>
                    {SHOP_COPY.storeSub}
                  </Text>
                </View>
                <Text style={styles.chev}>›</Text>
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
          label={SHOP_COPY.toStore}
          onPress={() => goOut(null)}
          disabled={!product}
          loading={outBusy}
          style={styles.cta}
          accessibilityRole="link"
          accessibilityLabel={
            product?.destination_host ? `В магазин, откроет ${product.destination_host}` : SHOP_COPY.toStore
          }
        />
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
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  hero: { width: '100%', backgroundColor: color.surfaceSunk, overflow: 'hidden' },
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
  sizeText: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  sizeTextOut: { color: color.muted, textDecorationLine: 'line-through' },
  sizeChevron: { fontFamily: font.regular, fontSize: 16, color: color.muted, marginTop: -1 },
  store: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    padding: 12,
    borderRadius: radius.md - 2,
    backgroundColor: color.surfaceSunk,
  },
  storePressed: { opacity: 0.85 },
  storeLogo: { width: 40, height: 40, borderRadius: 10 },
  storeLogoEmpty: { backgroundColor: color.ink, alignItems: 'center', justifyContent: 'center' },
  storeInitial: { fontFamily: font.bold, fontSize: 15, color: color.white },
  storeText: { flex: 1, minWidth: 0 },
  storeName: { fontFamily: font.semibold, fontSize: 15, lineHeight: 18, color: color.ink },
  storeSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 16, color: color.muted },
  chev: { fontFamily: font.regular, fontSize: 22, color: color.muted },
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
