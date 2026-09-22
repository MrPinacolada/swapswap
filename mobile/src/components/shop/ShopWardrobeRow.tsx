import { Ionicons } from '@expo/vector-icons';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { SHOP_WARDROBE_COPY } from '../../lib/shopWardrobe';
import type { ShopWardrobeRowState } from '../../lib/shopWardrobe';
import { color, font, radius } from '../../theme';

interface Props {
  /** Состояние из `shopWardrobeRowState` — единственное правило (см. `lib/shopWardrobe`). */
  state: ShopWardrobeRowState;
  /** Один обработчик на оба направления: экран сам решает, добавляет он или убирает. */
  onPress: () => void;
}

/**
 * D-0.47 «В гардероб» на экране товара (владелец 22.09: добавлять можно сразу, до покупки).
 *
 * ПОЧЕМУ ЭТО СТРОКА, А НЕ КНОПКА. На экране товара уже есть главный призыв — «В магазин» в доке,
 * залитый графитом на 56 pt, и это наш доход. Вторая залитая кнопка сделала бы их сиблингами и
 * разорвала иерархию ровно там, где она нам дороже всего; пилюля в шапке рядом с сердцем осталась
 * бы без подписи, а «добавить в гардероб» без слов не читается. Утопленная строка с круглой
 * иконкой — материал, который этот экран уже носит (строка магазина ниже сделана из него же), и
 * смысловой класс «видимый, но не доминирующий», принятый владельцем ещё в шторке вещи
 * (`WardrobeItemSheet`, 2026-08-19). Итог: на экране ровно одна залитая кнопка, а не три.
 *
 * ПОЧЕМУ НЕ `wardrobe/WardrobeSaveRow`. Метрики, материал и глифы здесь скопированы с него
 * НАМЕРЕННО — одно действие обязано выглядеть одинаково везде. Разошлись они в одном: там
 * «в гардеробе» это СТАТУС (вещь ленты из шкафа так не убирают, и строка перестаёт быть кнопкой),
 * здесь владелец просил повторный тап как снятие. Подменять состояние общего компонента ради
 * третьего вызывающего значило бы сломать правило, на котором он стоит.
 */
export function ShopWardrobeRow({ state, onPress }: Props) {
  if (state === 'hidden') return null;

  const on = state === 'in';
  const busy = state === 'busy';
  return (
    <Pressable
      style={({ pressed }) => [styles.row, pressed && !busy ? styles.pressed : null]}
      onPress={onPress}
      disabled={busy}
      accessibilityRole="button"
      accessibilityLabel={on ? SHOP_WARDROBE_COPY.inA11y : SHOP_WARDROBE_COPY.addA11y}
      accessibilityState={{ selected: on, disabled: busy, busy }}
    >
      <View style={[styles.icon, on ? styles.iconOn : null]}>
        <Ionicons
          name={on ? 'checkmark' : 'file-tray-stacked-outline'}
          size={18}
          color={color.primaryDeep}
        />
      </View>
      <View style={styles.label}>
        <Text style={styles.title} numberOfLines={1}>
          {on ? SHOP_WARDROBE_COPY.inTitle : SHOP_WARDROBE_COPY.addTitle}
        </Text>
        <Text style={styles.sub} numberOfLines={1}>
          {on ? SHOP_WARDROBE_COPY.inSub : SHOP_WARDROBE_COPY.addSub}
        </Text>
      </View>
      {/* Индикатор занимает место трейлинга только на время запроса: шеврона тут нет сознательно —
          строка ничего не открывает, а шеврон обещает переход. */}
      {busy ? <ActivityIndicator color={color.muted} /> : null}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  // Метрики строки магазина с ЭТОГО ЖЕ экрана, один в один (владелец 22.09: «раздут»): два
  // утопленных блока подряд обязаны читаться как один ряд, а не как два разных материала.
  // Цель касания всё равно больше 44: 12 + 36 + 12.
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md - 2,
    paddingVertical: 12,
    paddingLeft: 14,
    paddingRight: 10,
  },
  pressed: { opacity: 0.85 },
  icon: {
    width: 36,
    height: 36,
    borderRadius: 18,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.surface,
  },
  // Добавлено: кружок тонируется розой. Состояние не держится ОДНИМ цветом — его несут ещё глиф
  // (галочка вместо лотка) и оба текста; тон тут только помогает поймать строку взглядом.
  iconOn: { backgroundColor: color.accentTint },
  label: { flex: 1, minWidth: 0 },
  // Те же кегли, что у строки магазина ниже: 15/18 и 13/16.
  title: { fontFamily: font.semibold, fontSize: 15, lineHeight: 18, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 13, lineHeight: 16, color: color.muted },
});
