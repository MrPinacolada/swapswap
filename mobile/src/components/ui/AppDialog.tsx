import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useMemo, useRef } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useDialog, type DialogAction } from '../../store/dialog';
import { color, font, space, type as textStyle } from '../../theme';
import { Button } from './Button';

/**
 * Единственный диалог приложения — замена системного `Alert.alert`. Монтируется ОДИН раз в
 * App.tsx рядом с остальными хостами.
 *
 * Это обычная шторка проекта (@gorhom/bottom-sheet), а не собственный оверлей: ручка, свайп
 * вниз, тот же бэкдроп — ровно как у ConfirmSheet, TgConnectSheet и всех прочих. Диалог не
 * повод заводить второй язык окон (owner 2026-08-21: «должна быть шторка, а не +1 новый
 * паттерн»).
 *
 * Любой способ закрыть шторку мимо кнопок — свайп вниз, тап по бэкдропу, аппаратная «назад» на
 * Android — приходит в `onDismiss` и разрешается как ОТМЕНА. Подтверждением не становится
 * никогда, иначе появился бы способ удалить что-нибудь, не нажав «Удалить».
 */
export function AppDialog() {
  const insets = useSafeAreaInsets();
  const { height } = useWindowDimensions();
  const request = useDialog((s) => s.request);
  const settle = useDialog((s) => s.settle);
  const sheet = useRef<BottomSheetModal>(null);

  // Выбор человека до конца анимации живёт в ref, а промис разрешается в `onDismiss`. Так
  // содержимое шторки не исчезает, пока она едет вниз (стор держит `request` до самого конца),
  // и не нужна ни копия состояния, ни setState в эффекте.
  const choice = useRef<string | null>(null);

  useEffect(() => {
    if (request != null) sheet.current?.present();
  }, [request]);

  const pick = useCallback((id: string) => {
    choice.current = id;
    sheet.current?.dismiss();
  }, []);

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  // Порядок кнопок задаётся ЗДЕСЬ, а не на 23 вызовах: опасное → утвердительное → выход.
  // Иначе один и тот же вопрос («удалить?») выглядел бы по-разному в гардеробе и в образах.
  const actions = useMemo(() => {
    const weight = (a: DialogAction) => (a.tone === 'danger' ? 0 : a.tone === 'cancel' ? 2 : 1);
    return [...(request?.actions ?? [])].sort((a, b) => weight(a) - weight(b));
  }, [request]);

  // Правило веса «отмены», закодированное один раз. Если в диалоге есть НЕОБРАТИМОЕ действие и
  // при этом нет другого утвердительного, «отмена» становится залитой кнопкой — самым тяжёлым
  // элементом экрана. Это тот же приём, что у системных алертов iOS, где Cancel набран жирным:
  // при вопросе «удалить?» вес обязан стоять на безопасном ответе, а не на разрушительном.
  // Когда утвердительное действие уже есть («Сохранить образ?»), вес несёт оно, и «отмена»
  // остаётся текстом — двух залитых кнопок в одном диалоге не бывает.
  const emphasizeCancel =
    actions.some((a) => a.tone === 'danger') &&
    !actions.some((a) => (a.tone ?? 'default') === 'default');

  return (
    <BottomSheetModal
      ref={sheet}
      enableDynamicSizing
      // Длинное тело (согласие на трансбордер — пять с лишним строк) упирается в потолок и
      // дальше скроллится; кнопки при этом остаются в кадре.
      maxDynamicContentSize={Math.round(height * 0.8)}
      enablePanDownToClose
      // ОБЯЗАТЕЛЬНО push, а не дефолтный switch. Диалог — вопрос ПОВЕРХ того, что уже открыто,
      // и трогать нижнюю шторку он не должен. При `switch` gorhom сворачивает её, а потом
      // разворачивает обратно; если в этот момент вызывающий её дизмиссит (а «Убрать вещь из
      // гардероба» делает ровно это — закрывает свою шторку после подтверждения), она остаётся
      // в стеке призраком: экран чистый, но следующий present() молча не срабатывает, и вещи
      // перестают открываться совсем. Поймано на симуляторе 2026-08-21.
      stackBehavior="push"
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
      onDismiss={() => {
        // Единственная точка разрешения промиса. Нажали кнопку — её id лежит в ref; закрыли
        // свайпом, бэкдропом или «назад» — там null, то есть отмена.
        const id = choice.current;
        choice.current = null;
        settle(id);
      }}
    >
      <BottomSheetScrollView
        style={styles.scroll}
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + space.lg }]}
        bounces={false}
      >
        <Text style={styles.title}>{request?.title ?? ''}</Text>
        {request?.body ? <Text style={styles.body}>{request.body}</Text> : null}

        <View style={styles.actions}>
          {actions.map((a) => {
            const tone = a.tone ?? 'default';
            if (tone === 'cancel' && !emphasizeCancel) {
              return (
                <Pressable
                  key={a.id}
                  onPress={() => pick(a.id)}
                  style={styles.textBtn}
                  hitSlop={6}
                  accessibilityRole="button"
                >
                  <Text style={styles.textBtnLabel}>{a.label}</Text>
                </Pressable>
              );
            }
            return (
              <Button
                key={a.id}
                label={a.label}
                onPress={() => pick(a.id)}
                variant={tone === 'danger' ? 'ghost' : 'primary'}
              />
            );
          })}
        </View>
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
}

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  scroll: { flexGrow: 0 },
  content: { paddingHorizontal: space.gutter, paddingTop: 6, gap: 12 },
  title: { ...textStyle.h2, fontSize: 22, lineHeight: 27 },
  body: { fontFamily: font.regular, fontSize: 15, lineHeight: 22, color: color.muted },
  actions: { gap: 10, marginTop: 4 },
  textBtn: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  textBtnLabel: { fontFamily: font.medium, fontSize: 15, color: color.muted },
});
