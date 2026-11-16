/**
 * Вещь из магазина 2.0 (`ShopItemCard`, `ShopItemDrop`, `ShopItemInWardrobe`, `ShopItemSold`;
 * `11-wave2-spec.md` 3.3). Тот же маршрут `ShopProduct`, что у 1.x, под `NEW_ACCENT` — все входы
 * (Шкаф «Из магазинов», «где взять» в образе, слот «Сегодня», «Не хватает», лента) ведут сюда.
 *
 * Шапка «‹» и сердце; фото карточкой с чёрточками; бренд капсом, название, цена крупно (и «на 500 ₽
 * дешевле, чем при сохранении», если подешевело); «✓ Твой размер M есть» и «Похожие ›»; кнопки
 * «В магазин ↗» → шторка перехода с erid и «В шкаф» (ставит и сердце) → «✓ В Шкафу» и «В образах ·
 * N». Раскупили — фото приглушено, «Нет в наличии», одна кнопка «Похожие в магазинах». Строки
 * магазина и «Состава и сезона» нет (владелец 20.10).
 */
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
  type NativeScrollEvent,
  type NativeSyntheticEvent,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { addProductToWardrobe, favoriteProduct, getShopProduct, unfavoriteProduct } from '../../api/shop';
import { swipeQueue } from '../../api/swipeQueue';
import { getLooksPage } from '../../api/wardrobe';
import { ShopGoSheet, type ShopGoHandle } from '../../components/shop/ShopGoSheet';
import { NitAvatar } from '../../components/stylist/StylistParts';
import { Button } from '../../components/ui/Button';
import { EmptyState } from '../../components/ui/EmptyState';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { LookStage } from '../../components/wardrobe/LookStage';
import { OnceLatch, openKey, productOpenProps } from '../../lib/funnelEvents';
import { haptics } from '../../lib/haptics';
import { priceLabel } from '../../lib/shopCard';
import { formatRub, SHOP_COPY } from '../../lib/shopScreen';
import { openPaywall } from '../../lib/paywall';
import { shopWardrobeAddError } from '../../lib/shopWardrobe';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useShop } from '../../store/shop';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { ShopOutEntry, ShopProductDetail } from '../../types/shopApi';
import type { Look } from '../../types/wardrobe';

type Nav = NativeStackNavigationProp<RootStackParamList, 'ShopProduct'>;

const productOpens = new OnceLatch();
const LOOK_W = 96;
const LOOK_H = 128;

/** Вход экрана → поверхность ухода в магазин (`shop_out_clicks.surface`, 5.1 п. 8). */
function outEntry(source: string | undefined): ShopOutEntry {
  switch (source) {
    case 'wardrobe':
      return 'wardrobe_shop';
    case 'look':
      return 'look_card';
    case 'search':
    case 'feed':
      return 'feed2';
    default:
      return 'feed2';
  }
}

export function ShopProduct2Screen() {
  const nav = useNavigation<Nav>();
  const route = useRoute<RouteProp<RootStackParamList, 'ShopProduct'>>();
  const { id, saved: savedParam, from: entry, source, outEntry: outEntryParam } = route.params;
  const insets = useSafeAreaInsets();
  const { width: winW, height: winH } = useWindowDimensions();
  const showToast = useToast((s) => s.show);
  const dispatchUnseen = useShop((s) => s.dispatchUnseen);
  const noteWardrobe = useShop((s) => s.noteWardrobe);
  const goRef = useRef<ShopGoHandle>(null);
  const [product, setProduct] = useState<ShopProductDetail | null>(null);
  const [gone, setGone] = useState(false);
  const [failed, setFailed] = useState(false);
  const [saved, setSaved] = useState(savedParam === true);
  const [inWardrobe, setInWardrobe] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [looks, setLooks] = useState<Look[]>([]);
  const [photo, setPhoto] = useState(0);

  const load = useCallback(() => {
    getShopProduct(id)
      .then((p) => {
        setProduct(p);
        setInWardrobe(p.in_wardrobe);
        // Вход без параметра (строка «Сегодня», «Похожие», диплинк): сердце — по серверу.
        if (savedParam == null) setSaved(p.saved);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiClientError && e.status === 404) setGone(true);
        else setFailed(true);
      });
  }, [id, savedParam]);
  useEffect(load, [load]);
  // «В образах · N»: образы полки с вещью этого товара (полка до 100 — одним запросом).
  useFocusEffect(
    useCallback(() => {
      getLooksPage()
        .then((all) => setLooks(all.filter((l) => l.items.some((li) => li.item.shop_product_id === id))))
        .catch(() => undefined);
    }, [id]),
  );
  useEffect(() => {
    if (productOpens.take(openKey(route.key, id))) track('client:product_open', productOpenProps(source));
  }, [route.key, id, source]);

  const toggleSaved = useCallback(() => {
    if (!product) return;
    haptics.tick();
    const next = !saved;
    setSaved(next);
    swipeQueue.drop(`shop:${product.id}`);
    (next ? favoriteProduct(product.id) : unfavoriteProduct(product.id))
      .then((count) => dispatchUnseen({ type: 'server', count }))
      .catch(() => {
        setSaved(!next);
        showToast('Нет связи. Попробуй ещё раз.');
      });
  }, [product, saved, dispatchUnseen, showToast]);

  // Ушла в магазин — вещь сохраняется на сервере, как в 1.x (`ShopProductScreen`): иначе сердце
  // залито только на экране, вещи нет в «Из магазинов» и пушей о цене (tester 20.10).
  const onOut = useCallback(
    (id: number) => {
      if (saved) return;
      setSaved(true);
      favoriteProduct(id)
        .then((count) => dispatchUnseen({ type: 'server', count }))
        .catch(() => setSaved(false));
    },
    [saved, dispatchUnseen],
  );

  /** «В шкаф» = «эта вещь у меня есть» (владелец 26.10): вещь уходит в «Мои», сердце сервер снимает —
   *  пуш «подешевело» про купленную вещь не нужен. */
  const addToWardrobe = useCallback(() => {
    if (!product || busy || inWardrobe) return;
    haptics.commit();
    setBusy(true);
    setInWardrobe(true);
    addProductToWardrobe(product.id, entry ?? 'wardrobe', undefined, true)
      .then((res) => {
        setInWardrobe(res.in_wardrobe);
        noteWardrobe(product.id, res.in_wardrobe);
        if (saved) setSaved(false);
      })
      .catch((e: unknown) => {
        setInWardrobe(false);
        if (e instanceof ApiClientError && e.code === 'wardrobe_limit') {
          void openPaywall(nav, { trigger: 'wardrobe' });
          return;
        }
        showToast(shopWardrobeAddError(e instanceof ApiClientError ? e : null));
      })
      .finally(() => setBusy(false));
  }, [product, busy, inWardrobe, entry, saved, noteWardrobe, showToast, nav]);

  const openSimilar = useCallback(() => {
    if (!product) return;
    haptics.tick();
    nav.navigate('Tabs', {
      screen: 'Shops',
      params: {
        similar: {
          productId: product.id,
          title: product.title,
          photo: product.pictures[0],
          seq: Date.now(),
        },
      },
    });
  }, [product, nav]);

  const onScroll = useCallback(
    (e: NativeSyntheticEvent<NativeScrollEvent>) => {
      const w = winW - 48;
      const idx = Math.round(e.nativeEvent.contentOffset.x / Math.max(w, 1));
      setPhoto((cur) => (cur === idx ? cur : idx));
    },
    [winW],
  );

  if (gone || failed) {
    return (
      <Screen title="Товар" onBack={() => nav.goBack()}>
        <EmptyState
          title={gone ? SHOP_COPY.productGone : 'Не получилось загрузить'}
          body={gone ? SHOP_COPY.productGoneBody : SHOP_COPY.loadFailedBody}
          cta={gone ? undefined : SHOP_COPY.retry}
          onCta={
            gone
              ? undefined
              : () => {
                  setFailed(false);
                  load();
                }
          }
        />
      </Screen>
    );
  }

  const sold = product != null && product.status !== 'ACTIVE';
  const photoW = winW - 48;
  // Д3 (SPEC-0-1, шаг 3): фото ниже на 36 точек — под строку «С чем носить ›».
  const photoH = Math.round(winH * (420 / 844));
  const pictures = product?.pictures ?? [];
  // «На сколько подешевело с сохранения» знает «Из магазинов» (`price_drop`), ручка товара — нет.
  const drop = route.params.drop ?? null;

  return (
    <View style={[styles.screen, { paddingTop: insets.top + 4 }]}>
      <View style={styles.head}>
        <Pressable onPress={() => nav.goBack()} accessibilityRole="button" accessibilityLabel="Назад" style={styles.icon}>
          <Ionicons name="chevron-back" size={24} color={color.ink} />
        </Pressable>
        <Pressable
          onPress={toggleSaved}
          accessibilityRole="button"
          accessibilityState={{ selected: saved }}
          accessibilityLabel={saved ? 'В сохранённом: убрать' : 'Сохранить'}
          style={styles.icon}
        >
          <Ionicons name={saved ? 'heart' : 'heart-outline'} size={24} color={saved ? color.accentDeep : color.ink} />
        </Pressable>
      </View>
      <ScrollView contentContainerStyle={{ paddingHorizontal: 24, paddingBottom: insets.bottom + 34 }}>
        <View style={[styles.photo, { height: photoH }, sold && styles.soldPhoto]}>
          <ScrollView horizontal pagingEnabled showsHorizontalScrollIndicator={false} onScroll={onScroll} scrollEventThrottle={32}>
            {pictures.map((uri, i) => (
              <View key={`${uri}-${i}`} style={{ width: photoW, height: photoH }}>
                <Img uri={uri} style={styles.fill} contentFit="cover" contentPosition="top" />
              </View>
            ))}
          </ScrollView>
          {pictures.length > 1 ? (
            <View style={styles.dashes} accessibilityLabel={`Фото ${photo + 1} из ${pictures.length}`}>
              {pictures.map((uri, i) => (
                <View key={`${uri}-d${i}`} style={[styles.dash, i === photo && styles.dashOn]} />
              ))}
            </View>
          ) : null}
        </View>
        {product ? (
          <>
            <Text style={styles.brand}>{product.store.name.toUpperCase()}</Text>
            <Text style={styles.title}>{product.title}</Text>
            {sold ? (
              <Text style={styles.soldText}>Нет в наличии</Text>
            ) : (
              <Text style={styles.price}>{priceLabel(product)}</Text>
            )}
            {!sold && drop ? <Text style={styles.drop}>{dropLine(drop)}</Text> : null}
            {!sold && product.my_size ? (
              <View style={styles.sizeRow}>
                <View style={styles.sizeLeft}>
                  <Ionicons name="checkmark" size={18} color={color.ink} />
                  <Text style={styles.size}>{`Твой размер ${product.my_size.label} есть`}</Text>
                </View>
              </View>
            ) : null}
            {sold ? null : (
              <View style={styles.askRow}>
                <Pressable
                  onPress={() =>
                    nav.navigate('Stylist', {
                      entry: 'product',
                      context: { kind: 'product', id: product.id, label: 'Вещь из магазина' },
                      ask: { chip: { id: 'ask_item_pair', label: 'С чем носить' } },
                    })
                  }
                  accessibilityRole="button"
                  accessibilityLabel="Спросить Нить, с чем носить"
                  style={({ pressed }) => [styles.askLink, pressed && styles.pressed]}
                >
                  <NitAvatar size={28} />
                  <Text style={styles.askText}>С чем носить ›</Text>
                </Pressable>
                <Pressable onPress={openSimilar} accessibilityRole="link" style={styles.similarLink}>
                  <Text style={styles.similarText}>Похожие ›</Text>
                </Pressable>
              </View>
            )}
            {sold ? (
              <Button label="Похожие в магазинах" onPress={openSimilar} style={styles.soldBtn} />
            ) : (
              <View style={styles.ctas}>
                <Pressable
                  onPress={() =>
                    goRef.current?.open({ card: product, detail: product, entry: outEntryParam ?? outEntry(source) })
                  }
                  accessibilityRole="button"
                  style={({ pressed }) => [styles.go, pressed && styles.pressed]}
                >
                  <Text style={styles.goText}>В магазин</Text>
                  <Ionicons name="arrow-up-outline" size={18} color={color.white} style={styles.arrow} />
                </Pressable>
                <Pressable
                  onPress={addToWardrobe}
                  disabled={busy || inWardrobe === true}
                  accessibilityRole="button"
                  accessibilityState={{ selected: inWardrobe === true }}
                  style={({ pressed }) => [styles.toWardrobe, inWardrobe && styles.toWardrobeOn, pressed && styles.pressed]}
                >
                  <Ionicons
                    name={inWardrobe ? 'checkmark' : 'shirt-outline'}
                    size={18}
                    color={color.ink}
                  />
                  <Text style={styles.toWardrobeText}>{inWardrobe ? 'В Шкафу' : 'В шкаф'}</Text>
                </Pressable>
              </View>
            )}
            {source === 'look' ? (
              <Button
                label="У меня есть похожий"
                variant="ghost"
                icon="camera-outline"
                onPress={() => nav.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } })}
                style={styles.similarOwn}
              />
            ) : null}
            {inWardrobe && looks.length > 0 ? (
              <View style={styles.inLooks}>
                <Text style={styles.inLooksHead}>{`В образах · ${looks.length}`}</Text>
                <View style={styles.looksRow}>
                  {looks.slice(0, 3).map((l) => (
                    <Pressable
                      key={l.id}
                      onPress={() => nav.navigate('LookCard2', { lookId: l.id })}
                      accessibilityRole="button"
                      accessibilityLabel={l.title ?? 'Образ'}
                      style={[styles.look, l.tryon_result_url ? styles.lookDark : styles.lookFlat]}
                    >
                      {l.tryon_result_url ? (
                        <Img uri={l.tryon_result_url} style={styles.fill} contentFit="cover" contentPosition="top" />
                      ) : (
                        <View style={styles.lookStage} pointerEvents="none">
                          <LookStage items={l.items} compact width={LOOK_W - 8} mannequin={false} />
                        </View>
                      )}
                    </Pressable>
                  ))}
                  <Pressable
                    onPress={() => nav.navigate('LookComposer', {})}
                    accessibilityRole="button"
                    style={[styles.look, styles.lookAdd]}
                  >
                    <View style={styles.lookAddPlus}>
                      <Ionicons name="add" size={20} color={color.white} />
                    </View>
                    <Text style={styles.lookAddText}>{'Собрать\nещё'}</Text>
                  </Pressable>
                </View>
              </View>
            ) : null}
          </>
        ) : null}
      </ScrollView>
      <ShopGoSheet ref={goRef} onOut={onOut} />
    </View>
  );
}

/** «на 500 ₽ дешевле, чем при сохранении» (холст `ShopItemDrop`). */
export function dropLine(drop: number): string {
  return `на ${formatRub(drop)} дешевле, чем при сохранении`;
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: color.bg },
  pressed: { opacity: 0.8 },
  fill: { width: '100%', height: '100%' },
  head: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: 12, marginTop: 4 },
  icon: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  photo: { marginTop: 4, borderRadius: 20, overflow: 'hidden', backgroundColor: color.surface },
  soldPhoto: { opacity: 0.5 },
  dashes: { position: 'absolute', left: 0, right: 0, bottom: 12, flexDirection: 'row', justifyContent: 'center', gap: 5 },
  dash: { width: 16, height: 3, borderRadius: 2, backgroundColor: 'rgba(255,255,255,0.38)' },
  dashOn: { backgroundColor: 'rgba(255,255,255,0.95)' },
  brand: { marginTop: 14, fontFamily: font.bold, fontSize: 12, lineHeight: 16, letterSpacing: 0.72, color: color.muted },
  title: { marginTop: 2, fontFamily: font.semibold, fontSize: 20, lineHeight: 25, color: color.ink },
  price: { marginTop: 8, fontFamily: font.display, fontSize: 22, lineHeight: 28, letterSpacing: -0.44, color: color.ink },
  drop: { marginTop: 2, fontFamily: font.semibold, fontSize: 14, lineHeight: 20, color: color.accentDeep },
  soldText: { marginTop: 8, fontFamily: font.regular, fontSize: 16, lineHeight: 22, color: color.muted },
  sizeRow: { marginTop: 2, minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  sizeLeft: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  size: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.ink },
  askRow: {
    marginTop: 10,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    borderTopWidth: 1,
    borderTopColor: color.line,
  },
  askLink: { minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 8 },
  askText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  similarLink: { minHeight: 44, justifyContent: 'center', paddingLeft: 12 },
  similarText: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
  ctas: { marginTop: 12, flexDirection: 'row', gap: 8 },
  go: {
    flex: 1.5,
    height: 56,
    borderRadius: 13,
    backgroundColor: color.btnBg,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  goText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  arrow: { transform: [{ rotate: '45deg' }] },
  toWardrobe: {
    flex: 1,
    height: 56,
    borderRadius: 13,
    borderWidth: 1.5,
    borderColor: color.line,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  toWardrobeText: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  // Холст 13д / вещь в Шкафу: выбранная — заливкой, без рамки.
  toWardrobeOn: { borderWidth: 0, backgroundColor: color.surfaceSunk },
  soldBtn: { marginTop: 16, minHeight: 56 },
  similarOwn: { marginTop: 8, minHeight: 48 },
  inLooks: { marginTop: 18 },
  inLooksHead: { fontFamily: font.bold, fontSize: 16, lineHeight: 21, color: color.ink },
  looksRow: { flexDirection: 'row', gap: 10, marginTop: 10 },
  look: { width: LOOK_W, height: LOOK_H, borderRadius: 16, overflow: 'hidden' },
  lookDark: { backgroundColor: '#141113' },
  lookFlat: { backgroundColor: color.surface, borderWidth: 1, borderColor: color.line },
  lookStage: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  lookAdd: {
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.muted,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  lookAddPlus: {
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  lookAddText: { fontFamily: font.semibold, fontSize: 13, lineHeight: 17, color: color.ink, textAlign: 'center' },
});
