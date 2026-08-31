import { Pressable, StyleSheet, Text, View } from 'react-native';

import { haptics } from '../../lib/haptics';
import { itemFactsLine, itemFactsSpoken } from '../../lib/itemText';
import { photoRecyclingKey } from '../../lib/photoPager';
import { color, font, radius } from '../../theme';
import type { FeedItem } from '../../types/item';
import { Img } from '../ui/Img';

/** Высоты строк меты. Экспортируются, потому что по ним же строится `./FeedCardSkeleton`: пока
 * заглушка и карточка одного размера, приход данных не сдвигает грид под пальцем. Дублировать их
 * числами в двух файлах — значит однажды разъехаться молча. */
export const FEED_CARD_TITLE_LINE = 20;
export const FEED_CARD_FACTS_LINE = 18;
/** Кадр 4:5 — тот же ратио, что у соседнего грида одежды (`ImportFavoritesSheet`). Вещь на
 * ростовом снимке помещается целиком: при 4:3 у неё обрезаны голова и обувь. */
export const FEED_CARD_PHOTO_RATIO = 0.8;

/** Компактная карточка каталога (грид чужого профиля, #41).
 *
 * Форма — «кадр фиксированного ратио + название одной строкой + факты одной строкой», поэтому
 * карточки в ряду равны по высоте ПО ПОСТРОЕНИЮ. Прежние два механизма выравнивания (`flex: 1`
 * на карточке и резерв под вторую строку заголовка) не выравнивали, а оставляли пустоту: первый —
 * полосу `surface` под короткой карточкой, второй — дыру под однословным названием, а названия от
 * нейромодерации именно такие («Джинсы», «Пальто»).
 *
 * Мета — ОДНА строка «р. 44 · почти новое» вместо ряда чипов: внутренняя ширина меты на 360dp —
 * 130pt, а два чипа с их обвязкой просят ~150pt и уезжают в два-три ряда (приём взят из
 * `favorites/FavoriteCard`).
 *
 * Чипа «рядом» здесь НЕТ: расстояние считается от района хозяйки, значит в её профиле оно
 * одинаково на всех вещах — это свойство человека, а не вещи, и в гриде чип двадцать раз повторял
 * одно и то же.
 *
 * Без пилюли баллов (owner, 2026-07-16): в профиле смотрят «что отдаёт человек», решение «беру» с
 * ценой живёт в ленте — здесь цена только шумела поверх фото.
 *
 * `onPress` открывает шторку с кадрами вещи.
 */
export function FeedCard({ item, onPress }: { item: FeedItem; onPress?: () => void }) {
  const facts = itemFactsLine(item.size, item.condition);
  const spoken = itemFactsSpoken(item.size, item.condition);
  return (
    <Pressable
      style={({ pressed }) => [styles.card, pressed ? styles.pressed : null]}
      onPress={onPress}
      // Единственная немая карточка в приложении — была тут: соседи (FavoriteCard, LooksScreen,
      // WardrobeTile) отвечают на палец. Отклик — только прозрачность, без трансформа: тогда и
      // reduce-motion нечего уважать, и вкус тот же, что у соседей.
      onPressIn={onPress ? haptics.tick : undefined}
      disabled={!onPress}
      accessibilityRole="button"
      // Двадцать одинаковых «Джинсы, кнопка» не дают выбрать вещь на слух: факты — часть имени.
      accessibilityLabel={spoken ? `${item.title}, ${spoken}` : item.title}
      // Тап открывает шторку, а не экран: без подсказки это единственное, чего на слух не узнать.
      accessibilityHint={onPress ? 'Откроет карточку вещи' : undefined}
    >
      {/* Фон кадра один и тот же для «нет фото» и «фото ещё летит»: это один смысл, и рисовать
          его двумя разными видами (утопленный прямоугольник vs белая карточка) было незачем. */}
      <View style={styles.photo}>
        <Img
          uri={item.photos[0]}
          style={StyleSheet.absoluteFill}
          // Данные уже приезжают (D-64) и до этой правки не использовались: вместо серого
          // прямоугольника — размытый кадр, а общий с шторкой кэш `expo-image` снимает вторую
          // закачку того же фото при открытии.
          blurhash={item.photo_blurhashes?.[0] ?? null}
          // B-82: ключ идентифицирует ВЕЩЬ. Номера кадра в нём быть не может.
          recyclingKey={photoRecyclingKey(item.id)}
        />
      </View>
      <View style={styles.meta}>
        <Text style={styles.title} numberOfLines={1}>
          {item.title}
        </Text>
        {facts ? (
          <Text style={styles.facts} numberOfLines={1}>
            {facts}
          </Text>
        ) : null}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // Материал — как у самого свежего грида приложения (LooksScreen): волосяная рамка вместо тени.
  // Сетка одинаковых карточек с тенью — прямой Don't в DESIGN.md, а radius.xl (24) — радиус
  // полноэкранных поверхностей, на карточке 154dp он самый большой в системе.
  card: {
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    overflow: 'hidden',
  },
  pressed: { opacity: 0.9 },
  photo: { width: '100%', aspectRatio: FEED_CARD_PHOTO_RATIO, backgroundColor: color.surfaceSunk },
  meta: { paddingHorizontal: 12, paddingTop: 10, paddingBottom: 12, gap: 4 },
  // Вес живёт в ФАЙЛЕ шрифта (см. theme.ts): числовой вес RN отрисовал бы системным SF Pro /
  // Roboto посреди экрана, набранного Golos.
  title: { fontFamily: font.semibold, fontSize: 15, lineHeight: FEED_CARD_TITLE_LINE, color: color.ink },
  facts: { fontFamily: font.regular, fontSize: 13, lineHeight: FEED_CARD_FACTS_LINE, color: color.muted },
});
