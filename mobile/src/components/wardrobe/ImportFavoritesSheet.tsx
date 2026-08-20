import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetFooter,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps, BottomSheetFooterProps } from '@gorhom/bottom-sheet';
import type { BottomTabNavigationProp } from '@react-navigation/bottom-tabs';
import { useNavigation } from '@react-navigation/native';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getFavorites } from '../../api/favorites';
import { addFeedItemToWardrobe } from '../../api/wardrobe';
import type { TabParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import { favoriteBlockedLabel } from '../../lib/wardrobe';
import type { FavoriteItem, FavoriteState } from '../../types/favorite';
import type { WardrobeItem } from '../../types/wardrobe';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';

export interface ImportFavoritesHandle {
  open: () => void;
}

interface Props {
  onAdded: (item: WardrobeItem) => void;
}

/**
 * Состояния, которых в списке быть не должно.
 *  · `mine` — СВОЯ вещь, выложенная на отдачу. Именно из-за них лист и переписан: гардероб
 *    показывал то, что человек раздаёт, и владелец справедливо спросил, зачем оно там, если
 *    вещь уходит (owner 2026-08-01).
 *  · `pending` — вещь ещё на модерации, ручка from-feed её отвергнет: мёртвый тап.
 */
const HIDDEN_STATES = new Set<FavoriteState>(['mine', 'pending']);

/**
 * Состояния, которые бэк не примет, но из списка не убираем.
 *
 * `POST /wardrobe/items/from-feed` снапшотит только то, что человек реально видит, то есть
 * ACTIVE-вещь = ровно `available` (backend wardrobe_service.add_feed_item). Так ручку закрыл
 * security review 2026-08-19 (H-1): раньше по чужой RESERVED/HANDED_OVER утекали фото и заголовок,
 * теперь на них 404. Плашка при этом была только у `gone`, а забронированная и обновляемая вещь
 * выглядели добавляемыми — тап отдавал «Вещь не найдена» про кадр, который человек видит в сетке.
 *
 * Прячем действие, а не карточку: исчезнувший из списка лайк читается как «приложение потеряло
 * сохранённое».
 *
 * САМО ПРАВИЛО живёт в `lib/wardrobe` и покрыто тестами — здесь только отрисовка. Раньше оно было
 * продублировано тут и в `FavoriteDetailSheet` разными формами, и эта копия падала ОТКРЫТО:
 * новое состояние с бэка не попадало ни в один список и снова давало тапаемую мёртвую плитку
 * (ревью правок 2026-08-20).
 */

/**
 * Импорт в гардероб из ПОНРАВИВШЕГОСЯ в ленте (owner 2026-08-01).
 *
 * Раньше лист тянул собственные вещи пользователя (`getMyItems`) — то есть выложенное на отдачу.
 * Это и было странностью: вещь уходит другому человеку, а приложение предлагало держать её в
 * своём гардеробе. Лайкнутого при этом в гардеробе не было вовсе, хотя ручка `from-feed` на бэке
 * существовала — не хватало только источника.
 *
 * Теперь источник — лайки. Смысл гардероба становится цельным: свои фото плюс то, что хочется,
 * и на этом можно собирать образы («посмотреть, как впишется» из лендинга).
 *
 * Добавить можно только доступную вещь: забронированная, обновляемая и уже ушедшая показаны
 * плашкой без кнопки, у ушедшей есть ×, чтобы убрать её из списка. Тап добавляет, «Готово»
 * закрывает.
 */
export const ImportFavoritesSheet = forwardRef<ImportFavoritesHandle, Props>(
  function ImportFavoritesSheet({ onAdded }, ref) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  // Тупик пустого списка → прямой мост в ленту (гейты §8: «доводка тупика до перехода на таб»).
  const tabNav = useNavigation<BottomTabNavigationProp<TabParamList>>();
  const showToast = useToast((s) => s.show);
  const [items, setItems] = useState<FavoriteItem[] | null>(null);
  const [added, setAdded] = useState<Set<number>>(new Set());
  const [dismissed, setDismissed] = useState<Set<number>>(new Set());
  // Вещи, которые забрали, пока шит открыт (бэк ответил 404 на добавление). Держим локально:
  // перезапрашивать всё избранное ради одной плитки незачем, а плашка нужна сразу.
  const [raced, setRaced] = useState<Set<number>>(new Set());
  const [pendingId, setPendingId] = useState<number | null>(null);

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        setItems(null);
        setAdded(new Set());
        setDismissed(new Set());
        setRaced(new Set());
        setPendingId(null);
        sheet.current?.present();
        getFavorites()
          .then((favs) =>
            setItems(favs.filter((f) => !HIDDEN_STATES.has(f.state) && f.photos.length > 0)),
          )
          .catch(() => setItems([]));
      },
    }),
    [],
  );

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} />
    ),
    [],
  );

  const add = useCallback(
    (item: FavoriteItem) => {
      if (added.has(item.item_id) || pendingId != null) return;
      setPendingId(item.item_id);
      addFeedItemToWardrobe(item.item_id)
        .then((wi) => {
          setAdded((prev) => new Set(prev).add(item.item_id));
          showToast('Добавлено в гардероб');
          onAdded(wi);
        })
        .catch((e: unknown) => {
          // Страховка на гонку: пока шит открыт, вещь могли забрать или снять — бэк отвечает 404
          // item_not_found (security review 2026-08-19). Дословное «Вещь не найдена» про плитку,
          // которая перед глазами, выглядит поломкой, поэтому этот код переводим и сразу гасим
          // плитку плашкой «Уже ушла».
          if (e instanceof ApiClientError && e.code === 'item_not_found') {
            setRaced((prev) => new Set(prev).add(item.item_id));
            showToast('Эту вещь уже забрали.');
            return;
          }
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось добавить.');
        })
        .finally(() => setPendingId(null));
    },
    [added, pendingId, onAdded, showToast],
  );

  const dismiss = useCallback((id: number) => {
    setDismissed((prev) => new Set(prev).add(id));
  }, []);

  const addedCount = added.size;
  const renderFooter = useCallback(
    (props: BottomSheetFooterProps) => (
      // No bottomInset — the footer sits flush at the sheet's bottom edge and its own opaque
      // background covers the safe-area strip (paddingBottom below), so no content shows through.
      <BottomSheetFooter {...props}>
        <View style={[styles.footer, { paddingBottom: insets.bottom + 12 }]}>
          <Button
            label={addedCount > 0 ? `Готово · ${addedCount}` : 'Готово'}
            onPress={() => sheet.current?.dismiss()}
          />
        </View>
      </BottomSheetFooter>
    ),
    [insets.bottom, addedCount],
  );

  const visible = items?.filter((i) => !dismissed.has(i.item_id)) ?? null;

  return (
    <BottomSheetModal
      ref={sheet}
      snapPoints={['82%']}
      enableDynamicSizing={false}
      enablePanDownToClose
      backdropComponent={renderBackdrop}
      footerComponent={renderFooter}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 96 }]}
        showsVerticalScrollIndicator={false}
      >
        <Text style={styles.title}>Из понравившегося</Text>
        <Text style={styles.hint}>Что ты лайкнула в ленте. Добавь в гардероб одним касанием.</Text>

        {visible == null ? (
          <View style={styles.center}>
            <ActivityIndicator color={color.primary} />
          </View>
        ) : visible.length === 0 ? (
          <View style={styles.center}>
            <Text style={styles.emptyText}>
              Пока пусто. Лайкни что-нибудь в ленте — оно появится здесь.
            </Text>
            {/* Раньше текст был тупиком: совет «сходи в ленту» без двери в ленту. */}
            <Button
              label="Открыть ленту"
              variant="ghost"
              onPress={() => {
                sheet.current?.dismiss();
                tabNav.navigate('Feed');
              }}
            />
          </View>
        ) : (
          <View style={styles.grid}>
            {visible.map((it) => {
              // Ушла (или проиграли гонку) — терминально, к плашке добавляется × для уборки из
              // списка; забронированная и обновляемая ещё могут вернуться, их не выкидываем.
              const gone = it.state === 'gone' || raced.has(it.item_id);
              const blocked = gone ? favoriteBlockedLabel('gone') : favoriteBlockedLabel(it.state);
              const done = added.has(it.item_id);
              const loading = pendingId === it.item_id;
              return (
                <View key={it.item_id} style={styles.tile}>
                  <Pressable
                    style={styles.photoWrap}
                    onPress={() => add(it)}
                    disabled={blocked != null || done || loading}
                    accessibilityRole="button"
                    accessibilityLabel={blocked ? `${it.title} — ${blocked.toLowerCase()}` : it.title}
                    accessibilityState={{ disabled: blocked != null || done }}
                  >
                    <Img
                      uri={it.photos[0]}
                      style={StyleSheet.absoluteFill}
                      contentFit="cover"
                      recyclingKey={`import-${it.item_id}`}
                    />
                    {blocked ? (
                      <View style={styles.gone} pointerEvents="none">
                        <View style={styles.goneBand}>
                          <Text style={styles.goneText}>{blocked}</Text>
                        </View>
                      </View>
                    ) : (
                      <View style={styles.badge}>
                        <Ionicons name={done ? 'checkmark' : 'add'} size={18} color={color.white} />
                      </View>
                    )}
                    {loading ? (
                      <View style={styles.tileBusy}>
                        <ActivityIndicator color={color.white} />
                      </View>
                    ) : null}
                  </Pressable>
                  {gone ? (
                    <Pressable
                      style={styles.dismiss}
                      onPress={() => dismiss(it.item_id)}
                      hitSlop={8}
                      accessibilityRole="button"
                      accessibilityLabel="Убрать из списка"
                    >
                      <Ionicons name="close" size={16} color={color.white} />
                    </Pressable>
                  ) : null}
                  <Text style={styles.tileTitle} numberOfLines={1}>
                    {it.title}
                  </Text>
                </View>
              );
            })}
          </View>
        )}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 6 },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  hint: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted, marginBottom: 8 },
  center: { paddingVertical: 48, alignItems: 'center', justifyContent: 'center' },
  emptyText: { fontFamily: font.regular, fontSize: 15, color: color.muted, textAlign: 'center' },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 12 },
  tile: { width: '47%', gap: 6 },
  photoWrap: {
    width: '100%',
    aspectRatio: 0.8,
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  badge: {
    position: 'absolute',
    top: 8,
    right: 8,
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Недоступна (ушла / забронирована / обновляется): grey wash + diagonal band (mirrors
  // WardrobeTile) — the garment stays legible.
  gone: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(39,33,40,0.42)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  goneBand: {
    backgroundColor: 'rgba(39,33,40,0.82)',
    paddingVertical: 5,
    paddingHorizontal: 18,
    borderRadius: radius.sm,
    transform: [{ rotate: '-16deg' }],
  },
  goneText: { color: color.white, fontFamily: font.semibold, fontSize: 14, letterSpacing: 0.5 },
  // × to clear a given-away garment out of the picker (local, session-only declutter).
  dismiss: {
    position: 'absolute',
    top: 8,
    right: 8,
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: 'rgba(39,33,40,0.72)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  tileBusy: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(39,33,40,0.35)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  tileTitle: { fontFamily: font.medium, fontSize: 13, color: color.muted, paddingHorizontal: 2 },
  footer: {
    paddingHorizontal: space.gutter,
    paddingTop: 12,
    backgroundColor: color.bg,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },
});
