import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { forwardRef, useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font, radius, space } from '../../theme';
import { Button } from '../ui/Button';

/**
 * D-55 PR-M1 (owner-размещение): шторка «подключи бота» при входе в профиль (пока не
 * подключён). Копия — уведомления + бонус, без оплаты (iOS-safe). Закрывается свайпом/тапом
 * по фону — не блокирует профиль.
 */
export const TgConnectSheet = forwardRef<BottomSheetModal, { onConnect: () => void }>(
  function TgConnectSheet({ onConnect }, ref) {
    const insets = useSafeAreaInsets();
    const renderBackdrop = useCallback(
      (props: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop
          {...props}
          appearsOnIndex={0}
          disappearsOnIndex={-1}
          pressBehavior="close"
        />
      ),
      [],
    );
    return (
      <BottomSheetModal
        ref={ref}
        enableDynamicSizing
        enablePanDownToClose
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={styles.indicator}
        backgroundStyle={styles.bg}
      >
        <BottomSheetView style={[styles.content, { paddingBottom: insets.bottom + space.lg }]}>
          <View style={styles.iconWrap}>
            <Ionicons name="paper-plane" size={26} color={color.accentDeep} />
          </View>
          <Text style={styles.title}>Уведомления в Telegram</Text>
          <Text style={styles.body}>
            {/* Обещать «когда тебя выберут» и «ответят в сделке» было НЕПРАВДОЙ: бот умеет ровно
                две нотификации — notify_credited и notify_no_credits (backend/app/services/
                tg_bot_service.py, вызовы только из billing / tryon / wardrobe / reconcile). Про
                сделки он не пишет ничего, так что человек подключал канал, который по обещанному
                поводу молчал бы всегда. Найдено при разборе замечаний QA 21.08. */}
            Бот напишет, когда зачислится пополнение или закончатся примерки - быстрее, чем
            открывать приложение. За подключение - +2 примерки 🎁
          </Text>
          {/* Сноски про техметку тут больше нет: она дублировала consent-текст, который человек
              видит СЛЕДУЮЩИМ шагом в диалоге «Подключить Telegram?» (lib/telegram.ts). Само
              согласие никуда не делось — убран только повтор (owner 2026-08-21). */}
          <Button label="Подключить" onPress={onConnect} style={styles.cta} />
        </BottomSheetView>
      </BottomSheetModal>
    );
  },
);

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 8, gap: 10, alignItems: 'center' },
  iconWrap: {
    width: 56,
    height: 56,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
  },
  title: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.5, color: color.ink },
  body: {
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 20,
    color: color.ink,
    textAlign: 'center',
  },
  cta: { alignSelf: 'stretch', marginTop: 6 },
});
