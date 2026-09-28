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
import { getFavoriteEntries } from '../../api/favorites';
import { addFavoriteToWardrobe } from '../../api/wardrobe';
import type { TabParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import {
  canImportFavorite,
  favoriteBlockedLabel,
  favoriteImportCandidates,
  favoriteImportRows,
  favoriteImportTaken,
} from '../../lib/wardrobe';
import type { FavoriteImportRow } from '../../lib/wardrobe';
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
 *
 * B-89: в списке нет того, что УЖЕ в гардеробе. Раньше галочка «добавлено» жила только в
 * локальном `Set` и умирала вместе со шторкой: закрыл, открыл — и вещь опять предлагает себя
 * добавить. Фильтр по `in_wardrobe` снимается ОДИН РАЗ на открытии (`favoriteImportCandidates`),
 * поэтому добавленное в этой сессии остаётся на месте с галочкой, а «Готово · N» продолжает
 * считать ровно то, что человек добавил сейчас, — иначе счётчик показал бы весь шкаф.
 *
 * ЧТО видно и ЧТО тапается решает `lib/wardrobe` (одна таблица, покрыта тестами) — здесь только
 * отрисовка. Раньше правило было размазано, и обе здешние копии — локальный `HIDDEN_STATES` и
 * гейт тапа «есть ли плашка» — были deny-list'ами, то есть падали ОТКРЫТО: новое состояние с
 * бэка не попадало ни в один список, и плитка снова становилась тапаемой и мёртвой (тап отдавал
 * «Вещь не найдена» про кадр, который человек видит в сетке) — ревью правок 2026-08-20.
 *
 * Фон: `POST /wardrobe/items/from-feed` снапшотит только то, что человек реально видит, то есть
 * ACTIVE-вещь = ровно `available`. Так ручку закрыл security review 2026-08-19 (H-1): раньше по
 * чужой RESERVED/HANDED_OVER утекали фото и заголовок, теперь на них 404.
 *
 * С 28.09 (выкат Shop) в списке и сохранённые товары магазинов: строки обоих видов —
 * `lib/wardrobe.FavoriteImportRow`, добавление — `api/wardrobe.addFavoriteToWardrobe`.
 */
export const ImportFavoritesSheet = forwardRef<ImportFavoritesHandle, Props>(
  function ImportFavoritesSheet({ onAdded }, ref) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  // Тупик пустого списка → прямой мост в ленту (гейты §8: «доводка тупика до перехода на таб»).
  const tabNav = useNavigation<BottomTabNavigationProp<TabParamList>>();
  const showToast = useToast((s) => s.show);
  const [items, setItems] = useState<FavoriteImportRow[] | null>(null);
  // Ключи строк (`FavoriteImportRow.key`): у вещи и товара id из разных таблиц.
  const [added, setAdded] = useState<Set<string>>(new Set());
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  // Вещи, которые забрали, пока шит открыт (бэк ответил 404 на добавление). Держим локально:
  // перезапрашивать всё избранное ради одной плитки незачем, а плашка нужна сразу.
  const [raced, setRaced] = useState<Set<string>>(new Set());
  const [pendingId, setPendingId] = useState<string | null>(null);
  // B-89: «пусто» стало значить два разных состояния — лайков нет вовсе или всё лайкнутое уже
  // перенесено. Второму человеку «лайкни что-нибудь в ленте» врёт про его же работу.
  const [allTaken, setAllTaken] = useState(false);

  useImperativeHandle(
    ref,
    () => ({
      open: () => {
        setItems(null);
        setAllTaken(false);
        setAdded(new Set());
        setDismissed(new Set());
        setRaced(new Set());
        setPendingId(null);
        sheet.current?.present();
        getFavoriteEntries()
          .then(favoriteImportRows)
          // B-89: снимок «что ещё НЕ в шкафу» берётся здесь, на открытии, и дальше не
          // пересчитывается — иначе добавленная вещь исчезала бы из-под пальца, а счётчик
          // «Готово · N» перестал бы совпадать с тем, что человек видит.
          .then((favs) => {
            const offer = favoriteImportCandidates(favs);
            setAllTaken(offer.length === 0 && favoriteImportTaken(favs).length > 0);
            setItems(offer);
          })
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
    (item: FavoriteImportRow) => {
      if (added.has(item.key) || pendingId != null) return;
      setPendingId(item.key);
      addFavoriteToWardrobe(item)
        .then((wi) => {
          setAdded((prev) => new Set(prev).add(item.key));
          showToast('Добавлено в гардероб');
          if (wi) onAdded(wi);
        })
        .catch((e: unknown) => {
          // Страховка на гонку: пока шит открыт, вещь могли забрать или снять — бэк отвечает 404
          // item_not_found (security review 2026-08-19). Дословное «Вещь не найдена» про плитку,
          // которая перед глазами, выглядит поломкой, поэтому этот код переводим и сразу гасим
          // плитку плашкой «Уже ушла».
          if (e instanceof ApiClientError && e.code === 'item_not_found') {
            setRaced((prev) => new Set(prev).add(item.key));
            showToast('Эту вещь уже забрали.');
            return;
          }
          // Товар распродали или сняли, пока шит открыт: 422 `sold_out` / 404. Плитку гасим так
          // же, как ушедшую вещь, текст — от бэка («Товар распродан.»).
          if (
            item.kind === 'product' &&
            e instanceof ApiClientError &&
            (e.code === 'sold_out' || e.status === 404)
          ) {
            setRaced((prev) => new Set(prev).add(item.key));
            showToast(e.message);
            return;
          }
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось добавить.');
        })
        .finally(() => setPendingId(null));
    },
    [added, pendingId, onAdded, showToast],
  );

  const dismiss = useCallback((id: string) => {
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

  const visible = items?.filter((i) => !dismissed.has(i.key)) ?? null;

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
              {allTaken
                ? 'Всё, что ты лайкнула, уже в гардеробе. Лайкни что-нибудь ещё, и оно появится здесь.'
                : 'Пока пусто. Лайкни что-нибудь в ленте — оно появится здесь.'}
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
              const gone = it.state === 'gone' || raced.has(it.key);
              // Тапабельность — ТОЛЬКО по allow-list'у: неизвестное состояние с бэка закрывается
              // само. Плашка — отдельным вопросом, она лишь объясняет причину.
              const canAdd = !gone && canImportFavorite(it.state);
              const blocked = canAdd ? null : favoriteBlockedLabel(gone ? 'gone' : it.state);
              const done = added.has(it.key);
              const loading = pendingId === it.key;
              return (
                <View key={it.key} style={styles.tile}>
                  <Pressable
                    style={styles.photoWrap}
                    onPress={() => add(it)}
                    disabled={!canAdd || done || loading}
                    accessibilityRole="button"
                    accessibilityLabel={blocked ? `${it.title} — ${blocked.toLowerCase()}` : it.title}
                    accessibilityState={{ disabled: !canAdd || done }}
                  >
                    <Img
                      uri={it.photos[0]}
                      style={StyleSheet.absoluteFill}
                      contentFit="cover"
                      recyclingKey={`import-${it.key}`}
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
                      onPress={() => dismiss(it.key)}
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
