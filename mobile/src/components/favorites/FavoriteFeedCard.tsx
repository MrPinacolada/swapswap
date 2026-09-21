import { Ionicons } from '@expo/vector-icons';
import { memo, useEffect, useRef } from 'react';
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { priceDropLabel, SOLD_OUT_STAMP } from '../../lib/favoriteEntries';
import { pointsLabel } from '../../lib/format';
import { cardBand, cardPhotoPosition, glassPlan } from '../../lib/glassBand';
import type { GlassPicture } from '../../lib/glassBand';
import { conditionLabel, defectChips, distanceLabel, sizeChipLabel } from '../../lib/itemText';
import { CARD_CHIP_MAX_FONT_SCALE } from '../../lib/narrowLayout';
import {
  priceLabel,
  productBlurhashes,
  productPicture,
  productRecyclingKey,
} from '../../lib/shopCard';
import { SHOP_FEED } from '../../lib/shopFeed';
import { color, font, radius, shadow } from '../../theme';
import type { FavoriteItem, FavoriteProduct, FavoriteState } from '../../types/favorite';
import type { ShopStoreBrief } from '../../types/shop';
import { BAND, chromeStyles, StoreLogo } from '../feed/CardChrome';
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

/**
 * Что на карточке (D-0.36, экран 17: вещи и товары одним списком). Вещь можно не помечать —
 * все прежние вызовы `item={item}` остаются как есть; товар обязан прийти с `kind="product"`.
 * Союз пропсов по образцу `CardChrome` / `SwipeCard`, потому что карточка одна: в спеке §2.3
 * сохранённый товар и сохранённая вещь отличаются пилюлей, чипом и ручкой, а не разметкой.
 */
type Props =
  | {
      kind?: 'item';
      item: FavoriteItem;
      product?: undefined;
      /** Тап по карточке (фото, полоса) → шторка вещи с картой и профилем, как раньше. */
      onPress: (item: FavoriteItem) => void;
      /** «Хочу забрать» из полосы, минуя шторку (favorites-2026-09-15 §5 п. 2, прецедент:
       *  корешок в ленте D-133). Только для `state === 'available'`. */
      onRequest: (item: FavoriteItem) => void;
      /** Мусорка в правом верхнем углу каждой карточки (owner 2026-09-16): убрать из
       *  сохранённых одним тапом, без похода в шторку. Без подтверждения, как «Убрать» в шторке:
       *  возврат это свайп вправо в ленте. */
      onRemove: (item: FavoriteItem) => void;
    }
  | {
      kind: 'product';
      product: FavoriteProduct;
      item?: undefined;
      /** Тап по карточке и ручка «Смотреть» ведут в одно место — экран товара (12) с
       *  `saved: true`. Заявок, баллов и шторок у товара нет (§0). */
      onPress: (product: FavoriteProduct) => void;
      onRequest?: undefined;
      onRemove: (product: FavoriteProduct) => void;
    };

/** Всё, что карточка знает о своём предмете, в одной форме для вещи и товара (приём
 *  `CardChrome.ChromeSubject`). */
interface CardSubject {
  title: string;
  photo: string | null;
  /** Ключ ресайкла expo-image: один битмап на предмет во всех местах, где он показан. */
  recyclingKey: string;
  /** Серверная пред-размытая полоса кадра (есть только у товара); `null` → заливка по blurhash'у. */
  picture: GlassPicture | null;
  blurhash: string | null;
  pill: { kind: 'points' | 'price'; label: string };
  /** Штамп поперёк кадра: состояние вещи или «РАСПРОДАНО» у товара; `null` — кадр чистый. */
  stamp: string | null;
  /** Подпись ручки в полосе; `null` — ручки нет (вещь занята, товар распродан). */
  cta: string | null;
  ctaHint: string;
  facts: string[];
  defects: string[];
  /** Чип магазина на месте чипа фактов (товар). */
  store: ShopStoreBrief | null;
  /** «Дешевле на 500 ₽» (D-0.25, без зачёркнутой цены). */
  priceDrop: string | null;
}

function itemSubject(item: FavoriteItem): CardSubject {
  const defects = defectChips(item.defect_flags ?? []);
  // B-80: решение «показывать ли размер» живёт в lib/itemText — им же пользуется карточка ленты.
  const sizeLabel = sizeChipLabel(item.size);
  const conditionText = item.condition ? conditionLabel[item.condition] : null;
  // B-45: distance only for a neighbouring area — «твой город» (own) is redundant.
  const neighborText =
    item.distance_bucket === 'neighbor' ? distanceLabel[item.distance_bucket] : null;
  return {
    title: item.title,
    photo: item.photos[0] ?? null,
    recyclingKey: String(item.item_id),
    // Серверной полосы у вещи нет: стекло заливается цветом кадра (или скримом, пока blurhash
    // не приезжает — `FavoriteItem.photo_blurhashes` необязательное).
    picture: null,
    blurhash: item.photo_blurhashes?.[0] ?? null,
    pill: { kind: 'points', label: pointsLabel(item.price_points) },
    stamp: STAMP[item.state] ?? null,
    cta: item.state === 'available' ? 'Хочу забрать' : null,
    ctaHint: `Хочу забрать «${item.title}»`,
    facts: [sizeLabel, conditionText, neighborText].filter((v): v is string => v != null),
    defects,
    store: null,
    priceDrop: null,
  };
}

function productSubject(product: FavoriteProduct): CardSubject {
  return {
    title: product.title,
    photo: product.pictures[0] ?? null,
    recyclingKey: productRecyclingKey(product.id),
    picture: productPicture(product, 0),
    blurhash: productBlurhashes(product)[0] ?? null,
    // Только финальная цена, графитом (D-0.25): зачёркнутой в контракте карточки нет.
    pill: { kind: 'price', label: priceLabel(product) },
    // Пропавший товар: штамп той же грамматики, что «ЗАНЯТО» у вещи (D-147).
    stamp: product.sold_out ? SOLD_OUT_STAMP : null,
    // Распроданного смотреть незачем: ручка гаснет, строка и мусорка остаются (спек §2.3).
    cta: product.sold_out ? null : 'Смотреть',
    ctaHint: `Смотреть «${product.title}»`,
    // У товара изъянов не бывает (это не б/у), а факты вещи заменяет чип магазина.
    facts: [],
    defects: [],
    store: product.store,
    priceDrop: priceDropLabel(product),
  };
}

/**
 * Сохранённая вещь = карточка ленты 4:3 (favorites-2026-09-15 §4в): фото под скруглением 24,
 * пилюля баллов слева сверху, виньетка и тёмная полоса снизу с названием и чипами размера,
 * состояния и изъянов (B-84). Фурнитура та же, что в ленте (`chromeStyles`, `BAND.dark`), с одной
 * заменой: контурная ручка «Подробнее» стала залитой «Хочу забрать», потому что здесь тап
 * занимает баллы, а не открывает. Имя владелицы из полосы ушло в шторку (гейт impeccable: режется
 * уже на 390).
 *
 * D-0.36 (экран 17): той же карточкой рисуется сохранённый ТОВАР (`kind="product"`) — пилюля цены
 * графитом вместо баллов розой, чип магазина вместо чипов фактов, ручка «Смотреть» вместо «Хочу
 * забрать», штамп «РАСПРОДАНО» у пропавшего и чип «Дешевле на N ₽» при снижении цены. Разметка
 * одна: в спеке товар и вещь в избранном лежат вперемешку, и разные карточки читались бы как
 * разные списки.
 *
 * Кнопка — Pressable внутри Pressable-карточки: ответчик касания достаётся внутреннему, тап по ней
 * шторку не открывает.
 */
function FavoriteFeedCardBase(props: Props) {
  const subject = props.kind === 'product' ? productSubject(props.product) : itemSubject(props.item);
  const { picture, blurhash, stamp } = subject;
  // Стекло (SHOP_FEED): тема по цвету заливки первого кадра — серверной полосы (товар) или
  // blurhash'а. Без полосы и без хэша заливка скримом, тёмная.
  const band = SHOP_FEED ? BAND[glassPlan(picture, blurhash).theme] : BAND.dark;
  // Колбэки союза разворачиваются здесь, чтобы ниже в разметке был один вызов на действие.
  const open = (): void =>
    props.kind === 'product' ? props.onPress(props.product) : props.onPress(props.item);
  const act = (): void =>
    props.kind === 'product' ? props.onPress(props.product) : props.onRequest(props.item);
  const remove = (): void =>
    props.kind === 'product' ? props.onRemove(props.product) : props.onRemove(props.item);

  return (
    <Pressable
      style={({ pressed }) => [styles.card, pressed && styles.pressed]}
      onPress={open}
      accessibilityRole="button"
      accessibilityLabel={`Открыть «${subject.title}»`}
    >
      {subject.photo ? (
        <Img
          uri={subject.photo}
          style={styles.photo}
          recyclingKey={subject.recyclingKey}
          blurhash={blurhash}
          // D-0.20: под флагом кроп сверху, как в ленте; без флага центр, как сегодня.
          contentPosition={cardPhotoPosition()}
        />
      ) : (
        <View style={[styles.photo, styles.photoEmpty]} />
      )}

      <View style={styles.pointsWrap} pointerEvents="none">
        {/* Пилюля: баллы розой у вещи, цена графитом у товара (материал «настоящие деньги»,
            обход §7) — те же метрики, что на карточке ленты. */}
        <View style={[chromeStyles.pointsPill, subject.pill.kind === 'price' && chromeStyles.pricePill]}>
          <Text
            style={chromeStyles.pointsText}
            numberOfLines={1}
            maxFontSizeMultiplier={CARD_CHIP_MAX_FONT_SCALE}
          >
            {subject.pill.label}
          </Text>
        </View>
      </View>

      {cardBand() === 'glass' ? (
        // D-0.20: та же полоса, что на карточке ленты. У вещи серверной полосы нет → заливка
        // цветом кадра (или скримом, пока blurhash не приезжает). Ниже скрима штампа (zIndex 4).
        <GlassBand picture={picture} blurhash={blurhash} recyclingKey={`favorite-${subject.recyclingKey}`} />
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
            {subject.title}
          </Text>
          {subject.cta != null ? (
            <Pressable
              onPress={act}
              accessibilityRole="button"
              accessibilityLabel={subject.ctaHint}
              style={({ pressed }) => [styles.handle, styles.cta, pressed && styles.ctaPressed]}
            >
              <Text style={styles.ctaText} numberOfLines={1}>
                {subject.cta}
              </Text>
            </Pressable>
          ) : null}
        </View>
        {subject.store != null ||
        subject.priceDrop != null ||
        subject.facts.length > 0 ||
        subject.defects.length > 0 ? (
          <View style={styles.chipRow}>
            {/* Товар: чип магазина на месте чипов фактов — та же белая пилюля и квадратный
                логотип 20, что на карточке ленты (обход §7). */}
            {subject.store != null ? (
              <View style={chromeStyles.ownerChip}>
                <StoreLogo store={subject.store} />
                <Text style={chromeStyles.ownerName} numberOfLines={1}>
                  {subject.store.name}
                </Text>
              </View>
            ) : null}
            {subject.facts.map((label) => (
              <View key={label} style={[chromeStyles.chip, band.chip]}>
                <Text style={[chromeStyles.chipText, band.chipText]}>{label}</Text>
              </View>
            ))}
            {/* D-0.25: цена упала с момента сохранения. Чип розой на светлом, без зачёркнутой
                цены: старой цены на экране быть не должно. */}
            {subject.priceDrop != null ? (
              <View style={styles.dropChip}>
                <Text style={styles.dropText} numberOfLines={1}>
                  {subject.priceDrop}
                </Text>
              </View>
            ) : null}
            {/* B-84 «изъяны до решения»: «Хочу забрать» нажимают отсюда, значит изъяны обязаны
                стоять здесь же, а не только в шторке. */}
            {subject.defects.map((label) => (
              <View key={label} style={[chromeStyles.defectChip, band.defectChip]}>
                <Text style={[chromeStyles.defectText, band.defectText]}>{label}</Text>
              </View>
            ))}
          </View>
        ) : null}
      </View>
      {/* Мусорка на КАЖДОЙ карточке, в правом верхнем углу (owner 2026-09-16: «иначе из
          избранного никак нельзя что-то удалить»). Материал чипа изъянов: 32 % чёрного читается и
          на светлом кадре, где 22 % белого пропадает; над скримом штампа (zIndex 6). У
          распроданного товара она единственное действие — поэтому от штампа не гаснет. */}
      <Pressable
        onPress={remove}
        hitSlop={8}
        accessibilityRole="button"
        accessibilityLabel={`Убрать «${subject.title}» из сохранённых`}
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
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, alignItems: 'center' },
  // «Дешевле на N ₽» (D-0.25): светлая роза с глубокой розой в тексте — единственное «хорошее
  // событие» на карточке товара, и оно обязано читаться в обеих темах полосы, а не растворяться
  // в 22 % белого вместе с фактами. Метрики чипа фактов.
  dropChip: {
    borderRadius: radius.pill,
    paddingTop: 3.5,
    paddingBottom: 6.5,
    paddingHorizontal: 12,
    backgroundColor: color.accentTint,
    flexShrink: 1,
  },
  dropText: {
    fontSize: 13,
    fontFamily: font.semibold,
    color: color.accentDeep,
    includeFontPadding: false,
    flexShrink: 1,
  },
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
