import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Image } from 'expo-image';

import { haptics } from '../../lib/haptics';
import { artOf } from '../../lib/stackArts';
import { color, font } from '../../theme';

interface Props {
  label: string;
  /** null = плитка-действие «+» (создать полку) — без счётчика. */
  count: number | null;
  /** D-95: шкаф «открыт». Рисунок не меняется — открытую полку видно по раскрытому списку вещей
   *  под комодом; здесь состояние живёт только для скринридера. */
  open?: boolean;
  onPress: () => void;
  /** D-95 edit mode: лонгтап включает режим перестановки комода. */
  onLongPress?: () => void;
  /** D-101: id картинки-стопки. Неизвестный/пустой → «Малина». Проп называется `colorway`,
   *  потому что так зовётся поле в API (`drawer_colors`) — переименование контракта ради
   *  косметики стоило бы миграции на сервере. */
  colorway?: string | null;
  /** D-99: в режиме редактирования счётчик скрыт — там расставляют шкафы, а не считают вещи. */
  editing?: boolean;
}

/**
 * D-101 «Стопка» (owner 2026-08-16: «а сможешь нарисовать стопки вещей вместо шкафов?»):
 * плитка шкафа — сложенная стопка одежды, а не мебель.
 *
 * ПОЧЕМУ СТОПКУ ПРОЩЕ СДЕЛАТЬ ВЗРОСЛОЙ, ЧЕМ МЕБЕЛЬ. Рисунок мебели заворачивали четыре раза, и
 * дизайн-панель (D-100) назвала девять механик детскости; половина из них — врождённые беды
 * именно предметной иллюстрации: наивная перспектива, круглые ручки-«глазки», симметрия
 * кукольного домика, обводка-раскраска. У стопки их нет ПО ПОСТРОЕНИЮ: горизонтальные мягкие
 * полосы, ни одной линии перспективы, никакой фурнитуры. Плюс мебель в приложении про одежду
 * конкурировала с фотографиями вещей на том же экране — стопка говорит с ними одним языком.
 *
 * САМ РИСУНОК ЗДЕСЬ БОЛЬШЕ НЕ ЖИВЁТ (owner 2026-08-17). Две попытки нарисовать ткань кодом дали
 * сначала книги, потом «колбаски»; теперь плитка показывает готовую иллюстрацию из
 * `lib/stackArts` — там же разобрано, что за это заплачено.
 *
 * ЦИФРЫ В КАРТИНКЕ НЕТ: счётчик — типографикой в подписи («Обувь · 3»). Бейдж-пузырь на рисунке
 * был самым громким детским сигналом прошлых версий, возвращать его нельзя.
 *
 * ПУСТАЯ ПОЛКА — приглушением, а не другой картинкой: набор иллюстраций фиксированный, а
 * «пусто» обязано читаться на любой из них одинаково.
 */
export function WardrobeDrawerTile({
  label,
  count,
  open = false,
  onPress,
  onLongPress,
  colorway,
  editing = false,
}: Props) {
  const create = count == null;
  const art = artOf(colorway);
  const empty = count === 0;

  return (
    <Pressable
      onPress={() => {
        haptics.tick();
        onPress();
      }}
      onLongPress={
        onLongPress
          ? () => {
              haptics.tick();
              onLongPress();
            }
          : undefined
      }
      style={styles.tile}
      accessibilityRole="button"
      accessibilityState={create ? undefined : { expanded: open }}
      accessibilityLabel={create ? 'Свой шкаф' : `${label}, вещей: ${count}`}
    >
      <View style={styles.art}>
        {create ? (
          <CreateGhost />
        ) : (
          // Иллюстрация — SVG-файл: внутри полторы-две тысячи контуров, поэтому растрируем ОДИН
          // раз и держим битмап в памяти (`cachePolicy`), иначе каждый ре-рендер комода платил бы
          // за разбор вектора заново. Рендерит expo-image (SVG поддержан нативно) — новой
          // зависимости нет, react-native-svg потребовал бы сборки и убил бы OTA.
          <Image
            source={art.source}
            style={[styles.svg, empty && styles.svgEmpty]}
            contentFit="contain"
            transition={0}
            cachePolicy="memory-disk"
          />
        )}
      </View>
      <Text style={styles.caption} numberOfLines={1}>
        {create ? 'Свой шкаф' : label}
        {/* Счётчик — типографикой в подписи, а не бейджем на картинке (см. докстринг).
            В режиме редактирования его нет: там расставляют шкафы, а не считают вещи. */}
        {!create && !editing && count != null && count > 0 ? (
          <Text style={styles.captionCount}> · {count}</Text>
        ) : null}
      </Text>
    </Pressable>
  );
}

/** «+»: пунктирный след стопки — «здесь встанет ещё одна», а не пустая кнопка. */
function CreateGhost() {
  return (
    <View style={styles.ghost}>
      <Ionicons name="add" size={24} color={color.primaryDeep} />
    </View>
  );
}

const styles = StyleSheet.create({
  tile: { width: '100%', gap: 6 },
  // Арт-область: НИ фона, НИ радиуса, НИ канта, НИ overflow — зеркалит плитку вещи
  // (WardrobeTile.photoArea): «земля» выглядывает намеренно.
  art: { width: '100%', aspectRatio: 1 },
  svg: { width: '100%', height: '100%' },
  // Пустая полка: рисунок отступает на задний план, но остаётся опознаваемым.
  svgEmpty: { opacity: 0.4 },
  ghost: {
    position: 'absolute',
    top: '42%',
    left: '19%',
    width: '62%',
    height: '44%',
    borderRadius: 4,
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: color.primarySoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Подпись — тем же голосом, что подпись вещи в гриде (12pt, по центру).
  caption: {
    fontFamily: font.medium,
    fontSize: 12,
    color: color.ink,
    paddingHorizontal: 2,
    textAlign: 'center',
  },
  captionCount: { color: color.muted },
});
