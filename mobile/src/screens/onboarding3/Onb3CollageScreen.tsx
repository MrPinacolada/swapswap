/**
 * Вход 3, коллаж (SPEC-3, шаг 13; холст В5–В6; гейт пути 17.11). Ожидание: её ответы и пятна
 * палитры, внизу одна просьба за раз — город (без него нет погоды), потом пуш «коллаж готов». С 60 с
 * «Продолжить без коллажа»: Нить подберёт по ответам, коллаж придёт пушем. Нет связи — карточка
 * «Нет связи». Готово — коллаж на весь экран и одна кнопка «Смотреть образы» (Нить уже подбирает,
 * сервер задал ей вопрос сам); «Не то» — ссылкой, одна пересборка.
 *
 * Состояние сборки — опросом `GET /style/collage` раз в 3 с (сокет `mood:*` ведёт вкладка «Стиль»).
 */
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { putOnboardingState } from '../../api/onboarding';
import { getCollage, startCollage } from '../../api/style';
import { CitySheet, type CitySheetHandle } from '../../components/onboarding2/CitySheet';
import { Img } from '../../components/ui/Img';
import { newInteractionId } from '../../lib/feedSignals';
import { askPushPrimer } from '../../lib/pushPrimer';
import { track } from '../../lib/telemetry';
import type { Onboarding3ParamList } from '../../navigation/types';
import { useConnectivity } from '../../store/connectivity';
import { useOnboarding2 } from '../../store/onboarding2';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { StyleCollageState } from '../../types/style';
import { AskCard, Onb3Bar, Onb3Link, Onb3Main, Onb3Sub, Onb3Title, PAPER, resyncStep } from './parts';

type Props = NativeStackScreenProps<Onboarding3ParamList, 'Onb3Collage'>;
type Ask = 'city' | 'none';

const POLL_MS = 3000;
const SLOW_MS = 30_000;
const LONG_MS = 60_000;

export function Onb3CollageScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const offline = useConnectivity((s) => s.offline);
  const city = useOnboarding2((s) => s.state?.city ?? null);
  const [data, setData] = useState<StyleCollageState | null>(null);
  const [ask, setAsk] = useState<Ask>(city ? 'none' : 'city');
  const [slow, setSlow] = useState(false);
  const [long, setLong] = useState(false);
  const [waitMore, setWaitMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const citySheet = useRef<CitySheetHandle>(null);
  const primed = useRef(false);

  const load = useCallback(() => {
    getCollage()
      .then(setData)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, POLL_MS);
    const sl = setTimeout(() => setSlow(true), SLOW_MS);
    const l = setTimeout(() => setLong(true), LONG_MS);
    return () => {
      clearInterval(t);
      clearTimeout(sl);
      clearTimeout(l);
    };
  }, [load]);

  // Город решён — один раз просим пуш «коллаж готов» (своя шторка праймера).
  useEffect(() => {
    if (ask !== 'none' || primed.current) return;
    primed.current = true;
    void askPushPrimer('mood_build');
  }, [ask]);

  const status = data?.collage?.status ?? 'queued';
  const ready = status === 'done' && data?.collage?.image_url != null;
  // Сборки нет вовсе (не поставилась: лимит, пауза, мудборд выключен) — тоже «идём дальше».
  const failed = status === 'failed' || (data != null && data.collage == null);

  const toNit = useCallback(
    async (withCollage: boolean) => {
      setBusy(true);
      try {
        track('client:onboarding_step', { step: withCollage ? 5 : 6 });
        await putOnboardingState({ step: 'nit' });
        await useOnboarding2.getState().refresh();
        navigation.replace('Onb3Nit');
      } catch (e) {
        setBusy(false);
        if (!(await resyncStep(e, (r) => navigation.replace(r)))) showToast('Нет связи. Попробуй ещё раз.');
      }
    },
    [navigation, showToast],
  );

  const redo = useCallback(async () => {
    try {
      await startCollage({ req_id: newInteractionId(), trigger: 'rebuild' });
      setData((d) => (d && d.collage ? { ...d, collage: { ...d.collage, status: 'queued' } } : d));
    } catch (e) {
      showToast(e instanceof ApiClientError ? e.message : 'Нет связи. Попробуй ещё раз.');
    }
  }, [showToast]);

  if (ready && data?.collage) {
    return (
      <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
        <Onb3Title>Твой мудборд</Onb3Title>
        <View style={styles.collageWrap}>
          <Img uri={data.collage.image_url} style={styles.collage} contentFit="cover" accessibilityLabel="Коллаж" />
        </View>
        <Text style={styles.note}>Нить уже подбирает образы под него</Text>
        <Onb3Main label="Смотреть образы" busy={busy} onPress={() => void toNit(true)} />
        {data.gen_left != null && data.gen_left > 0 ? (
          <Onb3Link label="Не то, нарисовать ещё раз" onPress={() => void redo()} />
        ) : null}
      </View>
    );
  }

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10, paddingBottom: insets.bottom + 16 }]}>
      <Onb3Bar />
      <Onb3Title>{failed ? 'Коллаж не получился' : 'Рисую твой мудборд'}</Onb3Title>
      <Onb3Sub>
        {failed
          ? 'Ничего страшного: Нить подберёт образы по твоим ответам.'
          : slow
            ? 'Дольше обычного.'
            : 'Около минуты. Можно уйти, пришлю, когда будет готов.'}
      </Onb3Sub>
      <View style={styles.placeholder} accessibilityRole="progressbar" accessibilityLabel="Коллаж рисуется" />

      {failed ? (
        <AskCard
          title="Идём дальше"
          body="Образы под тебя уже можно смотреть."
          main="Смотреть образы"
          onMain={() => void toNit(false)}
          alt="Попробовать ещё раз"
          onAlt={() => void redo()}
          busy={busy}
        />
      ) : offline ? (
        <AskCard
          title="Нет связи"
          body="Коллаж рисуется дальше. Покажу, как появится сеть, ответы сохранены."
          main="Повторить"
          onMain={load}
          alt="Закрыть, пришлёшь потом"
          onAlt={() => showToast('Пришлю, когда будет готов.')}
        />
      ) : ask === 'city' ? (
        <AskCard
          title="Где ты сейчас?"
          body="Город нужен для погоды: «Сегодня» подберёт образ под неё."
          main="Определить город"
          onMain={() => citySheet.current?.open()}
          alt="Потом"
          onAlt={() => setAsk('none')}
        />
      ) : long && !waitMore ? (
        <AskCard
          title="Дольше обычного"
          body="Коллаж ещё рисуется. Можно идти дальше: Нить подберёт образы по твоим ответам, а коллаж пришлю."
          main="Продолжить без коллажа"
          onMain={() => void toNit(false)}
          alt="Подожду"
          onAlt={() => setWaitMore(true)}
          busy={busy}
        />
      ) : null}
      <CitySheet
        ref={citySheet}
        onDone={() => {
          setAsk('none');
          void useOnboarding2.getState().refresh();
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, paddingHorizontal: 24, backgroundColor: PAPER },
  collageWrap: {
    alignSelf: 'center',
    flex: 1,
    aspectRatio: 2 / 3,
    marginTop: 16,
    borderRadius: 22,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  collage: { width: '100%', height: '100%' },
  note: {
    marginVertical: 12,
    textAlign: 'center',
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 19,
    color: color.muted,
  },
  placeholder: {
    alignSelf: 'center',
    width: 220,
    height: 300,
    marginTop: 20,
    borderRadius: 20,
    backgroundColor: '#E3DBD3',
  },
});
