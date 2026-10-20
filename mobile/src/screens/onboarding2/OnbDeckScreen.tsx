/**
 * Экран 2 входа 2.0 «Что из этого твоё?» (холст `QuizSwipe`, `08-wave1-spec.md` §2.2): до 10
 * карточек колоды Shop без магазина и цены. Вправо — в сохранённое, влево — не моё; сигналы вкуса
 * как обычно. Колода кончилась или «Потом» — шаг фото.
 */
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getOnboardingDeck, putOnboardingState } from '../../api/onboarding';
import { favoriteProduct, skipProduct } from '../../api/shop';
import { ShopSwipeDeck } from '../../components/shop/ShopSwipeDeck';
import type { ShopSwipeDirection } from '../../components/shop/ShopSwipeDeck';
import { Button } from '../../components/ui/Button';
import { tBucket } from '../../lib/tBucket';
import { track } from '../../lib/telemetry';
import type { Onboarding2ParamList } from '../../navigation/types';
import { useOnboarding2 } from '../../store/onboarding2';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { OnboardingDeckCard } from '../../types/onboarding';
import type { ShopProductCard } from '../../types/shop';
import { OnbBody, OnbHeader, OnbTitle } from './parts';

type Props = NativeStackScreenProps<Onboarding2ParamList, 'OnbDeck'>;

export function OnbDeckScreen({ navigation }: Props) {
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  const [cards, setCards] = useState<OnboardingDeckCard[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [seen, setSeen] = useState(0);
  const leaving = useRef(false);
  // Время монтирования ставит эффект: в рендере `Date.now()` нечист (react-hooks/purity).
  const startedAt = useRef(0);
  useEffect(() => {
    startedAt.current = Date.now();
  }, []);

  const load = useCallback(() => {
    getOnboardingDeck()
      .then(setCards)
      .catch(() => setFailed(true));
  }, []);
  useEffect(load, [load]);
  const retry = useCallback(() => {
    setFailed(false);
    load();
  }, [load]);

  const toPhoto = useCallback(
    async (deckDone: boolean) => {
      if (leaving.current) return;
      leaving.current = true;
      track('client:onboarding_step', { step: 2, t: tBucket(Date.now() - startedAt.current) });
      try {
        await putOnboardingState({ step: 'photo', deck_done: deckDone });
      } catch {
        // 409 — шаг уже пройден с другого устройства: идём дальше по серверу.
      }
      await useOnboarding2.getState().refresh();
      navigation.replace('OnbPhoto');
    },
    [navigation],
  );

  const onSwipe = useCallback(
    (product: ShopProductCard, dir: ShopSwipeDirection) => {
      setSeen((n) => n + 1);
      const call = dir === 'take' ? favoriteProduct(product.id) : skipProduct(product.id);
      call.catch(() => showToast('Не сохранилось. Проверь интернет.'));
    },
    [showToast],
  );

  const total = cards?.length ?? 10;
  const counter = cards && cards.length > 0 ? `${Math.min(seen + 1, total)} из ${total}` : '';

  return (
    <View style={[styles.root, { paddingTop: insets.top + 4, paddingBottom: insets.bottom + 8 }]}>
      <View style={styles.pad}>
        {/* «Потом» на колоде нет (владелец 19.10): 10 карточек проходятся целиком. */}
        <OnbHeader left={<Text style={styles.counter}>{counter}</Text>} />
        <OnbTitle>Что из этого твоё?</OnbTitle>
        <OnbBody>10 вещей, разных по цвету и стилю. Вправо нравится, влево не моё.</OnbBody>
      </View>
      <View style={styles.deck}>
        {cards == null ? (
          <View style={styles.center}>
            {failed ? (
              <>
                <Text style={styles.failText}>Не получилось загрузить вещи.</Text>
                <Button label="Повторить" variant="ghost" onPress={retry} style={styles.retry} />
              </>
            ) : (
              <ActivityIndicator color={color.primaryDeep} />
            )}
          </View>
        ) : cards.length === 0 ? (
          // Каталог пуст (магазины не выпущены): колоды нет, сразу к фото.
          <View style={styles.center}>
            <Button label="Дальше" onPress={() => void toPhoto(true)} style={styles.retry} />
          </View>
        ) : (
          <ShopSwipeDeck
            products={cards}
            anonymous
            onSwipe={onSwipe}
            onDeckEnd={() => void toPhoto(true)}
            endOverlay={<View style={styles.center}><ActivityIndicator color={color.primaryDeep} /></View>}
          />
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  pad: { paddingHorizontal: 24 },
  counter: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  // Колода сама даёт карточке поля 12; ещё 12 — и карточка встаёт в поля 24, как на холсте.
  deck: { flex: 1, marginTop: 16, paddingHorizontal: 12 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 24 },
  failText: { fontFamily: font.regular, fontSize: 15, color: color.muted, textAlign: 'center' },
  retry: { marginTop: 16, alignSelf: 'stretch' },
});
