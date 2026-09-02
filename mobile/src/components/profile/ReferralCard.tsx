import { useCallback, useEffect, useState } from 'react';
import { Clipboard, Share, StyleSheet, Text, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import { getMyReferralLink } from '../../api/referrals';
import { referralCountLine, runReferralShare } from '../../lib/referral';
import { useToast } from '../../store/toast';
import { color, font, radius } from '../../theme';
import { Button } from '../ui/Button';

/**
 * «Позови своих» — единственная точка входа в реферальную программу (D-132, `impeccable`-план в
 * `docs/architecture/referral-spec.md` §7). Живёт внизу профиля, после «Как это работает».
 *
 * ПОЧЕМУ ЗДЕСЬ И БОЛЬШЕ НИГДЕ. Отвергнуты шапка ленты и плашка над ней (там уже четыре жильца),
 * пустое состояние ленты (просить рекомендовать продукт, который только что показал пустоту, —
 * худший момент), церемония после передачи вещи (промо сразу за наградой обесценивает награду,
 * прецедент D-125) и момент нехватки баллов (обещание по срокам нечестно).
 *
 * ПОЧЕМУ КНОПКА ГРАФИТОВАЯ. В приложении зелёный значит «отдаю», роза — «беру». Приглашение не то
 * и не другое, поэтому берётся `primary` (графит `btnBg`) — цвет действия, а не семантики.
 * Новых токенов карточка не заводит: фон `surface`, кант `line`, радиус `lg`.
 *
 * ПОЧЕМУ ТЕКСТ ИМЕННО ТАКОЙ (два гейта, 2026-09-02). Мотив — «у знакомых лежит ненужное», а не
 * «больше людей значит лучше лента»: второй вариант владелец забраковал словами «то есть все
 * незнакомые отдают фигню?». Отсюда три замка в формулировке. Никаких частотных и оценочных слов
 * («чаще», «стоящее», «лучше») — любое из них возвращает сравнение своих с чужими. Никакой выгоды
 * для приглашающей («сама заполни гардероб») — это превращает подругу в ресурс и обещает то, чего
 * продукт не даёт: чужую вещь всё равно не взять без баллов. И «в любом шкафу», а не «у твоих
 * подруг», — всеобщность вместо намёка на конкретную знакомую с залежами.
 *
 * ТАПАБЕЛЬНА ТОЛЬКО КНОПКА. Карточка целиком не нажимается: рядом с ней в профиле нет ни одной
 * карточки-кнопки, и превращать текст в мишень значило бы завести новую грамматику ради одного
 * экрана.
 */
export function ReferralCard() {
  const showToast = useToast((s) => s.show);
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState<string | null>(null);
  const [credited, setCredited] = useState(0);
  const [hidden, setHidden] = useState(false);

  // Запрос на монтировании, а не по тапу. Раньше он стоял по тапу намеренно — карточка была
  // просто кнопкой, и пятый запрос при входе в профиль ради неё не окупался. С появлением
  // счётчика (owner 2026-09-02) карточка стала показывать живые данные, и без них она врёт
  // молчанием. Побочно исчезла пауза между тапом и шторкой шеринга.
  useEffect(() => {
    let alive = true;
    void getMyReferralLink()
      .then((r) => {
        if (!alive) return;
        setLink(r.link);
        setCredited(r.credited_count);
      })
      .catch((e: unknown) => {
        // 403 — забаненному ручка не отвечает (бэк перевёл её на `ActiveUser` после
        // security-ревью 2026-09-02: раньше забаненный спокойно раздавал ссылку). Карточку в
        // этом случае убираем целиком: оставить кнопку, которая гарантированно упадёт тостом,
        // хуже, чем не показывать её вовсе. Любая другая ошибка — сеть, пятисотый — карточку не
        // трогает: она просто останется без счётчика, а ссылку добудет кнопка.
        if (alive && e instanceof ApiClientError && e.status === 403) setHidden(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  const onPress = useCallback(() => {
    if (busy) return;
    setBusy(true);
    void runReferralShare({
      // Уже загруженная ссылка, иначе добираем по тапу: карточка обязана работать и когда
      // запрос на монтировании не прошёл.
      getLink: () => (link != null ? Promise.resolve(link) : getMyReferralLink().then((r) => r.link)),
      // ⚠️ Только `message`. Поле `url` не передаётся — см. `referralShareMessage`.
      share: (message) => Share.share({ message }),
      // Ядро RN: новых нативных зависимостей в OTA-правке быть не может.
      copy: (text) => Clipboard.setString(text),
    })
      .then((outcome) => {
        // `opened` МОЛЧИТ намеренно: результат шторки шеринга недостоверен на Android, и тост
        // «отправлено» врал бы в половине случаев.
        if (outcome === 'copied') showToast('Ссылка в буфере обмена. Вставь её в чат.');
        if (outcome === 'failed') showToast('Не получилось. Попробуй ещё раз.');
      })
      .finally(() => setBusy(false));
  }, [busy, link, showToast]);

  const countLine = referralCountLine(credited);

  if (hidden) return null;

  return (
    <View style={styles.card}>
      <Text style={styles.title}>Позови своих</Text>
      <Text style={styles.body}>
        В любом шкафу лежит то, что давно не носится. Подруге поможешь расхламиться, себе добавишь
        баллов.
      </Text>
      <Button
        label="Скинуть подруге"
        onPress={onPress}
        loading={busy}
        style={styles.cta}
        // Примитив `Button` роль и лейбл сам не проставляет (см. его пропсы). Здесь они нужны:
        // «Скинуть подруге» без контекста не говорит скринридеру, что именно улетит.
        accessibilityRole="button"
        accessibilityLabel="Скинуть подруге приглашение в SWAP"
      />
      {/* Нуля здесь нет намеренно: «пришло 0 человек» — не информация, а укор. */}
      {countLine != null ? <Text style={styles.count}>{countLine}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: color.line,
    padding: 18,
    gap: 6,
  },
  // Та же ступень, что у «Как это работает» (`sectionTitle` профиля): карточка встаёт рядом с
  // ним и обязана читаться как соседний блок того же уровня, а не как что-то поверх.
  title: { color: color.ink, fontFamily: font.bold, fontSize: 17 },
  // Та же ступень, что у `ruleBody` в блоке правил.
  body: { color: color.muted, fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
  cta: { marginTop: 8 },
  // Ступень ниже тела: счётчик — сводка, а не второй абзац, и спорить с ним за внимание не должен.
  count: { color: color.muted, fontFamily: font.regular, fontSize: 13, marginTop: 4 },
});
