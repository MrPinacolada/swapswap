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

import type { PrimerRole } from '../../store/push';
import { color, font, space } from '../../theme';
import { ConsentCheckbox } from '../consent/ConsentCheckbox';
import { LegalLink } from '../consent/LegalLink';
import { Button } from '../ui/Button';

interface Props {
  /** Роль определяет ОБА текста. Промахнуться ролью здесь дороже, чем кажется: на iOS системный
   *  диалог показывается ровно один раз за установку, и объяснение у нас тоже одно. */
  role: PrimerRole;
  /** Согласие на трансграничную доставку отмечено. Без него кнопка неактивна. */
  consent: boolean;
  onToggleConsent: (next: boolean) => void;
  /** Primary — фиксируем согласие и вызываем системный диалог. */
  onAllow: () => void;
  /** Ghost — «не сейчас». Не терминал: второй шанс возможен, но узкий (store/push). */
  onNotNow: () => void;
  /** Шторку закрыли любым способом, включая свайп. Свайп — тоже ответ, и его надо записать. */
  onDismiss?: () => void;
  busy?: boolean;
  /** Кнопка недоступна. Решение считает `lib/pushPrimerFlow.allowDisabled` — там же, где оно
   *  под тестом; здесь только отрисовка. Пропс необязательный, и дефолт совпадает с правилом
   *  §5.4 («без галки нажать нельзя»), чтобы забытый пропс не открыл кнопку молча. */
  allowDisabled?: boolean;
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
 * ПОЧЕМУ ГАЛКА, А НЕ ПРОСТО КНОПКА. Доставка идёт через Google (США) и Apple (США) — это
 * трансграничная передача, и уведомление в РКН по ней сознательно не подаётся (D-129 п.2, риск
 * владельца). Значит из трёх несущих элементов конструкции остаются два: обезличенный payload и
 * КОНКРЕТНОЕ согласие. Переиспользовать галку «Проверка фото» нельзя — её предмет зафиксирован
 * дословно как «фотографии»; человек, разрешивший отдать фото вещи модератору, не разрешал
 * отдавать Google идентификатор своего устройства. Форма — та же, что у гейта согласий и у
 * `TransBorderConsentHost`: отдельная цель, отдельная галка, не отмеченная заранее (ст. 9 152-ФЗ
 * требует утвердительного действия под каждую цель).
 */
export const PushPrePrompt = forwardRef<BottomSheetModal, Props>(function PushPrePrompt(
  { role, consent, onToggleConsent, onAllow, onNotNow, onDismiss, busy, allowDisabled },
  ref,
) {
  const insets = useSafeAreaInsets();
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  const title = role === 'giver' ? 'Не пропусти заявку' : 'Позовём, когда ответят';
  const body =
    role === 'giver'
      ? 'Когда твою вещь попросят, у тебя будет 6 часов на ответ. Пришлём уведомление: вручную проверять не придётся.'
      : 'Хозяйка вещи отвечает не сразу и, скорее всего, когда приложение уже закрыто. Пришлём уведомление, чтобы ты не проверяла вручную.';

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
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.body}>{body}</Text>

        <View style={styles.card}>
          <ConsentCheckbox
            checked={consent}
            onToggle={onToggleConsent}
            label="Доставка уведомлений"
            sublabel="Чтобы уведомление дошло до телефона, идентификатор устройства и тип события уходят в Google (США) и Apple (США). Имя, текст сообщения и название вещи туда не передаются."
            links={<LegalLink slug="privacy" label="Политика конфиденциальности" />}
          />
        </View>

        <Button
          label="Разрешить уведомления"
          onPress={onAllow}
          disabled={allowDisabled ?? !consent}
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
  // Та же карточка-подложка под согласие, что у TransBorderConsentHost: галка обязана читаться
  // как отдельный блок, а не как третий абзац объяснения.
  card: {
    backgroundColor: color.surface,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: color.line,
    paddingVertical: 4,
    paddingHorizontal: 4,
    marginBottom: 2,
  },
  cta: { marginTop: 4 },
});
