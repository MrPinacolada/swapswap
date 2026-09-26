import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetTextInput,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback, useState } from 'react';
import { StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { redeemPromoCode } from '../../api/promo';
import { isPromoCodeReady, PROMO_MAX_LENGTH, sanitizePromoInput } from '../../lib/promoCode';
import { color, font, radius, space } from '../../theme';
import { Button } from '../ui/Button';

interface Props {
  /** Код принят: `points` начислено. Закрытие шторки, баланс, тост и хаптик за экраном. */
  onRedeemed: (points: number) => void;
}

const NETWORK_MESSAGE = 'Нет связи. Попробуй ещё раз.';
const FALLBACK_MESSAGE = 'Не получилось. Попробуй ещё раз.';

function errorText(e: unknown): string {
  if (e instanceof ApiClientError) {
    // status 0 = запрос не доехал (сеть, таймаут, captive portal), а не ответ сервера.
    if (e.status === 0) return NETWORK_MESSAGE;
    return e.message || FALLBACK_MESSAGE;
  }
  return FALLBACK_MESSAGE;
}

/**
 * D-151: ввод промокода на баллы, открывается из карточки баланса в профиле.
 *
 * Код живёт только в локальном стейте поля: не уходит в стор, AsyncStorage, логи или аналитику,
 * и стирается при успехе и при закрытии шторки. Контент BottomSheetModal рендерится вне
 * NavigationContainer, поэтому никакой навигации внутри.
 */
export const PromoCodeSheet = forwardRef<BottomSheetModal, Props>(function PromoCodeSheet(
  { onRedeemed },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );
  const ready = isPromoCodeReady(code);

  const submit = useCallback(async () => {
    if (busy || !isPromoCodeReady(code)) return;
    setBusy(true);
    setError(null);
    try {
      const res = await redeemPromoCode(code.trim());
      setCode('');
      onRedeemed(res.points);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }, [busy, code, onRedeemed]);

  const onDismiss = useCallback(() => {
    setCode('');
    setError(null);
  }, []);

  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      enablePanDownToClose
      // Режим клавиатуры Android — по умолчанию (adjustPan): шторка поднимается сама. С
      // `adjustResize` gorhom ждёт, что окно ужмёт система, а при edge-to-edge (Expo SDK 54) оно
      // не ужимается — клавиатура ложилась поверх поля (owner 26.09, промокод на Android).
      keyboardBehavior="interactive"
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
      onDismiss={onDismiss}
    >
      <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
        <Text style={styles.title}>Промокод</Text>
        <BottomSheetTextInput
          style={[styles.input, error ? styles.inputError : null]}
          value={code}
          onChangeText={(t) => {
            setCode(sanitizePromoInput(t));
            if (error) setError(null);
          }}
          placeholder="XXXX-XXXX-XXXX"
          placeholderTextColor={color.muted}
          autoCapitalize="characters"
          autoCorrect={false}
          spellCheck={false}
          autoComplete="off"
          importantForAutofill="no"
          maxLength={PROMO_MAX_LENGTH}
          returnKeyType="done"
          onSubmitEditing={() => void submit()}
          editable={!busy}
          accessibilityLabel="Промокод"
        />
        {error ? (
          <Text style={styles.error} accessibilityLiveRegion="polite">
            {error}
          </Text>
        ) : null}
        <Button
          label="Активировать"
          onPress={() => void submit()}
          loading={busy}
          disabled={busy || !ready}
          style={styles.cta}
        />
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 10 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  input: {
    minHeight: 52,
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    fontSize: 20,
    fontFamily: font.semibold,
    letterSpacing: 1,
    color: color.ink,
    fontVariant: ['tabular-nums'],
  },
  inputError: { borderColor: color.danger },
  error: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.danger },
  cta: { marginTop: 4 },
});
