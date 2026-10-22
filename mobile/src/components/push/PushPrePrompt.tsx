import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { forwardRef, useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { PrimerTrigger } from '../../store/push';
import { color, font, space } from '../../theme';
import { Button } from '../ui/Button';

interface Props {
  /** Primary — вызываем системный диалог. */
  onAllow: () => void;
  /** Ghost — «не сейчас». Не терминал: второй шанс возможен, но узкий (store/push). */
  onNotNow: () => void;
  /** Шторку закрыли любым способом, включая свайп. Свайп — тоже ответ, и его надо записать. */
  onDismiss?: () => void;
  busy?: boolean;
  /** Повод показа: у ожидания примерки входа 2.0 свой текст (П1, `08-wave1-spec.md` §3). */
  trigger?: PrimerTrigger;
}

/**
 * Пре-промпт перед системным диалогом уведомлений (D-129, ресёрч §6.5).
 *
 * ЧТО ЗДЕСЬ ПОЧИНЕНО. Прежняя редакция была написана строго под получательницу («Хозяйка вещи
 * отвечает в течение нескольких часов… пришлём, когда она ответит»), а показывалась по входу в
 * сегмент «Сделки» — то есть в первую очередь ОТДАЮЩЕЙ, которая зашла посмотреть свои заявки.
 * Человек читал обещание про чужой ответ, не узнавал свою ситуацию и отказывался; попытка при
 * этом сгорала. Теперь текстов два, и выбирает их роль, с которой человек сюда пришёл.
 *
 * Второе: обещание «отвечает в течение нескольких часов» — это обещание за третье лицо, которое мы
 * не контролируем (правило копирайта §6.7 п.5). Осталась честная формулировка: ответ придёт не
 * сразу и, скорее всего, когда приложение уже закрыто.
 *
 * ПОЧЕМУ ЗДЕСЬ БОЛЬШЕ НЕТ ГАЛКИ СОГЛАСИЯ (владелец, 31.08.2026). Доставка идёт через Google (США)
 * и Apple (США) — это трансграничная передача, и раньше согласие на неё бралось прямо тут,
 * отдельной отметкой: предмет фото-галки зафиксирован дословно как «фотографии». Владелец свёл
 * все трансграничные цели в одну галку на экране регистрации (D-129, «на мой страх и риск»),
 * поэтому к моменту праймера согласие уже дано, а вторая отметка про то же самое стала лишним
 * шагом. Раскрытие про Google и Apple переехало туда, где теперь стоит единственная галка, — в
 * `pd-consent.md` §11.1 и `ConsentScreen`.
 *
 * Шторка после этого делает ровно одно: объясняет, зачем уведомления, и поднимает системный
 * диалог. Это по-прежнему не формальность — на iOS диалог показывается ОДИН раз за установку, и
 * второго шанса объяснить не будет.
 */
export const PushPrePrompt = forwardRef<BottomSheetModal, Props>(function PushPrePrompt(
  { onAllow, onNotNow, onDismiss, busy, trigger },
  ref,
) {
  const insets = useSafeAreaInsets();
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  // ОДИН текст на обе роли (owner 2026-09-02). Раньше их было два, по роли из праймера, и это
  // была ставка на то, что мы угадали, кем человек окажется дальше. Ставка дорогая: на iOS
  // системный диалог показывается ровно ОДИН раз за установку, второго объяснения не будет, а
  // роль к этому моменту известна только по последнему действию — сегодня отдаёт, завтра берёт.
  // Текст, честный для обеих ролей, не может промахнуться по определению.
  const title = 'Позовём, когда будут новости';
  const body =
    'Заявку могут подтвердить не сразу, а твою вещь захотят забрать в любой момент - скорее всего, ' +
    'когда приложение уже закрыто. Пришлём уведомление, чтобы ты не проверяла вручную.';
  // Исключение — ожидание примерки 2.0 (холст `PushAsk`): там один повод и одно обещание, пуш о
  // готовом образе; утренние включаются отдельной строкой на «Сегодня» (П4).
  const tryonWait = trigger === 'onboarding_wait';
  // Волна 5 (холст `PushAskMood`, П2): ожидание коллажа — тот же один повод и одно обещание.
  const moodWait = trigger === 'mood_build';
  const shownTitle = tryonWait
    ? 'Пришлю, когда образ будет готов'
    : moodWait
      ? 'Пришлю, когда коллаж соберётся'
      : title;
  const shownBody = tryonWait
    ? 'Один пуш, когда примерка закончится. Ночью не пишу, тихие часы с 22 до 9.'
    : moodWait
      ? 'Один пуш, когда мудборд будет готов. Приложение можно закрыть.'
      : body;
  // Глагол обязан совпадать с тем, что произойдёт: следом поднимается системный диалог, где
  // разрешение и выдаётся. Заголовок «Уведомления почти включены» и кнопка «Включить
  // уведомления» жили здесь ради режима `consent` (диалога нет, собираем только галку) — режим
  // исчез вместе с отдельным согласием, и оба текста обещали бы теперь не то.

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
      onDismiss={onDismiss}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        {/* Колокольчик был нарисован двумя View — купол и точка, без основания, — и не читался
            как колокольчик (TestFlight 19.08: «иконка не читается, колокольчик не распознан»).
            Берём тот же примитив, что и весь остальной проект (Ionicons, 44 файла), и ту же
            обёртку-диск, что у TgConnectSheet. */}
        <View style={styles.bell}>
          <Ionicons name="notifications-outline" size={26} color={color.accentDeep} />
        </View>
        <Text style={styles.title}>{shownTitle}</Text>
        <Text style={styles.body}>{shownBody}</Text>

        <Button
          label={tryonWait || moodWait ? 'Включить пуши' : 'Разрешить уведомления'}
          onPress={onAllow}
          loading={busy}
          style={styles.cta}
        />
        <Button label="Не сейчас" variant="ghost" onPress={onNotNow} />
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: space.sm, gap: 10, alignItems: 'stretch' },
  // Диск под иконку — та же фигура, что у TgConnectSheet.
  bell: {
    width: 52,
    height: 52,
    borderRadius: 26,
    backgroundColor: color.accentTint,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 2,
  },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted, marginBottom: 4 },
  // Карточка-подложка под галку согласия удалена вместе с самой галкой (D-129, 31.08).
  cta: { marginTop: 4 },
});
