/**
 * Шторка перехода в магазин 2.0 (13и `FeedGo`, `11-wave2-spec.md` 4.2; решение 15.10: erid не на
 * карточке, а в момент перехода). Миниатюра, бренд, название, цена, «✓ Твой размер M есть»,
 * «Перейти в магазин ↗», куда откроется («Покупка и доставка на finn-flare.ru») и пометка рекламы
 * с рекламодателем и erid. «Перейти» — `POST /out` с входом поверхности и открытие ссылки.
 *
 * Открытие шторки пишется отдельно (`client:shop_go_sheet {surface}`, без товара — D-60): это
 * лишний шаг до магазина, и отказ на нём не должен читаться как потеря интереса к вещи.
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
  type BottomSheetBackdropProps,
} from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getShopProduct, productOut } from '../../api/shop';
import { reportAppMetricaEvent } from '../../lib/appMetrica';
import { haptics } from '../../lib/haptics';
import { priceLabel } from '../../lib/shopCard';
import { adMarkLine, SHOP_COPY } from '../../lib/shopScreen';
import { track } from '../../lib/telemetry';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { ShopProductCard } from '../../types/shop';
import type { ShopOutEntry, ShopProductDetail } from '../../types/shopApi';
import { Img } from '../ui/Img';

export interface ShopGoOpen {
  /** Карточка — сразу на экран; детали (реклама, erid, размер) догружаются. */
  card: Pick<ShopProductCard, 'id' | 'title' | 'price' | 'pictures' | 'store'>;
  detail?: ShopProductDetail | null;
  entry: ShopOutEntry;
  explore?: boolean;
}

export interface ShopGoHandle {
  open: (req: ShopGoOpen) => void;
}

interface Props {
  /** Ушла в магазин: ссылка открыта. Лента считает это плюсом по вещи. */
  onOut?: (productId: number) => void;
  /** Шторка закрылась любым способом: лента снимает паузу счёта внимания. */
  onClose?: () => void;
}

export const ShopGoSheet = forwardRef<ShopGoHandle, Props>(function ShopGoSheet({ onOut, onClose }, ref) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [req, setReq] = useState<ShopGoOpen | null>(null);
  const [detail, setDetail] = useState<ShopProductDetail | null>(null);
  const [busy, setBusy] = useState(false);

  // Чья шторка сейчас: ответ о прошлом товаре, пришедший после быстрого переключения, не должен
  // подменить пометку рекламы, erid и домен у нового (security 20.10, L-3).
  const openFor = useRef<number | null>(null);

  useImperativeHandle(ref, () => ({
    open: (next) => {
      openFor.current = next.card.id;
      setReq(next);
      setDetail(next.detail ?? null);
      sheet.current?.present();
      track('client:shop_go_sheet', { surface: next.entry });
      if (!next.detail) {
        getShopProduct(next.card.id)
          .then((d) => {
            if (openFor.current === next.card.id && d.id === next.card.id) setDetail(d);
          })
          .catch(() => undefined);
      }
    },
  }));

  const go = useCallback(() => {
    if (!req || busy) return;
    setBusy(true);
    haptics.commit();
    productOut(req.card.id, null, req.entry, req.explore)
      .then(({ url }) => {
        // Security 21.09 (M-2): в системный браузер только http(s).
        if (!/^https?:\/\//i.test(url)) throw new Error('bad_scheme');
        return Linking.openURL(url);
      })
      .then(() => {
        reportAppMetricaEvent('shop_out');
        onOut?.(req.card.id);
        sheet.current?.dismiss();
      })
      .catch(() => showToast(SHOP_COPY.openFailed))
      .finally(() => setBusy(false));
  }, [req, busy, onOut, showToast]);

  const card = req?.card;
  const ad = detail ? adMarkLine(detail) : null;

  return (
    <BottomSheetModal
      ref={sheet}
      onDismiss={onClose}
      enableDynamicSizing
      backdropComponent={(p: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.62} />
      )}
      handleIndicatorStyle={styles.handle}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.body, { paddingBottom: insets.bottom + 8 }]} accessibilityLabel="Переход в магазин">
        {card ? (
          <>
            <View style={styles.head}>
              <View style={styles.thumb}>
                <Img uri={card.pictures[0]} style={styles.fill} contentFit="cover" />
              </View>
              <View style={styles.headText}>
                <Text style={styles.brand} numberOfLines={1}>
                  {card.store.name.toUpperCase()}
                </Text>
                <Text style={styles.title} numberOfLines={2}>
                  {card.title}
                </Text>
                <Text style={styles.price}>{priceLabel(card)}</Text>
              </View>
            </View>
            {detail?.my_size ? (
              <View style={styles.sizeRow}>
                <Ionicons name="checkmark" size={18} color={color.ink} />
                <Text style={styles.size}>{`Твой размер ${detail.my_size.label} есть`}</Text>
              </View>
            ) : null}
            <Pressable
              onPress={go}
              disabled={busy}
              accessibilityRole="link"
              style={({ pressed }) => [styles.cta, (pressed || busy) && styles.pressed]}
            >
              <Text style={styles.ctaText}>Перейти в магазин</Text>
              <Ionicons name="arrow-up-outline" size={18} color={color.white} style={styles.arrow} />
            </Pressable>
            {detail?.destination_host ? (
              <Text style={styles.where}>{`Покупка и доставка на ${detail.destination_host}`}</Text>
            ) : null}
            {ad ? <Text style={styles.ad}>{ad}</Text> : null}
          </>
        ) : null}
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface, borderTopLeftRadius: 24, borderTopRightRadius: 24 },
  handle: { width: 36, height: 4, backgroundColor: '#d8c9cf' },
  body: { paddingHorizontal: 24, paddingTop: 4 },
  pressed: { opacity: 0.8 },
  fill: { width: '100%', height: '100%' },
  head: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  thumb: { width: 64, height: 80, borderRadius: 12, overflow: 'hidden', backgroundColor: color.bg },
  headText: { flex: 1, gap: 2 },
  brand: { fontFamily: font.bold, fontSize: 12, lineHeight: 16, letterSpacing: 0.72, color: color.muted },
  title: { fontFamily: font.semibold, fontSize: 17, lineHeight: 22, color: color.ink },
  price: { fontFamily: font.display, fontSize: 20, lineHeight: 26, letterSpacing: -0.4, color: color.ink },
  sizeRow: { marginTop: 16, flexDirection: 'row', alignItems: 'center', gap: 8 },
  size: { fontFamily: font.regular, fontSize: 15, lineHeight: 20, color: color.ink },
  cta: {
    marginTop: 18,
    height: 56,
    borderRadius: 13,
    backgroundColor: color.btnBg,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  ctaText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  arrow: { transform: [{ rotate: '45deg' }] },
  where: { marginTop: 10, textAlign: 'center', fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  ad: { marginTop: 8, textAlign: 'center', fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: '#4a4046' },
});
