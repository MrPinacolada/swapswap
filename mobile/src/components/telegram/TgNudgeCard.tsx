import { Ionicons } from '@expo/vector-icons';
import { Platform, StyleSheet, Text, View } from 'react-native';

import { FEED_CARD_POLAROID } from '../../lib/feedCard';
import { color, font, radius, shadow } from '../../theme';
import { CARD_INFO_PAD } from '../feed/CardChrome';
import { Button } from '../ui/Button';

/**
 * D-55 PR-M1: лицо карточки «подключи Telegram» в колоде ленты (только iOS: на Android касса в
 * приложении и в бота не зовём, D-171).
 *
 * С 2026-10-01 это ТОЛЬКО лицо. Жест, стопка, передача наверх и штамп «ПОЗЖЕ» живут в колоде
 * (`SwipeDeck`, `PromoCard`): нудж лежит в стопке как вещь, дышит сзади и поднимается той же
 * передачей (owner: «нужно сделать карточку напоминалку про бота именно карточкой», TECHDEBT
 * T-11). Раньше у него был свой пан поверх колоды, и он «как будто не лежал в колоде».
 *
 * ЧЕГО ОНА НАМЕРЕННО НЕ ДЕЛАЕТ: свайп вправо не подключает бота. Оба направления значат
 * «позже». Подключение — согласие на передачу данных за рубеж (D-73), а согласие не получить
 * смахиванием пальца: только тапом по кнопке, после которого человек ещё раз видит текст про
 * трансбордер в диалоге.
 *
 * Ссылки «Позже» внутри больше нет (impeccable 2026-10-01): это грамматика диалога, а «позже» уже
 * значат свайп и обе кнопки под колодой; на высоте кругов ✕/♥ она читалась третьей кнопкой ряда.
 */
export function TgNudgeCard({ onConnect }: { onConnect: () => void }) {
  return (
    <View style={styles.card}>
      <View style={styles.art}>
        <View style={styles.iconWrap}>
          <Ionicons name="paper-plane" size={34} color={color.accentDeep} />
        </View>
      </View>

      <View style={[styles.body, FEED_CARD_POLAROID && styles.bodyPolaroid]}>
        <Text style={styles.title}>Не пропусти свою вещь</Text>
        {/* Обещать «когда тебя выберут» и «ответят в сделке» — НЕПРАВДА: бот умеет ровно две
            нотификации, notify_credited и notify_no_credits (backend/app/services/
            tg_bot_service.py). Тот же текст правился в TgConnectSheet 21.08. */}
        <Text style={styles.text} numberOfLines={3}>
          Подключи Telegram: напишем, когда зачислится пополнение или закончатся примерки. И сразу
          подарим +2 примерки.
        </Text>
        <Button label="Подключить Telegram" onPress={onConnect} style={styles.cta} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  // Оболочка один в один с карточкой вещи (`SwipeCard.card`): радиус, фон, тень.
  card: {
    flex: 1,
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.surface,
    ...shadow.float,
    // Android: без тени, как у вещи — сзади серая тень вылезала бы полосой под верхней карточкой.
    ...(Platform.OS === 'android' ? { elevation: 0 } : null),
  },
  // Верх карточки живёт по законам фото у вещи: занимает основную площадь и держит взгляд.
  art: {
    flex: 1,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  iconWrap: {
    width: 84,
    height: 84,
    borderRadius: 42,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Низ — как инфо-полоса вещи: поля CARD_INFO_PAD и 46 снизу, на которые заходят круги ✕/♥.
  body: { paddingHorizontal: CARD_INFO_PAD, paddingTop: 18, paddingBottom: 46, gap: 8 },
  bodyPolaroid: { paddingBottom: 18 },
  // Golos, как название вещи: Unbounded по DESIGN.md только для вордмарка и чисел.
  title: { fontFamily: font.bold, fontSize: 20, lineHeight: 25, color: color.ink },
  text: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  cta: { alignSelf: 'stretch', marginTop: 6 },
});
