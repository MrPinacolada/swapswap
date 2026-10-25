import { Platform, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useCallback, useEffect, useState } from 'react';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { grantTransBorderConsent } from '../../api/users';
import { setTransBorderConsentHandler, type TransBorderAsk } from '../../api/client';
import { color, font, radius, space, type as textStyle } from '../../theme';
import { Button } from '../ui/Button';
import { ConsentCheckbox } from './ConsentCheckbox';
import { LegalLink } from './LegalLink';
import { registerForPush } from '../../lib/registerForPush';

/**
 * Возврат согласия Цели 4 (фото вещи → зарубежный модератор) В МОМЕНТ ОТКАЗА.
 *
 * Зачем вообще. На гейте согласий «Проверка фото» — необязательная галка, и снять её можно одним
 * тапом. После этого бэк отвечает 422/403 на публикацию вещи и на обе примерки, гейт больше
 * никогда не показывается, а алерт при публикации звал «включить в настройках профиля», где
 * такого экрана нет. Человек запирался навсегда: ни отдать, ни примерить, и починить нечем
 * (owner 2026-08-06 — «в профиль не надо, показывать консент по 403 надо»).
 *
 * Почему модалка поверх, а не экран. `consentRequired` в auth-сторе перекидывает НАВИГАТОР на
 * гейт: список экранов меняется, стек сбрасывается — и форма отдачи с уже выбранными фото
 * пропадает ровно в тот момент, когда человек нажал «Опубликовать». Модалка-сосед навигатора
 * оставляет экран под собой живым: закрыл — и жмёшь ту же кнопку ещё раз.
 *
 * Почему одна галка, а не весь гейт. Остальные цели уже приняты; повторный показ всего списка
 * с проставленными галками читался бы как «прими заново», а снять их случайно стало бы легче,
 * чем вернуть. Здесь ровно та цель, из-за которой пришёл отказ, и она НЕ проставлена заранее —
 * согласие даёт человек, а не мы за него (ст.9 152-ФЗ).
 */
export function TransBorderConsentHost() {
  const insets = useSafeAreaInsets();
  const [open, setOpen] = useState(false);
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Явный запрос с экрана (Нить, 12н): свой текст и что сделать после согласия.
  const [ask, setAsk] = useState<TransBorderAsk | null>(null);

  // Подписка на отказы живёт в клиенте (api/client.ts) — она ловит все три ручки сразу и не
  // требует, чтобы каждый экран знал про этот флоу.
  useEffect(() => {
    setTransBorderConsentHandler((next) => {
      setAsk(next ?? null);
      setOpen(true);
    });
    return () => setTransBorderConsentHandler(null);
  }, []);

  const close = useCallback(() => {
    setOpen(false);
    setChecked(false);
    setError(null);
    setAsk(null);
  }, []);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await grantTransBorderConsent(Platform.OS);
      // Токен пушей без согласия сервер не хранит (волна 7): отправить его заново сейчас.
      void registerForPush({ force: true });
      const granted = ask?.onGranted;
      close();
      granted?.();
    } catch {
      setError('Не получилось сохранить согласие. Попробуй ещё раз.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal visible={open} transparent animationType="fade" onRequestClose={close}>
      <View style={styles.backdrop}>
        <View style={[styles.sheet, { paddingBottom: insets.bottom + space.lg }]}>
          <Text style={styles.h1}>Нужно согласие на передачу за пределы РФ</Text>
          <Text style={styles.sub}>
            {ask?.sub ??
              'Без него мы не можем ни опубликовать вещь, ни примерить её: и то и другое проходит через автоматическую проверку фото. Этим же согласием доходят уведомления.'}
          </Text>

          <View style={styles.card}>
            {/* D-129 (владелец 31.08): та же галка, что на гейте согласий, и текст обязан
                совпадать по составу — она покрывает и доставку уведомлений тоже. */}
            <ConsentCheckbox
              checked={checked}
              onToggle={setChecked}
              label="Передача за пределы РФ"
              sublabel="Фото вещей и примерки обрабатывают автоматические сервисы за пределами РФ (США). Для доставки уведомлений в Google (США) и Apple (США) уходят идентификатор устройства, код события и типовая строка текста — без имени, телефона и названия вещи."
              links={<LegalLink slug="privacy" label="Политика конфиденциальности" />}
            />
          </View>

          {error ? <Text style={styles.error}>{error}</Text> : null}

          <Button label="Разрешить" onPress={submit} disabled={!checked} loading={busy} />
          <Pressable onPress={close} hitSlop={10} accessibilityRole="button" style={styles.later}>
            <Text style={styles.laterText}>Не сейчас</Text>
          </Pressable>

          {/* Тот же канал отзыва, что и на гейте (pd-consent §7.2) — обещать «выключить здесь же»
              нельзя, экрана управления согласиями нет. */}
          <Text style={styles.foot}>
            Отозвать: напиши на support@swapswap.ru или удали аккаунт в профиле.
          </Text>
        </View>
      </View>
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
  h1: { ...textStyle.h2, fontSize: 22, lineHeight: 27 },
  sub: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  card: {
    backgroundColor: color.surface,
    borderRadius: radius.xl,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 18,
    paddingVertical: 6,
  },
  error: { color: color.accentDeep, fontFamily: font.medium, fontSize: 14, lineHeight: 20 },
  later: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  laterText: { fontFamily: font.medium, fontSize: 15, color: color.muted },
  foot: {
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 19,
    color: color.muted,
    textAlign: 'center',
  },
});
