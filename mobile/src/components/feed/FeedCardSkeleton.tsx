import { PixelRatio, StyleSheet, View } from 'react-native';

import { color, radius } from '../../theme';
import { Skeleton } from '../ui/Skeleton';
import { FEED_CARD_FACTS_LINE, FEED_CARD_PHOTO_RATIO, FEED_CARD_TITLE_LINE } from './FeedCard';

/**
 * B-86: заглушка карточки грида, снятая с ТЕКУЩЕЙ формы `./FeedCard` — кадр 4:5, название одной
 * строкой, факты одной строкой. Совпадение формы здесь не косметика: пока скелетон и карточка
 * одного размера, приход данных не сдвигает грид под пальцем, и человек не промахивается по вещи,
 * которую только что видел.
 *
 * B-88: размеры берутся из констант карточки, а не переписываются числами. Прошлая редакция
 * повторяла форму 4:3 с резервом под две строки заголовка, и редизайн карточки её осиротил —
 * заглушка молча стала выше содержимого.
 *
 * Раньше на этом месте крутился один спиннер по центру экрана: он честно говорил «ждём», но не
 * говорил ЧЕГО ждём и сколько это будет занимать места.
 */
export function FeedCardSkeleton() {
  // Строки текста растут вместе с системным шрифтом (RN умножает lineHeight на fontScale), а
  // числовой резерв заглушки сам по себе — нет. Без этого при 130% заглушка ниже карточки, и
  // грид дёргается ровно там, где заглушка и стоит, чтобы этого не было.
  const scale = PixelRatio.getFontScale();
  return (
    <View style={styles.card}>
      <View style={styles.photo}>
        {/* `height: '100%'` в style перекрывает числовую высоту примитива — соотношение сторон
            держит обёртка, как и в самой карточке. */}
        <Skeleton width="100%" rounded={0} style={styles.photoFill} />
      </View>
      <View style={styles.meta}>
        <View style={[styles.line, { height: FEED_CARD_TITLE_LINE * scale }]}>
          <Skeleton width="78%" height={13} rounded={6} />
        </View>
        <View style={[styles.line, { height: FEED_CARD_FACTS_LINE * scale }]}>
          <Skeleton width="52%" height={11} rounded={6} />
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    overflow: 'hidden',
  },
  // Фон кадра здесь НЕ `surfaceSunk`: пульс заглушки того же цвета на нём был бы не виден.
  photo: { width: '100%', aspectRatio: FEED_CARD_PHOTO_RATIO },
  photoFill: { height: '100%' },
  meta: { paddingHorizontal: 12, paddingTop: 10, paddingBottom: 12, gap: 4 },
  // Полоска стоит по центру строки текста, которую она замещает: высота строки — резерв, сама
  // полоска тоньше, иначе заглушка читается тяжелее набора.
  line: { justifyContent: 'center' },
});
