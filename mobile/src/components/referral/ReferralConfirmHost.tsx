import { Ionicons } from '@expo/vector-icons';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { confirmReferral, declineReferral, getPendingReferral } from '../../api/referrals';
import {
  hasPendingReferral,
  pendingReferrerName,
  referralCallFor,
  referralPromptBody,
  referralPromptTitle,
  shouldFetchPendingReferral,
  type ReferralPromptExit,
} from '../../lib/referral';
import { useAuth } from '../../store/auth';
import { fullScreenBusy, onFullScreenFree } from '../../store/fullScreen';
import { useOnboarding } from '../../store/onboarding';
import { useReferralPrompt } from '../../store/referralPrompt';
import { useToast } from '../../store/toast';
import { color, font, radius, space, type as textStyle } from '../../theme';
import { Button } from '../ui/Button';

/**
 * «N зовёт тебя в SWAP» — вопрос при первом запуске после верификации (D-132 §7).
 *
 * ПОЧЕМУ ЭТОТ ЭКРАН ВООБЩЕ ЕСТЬ. Номер на лендинге вводит кто угодно, в том числе по ошибке и
 * злонамеренно. Мы не действуем на основании непроверенного ввода: связь становится настоящей
 * только тогда, когда владелец номера пришёл сам и подтвердил её нашим же обычным входом. Это
 * единственное место, где чужой номер можно поймать.
 *
 * ⚠️ МОЛЧАНИЕ НЕ ЗНАЧИТ СОГЛАСИЕ (инвариант 2 спеки). Закрыл шторку крестиком, тапнул мимо, нажал
 * «назад», вышел из аккаунта — не отправляется НИЧЕГО, и начисления не происходит. Единственные
 * два пути к сети — два явных нажатия, и оба проходят через `referralCallFor` (там же тест).
 * Заявка без ответа тихо истекает на бэке по TTL, поэтому «не ответил» — рабочее состояние, а не
 * дыра, которую надо закрывать таймером или воркером.
 *
 * ПРО БАЛЛЫ НИ СЛОВА, и это НЕ зависит от размера награды. Причина не в том, что она выключена
 * (с 2026-09-02 выкатываемся сразу с семёркой, D-132), а в том, что баллы получает ПРИГЛАСИВШАЯ,
 * а шторку видит ПРИГЛАШЁННЫЙ. Обещать ему чужое начисление бессмысленно, а упоминание награды
 * превратило бы вопрос «это точно ты?» в торг. Карточка в профиле обмен называет прямо — она и
 * адресована той, кто его получает.
 *
 * ПОКАЗЫВАЕМСЯ ПО ЗАЯВКЕ, А НЕ ПО ИМЕНИ. `/referrals/pending` отдаёт тело и тогда, когда у
 * пригласившей нет имени в профиле; спрашиваем всё равно, только безлично (`referralPromptTitle`).
 *
 * ПОЧЕМУ СОСЕД НАВИГАТОРА. Вопрос догоняет человека там, где он оказался после входа (лента,
 * онбординг только что закончился), и внутри конкретного экрана его было бы не достать. Место
 * полноэкранного уступает занятому (`store/fullScreen.ts`) и занимает его само, пока висит.
 */
export function ReferralConfirmHost() {
  const insets = useSafeAreaInsets();
  const signedIn = useAuth((s) => s.signedIn);
  const consentRequired = useAuth((s) => s.consentRequired);
  const onboardingSeen = useOnboarding((s) => s.seen);
  const onboardingHydrated = useOnboarding((s) => s.hydrated);
  const showToast = useToast((s) => s.show);

  const invite = useReferralPrompt((s) => s.invite);
  const show = useReferralPrompt((s) => s.show);
  const hide = useReferralPrompt((s) => s.hide);

  /** Спросили сервер в этом запуске. Ref, а не состояние: перерисовки от него не зависят. */
  const asked = useRef(false);
  /** Отписка от ожидания свободного полноэкранного места, пока оно занято соседом. */
  const waiting = useRef<(() => void) | null>(null);
  const [busy, setBusy] = useState<'confirm' | 'decline' | null>(null);

  useEffect(
    () => () => {
      waiting.current?.();
      waiting.current = null;
    },
    [],
  );

  // Показ уступает занятому месту и ЖДЁТ освобождения, а не отменяется: спрашиваем мы раз в
  // запуск, и проигранная гонка на холодном старте стоила бы целого запуска.
  const present = useCallback(
    (who: string | null) => {
      if (!fullScreenBusy()) {
        show(who);
        return;
      }
      waiting.current?.();
      waiting.current = onFullScreenFree(() => show(who));
    },
    [show],
  );

  useEffect(() => {
    // Выход из аккаунта: вопрос снимается молча и НЕ отправляется — на этом же устройстве
    // следующим может войти другой человек, и его ответ за него дать некому.
    if (!signedIn) {
      asked.current = false;
      waiting.current?.();
      waiting.current = null;
      hide();
      return;
    }
    const gate = {
      signedIn,
      consentRequired,
      onboarding: onboardingHydrated && !onboardingSeen,
      asked: asked.current,
    };
    if (!shouldFetchPendingReferral(gate)) return;
    asked.current = true;
    getPendingReferral()
      .then((p) => {
        // Показываем по НАЛИЧИЮ заявки, а не по наличию имени: безымянное приглашение настоящее.
        if (!hasPendingReferral(p)) return;
        // Пока запрос летел, человек мог выйти — тогда вопрос уже не его.
        if (!useAuth.getState().signedIn) return;
        present(pendingReferrerName(p));
      })
      // Ручки может ещё не быть (OTA доезжает раньше деплоя бэка), заявки может не быть вовсе,
      // сети может не быть. Ни один из этих случаев человеку показывать нечем.
      .catch(() => undefined);
  }, [signedIn, consentRequired, onboardingHydrated, onboardingSeen, hide, present]);

  /**
   * Единственный выход из шторки. Любой новый путь закрытия обязан идти сюда: решение «звонить ли
   * на бэк» принимает `referralCallFor`, а не разметка.
   */
  const finish = useCallback(
    (exit: ReferralPromptExit) => {
      const call = referralCallFor(exit);
      if (call == null) {
        // Молчание. Ничего не отправляем; на следующем холодном старте спросим снова — заявка на
        // бэке по-прежнему ждёт ответа, а «закрыл» это не «ответил».
        hide();
        return;
      }
      if (busy != null) return;
      setBusy(call);
      const request = call === 'confirm' ? confirmReferral() : declineReferral();
      request
        .then(() => {
          hide();
          showToast(call === 'confirm' ? 'Спасибо, записали.' : 'Хорошо, забудем.');
        })
        // Шторка остаётся на экране: ответ человека уже дан, потерять его из-за сети нельзя.
        .catch(() => showToast('Не получилось. Попробуй ещё раз.'))
        .finally(() => setBusy(null));
    },
    [busy, hide, showToast],
  );

  if (invite == null) return null;
  const name = invite.name;

  return (
    <Modal visible transparent animationType="fade" onRequestClose={() => finish('hardware_back')}>
      <Pressable
        style={styles.backdrop}
        onPress={() => finish('backdrop')}
        // ⚠️ `accessible={false}` обязателен. `Pressable` по умолчанию сам себе элемент
        // доступности, а элемент, накрывающий весь экран, забирает у скринридера ВСЁ, что внутри:
        // ни заголовка, ни двух кнопок ответа. Выход для скринридера даёт крестик ниже, тап по
        // затемнению остаётся жестом для тех, кто видит шторку.
        accessible={false}
      >
        {/* Клеймит жест себе, чтобы тап по самой шторке не считался тапом по затемнению. Кнопки
            внутри спрашивают раньше (респондер идёт снизу вверх), поэтому они работают. */}
        <View
          style={[styles.sheet, { paddingBottom: insets.bottom + space.lg }]}
          onStartShouldSetResponder={() => true}
          accessibilityViewIsModal
        >
          <Pressable
            style={styles.close}
            onPress={() => finish('close')}
            hitSlop={10}
            accessibilityRole="button"
            accessibilityLabel="Закрыть, не отвечая"
          >
            <Ionicons name="close" size={22} color={color.muted} />
          </Pressable>

          <Text style={styles.h1}>{referralPromptTitle(name)}</Text>
          <Text style={styles.sub}>{referralPromptBody(name)}</Text>

          <Button
            label="Да, всё верно"
            onPress={() => finish('confirm')}
            loading={busy === 'confirm'}
            // Пока летит один ответ, второй нажать нельзя. Себя кнопка гасит сама по `loading`,
            // поэтому здесь только соседний случай — иначе спиннер тускнел бы вдвое.
            disabled={busy === 'decline'}
            style={styles.cta}
            accessibilityRole="button"
            accessibilityLabel={name != null ? `Да, меня пригласила ${name}` : 'Да, всё верно'}
          />
          <Button
            label="Это не я"
            variant="ghost"
            onPress={() => finish('decline')}
            loading={busy === 'decline'}
            disabled={busy === 'confirm'}
            accessibilityRole="button"
            accessibilityLabel="Это не я, я не знаю этого человека"
          />
        </View>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(39,33,40,0.45)', justifyContent: 'flex-end' },
  sheet: {
    backgroundColor: color.bg,
    borderTopLeftRadius: radius.block,
    borderTopRightRadius: radius.block,
    paddingHorizontal: space.gutter,
    paddingTop: space.lg,
    gap: 12,
  },
  close: {
    position: 'absolute',
    top: space.sm,
    right: space.sm,
    width: 44,
    height: 44,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 2,
  },
  // Имя может быть длинным, поэтому заголовок живёт на отдельной строке от крестика: место под
  // него оставляет правый отступ.
  h1: { ...textStyle.h2, fontSize: 22, lineHeight: 27, paddingRight: 44 },
  sub: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  cta: { marginTop: 4 },
});
