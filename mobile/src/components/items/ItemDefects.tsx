import { StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';
import { itemDefectsContent } from './defectsBlock';

interface Props {
  flags: readonly string[] | null | undefined;
  note: string | null | undefined;
}

/**
 * B-84: изъяны вещи (чипы дефектов + примечание к состоянию) в шторке. Один компонент на все три
 * шторки — избранного, вещи из чужого профиля и сделки. Правило «показывать или молчать» живёт
 * рядом, в `./defectsBlock` (под тестом; отдельным файлом ещё и потому, что на macOS
 * `ItemDefects.ts` и `ItemDefects.tsx` — одно и то же имя для резолвера).
 *
 * ПОЧЕМУ НЕ СКОПИРОВАН БЛОК ИЗ ЛЕНТЫ ДОСЛОВНО. В `SwipeCard` этот же блок лежит ПОВЕРХ ФОТО:
 * фактические чипы там светло-полупрозрачные (`rgba(255,255,255,0.22)`), а чипы изъянов —
 * тёмно-полупрозрачные (`rgba(0,0,0,0.32)`), то есть отличаются от соседей инверсией относительно
 * фона, а не цветом-предупреждением. Перенести значения буквально нельзя: на светлой шторке
 * `rgba(0,0,0,0.32)` даёт серую пилюлю, и белый текст на ней проваливает контраст (~2.5:1 при норме
 * 4.5). Поэтому переносится ОТНОШЕНИЕ, а не цифры: чип изъяна — самый контрастный сосед в ряду
 * фактов. Геометрия и шрифт при этом взяты из ленты один в один: радиус-пилюля, паддинги 4/11,
 * 12px medium — на ступень мельче фактических чипов, стоящих строкой выше (13px).
 *
 * ПОЧЕМУ НЕ КРАСНЫЙ. «Катышки» — это факт о вещи, а не ошибка и не опасность; `danger` в проекте
 * занят деструктивными действиями (блокировка, D-63), зелёный — «отдаю», роза — «беру» (DESIGN.md).
 * Нейтральный максимальный контраст говорит «прочитай меня» и не приписывает вещи приговор: голос
 * подписей нарочно безоценочный (`defectLabel` в lib/itemText).
 *
 * ПРИМЕЧАНИЕ НЕ ОБРЕЗАЕТСЯ. В ленте у него `numberOfLines={1}` — там нет места. В шторке место
 * есть, и обрезать его тут значило бы повторить исходный баг в мелком масштабе: человек открывает
 * шторку ИМЕННО чтобы дочитать то, что на карточке не поместилось.
 */
export function ItemDefects({ flags, note }: Props) {
  const content = itemDefectsContent({ flags, note });
  if (content == null) return null;

  return (
    <View style={styles.root}>
      {content.chips.length > 0 ? (
        <View style={styles.row}>
          {content.chips.map((label) => (
            <View key={label} style={styles.chip}>
              <Text style={styles.chipText}>{label}</Text>
            </View>
          ))}
        </View>
      ) : null}
      {content.note != null ? <Text style={styles.note}>{content.note}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  // gap 10 — тот же внутренний шаг, что у блока фактов на карточке ленты (`SwipeCard.info`).
  root: { gap: 10 },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    backgroundColor: color.ink,
    borderRadius: radius.pill,
    paddingVertical: 4,
    paddingHorizontal: 11,
  },
  // Белым по ink — 14:1. Размер и начертание — как в ленте (12 / medium), на ступень тише
  // фактических чипов рядом (13 / medium): изъян дочитывают после того, что это за вещь.
  chipText: { color: color.white, fontSize: 12, fontFamily: font.medium },
  note: { color: color.ink, fontSize: 13, lineHeight: 19, fontFamily: font.regular },
});
