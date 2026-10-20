/**
 * Город во входе 2.0 (холст `CityAsk` → `CityPick`, `08-wave1-spec.md` §3): шторка-вопрос без
 * выбора по умолчанию. Геолокация главной кнопкой (тот же поток, что у слайда города онбординга
 * v2), «Выберу сама» — нынешний список `GeoPicker`.
 */
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import * as Location from 'expo-location';
import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';
import { StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { updateLocation } from '../../api/users';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import { GeoPicker } from '../feed/GeoPicker';
import { Button } from '../ui/Button';

export interface CitySheetHandle {
  open: () => void;
}

interface Props {
  /** Город выбран, или шторку закрыли без выбора: дальше по входу в обоих случаях. */
  onDone: (picked: boolean) => void;
}

export const CitySheet = forwardRef<CitySheetHandle, Props>(function CitySheet({ onDone }, ref) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const picker = useRef<BottomSheetModal>(null);
  const showToast = useToast((s) => s.show);
  const [geoBusy, setGeoBusy] = useState(false);
  // Закрытие вопроса шторкой списка — не «отказ»: ответ придёт из списка.
  const handedOver = useRef(false);
  const settled = useRef(false);

  const done = useCallback(
    (picked: boolean) => {
      if (settled.current) return;
      settled.current = true;
      onDone(picked);
    },
    [onDone],
  );

  useImperativeHandle(ref, () => ({
    open: () => {
      settled.current = false;
      handedOver.current = false;
      sheet.current?.present();
    },
  }));

  const toList = useCallback(() => {
    handedOver.current = true;
    sheet.current?.dismiss();
    picker.current?.present();
  }, []);

  const onGeo = async () => {
    if (geoBusy) return;
    setGeoBusy(true);
    try {
      const { status } = await Location.requestForegroundPermissionsAsync();
      if (status !== 'granted') {
        toList();
        return;
      }
      const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
      const user = await updateLocation(pos.coords.latitude, pos.coords.longitude);
      if (user.district) {
        useProfile.getState().applyUser(user);
        sheet.current?.dismiss();
        done(true);
      } else {
        showToast('Твоего города пока нет в списке. Выбери ближайший.');
        toList();
      }
    } catch {
      showToast('Не получилось определить город. Выбери из списка.');
      toList();
    } finally {
      setGeoBusy(false);
    }
  };

  const renderBackdrop = useCallback(
    (p: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.42} />
    ),
    [],
  );

  return (
    <>
      <BottomSheetModal
        ref={sheet}
        enableDynamicSizing
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={styles.indicator}
        backgroundStyle={styles.bg}
        onDismiss={() => {
          if (!handedOver.current) done(false);
        }}
      >
        {/* Холст `CityAsk`: снизу ровно безопасная зона (padding 34 = home indicator), без лишних 24. */}
        <BottomSheetView style={[styles.content, { paddingBottom: Math.max(insets.bottom, 16) }]}>
          <Text style={styles.title}>Определим твой город?</Text>
          <Text style={styles.body}>
            Покажу магазины, которые возят к тебе, и погоду в следующих образах. Спросим один раз.
          </Text>
          <Button
            label="Разрешить геолокацию"
            onPress={() => void onGeo()}
            loading={geoBusy}
            style={styles.primary}
          />
          <Button label="Выберу сама" variant="ghost" onPress={toList} style={styles.ghost} />
        </BottomSheetView>
      </BottomSheetModal>
      <GeoPicker
        ref={picker}
        v2
        subtitle="Без геолокации тоже можно. Поменять город можно в профиле."
        onPicked={(city) => {
          useProfile.getState().setDistrict(city);
          done(true);
        }}
        onVisibleChange={(visible) => {
          if (!visible && handedOver.current) done(false);
        }}
      />
    </>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface },
  indicator: { backgroundColor: '#d9c6ce', width: 36 },
  content: { paddingHorizontal: 24, paddingTop: 8 },
  title: { fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink },
  body: { marginTop: 8, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  primary: { marginTop: 22, minHeight: 56 },
  ghost: { marginTop: 8, minHeight: 48 },
});
