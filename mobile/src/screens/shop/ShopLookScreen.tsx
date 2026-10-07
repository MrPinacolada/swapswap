import { Ionicons } from '@expo/vector-icons';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View, useWindowDimensions } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { applyShopLookCard, getShopLookCard } from '../../api/shop';
import { LOOK_COPY, ShopLookCollage } from '../../components/shop/ShopLookCardView';
import { Button } from '../../components/ui/Button';
import { EmptyState } from '../../components/ui/EmptyState';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { formatRub, SHOP_COPY } from '../../lib/shopScreen';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useFeedMode } from '../../store/feedMode';
import { useToast } from '../../store/toast';
import { color, font, radius, shadow, space } from '../../theme';
import type { ShopLookCard, ShopLookMember, ShopProductCard } from '../../types/shopApi';

type Nav = NativeStackNavigationProp<RootStackParamList, 'ShopLook'>;

export const LOOK_SCREEN_COPY = {
  title: 'Новый образ',
  emptyTitle: 'Образа пока нет',
  emptyBody: 'Сохраняй вещи в ленте Shop, и мы соберём из них образ.',
  emptyCta: 'В ленту',
  failedTitle: 'Не получилось загрузить',
} as const;

const CTA_H = 56;

/** «Собрали образ на четверг» → «Образ на четверг»: на экране «собрали» уже сказал пуш. */
export function lookScreenTitle(kicker: string): string {
  return kicker.replace(/^Собрали образ/, 'Образ') || LOOK_SCREEN_COPY.title;
}

/** «+9°. Твой джемпер и две вещи из сохранённых». */
export function lookNote(card: ShopLookCard): string {
  if (card.temp == null) return card.title;
  return `${card.temp > 0 ? '+' : ''}${card.temp}°. ${card.title}`;
}

type State =
  | { kind: 'loading' }
  | { kind: 'empty' }
  | { kind: 'failed' }
  | { kind: 'ready'; card: ShopLookCard };

/**
 * Экран «Образ на <день>» (владелец 07.10, холст кадр 11). Сюда ведёт пуш «Новый образ»: раньше
 * тап открывал ленту, а карточка образа вставала через несколько свайпов, и выглядело это так,
 * будто образа нет.
 *
 * Образ собирает сервер (`GET /shop/look-card`), тот же, что у карточки в колоде. Сверху строка
 * погоды и состава, коллаж карточки, ниже строки вещей магазина с переходом на экран товара, внизу
 * одна кнопка «Примерить в гардеробе» (тот же путь, что у карточки: товары в шкаф, образ сохранён,
 * конструктор с автозапуском примерки).
 *
 * Отступление от кадра 11: в строках нет кнопок «В магазин». Уход в магазин живёт на экране
 * товара вместе с пометкой «Реклама · рекламодатель · erid» (D-0.31); две вещи с кнопками без
 * пометки на одном экране значили бы рекламу без маркировки.
 */
export function ShopLookScreen() {
  const nav = useNavigation<Nav>();
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const showToast = useToast((s) => s.show);
  const [state, setState] = useState<State>({ kind: 'loading' });
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);

  const fetchCard = useCallback(() => {
    const mine = ++seq.current;
    getShopLookCard()
      .then((card) => {
        if (mine !== seq.current) return;
        if (!card) {
          setState({ kind: 'empty' });
          return;
        }
        track('client:shop_look_card_shown', {
          own_items: card.members.filter((m) => m.kind === 'own').length,
          saved_items: card.members.filter((m) => m.kind === 'saved').length,
          shop_items: card.members.filter((m) => m.kind === 'shop').length,
        });
        setState({ kind: 'ready', card });
      })
      .catch((e: unknown) => {
        if (mine !== seq.current) return;
        // 404 — гардероб или Shop выключены на сервере: образа нет, повтор не поможет.
        setState({ kind: e instanceof ApiClientError && e.status === 404 ? 'empty' : 'failed' });
      });
  }, []);
  useEffect(fetchCard, [fetchCard]);
  const retry = useCallback(() => {
    setState({ kind: 'loading' });
    fetchCard();
  }, [fetchCard]);

  const card = state.kind === 'ready' ? state.card : null;

  // Ref, а не только `busy` из стейта: два тапа в одном кадре оба видят `false` и создают два
  // образа (tester 07.10, L-3).
  const inFlight = useRef(false);
  const tryOn = useCallback(() => {
    if (!card || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    applyShopLookCard(card)
      .then(({ look_id, added }) => {
        track('client:shop_look_card_tryon', { saved_items_added: added });
        // replace: «назад» из конструктора не должен возвращать к уже разобранному образу.
        nav.replace('LookComposer', { lookId: look_id, autoTryOn: true });
      })
      .catch((e: unknown) => {
        showToast(
          e instanceof ApiClientError && e.message ? e.message : 'Не получилось сохранить образ.',
        );
      })
      .finally(() => {
        inFlight.current = false;
        setBusy(false);
      });
  }, [card, nav, showToast]);

  const openProduct = useCallback(
    (product: ShopProductCard, kind: ShopLookMember['kind']) => {
      // Пока образ уносится в шкаф, `replace` подменит этот экран конструктором: товар поверх
      // него «назад» привёл бы в уже запущенную примерку.
      if (inFlight.current) return;
      track('client:shop_card_tap', { source: 'look' });
      nav.navigate('ShopProduct', { id: product.id, saved: kind === 'saved' });
    },
    [nav],
  );

  const back = () => nav.goBack();

  if (state.kind === 'empty') {
    return (
      <Screen title={LOOK_SCREEN_COPY.title} onBack={back}>
        <EmptyState
          title={LOOK_SCREEN_COPY.emptyTitle}
          body={LOOK_SCREEN_COPY.emptyBody}
          cta={LOOK_SCREEN_COPY.emptyCta}
          onCta={() => {
            // Текст выше про ленту Shop: человек мог уйти из неё в Kids или Даром (tester, L-2).
            useFeedMode.getState().setFeedPosition('main');
            nav.navigate('Tabs', { screen: 'Feed' });
          }}
        />
      </Screen>
    );
  }
  if (state.kind === 'failed') {
    return (
      <Screen title={LOOK_SCREEN_COPY.title} onBack={back}>
        <EmptyState
          title={LOOK_SCREEN_COPY.failedTitle}
          body={SHOP_COPY.loadFailedBody}
          cta={SHOP_COPY.retry}
          onCta={retry}
        />
      </Screen>
    );
  }

  // Коллаж почти квадратный: на 390 pt — 350×330, как на холсте.
  const collageH = Math.round((width - space.gutter * 2) * 0.94);
  const dockH = CTA_H + 12 + insets.bottom + 12;
  const products = card ? card.members.filter((m) => m.product != null) : [];

  return (
    <Screen title={card ? lookScreenTitle(card.kicker) : LOOK_SCREEN_COPY.title} onBack={back}>
      <ScrollView
        contentContainerStyle={[styles.body, { paddingBottom: dockH + space.md }]}
        showsVerticalScrollIndicator={false}
      >
        {card ? (
          <>
            <Text style={styles.note}>{lookNote(card)}</Text>
            <View style={{ height: collageH }}>
              <ShopLookCollage members={card.members} />
            </View>
            {products.length > 0 ? (
              <View style={styles.rows}>
                {products.map((m) => (
                  <ProductRow
                    key={m.product!.id}
                    member={m}
                    onPress={() => openProduct(m.product!, m.kind)}
                  />
                ))}
              </View>
            ) : null}
          </>
        ) : (
          <>
            <Skeleton width="80%" height={18} rounded={6} />
            <Skeleton width="100%" height={collageH} rounded={radius.xl} style={styles.gap} />
            <Skeleton width="100%" height={64} rounded={radius.md} style={styles.gap} />
            <Skeleton width="100%" height={64} rounded={radius.md} style={styles.gapSm} />
          </>
        )}
      </ScrollView>

      <View style={[styles.dock, { paddingBottom: insets.bottom + 12 }]}>
        <Button
          label={LOOK_COPY.cta}
          onPress={tryOn}
          disabled={!card}
          loading={busy}
          style={styles.cta}
        />
      </View>
    </Screen>
  );
}

function ProductRow({ member, onPress }: { member: ShopLookMember; onPress: () => void }) {
  const p = member.product!;
  const photo = member.photo_url ?? p.pictures[0] ?? null;
  return (
    <Pressable
      style={({ pressed }) => [styles.row, pressed ? styles.pressed : null]}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={`${p.title}, ${p.store.name}, ${formatRub(p.price)}`}
      accessibilityHint="Откроет товар"
    >
      <View style={styles.thumb}>
        {photo ? <Img uri={photo} style={StyleSheet.absoluteFill} recyclingKey={`look-${p.id}`} /> : null}
      </View>
      <View style={styles.rowText}>
        <Text style={styles.rowTitle} numberOfLines={1}>
          {p.title}
        </Text>
        <Text style={styles.rowSub} numberOfLines={1}>
          {`${member.kind === 'saved' ? LOOK_COPY.saved : p.store.name} · ${formatRub(p.price)}`}
        </Text>
      </View>
      <Ionicons name="chevron-forward" size={18} color={color.muted} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  body: { paddingHorizontal: space.gutter, paddingTop: 4 },
  note: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.ink,
    marginBottom: 14,
  },
  gap: { marginTop: 14 },
  gapSm: { marginTop: 8 },
  rows: { marginTop: 18, gap: 8 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 64,
    paddingVertical: 8,
    paddingLeft: 8,
    paddingRight: 12,
    borderRadius: radius.md,
    backgroundColor: color.surfaceSunk,
  },
  pressed: { opacity: 0.6 },
  thumb: {
    width: 48,
    height: 48,
    borderRadius: radius.sm,
    overflow: 'hidden',
    backgroundColor: color.surface,
  },
  rowText: { flex: 1, minWidth: 0 },
  rowTitle: { fontFamily: font.semibold, fontSize: 15, lineHeight: 19, color: color.ink },
  rowSub: { fontFamily: font.regular, fontSize: 13, lineHeight: 17, color: color.muted },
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
});
