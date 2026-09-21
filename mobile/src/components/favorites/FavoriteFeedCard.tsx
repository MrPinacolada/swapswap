import { Ionicons } from '@expo/vector-icons';
import { memo, useEffect, useRef } from 'react';
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { pointsLabel } from '../../lib/format';
import { cardBand, cardPhotoPosition, glassPlan } from '../../lib/glassBand';
import { conditionLabel, defectChips, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { CARD_CHIP_MAX_FONT_SCALE } from '../../lib/narrowLayout';
import { SHOP_FEED } from '../../lib/shopFeed';
import { color, font, radius, shadow } from '../../theme';
import type { FavoriteItem, FavoriteState } from '../../types/favorite';
import { BAND, chromeStyles } from '../feed/CardChrome';
import { GlassBand } from '../feed/GlassBand';
import { Img } from '../ui/Img';

/** Та же виньетка, что в ленте (`CardChrome`), растянутая на нижние 150 вместо 290: карточка
 *  здесь ниже (4:3 против высоты колоды), и плато 0,66 на её нижней половине накрыло бы фото
 *  почти целиком. `width: '100%'` обязателен: у Image свой размер 2 px, и Yoga берёт его.
 *  Под флагом SHOP_FEED вместо неё то же стекло, что в ленте (`GlassBand`, D-0.20): сохранённые
 *  товары и вещи обязаны выглядеть одинаково. */
const VIGNETTE = require('../../assets/card-vignette.png') as number;
const VIGNETTE_H = 150;

/** Штамп недоступной вещи: карточка затемняется и по диагонали пишется, что с ней (owner
 *  2026-09-16: «либо кнопка, либо нет кнопки», чип «так себе», «затемнять карточку и по диагонали
 *  писать»). Грамматика штампа та же, что у «ХОЧУ» / «МИМО» в колоде (`SwipeDeck`): Unbounded 26,
 *  контур 4, наклон −11°. Слова короткие, потому что штамп стоит поперёк кадра 4:3: «занято»
 *  накрывает и заявку на рассмотрении, и бронь (кто-то впереди, подробности в шторке). */
const STAMP: Partial<Record<FavoriteState, string>> = {
  pending: 'ЗАНЯТО',
  reserved: 'ЗАНЯТО',
  // Не «отдано»: вещь никуда не делась, хозяйка её обновляет.
  paused: 'ОБНОВЛЯЕТСЯ',
  gone: 'ОТДАНО',
  mine: 'ТЫ ПРОСИШЬ',
};

interface Props {
  item: FavoriteItem;
  /** Тап по карточке (фото, полоса) → шторка вещи с картой и профилем, как раньше. */
  onPress: (item: FavoriteItem) => void;
  /** «Хочу забрать» из полосы, минуя шторку (favorites-2026-09-15 §5 п. 2, прецедент: корешок в
   *  ленте D-133). Только для `state === 'available'`. */
  onRequest: (item: FavoriteItem) => void;
  /** Мусорка в правом верхнем углу каждой карточки (owner 2026-09-16): убрать из сохранённых
   *  одним тапом, без похода в шторку. Без подтверждения, как «Убрать» в шторке: возврат это
   *  свайп вправо в ленте. */
  onRemove: (item: FavoriteItem) => void;
}

/**
 * Сохранённая вещь = карточка ленты 4:3 (favorites-2026-09-15 §4в): фото под скруглением 24,
 * пилюля баллов слева сверху, виньетка и тёмная полоса снизу с названием и чипами размера,
 * состояния и изъянов (B-84). Фурнитура та же, что в ленте (`chromeStyles`, `BAND.dark`), с одной
 * заменой: контурная ручка «Подробнее» стала залитой «Хочу забрать», потому что здесь тап
 * занимает баллы, а не открывает. Имя владелицы из полосы ушло в шторку (гейт impeccable: режется
 * уже на 390).
 *
 * Кнопка — Pressable внутри Pressable-карточки: ответчик касания достаётся внутреннему, тап по ней
 * шторку не открывает.
 */
function FavoriteFeedCardBase({ item, onPress, onRequest, onRemove }: Props) {
  const available = item.state === 'available';
  const stamp = STAMP[item.state];
  const defects = defectChips(item.defect_flags ?? []);
  // B-80: решение «показывать ли размер» живёт в lib/itemText — им же пользуется карточка ленты.
  const sizeLabel = sizeChipLabel(item.size);
  const conditionText = item.condition ? conditionLabel[item.condition] : null;
  // B-45: distance only for a neighbouring area — «твой город» (own) is redundant.
  const neighborText =
    item.distance_bucket === 'neighbor' ? distanceLabel[item.distance_bucket] : null;
  const facts = [sizeLabel, conditionText, neighborText].filter((v): v is string => v != null);
  // Стекло (SHOP_FEED): тема по цвету заливки первого кадра. Blurhash'а в контракте избранного
  // пока нет (`FavoriteItem.photo_blurhashes` необязательное) — без него заливка скримом, тёмная.
  const blurhash = item.photo_blurhashes?.[0] ?? null;
  const band = SHOP_FEED ? BAND[glassPlan(null, blurhash).theme] : BAND.dark;

  return (
    <Pressable
      style={({ pressed }) => [styles.card, pressed && styles.pressed]}
      onPress={() => onPress(item)}
      accessibilityRole="button"
      accessibilityLabel={`Открыть «${item.title}»`}
    >
      {item.photos[0] ? (
        <Img
          uri={item.photos[0]}
          style={styles.photo}
          recyclingKey={String(item.item_id)}
          blurhash={blurhash}
          // D-0.20: под флагом кроп сверху, как в ленте; без флага центр, как сегодня.
          contentPosition={cardPhotoPosition()}
        />
      ) : (
        <View style={[styles.photo, styles.photoEmpty]} />
      )}

      <View style={styles.pointsWrap} pointerEvents="none">
        <View style={chromeStyles.pointsPill}>
          <Text
            style={chromeStyles.pointsText}
            numberOfLines={1}
            maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
          >
            {pointsLabel(item.price_points)}
          </Text>
        </View>
      </View>

      {cardBand() === 'glass' ? (
        // D-0.20: та же полоса, что на карточке ленты. Серверной полосы у вещи нет → заливка
        // цветом кадра (или скримом, пока blurhash не приезжает). Ниже скрима штампа (zIndex 4).
        <GlassBand picture={null} blurhash={blurhash} recyclingKey={`favorite-${item.item_id}`} />
      ) : (
        <Image source={VIGNETTE} style={styles.vignette} resizeMode="stretch" accessible={false} />
      )}
      {stamp != null ? (
        <View style={styles.scrim} pointerEvents="none">
          <View style={styles.stamp}>
            <Text
              style={styles.stampText}
              numberOfLines={1}
              adjustsFontSizeToFit
              minimumFontScale={0.7}
            >
              {stamp}
            </Text>
          </View>
        </View>
      ) : null}

      <View style={styles.info}>
        {/* Название и ручка — один ряд. Ужимается ТОЛЬКО название: обрезанная кнопка перестаёт
            быть аффордансом, а обрезанное название остаётся названием. */}
        <View style={styles.titleRow}>
          <Text style={[styles.title, band.title, stamp != null && styles.titleDim]} numberOfLines={2}>
            {item.title}
          </Text>
          {available ? (
            <Pressable
              onPress={() => onRequest(item)}
              accessibilityRole="button"
              accessibilityLabel={`Хочу забрать «${item.title}»`}
              style={({ pressed }) => [styles.handle, styles.cta, pressed && styles.ctaPressed]}
            >
              <Text style={styles.ctaText} numberOfLines={1}>
                Хочу забрать
              </Text>
            </Pressable>
          ) : null}
        </View>
        {facts.length > 0 || defects.length > 0 ? (
          <View style={styles.chipRow}>
            {facts.map((label) => (
              <View key={label} style={[chromeStyles.chip, band.chip]}>
                <Text style={[chromeStyles.chipText, band.chipText]}>{label}</Text>
              </View>
            ))}
            {/* B-84 «изъяны до решения»: «Хочу забрать» нажимают отсюда, значит изъяны обязаны
                стоять здесь же, а не только в шторке. */}
            {defects.map((label) => (
              <View key={label} style={[chromeStyles.defectChip, band.defectChip]}>
                <Text style={[chromeStyles.defectText, band.defectText]}>{label}</Text>
              </View>
            ))}
          </View>
        ) : null}
      </View>
      {/* Мусорка на КАЖДОЙ карточке, в правом верхнем углу (owner 2026-09-16: «иначе из
          избранного никак нельзя что-то удалить»). Материал чипа изъянов: 32 % чёрного читается и
          на светлом кадре, где 22 % белого пропадает; над скримом штампа (zIndex 6). */}
      <Pressable
        onPress={() => onRemove(item)}
        hitSlop={8}
        accessibilityRole="button"
        accessibilityLabel={`Убрать «${item.title}» из сохранённых`}
        style={({ pressed }) => [styles.trash, pressed && styles.trashPressed]}
      >
        <Ionicons name="trash-outline" size={16} color={color.white} />
      </Pressable>
    </Pressable>
  );
}

export const FavoriteFeedCard = memo(FavoriteFeedCardBase);

/** Сколько живёт «Отменить» на корешке после отправки (как у корешка в ленте, D-133). */
export const SENT_ROW_MS = 3_000;
/** Высота корешка: поля 12 + миниатюра 64. Обёртка `SavedRow` ведёт к ней высоту карточки. */
export const SENT_ROW_H = 88;

interface SentProps {
  item: FavoriteItem;
  /** Идёт отзыв заявки: кнопка сменяется индикатором, таймер угасания стоит. */
  cancelling: boolean;
  onCancel: (item: FavoriteItem) => void;
  /** Три секунды прошли: хост убирает строку (призраком) и перечитывает списки. */
  onExpire: (item: FavoriteItem) => void;
  /** Призрак уходящего корешка (`GhostRow`): без таймера и без «Отменить», только картинка. */
  frozen?: boolean;
}

/**
 * Корешок «Заявка отправлена» на месте карточки (favorites-2026-09-15 §4б, «корешок описан в
 * брифе»): вместо тоста, который уезжает наверх и не привязан к вещи. Три секунды держит
 * «Отменить» (отзыв без последствий, T1d/D-97), потом гаснет, и хост перечитывает списки: вещь
 * уходит из сохранённых, счётчик лотка растёт. При отмене возвращается на место карточка.
 *
 * Таймер живёт здесь, а не у хоста: строка сама знает, когда её пора гасить, а хост только
 * реагирует. Пока идёт отзыв, таймер стоит: иначе строка исчезла бы под пальцем посреди запроса.
 * При reduced motion срок тот же, гаснет без анимации.
 */
export function SentClaimRow({ item, cancelling, onCancel, onExpire, frozen = false }: SentProps) {
  // Колбэк в ref: таймер стартует один раз на монтирование, а хост пересоздаёт onExpire на каждом
  // рендере списка.
  const expireRef = useRef(onExpire);
  useEffect(() => {
    expireRef.current = onExpire;
  }, [onExpire]);

  // Сама строка не гаснет: уход (сжатие с угасанием, соседи подтягиваются) ведёт обёртка
  // `SavedRow`, здесь только срок. Пока идёт отзыв, таймер стоит.
  useEffect(() => {
    if (cancelling || frozen) return;
    const t = setTimeout(() => expireRef.current(item), SENT_ROW_MS);
    return () => clearTimeout(t);
  }, [cancelling, frozen, item]);

  return (
    <View style={styles.sent} accessibilityLiveRegion="polite">
      <View>
        {item.photos[0] ? (
          <Img uri={item.photos[0]} style={styles.sentThumb} recyclingKey={String(item.item_id)} />
        ) : (
          <View style={[styles.sentThumb, styles.photoEmpty]} />
        )}
        {/* Галочка на углу миниатюры, наполовину снаружи, с окантовкой полотном карточки. */}
        <View style={styles.sentCheck}>
          <Ionicons name="checkmark-circle" size={20} color={color.primaryDeep} />
        </View>
      </View>
      <View style={styles.sentBody}>
        <Text style={styles.sentTitle} numberOfLines={1}>
          Заявка отправлена
        </Text>
        <Text style={styles.sentSub} numberOfLines={1}>
          Ждём ответа хозяйки
        </Text>
      </View>
      {cancelling ? (
        <View style={styles.sentCancel}>
          <ActivityIndicator color={color.accentDeep} />
        </View>
      ) : (
        <Pressable
          onPress={() => onCancel(item)}
          accessibilityRole="button"
          accessibilityLabel="Отменить заявку"
          style={({ pressed }) => [styles.sentCancel, pressed && styles.pressed]}
        >
          <Text style={styles.sentCancelText}>Отменить</Text>
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    aspectRatio: 4 / 3,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
    ...shadow.card,
  },
  pressed: { opacity: 0.92 },
  photo: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  // Разобранная вещь: фото приглушено, чип «Отдано» на месте ручки. Сатурацию RN не режет, только
  // прозрачность.
  pointsWrap: { position: 'absolute', top: 14, left: 14, zIndex: 3 },
  vignette: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    width: '100%',
    height: VIGNETTE_H,
    pointerEvents: 'none',
  },
  info: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: 16,
    paddingBottom: 14,
    gap: 9,
    zIndex: 5,
  },
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 10,
  },
  // 18/22, чуть меньше ленты (20/25): рядом стоит залитая кнопка шире контурной ручки, и на 390 с
  // прежним кеглем в две строки не влезало «Джинсовая куртка».
  title: { flexShrink: 1, minWidth: 0, fontFamily: font.bold, fontSize: 18, lineHeight: 22 },
  titleDim: { color: 'rgba(255,255,255,0.8)' },
  // Затемнение недоступной вещи: поверх фото, пилюли и виньетки, под полосой. Штамп в центре.
  scrim: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(0,0,0,0.5)',
    alignItems: 'center',
    justifyContent: 'center',
    // Штамп центрируется по кадру НАД полосой, а не по всей карточке: иначе садится на название.
    paddingBottom: 56,
    // Выше пилюли баллов (zIndex 3): баллы недоступной вещи тоже гаснут. Полоса — ещё выше.
    zIndex: 4,
  },
  stamp: {
    maxWidth: '82%',
    borderWidth: 4,
    borderColor: 'rgba(255,255,255,0.92)',
    borderRadius: radius.md,
    paddingVertical: 7,
    paddingHorizontal: 16,
    backgroundColor: 'rgba(255,255,255,0.12)',
    transform: [{ rotate: '-11deg' }],
  },
  stampText: { fontFamily: font.display, fontSize: 26, letterSpacing: -0.5, color: color.white },
  // Ручка: залитая кнопка высотой 40 (одна высота с «Ответить» и «Выбрать размер», гейт: «три
  // высоты кнопок»). В слоте ручки либо она, либо пусто.
  handle: {
    flexShrink: 0,
    height: 40,
    paddingHorizontal: 14,
    borderRadius: radius.btn,
    alignItems: 'center',
    justifyContent: 'center',
  },
  cta: { backgroundColor: color.primaryDeep },
  ctaPressed: { opacity: 0.85 },
  ctaText: { color: color.onAccent, fontFamily: font.semibold, fontSize: 13 },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  // Маленькая круглая мусорка в правом верхнем углу, на одной линии с пилюлей баллов (top 14);
  // цель касания 32 + hitSlop 8 = 48.
  trash: {
    position: 'absolute',
    right: 14,
    top: 14,
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: 'rgba(0,0,0,0.32)',
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 6,
  },
  trashPressed: { backgroundColor: 'rgba(0,0,0,0.5)' },

  sent: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    padding: 12,
    ...shadow.card,
  },
  sentThumb: { width: 52, height: 64, borderRadius: radius.sm, backgroundColor: color.surfaceSunk },
  sentCheck: {
    position: 'absolute',
    top: -6,
    right: -6,
    borderRadius: 12,
    backgroundColor: color.surface,
  },
  sentBody: { flex: 1, gap: 3 },
  sentTitle: { fontFamily: font.semibold, fontSize: 15, color: color.ink },
  sentSub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
  // Текст-кнопка с целью ≥44: высота задана, ширину набирает паддинг.
  sentCancel: { minHeight: 44, minWidth: 44, paddingHorizontal: 8, justifyContent: 'center' },
  sentCancelText: { fontFamily: font.semibold, fontSize: 14, color: color.accentDeep },
});
