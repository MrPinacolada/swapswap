import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Platform, Pressable, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { deleteModelPhoto } from '../../api/style';
import { getConsents, grantConsent, grantTryonConsent, revokeConsent } from '../../api/users';
import type { ConsentPurpose, Consents } from '../../api/users';
import { getTryOnModel } from '../../api/wardrobe';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { Screen } from '../../components/ui/Screen';
import type { ModelPhotoHandle } from '../../components/wardrobe/ModelPhotoSheet';
import { ModelPhotoSheet } from '../../components/wardrobe/ModelPhotoSheet';
import { haptics } from '../../lib/haptics';
import { registerForPush, unregisterForPush } from '../../lib/registerForPush';
import { connectTelegram, enableTelegramNotifications } from '../../lib/telegram';
import type { RootStackParamList } from '../../navigation/types';
import { signOutEverywhere } from '../../store/auth';
import { useProfile } from '../../store/profile';
import { useStyleTab } from '../../store/styleTab';
import { useTelegram } from '../../store/telegram';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { TryOnModel } from '../../types/wardrobe';

/**
 * «Данные и приватность» (волна 7, `27-wave7-spec.md` 1.2–1.3, 3.1 п. 3–4, холст `ProfilePrivacy*`).
 *
 * Пять выключателей, под каждым — что изменится. Отзыв последствия делает сервер сразу (матрица в
 * `services/consents.py`), поэтому состояние после каждого переключения берём из ответа, а не
 * рисуем оптимистично. Два отзыва с потерями — с подтверждением: фото (удаляется) и сервисы за
 * рубежом (останавливается половина приложения). Опасная кнопка — заливкой, «Оставить» — текстом.
 */

const ERR = 'Не получилось сохранить. Попробуй ещё раз.';

export function Privacy2Screen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const collageOff = useStyleTab((s) => s.collage === 'off');
  const refreshTg = useTelegram((s) => s.refresh);
  const tgLinked = useTelegram((s) => s.linked);

  const [consents, setConsents] = useState<Consents | null>(null);
  const [model, setModel] = useState<TryOnModel | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const photoOffRef = useRef<BottomSheetModal>(null);
  const abroadOffRef = useRef<BottomSheetModal>(null);
  const everywhereRef = useRef<BottomSheetModal>(null);
  const photoRef = useRef<ModelPhotoHandle>(null);

  const load = useCallback(() => {
    getConsents()
      .then(setConsents)
      .catch(() => showToast('Не удалось загрузить. Попробуй ещё раз.'));
    getTryOnModel()
      .then(setModel)
      .catch(() => undefined);
  }, [showToast]);

  // На фокусе: «Моё фото в коллаже» включается на экране согласия (`goBack` даёт фокус).
  useFocusEffect(
    useCallback(() => {
      load();
      void refreshTg();
    }, [load, refreshTg]),
  );
  // Из бота возвращаются сменой приложения, фокуса у экрана при этом нет (tester №6).
  useEffect(() => {
    const sub = AppState.addEventListener('change', (st) => {
      if (st !== 'active') return;
      load();
      void refreshTg();
    });
    return () => sub.remove();
  }, [load, refreshTg]);

  const change = useCallback(
    (purpose: ConsentPurpose, on: boolean) => {
      haptics.tick();
      setBusy(purpose);
      (on ? grantConsent(purpose, Platform.OS) : revokeConsent(purpose, Platform.OS))
        .then((c) => {
          setConsents(c);
          // Профиль держит свои копии флагов (Telegram-флоу читает `telegramConsent`): иначе
          // «выключить и сразу включить» шло бы мимо выдачи согласия (tester №5).
          void useProfile.getState().refresh();
          if (purpose === 'telegram') void refreshTg();
          // Отзыв снял токены устройства на сервере; вернуть пуши — зарегистрировать токен заново,
          // даже если он тот же (tester №4).
          if (purpose === 'trans_border' && on) void registerForPush({ force: true });
        })
        .catch(() => showToast(ERR))
        .finally(() => setBusy(null));
    },
    [refreshTg, showToast],
  );

  const onPhoto = useCallback(
    (on: boolean) => {
      if (!on) {
        photoOffRef.current?.present();
        return;
      }
      // Своё фото уже есть (например, для лица на коллаже) — включаем примерку на нём явно, с
      // текстом о получателе в подсказке; фото нет — шторка «для примерки» (security 17.11, H-1).
      if (model?.chosen_url && model.chosen_preset_id == null) {
        setBusy('photo');
        grantTryonConsent(Platform.OS)
          .then(setConsents)
          .catch(() => showToast('Не получилось. Попробуй ещё раз.'))
          .finally(() => setBusy(null));
        return;
      }
      photoRef.current?.open();
    },
    [model, showToast],
  );

  const confirmPhotoOff = useCallback(() => {
    setBusy('photo');
    deleteModelPhoto()
      .then((m) => {
        setModel(m as TryOnModel);
        setConsents((c) => (c ? { ...c, tryon_photo: false } : c));
        photoOffRef.current?.dismiss();
      })
      .catch(() => showToast('Не получилось удалить фото. Попробуй ещё раз.'))
      .finally(() => setBusy(null));
  }, [showToast]);

  const confirmEverywhere = useCallback(() => {
    setBusy('everywhere');
    // Токен пушей отвязываем, пока сессия жива (как «Выйти» в профиле): после отзыва уже нечем.
    void Promise.race([unregisterForPush(), new Promise((resolve) => setTimeout(resolve, 1500))])
      .then(() => signOutEverywhere())
      .then((ok) => {
        if (ok) return;
        setBusy(null);
        everywhereRef.current?.dismiss();
        showToast('Не получилось. Проверь интернет и попробуй ещё раз.');
      });
  }, [showToast]);

  const onAbroad = useCallback(
    (on: boolean) => {
      if (on) change('trans_border', true);
      else abroadOffRef.current?.present();
    },
    [change],
  );

  const onMoodFace = useCallback(
    (on: boolean) => {
      // Включить — только на экране согласия (текст и «На фото я одна»), выключить — сразу.
      if (on) nav.navigate('MoodConsent', { then: 'back' });
      else change('mood_face', false);
    },
    [nav, change],
  );

  const onTelegram = useCallback(
    (on: boolean) => {
      if (!on) {
        change('telegram', false);
        return;
      }
      // Включить — через бота: без привязки согласие ни к чему не ведёт.
      if (useTelegram.getState().linked === true) void enableTelegramNotifications(showToast);
      else void connectTelegram('profile', showToast);
    },
    [change, showToast],
  );

  const hasPhoto = consents?.tryon_photo === true;
  const c = consents;

  return (
    <Screen title="Данные и приватность" onBack={() => nav.goBack()}>
      <ScrollView contentContainerStyle={[styles.body, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.lead}>
          Любое разрешение можно отозвать. Под каждым написано, что от этого изменится.
        </Text>
        <View style={styles.group}>
          <Toggle
            first
            title="Примерка на моём фото"
            hint={
              hasPhoto
                ? 'Образы примеряю на твоём фото: оно уходит в fashn.ai (США) только для примерки. Выключишь, и фото, кадры и видео на нём удалю.'
                : 'Образы на готовой фигуре. Включишь, и фото для примерки будет уходить в fashn.ai (США), просим не учить на нём модели.'
            }
            value={hasPhoto}
            disabled={c == null || busy != null}
            onChange={onPhoto}
          />
          <Toggle
            title="Сервисы за рубежом"
            hint="Нить и распознавание вещей (Anthropic), примерка (fashn.ai), коллаж (Higgsfield), пуши (Google и Apple). Выключишь, и всё это остановится."
            value={c?.trans_border === true}
            disabled={c == null || busy != null}
            onChange={onAbroad}
          />
          {!collageOff || c?.mood_face === true ? (
            <Toggle
              title="Моё фото в коллаже"
              hint="Коллаж с твоим лицом рисует Higgsfield (США), готовый коллаж смотрит Anthropic (США). Higgsfield может учить на изображениях свои модели и не удаляет их по запросу. Выключишь, и коллажи будут без тебя."
              value={c?.mood_face === true}
              disabled={c == null || busy != null}
              onChange={onMoodFace}
            />
          ) : null}
          <Toggle
            title="Геолокация"
            hint="Город по местоположению. Без неё выберешь город сама."
            value={c?.geo === true}
            disabled={c == null || busy != null}
            onChange={(on) => change('geo', on)}
          />
          <Toggle
            title="Telegram"
            hint="Код входа и сообщения в боте. Выключишь, и бот замолчит, код входа придёт звонком."
            // Включён — когда бот и разрешён, и привязан: без привязки он молчит (tester №12).
            value={c?.telegram === true && tgLinked === true}
            disabled={c == null || busy != null}
            onChange={onTelegram}
          />
        </View>
        <Text style={styles.note}>
          Основная база и фото хранятся в России, часть данных по твоему согласию обрабатывают
          сервисы за рубежом.
        </Text>
        <Pressable
          onPress={() => nav.navigate('Feedback')}
          accessibilityRole="link"
          style={({ pressed }) => [styles.link, pressed && styles.pressed]}
        >
          <Text style={styles.linkText}>Копию своих данных можно запросить в «Написать нам» ›</Text>
        </Pressable>
        <Pressable
          onPress={() => everywhereRef.current?.present()}
          disabled={busy != null}
          accessibilityRole="button"
          style={({ pressed }) => [styles.group, styles.row, pressed && styles.pressed]}
        >
          <View style={styles.rowText}>
            <Text style={[styles.rowTitle, styles.danger]}>Выйти на всех устройствах</Text>
            <Text style={styles.rowHint}>Если потеряла телефон или видишь вход, который был не твой.</Text>
          </View>
        </Pressable>
      </ScrollView>

      <ConfirmSheet
        ref={photoOffRef}
        title="Удалить фото и выключить примерку?"
        body="Удалю фото, кадры и видео на нём. Образы останутся, по утрам «Сегодня» покажет образ вещами."
        note="Новое фото можно добавить в любой момент."
        primaryLabel="Удалить фото"
        cancelLabel="Оставить"
        quietCancel
        onConfirm={confirmPhotoOff}
        busy={busy === 'photo'}
      />
      <ConfirmSheet
        ref={abroadOffRef}
        title="Выключить сервисы за рубежом?"
        body="Перестанут работать Нить, распознавание вещей, примерка, коллаж мудборда и пуши."
        note="Шкаф, лента магазинов и мерки останутся. Включить снова можно здесь же."
        primaryLabel="Выключить"
        cancelLabel="Оставить"
        quietCancel
        onConfirm={() => {
          abroadOffRef.current?.dismiss();
          change('trans_border', false);
        }}
        busy={busy === 'trans_border'}
      />
      <ConfirmSheet
        ref={everywhereRef}
        title="Выйти на всех устройствах?"
        body="Выйду из аккаунта везде, где ты входила, и на этом телефоне тоже."
        note="Вернуться можно по коду на этот же номер. Образы, Шкаф и мерки останутся."
        primaryLabel="Выйти везде"
        cancelLabel="Остаться"
        quietCancel
        onConfirm={confirmEverywhere}
        busy={busy === 'everywhere'}
      />
      <ModelPhotoSheet
        ref={photoRef}
        forTryon
        exampleGoodUri={model?.photo_guide?.good_url}
        exampleBadUri={model?.photo_guide?.bad_url}
        onSaved={(m) => {
          setModel(m);
          setConsents((prev) => (prev ? { ...prev, tryon_photo: true } : prev));
        }}
        onBack={() => undefined}
      />
    </Screen>
  );
}

function Toggle({
  title,
  hint,
  value,
  disabled,
  onChange,
  first = false,
}: {
  title: string;
  hint: string;
  value: boolean;
  disabled: boolean;
  onChange: (on: boolean) => void;
  first?: boolean;
}) {
  return (
    <View style={[styles.row, !first && styles.rowNext]}>
      <View style={styles.rowText}>
        <Text style={styles.rowTitle}>{title}</Text>
        <Text style={styles.rowHint}>{hint}</Text>
      </View>
      <Switch
        value={value}
        onValueChange={onChange}
        disabled={disabled}
        trackColor={{ true: color.accentDeep, false: '#b3a1a9' }}
        ios_backgroundColor="#b3a1a9"
        thumbColor={color.white}
        accessibilityLabel={title}
        accessibilityHint={hint}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  body: { paddingHorizontal: space.gutter, paddingTop: 4 },
  lead: {
    marginTop: 8,
    marginHorizontal: 4,
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 20,
    color: color.muted,
  },
  group: {
    marginTop: 12,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: 16,
    overflow: 'hidden',
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 12, paddingHorizontal: 14 },
  rowNext: { borderTopWidth: 1, borderTopColor: color.line },
  rowText: { flex: 1, gap: 2 },
  rowTitle: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: color.ink },
  rowHint: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  note: {
    marginTop: 16,
    marginHorizontal: 4,
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
  },
  link: { alignSelf: 'flex-start', minHeight: 44, justifyContent: 'center', paddingHorizontal: 4 },
  linkText: { fontFamily: font.semibold, fontSize: 14, color: color.primaryDeep },
  danger: { color: color.danger },
  pressed: { opacity: 0.6 },
});
